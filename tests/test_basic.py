import os
import sys
import tempfile
import threading
import unittest
import xml.dom.minidom as minidom

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wiki_to_text.config import Options
from wiki_to_text.formats import page_to_xml
from wiki_to_text.parser import LinkContext, html_to_text
from wiki_to_text.scraper import Page, Scraper, retry_wait
from wiki_to_text.wiki import Link, LinkError, Wiki, classify_href, parse_link, safe_name

TABS = ('<div class="wds-tabber"><ul class="wds-tabs"><li>Normal</li><li>Hard</li><li>Master</li></ul>'
        '<div class="wds-tab__content"><p>Cooldown: 5</p><p>Damage: 100</p></div>'
        '<div class="wds-tab__content"><p>Cooldown: 5</p><p>Damage: 150</p></div>'
        '<div class="wds-tab__content"><p>Cooldown: 5</p><p>Damage: 150</p></div></div>')


class Parser(unittest.TestCase):
    def test_tabs_only_show_changes(self):
        t = html_to_text(TABS)
        self.assertEqual(t.count("Cooldown: 5"), 1)
        self.assertIn("Damage: 150", t)
        self.assertIn("identical info, not repeated: Master", t)

    def test_full_tabs(self):
        self.assertEqual(html_to_text(TABS, full_tabs=True).count("Cooldown: 5"), 3)

    def test_infobox_and_table(self):
        html = ('<aside class="portable-infobox"><h2 class="pi-title">Boss</h2>'
                '<div class="pi-data"><h3 class="pi-data-label">HP</h3><div class="pi-data-value">99</div></div></aside>'
                '<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2<br>3</td></tr></table>')
        t = html_to_text(html)
        self.assertIn("[Infobox: Boss]", t)
        self.assertIn("HP: 99", t)
        self.assertIn("1 | 2; 3", t)


class Links(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_link("https://tdx.fandom.com/wiki/Calamity_Boss#x"),
                         ("https://tdx.fandom.com", "", "Calamity Boss"))
        self.assertEqual(parse_link("https://x.fandom.com/es/wiki/Foo")[1], "/es")
        self.assertEqual(parse_link("tdx.fandom.com")[2], None)

    def test_rejects_unsafe(self):
        for bad in ("http://localhost/wiki/A", "http://127.0.0.1/wiki/A", "http://192.168.1.5/wiki/A",
                    "ftp://example.com/wiki/A", "file:///etc/passwd"):
            with self.assertRaises(LinkError):
                parse_link(bad)


