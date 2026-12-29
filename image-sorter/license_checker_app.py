"""License Checker — paste store numbers and check their DT / DEL licenses.

Same look as the Image Sorter: the upload panel on the left while license files are
scanned, colour-coded results on the right (see license_check.py for the rules).
"""
import json
import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import email_request
import license_check
import sheet_check
import sheet_ui
import sounds
from image_sorter_app import (BG, CARD, FG, FIELD, MUTED, STRIPE_A, STRIPE_B, UI, Button, UploadPanel,
                              format_duration, format_eta)

# status -> (text colour, badge colour)
STATUS_STYLE = {
    "OK": ("#6fcf97", "#2f7d4f"),
    "INCOMPLETE": ("#f2c94c", "#a87b12"),
    "WRONG FOLDER": ("#f2c94c", "#a87b12"),
    "CHECK": ("#f2c94c", "#a87b12"),
    "WRONG FILE": ("#ff7b72", "#b3403a"),
    "NOT FOUND": ("#ff7b72", "#b3403a"),
    "Unknown type": ("#9aa0a6", "#4d535b"),
}
MARK = {"OK": "✔", "NOT FOUND": "✖", "WRONG FILE": "✖", "Unknown type": "○"}
SETTINGS = "license_checker.json"


def load_settings():
    try:
        return json.loads((sheet_check.data_dir() / SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(values):
    try:
        (sheet_check.data_dir() / SETTINGS).write_text(json.dumps(values), encoding="utf-8")
    except OSError:
        pass


class ResultsPanel(tk.Frame):
    """Results table with count badges, like the Image Sorter's sheet check."""

    def __init__(self, master, base_getter):
        super().__init__(master, bg=BG)
        self.base_getter = base_getter
        self.results, self.status_filter = [], None

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Lic.Treeview", background=STRIPE_A, fieldbackground=STRIPE_A, foreground=FG,
                        rowheight=28, font=(UI, 10), borderwidth=0, relief="flat")
        style.configure("Lic.Treeview.Heading", background="#33373d", foreground="#c9cdd2",
                        font=(UI, 10, "bold"), relief="flat", borderwidth=0, padding=(6, 7))
        style.map("Lic.Treeview.Heading", background=[("active", "#3c4148")])
        style.map("Lic.Treeview", background=[("selected", "#35506b")], foreground=[("selected", "white")])
        style.layout("Lic.Treeview", [("Lic.Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Lic.Vertical.TScrollbar", troughcolor=STRIPE_A, background="#3c4148",
                        bordercolor=STRIPE_A, arrowcolor=MUTED, lightcolor="#3c4148", darkcolor="#3c4148")

        tk.Label(self, text="License check", bg=BG, fg="white", font=(UI, 17, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(18, 0))
        self.source = tk.Label(self, bg=BG, fg=MUTED, font=(UI, 9), anchor="w", justify="left")
        self.source.pack(fill="x", padx=18, pady=(2, 10))
        self.badges = tk.Frame(self, bg=BG)
        self.badges.pack(fill="x", padx=18, pady=(0, 10))

        table = tk.Frame(self, bg="#33373d")
        table.pack(fill="both", expand=True, padx=18, pady=(0, 6))
        cols = [("store", "Store", 70, "center"), ("type", "Type", 55, "center"),
                ("status", "Status", 140, "w"), ("notes", "Notes", 260, "w"), ("files", "Files", 300, "w")]
        self.tree = ttk.Treeview(table, columns=[c[0] for c in cols], show="headings", style="Lic.Treeview")
        for key, title, width, anchor in cols:
            self.tree.heading(key, text=title, anchor=anchor)
            self.tree.column(key, width=width, anchor=anchor, minwidth=50, stretch=key in ("notes", "files"))
        for status, (colour, _) in STATUS_STYLE.items():
            self.tree.tag_configure(status, foreground=colour)
        self.tree.tag_configure("a", background=STRIPE_A)
        self.tree.tag_configure("b", background=STRIPE_B)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview, style="Lic.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        scroll.pack(side="right", fill="y", pady=1, padx=(0, 1))
        self.tree.bind("<Double-1>", self.open_file)

        self.empty = tk.Label(self.tree, text="Paste store numbers on the left\nand click Check.",
                              bg=STRIPE_A, fg=MUTED, font=(UI, 12))
        self.empty.place(relx=0.5, rely=0.4, anchor="center")
        tk.Label(self, text="Click a badge to filter   ·   Double-click a row to open its license file "
                            "(or SharePoint when there's none here)",
                 bg=BG, fg=MUTED, font=(UI, 9)).pack(anchor="w", padx=18, pady=(0, 14))
        self.draw_badges()

    def draw_badges(self):
        for w in self.badges.winfo_children():
            w.destroy()
        counts = {}
        for r in self.results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1

        def badge(text, colour, status):
            b = tk.Label(self.badges, text=text, bg=colour, fg="white", font=(UI, 10, "bold"), padx=12, pady=4,
                         cursor="hand2", highlightthickness=2,
                         highlightbackground="white" if self.status_filter == status else BG)
            b.pack(side="left", padx=(0, 8), pady=(0, 4))
            b.bind("<Button-1>", lambda e: self.set_filter(status))

        badge(f"{len(self.results) if self.results else '–'}  checked", "#3c4148", None)
        for status in ("OK", "INCOMPLETE", "WRONG FOLDER", "CHECK", "WRONG FILE", "NOT FOUND", "Unknown type"):
            if counts.get(status) or status in ("OK", "INCOMPLETE", "NOT FOUND"):
                badge(f"{counts.get(status, '–' if not self.results else 0)}  {status.lower()}",
                      STATUS_STYLE[status][1], status)

    def set_filter(self, status):
        self.status_filter = None if self.status_filter == status else status
        self.fill()

    def show(self, results, base, files):
        self.results = results
        self.status_filter = None
        self.source.configure(text=f"Licenses in {base}  ({files} license files scanned)")
        self.empty.place_forget()
        self.fill()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        row = 0
        for i, r in enumerate(self.results):
            if self.status_filter and r["status"] != self.status_filter:
                continue
            mark = MARK.get(r["status"], "◐")
            names = "  |  ".join(Path(p).name for p in r["files"].split("  |  ")) if r["files"] else "–"
            self.tree.insert("", "end", iid=str(i), tags=(r["status"], "ab"[row % 2]), values=(
                r["store"], r["type"], f"{mark}  {r['status']}", r["notes"] or "–", names))
            row += 1
        self.draw_badges()
        sheet_ui.count_up(self.badges)

    def selected_stores(self):
        return list(dict.fromkeys(self.results[int(i)]["store"] for i in self.tree.selection()))

    def open_file(self, _event):
        item = self.tree.focus()
        if not item:
            return
        r = self.results[int(item)]
        if not r["files"]:
            self.search_sharepoint([r["store"]])   # nothing here: look on SharePoint
            return
        first = Path(self.base_getter()) / r["files"].split("  |  ")[0]
        if sys.platform == "win32":
            subprocess.run(["explorer", "/select,", str(first)])
        else:
            subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(first.parent)])

    def missing_stores(self):
        return list(dict.fromkeys(r["store"] for r in self.results if r["status"] in ("NOT FOUND", "WRONG FILE")))

    def search_sharepoint(self, stores=None):
        """Open SharePoint in the browser, searched for the selected stores - or, with nothing selected,
        every store that's missing its license - in one search."""
        stores = stores or self.selected_stores() or self.missing_stores()
        top = self.winfo_toplevel()
        if not stores:
            messagebox.showinfo("License Checker", "Nothing is missing. Select stores in the results to search "
                                "for them anyway.", parent=top)
            return
        open_sharepoint(stores, top)


def open_sharepoint(stores, parent=None):
    """One browser search for all the stores (a tab per 20 stores). False if no link is set."""
    link = sheet_check.read_link(license_check.SHAREPOINT_FILE)
    if not link:
        messagebox.showwarning("License Checker", f"No SharePoint link is set.\n\nPut the licenses folder's "
                               f"SharePoint address in {license_check.SHAREPOINT_FILE} beside the program.",
                               parent=parent)
        return False
    for url in license_check.sharepoint_searches(link, stores):
        webbrowser.open_new_tab(url)
    return True


class EmailWindow:
    """Preview of the license request email in a Mac-style sheet, with To/Cc/name remembered."""

    def __init__(self, master, rows, settings):
        self.sheet = sheet_ui.Sheet(master, 1040, 680, bg=BG)
        self.root, body = master, self.sheet.body
        self.all_rows, self.settings = rows, settings
        self.include = {r["store"]: tk.BooleanVar(value=True) for r in rows}
        label = dict(bg=BG, fg="#c9cdd2", font=(UI, 10))
        entry = dict(bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=(UI, 10), highlightthickness=1,
                     highlightbackground="#44484f", highlightcolor="#8fb3d9")

        tk.Label(body, text="License request email", bg=BG, fg="white", font=(UI, 16, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(6, 0))
        tk.Label(body, text="Nothing is sent from here. Search SharePoint for these stores, untick any you find "
                            "there, then copy the email into Outlook or open it as a draft and send it yourself.",
                 bg=BG, fg=MUTED, font=(UI, 9), anchor="w", justify="left", wraplength=980).pack(fill="x", padx=18)

        picks = tk.Frame(body, bg=BG)
        picks.pack(fill="x", padx=18, pady=(10, 0))
        top_line = tk.Frame(picks, bg=BG)
        top_line.pack(fill="x")
        Button(top_line, "Search these on SharePoint", self.search, colour="#2b6cb0",
               text_colour="white").pack(side="left")
        self.count = tk.Label(top_line, text="", bg=BG, fg="#c9cdd2", font=(UI, 10))
        self.count.pack(side="left", padx=12)
        grid = tk.Frame(picks, bg=BG)
        grid.pack(fill="x", pady=(6, 0))
        for i, r in enumerate(rows):
            tk.Checkbutton(grid, text=f"{r['store']} {r['types']}", variable=self.include[r["store"]],
                           command=self.ticked, bg=BG, fg=FG, selectcolor=FIELD, activebackground=BG,
                           activeforeground="white", font=(UI, 10), anchor="w").grid(
                row=i // 8, column=i % 8, sticky="w", padx=(0, 14))

        form = tk.Frame(body, bg=BG)
        form.pack(fill="x", padx=18, pady=(12, 6))
        form.columnconfigure(1, weight=1)
        self.to = tk.StringVar(value=settings.get("email_to", ""))
        self.cc = tk.StringVar(value=settings.get("email_cc", ""))
        self.name = tk.StringVar(value=settings.get("email_name", ""))
        self.subject = tk.StringVar(value=email_request.subject(rows))
        self.auto_subject = self.subject.get()
        for i, (text, var) in enumerate([("To", self.to), ("Cc", self.cc), ("Subject", self.subject),
                                          ("Sign as", self.name)]):
            tk.Label(form, text=text, **label).grid(row=i, column=0, sticky="w", padx=(0, 10), pady=3)
            tk.Entry(form, textvariable=var, **entry).grid(row=i, column=1, sticky="ew", ipady=4, pady=3)
        tk.Label(form, text="addresses separated by ;  ·  remembered for next time", bg=BG, fg=MUTED,
                 font=(UI, 8)).grid(row=1, column=1, sticky="e", padx=6)

        self.preview = tk.Text(body, bg="white", fg="#222222", relief="flat", font=(UI, 10), padx=14, pady=12,
                               height=10, wrap="word")
        self.preview.pack(fill="both", expand=True, padx=18, pady=(6, 4))
        self.preview.tag_configure("row", background="#c9d7f2", font=("Consolas", 10))
        self.preview.tag_configure("warn", foreground="#b3403a")
        self.name.trace_add("write", lambda *_: self.render())
        self.ticked()

        missing = [r["store"] for r in rows if not r["on_sheet"]]
        if missing:
            tk.Label(body, text=f"Not on the Acrelec sheet, so no address: {', '.join(missing)} - fill it in "
                                "after pasting.", bg=BG, fg="#ff7b72", font=(UI, 9), anchor="w").pack(fill="x", padx=18)

        buttons = tk.Frame(body, bg=BG)
        buttons.pack(fill="x", padx=18, pady=(6, 6))
        Button(buttons, "Copy email", self.copy, colour="#3fa34d", text_colour="white").pack(side="left")
        Button(buttons, "Open as Outlook draft", self.draft, colour="#2b6cb0", text_colour="white").pack(
            side="left", padx=8)
        Button(buttons, "Close", self.sheet.close).pack(side="right")
        self.status = tk.Label(buttons, text="", bg=BG, fg="#6fcf97", font=(UI, 10))
        self.status.pack(side="left", padx=12)

    @property
    def rows(self):
        return [r for r in self.all_rows if self.include[r["store"]].get()]

    def ticked(self):
        n, total = len(self.rows), len(self.all_rows)
        self.count.configure(text=f"{n} of {total} store{'s' if total != 1 else ''} in the email"
                                  + ("" if n == total else f"  ·  {total - n} found on SharePoint"))
        if self.rows and self.subject.get() == self.auto_subject:      # keep a subject the user typed
            self.auto_subject = email_request.subject(self.rows)
            self.subject.set(self.auto_subject)
        self.render()

    def search(self):
        open_sharepoint([r["store"] for r in self.rows] or [r["store"] for r in self.all_rows], self.root)

    def render(self):
        t = self.preview
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", f"{email_request.GREETING}\n\n{email_request.ASK}\n\n")
        if not self.rows:
            t.insert("end", "  (every store is unticked - nothing to ask for)  \n", "warn")
        widths = {c: max([len(r[c]) for r in self.rows] or [0]) for c in email_request.COLS}
        for r in self.rows:
            line = "   ".join(r[c].ljust(widths[c]) for c in email_request.COLS)
            t.insert("end", f"  {line}  \n", "row")
        name = self.name.get().strip()
        t.insert("end", "\nThanks,\n" + (name if name else "(your name)"), () if name else ("warn",))
        t.configure(state="disabled")

    def remember(self):
        self.settings.update(email_to=self.to.get().strip(), email_cc=self.cc.get().strip(),
                             email_name=self.name.get().strip())
        save_settings(self.settings)

    def copy(self):
        if not self.rows:
            self.status.configure(text="Every store is unticked - nothing to send.", fg="#f2c94c")
            return
        self.status.configure(fg="#6fcf97")
        self.remember()
        name = self.name.get().strip()
        try:
            email_request.copy_to_clipboard(email_request.html_body(self.rows, name),
                                            email_request.plain_text(self.rows, name))
        except OSError as e:
            messagebox.showwarning("License Checker", f"Couldn't copy: {e}", parent=self.root)
            return
        sounds.play("click")
        self.status.configure(text="Copied - paste into a new email in Outlook (the table keeps its format).")

    def draft(self):
        if not self.rows:
            self.status.configure(text="Every store is unticked - nothing to send.", fg="#f2c94c")
            return
        self.status.configure(fg="#6fcf97")
        self.remember()
        path = sheet_check.data_dir() / "License request.eml"
        try:
            email_request.write_draft(path, self.to.get().strip(), self.cc.get().strip(),
                                      self.subject.get().strip(), self.rows, self.name.get().strip())
            email_request.open_file(path)
        except OSError as e:
            messagebox.showwarning("License Checker", f"Couldn't open the draft: {e}\n\nUse Copy email instead.",
                                   parent=self.root)
            return
        self.status.configure(text="Opened as a draft - check it and click Send in Outlook.")


class App:
    def __init__(self, root, parent=None):
        """parent: build into this frame (a tab of the combined app) instead of the whole window."""
        self.root = root
        self.messages = queue.Queue()
        self.index = None
        self.settings = load_settings()
        host = parent or root

        if parent is None:
            root.title("License Checker")
            icon = sheet_check.bundled_dir() / "license_icon.ico"
            if icon.is_file():
                try:
                    root.iconbitmap(default=str(icon))
                except tk.TclError:
                    pass
            root.geometry("1440x720")
            root.minsize(1240, 600)
            root.configure(bg=BG)

        left = tk.Frame(host, bg=BG)
        left.pack(side="left", fill="y")
        tk.Frame(host, bg="#44484f", width=2).pack(side="left", fill="y", pady=16)
        self.results = ResultsPanel(host, lambda: self.base.get())
        self.results.pack(side="left", fill="both", expand=True)

        self.panel = UploadPanel(left, target="Checked")
        self.panel.pack(pady=(16, 8), padx=20)
        self.panel.set_source("Licenses")

        # Licenses folder (local MCD Licenses, or a OneDrive-synced SharePoint folder)
        tk.Label(left, text="Licenses folder:", bg=BG, fg="#c9cdd2", font=(UI, 10)).pack(anchor="w", padx=20)
        row = tk.Frame(left, bg=BG)
        row.pack(fill="x", padx=20, pady=(2, 8))
        self.base = tk.StringVar(value=self.settings.get("base") or str(license_check.default_base()))
        tk.Entry(row, textvariable=self.base, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                 font=(UI, 10), highlightthickness=1, highlightbackground="#555a61",
                 highlightcolor="#8fb3d9").pack(side="left", fill="x", expand=True, ipady=5)
        Button(row, "Browse…", self.browse).pack(side="left", padx=(8, 0))

        tk.Label(left, text="Paste store numbers + type (DT / DEL), one per line:", bg=BG, fg="#c9cdd2",
                 font=(UI, 10)).pack(anchor="w", padx=20)
        self.box = tk.Text(left, height=6, bg=CARD, fg=FG, insertbackground=FG, relief="flat",
                           font=("Consolas", 11), padx=10, pady=8, highlightthickness=1,
                           highlightbackground="#44484f", highlightcolor="#8fb3d9", undo=True)
        self.box.pack(fill="both", expand=True, padx=20, pady=(2, 8))

        buttons = tk.Frame(left, bg=BG)
        buttons.pack(fill="x", padx=20, pady=(0, 16))
        self.check_btn = Button(buttons, "Check", self.check, colour="#3fa34d", text_colour="white")
        self.check_btn.pack(side="left")
        self.rescan_btn = Button(buttons, "Rescan", self.rescan)
        self.rescan_btn.pack(side="left", padx=8)
        Button(buttons, "Copy results", self.copy).pack(side="right")
        Button(buttons, "Search SharePoint", lambda: self.results.search_sharepoint(),
               colour="#2b6cb0", text_colour="white").pack(side="right", padx=8)
        self.email_btn = Button(buttons, "Email request", self.email, colour="#b7791f", text_colour="white")
        self.email_btn.pack(side="right")

        if parent is None:
            root.bind("<Control-Return>", lambda e: self.check())
        else:   # in the combined app, only while typing in the store list
            self.box.bind("<Control-Return>", lambda e: (self.check(), "break")[1])
        self.root.after(100, self.drain)
        threading.Thread(target=sounds.prepare, daemon=True).start()

    # ---- folder

    def browse(self):
        chosen = filedialog.askdirectory(initialdir=self.base.get() or str(Path.home()))
        if chosen:
            self.base.set(chosen)
            self.index = None

    def get_base(self):
        base = Path(self.base.get().strip()).expanduser()
        if not license_check.license_tops(base):
            messagebox.showwarning("License Checker", "That folder has no DT / DEL license folders.\n\n"
                                   "Choose the folder that holds \"MCD DT\" and \"MCD DEL\" (or SharePoint's "
                                   "\"POS DRIVE THRU LICENSES\" and \"POS DELIVERY LICENSES\").")
            return None
        if str(base) != self.settings.get("base"):
            self.settings["base"] = str(base)
            save_settings(self.settings)
        return base

    # ---- actions

    def check(self):
        base = self.get_base()
        if not base:
            return
        lines = self.box.get("1.0", "end").splitlines()
        if not any(license_check.LINE.search(l) for l in lines):
            messagebox.showinfo("License Checker", "Paste some store numbers first, e.g.\n\n10007 DEL\n10001 DT")
            return
        self.busy(True)
        sounds.play("start")
        self.run_start = time.monotonic()

        def work():
            try:
                if self.index is None or self.index[0] != base:
                    self.messages.put(("status", "Scanning license files…"))
                    self.index = (base, license_check.build_index(base, self.progress), None)
                    self.index = (base, self.index[1], len(license_check.license_files(base)))
                results = license_check.check_lines(self.index[1], lines)
                self.messages.put(("results", results, str(base), self.index[2]))
            except Exception as e:
                self.messages.put(("status", f"Error: {e}"))
            self.messages.put(None)

        threading.Thread(target=work, daemon=True).start()

    def rescan(self):
        self.index = None
        self.check()

    def email(self):
        """Draft a license request for the stores with no license (the selected ones, if any are selected)."""
        results = self.results.results
        chosen = [results[int(i)] for i in self.results.tree.selection()]
        pool = chosen or results
        if not any(r["status"] in ("NOT FOUND", "WRONG FILE") for r in pool):
            messagebox.showinfo("License Checker", "No missing licenses to ask for.\n\nRun Check first; the email "
                                "lists the stores that come back NOT FOUND or WRONG FILE.")
            return
        self.email_btn.configure(state="disabled")
        self.panel.set_status("Looking up store addresses…")

        def work():
            try:
                details = sheet_check.store_details(log=lambda m: None)
            except Exception:
                details = {}
            self.messages.put(("email", email_request.missing_rows(pool, details)))

        threading.Thread(target=work, daemon=True).start()

    def copy(self):
        rows = self.results.results
        if not rows:
            return
        text = "Store\tType\tStatus\tNotes\tFiles\n" + "".join(
            f"{r['store']}\t{r['type']}\t{r['status']}\t{r['notes']}\t{r['files']}\n" for r in rows)
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.panel.set_status("Results copied - paste into Excel.")
        sounds.play("click")

    # ---- worker messages

    def busy(self, on):
        state = "disabled" if on else "normal"
        self.check_btn.configure(state=state)
        self.rescan_btn.configure(state=state)
        if on:
            self.panel.set_progress(0)
            self.panel.set_status("Checking…")
            self.panel.start()
        else:
            self.panel.stop()

    def progress(self, done, total):
        self.messages.put(("progress", done, total, time.monotonic()))

    def drain(self):
        while not self.messages.empty():
            msg = self.messages.get()
            if msg is None:
                self.busy(False)
                self.panel.set_progress(1.0)
                sounds.play("complete")
            elif msg[0] == "progress":
                done, total, now = msg[1:]
                if done <= 1:
                    self.scan_start = now
                self.panel.set_progress(done / total if total else 1)
                if 1 < done < total:
                    left = (now - self.scan_start) / done * (total - done)
                    self.panel.set_status(f"Estimated Time: {format_eta(left)}")
            elif msg[0] == "status":
                self.panel.set_status(msg[1])
            elif msg[0] == "email":
                self.email_btn.configure(state="normal")
                self.panel.set_status(f"Email for {len(msg[1])} store(s) ready.")
                if sheet_ui.Sheet.open_sheet is None:
                    EmailWindow(self.root, msg[1], self.settings)
            elif msg[0] == "results":
                results, base, files = msg[1:]
                self.results.show(results, base, files)
                ok = sum(1 for r in results if r["status"] == "OK")
                self.panel.set_status(f"{ok} of {len(results)} OK  ·  "
                                      f"{format_duration(time.monotonic() - self.run_start)}")
        self.root.after(100, self.drain)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
