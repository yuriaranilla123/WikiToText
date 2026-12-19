"""Command-line interface (same engine as the GUI)."""

import argparse
import os
import signal
import threading

from .config import OUTPUT_FOLDER_NAME, Options, load_config, parse_namespaces
from .scraper import Scraper


def build_parser():
    p = argparse.ArgumentParser(
        prog="fandom_to_text",
        description="Turn wiki pages into clean text/XML. Run with no arguments to open the window.")
    sub = p.add_subparsers(dest="command", required=True)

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

    a = sub.add_parser("all", help="every article of ONE wiki (never touches other wikis)")
    a.add_argument("link", help="any link from the wiki")
    common(a)

    s = sub.add_parser("pages", help="only the pages you list")
    s.add_argument("links", nargs="*", help="page links")
    s.add_argument("--file", help="text file with one link per line")
    common(s)
    return p


def main(argv):
    args = build_parser().parse_args(argv)
    opts = Options(fmt=args.format, output=args.output, skip_existing=not args.no_skip,
                   full_tabs=args.full_tabs, namespaces=parse_namespaces(args.namespaces),
                   delay=args.delay, contact=args.contact)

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

    def emit(kind, *a):
        if kind == "log":
            print(a[0])

    out = args.out or load_config().get("folder") or os.path.join(os.getcwd(), OUTPUT_FOLDER_NAME)
    print(f"Saving to: {os.path.abspath(out)}")
    Scraper(emit, stop, opts).run(mode, links, os.path.abspath(out))
    return 0
