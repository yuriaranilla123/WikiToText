"""Rendered wiki HTML -> readable text.

Handles portable infoboxes, tables, lists, headings and tab/button groups
(Fandom `wds-tabber`, old `<tabber>`, and tabbed infobox sections).
"""

import contextvars
import difflib
import re
from dataclasses import replace

from bs4 import BeautifulSoup
from bs4.element import Comment, NavigableString, Tag

SKIP_SELECTORS = [
    'script', 'style', 'noscript', 'img', 'video', 'audio', 'iframe',
    '.mw-editsection', '.toc', '#toc', '.navbox', '.printfooter', '.catlinks',
    'sup.reference', 'ol.references', '.mw-references-wrap', '.reference', '.noprint',
    '.mw-empty-elt', '.pi-image', '.pi-media', '.pi-media-collection',
    # NOTE: galleries / thumbnails / figures are NOT removed any more. Their images are dropped
    # (see 'img'), but their captions - which often hold the real content and links - are kept.
    '.gallery-image-wrapper', '.wikia-gallery-caption:empty',
]

HEADINGS = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
BLOCK_TAGS = HEADINGS | {
    'p', 'div', 'section', 'article', 'aside', 'ul', 'ol', 'li', 'table', 'dl', 'dt', 'dd',
    'blockquote', 'pre', 'center', 'details', 'summary', 'tr', 'tbody', 'thead', 'figcaption',
}


# ---------- hyperlink support ----------

class LinkContext:
    """Tells the renderer what to do with <a> tags while one page is being converted."""

    def __init__(self, classify, include=True, collect=False):
        self.classify = classify        # href -> wiki.Link | None
        self.include = include          # write [text](url) into the text
        self.collect = collect          # remember links so the crawler can offer them
        self.found = {}                 # url -> Link (in order of appearance)

    def links(self):
        return list(self.found.values())


_LINKS = contextvars.ContextVar("wiki_links", default=None)


def _md_text(text):
    return text.replace('[', '(').replace(']', ')')


def _md_url(url):
    return url.replace('(', '%28').replace(')', '%29').replace(' ', '%20')


# ---------- small helpers ----------

def clean_lines(text):
    lines = []
    for ln in text.split('\n'):
        ln = re.sub(r'[ \t\r\f\v\u00a0\u200b]+', ' ', ln).strip()
        if ln:
            lines.append(ln)
    return lines


def inline_text(node):
    """Text of a node, keeping line breaks for <br> and block elements."""
    if isinstance(node, Comment):
        return ''
    if isinstance(node, NavigableString):
        return str(node)
    if not isinstance(node, Tag):
        return ''
    if node.name == 'br':
        return '\n'
    inner = ''.join(inline_text(c) for c in node.children)
    if node.name == 'a':
        ctx = _LINKS.get()
        text = ' '.join(inner.split())
        if ctx is not None and text and node.get('href'):
            link = ctx.classify(node['href'])
            if link:
                if ctx.collect and link.url not in ctx.found:
                    ctx.found[link.url] = replace(link, text=text)
                if ctx.include:
                    return f"[{_md_text(text)}]({_md_url(link.url)})"
        return inner
    if node.name in BLOCK_TAGS:
        return '\n' + inner + '\n'
    if node.name in ('td', 'th'):
        return inner + ' '
    return inner


def cell_text(node):
    return '; '.join(clean_lines(inline_text(node)))


def tidy(lines):
    result = []
    for ln in lines:
        ln = ln.rstrip()
        if not ln.strip():
            if result and result[-1] != '':
                result.append('')
            continue
        if result and result[-1] == ln:
            continue
        result.append(ln)
    while result and result[-1] == '':
        result.pop()
    return '\n'.join(result)


def new_lines_vs(previous, current):
    """Lines of `current` that were added or changed compared with `previous`.
    Uses a sequence diff, so a line only counts as 'unchanged' when it sits in the
    same place in the same context (unlike a global 'have I seen this line' check)."""
    sm = difflib.SequenceMatcher(None, previous, current, autojunk=False)
    result = []
    for tag, _i1, _i2, j1, j2 in sm.get_opcodes():
        if tag in ('replace', 'insert'):
            result.extend(current[j1:j2])
    return result


