"""Talking to the wiki API and writing results to disk."""

import os
import threading
from datetime import datetime
from urllib.parse import urlparse

import requests

from .config import MAX_RETRIES, MAXLAG, Options, user_agent
from .formats import file_prefix, file_suffix, page_to_txt, page_to_xml
from .parser import html_to_text, clean_wikitext
from .wiki import Wiki, LinkError, parse_link, safe_name, ensure_public_host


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
    def __init__(self, emit, stop_event=None, opts=None):
        self.emit = emit
        self.stop = stop_event or threading.Event()
        self.opts = opts or Options()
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
        key = (origin, prefix)
        if key not in self.wikis:
            ensure_public_host(urlparse(origin).hostname)
            wiki = Wiki(origin, prefix)
            candidates = []
            for c in (f"{origin}{prefix}/api.php", f"{origin}/api.php", f"{origin}/w/api.php"):
                if c not in candidates:
                    candidates.append(c)
            for api in candidates:
                data = self.api_get(api, {"action": "query", "meta": "siteinfo", "siprop": "general",
                                          "format": "json"})
                if data and "query" in data:
                    wiki.api = api
                    wiki.mainpage = data["query"].get("general", {}).get("mainpage")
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

    def fetch_page(self, wiki, title):
        """Returns (resolved_title, text, revision_id) or None."""
        data = self.api_get(wiki.api, {
            "action": "parse", "page": title, "prop": "text|revid", "redirects": 1,
            "disableeditsection": 1, "disablelimitreport": 1, "disabletoc": 1,
            "format": "json", "formatversion": 2})
        if data and "parse" in data:
            html = data["parse"].get("text", "")
            return (data["parse"].get("title", title),
                    html_to_text(html, self.opts.full_tabs),
                    data["parse"].get("revid"))

        if data and data.get("error", {}).get("code") == "missingtitle":
            self.log(f"  x '{title}' does not exist on this wiki.")
            return None

        data = self.api_get(wiki.api, {                      # fallback: raw wikitext
            "action": "query", "prop": "revisions", "titles": title, "rvprop": "content|ids",
            "rvslots": "main", "formatversion": 2, "format": "json", "redirects": 1})
        pages = (data or {}).get("query", {}).get("pages", [])
        if pages and not pages[0].get("missing") and pages[0].get("revisions"):
            rev = pages[0]["revisions"][0]
            raw = rev.get("slots", {}).get("main", {}).get("content", "") or rev.get("content", "")
            if raw.strip():
                self.log(f"  (used wikitext fallback for '{title}')")
                return pages[0].get("title", title), clean_wikitext(raw), rev.get("revid")
        self.log(f"  x Could not fetch '{title}'.")
        return None

    # ---------- jobs ----------

    def run(self, mode, links, folder):
        """mode: 'whole' (every article of ONE wiki) or 'individual' (only the listed pages)."""
        opts = self.opts
        output = opts.output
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
                    key = (wiki.origin, wiki.prefix, title)
                    if title and key not in seen_links:
                        seen_links.add(key)
                        jobs.append((wiki, title))
                        wiki_names.add(wiki.name)
                label = (next(iter(wiki_names)) if len(wiki_names) == 1 else "multi_wiki") + "_selection"

            if output == 'auto':
                output = 'files' if mode == 'whole' else 'single'
            self.process(jobs, folder, output, label)
        except Exception as e:
            self.log(f"x Error: {e}")
        finally:
            self.emit('done')

    def process(self, jobs, folder, output, label):
        opts = self.opts
        total = len(jobs)
        if not total:
            self.log("Nothing to do.")
            return
        os.makedirs(folder, exist_ok=True)

        fmt = opts.fmt
        ext = '.xml' if fmt == 'xml' else '.txt'
        single = output == 'single'
        multi_wiki = len({(w.origin, w.prefix) for w, _ in jobs}) > 1

        fh = None
        if single:
            path = os.path.join(folder, f"{safe_name(label)}_{datetime.now():%Y%m%d_%H%M%S}{ext}")
            fh = open(path, 'w', encoding='utf-8')
            fh.write(file_prefix(fmt, True))
            self.log(f"Writing everything into ONE file: {path}")
        else:
            self.log(f"Writing one file per page into: {folder}")

        seen, saved, skipped, failed = set(), 0, 0, 0
        try:
            for i, (wiki, title) in enumerate(jobs, 1):
                if self.stop.is_set():
                    self.log("Stopped by user.")
                    break
                self.emit('progress', i - 1, total)

                def page_path(t):
                    return os.path.join(folder, wiki.name, safe_name(t) + ext)

                if not single and opts.skip_existing and os.path.exists(page_path(title)):
                    skipped += 1
                    continue

                self.log(f"[{i}/{total}] {title}")
                result = self.fetch_page(wiki, title)
                self.pause(opts.delay)
                if not result:
                    failed += 1
                    continue
                resolved, body, revid = result

                key = (wiki.origin, wiki.prefix, resolved)
                if key in seen:
                    self.log(f"  - '{resolved}' already collected (redirect), skipped.")
                    skipped += 1
                    continue
                seen.add(key)

                if fmt == 'xml':
                    block = page_to_xml(wiki, resolved, body, revid, with_wiki_attr=multi_wiki or not single)
                else:
                    block = page_to_txt(wiki, resolved, body, revid)

                if single:
                    fh.write(block)
                    fh.flush()
                else:
                    p = page_path(resolved)
                    if opts.skip_existing and os.path.exists(p):
                        skipped += 1
                        continue
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, 'w', encoding='utf-8') as f:
                        f.write(file_prefix(fmt, False) + block)
                saved += 1
        finally:
            if fh:
                fh.write(file_suffix(fmt, True))
                fh.close()
        self.emit('progress', total, total)
        self.log(f"\nDone. Saved {saved}, skipped {skipped}, failed {failed}.")
