"""Image Sorter — pick a folder of images and sort it.

Each photo's store label is read on its own and the photo goes into a folder
per store unit, e.g. "7958 DT" (see sort_images.py for the rules). Preview
shows what would happen without moving anything.

The window is styled after the "Upload Data" task in Among Us.
"""
import os
import queue
import random
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

import sheet_check
import sheet_ui
import sounds
from sort_images import sort_folder

# Colours and font for the upload panel
BEZEL = "#8e9297"
PANEL = "#4b7aa6"
STRIPE = "#5784ae"
STRIPE_LIGHT = "#6690b8"
OUTLINE = "#15171a"
FOLDER = "#f7d79c"
FOLDER_DARK = "#e5bf7f"
FOLDER_EDGE = "#c9a45e"
PAPER = "#eef2f6"
PAPER_EDGE = "#b9c3cd"
# Crewmate colours as (body, backpack shade); it changes colour on every jump.
CREW_COLOURS = [
    ("#c51111", "#7a0838"),  # red
    ("#132ed1", "#09158e"),  # blue
    ("#117f2d", "#0a4d2e"),  # green
    ("#ed54ba", "#ab2bad"),  # pink
    ("#ef7d0d", "#b33e15"),  # orange
    ("#f5f557", "#c38823"),  # yellow
    ("#3f474e", "#1e1f26"),  # black
    ("#d6e0f0", "#8394bf"),  # white
    ("#6b2fbb", "#3b177c"),  # purple
    ("#71491e", "#5e2615"),  # brown
    ("#38fedc", "#24a8be"),  # cyan
    ("#50ef39", "#15a742"),  # lime
]
VISOR = "#95cade"
CREW_SCALE = 1.4
BAR_GREEN = "#228b22"
FONT = ("Consolas", 17, "bold")

# Colours for the controls under the panel
BG = "#2b2e33"
FG = "#e6e8eb"
FIELD = "#1e2024"

W, H = 680, 330                      # panel canvas size
BAR = (100, 245, 515, 271)           # progress bar track
CREW_FROM, CREW_TO = (122, 50), (522, 70)   # where the crewmate jumps out and lands


def format_duration(secs):
    secs = round(secs)
    if secs < 60:
        return f"{secs} sec"
    mins, secs = divmod(secs, 60)
    if mins < 60:
        return f"{mins} min {secs:02d} sec"
    hours, mins = divmod(mins, 60)
    return f"{hours} hr {mins:02d} min"


def format_eta(secs):
    """Among Us style: "14m 41s"."""
    mins, secs = divmod(round(secs), 60)
    hours, mins = divmod(mins, 60)
    return f"{hours}h {mins:02d}m" if hours else f"{mins}m {secs:02d}s"


def round_rect(x0, y0, x1, y1, r):
    """Points for a rounded rectangle, drawn as a smoothed polygon."""
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
            x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]


