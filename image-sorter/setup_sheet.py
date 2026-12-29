"""First-run setup for MCD Project: find the licenses and QA photos folders on this PC.

Shown as a sheet the first time the app opens (and from the gear button). It searches the usual
places - Desktop, Documents, Downloads, OneDrive and SharePoint-synced folders - fills in what it
finds, checks each folder live, and saves the choice in this PC's settings.
"""
import os
import re
import threading
import tkinter as tk
import types
from pathlib import Path
from tkinter import filedialog

import license_check
import sheet_check
import sheet_ui
import tour
from image_sorter_app import BG, FG, FIELD, MUTED, UI, Button

MONTH_FOLDER = re.compile(r"^\d{6}_*$")          # "202612__"
MAX_DIRS = 4000                                   # don't wander the whole disk
SKIP = {"appdata", "node_modules", ".git", "$recycle.bin", "windows", "program files", "program files (x86)"}


def search_roots():
    home = Path.home()
    roots = [home / "Desktop", home / "Documents", home / "Downloads", home]
    for key in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        if os.environ.get(key):
            p = Path(os.environ[key])
            roots += [p, p / "Desktop", p / "Documents"]
    # OneDrive / SharePoint sync folders sit in the user folder: "OneDrive - Company", "Company"
    try:
        roots += [d for d in home.iterdir() if d.is_dir() and d.name.lower().startswith("onedrive")]
    except OSError:
        pass
    seen, out = set(), []
    for r in roots:
        key = str(r).lower()
        if key not in seen and r.is_dir():
            seen.add(key)
            out.append(r)
    return out


def walk(roots, depth=4):
    """Folders under roots, breadth first, a few levels deep."""
    count, queue = 0, [(r, 0) for r in roots]
    seen = set()
    while queue and count < MAX_DIRS:
        d, level = queue.pop(0)
        key = str(d).lower()
        if key in seen:
            continue
        seen.add(key)
        count += 1
        yield d
        if level >= depth:
            continue
        try:
            kids = sorted((k for k in d.iterdir() if k.is_dir()), key=lambda k: k.name.lower())
        except OSError:
            continue
        queue += [(k, level + 1) for k in kids if k.name.lower() not in SKIP and not k.name.startswith(".")]


def looks_like_licenses(d):
    try:
        return bool(license_check.license_tops(d))
    except OSError:                                # protected folders like "My Music"
        return False


def looks_like_photos(d):
    try:
        kids = [k for k in d.iterdir() if k.is_dir()]
    except OSError:
        return False
    if any(MONTH_FOLDER.match(k.name) for k in kids):
        return True
    return sum(1 for k in kids if sheet_check.UNIT_FOLDER.match(k.name)) >= 3


def detect():
    """(licenses folder or None, photos folder or None), preferring the usual names."""
    lic, photos = [], []
    for d in walk(search_roots()):
        if looks_like_licenses(d):
            lic.append(d)
        if looks_like_photos(d) and not d.name.lower().startswith("_"):
            photos.append(d)
    pick = lambda found, name: next((d for d in found if d.name.lower() == name), found[0] if found else None)
    return pick(lic, "mcd licenses"), pick(photos, "mcd photos")


def check_licenses(path):
    p = Path(path)
    if not str(path).strip() or not p.is_dir():
        return False, "Folder not found."
    try:
        tops = license_check.license_tops(p)
    except OSError:
        return False, "Windows won't let the app open this folder."
    kinds = sorted({t for _, t in tops}, key=lambda t: t != "DT")
    if not kinds:
        return False, "No \"MCD DT\" / \"MCD DEL\" (or SharePoint DRIVE THRU / DELIVERY) folders in here."
    return True, f"Found {' and '.join(kinds)} license folders."


def check_photos(path):
    p = Path(path)
    if not str(path).strip() or not p.is_dir():
        return False, "Folder not found."
    units = 0
    for d in walk([p], depth=2):
        if sheet_check.UNIT_FOLDER.match(d.name):
            units += 1
    if units == 0:
        return False, "No store folders (like \"7958 DT\") in here yet - fine for a new folder."
    return True, f"Found {units} store folder{'s' if units != 1 else ''}."


