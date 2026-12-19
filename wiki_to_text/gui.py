"""Simple Tkinter window."""

import os
import queue
import threading

from . import __version__
from .config import OUTPUT_FOLDER_NAME, Options, load_config, parse_namespaces, save_config
from .scraper import Scraper
from .theme import apply_theme


def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, scrolledtext

    cfg = load_config()
    root = tk.Tk()
    root.title(f"Wiki to Text {__version__}")
    root.geometry("840x880")
    root.minsize(720, 760)

    q = queue.Queue()
    state = {"stop": None, "running": False}

    def emit(kind, *args):
        q.put((kind, args))

    mode_var = tk.StringVar(value=cfg.get("mode", "whole"))
    link_var = tk.StringVar()
    folder_var = tk.StringVar(value=cfg.get("folder", ""))
    output_var = tk.StringVar(value=cfg.get("output", "auto"))
    fmt_var = tk.StringVar(value=cfg.get("fmt", "txt"))
    fulltabs_var = tk.BooleanVar(value=cfg.get("fulltabs", False))
    skip_var = tk.BooleanVar(value=cfg.get("skip", True))
    ns_var = tk.StringVar(value=cfg.get("namespaces", "0"))
    contact_var = tk.StringVar(value=cfg.get("contact", ""))
    theme_var = tk.StringVar(value=cfg.get("theme", "auto"))
    status_var = tk.StringVar(value="Ready.")

    pad = {"padx": 10, "pady": 4}
    main = ttk.Frame(root)
    main.pack(fill="both", expand=True)
    main.columnconfigure(0, weight=1)
    main.rowconfigure(9, weight=1)

    # --- mode ---
    mf = ttk.LabelFrame(main, text="1. What do you want to scrape?")
    mf.grid(row=0, column=0, sticky="ew", **pad)
    ttk.Radiobutton(mf, text="All Articles  -  every article on that one wiki (never follows links to other wikis)",
                    variable=mode_var, value="whole", command=lambda: on_mode()).pack(anchor="w", padx=8, pady=2)
    ttk.Radiobutton(mf, text="Individual Pages  -  only the page links I add below (no crawling)",
                    variable=mode_var, value="individual", command=lambda: on_mode()).pack(anchor="w", padx=8, pady=2)

    # --- links ---
    lf = ttk.LabelFrame(main, text="2. Link(s)")
    lf.grid(row=1, column=0, sticky="ew", **pad)
    lf.columnconfigure(0, weight=1)
    link_label = ttk.Label(lf, text="")
    link_label.grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=(4, 0))
    entry = ttk.Entry(lf, textvariable=link_var)
    entry.grid(row=1, column=0, sticky="ew", padx=8, pady=4)
    add_btn = ttk.Button(lf, text="Add")
    add_btn.grid(row=1, column=1, padx=(0, 8), pady=4)

    list_frame = ttk.Frame(lf)
    list_frame.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6))
    list_frame.columnconfigure(0, weight=1)
    listbox = tk.Listbox(list_frame, height=4, selectmode="extended", activestyle="none")
    sb = ttk.Scrollbar(list_frame, orient="vertical", command=listbox.yview)
    listbox.configure(yscrollcommand=sb.set)
    listbox.grid(row=0, column=0, sticky="ew")
    sb.grid(row=0, column=1, sticky="ns")
    lbtn = ttk.Frame(list_frame)
    lbtn.grid(row=1, column=0, sticky="w", pady=4)
    count_var = tk.StringVar(value="0 links")

    def add_links(event=None):
        existing = set(listbox.get(0, "end"))
        for tok in link_var.get().split():
            if tok not in existing:
                listbox.insert("end", tok)
                existing.add(tok)
        link_var.set("")
        count_var.set(f"{listbox.size()} link(s)")

    def remove_selected():
        for idx in reversed(listbox.curselection()):
            listbox.delete(idx)
        count_var.set(f"{listbox.size()} link(s)")

    def clear_all():
        listbox.delete(0, "end")
        count_var.set("0 links")

    add_btn.configure(command=add_links)
    ttk.Button(lbtn, text="Remove selected", command=remove_selected).pack(side="left", padx=(0, 6))
    ttk.Button(lbtn, text="Clear all", command=clear_all).pack(side="left", padx=(0, 12))
    ttk.Label(lbtn, textvariable=count_var, style="Muted.TLabel").pack(side="left")
    entry.bind("<Return>", lambda e: add_links() if mode_var.get() == "individual" else None)

    def on_mode():
        if mode_var.get() == "whole":
            link_label.configure(text="Paste ANY link from the wiki (main page or any article):")
            add_btn.grid_remove()
            list_frame.grid_remove()
        else:
            link_label.configure(text="Paste one or more page links, then press Add (or Enter):")
            add_btn.grid()
            list_frame.grid()

    # --- save folder ---
    ff = ttk.LabelFrame(main, text="3. Save to")
    ff.grid(row=2, column=0, sticky="ew", **pad)
    ff.columnconfigure(0, weight=1)
    ttk.Entry(ff, textvariable=folder_var).grid(row=0, column=0, sticky="ew", padx=8, pady=6)

    def browse():
        d = filedialog.askdirectory(initialdir=folder_var.get() if os.path.isdir(folder_var.get()) else None)
        if d:
            folder_var.set(os.path.normpath(d))
    ttk.Button(ff, text="Browse...", command=browse).grid(row=0, column=1, padx=(0, 8), pady=6)

    def create_output_folder():
        """Ask WHERE to create the WikiToTextOutput folder, create it, and use it."""
        parent = filedialog.askdirectory(
            title=f"Choose where to create the {OUTPUT_FOLDER_NAME} folder")
        if not parent:
            return False
        target = os.path.join(parent, OUTPUT_FOLDER_NAME)
        try:
            existed = os.path.isdir(target)
            os.makedirs(target, exist_ok=True)
        except OSError as e:
            messagebox.showerror("Couldn't create folder", str(e))
            return False
        folder_var.set(os.path.normpath(target))
        status_var.set(f"Using existing folder: {target}" if existed else f"Created folder: {target}")
        cfg.update({"folder": folder_var.get(), "setup_done": True})
        save_config(cfg)
        return True
    ttk.Button(ff, text=f"Create {OUTPUT_FOLDER_NAME} folder...", command=create_output_folder).grid(
        row=1, column=0, sticky="w", padx=8, pady=(0, 6))

    def first_run():
        if cfg.get("setup_done"):
            return
        yes = messagebox.askyesno(
            "Welcome to Wiki to Text",
            f"Do you want to create a '{OUTPUT_FOLDER_NAME}' folder to keep your saved wikis?\n\n"
            "Yes  -  you choose where it is created.\n"
            "No   -  you can pick any existing folder later with Browse...")
        if yes:
            create_output_folder()
        cfg["setup_done"] = True
        save_config(cfg)

    # --- options ---
    of = ttk.LabelFrame(main, text="4. Output (automatic by default)")
    of.grid(row=3, column=0, sticky="ew", **pad)
    fr = ttk.Frame(of)
    fr.pack(anchor="w", padx=8, pady=(2, 4))
    ttk.Label(fr, text="File format:").pack(side="left", padx=(0, 8))
    ttk.Radiobutton(fr, text="Text (.txt)", variable=fmt_var, value="txt").pack(side="left", padx=(0, 12))
    ttk.Radiobutton(fr, text="XML (.xml)  -  compact, easy for other LLMs to parse",
                    variable=fmt_var, value="xml").pack(side="left")
    fr2 = ttk.Frame(of)
    fr2.pack(anchor="w", padx=8, pady=(0, 2))
    ttk.Label(fr2, text="Files:").pack(side="left", padx=(0, 8))
    ttk.Radiobutton(fr2, text="Auto", variable=output_var, value="auto").pack(side="left", padx=(0, 12))
    ttk.Radiobutton(fr2, text="One file per page", variable=output_var, value="files").pack(side="left", padx=(0, 12))
    ttk.Radiobutton(fr2, text="One combined file", variable=output_var, value="single").pack(side="left")
    ttk.Label(of, text="Auto: All Articles = one file per page, Individual Pages = one combined file.",
              style="Muted.TLabel").pack(anchor="w", padx=8)
    ttk.Checkbutton(of, text="Keep every tab in full (default: later tabs only show what changed)",
                    variable=fulltabs_var).pack(anchor="w", padx=8, pady=(4, 0))
    ttk.Checkbutton(of, text="Skip pages that are already saved (lets you resume a big crawl)",
                    variable=skip_var).pack(anchor="w", padx=8, pady=(0, 4))

    # --- advanced ---
    af = ttk.LabelFrame(main, text="5. Extras")
    af.grid(row=4, column=0, sticky="ew", **pad)
    af.columnconfigure(1, weight=1)
    ttk.Label(af, text="Namespaces (All Articles):").grid(row=0, column=0, sticky="w", padx=8, pady=3)
    ttk.Entry(af, textvariable=ns_var, width=14).grid(row=0, column=1, sticky="w", padx=4)
    ttk.Label(af, text="0 = articles, 14 = categories, 10 = templates", style="Muted.TLabel").grid(
        row=0, column=2, sticky="w", padx=8)
    ttk.Label(af, text="Your contact (email/URL):").grid(row=1, column=0, sticky="w", padx=8, pady=3)
    ttk.Entry(af, textvariable=contact_var).grid(row=1, column=1, columnspan=2, sticky="ew", padx=4, pady=3)
    ttk.Label(af, text="Theme:").grid(row=2, column=0, sticky="w", padx=8, pady=3)
    theme_box = ttk.Combobox(af, textvariable=theme_var, values=("auto", "light", "dark"),
                             state="readonly", width=10)
    theme_box.grid(row=2, column=1, sticky="w", padx=4, pady=3)
    ttk.Label(af, text="auto = follow your system", style="Muted.TLabel").grid(row=2, column=2, sticky="w", padx=8)

    # --- start / stop ---
    bf = ttk.Frame(main)
    bf.grid(row=5, column=0, sticky="ew", **pad)
    start_btn = ttk.Button(bf, text="Start")
    stop_btn = ttk.Button(bf, text="Stop", state="disabled")
    start_btn.pack(side="left", padx=(0, 8))
    stop_btn.pack(side="left")

    pb = ttk.Progressbar(main, mode="determinate")
    pb.grid(row=6, column=0, sticky="ew", **pad)
    ttk.Label(main, textvariable=status_var).grid(row=7, column=0, sticky="w", padx=10)
    ttk.Label(main, text="Log").grid(row=8, column=0, sticky="w", padx=10)
    log_box = scrolledtext.ScrolledText(main, height=6, wrap="word")
    log_box.grid(row=9, column=0, sticky="nsew", padx=10, pady=(0, 10))

    def retheme(event=None):
        apply_theme(root, theme_var.get(), listbox, log_box)
    theme_box.bind("<<ComboboxSelected>>", retheme)

    def set_running(running):
        state["running"] = running
        start_btn.configure(state="disabled" if running else "normal")
        stop_btn.configure(state="normal" if running else "disabled")

    def start():
        if state["running"]:
            return
        mode = mode_var.get()
        if mode == "individual":
            add_links()
            links = list(listbox.get(0, "end"))
        else:
            links = link_var.get().split()[:1]
        if not links:
            messagebox.showwarning("No link", "Please enter a link first.")
            return
        folder = folder_var.get().strip()
        if not folder:
            messagebox.showwarning("No folder", f"Please choose a folder first (Browse... or "
                                   f"Create {OUTPUT_FOLDER_NAME} folder...).")
            return
        try:
            namespaces = parse_namespaces(ns_var.get())
        except ValueError as e:
            messagebox.showwarning("Namespaces", str(e))
            return
        cfg.update({"mode": mode, "folder": folder, "output": output_var.get(), "fmt": fmt_var.get(),
                    "skip": skip_var.get(), "fulltabs": fulltabs_var.get(), "namespaces": ns_var.get(),
                    "contact": contact_var.get().strip(), "theme": theme_var.get(), "setup_done": True})
        save_config(cfg)
        opts = Options(fmt=fmt_var.get(), output=output_var.get(), skip_existing=skip_var.get(),
                       full_tabs=fulltabs_var.get(), namespaces=namespaces, contact=contact_var.get().strip())
        stop = threading.Event()
        state["stop"] = stop
        pb["value"] = 0
        log_box.delete("1.0", "end")
        set_running(True)
        status_var.set("Working...")
        scraper = Scraper(emit, stop, opts)
        threading.Thread(target=scraper.run, daemon=True, args=(mode, links, folder)).start()

    def stop_now():
        if state["stop"]:
            state["stop"].set()
            status_var.set("Stopping after the current page...")

    start_btn.configure(command=start)
    stop_btn.configure(command=stop_now)

    def poll():
        try:
            while True:
                kind, args = q.get_nowait()
                if kind == "log":
                    log_box.insert("end", args[0] + "\n")
                    log_box.see("end")
                elif kind == "progress":
                    done, total = args
                    pb["maximum"] = max(total, 1)
                    pb["value"] = done
                    status_var.set(f"{done} / {total} pages")
                elif kind == "done":
                    set_running(False)
                    status_var.set("Finished.")
        except queue.Empty:
            pass
        root.after(100, poll)

    def on_close():
        if state["stop"]:
            state["stop"].set()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    on_mode()
    retheme()
    poll()
    root.after(300, first_run)
    root.mainloop()
