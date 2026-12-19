import os
import sys
import tempfile
import threading
import unittest
import xml.dom.minidom as minidom

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wiki_to_text.config import Options
from wiki_to_text.formats import page_to_xml
from wiki_to_text.parser import html_to_text
from wiki_to_text.scraper import Scraper, retry_wait
from wiki_to_text.wiki import LinkError, Wiki, parse_link, safe_name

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
                return t, "Intro\n## A\nx", 1
        d = tempfile.mkdtemp()
        for out in ("single", "files"):
            S(lambda *a: None, threading.Event(), Options(fmt="xml", delay=0)).process(
                [(w, "A"), (w, "B")], d, out, "t")
        for root, _, files in os.walk(d):
            for n in files:
                minidom.parse(os.path.join(root, n))


if __name__ == "__main__":
    unittest.main()
