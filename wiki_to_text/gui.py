"""Simple Tkinter window."""

import os
import queue
import re
import threading
import time

from . import __version__
from .config import (OUTPUT_FOLDER_NAME, UPDATE_CHECK_INTERVAL_HOURS, Options, load_config, parse_namespaces,
                     save_config)
from .scraper import Scraper
from .theme import apply_theme
from .updater import check_for_update, perform_update, repo_configured


def show_ask_dialog(root, info, reply):
    """Non-blocking 'Would you like to include ...?' window. Puts 'y','n','x','ya','na' or 'stop' in `reply`."""
    import tkinter as tk
    from tkinter import ttk

    top = tk.Toplevel(root)
    top.title("Include this page?")
    top.transient(root)
    top.configure(bg=ttk.Style(root).lookup("TFrame", "background"))
    frm = ttk.Frame(top, padding=14)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text=f"Found on: {info['page']}   (depth {info['depth']})",
              style="Muted.TLabel").pack(anchor="w")
    ttk.Label(frm, text="Would you like to include:").pack(anchor="w", pady=(10, 0))
    ttk.Label(frm, text=info["text"], font=("TkDefaultFont", 12, "bold"), wraplength=520).pack(anchor="w")
    ttk.Label(frm, text=info["url"], style="Muted.TLabel", wraplength=520).pack(anchor="w", pady=(0, 12))

    done = {"v": False}

    def answer(a):
        if done["v"]:
            return
        done["v"] = True
        reply.put(a)
        top.destroy()

    row1 = ttk.Frame(frm)
    row1.pack(anchor="w")
    for text, a in (("Yes  (y)", "y"), ("No  (n)", "n"), ("Never  (x)", "x")):
        ttk.Button(row1, text=text, command=lambda a=a: answer(a)).pack(side="left", padx=(0, 8))
    row2 = ttk.Frame(frm)
    row2.pack(anchor="w", pady=(8, 0))
    for text, a in (("Yes to all on this page", "ya"), ("No to all on this page", "na"), ("Stop", "stop")):
        ttk.Button(row2, text=text, command=lambda a=a: answer(a)).pack(side="left", padx=(0, 8))
    ttk.Label(frm, text="Never = never offer this page again during this run.",
              style="Muted.TLabel").pack(anchor="w", pady=(10, 0))

    for key, a in (("y", "y"), ("n", "n"), ("x", "x")):
        top.bind(key, lambda e, a=a: answer(a))
    top.protocol("WM_DELETE_WINDOW", lambda: answer("n"))
    top.update_idletasks()
    top.geometry(f"+{root.winfo_x() + 70}+{root.winfo_y() + 140}")
    top.grab_set()
    top.focus_force()
    return top


