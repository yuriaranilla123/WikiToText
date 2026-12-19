"""TXT / compact-XML output."""

import re
from datetime import datetime, timezone
from xml.sax.saxutils import escape as xml_escape, quoteattr

from .config import EXTRACTION_NOTE

_BAD_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')
_HEADING = re.compile(r'^(#{1,6}) (.+)$')


def _x(text):
    return xml_escape(_BAD_XML.sub('', text))


def _xa(text):
    return quoteattr(_BAD_XML.sub('', text))


def _stamp():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def file_prefix(fmt, single):
    if fmt == 'xml':
        head = '<?xml version="1.0" encoding="UTF-8"?>\n'
        if single:
            return head + f'<wiki_export note={_xa(EXTRACTION_NOTE)}>\n'
        return head + f'<!-- {EXTRACTION_NOTE.replace("--", "-")} -->\n'
    return f"# {EXTRACTION_NOTE}\n\n"


def file_suffix(fmt, single):
    return '</wiki_export>\n' if (fmt == 'xml' and single) else ''


def page_to_txt(wiki, title, body, revid=None, via=None, depth=0):
    rev = f"Revision: {revid} | " if revid else ""
    found = f"Found via: {via} (depth {depth})\n" if via else ""
    return (f"===== {title} =====\nSource: {wiki.page_url(title)}\n{found}"
            f"{rev}Retrieved: {_stamp()}\n\n{body}\n\n")


def page_to_xml(wiki, title, body, revid=None, with_wiki_attr=True, via=None, depth=0):
    """Compact XML: one <page>, one <section> per heading, plain text inside.
    Very few tags = very few tokens, but still unambiguous structure for an LLM."""
    attrs = f"title={_xa(title)}"
    if with_wiki_attr:
        attrs += f" wiki={_xa(wiki.name)}"
    attrs += f" url={_xa(wiki.page_url(title))}"
    if via:
        attrs += f" via={_xa(via)} depth={_xa(str(depth))}"
    if revid:
        attrs += f" rev={_xa(str(revid))}"
    attrs += f" retrieved={_xa(_stamp())}"
    out = [f"<page {attrs}>"]
    in_section = False
    for line in body.split('\n'):
        m = _HEADING.match(line)
        if m:
            if in_section:
                out.append("</section>")
            out.append(f"<section title={_xa(m.group(2))}>")
            in_section = True
        elif line.strip():
            out.append(_x(line))
    if in_section:
        out.append("</section>")
    out.append("</page>")
    return '\n'.join(out) + '\n'
