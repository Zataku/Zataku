"""Stores tab of the combined app: every unit on the live Acrelec sheet with its QA photos
and its license side by side, so one look shows what each store still needs."""
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, ttk

import email_request
import license_check
import sheet_check
import sheet_ui
from image_sorter_app import (BG, CARD, FG, FIELD, MUTED, STATE_STYLE, STRIPE_A, STRIPE_B, UI, Button,
                              UploadPanel)

# overall row state -> (label, text colour, badge colour)
OVERALL = {
    "good": ("All good", "#6fcf97", "#2f7d4f"),
    "license": ("License missing", "#ff7b72", "#b3403a"),
    "photos": ("Photos missing", "#ff7b72", "#8f3a3a"),
    "check": ("Needs a look", "#f2c94c", "#a87b12"),
    "waiting": ("Not due yet", "#9aa0a6", "#4d535b"),
}
LICENSE_BAD = ("NOT FOUND", "WRONG FILE")
LICENSE_LOOK = ("INCOMPLETE", "WRONG FOLDER", "CHECK")


def overall(u):
    """Worst problem first: a missing license blocks staging even before photos are due."""
    if u["license"] in LICENSE_BAD:
        return "license"
    if u["state"] == "none":
        return "photos"
    if u["state"] == "one" or u["license"] in LICENSE_LOOK:
        return "check"
    if u["state"] in ("notdue", "optional") and u["license"] in ("OK", "–"):
        return "waiting" if u["state"] == "notdue" else "good"
    return "good"


def default_photos():
    for p in (Path.home() / "Desktop" / "MCD Photos", Path.home() / "Desktop"):
        if p.is_dir():
            return p
    return Path.home()