class SetupSheet:
    def __init__(self, root, licenses_var, photos_var, on_done):
        self.root, self.on_done = root, on_done
        self.lic, self.photos = licenses_var, photos_var
        self.sheet = sheet_ui.Sheet(root, 820, 470, bg=BG, on_close=self.closed)
        self.saved = False
        body = self.sheet.body

        top = tk.Frame(body, bg=BG)
        top.pack(fill="x", padx=22, pady=(4, 0))
        mascot = tk.Canvas(top, width=140, height=200, bg=BG, highlightthickness=0)
        mascot.pack(side="left")
        tour.Tour.draw_mascot(types.SimpleNamespace(c=mascot, walk_phase=0.0), walking=False)
        text = tk.Frame(top, bg=BG)
        text.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=(18, 0))
        tk.Label(text, text="Let's set up MCD Project", bg=BG, fg="white", font=(UI, 17, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(text, text="Point me at this PC's licenses and QA photos. I've looked in the usual places "
                            "(Desktop, Documents, OneDrive and SharePoint-synced folders) and filled in what I "
                            "found. The Acrelec sheet and SharePoint are online, so they need no setup.",
                 bg=BG, fg="#c9cdd2", font=(UI, 10), justify="left", wraplength=560, anchor="w").pack(fill="x",
                                                                                                    pady=(6, 0))
        self.finding = tk.Label(text, text="", bg=BG, fg="#f2c94c", font=(UI, 9), anchor="w")
        self.finding.pack(fill="x", pady=(8, 0))

        form = tk.Frame(body, bg=BG)
        form.pack(fill="x", padx=22, pady=(4, 0))
        form.columnconfigure(1, weight=1)
        self.status = {}
        rows = (("Licenses folder", self.lic, "Used by the Licenses and Stores tabs.", check_licenses),
                ("QA photos folder", self.photos, "Sorted store photo folders, used by the Stores tab.",
                 check_photos))
        for r, (name, var, hint, check) in enumerate(rows):
            tk.Label(form, text=name, bg=BG, fg="white", font=(UI, 10, "bold")).grid(row=r * 2, column=0, sticky="w",
                                                                                   pady=(10, 0), padx=(0, 12))
            tk.Entry(form, textvariable=var, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=(UI, 10),
                     highlightthickness=1, highlightbackground="#555a61", highlightcolor="#8fb3d9").grid(
                row=r * 2, column=1, sticky="ew", ipady=5, pady=(10, 0))
            Button(form, "Browse…", lambda v=var: self.browse(v)).grid(row=r * 2, column=2, padx=(8, 0), pady=(10, 0))
            st = tk.Label(form, text=hint, bg=BG, fg=MUTED, font=(UI, 9), anchor="w")
            st.grid(row=r * 2 + 1, column=1, columnspan=2, sticky="w", pady=(2, 0))
            self.status[str(var)] = (st, check)
            var.trace_add("write", lambda *_, v=var: self.validate(v))

        buttons = tk.Frame(body, bg=BG)
        buttons.pack(fill="x", side="bottom", padx=22, pady=(0, 6))
        Button(buttons, "Save and continue", self.save, colour="#3fa34d", text_colour="white").pack(side="right")
        Button(buttons, "Skip for now", self.sheet.close).pack(side="right", padx=8)
        tk.Label(buttons, text="Change these any time with the ⚙ button.", bg=BG, fg=MUTED,
                 font=(UI, 9)).pack(side="left")

        for v in (self.lic, self.photos):
            self.validate(v)
        if not (check_licenses(self.lic.get())[0] and check_photos(self.photos.get())[0]):
            self.finding.configure(text="Looking for your folders…")
            threading.Thread(target=self.detect, daemon=True).start()
        else:
            self.finding.configure(text="Both folders are already set - just confirm.", fg="#6fcf97")

    def detect(self):
        lic, photos = detect()
        self.root.after(0, lambda: self.found(lic, photos))

    def found(self, lic, photos):
        try:
            got = []
            if lic and not check_licenses(self.lic.get())[0]:
                self.lic.set(str(lic)); got.append("licenses")
            if photos and not check_photos(self.photos.get())[0]:
                self.photos.set(str(photos)); got.append("QA photos")
            ok = check_licenses(self.lic.get())[0] and check_photos(self.photos.get())[0]
            self.finding.configure(
                text=("Found your " + " and ".join(got) + " folder" + ("s" if len(got) > 1 else "") + " - check "
                      "them and save." if got else "Couldn't find them automatically - use Browse.")
                if not ok or got else "Both folders are set - just confirm.",
                fg="#6fcf97" if ok else "#f2c94c")
        except tk.TclError:
            pass  # closed meanwhile

    def browse(self, var):
        start = var.get() if Path(var.get()).is_dir() else str(Path.home())
        chosen = filedialog.askdirectory(initialdir=start, parent=self.sheet.win)
        if chosen:
            var.set(str(Path(chosen)))

    def validate(self, var):
        label, check = self.status[str(var)]
        if not var.get().strip():
            label.configure(text="Not set - the tabs that use it will ask for it.", fg="#f2c94c")
            return
        ok, msg = check(var.get())
        label.configure(text=("✔  " if ok else "✖  ") + msg, fg="#6fcf97" if ok else "#ff7b72")

    def save(self):
        self.saved = True
        self.sheet.close()

    def closed(self):
        self.on_done(self.saved)
