"""Settings shared by the GUI and the CLI."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

CONFIG_PATH = Path.home() / ".wiki_to_text_config.json"
OUTPUT_FOLDER_NAME = "WikiToTextOutput"

# Where updates come from. Either "owner/repo" or the full GitHub link works.
GITHUB_REPO = "https://github.com/yuriaranilla123/WikiToText"
UPDATE_CHECK_INTERVAL_HOURS = 24

REQUEST_DELAY_SECONDS = 1.0     # polite pause between pages
MAX_RETRIES = 3
MAXLAG = 5                      # MediaWiki: back off when the wiki's servers are lagging

EXTRACTION_NOTE = ("Text extraction of rendered wiki pages. NOT a full backup: "
                   "no images, no page history, no non-article namespaces unless selected.")


@dataclass
class Options:
    fmt: str = "txt"                 # "txt" | "xml"
    output: str = "auto"             # "auto" | "files" | "single"
    skip_existing: bool = True
    full_tabs: bool = False          # keep every tab in full instead of diffing
    namespaces: tuple = (0,)         # 0 = normal articles
    delay: float = REQUEST_DELAY_SECONDS
    contact: str = ""                # optional email/URL sent in the User-Agent
    include_links: bool = True       # write links as [text](url)
    crawl: bool = False              # offer to scrape linked pages (Individual Pages mode)
    depth: int = 1                   # 0 = only the starting page(s)
    max_pages: int = 100             # cap on pages collected by crawling
    cross_wiki: bool = False         # also offer links that point to OTHER wikis


def parse_namespaces(text):
    try:
        nums = tuple(int(x) for x in text.replace(" ", "").split(",") if x != "")
    except ValueError:
        raise ValueError("Namespaces must be numbers separated by commas, e.g. 0,14")
    return nums or (0,)


def user_agent(contact):
    base = "WikiToText/1.0 (personal archiving tool"
    return base + (f"; contact: {contact})" if contact else ")")


def load_config():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg):
    """Atomic write, so a crash or power cut can never leave a half-written settings file."""
    try:
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_PATH)
    except Exception:
        pass
