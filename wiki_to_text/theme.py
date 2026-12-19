"""Follow the operating system's dark / light setting."""

import subprocess
import sys

PALETTES = {
    "dark": dict(bg="#262626", field="#1c1c1c", fg="#e8e8e8", muted="#9a9a9a", border="#3d3d3d",
                 button="#363636", hover="#424242", accent="#5b9bd5", select="#3a5a80"),
    "light": dict(bg="#f3f3f3", field="#ffffff", fg="#1a1a1a", muted="#666666", border="#c4c4c4",
                  button="#e4e4e4", hover="#d6d6d6", accent="#2f6fb5", select="#cde0f5"),
}


def detect_system_theme():
    """Returns 'dark' or 'light' (falls back to light if it can't tell)."""
    try:
        if sys.platform.startswith("win"):
            import winreg
            key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
        if sys.platform == "darwin":
            r = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                               capture_output=True, text=True, timeout=3)
            return "dark" if "dark" in r.stdout.lower() else "light"
        for key in ("color-scheme", "gtk-theme"):
            r = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", key],
                               capture_output=True, text=True, timeout=3)
            if "dark" in r.stdout.lower():
                return "dark"
    except Exception:
        pass
    return "light"


def apply_theme(root, choice, listbox=None, logbox=None):
    """choice: 'auto' | 'light' | 'dark'. Returns the theme actually applied."""
    from tkinter import ttk
    name = detect_system_theme() if choice == "auto" else choice
    p = PALETTES[name]

    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(bg=p["bg"])
    style.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"],
                    bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"],
                    troughcolor=p["field"], focuscolor=p["bg"], insertcolor=p["fg"])
    style.configure("TLabelframe", background=p["bg"], bordercolor=p["border"])
    style.configure("TLabelframe.Label", background=p["bg"], foreground=p["fg"])
    style.configure("TButton", background=p["button"], foreground=p["fg"], padding=(14, 5))
    style.map("TButton", background=[("disabled", p["bg"]), ("active", p["hover"])],
              foreground=[("disabled", p["muted"])])
    for w in ("TRadiobutton", "TCheckbutton"):
        style.configure(w, background=p["bg"], foreground=p["fg"], indicatorbackground=p["field"],
                        indicatorforeground="#ffffff")
        style.map(w, background=[("active", p["bg"])],
                  indicatorbackground=[("selected", p["accent"]), ("active", p["hover"])])
    style.configure("TEntry", fieldbackground=p["field"], foreground=p["fg"], padding=3)
    style.configure("TCombobox", fieldbackground=p["field"], background=p["button"], foreground=p["fg"],
                    arrowcolor=p["fg"], padding=3)
    style.map("TCombobox", fieldbackground=[("readonly", p["field"])],
              foreground=[("readonly", p["fg"])], background=[("active", p["hover"])],
              selectbackground=[("readonly", p["field"])], selectforeground=[("readonly", p["fg"])])
    for sb in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(sb, background=p["button"], troughcolor=p["field"], arrowcolor=p["fg"],
                        bordercolor=p["border"], lightcolor=p["button"], darkcolor=p["button"])
        style.map(sb, background=[("active", p["hover"])])
    style.configure("Horizontal.TProgressbar", background=p["accent"], troughcolor=p["field"])
    style.configure("TNotebook", background=p["bg"], bordercolor=p["border"], tabmargins=(2, 4, 2, 0))
    style.configure("TNotebook.Tab", background=p["button"], foreground=p["fg"], padding=(14, 6),
                    bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"])
    style.map("TNotebook.Tab", background=[("selected", p["bg"]), ("active", p["hover"])],
              foreground=[("selected", p["fg"])])
    style.configure("Muted.TLabel", foreground=p["muted"])

    root.option_add("*TCombobox*Listbox.background", p["field"])
    root.option_add("*TCombobox*Listbox.foreground", p["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["select"])
    root.option_add("*TCombobox*Listbox.selectForeground", p["fg"])

    for w in (listbox, logbox):
        if w is not None:
            w.configure(bg=p["field"], fg=p["fg"], selectbackground=p["select"],
                        selectforeground=p["fg"], relief="flat", highlightthickness=1,
                        highlightbackground=p["border"], highlightcolor=p["accent"])
            if w.winfo_class() == "Text":
                w.configure(insertbackground=p["fg"])
            if hasattr(w, "vbar"):                      # ScrolledText's own (non-ttk) scrollbar
                w.vbar.configure(bg=p["button"], troughcolor=p["field"], activebackground=p["hover"],
                                 highlightthickness=0, relief="flat", borderwidth=0)
    return name