def show_update_dialog(root, info, on_answer):
    """'A new version is available' window. on_answer gets 'update', 'later' or 'skip'."""
    import tkinter as tk
    from tkinter import ttk

    top = tk.Toplevel(root)
    top.title("Update available")
    top.transient(root)
    top.configure(bg=ttk.Style(root).lookup("TFrame", "background"))
    frm = ttk.Frame(top, padding=14)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text=f"Version {info.version} is available", font=("TkDefaultFont", 12, "bold")).pack(anchor="w")
    ttk.Label(frm, text=f"You have {__version__}.", style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
    if info.notes:
        notes = info.notes if len(info.notes) <= 700 else info.notes[:700].rstrip() + " ..."
        ttk.Label(frm, text="What's new:").pack(anchor="w")
        ttk.Label(frm, text=notes, wraplength=480, justify="left").pack(anchor="w", pady=(0, 10))
    ttk.Label(frm, text="Do you want to update now?").pack(anchor="w", pady=(0, 6))

    done = {"v": False}

    def answer(a):
        if done["v"]:
            return
        done["v"] = True
        top.destroy()
        on_answer(a)

    row = ttk.Frame(frm)
    row.pack(anchor="w")
    for text, a in (("Update now", "update"), ("Later", "later"), ("Skip this version", "skip")):
        ttk.Button(row, text=text, command=lambda a=a: answer(a)).pack(side="left", padx=(0, 8))
    top.protocol("WM_DELETE_WINDOW", lambda: answer("later"))
    top.update_idletasks()
    top.geometry(f"+{root.winfo_x() + 70}+{root.winfo_y() + 120}")
    top.grab_set()
    top.focus_force()
    return top


def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, scrolledtext

    cfg = load_config()
    root = tk.Tk()
    root.title(f"Wiki to Text {__version__}")
    size = str(cfg.get("size", ""))
    root.geometry(size if re.fullmatch(r"\d{3,4}x\d{3,4}", size) else "840x760")
    root.minsize(720, 660)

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
    links_var = tk.BooleanVar(value=cfg.get("links", True))
    crawl_var = tk.BooleanVar(value=cfg.get("crawl", False))
    depth_var = tk.StringVar(value=str(cfg.get("depth", 1)))
    maxpages_var = tk.StringVar(value=str(cfg.get("max_pages", 100)))
    crosswiki_var = tk.BooleanVar(value=cfg.get("cross_wiki", False))
    updates_var = tk.BooleanVar(value=cfg.get("check_updates", True))
    status_var = tk.StringVar(value="Ready.")

    pad = {"padx": 10, "pady": 4}
    main = ttk.Frame(root)
    main.pack(fill="both", expand=True)
    main.columnconfigure(0, weight=1)
    main.rowconfigure(5, weight=1)

    nb = ttk.Notebook(main)
    nb.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 0))
    tab1, tab2 = ttk.Frame(nb), ttk.Frame(nb)
    for t in (tab1, tab2):
        t.columnconfigure(0, weight=1)
    nb.add(tab1, text="  Scrape  ")
    nb.add(tab2, text="  Options  ")

    # --- mode ---
    mf = ttk.LabelFrame(tab1, text="1. What do you want to scrape?")
    mf.grid(row=0, column=0, sticky="ew", **pad)
    ttk.Radiobutton(mf, text="All Articles  -  every article on that one wiki (never goes to other wikis)",
                    variable=mode_var, value="whole", command=lambda: on_mode()).pack(anchor="w", padx=8, pady=2)
    ttk.Radiobutton(mf, text="Individual Pages  -  only the page links I add below (optional link-following: see Options tab)",
                    variable=mode_var, value="individual", command=lambda: on_mode()).pack(anchor="w", padx=8, pady=2)

    # --- links ---
    lf = ttk.LabelFrame(tab1, text="2. Link(s)")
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
    for saved_link in cfg.get("link_list", []):
        listbox.insert("end", saved_link)
    count_var.set(f"{listbox.size()} link(s)")

    def add_links(event=None):
        existing = set(listbox.get(0, "end"))
        for tok in link_var.get().split():
            if tok not in existing:
                listbox.insert("end", tok)
                existing.add(tok)
        link_var.set("")
        count_var.set(f"{listbox.size()} link(s)")
        schedule_save()

    def remove_selected():
        for idx in reversed(listbox.curselection()):
            listbox.delete(idx)
        count_var.set(f"{listbox.size()} link(s)")
        schedule_save()

    def clear_all():
        listbox.delete(0, "end")
        count_var.set("0 links")
        schedule_save()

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
            crawl_frame.grid_remove()
        else:
            link_label.configure(text="Paste one or more page links, then press Add (or Enter):")
            add_btn.grid()
            list_frame.grid()
            crawl_frame.grid()

    # --- save folder ---
    ff = ttk.LabelFrame(tab1, text="3. Save to")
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
    of = ttk.LabelFrame(tab2, text="Output (automatic by default)")
    of.grid(row=0, column=0, sticky="ew", **pad)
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
    hf = ttk.LabelFrame(tab2, text="Hyperlinks")
    hf.grid(row=1, column=0, sticky="ew", **pad)
    ttk.Checkbutton(hf, text="Include hyperlinks in the text  ( [name](url) )",
                    variable=links_var).grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(2, 0))
    crawl_frame = ttk.Frame(hf)
    crawl_frame.grid(row=1, column=0, columnspan=4, sticky="w")
    ttk.Checkbutton(crawl_frame, text="Crawl and scrape hyperlinks  (asks y / n / x for each link)",
                    variable=crawl_var).grid(row=0, column=0, columnspan=5, sticky="w", padx=8, pady=2)
    ttk.Label(crawl_frame, text="Depth:").grid(row=1, column=0, sticky="w", padx=(8, 4))
    ttk.Spinbox(crawl_frame, from_=0, to=5, width=4, textvariable=depth_var).grid(row=1, column=1, sticky="w")
    ttk.Label(crawl_frame, text="Max pages:").grid(row=1, column=2, sticky="w", padx=(14, 4))
    ttk.Entry(crawl_frame, textvariable=maxpages_var, width=6).grid(row=1, column=3, sticky="w")
    ttk.Label(crawl_frame, text="0 = only your page(s), 1 = pages they link to, 2 = links inside those ...",
              style="Muted.TLabel").grid(row=2, column=0, columnspan=5, sticky="w", padx=8)
    ttk.Checkbutton(crawl_frame, text="Also offer links to OTHER wikis (still asks first)",
                    variable=crosswiki_var).grid(row=3, column=0, columnspan=5, sticky="w", padx=8, pady=(2, 4))

    af = ttk.LabelFrame(tab2, text="Extras")
    af.grid(row=2, column=0, sticky="ew", **pad)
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
    ttk.Checkbutton(af, text="Check for updates at startup", variable=updates_var).grid(
        row=3, column=0, columnspan=2, sticky="w", padx=8, pady=3)
    ttk.Button(af, text="Check now", command=lambda: check_updates(manual=True)).grid(
        row=3, column=2, sticky="w", padx=8, pady=3)

    # --- start / stop ---
    bf = ttk.Frame(main)
    bf.grid(row=1, column=0, sticky="ew", **pad)
    start_btn = ttk.Button(bf, text="Start")
    stop_btn = ttk.Button(bf, text="Stop", state="disabled")
    start_btn.pack(side="left", padx=(0, 8))
    stop_btn.pack(side="left")

    pb = ttk.Progressbar(main, mode="determinate")
    pb.grid(row=2, column=0, sticky="ew", **pad)
    ttk.Label(main, textvariable=status_var).grid(row=3, column=0, sticky="w", padx=10)
    ttk.Label(main, text="Log").grid(row=4, column=0, sticky="w", padx=10)
    log_box = scrolledtext.ScrolledText(main, height=6, wrap="word")
    log_box.grid(row=5, column=0, sticky="nsew", padx=10, pady=(0, 10))

    # ---- settings: saved when changed, on Start, and on close ----
    def settings():
        def to_int(var, default, lo):
            try:
                v = int(var.get())
                return v if v >= lo else default
            except (ValueError, tk.TclError):
                return default
        return {"mode": mode_var.get(), "folder": folder_var.get().strip(), "output": output_var.get(),
                "fmt": fmt_var.get(), "skip": skip_var.get(), "fulltabs": fulltabs_var.get(),
                "namespaces": ns_var.get(), "contact": contact_var.get().strip(), "theme": theme_var.get(),
                "links": links_var.get(), "crawl": crawl_var.get(),
                "depth": to_int(depth_var, cfg.get("depth", 1), 0),
                "max_pages": to_int(maxpages_var, cfg.get("max_pages", 100), 1),
                "cross_wiki": crosswiki_var.get(), "check_updates": updates_var.get(),
                "link_list": list(listbox.get(0, "end")),
                "size": f"{root.winfo_width()}x{root.winfo_height()}"}

    def persist():
        state["save_job"] = None
        try:
            cfg.update(settings())
        except tk.TclError:
            return
        save_config(cfg)

    def schedule_save(*_):
        if state.get("save_job"):
            root.after_cancel(state["save_job"])
        state["save_job"] = root.after(500, persist)

    for v in (mode_var, folder_var, output_var, fmt_var, skip_var, fulltabs_var, ns_var, contact_var,
              theme_var, links_var, crawl_var, depth_var, maxpages_var, crosswiki_var, updates_var):
        v.trace_add("write", schedule_save)

    # ---- updates ----
    def check_updates(manual=False):
        def work():
            info, err = check_for_update(kind="gui")
            q.put(("update_checked", (info, err, manual)))
        threading.Thread(target=work, daemon=True).start()
        if manual:
            status_var.set("Checking for updates...")

    def on_update_answer(info, a):
        state["dialog"] = None
        if a == "skip":
            cfg["skip_version"] = info.version
            persist()
        elif a == "update":
            if state["running"]:
                messagebox.showinfo("Busy", "Finish or stop the current job first, then use Check now in Extras.")
                return
            status_var.set("Updating...")

            def work():
                res = perform_update(info, lambda m: emit("log", m), relaunch=True, kind="gui")
                q.put(("update_result", (res,)))
            threading.Thread(target=work, daemon=True).start()

    def auto_update_check():
        if not (updates_var.get() and repo_configured()):
            return
        last = float(cfg.get("last_update_check", 0) or 0)
        if time.time() - last >= UPDATE_CHECK_INTERVAL_HOURS * 3600:
            check_updates(manual=False)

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
        try:
            depth, max_pages = int(depth_var.get()), int(maxpages_var.get())
            if depth < 0 or max_pages < 1:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Hyperlinks", "Depth must be 0 or more and Max pages must be 1 or more.")
            return
        crawl = crawl_var.get() and mode == "individual"
        if crawl and depth == 0:
            messagebox.showinfo("Depth is 0", "Depth 0 means only your own page(s) are scraped, so no links "
                                "will be followed. Raise Depth to 1 to follow links.")
        persist()
        opts = Options(fmt=fmt_var.get(), output=output_var.get(), skip_existing=skip_var.get(),
                       full_tabs=fulltabs_var.get(), namespaces=namespaces, contact=contact_var.get().strip(),
                       include_links=links_var.get(), crawl=crawl, depth=depth, max_pages=max_pages,
                       cross_wiki=crosswiki_var.get())
        stop = threading.Event()
        state["stop"] = stop
        pb["value"] = 0
        log_box.delete("1.0", "end")
        set_running(True)
        status_var.set("Working...")
        def ask(info):
            reply = queue.Queue()
            q.put(("ask", (info, reply)))
            while True:
                try:
                    return reply.get(timeout=0.2)
                except queue.Empty:
                    if stop.is_set():
                        return "n"

        scraper = Scraper(emit, stop, opts, ask=ask)
        threading.Thread(target=scraper.run, daemon=True, args=(mode, links, folder)).start()

    def stop_now():
        if state["stop"]:
            state["stop"].set()
            d = state.get("dialog")
            if d is not None:
                try:
                    d.destroy()
                except Exception:
                    pass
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
                elif kind == "ask":
                    state["dialog"] = show_ask_dialog(root, args[0], args[1])
                elif kind == "update_checked":
                    info, err, manual = args
                    if err is None or manual:
                        cfg["last_update_check"] = time.time()
                        persist()
                    if info is not None:
                        if manual or info.version != cfg.get("skip_version"):
                            state["dialog"] = show_update_dialog(root, info, lambda a, i=info: on_update_answer(i, a))
                    elif manual:
                        status_var.set("Ready.")
                        if err:
                            messagebox.showinfo("Updates", err)
                        else:
                            messagebox.showinfo("Updates", f"You have the latest version ({__version__}).")
                elif kind == "update_result":
                    res = args[0]
                    status_var.set("Ready.")
                    messagebox.showinfo("Update", res["message"])
                    if res["kind"] == "replaced":
                        on_close()
                        return
                elif kind == "done":
                    set_running(False)
                    status_var.set("Finished.")
        except queue.Empty:
            pass
        root.after(100, poll)

    def on_close():
        if state["stop"]:
            state["stop"].set()
        persist()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    on_mode()
    retheme()
    poll()
    root.after(300, first_run)
    root.after(2500, auto_update_check)
    root.mainloop()