class Galleries(unittest.TestCase):
    """Markup copied from the Decaying Winter perks page (Fandom <gallery>)."""
    wiki = Wiki("https://rblx-decaying-winter.fandom.com", "")
    html = (
        '<h3><span class="mw-headline">Basic Perks</span></h3><p>Multi-purpose perks.</p>'
        '<div id="gallery-0" class="wikia-gallery wikia-gallery-caption-below wikia-gallery-position-left">'
        '<div class="wikia-gallery-caption"></div>'
        '<div class="wikia-gallery-item"><div class="thumb"><div class="gallery-image-wrapper accent" id="Survivalist">'
        '<a class="image link-internal" href="/wiki/Survivalist"><img src="x.png"></a></div></div>'
        '<div class="lightbox-caption"><a href="/wiki/Survivalist" title="Survivalist">Survivalist</a></div></div>'
        '<div class="wikia-gallery-item"><div class="thumb"><div class="gallery-image-wrapper accent" id="Damned">'
        '<a class="image link-internal" href="/wiki/Damned" title="Damned (24 KB)"><img src="y.png"></a></div></div>'
        '<div class="lightbox-caption"><a href="/wiki/Damned" title="Damned">Damned</a></div></div></div>'
        '<h3><span class="mw-headline">Frontline Perks</span></h3>'
        '<div class="wikia-gallery"><div class="wikia-gallery-item"><div class="thumb"><img src="z.png"></div>'
        '<div class="lightbox-caption"><a href="/wiki/Drifter">Drifter</a> (Unlockable)</div></div></div>')

    def ctx(self, include=True):
        return LinkContext(lambda h: classify_href(h, self.wiki.origin + "/", self.wiki), include, True)

    def test_gallery_captions_and_links_are_kept(self):
        c = self.ctx()
        t = html_to_text(self.html, links=c)
        self.assertIn("[Survivalist](https://rblx-decaying-winter.fandom.com/wiki/Survivalist) | "
                      "[Damned](https://rblx-decaying-winter.fandom.com/wiki/Damned)", t)
        self.assertIn("[Drifter](https://rblx-decaying-winter.fandom.com/wiki/Drifter) (Unlockable)", t)
        self.assertNotIn("x.png", t)
        self.assertEqual([l.title for l in c.links()], ["Survivalist", "Damned", "Drifter"])   # crawler sees them

    def test_gallery_without_links_still_shows_names(self):
        t = html_to_text(self.html, links=self.ctx(include=False))
        self.assertIn("Survivalist | Damned", t)

    def test_standard_mediawiki_gallery_and_figure_captions(self):
        html = ('<ul class="gallery mw-gallery-traditional"><li class="gallerybox"><div class="thumb"><img src="a"></div>'
                '<div class="gallerytext"><p>Alpha</p></div></li><li class="gallerybox"><div class="gallerytext">'
                '<p>Beta</p></div></li></ul><figure class="thumb"><a href="/wiki/F"><img src="q"></a>'
                '<figcaption>A caption</figcaption></figure>')
        t = html_to_text(html)
        self.assertIn("Alpha | Beta", t)
        self.assertIn("A caption", t)


class Names(unittest.TestCase):
    def test_windows_reserved_and_illegal(self):
        self.assertEqual(safe_name("Con"), "_Con")
        self.assertEqual(safe_name("nul.txt"), "_nul.txt")
        self.assertEqual(safe_name('A: B/C?'), "A_ B_C_")
        self.assertEqual(safe_name("Console"), "Console")


class Output(unittest.TestCase):
    def test_xml_well_formed(self):
        w = Wiki("https://tdx.fandom.com", "")
        x = page_to_xml(w, 'A "B" & C', "Intro <x>\n## Sec\nline & more", 12)
        minidom.parseString(x)

    def test_retry_after(self):
        class R:  # minimal response stub
            headers = {"Retry-After": "7"}
        self.assertEqual(retry_wait(R(), 1), 7.0)

    def test_single_and_files_valid(self):
        w = Wiki("https://tdx.fandom.com", "")

        class S(Scraper):
            def fetch_page(self, wiki, t):
                return Page(t, "Intro\n## A\nx", 1)
        d = tempfile.mkdtemp()
        for out in ("single", "files"):
            S(lambda *a: None, threading.Event(), Options(fmt="xml", delay=0)).process(
                [(w, "A"), (w, "B")], d, out, "t")
        for root, _, files in os.walk(d):
            for n in files:
                minidom.parse(os.path.join(root, n))


class Hyperlinks(unittest.TestCase):
    wiki = Wiki("https://x.fandom.com", "")
    html = ('<p>See <a href="/wiki/Survivalist">Survivalist</a>, <a href="/wiki/Damned_(perk)">Damned</a>, '
            '<a href="https://other.fandom.com/wiki/Foo">Foo</a>, <a href="https://example.com/a?b=1">site</a>, '
            '<a href="/wiki/Nope?action=edit&redlink=1">Nope</a> and <a href="#top">top</a>.</p>')

    def ctx(self, include=True, collect=True):
        return LinkContext(lambda h: classify_href(h, self.wiki.origin + "/", self.wiki), include, collect)

    def test_links_written_as_markdown(self):
        t = html_to_text(self.html, links=self.ctx())
        self.assertIn("[Survivalist](https://x.fandom.com/wiki/Survivalist)", t)
        self.assertIn("[Damned](https://x.fandom.com/wiki/Damned_%28perk%29)", t)
        self.assertIn("[site](https://example.com/a?b=1)", t)
        self.assertNotIn("[Nope]", t)      # red link
        self.assertNotIn("[top]", t)       # same-page anchor

    def test_links_off_keeps_plain_text_but_can_still_collect(self):
        c = self.ctx(include=False)
        t = html_to_text(self.html, links=c)
        self.assertNotIn("](", t)
        self.assertIn("Survivalist", t)
        kinds = {l.text: l.kind for l in c.links()}
        self.assertEqual(kinds, {"Survivalist": "internal", "Damned": "internal", "Foo": "wiki", "site": "external"})

    def test_no_context_means_plain_text(self):
        self.assertNotIn("](", html_to_text(self.html))


