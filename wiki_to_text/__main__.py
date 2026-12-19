import sys


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        try:
            import tkinter  # noqa: F401
        except ImportError:
            print("The window needs Tkinter, which isn't installed.\n"
                  "  Linux (Debian/Ubuntu): sudo apt install python3-tk\n"
                  "  Or use the command line instead:  py fandom_to_text.py --help")
            return 1
        from .gui import run_gui
        run_gui()
        return 0
    from .cli import main as cli_main
    return cli_main(argv)


if __name__ == "__main__":
    sys.exit(main())
