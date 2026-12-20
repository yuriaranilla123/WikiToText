"""Command-line interface (same engine as the GUI)."""

import argparse
import os
import signal
import sys
import threading
import time

from . import __version__

from .config import (OUTPUT_FOLDER_NAME, UPDATE_CHECK_INTERVAL_HOURS, Options, load_config, parse_namespaces,
                     save_config)
from .scraper import Scraper
from .updater import check_for_update, perform_update, repo_configured


def build_parser():
    p = argparse.ArgumentParser(
        prog="fandom_to_text",
        description="Turn wiki pages into clean text/XML. Run with no arguments to open the window.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--no-update-check", action="store_true", help="don't look for a newer version at startup")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("update", help="check for a newer version and (if you agree) install it")

    def common(sp):
        sp.add_argument("-o", "--out", default=None,
                        help=f"folder to save into (default: the folder chosen in the window, otherwise ./{OUTPUT_FOLDER_NAME})")
        sp.add_argument("-f", "--format", choices=("txt", "xml"), default="txt")
        sp.add_argument("--output", choices=("auto", "files", "single"), default="auto",
                        help="one file per page, or one combined file (auto: articles=files, pages=single)")
        sp.add_argument("--full-tabs", action="store_true", help="keep every tab in full")
        sp.add_argument("--no-skip", action="store_true", help="re-download pages that already exist")
        sp.add_argument("--namespaces", default="0", help="comma-separated namespace numbers (default 0)")
        sp.add_argument("--contact", default="", help="email/URL added to the User-Agent (polite)")
        sp.add_argument("--delay", type=float, default=1.0, help="seconds between pages (default 1.0)")
        sp.add_argument("--no-links", action="store_true",
                        help="don't write hyperlinks as [text](url) (default: links are included)")

    a = sub.add_parser("all", help="every article of ONE wiki (never touches other wikis)")
    a.add_argument("link", help="any link from the wiki")
    common(a)

    s = sub.add_parser("pages", help="only the pages you list")
    s.add_argument("links", nargs="*", help="page links")
    s.add_argument("--file", help="text file with one link per line")
    s.add_argument("--crawl", action="store_true",
                   help="offer to scrape the pages linked from your pages (asks y/n/x for each)")
    s.add_argument("--depth", type=int, default=1, help="how many link levels to follow (default 1)")
    s.add_argument("--max-pages", type=int, default=100, help="cap on crawled pages (default 100)")
    s.add_argument("--other-wikis", action="store_true", help="also offer links that lead to OTHER wikis")
    common(s)
    return p


def cli_ask(info):
    """Ask in the terminal. y = yes, n = no, x = never, a = yes to all on this page, s = skip the rest."""
    print(f"\nFound on: {info['page']}  (depth {info['depth']})")
    prompt = (f"Would you like to include {info['text']} ({info['url']})?\n"
              "  y = yes   n = no   x = never   a = yes to all on this page   "
              "s = skip rest of this page   q = stop crawling\n> ")
    mapping = {"y": "y", "n": "n", "x": "x", "a": "ya", "s": "na", "q": "stop"}
    while True:
        try:
            ans = input(prompt).strip().lower()
        except EOFError:
            return "n"
        if ans in mapping:
            return mapping[ans]


def offer_update(forced=False):
    """Ask whether to install a newer version. Returns True if the program should exit now."""
    cfg = load_config()
    if not forced:
        if not (cfg.get("check_updates", True) and repo_configured() and sys.stdin.isatty()):
            return False
        if time.time() - float(cfg.get("last_update_check", 0) or 0) < UPDATE_CHECK_INTERVAL_HOURS * 3600:
            return False
    info, err = check_for_update(kind="cli")
    if err is None or forced:
        cfg["last_update_check"] = time.time()
        save_config(cfg)
    if info is None:
        if forced:
            print(err or f"You have the latest version ({__version__}).")
        return False
    if not forced and info.version == cfg.get("skip_version"):
        return False
    print(f"\nA new version is available: {info.version}  (you have {__version__})")
    if info.notes:
        print("What's new:\n  " + info.notes[:500].replace("\n", "\n  "))
    while True:
        ans = input("Update now?  y = yes   n = not now   s = skip this version\n> ").strip().lower()
        if ans in ("y", "n", "s"):
            break
    if ans == "s":
        cfg["skip_version"] = info.version
        save_config(cfg)
        return False
    if ans == "n":
        return False
    res = perform_update(info, print, relaunch=False, kind="cli")
    print(res["message"])
    return res["kind"] == "replaced"


def main(argv):
    args = build_parser().parse_args(argv)
    if args.command == "update":
        offer_update(forced=True)
        return 0
    if not args.no_update_check:
        try:
            if offer_update():
                return 0
        except (EOFError, KeyboardInterrupt):
            print()
    opts = Options(fmt=args.format, output=args.output, skip_existing=not args.no_skip,
                   full_tabs=args.full_tabs, namespaces=parse_namespaces(args.namespaces),
                   delay=args.delay, contact=args.contact, include_links=not args.no_links,
                   crawl=getattr(args, "crawl", False), depth=getattr(args, "depth", 1),
                   max_pages=getattr(args, "max_pages", 100), cross_wiki=getattr(args, "other_wikis", False))

    if args.command == "all":
        mode, links = "whole", [args.link]
    else:
        mode, links = "individual", list(args.links)
        if args.file:
            with open(args.file, encoding="utf-8") as f:
                links += [l.strip() for l in f if l.strip() and not l.startswith("#")]
        if not links:
            print("No links given.")
            return 1

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: (print("\nStopping after the current page..."), stop.set()))

    if opts.crawl and not sys.stdin.isatty():
        print("Note: --crawl asks questions, but no keyboard is attached - every link will be declined.")

    def emit(kind, *a):
        if kind == "log":
            print(a[0])

    out = args.out or load_config().get("folder") or os.path.join(os.getcwd(), OUTPUT_FOLDER_NAME)
    print(f"Saving to: {os.path.abspath(out)}")
    Scraper(emit, stop, opts, ask=cli_ask if sys.stdin.isatty() else None).run(
        mode, links, os.path.abspath(out))
    return 0
