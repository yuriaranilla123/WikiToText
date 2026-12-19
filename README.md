# Wiki to Text

Turn pages from **any Fandom wiki (and most other MediaWiki sites)** into clean, compact **text or XML** that is easy to feed to an LLM.

It reads the wiki's *rendered* pages through the public MediaWiki API, so infoboxes, tables, lists, headings and **tabbed stats** (Normal / Hard / Phase 1 / Phase 2 ...) come out as readable text instead of raw HTML or template soup.

> Not affiliated with Fandom. Wiki text is usually licensed (Fandom: CC BY-SA). Keep attribution if you republish it.

## Features

- **Two modes**
  - **All Articles** - paste any link from a wiki; every article of *that wiki only* is saved. Other wikis are never touched.
  - **Individual Pages** - add as many page links as you like (even from different wikis), press Start. Nothing is crawled.
- **Hyperlinks** (Options tab / `--no-links`, `--crawl`):
  - *Include hyperlinks*: links are written as `[Survivalist](https://.../wiki/Survivalist)` instead of losing the address.
  - *Crawl and scrape hyperlinks* (Individual Pages mode): after each page it asks about every linked article - **y** yes, **n** no, **x** never (don't offer that page again this run), plus *yes/no to all on this page*. **Depth** controls how far it goes: 0 = only your page(s), 1 = pages they link to, 2 = links inside those, and so on. Pages are never scraped twice, redirects and non-existent pages are filtered out, and **Max pages** caps the total.
  - Stays on the same wiki unless you tick *Also offer links to OTHER wikis* (it still asks first). Non-wiki websites are never crawled; their URL just stays in the text.
  - Accepted pages are tagged `via="Perks" depth="1"` so a reader can see how they were reached.
- **Tabs / buttons:** each tab is saved under its own name. Later tabs only list what *changed* compared with the previous tab (no repeated page). Tick "Keep every tab in full" if you want everything.
- **Automatic formatting:** TXT or compact XML (few tags, few tokens). Every page records its source URL, revision ID and retrieval time.
- **Window or command line.** The window follows your system's dark / light mode.
- **Polite:** sequential requests, 1 s delay, honours `Retry-After` and MediaWiki `maxlag`, identifiable User-Agent, refuses redirects to other sites and local/private addresses.
- **Resumable:** per-page output skips pages already saved.

## Download (Windows, no Python needed)

Go to the **Releases** page and download `WikiToText.exe` (the window). `WikiToText-cli.exe` is the command-line version.
Windows may show a "SmartScreen / unknown publisher" warning because the file isn't code-signed - choose *More info -> Run anyway*.

On first launch it asks whether to create a **WikiToTextOutput** folder, and you choose where. You can create another one any time with the **Create WikiToTextOutput folder...** button.

### Building the .exe yourself
- **Automatically:** push a tag like `v1.0.0` (or run *Build Windows exe* from the GitHub *Actions* tab). It builds both exes and attaches them to the Release.
- **Locally on Windows:** double-click `build_exe.bat` (it installs `requirements-build.txt`, which pins `setuptools<81` because newer versions break PyInstaller with *No module named 'pkg_resources'*); `WikiToText.exe` and `WikiToText-cli.exe` appear right in the project folder, next to `fandom_to_text.py`. They are standalone, so you can also move them anywhere. (They are git-ignored, so they won't be committed.)

## Install from source

```
pip install -r requirements.txt
```
Python 3.9+ (Tkinter is included with the normal Windows/macOS installers).

## Use

Window:
```
py fandom_to_text.py
```

Command line:
```
py fandom_to_text.py all https://tdx.fandom.com/wiki/Calamity --format xml --out D:\Wikis
py fandom_to_text.py pages https://tdx.fandom.com/wiki/Calamity https://tdx.fandom.com/wiki/Malory -f xml
py fandom_to_text.py pages --file links.txt
py fandom_to_text.py pages https://x.fandom.com/wiki/Perks --crawl --depth 1 --max-pages 50
py fandom_to_text.py all --help
```
If you don't pass `--out`, it uses the folder chosen in the window, otherwise `./WikiToTextOutput`.
Useful flags: `--output files|single`, `--full-tabs`, `--no-skip`, `--namespaces 0,14`, `--contact you@example.com`.

## What it is *not*

This is a **text extraction**, not a backup. It skips images/media, page history and (by default) everything outside normal articles. For full wiki preservation use a tool such as [WikiTeam3](https://github.com/saveweb/wikiteam3).

Limitations: content that only appears after JavaScript runs, or tab systems built from custom templates, may not be captured.

## Tests

```
python -m unittest discover tests
```

## License

MIT - see [LICENSE](LICENSE).
