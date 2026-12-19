"""Talking to the wiki API, (optionally) crawling links, and writing results to disk."""

import os
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional
from urllib.parse import urlparse

import requests

from .config import MAX_RETRIES, MAXLAG, Options, user_agent
from .formats import file_prefix, file_suffix, page_to_txt, page_to_xml
from .parser import LinkContext, clean_wikitext, html_to_text
from .wiki import Link, LinkError, Wiki, classify_href, ensure_public_host, parse_link, safe_name


@dataclass
class Page:
    title: str
    body: str
    revid: Optional[int] = None
    links: List[Link] = field(default_factory=list)


@dataclass
class Job:
    wiki: Wiki
    title: str
    depth: int = 0
    via: Optional[str] = None


def page_key(wiki, title):
    """Identity of a page, used to avoid scraping/asking about the same page twice."""
    t = title.replace('_', ' ').strip()
    t = t[:1].upper() + t[1:]
    return (urlparse(wiki.origin).netloc.lower(), wiki.prefix, t)


def retry_wait(response, attempt):
    """Honour the server's Retry-After header, otherwise back off exponentially."""
    ra = response.headers.get('Retry-After') if response is not None else None
    if ra:
        try:
            return min(float(ra), 120.0)
        except ValueError:
            pass
    return min(2.0 ** attempt * 2, 60.0)


