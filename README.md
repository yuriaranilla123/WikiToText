# Wiki to Text

Turn pages from **any Fandom wiki (and most other MediaWiki sites)** into clean, compact **text or XML** that is easy to feed to an LLM.

It reads the wiki's *rendered* pages through the public MediaWiki API, so infoboxes, tables, lists, headings, galleries and **tabbed stats** (Normal / Hard / Phase 1 / Phase 2 ...) come out as readable text instead of raw HTML or template soup. It also keeps the **hyperlinks**, and can optionally follow them for you, one question at a time.

> Not affiliated with Fandom. Wiki text is usually licensed (Fandom: CC BY-SA). Keep attribution if you republish it.

![Wiki to Text window, dark theme, after scraping a Perks page](docs/images/window-scrape-dark.png)

## Contents
[Features](#features) - [Download](#download-windows-no-python-needed) - [Use](#use) - [Output](#output) - [Updates](#updates) - [Build / publish](#building-the-exe-yourself) - [Limitations](#limitations) - [Project layout](#project-layout)

## Features

- **Two modes**
  - **All Articles** - paste any link from a wiki; every article of *that wiki only* is saved. Other wikis are never touched.
  - **Individual Pages** - add as many page links as you like (even from different wikis), press Start. Only those pages are saved, unless you switch on link crawling (below).
- **Hyperlinks** (Options tab, or `--no-links` / `--crawl` on the command line)
  - *Include hyperlinks* (on by default): links are written as `[Survivalist](https://.../wiki/Survivalist)` instead of losing the address.
  - *Crawl and scrape hyperlinks* (Individual Pages mode, off by default): after each page it asks about every linked article - **y** yes, **n** no, **x** never (don't offer that page again this run), plus *yes / no to all on this page* and *stop*.
  - **Depth** controls how far it goes: `0` = only your page(s), `1` = the pages they link to, `2` = the links inside those, and so on. **Max pages** caps the total.
  - Pages are never scraped twice, redirects are followed, and pages that don't exist or aren't articles (File:, Talk:, ...) are never offered.
  - It stays on the same wiki unless you tick *Also offer links to OTHER wikis* (it still asks first). Non-wiki websites are never crawled; their URL just stays in the text.
  - Pages reached through a link are tagged `via="Perks" depth="1"` so a reader can see how they were found.
- **Galleries and captions are kept.** Images are dropped, but gallery / thumbnail captions (often a list of perks, items, characters, ...) are written as one line: `[Survivalist](...) | [Damned](...)`.
- **Tabs / buttons:** each tab is saved under its own name. Later tabs only list what *changed* compared with the previous tab, so nothing is pasted twice. Tick *Keep every tab in full* for everything.
- **Automatic formatting:** TXT or compact XML (few tags, few tokens). Every page records its source URL, revision ID and retrieval time.
- **Window or command line.** The window follows your system's dark / light mode (or pick one) and **remembers all your settings** - they are saved as you change them and when you close it.
- **Polite:** sequential requests, 1 s delay, honours `Retry-After` and MediaWiki `maxlag`, identifiable User-Agent (add your contact in Options), refuses redirects to other sites and local / private addresses.
- **Resumable:** per-page output skips pages that are already saved.
- **Updates:** checks GitHub Releases and asks before updating (see [Updates](#updates)).

## Download (Windows, no Python needed)

Go to the [**Releases** page](https://github.com/yuriaranilla123/WikiToText/releases) and download `WikiToText.exe` (the window). `WikiToText-cli.exe` is the command-line version. Both are single files you can put anywhere.

Windows may show a "SmartScreen / unknown publisher" warning because the file isn't code-signed - choose *More info -> Run anyway*.

On first launch it asks whether to create a **WikiToTextOutput** folder, and you choose where. You can create another one any time with the **Create WikiToTextOutput folder...** button.

### Install from source

```
pip install -r requirements.txt
```
Python 3.9+. Tkinter (for the window) comes with the normal Windows / macOS installers; on Debian / Ubuntu run `sudo apt install python3-tk`. Without Tkinter the command line still works.

## Use

Window:
```
py fandom_to_text.py          (macOS / Linux: python3 fandom_to_text.py)
```
1. **Scrape** tab: pick *All Articles* or *Individual Pages*, paste link(s), choose the save folder.
2. **Options** tab: file format (TXT / XML), one file per page or one combined file, hyperlinks and crawling, namespaces, your contact, theme, updates.
3. Press **Start**. **Stop** ends it after the current page.

![Options tab, dark theme](docs/images/window-options-dark.png)

The window follows your system's dark / light mode (or pick one in Extras):

![Options tab, light theme](docs/images/window-options-light.png)

Command line:
```
py fandom_to_text.py all https://tdx.fandom.com/wiki/Calamity --format xml --out D:\Wikis
py fandom_to_text.py pages https://tdx.fandom.com/wiki/Calamity https://tdx.fandom.com/wiki/Malory -f xml
py fandom_to_text.py pages --file links.txt
py fandom_to_text.py pages https://x.fandom.com/wiki/Perks --crawl --depth 1 --max-pages 50
py fandom_to_text.py update
py fandom_to_text.py all --help
```

| Flag | Meaning |
| --- | --- |
| `-o`, `--out` | Folder to save into (default: the folder chosen in the window, otherwise `./WikiToTextOutput`) |
| `-f`, `--format` | `txt` or `xml` |
| `--output` | `auto`, `files` (one per page) or `single` (one combined file) |
| `--no-links` | Don't write hyperlinks as `[text](url)` |
| `--crawl`, `--depth N`, `--max-pages N`, `--other-wikis` | Link crawling (`pages` command) |
| `--full-tabs` | Keep every tab in full |
| `--no-skip` | Re-download pages that already exist |
| `--namespaces 0,14` | Which namespaces *All Articles* covers (0 = articles, 14 = categories, 10 = templates) |
| `--contact you@example.com` | Added to the User-Agent (polite) |
| `--delay 1.0` | Seconds between pages |
| `--version`, `--no-update-check` | Show the version / skip the startup update check |

## Output

*Auto* means: **All Articles** -> one file per page (`WikiToTextOutput/<wiki>/<Page>.xml`), **Individual Pages** -> one combined file (`<wiki>_selection_<date>.xml`). You can force either.

Each run drops its file(s) into your **WikiToTextOutput** folder:

![The WikiToTextOutput folder containing the combined XML file](docs/images/output-folder.png)

A real result - the Perks page of a Fandom wiki, with every perk in the galleries kept as a link:

![XML output: sections, gallery captions as links](docs/images/xml-output-sample.png)

The structure looks like this (shortened):
```xml
<page title="Perks" url="https://x.fandom.com/wiki/Perks" rev="11576" retrieved="2026-12-19T09:47:29Z">
<section title="Basic Perks">
Multi-purpose perks with no special abilities or items.
[Survivalist](https://x.fandom.com/wiki/Survivalist) | [Damned](https://x.fandom.com/wiki/Damned)
</section>
</page>
<page title="Survivalist" url="https://x.fandom.com/wiki/Survivalist" via="Perks" depth="1" rev="..." retrieved="...">
...
</page>
```
Each file starts with a note that it is a text extraction, not a backup.

## Updates

The program checks GitHub for a newer **Release** (at most once a day) and **asks before doing anything**: *Update now / Later / Skip this version*. Turn the check off in Options -> Extras, run it on demand with **Check now** (window) or `py fandom_to_text.py update` (command line), or skip the startup check with `--no-update-check`.

- **Windows .exe:** downloads the new exe, verifies its size and SHA-256 checksum, then swaps it in as soon as the program closes and restarts it. It works even if you renamed the file, and replaces *that* file. If anything fails, nothing is changed.
- **Running the `.py` files from a git clone:** runs `git pull`.
- **Running the `.py` files without git** (for example from a downloaded zip): downloads the release's source code and copies the program files over the old ones. Every changed file is first saved in `.update_backup/v<old version>/`, your own files are left alone, and everything is rolled back if the new code doesn't compile. Restart the program afterwards. (Source downloads come from github.com over HTTPS but have no checksum.)
- **Anything else** (a packaged program on macOS / Linux, or a release without the expected `.exe` files): opens the release page and tells you why.

If you start the program with `py fandom_to_text.py` you are running the source, not the `.exe` - the two update differently, as described above.

Settings live in `~/.wiki_to_text_config.json` and survive updates. Builds older than v1.1.2 can't detect updates (their update address was malformed) - install v1.1.2 or newer once by hand.

### For maintainers: publishing an update
1. `GITHUB_REPO` in `wiki_to_text/config.py` points at your repository. The short form (`owner/repo`) and the full GitHub link both work.
2. Bump `__version__` in `wiki_to_text/__init__.py`, commit and push.
3. Push a tag with the same number: `git tag vX.Y.Z && git push origin vX.Y.Z`. The workflow runs the tests, builds both exes and publishes them to a Release; users are then offered the update. (It refuses a tag that doesn't match `__version__`.)

A release that doesn't carry the `.exe` files is **not offered** to people running the `.exe` (so a failed or still-running build can't send anyone to a dead end).

**Release has no `.exe` attached?** Open the repository's **Actions** tab, click the run for your tag and read the first red step. Typical causes: the tag doesn't match `__version__` (fix the version, then publish a *new* tag - a tag can't be re-used once the release exists), or a test failed. Pushing the same tag again does nothing; delete the empty release and tag first, or just publish the next version number.

Plain commits don't notify users, because there is no new `.exe` until a Release is built. The repository must be **public**, because the update check is anonymous.

### Building the .exe yourself
- **Automatically:** push a tag as above, or run *Build Windows exe* from the GitHub *Actions* tab.
- **Locally on Windows:** double-click `build_exe.bat` (it installs `requirements-build.txt`, which pins `setuptools<81` because newer versions break PyInstaller with *No module named 'pkg_resources'*). `WikiToText.exe` and `WikiToText-cli.exe` appear right in the project folder. They are git-ignored.

## Limitations

This is a **text extraction**, not a backup. It skips images / media, page history and (by default) everything outside normal articles. For full wiki preservation use a tool such as [WikiTeam3](https://github.com/saveweb/wikiteam3).

- Content that only appears after JavaScript runs, or tab systems built from custom templates, may not be captured.
- If a wiki blocks the HTML API, it falls back to raw wikitext, which is less accurate and has no hyperlinks.
- A wiki that blocks automated access is not bypassed; the program just reports that it couldn't fetch the page.
- Link crawling needs your answers, so it is meant for small, hand-picked collections rather than whole wikis (use *All Articles* for those).

## Project layout

```
fandom_to_text.py        launcher (window with no arguments, command line with arguments)
wiki_to_text/
  parser.py              rendered HTML -> readable text (infoboxes, tables, tabs, galleries, links)
  scraper.py             API requests, retries, crawling, writing files
  wiki.py                link parsing, safety checks, file names
  formats.py             TXT / XML output
  updater.py             update check and self-update
  gui.py  cli.py         the window and the command line
  theme.py  config.py    dark / light theme, settings
docs/images/             screenshots used in this README
tests/                   python -m unittest discover tests
build_exe.bat            local Windows build
.github/workflows/       automatic exe build + Release
```

## License

MIT - see [LICENSE](LICENSE).
