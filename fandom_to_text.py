"""Launcher:  py fandom_to_text.py            -> opens the window
             py fandom_to_text.py all <link>  -> command line (see README)"""
import sys

from wiki_to_text.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