class Scraper:
    def __init__(self, emit, stop_event=None, opts=None, ask=None):
        """emit(kind, *args) reports progress; ask(info) -> 'y'|'n'|'x'|'ya'|'na'|'stop' answers
        the "include this link?" questions (no `ask` = every link is declined)."""
        self.emit = emit
        self.ask = ask
        self.stop = stop_event or threading.Event()
        self.opts = opts or Options()
        self.crawl_enabled = False
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': user_agent(self.opts.contact)})
        self.wikis = {}

    def log(self, msg):
        self.emit('log', msg)

    def pause(self, seconds):
        self.stop.wait(seconds)

    # ---------- network ----------

    def api_get(self, url, params):
        params = dict(params)
        params.setdefault('maxlag', MAXLAG)
        expected_host = urlparse(url).netloc.lower()
        for attempt in range(1, MAX_RETRIES + 1):
            if self.stop.is_set():
                return None
            try:
                r = self.session.get(url, params=params, timeout=30)
            except requests.RequestException as e:
                self.log(f"  ! network error ({e.__class__.__name__}), retry {attempt}/{MAX_RETRIES}")
                self.pause(retry_wait(None, attempt))
                continue

            if urlparse(r.url).netloc.lower() != expected_host:
                self.log(f"  ! {expected_host} redirected to {urlparse(r.url).netloc} - refusing to leave the "
                         f"wiki you chose. Use the new address if the wiki moved.")
                return None

            if r.status_code == 200:
                try:
                    data = r.json()
                except ValueError:
                    return None
                if isinstance(data, dict) and data.get('error', {}).get('code') == 'maxlag':
                    wait = retry_wait(r, attempt)
                    self.log(f"  ! wiki servers are busy (maxlag), waiting {wait:.0f}s...")
                    self.pause(wait)
                    continue
                return data

            if r.status_code in (429, 500, 502, 503, 504):
                wait = retry_wait(r, attempt)
                self.log(f"  ! status {r.status_code}, waiting {wait:.0f}s (retry {attempt}/{MAX_RETRIES})")
                self.pause(wait)
                continue
            return None                       # 403 / 404 etc: retrying won't help
        return None

    def get_wiki(self, link):
        origin, prefix, title = parse_link(link)
        key = (urlparse(origin).netloc.lower(), prefix)
        if key not in self.wikis:
            ensure_public_host(urlparse(origin).hostname)
            wiki = Wiki(origin, prefix)
            candidates = []
            for c in (f"{origin}{prefix}/api.php", f"{origin}/api.php", f"{origin}/w/api.php"):
                if c not in candidates:
                    candidates.append(c)
            for api in candidates:
                data = self.api_get(api, {"action": "query", "meta": "siteinfo",
                                          "siprop": "general|namespaces|namespacealiases", "format": "json"})
                if data and "query" in data:
                    wiki.api = api
                    wiki.mainpage = data["query"].get("general", {}).get("mainpage")
                    for ns in data["query"].get("namespaces", {}).values():
                        if ns.get("id") != 0:
                            for name in (ns.get("*"), ns.get("canonical")):
                                if name:
                                    wiki.ns_prefixes.add(name.lower())
                    for alias in data["query"].get("namespacealiases", []):
                        if alias.get("id") != 0 and alias.get("*"):
                            wiki.ns_prefixes.add(alias["*"].lower())
                    break
            if not wiki.api:
                raise RuntimeError(f"Couldn't find a MediaWiki API at {origin} - is this a wiki link?")
            self.wikis[key] = wiki
        return self.wikis[key], title

    def list_all_pages(self, wiki):
        titles = []
        for ns in self.opts.namespaces:
            cont = None
            while not self.stop.is_set():
                params = {"action": "query", "list": "allpages", "aplimit": "max",
                          "apnamespace": ns, "apfilterredir": "nonredirects", "format": "json"}
                if cont:
                    params.update(cont)          # pass back the WHOLE continue object
                data = self.api_get(wiki.api, params)
                if not data:
                    self.log("! Page list request failed.")
                    break
                titles.extend(p["title"] for p in data.get("query", {}).get("allpages", []))
                cont = data.get("continue")
                self.log(f"  ...discovered {len(titles)} pages")
                if not cont:
                    break
                self.pause(0.5)
        return titles

    def resolve_titles(self, wiki, titles):
        """{title: (resolved_title, exists)} - follows redirects and drops red links, 50 titles per request."""
        out = {}
        for i in range(0, len(titles), 50):
            chunk = titles[i:i + 50]
            data = self.api_get(wiki.api, {"action": "query", "titles": "|".join(chunk), "redirects": 1,
                                           "format": "json", "formatversion": 2})
            if not data or "query" not in data:
                out.update({t: (t, True) for t in chunk})      # couldn't check: assume it exists
                continue
            q = data["query"]
            norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
            redir = {r["from"]: r["to"] for r in q.get("redirects", [])}
            pages = {p["title"]: p for p in q.get("pages", [])}
            for t in chunk:
                t2 = redir.get(norm.get(t, t), norm.get(t, t))
                p = pages.get(t2)
                out[t] = (t2, not (p and p.get("missing")))
            self.pause(0.5)
        return out

    def fetch_page(self, wiki, title):
        """Returns a Page or None."""
        ctx = None
        if self.opts.include_links or self.crawl_enabled:
            ctx = LinkContext(lambda href: classify_href(href, wiki.origin + '/', wiki),
                              include=self.opts.include_links, collect=self.crawl_enabled)
        data = self.api_get(wiki.api, {
            "action": "parse", "page": title, "prop": "text|revid", "redirects": 1,
            "disableeditsection": 1, "disablelimitreport": 1, "disabletoc": 1,
            "format": "json", "formatversion": 2})
        if data and "parse" in data:
            html = data["parse"].get("text", "")
            body = html_to_text(html, self.opts.full_tabs, ctx)
            return Page(data["parse"].get("title", title), body, data["parse"].get("revid"),
                        ctx.links() if ctx else [])

        if data and data.get("error", {}).get("code") == "missingtitle":
            self.log(f"  x '{title}' does not exist on this wiki.")
            return None

        data = self.api_get(wiki.api, {                      # fallback: raw wikitext (no hyperlinks)
            "action": "query", "prop": "revisions", "titles": title, "rvprop": "content|ids",
            "rvslots": "main", "formatversion": 2, "format": "json", "redirects": 1})
        pages = (data or {}).get("query", {}).get("pages", [])
        if pages and not pages[0].get("missing") and pages[0].get("revisions"):
            rev = pages[0]["revisions"][0]
            raw = rev.get("slots", {}).get("main", {}).get("content", "") or rev.get("content", "")
            if raw.strip():
                self.log(f"  (used wikitext fallback for '{title}' - hyperlinks unavailable)")
                return Page(pages[0].get("title", title), clean_wikitext(raw), rev.get("revid"))
        self.log(f"  x Could not fetch '{title}'.")
        return None

    # ---------- link crawling ----------

    def ask_user(self, info):
        if self.ask is None:
            return 'n'
        return self.ask(info)

    def offer_links(self, job, page, queue, scheduled, visited, never, saved):
        """Ask y/n/x for every new article link found on `page`; accepted ones go into `queue`."""
        opts = self.opts
        wiki = job.wiki

        # 1. which links could even be offered?
        cands, local = [], set()
        for link in page.links:
            if link.kind == 'external' or (link.kind == 'wiki' and not opts.cross_wiki):
                continue
            if link.kind == 'internal':
                lw = wiki
            else:
                try:
                    lw, _ = self.get_wiki(link.url)
                except (LinkError, RuntimeError):
                    continue                                 # not a MediaWiki site: URL stays in the text only
            title = link.title
            if ':' in title and title.split(':', 1)[0].strip().lower().replace('_', ' ') in lw.ns_prefixes:
                continue                                     # File:, Category:, Talk: ... not an article
            k = page_key(lw, title)
            if k in scheduled or k in visited or k in never or k in local:
                continue
            local.add(k)
            cands.append((lw, title, link))
        if not cands:
            return

        # 2. follow redirects and drop pages that don't exist (fewer pointless questions)
        by_wiki = {}
        for lw, title, link in cands:
            by_wiki.setdefault(id(lw), (lw, []))[1].append(title)
        resolved = {}
        for lw, titles in by_wiki.values():
            for t, (r, exists) in self.resolve_titles(lw, titles).items():
                resolved[(id(lw), t)] = (r, exists)
        final, seen_final = [], set()
        for lw, title, link in cands:
            r, exists = resolved.get((id(lw), title), (title, True))
            if not exists:
                continue
            k = page_key(lw, r)
            if k in scheduled or k in visited or k in never or k in seen_final:
                continue
            seen_final.add(k)
            final.append((lw, r, link, k))

        # 3. ask
        yes_all, added = False, 0
        for lw, title, link, k in final:
            if self.stop.is_set():
                return
            if saved + len(queue) >= opts.max_pages:
                self.log(f"  (page limit of {opts.max_pages} reached - not offering more links)")
                return
            if yes_all:
                ans = 'y'
            else:
                ans = self.ask_user({"page": page.title, "depth": job.depth + 1, "text": link.text or title,
                                     "title": title, "url": link.url})
            if ans == 'stop':
                self.log("Crawling stopped by user.")
                self.stop.set()
                return
            if ans == 'na':
                return
            if ans == 'ya':
                yes_all, ans = True, 'y'
            if ans == 'x':
                never.add(k)
            elif ans == 'y':
                queue.append(Job(lw, title, job.depth + 1, page.title))
                scheduled.add(k)
                added += 1
        if added:
            self.log(f"  + {added} linked page(s) queued from '{page.title}'")

    # ---------- jobs ----------

    def run(self, mode, links, folder):
        """mode: 'whole' (every article of ONE wiki) or 'individual' (only the listed pages)."""
        opts = self.opts
        output = opts.output
        self.crawl_enabled = mode == 'individual' and opts.crawl and opts.depth >= 1
        try:
            if mode == 'whole':
                wiki, _ = self.get_wiki(links[0])
                self.log(f"Wiki found: {wiki.origin}{wiki.prefix}  (saving as '{wiki.name}')")
                self.log("Discovering every article on this wiki (no other sites will be touched)...")
                titles = self.list_all_pages(wiki)
                self.log(f"Found {len(titles)} articles.")
                jobs = [(wiki, t) for t in titles]
                label = f"{wiki.name}_all_articles"
            else:
                jobs, seen_links, wiki_names = [], set(), set()
                for link in links:
                    try:
                        wiki, title = self.get_wiki(link)
                    except (LinkError, RuntimeError) as e:
                        self.log(f"x {link}: {e}")
                        continue
                    title = title or wiki.mainpage
                    key = page_key(wiki, title) if title else None
                    if title and key not in seen_links:
                        seen_links.add(key)
                        jobs.append((wiki, title))
                        wiki_names.add(wiki.name)
                label = (next(iter(wiki_names)) if len(wiki_names) == 1 else "multi_wiki") + "_selection"
                if self.crawl_enabled:
                    self.log(f"Link crawling ON: depth {opts.depth}, up to {opts.max_pages} pages. "
                             f"You'll be asked about each link.")

            if output == 'auto':
                output = 'files' if mode == 'whole' else 'single'
            self.process(jobs, folder, output, label)
        except Exception as e:
            self.log(f"x Error: {e}")
        finally:
            self.emit('done')

    def process(self, jobs, folder, output, label):
        opts = self.opts
        if not jobs:
            self.log("Nothing to do.")
            return
        os.makedirs(folder, exist_ok=True)

        fmt = opts.fmt
        ext = '.xml' if fmt == 'xml' else '.txt'
        single = output == 'single'
        wiki_attr = (len({(w.origin, w.prefix) for w, _ in jobs}) > 1 or not single
                     or (self.crawl_enabled and opts.cross_wiki))

        fh = None
        if single:
            path = os.path.join(folder, f"{safe_name(label)}_{datetime.now():%Y%m%d_%H%M%S}{ext}")
            fh = open(path, 'w', encoding='utf-8')
            fh.write(file_prefix(fmt, True))
            self.log(f"Writing everything into ONE file: {path}")
        else:
            self.log(f"Writing one file per page into: {folder}")

        queue = deque(Job(w, t) for w, t in jobs)
        scheduled = {page_key(w, t) for w, t in jobs}
        visited, never = set(), set()
        saved = skipped = failed = processed = 0
        try:
            while queue:
                if self.stop.is_set():
                    self.log("Stopped by user.")
                    break
                job = queue.popleft()
                processed += 1
                self.emit('progress', processed - 1, processed + len(queue))
                wiki, title = job.wiki, job.title

                def page_path(t):
                    return os.path.join(folder, wiki.name, safe_name(t) + ext)

                if not single and opts.skip_existing and os.path.exists(page_path(title)):
                    skipped += 1
                    continue

                self.log(f"[{processed}/{processed + len(queue)}] {title}"
                         + (f"   (depth {job.depth}, from '{job.via}')" if job.via else ""))
                page = self.fetch_page(wiki, title)
                self.pause(opts.delay)
                if not page:
                    failed += 1
                    continue

                key = page_key(wiki, page.title)
                if key in visited:
                    self.log(f"  - '{page.title}' already collected (redirect), skipped.")
                    skipped += 1
                    continue
                visited.add(key)
                scheduled.add(key)

                if fmt == 'xml':
                    block = page_to_xml(wiki, page.title, page.body, page.revid, with_wiki_attr=wiki_attr,
                                        via=job.via, depth=job.depth)
                else:
                    block = page_to_txt(wiki, page.title, page.body, page.revid, via=job.via, depth=job.depth)

                if single:
                    fh.write(block)
                    fh.flush()
                else:
                    p = page_path(page.title)
                    if opts.skip_existing and os.path.exists(p):
                        skipped += 1
                        continue
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, 'w', encoding='utf-8') as f:
                        f.write(file_prefix(fmt, False) + block)
                saved += 1

                if self.crawl_enabled and job.depth < opts.depth and page.links:
                    self.offer_links(job, page, queue, scheduled, visited, never, saved)
        finally:
            if fh:
                fh.write(file_suffix(fmt, True))
                fh.close()
        self.emit('progress', processed, processed)
        self.log(f"\nDone. Saved {saved}, skipped {skipped}, failed {failed}.")