def find_tabs(el):
    """If `el` is a tab/button group, return (labels, content_elements), else None."""
    cls = set(el.get('class') or [])

    if 'wds-tabber' in cls:                                   # modern Fandom tabs
        ul = el.find('ul', class_='wds-tabs')
        labels = [li.get_text(' ', strip=True) for li in ul.find_all('li', recursive=False)] if ul else []
        contents = el.find_all('div', class_='wds-tab__content', recursive=False)
        if contents:
            return labels, contents

    if 'tabber' in cls:                                       # older <tabber> extension
        tabs = el.find_all('div', class_='tabbertab', recursive=False)
        if tabs:
            return [t.get('title') or t.get('data-title') or '' for t in tabs], tabs

    if (cls & {'pi-group', 'pi-section-wrapper', 'pi-section-container'}) \
            and el.find(class_='pi-section-tab') and el.find(class_='pi-section-content'):
        labels = [t.get_text(' ', strip=True) for t in el.select('.pi-section-tab')]   # infobox tabs
        return labels, el.select('.pi-section-content')

    return None


# ---------- renderer ----------

class Renderer:
    def __init__(self, full_tabs=False):
        self.full_tabs = full_tabs

    def render_children(self, parent, out):
        buf = []

        def flush():
            text = ''.join(buf)
            buf.clear()
            out.extend(clean_lines(text))

        for child in parent.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                buf.append(str(child))
            elif isinstance(child, Tag):
                if child.name in BLOCK_TAGS:
                    flush()
                    self.render_block(child, out)
                else:
                    buf.append(inline_text(child))
        flush()

    def render_list(self, el, out, depth=0):
        for li in el.find_all('li', recursive=False):
            own = ''.join(inline_text(c) for c in li.children
                          if not (isinstance(c, Tag) and c.name in ('ul', 'ol')))
            text = ' '.join(clean_lines(own))
            if text:
                out.append('  ' * depth + '- ' + text)
            for sub in li.find_all(['ul', 'ol'], recursive=False):
                self.render_list(sub, out, depth + 1)

    def render_table(self, el, out):
        caption = el.find('caption')
        if caption:
            cap = cell_text(caption)
            if cap:
                out.append(cap)
        for tr in el.find_all('tr'):
            if tr.find_parent('table') is not el:
                continue                      # row of a nested table
            cells = [cell_text(c) for c in tr.find_all(['th', 'td'], recursive=False)]
            while cells and not cells[-1]:
                cells.pop()
            if cells:
                out.append(' | '.join(cells))

    def render_tabs(self, labels, contents, out):
        rendered = []
        for i, content in enumerate(contents):
            label = labels[i] if i < len(labels) and labels[i] else f"Tab {i + 1}"
            lines = []
            self.render_children(content, lines)
            rendered.append((label, [l for l in lines if l.strip()]))

        previous, identical, first = [], [], True
        for label, lines in rendered:
            if not lines:
                continue
            if first or self.full_tabs:
                out.append('')
                out.append(f"[{label}]")
                out.extend(lines)
                first = False
            else:
                changed = new_lines_vs(previous, lines)
                if changed:
                    out.append('')
                    out.append(f"[{label}] (only what changed vs the previous tab)")
                    out.extend(changed)
                else:
                    identical.append(label)
            previous = lines
        if identical:
            out.append(f"(Tabs with identical info, not repeated: {', '.join(identical)})")
        out.append('')

    def render_block(self, el, out):
        name = el.name
        cls = set(el.get('class') or [])

        tabs = find_tabs(el)
        if tabs:
            self.render_tabs(tabs[0], tabs[1], out)
            return

        # ----- Fandom portable infobox pieces -----
        if name == 'aside' and 'portable-infobox' in cls:
            out.append('')
            self.render_children(el, out)
            out.append('')
            return
        if 'pi-title' in cls:
            out.append(f"[Infobox: {cell_text(el)}]")
            return
        if 'pi-header' in cls:
            text = cell_text(el)
            if text:
                out.append(f"-- {text} --")
            return
        if 'pi-data' in cls:
            label = el.select_one('.pi-data-label')
            value = el.select_one('.pi-data-value')
            l = cell_text(label) if label else ''
            v = cell_text(value) if value else ''
            if l and v:
                out.append(f"{l}: {v}")
            elif v or l:
                out.append(v or l)
            return
        if 'pi-smart-group' in cls:
            labels = [cell_text(x) for x in el.select('.pi-smart-data-label')]
            values = [cell_text(x) for x in el.select('.pi-smart-data-value')]
            for l, v in zip(labels, values):
                if l or v:
                    out.append(f"{l}: {v}" if l and v else (v or l))
            return

        # ----- galleries: one line of captions, e.g.  [Survivalist](url) | [Damned](url) -----
        if cls & {'wikia-gallery', 'gallery', 'mw-gallery-traditional'} and name in ('div', 'ul'):
            items = []
            for item in el.select('.wikia-gallery-item, .gallerybox'):
                cap = item.select_one('.lightbox-caption, .gallerytext')
                text = cell_text(cap) if cap else ''
                if text:
                    items.append(text)
            if items:
                out.append(' | '.join(items))
            return

        # ----- generic content -----
        if name in HEADINGS:
            text = cell_text(el)
            if text:
                out.append('')
                out.append('#' * int(name[1]) + ' ' + text)
        elif name in ('ul', 'ol'):
            self.render_list(el, out)
        elif name == 'table':
            self.render_table(el, out)
        elif name == 'dl':
            for child in el.find_all(['dt', 'dd'], recursive=False):
                text = cell_text(child)
                if text:
                    out.append(text if child.name == 'dt' else '  ' + text)
        elif name == 'pre':
            out.extend(l for l in el.get_text().split('\n') if l.strip())
        else:
            self.render_children(el, out)