class UploadPanel(tk.Canvas):
    """Two folders, a crewmate running between them, a progress bar and a status line."""

    def __init__(self, master, target="Store Folders"):
        super().__init__(master, width=W, height=H, bg=BEZEL, highlightthickness=0)
        self.busy = False
        self.crew_t = 0.0
        self.crew_at = CREW_FROM
        self.crew_colour = CREW_COLOURS[0]
        self.frame = 0

        # Panel with glossy diagonal stripes, inside a dark border
        self.create_polygon(round_rect(14, 14, W - 14, H - 14, 18), smooth=True, fill=PANEL)
        top, bottom, slant = 17, H - 17, 170
        for x, width, colour in [(40, 70, STRIPE), (130, 14, STRIPE_LIGHT), (250, 110, STRIPE),
                                 (395, 18, STRIPE_LIGHT), (440, 60, STRIPE)]:
            self.create_polygon(x, bottom, x + width, bottom, x + width + slant, top, x + slant, top,
                                fill=colour, outline="")
        self.create_polygon(round_rect(14, 14, W - 14, H - 14, 18), smooth=True, fill="",
                            outline=OUTLINE, width=5)

        # Left: a closed folder with papers sticking out
        self.create_polygon(round_rect(70, 64, 112, 92, 6), smooth=True, fill=FOLDER,
                            outline=FOLDER_EDGE, width=3)
        self.create_polygon(98, 86, 126, 50, 152, 86, fill=PAPER, outline=PAPER_EDGE, width=2)
        self.create_polygon(130, 86, 165, 44, 202, 86, fill=PAPER, outline=PAPER_EDGE, width=2)
        self.create_rectangle(70, 82, 235, 192, fill=FOLDER, outline=FOLDER_EDGE, width=3)

        # Right: an open folder; the crewmate lands in between its back and front
        self.create_polygon(round_rect(478, 64, 520, 92, 6), smooth=True, fill=FOLDER,
                            outline=FOLDER_EDGE, width=3)
        self.create_rectangle(478, 82, 612, 192, fill=FOLDER, outline=FOLDER_EDGE, width=3)
        self.crewmate(*CREW_FROM)
        self.itemconfigure("crew", state="hidden")
        self.create_polygon(440, 112, 584, 112, 612, 192, 468, 192, fill=FOLDER_DARK,
                            outline=FOLDER_EDGE, width=3)

        self.from_label = self.text(152, 215, "Photos")
        self.text(545, 215, target)

        # Progress bar, percentage and status line
        self.create_polygon(round_rect(*BAR, 10), smooth=True, fill="white", outline=OUTLINE, width=3)
        self.bar_fill = self.create_polygon(round_rect(*BAR, 10), smooth=True, fill=BAR_GREEN,
                                            outline=OUTLINE, width=3, state="hidden")
        self.percent = self.text(545, 258, "0%", anchor="w")
        self.status = self.text(80, 297, "Ready.", anchor="w")

    def crewmate(self, x, y):
        """A crewmate facing right, top-left corner at x, y. Legs come in two poses
        (tags "stepA" and "stepB") that are swapped to make it run; "crew_body" and
        "crew_shade" are the parts recoloured by set_crew_colour()."""
        def part(x0, y0, x1, y1, r, fill, tags=()):
            k = CREW_SCALE
            self.create_polygon(round_rect(x + x0 * k, y + y0 * k, x + x1 * k, y + y1 * k, r * k), smooth=True,
                                fill=fill, outline=OUTLINE, width=3, tags=("crew",) + tags)
        body, shade = self.crew_colour
        part(8, 34, 17, 45, 3, body, ("crew_body", "stepA"))    # back leg down
        part(21, 34, 30, 41, 3, body, ("crew_body", "stepA"))   # front leg up
        part(8, 34, 17, 41, 3, body, ("crew_body", "stepB"))    # back leg up
        part(21, 34, 30, 45, 3, body, ("crew_body", "stepB"))   # front leg down
        part(0, 12, 10, 32, 4, shade, ("crew_shade",))           # backpack
        part(5, 2, 33, 38, 13, body, ("crew_body",))             # body
        part(17, 9, 37, 21, 6, VISOR)                            # visor
        k = CREW_SCALE
        self.create_polygon(round_rect(x + 26 * k, y + 11 * k, x + 33 * k, y + 15 * k, 2 * k), smooth=True,
                            fill="white", outline="", tags="crew")

    def set_crew_colour(self):
        """Switch the crewmate to a random colour, never the same one twice in a row."""
        self.crew_colour = random.choice([c for c in CREW_COLOURS if c != self.crew_colour])
        body, shade = self.crew_colour
        self.itemconfigure("crew_body", fill=body)
        self.itemconfigure("crew_shade", fill=shade)

    def text(self, x, y, value, anchor="center"):
        """White text with a dark drop shadow; returns both items so they change together."""
        shadow = self.create_text(x + 2, y + 2, text=value, fill=OUTLINE, font=FONT, anchor=anchor)
        front = self.create_text(x, y, text=value, fill="white", font=FONT, anchor=anchor)
        return shadow, front

    def set_text(self, items, value):
        for item in items:
            self.itemconfigure(item, text=value)

    def set_source(self, name):
        self.set_text(self.from_label, name if len(name) <= 14 else name[:13] + "…")

    def set_status(self, value):
        self.set_text(self.status, value)

    def set_progress(self, fraction):
        """Glide the bar to the new value instead of jumping (a reset to 0 is immediate)."""
        target = max(0.0, min(1.0, fraction))
        shown = getattr(self, "_bar_shown", 0.0)
        self._bar_target = target
        if target < shown:
            self._bar_shown = target
            self._draw_bar(target)
        elif not getattr(self, "_bar_gliding", False):
            self._bar_gliding = True
            self._glide_bar()

    def _glide_bar(self):
        shown, target = getattr(self, "_bar_shown", 0.0), self._bar_target
        shown += max((target - shown) * 0.18, 0.002)
        if shown >= target - 0.001:
            shown = target
        self._bar_shown = shown
        self._draw_bar(shown)
        if shown < target:
            self.after(16, self._glide_bar)
        else:
            self._bar_gliding = False

    def _draw_bar(self, fraction):
        x0, y0, x1, y1 = BAR
        right = x0 + (x1 - x0) * fraction
        if right - x0 < 6:
            self.itemconfigure(self.bar_fill, state="hidden")
        else:
            self.coords(self.bar_fill, *round_rect(x0, y0, right, y1, 10))
            self.itemconfigure(self.bar_fill, state="normal")
        self.set_text(self.percent, f"{round(fraction * 100)}%")

    def start(self):
        if self.busy:
            return
        self.busy = True
        self.crew_t = 0.0
        self.itemconfigure("crew", state="normal")
        self.run_crewmate()

    def stop(self):
        self.busy = False
        self.itemconfigure("crew", state="hidden")

    def run_crewmate(self):
        """Jump the crewmate along an arc from the left folder into the right one, on repeat,
        swapping its legs every few frames so it looks like it's running."""
        if not self.busy:
            return
        self.crew_t += 0.012
        if self.crew_t >= 1.0:  # landed: start the next jump in a new colour
            self.crew_t -= 1.0
            self.set_crew_colour()
        t = self.crew_t
        (ax, ay), (bx, by) = CREW_FROM, CREW_TO
        x = ax + (bx - ax) * t
        y = ay + (by - ay) * t - 110 * t * (1 - t)
        self.move("crew", x - self.crew_at[0], y - self.crew_at[1])
        self.crew_at = (x, y)

        self.frame += 1
        step = (self.frame // 5) % 2
        self.itemconfigure("stepA", state="normal" if step else "hidden")
        self.itemconfigure("stepB", state="hidden" if step else "normal")
        self.after(20, self.run_crewmate)


class Button(tk.Button):
    def __init__(self, master, text, command, colour="#d9dde2", text_colour="#111111"):
        def click():
            sounds.play("click")
            command()
        super().__init__(master, text=text, command=click, bg=colour, fg=text_colour,
                         activebackground="white", activeforeground="#111111",
                         disabledforeground="#7a7f86", font=("Consolas", 11, "bold"),
                         relief="flat", bd=0, padx=14, pady=5, cursor="hand2",
                         highlightthickness=2, highlightbackground=OUTLINE)


# Sheet check look: state -> (label, text colour, badge colour)
STATE_STYLE = {
    "ok": ("Complete", "#6fcf97", "#2f7d4f"),
    "one": ("1 of 2", "#f2c94c", "#a87b12"),
    "none": ("Missing", "#ff7b72", "#b3403a"),
    "optional": ("RMA · optional", "#9aa0a6", "#4d535b"),
    "notdue": ("Not due yet", "#9aa0a6", "#4d535b"),
}
BADGE_TEXT = {"ok": "complete", "one": "1 of 2", "none": "missing", "optional": "RMA", "notdue": "not due"}
UI = "Segoe UI"
CARD = "#24272c"
STRIPE_A, STRIPE_B = "#202328", "#262a30"
MUTED = "#9aa0a6"


class SheetPanel(tk.Frame):
    """The live Acrelec sheet, one row per unit, coloured by whether it has its 2 QA photos.
    Sits on the right of the main window and fills in after every Preview/Sort."""

    def __init__(self, master):
        super().__init__(master, bg=BG)
        self.data, self.units, self.state_filter = None, [], None

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Sheet.Treeview", background=STRIPE_A, fieldbackground=STRIPE_A, foreground=FG,
                        rowheight=28, font=(UI, 10), borderwidth=0, relief="flat")
        style.configure("Sheet.Treeview.Heading", background="#33373d", foreground="#c9cdd2",
                        font=(UI, 10, "bold"), relief="flat", borderwidth=0, padding=(6, 7))
        style.map("Sheet.Treeview.Heading", background=[("active", "#3c4148")])
        style.map("Sheet.Treeview", background=[("selected", "#35506b")], foreground=[("selected", "white")])
        style.layout("Sheet.Treeview", [("Sheet.Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Sheet.Vertical.TScrollbar", troughcolor=STRIPE_A, background="#3c4148",
                        bordercolor=STRIPE_A, arrowcolor=MUTED, lightcolor="#3c4148", darkcolor="#3c4148")
        style.configure("Sheet.TCombobox", fieldbackground=FIELD, background="#3c4148", foreground=FG,
                        arrowcolor=FG, bordercolor="#44484f", lightcolor=FIELD, darkcolor=FIELD, padding=4)
        style.map("Sheet.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", FG)],
                  selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", FG)])
        self.option_add("*TCombobox*Listbox.background", FIELD)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", "#35506b")
        self.option_add("*TCombobox*Listbox.font", (UI, 10))

        # Header
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=18, pady=(18, 0))
        tk.Label(head, text="Acrelec sheet check", bg=BG, fg="white", font=(UI, 17, "bold")).pack(side="left")
        self.live = tk.Label(head, text="", bg=BG, font=(UI, 9, "bold"))
        self.live.pack(side="left", padx=12, pady=(6, 0))
        self.source = tk.Label(self, bg=BG, fg=MUTED, font=(UI, 9), anchor="w", justify="left")
        self.source.pack(fill="x", padx=18, pady=(2, 10))

        # Count badges; click one to show only those rows
        self.badges = tk.Frame(self, bg=BG)
        self.badges.pack(fill="x", padx=18, pady=(0, 10))

        # Filters
        bar = tk.Frame(self, bg=CARD, highlightthickness=0)
        bar.pack(fill="x", padx=18)
        inner = tk.Frame(bar, bg=CARD)
        inner.pack(fill="x", padx=12, pady=8)
        label = dict(bg=CARD, fg="#c9cdd2", font=(UI, 10))
        tk.Label(inner, text="Staged month", **label).pack(side="left")
        self.month = tk.StringVar(value="All")
        self.month_box = ttk.Combobox(inner, textvariable=self.month, state="readonly", width=9,
                                      style="Sheet.TCombobox", font=(UI, 10))
        self.month_box.pack(side="left", padx=(8, 18))
        self.month_box.bind("<<ComboboxSelected>>", lambda e: (self.month_box.selection_clear(), self.fill()))
        self.missing = tk.BooleanVar()
        tk.Checkbutton(inner, text="Missing only", variable=self.missing, command=self.fill, bg=CARD, fg="#c9cdd2",
                       selectcolor=FIELD, activebackground=CARD, activeforeground="white", bd=0,
                       highlightthickness=0, font=(UI, 10), cursor="hand2").pack(side="left")
        self.search = tk.StringVar()
        self.search.trace_add("write", self.fill)
        tk.Entry(inner, textvariable=self.search, width=10, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                 font=(UI, 10), highlightthickness=1, highlightbackground="#44484f",
                 highlightcolor="#8fb3d9").pack(side="right", ipady=4)
        tk.Label(inner, text="Find store", **label).pack(side="right", padx=(0, 8))

        # Table
        table = tk.Frame(self, bg="#33373d")
        table.pack(fill="both", expand=True, padx=18, pady=(10, 6))
        cols = [("store", "Store", 80, "center"), ("unit", "Unit", 60, "center"),
                ("staged", "Staged", 105, "center"), ("status", "Status", 130, "w"),
                ("photos", "Photos", 70, "center"), ("check", "QA photos", 150, "w")]
        self.tree = ttk.Treeview(table, columns=[c[0] for c in cols], show="headings", style="Sheet.Treeview")
        for key, title, width, anchor in cols:
            self.tree.heading(key, text=title, anchor=anchor)
            self.tree.column(key, width=width, anchor=anchor, minwidth=50)
        for state, (_, colour, _) in STATE_STYLE.items():
            self.tree.tag_configure(state, foreground=colour)
        self.tree.tag_configure("a", background=STRIPE_A)
        self.tree.tag_configure("b", background=STRIPE_B)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview, style="Sheet.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        scroll.pack(side="right", fill="y", pady=1, padx=(0, 1))
        self.tree.bind("<Double-1>", self.open_unit)

        self.empty = tk.Label(self.tree, text="Choose a folder and click Preview\nto check it against the live sheet.",
                              bg=STRIPE_A, fg=MUTED, font=(UI, 12))
        self.empty.place(relx=0.5, rely=0.4, anchor="center")

        tk.Label(self, text="Click a badge to filter   ·   Double-click a row to open that store's photo folder",
                 bg=BG, fg=MUTED, font=(UI, 9)).pack(anchor="w", padx=18, pady=(0, 14))
        self.source.configure(text="Every Preview and Sort reads the live Acrelec Assets Draft sheet.")
        self.draw_badges({})

    def draw_badges(self, counts, total=None):
        for w in self.badges.winfo_children():
            w.destroy()

        def badge(text, colour, state):
            active = self.state_filter == state
            b = tk.Label(self.badges, text=text, bg=colour, fg="white", font=(UI, 10, "bold"), padx=12, pady=4,
                         cursor="hand2", relief="flat", highlightthickness=2,
                         highlightbackground="white" if active else BG)
            b.pack(side="left", padx=(0, 8))
            b.bind("<Button-1>", lambda e: self.set_filter(state))

        badge(f"{total if total is not None else '–'}  units", "#3c4148", None)
        for state in STATE_STYLE:
            badge(f"{counts.get(state, '–')}  {BADGE_TEXT[state]}", STATE_STYLE[state][2], state)

    def set_filter(self, state):
        self.state_filter = None if self.state_filter == state else state
        self.fill()

    def show(self, data):
        self.data = data
        self.units = sheet_check.report(data["rows"], data["typed"], data["untyped"])
        months = sorted({u["staged"].strftime("%Y-%m") for u in self.units if u["staged"]}, reverse=True)
        self.month_box["values"] = ["All"] + months
        if self.month.get() not in self.month_box["values"]:
            self.month.set("All")
        live = data["source"].startswith("live")
        self.live.configure(text="●  LIVE" if live else "●  SAVED COPY", fg="#6fcf97" if live else "#f2c94c")
        self.source.configure(text=f"{data['source'][0].upper()}{data['source'][1:]}\n"
                                   f"Photos in {data['folder']}  (store folders + this run)")
        self.empty.place_forget()
        self.fill()

    def fill(self, *_):
        self.tree.delete(*self.tree.get_children())
        month, query = self.month.get(), self.search.get().strip()
        in_month = [u for u in self.units
                    if month == "All" or (u["staged"] and u["staged"].strftime("%Y-%m") == month)]
        row = 0
        for i, u in enumerate(in_month):
            if self.missing.get() and u["state"] not in ("one", "none"):
                continue
            if self.state_filter and u["state"] != self.state_filter:
                continue
            if query and not u["store"].startswith(query):
                continue
            staged = f"{u['staged']:%b %d, %Y}" if u["staged"] else "no date"
            mark = {"ok": "✔", "one": "◐", "none": "✖"}.get(u["state"], "○")
            self.tree.insert("", "end", iid=str(i), tags=(u["state"], "ab"[row % 2]), values=(
                u["store"], u["unit"] if u["unit"] != "?" else "–", staged, u["status"] or "–",
                u["photos"], f"{mark}  {STATE_STYLE[u['state']][0]}"))
            row += 1
        if self.data:
            self.draw_badges({s: sum(1 for u in in_month if u["state"] == s) for s in STATE_STYLE}, len(in_month))
            sheet_ui.count_up(self.badges)

    def open_unit(self, _event):
        item = self.tree.focus()
        if not item or not self.data:
            return
        store, unit = self.tree.item(item, "values")[:2]
        root = Path(self.data["folder"])
        names = {f"{store} {unit}", store} if unit in ("DT", "DEL") else None
        dirs = [d for d in [root] + [p for p in root.rglob("*") if p.is_dir()]
                if (d.name in names if names else d.name.split(" ")[0] == store
                    and sheet_check.UNIT_FOLDER.match(d.name))]
        if not dirs:
            sheet_ui.info(self.winfo_toplevel(), f"No photo folder for {store} {unit} yet",
                          "After a Preview, photos aren't moved until you click Sort.")
            return
        for d in dirs[:5]:
            if sys.platform == "win32":
                os.startfile(d)
            else:
                subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(d)])


