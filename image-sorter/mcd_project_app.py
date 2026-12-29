"""MCD Project (built by Zab): the Image Sorter, the License Checker and a Stores overview in one window.

Portable: one .exe that reads the Acrelec sheet online (link built in), keeps its settings in
%LOCALAPPDATA%\\ImageSorter, and works on whichever PC's photo / license folders you point it at.
"""
import json
import tkinter as tk

import image_sorter_app
import license_checker_app
import sheet_check
import setup_sheet
import sheet_ui
import tour
from image_sorter_app import BG, MUTED, UI
from stores_panel import StoresPanel

SETTINGS = "mcd_project.json"
TABS = ("Photos", "Licenses", "Stores")
BAR_BG, PILL_BG, PILL = "#1b1d21", "#2a2d33", "#3d6fa8"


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


class Switch(tk.Canvas):
    """Segmented control whose highlight glides to the chosen tab."""
    W, H, PAD = 132, 34, 4

    def __init__(self, master, names, on_pick):
        super().__init__(master, width=self.W * len(names) + 2 * self.PAD, height=self.H + 2 * self.PAD,
                         bg=BAR_BG, highlightthickness=0, cursor="hand2")
        self.names, self.on_pick, self.index, self.x = names, on_pick, 0, float(self.PAD)
        sheet_ui._round_rect(self, 1, 1, self.W * len(names) + 2 * self.PAD - 1, self.H + 2 * self.PAD - 1, 14,
                             fill=PILL_BG, outline="")
        self.pill = sheet_ui._round_rect(self, 0, 0, 1, 1, 12, fill=PILL, outline="")
        self.labels = [self.create_text(self.PAD + self.W * i + self.W / 2, self.PAD + self.H / 2, text=n,
                                        fill="white", font=(UI, 11, "bold")) for i, n in enumerate(names)]
        self.place_pill(self.x)
        self.bind("<Button-1>", lambda e: self.pick(min(len(names) - 1, max(0, int((e.x - self.PAD) // self.W)))))

    def place_pill(self, x):
        self.x = x
        self.delete(self.pill)
        self.pill = sheet_ui._round_rect(self, x, self.PAD, x + self.W, self.PAD + self.H, 12, fill=PILL, outline="")
        self.tag_lower(self.pill, self.labels[0])
        for i, lab in enumerate(self.labels):
            centre = self.PAD + self.W * i
            self.itemconfigure(lab, fill="white" if abs(centre - x) < self.W / 2 else MUTED)

    def pick(self, i, animate=True):
        if i == self.index and animate:
            return
        self.index, start, end = i, self.x, float(self.PAD + self.W * i)
        if animate:
            sheet_ui.animate(self, 0.22, lambda p: self.place_pill(start + (end - start) * p))
        else:
            self.place_pill(end)
        self.on_pick(i)


class App:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        root.title("MCD Project")
        icon = sheet_check.bundled_dir() / "mcd_project.ico"
        if icon.is_file():
            try:
                root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass
        root.geometry("1440x780")
        root.minsize(1240, 640)
        root.configure(bg=BG)

        bar = tk.Frame(root, bg=BAR_BG)
        bar.pack(fill="x")
        brand = tk.Frame(bar, bg=BAR_BG)
        brand.pack(side="left", padx=20)
        tk.Label(brand, text="MCD Project", bg=BAR_BG, fg="white", font=(UI, 15, "bold")).pack(anchor="w")
        tk.Label(brand, text="Built by Zab", bg=BAR_BG, fg="#f7bd2b", font=(UI, 8, "bold")).pack(anchor="w")
        self.switch = Switch(bar, TABS, self.show)
        self.switch.pack(side="left", padx=(130, 0), pady=8)
        self.help_btn = tk.Label(bar, text=" ? ", bg=PILL_BG, fg="white", font=(UI, 12, "bold"), cursor="hand2",
                                 padx=6, pady=2)
        self.help_btn.pack(side="right", padx=(0, 20))
        self.help_btn.bind("<Button-1>", lambda e: self.start_tour())
        self.gear_btn = tk.Label(bar, text=" ⚙ ", bg=PILL_BG, fg="white", font=(UI, 12, "bold"), cursor="hand2",
                                 padx=6, pady=2)
        self.gear_btn.pack(side="right", padx=(0, 8))
        self.gear_btn.bind("<Button-1>", lambda e: self.start_setup())
        tk.Label(bar, text="Live Acrelec sheet  ·  QA photos  ·  licenses", bg=BAR_BG, fg=MUTED,
                 font=(UI, 9)).pack(side="right", padx=14)

        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True)
        self.frames = [tk.Frame(body, bg=BG) for _ in TABS]
        self.photos = image_sorter_app.App(root, parent=self.frames[0])
        self.licenses = license_checker_app.App(root, parent=self.frames[1])
        self.stores = StoresPanel(self.frames[2], root, self.settings, save_settings,
                                  self.licenses.base, lc_app=self.licenses)
        self.stores.pack(fill="both", expand=True)
        self.current = None
        start = self.settings.get("tab", 0) if self.settings.get("tab", 0) in range(len(TABS)) else 0
        self.switch.pick(start, animate=False)
        root.bind("<Control-Key-1>", lambda e: self.switch.pick(0))
        root.bind("<Control-Key-2>", lambda e: self.switch.pick(1))
        root.bind("<Control-Key-3>", lambda e: self.switch.pick(2))
        root.bind("<F1>", lambda e: self.start_tour())
        self.tour = None
        if not self.settings.get("setup_done"):
            root.after(700, lambda: self.start_setup(then_tour=not self.settings.get("tour_done")))
        elif not self.settings.get("tour_done"):
            root.after(900, self.start_tour)

    def start_setup(self, then_tour=False):
        """Pick this PC's licenses and QA photos folders (first launch, or the gear button)."""
        if self.tour is not None or sheet_ui.Sheet.open_sheet is not None:
            return

        def done(saved):
            if saved:
                lic, photos = self.licenses.base.get().strip(), self.stores.photos.get().strip()
                self.licenses.settings["base"] = lic
                license_checker_app.save_settings(self.licenses.settings)
                self.licenses.index = None                    # re-read licenses from the new folder
                self.settings["photos"] = photos
                self.stores.loaded = False
                if self.switch.index == 2:
                    self.root.after(300, self.stores.refresh)
            self.settings["setup_done"] = True
            save_settings(self.settings)
            if then_tour:
                self.root.after(400, self.start_tour)

        setup_sheet.SetupSheet(self.root, self.licenses.base, self.stores.photos, done)

    def start_tour(self):
        if self.tour is not None or sheet_ui.Sheet.open_sheet is not None:
            return
        tab = lambda i: (lambda: self.switch.pick(i))
        p, l, s = self.photos, self.licenses, self.stores
        steps = [
            (tab(0), None, "Hi, I'm Sorty!",
             "Welcome to MCD Project. It sorts your QA photos, checks licenses and shows what every store "
             "on the live Acrelec sheet still needs. Let me show you around - it takes a minute."),
            (None, lambda: self.switch, "Three tabs",
             "Photos, Licenses and Stores. Click one to switch, or press Ctrl+1, Ctrl+2 or Ctrl+3."),
            (tab(0), lambda: p.preview_btn.master, "Sorting photos",
             "Pick the folder of new QA photos with Browse, then click Preview - nothing moves yet. "
             "Sort moves them into store folders like \"7958 DT\", and asks first."),
            (tab(0), lambda: p.sheet, "The sheet check",
             "After a Preview or Sort, every unit on the live sheet shows here: green has its 2 photos, "
             "amber has 1, red has none. Click a badge to filter, double-click a store to open its folder."),
            (tab(1), lambda: l.box, "Checking licenses",
             "Paste store numbers here, one per line, like 41365 or 40043 DEL. A number on its own checks "
             "both DT and DEL. Press Ctrl+Enter or click Check."),
            (tab(1), lambda: l.email_btn.master, "Missing a license?",
             "Select the NOT FOUND rows and click Search SharePoint to look online. Still missing? "
             "Email request drafts the email to the deployment team - you send it yourself."),
            (tab(2), lambda: s.tree.master, "Every store at once",
             "The Stores tab puts each unit's QA photos and license side by side. Pick a month and tick "
             "Problems only to see exactly what's left."),
            (tab(2), lambda: s.card, "Store details",
             "Click a row to see its address, product, photos and license here, with buttons to open them. "
             "Refresh after you sort photos or download licenses."),
            (None, lambda: self.help_btn, "That's it!",
             "Click this ? (or press F1) any time to see me again, and the gear to change your folders. MCD Project was built by Zab for the staging team. Happy staging!"),
        ]
        start_tab = self.switch.index

        def done():
            self.tour = None
            self.settings["tour_done"] = True
            save_settings(self.settings)
            self.switch.pick(start_tab)

        self.tour = tour.Tour(self.root, steps, on_done=done)

    def show(self, i):
        if self.current is not None:
            self.frames[self.current].place_forget()
        self.current = i
        f = self.frames[i]
        f.place(relx=0, rely=0, relwidth=1, relheight=1, y=14)
        f.lift()
        # a short slide up into place, like a page settling
        sheet_ui.animate(f, 0.18, lambda p: f.place_configure(y=int(14 * (1 - p))))
        self.settings["tab"] = i
        save_settings(self.settings)
        if i == 2 and not self.stores.loaded and not self.stores.busy:
            self.root.after(250, self.stores.refresh)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