class StoresPanel(tk.Frame):
    def __init__(self, master, root, settings, save_settings, license_base, lc_app=None):
        super().__init__(master, bg=BG)
        self.root, self.settings, self.save_settings = root, settings, save_settings
        self.license_base, self.lc_app = license_base, lc_app
        self.messages = queue.Queue()
        self.units, self.details, self.filter, self.loaded, self.busy = [], {}, None, False, False

        left = tk.Frame(self, bg=BG)
        left.pack(side="left", fill="y")
        tk.Frame(self, bg="#44484f", width=2).pack(side="left", fill="y", pady=16)
        right = tk.Frame(self, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        # ---- left: panel, folders, buttons, selected store
        self.panel = UploadPanel(left, target="Stores")
        self.panel.pack(pady=(16, 8), padx=20)
        self.panel.set_source("Sheet")
        label = dict(bg=BG, fg="#c9cdd2", font=(UI, 10))
        entry = dict(bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=(UI, 10), highlightthickness=1,
                     highlightbackground="#555a61", highlightcolor="#8fb3d9")
        self.photos = tk.StringVar(value=settings.get("photos") or str(default_photos()))
        for text, var, pick in (("QA photos folder:", self.photos, self.browse_photos),
                                ("Licenses folder:", license_base, self.browse_licenses)):
            tk.Label(left, text=text, **label).pack(anchor="w", padx=20)
            row = tk.Frame(left, bg=BG)
            row.pack(fill="x", padx=20, pady=(2, 6))
            tk.Entry(row, textvariable=var, **entry).pack(side="left", fill="x", expand=True, ipady=4)
            Button(row, "Browse…", pick).pack(side="left", padx=(8, 0))

        buttons = tk.Frame(left, bg=BG)
        buttons.pack(fill="x", padx=20, pady=(4, 8))
        self.refresh_btn = Button(buttons, "Refresh", self.refresh, colour="#3fa34d", text_colour="white")
        self.refresh_btn.pack(side="left")
        Button(buttons, "Search SharePoint", self.search_sharepoint, colour="#2b6cb0",
               text_colour="white").pack(side="right")
        Button(buttons, "Email request", self.email, colour="#b7791f", text_colour="white").pack(
            side="right", padx=8)

        self.card = tk.Frame(left, bg=CARD)
        self.card.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        self.show_details(None)

        # ---- right: header, badges, filters, table
        head = tk.Frame(right, bg=BG)
        head.pack(fill="x", padx=18, pady=(18, 0))
        tk.Label(head, text="Store status", bg=BG, fg="white", font=(UI, 17, "bold")).pack(side="left")
        self.live = tk.Label(head, text="", bg=BG, font=(UI, 9, "bold"))
        self.live.pack(side="left", padx=12, pady=(6, 0))
        self.source = tk.Label(right, bg=BG, fg=MUTED, font=(UI, 9), anchor="w", justify="left",
                               text="QA photos and licenses for every unit on the live Acrelec sheet.")
        self.source.pack(fill="x", padx=18, pady=(2, 10))
        self.badges = tk.Frame(right, bg=BG)
        self.badges.pack(fill="x", padx=18, pady=(0, 10))

        bar = tk.Frame(right, bg=CARD)
        bar.pack(fill="x", padx=18)
        inner = tk.Frame(bar, bg=CARD)
        inner.pack(fill="x", padx=12, pady=8)
        flabel = dict(bg=CARD, fg="#c9cdd2", font=(UI, 10))
        tk.Label(inner, text="Staged month", **flabel).pack(side="left")
        self.month = tk.StringVar(value="All")
        self.month_box = ttk.Combobox(inner, textvariable=self.month, state="readonly", width=9,
                                      style="Sheet.TCombobox", font=(UI, 10))
        self.month_box.pack(side="left", padx=(8, 18))
        self.month_box.bind("<<ComboboxSelected>>", lambda e: (self.month_box.selection_clear(), self.fill()))
        self.problems = tk.BooleanVar()
        tk.Checkbutton(inner, text="Problems only", variable=self.problems, command=self.fill, bg=CARD,
                       fg="#c9cdd2", selectcolor=FIELD, activebackground=CARD, activeforeground="white", bd=0,
                       highlightthickness=0, font=(UI, 10), cursor="hand2").pack(side="left")
        self.search = tk.StringVar()
        self.search.trace_add("write", self.fill)
        tk.Entry(inner, textvariable=self.search, width=10, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                 font=(UI, 10), highlightthickness=1, highlightbackground="#44484f",
                 highlightcolor="#8fb3d9").pack(side="right", ipady=4)
        tk.Label(inner, text="Find store", **flabel).pack(side="right", padx=(0, 8))

        table = tk.Frame(right, bg="#33373d")
        table.pack(fill="both", expand=True, padx=18, pady=(10, 6))
        cols = [("store", "Store", 70, "center"), ("unit", "Unit", 50, "center"), ("staged", "Staged", 100, "center"),
                ("status", "Status", 100, "w"), ("photos", "QA photos", 120, "w"),
                ("license", "License", 130, "w"), ("overall", "Needs", 140, "w")]
        self.tree = ttk.Treeview(table, columns=[c[0] for c in cols], show="headings", style="Sheet.Treeview")
        for key, title, width, anchor in cols:
            self.tree.heading(key, text=title, anchor=anchor)
            self.tree.column(key, width=width, anchor=anchor, minwidth=45)
        for state, (_, colour, _) in OVERALL.items():
            self.tree.tag_configure(state, foreground=colour)
        self.tree.tag_configure("a", background=STRIPE_A)
        self.tree.tag_configure("b", background=STRIPE_B)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview, style="Sheet.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        scroll.pack(side="right", fill="y", pady=1, padx=(0, 1))
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_details(self.selected_units()[:1] or None))
        self.tree.bind("<Double-1>", lambda e: self.open_best())
        self.empty = tk.Label(self.tree, text="Reading the sheet, photos and licenses…", bg=STRIPE_A, fg=MUTED,
                              font=(UI, 12))
        self.empty.place(relx=0.5, rely=0.4, anchor="center")
        tk.Label(right, text="Click a badge to filter   ·   Double-click a row: photo folder, or SharePoint when "
                             "the license is missing", bg=BG, fg=MUTED, font=(UI, 9)).pack(anchor="w", padx=18,
                                                                                         pady=(0, 14))
        self.draw_badges()
        self.after(100, self.drain)

    # ---------- loading
    def browse_photos(self):
        chosen = filedialog.askdirectory(initialdir=self.photos.get())
        if chosen:
            self.photos.set(chosen)
            self.refresh()

    def browse_licenses(self):
        chosen = filedialog.askdirectory(initialdir=self.license_base.get())
        if chosen:
            self.license_base.set(chosen)
            self.refresh()

    def refresh(self):
        if self.busy:
            return
        photos, base = Path(self.photos.get().strip()), Path(self.license_base.get().strip())
        if not photos.is_dir() or not base.is_dir():
            sheet_ui.warn(self.root, "Folder not found",
                          f"Check the {'QA photos' if not photos.is_dir() else 'licenses'} folder, then Refresh.")
            return
        self.settings["photos"] = str(photos)
        self.save_settings(self.settings)
        self.busy = True
        self.refresh_btn.configure(state="disabled")
        self.panel.set_progress(0)
        self.panel.set_status("Reading the live sheet…")
        self.panel.start()
        start = time.monotonic()

        def work():
            try:
                rows, src = sheet_check.load(log=lambda m: None)
                if rows is None:
                    raise RuntimeError("the sheet can't be read and there's no saved copy")
                self.messages.put(("progress", 0.2, "Counting QA photos…"))
                typed, untyped = sheet_check.count_photos(photos)
                units = sheet_check.report(rows, typed, untyped)
                details = sheet_check.store_details(log=lambda m: None)
                self.messages.put(("progress", 0.35, "Reading licenses…"))
                cached = getattr(self.lc_app, "index", None)
                if cached and str(cached[0]) == str(base):
                    index = cached[1]
                else:
                    index = license_check.build_index(
                        base, lambda d, t: self.messages.put(("progress", 0.35 + 0.6 * d / max(t, 1), None)))
                    if self.lc_app is not None:
                        self.lc_app.index = (base, index, len(license_check.license_files(base)))
                for u in units:
                    if u["unit"] in ("DT", "DEL"):
                        u["license"], u["lic_notes"], u["lic_files"] = license_check.check_one(index, u["store"],
                                                                                             u["unit"])
                    else:
                        u["license"], u["lic_notes"], u["lic_files"] = "–", "Type not on the sheet", ""
                    u["overall"] = overall(u)
                self.messages.put(("done", units, details, src, photos, base, time.monotonic() - start))
            except Exception as e:
                self.messages.put(("error", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def drain(self):
        try:
            while True:
                msg = self.messages.get_nowait()
                if msg[0] == "progress":
                    self.panel.set_progress(msg[1])
                    if msg[2]:
                        self.panel.set_status(msg[2])
                elif msg[0] == "done":
                    _, self.units, self.details, src, photos, base, secs = msg
                    self.finish()
                    live = src.startswith("live")
                    self.live.configure(text="●  LIVE" if live else "●  SAVED COPY",
                                        fg="#6fcf97" if live else "#f2c94c")
                    self.source.configure(text=f"{src[0].upper()}{src[1:]}\n"
                                               f"Photos in {photos}   ·   Licenses in {base}")
                    months = sorted({u["staged"].strftime("%Y-%m") for u in self.units if u["staged"]}, reverse=True)
                    self.month_box["values"] = ["All"] + months
                    if self.month.get() not in self.month_box["values"]:
                        self.month.set("All")
                    self.loaded = True
                    self.empty.place_forget()
                    bad = sum(1 for u in self.units if u["overall"] in ("license", "photos"))
                    self.panel.set_progress(1.0)
                    self.panel.set_status(f"{len(self.units)} units · {bad} need something")
                    self.fill()
                elif msg[0] == "error":
                    self.finish()
                    self.panel.set_status("Couldn't refresh.")
                    sheet_ui.warn(self.root, "Couldn't refresh", msg[1])
        except queue.Empty:
            pass
        self.after(100, self.drain)

    def finish(self):
        self.busy = False
        self.refresh_btn.configure(state="normal")
        self.panel.stop()

    # ---------- table
    def in_month(self):
        m = self.month.get()
        return [u for u in self.units if m == "All" or (u["staged"] and u["staged"].strftime("%Y-%m") == m)]

    def draw_badges(self, counts=None, total=None):
        for w in self.badges.winfo_children():
            w.destroy()

        def badge(text, colour, state):
            b = tk.Label(self.badges, text=text, bg=colour, fg="white", font=(UI, 10, "bold"), padx=12, pady=4,
                         cursor="hand2", highlightthickness=2,
                         highlightbackground="white" if self.filter == state else BG)
            b.pack(side="left", padx=(0, 8))
            b.bind("<Button-1>", lambda e: self.set_filter(state))

        badge(f"{total if total is not None else '–'}  units", "#3c4148", None)
        short = {"good": "all good", "license": "no license", "photos": "no photos", "check": "check",
                 "waiting": "not due"}
        for state, (_, _, colour) in OVERALL.items():
            badge(f"{counts.get(state, 0) if counts else '–'}  {short[state]}", colour, state)

    def set_filter(self, state):
        self.filter = None if self.filter == state else state
        self.fill()

    def fill(self, *_):
        self.tree.delete(*self.tree.get_children())
        units, query = self.in_month(), self.search.get().strip()
        row = 0
        for i, u in enumerate(self.units):
            if u not in units:
                continue
            if self.problems.get() and u["overall"] in ("good", "waiting"):
                continue
            if self.filter and u["overall"] != self.filter:
                continue
            if query and not u["store"].startswith(query):
                continue
            pmark = {"ok": "✔", "one": "◐", "none": "✖"}.get(u["state"], "○")
            lmark = {"OK": "✔", "NOT FOUND": "✖", "WRONG FILE": "✖"}.get(u["license"], "◐" if u["license"] in
                                                                         LICENSE_LOOK else "○")
            self.tree.insert("", "end", iid=str(i), tags=(u["overall"], "ab"[row % 2]), values=(
                u["store"], u["unit"] if u["unit"] != "?" else "–",
                f"{u['staged']:%b %d, %Y}" if u["staged"] else "no date", u["status"] or "–",
                f"{pmark}  {u['photos']} · {STATE_STYLE[u['state']][0]}",
                f"{lmark}  {u['license'].capitalize() if u['license'] != 'OK' else 'OK'}",
                OVERALL[u["overall"]][0]))
            row += 1
        if self.loaded:
            self.draw_badges({s: sum(1 for u in units if u["overall"] == s) for s in OVERALL}, len(units))
            sheet_ui.count_up(self.badges)

    def selected_units(self):
        return [self.units[int(i)] for i in self.tree.selection()]

    # ---------- selected store card
    def show_details(self, units):
        for w in self.card.winfo_children():
            w.destroy()
        pad = dict(anchor="w", padx=16)
        if not units:
            tk.Label(self.card, text="Select a store to see its details.", bg=CARD, fg=MUTED,
                     font=(UI, 10)).pack(pady=20, **pad)
            return
        u = units[0]
        d = self.details.get(u["store"], {})
        tk.Label(self.card, text=f"{u['store']} {u['unit'] if u['unit'] != '?' else ''}", bg=CARD, fg="white",
                 font=(UI, 15, "bold")).pack(pady=(12, 0), **pad)
        place = ", ".join(x for x in (d.get("address"), d.get("city"), d.get("province"), d.get("postal")) if x)
        tk.Label(self.card, text=place or "Not on the sheet's address columns", bg=CARD, fg=MUTED,
                 font=(UI, 9)).pack(**pad)
        tk.Label(self.card, text=f"{d.get('product') or '–'}   ·   staged "
                                 f"{u['staged']:%b %d, %Y}" if u["staged"] else f"{d.get('product') or '–'}   ·   "
                                 "no staged date", bg=CARD, fg=MUTED, font=(UI, 9)).pack(**pad)
        line = tk.Frame(self.card, bg=CARD)
        line.pack(fill="x", padx=16, pady=(10, 0))
        pcol = STATE_STYLE[u["state"]][1]
        lcol = OVERALL["good"][1] if u["license"] == "OK" else (
            OVERALL["license"][1] if u["license"] in LICENSE_BAD else OVERALL["check"][1])
        tk.Label(line, text=f"QA photos:  {u['photos']}  ({STATE_STYLE[u['state']][0]})", bg=CARD, fg=pcol,
                 font=(UI, 10, "bold")).pack(anchor="w")
        tk.Label(line, text=f"License:  {u['license']}" + (f"  ({u['lic_notes']})" if u["lic_notes"] else ""),
                 bg=CARD, fg=lcol, font=(UI, 10, "bold"), wraplength=600, justify="left").pack(anchor="w")
        acts = tk.Frame(self.card, bg=CARD)
        acts.pack(fill="x", padx=16, pady=10)
        Button(acts, "Open photos", lambda: self.open_photos(u)).pack(side="left")
        if u["lic_files"]:
            Button(acts, "Open license", lambda: self.open_license(u)).pack(side="left", padx=8)

    # ---------- actions
    def open_best(self):
        units = self.selected_units()
        if not units:
            return
        u = units[0]
        if u["license"] in LICENSE_BAD:
            self.search_sharepoint()
        else:
            self.open_photos(u)

    def open_photos(self, u):
        root = Path(self.photos.get())
        names = {f"{u['store']} {u['unit']}", u["store"]}
        dirs = [p for p in root.rglob("*") if p.is_dir() and p.name in names]
        if not dirs:
            sheet_ui.info(self.root, f"No QA photo folder for {u['store']} {u['unit']}",
                          f"Nothing named \"{u['store']} {u['unit']}\" under {root}.")
            return
        for d in dirs[:3]:
            open_path(d)

    def open_license(self, u):
        first = Path(u["lic_files"].split("  |  ")[0])
        if sys.platform == "win32":
            subprocess.run(["explorer", "/select,", str(first)])
        else:
            open_path(first.parent)

    def search_sharepoint(self):
        """Selected stores, or with nothing selected every store in view that's missing its license,
        in one SharePoint search."""
        stores = list(dict.fromkeys(u["store"] for u in self.selected_units()))
        if not stores:
            stores = list(dict.fromkeys(u["store"] for u in self.in_month()
                                        if u["license"] in ("NOT FOUND", "WRONG FILE")))
        if not stores:
            sheet_ui.info(self.root, "Nothing missing", "No store in view is missing its license. Select rows to "
                                                        "search for them anyway.")
            return
        link = sheet_check.read_link(license_check.SHAREPOINT_FILE)
        if not link:
            sheet_ui.warn(self.root, "No SharePoint link",
                          f"Put the licenses folder's SharePoint address in {license_check.SHAREPOINT_FILE}.")
            return
        for url in license_check.sharepoint_searches(link, stores):
            webbrowser.open_new_tab(url)

    def email(self):
        chosen = self.selected_units() or self.in_month()
        results = [{"store": u["store"], "type": u["unit"], "status": u["license"]} for u in chosen]
        rows = email_request.missing_rows(results, self.details)
        if not rows:
            sheet_ui.info(self.root, "No missing licenses",
                          "Nothing selected (or in this month) is missing its license.")
            return
        from license_checker_app import EmailWindow
        EmailWindow(self.root, rows, self.lc_app.settings if self.lc_app else self.settings)


def open_path(path):
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