class App:
    def __init__(self, root, parent=None):
        """parent: build into this frame (a tab of the combined app) instead of the whole window."""
        self.root = root
        self.messages = queue.Queue()
        host = parent or root

        if parent is None:
            root.title("Image Sorter")
            root.geometry("1440x700")
            root.minsize(1240, 560)
            root.configure(bg=BG)

        # One page: the sorter on the left, the live sheet check on the right
        left = tk.Frame(host, bg=BG)
        left.pack(side="left", fill="y")
        tk.Frame(host, bg="#44484f", width=2).pack(side="left", fill="y", pady=16)
        self.sheet = SheetPanel(host)
        self.sheet.pack(side="left", fill="both", expand=True)

        self.panel = UploadPanel(left)
        self.panel.pack(pady=(16, 8), padx=20)

        tk.Label(left, text="Choose a folder of images to sort into store folders:",
                 bg=BG, fg="#c9cdd2", font=(UI, 10)).pack(anchor="w", padx=20, pady=(4, 6))

        row = tk.Frame(left, bg=BG)
        row.pack(fill="x", padx=20)
        self.folder = tk.StringVar()
        self.folder.trace_add("write", lambda *_: self.panel.set_source(
            Path(self.folder.get().strip()).name or "Photos"))
        tk.Entry(row, textvariable=self.folder, bg=FIELD, fg=FG, insertbackground=FG,
                 relief="flat", font=(UI, 10), highlightthickness=1,
                 highlightbackground="#555a61", highlightcolor="#8fb3d9").pack(
            side="left", fill="x", expand=True, ipady=5)
        Button(row, "Browse…", self.browse).pack(side="left", padx=(8, 0))

        buttons = tk.Frame(left, bg=BG)
        buttons.pack(fill="x", padx=20, pady=10)
        self.preview_btn = Button(buttons, "Preview", lambda: self.run(dry_run=True))
        self.preview_btn.pack(side="left")
        self.sort_btn = Button(buttons, "Sort", lambda: self.run(dry_run=False),
                               colour="#3fa34d", text_colour="white")
        self.sort_btn.pack(side="left", padx=8)
        Button(buttons, "Open folder", self.open_folder).pack(side="right")

        self.log_box = scrolledtext.ScrolledText(left, height=8, state="disabled", wrap="word",
                                                 bg=CARD, fg="#cfd3d8", font=("Consolas", 9), padx=10, pady=8,
                                                 relief="flat", insertbackground=FG)
        self.log_box.pack(fill="both", expand=True, padx=20, pady=(0, 16))

        self.root.after(100, self.drain_messages)
        threading.Thread(target=sounds.prepare, daemon=True).start()

    def log(self, msg):
        self.messages.put(msg)  # safe to call from the worker thread

    def progress(self, done, total):
        self.messages.put(("progress", done, total, time.monotonic()))  # safe from the worker thread

    def show_progress(self, done, total, now):
        if done == 0:
            self.read_start = now  # time it from the first photo, not from the duplicate check
        self.panel.set_progress(done / total if total else 0)
        if total == 0:
            self.panel.set_status("No new photos to read.")
        elif done == 0:
            self.panel.set_status("Estimated Time: --m --s")
        elif done < total:
            # Average time per photo so far, times the photos still to go.
            left = (now - self.read_start) / done * (total - done)
            self.panel.set_status(f"Estimated Time: {format_eta(left)}")
        else:
            self.panel.set_status("Sorting into folders…")

    def drain_messages(self):
        while not self.messages.empty():
            msg = self.messages.get()
            if msg is None:  # worker finished
                self.preview_btn.configure(state="normal")
                self.sort_btn.configure(state="normal")
                self.panel.stop()
                self.panel.set_progress(1.0)
                self.panel.set_status(f"Finished in {format_duration(time.monotonic() - self.run_start)}.")
                sounds.play("complete")
                continue
            if isinstance(msg, tuple) and msg[0] == "report":
                self.sheet.show(msg[1])
                continue
            if isinstance(msg, tuple):
                self.show_progress(*msg[1:])
                continue
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(100, self.drain_messages)

    def get_folder(self):
        text = self.folder.get().strip()
        folder = Path(text).expanduser() if text else None
        if not folder or not folder.is_dir():
            sheet_ui.warn(self.root, "Choose a folder first", "Click Browse… and pick the folder of photos to sort.")
            return None
        return folder.resolve()

    def browse(self):
        chosen = filedialog.askdirectory(initialdir=self.folder.get() or str(Path.home()))
        if chosen:
            self.folder.set(chosen)

    def open_folder(self):
        folder = self.get_folder()
        if not folder:
            return
        if sys.platform == "win32":
            os.startfile(folder)
        else:
            subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])

    def run(self, dry_run):
        folder = self.get_folder()
        if not folder:
            return
        if not dry_run:
            sheet_ui.ask(self.root, "Sort these photos?",
                         f"{folder}\n\nThe photos will be moved into store folders.",
                         lambda yes: yes and self.start_run(folder, dry_run), yes="Sort")
            return
        self.start_run(folder, dry_run)

    def start_run(self, folder, dry_run):
        self.preview_btn.configure(state="disabled")
        self.sort_btn.configure(state="disabled")
        self.log(f"\n{'Preview of' if dry_run else 'Sorting'} {folder}")
        self.run_start = time.monotonic()
        self.panel.set_progress(0)
        self.panel.set_status("Checking for new photos…")
        self.panel.start()
        sounds.play("start")

        def work():
            try:
                # One-off sort: a leftover image gets its own folder instead of waiting.
                report = sort_folder(folder, dry_run=dry_run, move_odd=True, log=self.log, progress=self.progress)
                self.log("Preview done — nothing was moved." if dry_run else "Done!")
                if report and report["rows"] is not None:
                    self.messages.put(("report", report))
            except Exception as e:
                self.log(f"Error: {e}")
            self.messages.put(None)

        threading.Thread(target=work, daemon=True).start()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