class Crawl(unittest.TestCase):
    """perks -> survivalist -> (damned, equipment); damned also linked from perks."""
    wiki = Wiki("https://x.fandom.com", "")
    graph = {"Perks": ["Survivalist", "Damned"], "Survivalist": ["Damned", "Equipment", "Perks"],
             "Damned": [], "Equipment": ["Deep"], "Deep": []}

    def run_crawl(self, answers, depth, max_pages=100):
        graph, wiki = self.graph, self.wiki
        asked = []

        class S(Scraper):
            def fetch_page(self, w, t):
                links = [Link(f"https://x.fandom.com/wiki/{n}", "internal", n, n) for n in graph[t]]
                return Page(t, f"body of {t}", 1, links)

            def resolve_titles(self, w, titles):
                return {t: (t, True) for t in titles}

        def ask(info):
            asked.append((info["page"], info["title"]))
            return answers.get(info["title"], "y")

        opts = Options(fmt="txt", delay=0, crawl=True, depth=depth, max_pages=max_pages)
        d = tempfile.mkdtemp()
        s = S(lambda *a: None, threading.Event(), opts, ask=ask)
        s.crawl_enabled = True
        s.process([(wiki, "Perks")], d, "single", "t")
        with open(os.path.join(d, os.listdir(d)[0]), encoding="utf-8") as fh:
            text = fh.read()
        return asked, [l[6:-6] for l in text.splitlines() if l.startswith("=====")]

    def test_depth_0_asks_nothing(self):
        asked, pages = self.run_crawl({}, 0)
        self.assertEqual((asked, pages), ([], ["Perks"]))

    def test_depth_1_only_direct_links_and_no_duplicates(self):
        asked, pages = self.run_crawl({}, 1)
        self.assertEqual(pages, ["Perks", "Survivalist", "Damned"])
        self.assertEqual([a[1] for a in asked], ["Survivalist", "Damned"])

    def test_depth_2_follows_links_inside_accepted_pages(self):
        asked, pages = self.run_crawl({}, 2)
        self.assertEqual(pages, ["Perks", "Survivalist", "Damned", "Equipment"])   # Deep is depth 3; Damned/Perks not re-asked
        self.assertIn(("Survivalist", "Equipment"), asked)
        self.assertNotIn(("Survivalist", "Damned"), asked)

    def test_no_and_never(self):
        asked, pages = self.run_crawl({"Survivalist": "n", "Damned": "x"}, 2)
        self.assertEqual(pages, ["Perks"])

    def test_never_is_remembered_on_other_pages(self):
        asked, pages = self.run_crawl({"Damned": "x"}, 2)
        self.assertEqual(pages, ["Perks", "Survivalist", "Equipment"])
        self.assertEqual([a for a in asked if a[1] == "Damned"], [("Perks", "Damned")])

    def test_yes_to_all_and_no_to_all(self):
        asked, pages = self.run_crawl({"Survivalist": "ya"}, 1)
        self.assertEqual(pages, ["Perks", "Survivalist", "Damned"])
        self.assertEqual(len(asked), 1)                      # Damned was auto-accepted
        asked, pages = self.run_crawl({"Survivalist": "na"}, 1)
        self.assertEqual(pages, ["Perks"])

    def test_max_pages(self):
        _, pages = self.run_crawl({}, 2, max_pages=2)
        self.assertEqual(pages, ["Perks", "Survivalist"])


if __name__ == "__main__":
    unittest.main()