def html_to_text(html, full_tabs=False, links=None):
    """`links` is an optional LinkContext (hyperlink output / link collection)."""
    token = _LINKS.set(links)
    try:
        return _html_to_text(html, full_tabs)
    finally:
        _LINKS.reset(token)


def _html_to_text(html, full_tabs):
    soup = BeautifulSoup(html, 'html.parser')
    for sel in SKIP_SELECTORS:
        for el in soup.select(sel):
            try:
                el.decompose()
            except Exception:
                pass
    out = []
    Renderer(full_tabs).render_children(soup, out)
    return tidy(out)


# ---------- fallback: raw wikitext (only used if the HTML API is blocked) ----------

def _template_params(match):
    parts = match.group(1).split('|')
    lines = [f"[{parts[0].strip()}]"]
    for part in parts[1:]:
        if '=' in part:
            k, _, v = part.partition('=')
            if k.strip() and v.strip():
                lines.append(f"  {k.strip()}: {v.strip()}")
        elif part.strip():
            lines.append(f"  - {part.strip()}")
    return '\n'.join(lines) if len(lines) > 1 else ''


def _wikitable(match):
    out = []
    for row in re.split(r'\n\|-', match.group(0)):
        cells = []
        for line in row.split('\n'):
            line = line.strip()
            if line.startswith('!'):
                cells.extend(p.strip() for p in line.lstrip('!').split('!!') if p.strip())
            elif line.startswith('|') and not line.startswith('|}'):
                content = line.lstrip('|').strip()
                if '|' in content:
                    content = content.split('|', 1)[-1]
                cells.extend(p.strip() for p in content.split('||') if p.strip())
        if cells:
            out.append(' | '.join(cells))
    return '\n'.join(out)


def clean_wikitext(text):
    text = re.sub(r'<!--.*?-->', '', text, flags=re.DOTALL)
    for _ in range(5):
        new = re.sub(r'\{\{([^{}]*)\}\}', _template_params, text, flags=re.DOTALL)
        if new == text:
            break
        text = new
    text = re.sub(r'\[\[(File|Image|Category):[^\]]*\]\]', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\[\[([^\]]+)\]\]', lambda m: m.group(1).split('|')[-1], text)
    text = re.sub(r'\{\|.*?\n\|\}', _wikitable, text, flags=re.DOTALL)
    text = re.sub(r"'''+", "", text)
    text = BeautifulSoup(text, "html.parser").get_text()
    return '\n'.join(l.strip() for l in text.splitlines() if l.strip())
