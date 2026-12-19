"""Link parsing, URL safety checks and the Wiki object."""

import ipaddress
import re
import socket
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse, unquote, quote, parse_qs, urljoin


class LinkError(ValueError):
    pass


_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                     *(f"LPT{i}" for i in range(1, 10))}


def safe_name(s, maxlen=150):
    """File-name safe on Windows, macOS and Linux."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', s).strip(' .')
    if s.split('.')[0].upper() in _WINDOWS_RESERVED:     # e.g. a page called "Con" or "Nul"
        s = '_' + s
    return s[:maxlen] or 'untitled'


def _is_blocked_ip(ip):
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified)


def validate_host(host):
    """Reject localhost / private-network targets (cheap, no DNS)."""
    h = (host or '').strip('[]').lower()
    if not h:
        raise LinkError("That link has no website address.")
    if h == 'localhost' or h.endswith(('.local', '.internal', '.localhost')):
        raise LinkError(f"'{h}' is a local address, not a public wiki.")
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return                                  # not an IP literal -> fine
    if _is_blocked_ip(ip):
        raise LinkError(f"'{h}' is a private/local network address, not a public wiki.")


def ensure_public_host(host):
    """DNS check: the name must not resolve to a private/local address."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return                                  # can't resolve: the request itself will fail with a clear error
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if _is_blocked_ip(ip):
            raise LinkError(f"'{host}' points to a private/local network address.")


def parse_link(raw):
    """Returns (origin, path_prefix, title_or_None) for any wiki page link."""
    raw = raw.strip()
    m = re.match(r'^([a-zA-Z][a-zA-Z0-9+.-]*)://', raw)
    if m and m.group(1).lower() not in ('http', 'https'):
        raise LinkError(f"Only http/https links are allowed (got '{m.group(1)}').")
    if not m:
        raw = 'https://' + raw
    p = urlparse(raw)
    validate_host(p.hostname)
    origin = f"{p.scheme}://{p.netloc}"
    path = p.path
    title, prefix = None, ''

    if '/wiki/' in path:
        prefix, _, t = path.partition('/wiki/')
        title = unquote(t)
    elif path.endswith('index.php'):
        prefix = path[:-len('index.php')].rstrip('/')
        q = parse_qs(p.query)
        if 'title' in q:
            title = q['title'][0]
    else:
        seg = path.strip('/')
        if p.netloc.lower().endswith('fandom.com') and re.fullmatch(r'[a-z]{2}(-[a-z]{2,4})?', seg):
            prefix = '/' + seg          # language wikis such as fandom.com/es

    title = title.replace('_', ' ').strip() if title else None
    return origin, prefix, (title or None)


@dataclass
class Link:
    url: str
    kind: str                       # 'internal' (same wiki) | 'wiki' (another wiki) | 'external'
    title: Optional[str] = None     # page title for internal / wiki links
    text: str = ''


def classify_href(href, base_url, wiki):
    """Turn an <a href> into a Link (or None for anchors, edit links, mailto:, ...)."""
    href = (href or '').strip()
    if not href or href.startswith('#') or href.lower().startswith(('javascript:', 'mailto:', 'tel:', 'data:')):
        return None
    url = urljoin(base_url, href)
    p = urlparse(url)
    if p.scheme not in ('http', 'https') or not p.netloc:
        return None
    q = p.query.lower()
    if 'redlink=1' in q or 'action=edit' in q or 'action=history' in q:
        return None                                   # link to a page that doesn't exist / edit pages
    try:
        origin, prefix, title = parse_link(url)
    except LinkError:
        return Link(url, 'external')
    if not title:
        return Link(url, 'external')
    same = urlparse(origin).netloc.lower() == urlparse(wiki.origin).netloc.lower() and prefix == wiki.prefix
    return Link(url, 'internal' if same else 'wiki', title)


class Wiki:
    def __init__(self, origin, prefix):
        self.origin, self.prefix = origin, prefix
        self.api = None
        self.mainpage = None
        self.ns_prefixes = set()        # lower-case names of non-article namespaces (File, Talk, ...)
        host = urlparse(origin).netloc.lower()
        for suffix in ('.fandom.com', '.wikia.com', '.wikia.org'):
            if host.endswith(suffix):
                host = host[:-len(suffix)]
                break
        self.name = safe_name(host + (('_' + prefix.strip('/').replace('/', '_')) if prefix else ''))

    def page_url(self, title):
        return f"{self.origin}{self.prefix}/wiki/" + quote(title.replace(' ', '_'), safe="/:@!$&'()*+,;=~-._")
