"""First-launch tour: Sorty, a little astronaut, points out each part of the window in a
speech bubble while the rest of the window dims around it. Next / Skip, Enter / Esc."""
import tkinter as tk

import sheet_ui

KEY = "#010203"             # painted where windows are see-through
DIM = 0.55
GOLD, GOLD_DARK, INK = "#f7bd2b", "#965c00", "#2b2210"
BUBBLE, BUBBLE_TEXT = "#fbfaf6", "#26292e"
UI = "Segoe UI"
GUIDE_W, GUIDE_H = 540, 200
MASCOT_W = 128


class Tour:
    def __init__(self, root, steps, on_done=None):
        """steps: [(prepare, target, title, text)] where prepare() runs first (e.g. switch tab) and
        target() returns the widget to spotlight, or None for the middle of the window."""
        self.root, self.steps, self.on_done = root, steps, on_done
        self.i, self.closing, self.walk_phase = -1, False, 0.0
        self.hole = None                   # (x1, y1, x2, y2) relative to the window
        self.pos = None                    # guide window position relative to the window
        self.idle_t, self.idle_dy = 0, 0

        self.dim = tk.Toplevel(root, bg="black")
        self.dim.overrideredirect(True)
        self.dim.attributes("-transparentcolor", KEY, "-alpha", 0.0)
        self.dim_canvas = tk.Canvas(self.dim, bg="black", highlightthickness=0)
        self.dim_canvas.pack(fill="both", expand=True)
        self.hole_item = self.dim_canvas.create_rectangle(0, 0, 0, 0, fill=KEY, outline="")

        self.guide = tk.Toplevel(root, bg=KEY)
        self.guide.overrideredirect(True)
        self.guide.attributes("-transparentcolor", KEY, "-alpha", 0.0)
        self.c = tk.Canvas(self.guide, bg=KEY, highlightthickness=0, width=GUIDE_W, height=GUIDE_H)
        self.c.pack()
        for w in (self.guide, self.dim):
            w.bind("<Return>", lambda e: self.next())
            w.bind("<Right>", lambda e: self.next())
            w.bind("<Escape>", lambda e: self.finish())
        self._activate = root.bind("<Activate>", lambda e: self._raise(), add="+")
        self._layout_dim()
        self._raise()
        sheet_ui.animate(root, 0.3, lambda p: self.dim.attributes("-alpha", DIM * p))
        self.next()
        self._follow()
        self._idle()

    # ---------- windows
    def _raise(self):
        try:
            self.dim.lift()
            self.guide.lift()
        except tk.TclError:
            pass

    def _layout_dim(self):
        r = self.root
        rx, ry, rw, rh = r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height()
        self.dim.geometry(f"{rw}x{rh}+{rx}+{ry}")
        if self.hole:
            self.dim_canvas.coords(self.hole_item, *self.hole)
        if self.pos:
            self.guide.geometry(f"{GUIDE_W}x{GUIDE_H}+{rx + int(self.pos[0])}+{ry + int(self.pos[1])}")

    def _follow(self):
        if self.closing:
            return
        try:
            if self.root.state() == "iconic":
                self.dim.withdraw(); self.guide.withdraw()
            elif not self.dim.winfo_viewable():
                self.dim.deiconify(); self.guide.deiconify(); self._raise()
            self._layout_dim()
        except tk.TclError:
            return
        self.root.after(40, self._follow)

    # ---------- steps
    def next(self):
        if self.closing:
            return
        self.i += 1
        if self.i >= len(self.steps):
            self.finish()
            return
        prepare, target, title, text = self.steps[self.i]
        if prepare:
            prepare()
        # let a tab switch settle before measuring
        self.root.after(260, lambda: self._go(target, title, text))

    def _go(self, target, title, text):
        if self.closing:
            return
        r = self.root
        r.update_idletasks()
        rw, rh = r.winfo_width(), r.winfo_height()
        w = target() if target else None
        if w is not None and w.winfo_ismapped():
            x1 = w.winfo_rootx() - r.winfo_rootx() - 6
            y1 = w.winfo_rooty() - r.winfo_rooty() - 6
            hole = (x1, y1, x1 + w.winfo_width() + 12, y1 + w.winfo_height() + 12)
        else:
            hole = (rw / 2, rh / 2, rw / 2, rh / 2)
        dest = self._guide_spot(hole, rw, rh)

        start_hole = self.hole or hole
        first = self.pos is None
        smooth = lambda t: t * t * (3 - 2 * t)

        def glide(p):                                   # spotlight glides to the new target
            self.hole = tuple(a + (b - a) * p for a, b in zip(start_hole, hole))
            self._layout_dim()

        def fade_in():                                  # appear at the new spot, settling up into place
            self.draw(title, text)
            def step(p):
                self.pos = (dest[0], dest[1] + 14 * (1 - p))
                self.guide.attributes("-alpha", p)
                self._layout_dim()
            sheet_ui.animate(r, 0.32, step, done=lambda: self.guide.focus_force(), ease=sheet_ui.ease_out)

        sheet_ui.animate(r, 0.5, glide, ease=smooth)
        if first:
            fade_in()
        else:                                           # fade out where it is, then fade in at the new spot
            sheet_ui.animate(r, 0.18, lambda p: self.guide.attributes("-alpha", 1 - p), done=fade_in,
                             ease=sheet_ui.ease_in)

    def _idle(self):
        """A soft bob so Sorty feels alive while waiting."""
        if self.closing:
            return
        try:
            import math
            self.idle_t += 1
            dy = round(math.sin(self.idle_t / 9) * 2.5)
            self.c.move("sorty", 0, dy - self.idle_dy)
            self.idle_dy = dy
        except tk.TclError:
            return
        self.root.after(45, self._idle)
    def _guide_spot(self, hole, rw, rh):
        """Below the spotlight if it fits, else above, else beside it; always inside the window."""
        x1, y1, x2, y2 = hole
        if x2 - x1 < 2:                                  # nothing to point at: centre
            return ((rw - GUIDE_W) / 2, (rh - GUIDE_H) / 2)
        x = min(max(12, x1), rw - GUIDE_W - 12)
        if y2 + GUIDE_H + 10 < rh:
            y = y2 + 8
        elif y1 - GUIDE_H - 10 > 0:
            y = y1 - GUIDE_H - 8
        else:                                            # tall target: sit inside its lower part
            y = max(12, rh - GUIDE_H - 20)
            x = x1 - GUIDE_W - 8 if x1 - GUIDE_W - 8 > 0 else min(x2 + 8, rw - GUIDE_W - 12)
            x = min(max(12, x), rw - GUIDE_W - 12)
        return (x, y)

    # ---------- drawing
    def draw(self, title, text, walking=False):
        c = self.c
        c.delete("bubble")
        bx, by, bw = MASCOT_W + 14, 8, GUIDE_W - MASCOT_W - 22
        t = c.create_text(bx + 18, by + 40, anchor="nw", width=bw - 36, text=text, fill=BUBBLE_TEXT,
                          font=(UI, 10), tags="bubble")
        bottom = max(c.bbox(t)[3] + 52, by + 120)
        bottom = min(bottom, GUIDE_H - 6)
        sheet_ui._round_rect(c, bx, by, bx + bw, bottom, 16, fill=BUBBLE, outline="#d8d2c2", tags="bubble")
        # little tail pointing at Sorty
        c.create_polygon(bx + 2, by + 56, bx - 14, by + 66, bx + 2, by + 76, fill=BUBBLE, outline="",
                         tags="bubble")
        c.create_text(bx + 18, by + 14, anchor="nw", text=title, fill="#111111", font=(UI, 12, "bold"),
                      tags="bubble")
        c.create_text(bx + bw - 16, by + 16, anchor="ne", text=f"{self.i + 1} / {len(self.steps)}",
                      fill="#8a8f96", font=(UI, 9), tags="bubble")
        c.tag_raise(t)
        last = self.i == len(self.steps) - 1
        self._button(bx + bw - 16, bottom - 12, "Done" if last else "Next  →", "#3d6fa8", self.next)
        if not last:
            self._button(bx + 18, bottom - 12, "Skip tour", None, self.finish, anchor="sw")
        self.draw_mascot(walking)
        self.idle_dy = 0

    def _button(self, x, y, text, colour, command, anchor="se"):
        c = self.c
        t = c.create_text(0, 0, text=text, font=(UI, 10, "bold"), fill="white" if colour else "#6b7078",
                          tags="bubble")
        x1, y1, x2, y2 = c.bbox(t)
        w, h = x2 - x1 + 24, y2 - y1 + 10
        left = x - w if anchor == "se" else x
        top = y - h
        if colour:
            bg = sheet_ui._round_rect(c, left, top, left + w, top + h, 10, fill=colour, outline="", tags="bubble")
            c.tag_lower(bg, t)
            items = (bg, t)
        else:
            items = (t,)
        c.coords(t, left + w / 2, top + h / 2)
        for it in items:
            c.tag_bind(it, "<Button-1>", lambda e: command())
            c.tag_bind(it, "<Enter>", lambda e: c.configure(cursor="hand2"))
            c.tag_bind(it, "<Leave>", lambda e: c.configure(cursor=""))

    def draw_mascot(self, walking=False):
        """Sorty: an original chunky space buddy in bold sticker style - a big round helmet with a
        smiling face behind a gold visor, an antenna, a short red suit with a gold check badge,
        mitten hands and boots."""
        c = self.c
        c.delete("sorty")
        import math
        bob = abs(math.sin(self.walk_phase * math.pi)) * 4 if walking else 0
        swing = math.sin(self.walk_phase * math.pi) * 7 if walking else 0
        ink, suit, suit_shade, helmet, helmet_shade = "#1d1f24", "#e0382f", "#a8231d", "#f6f6f2", "#c9ccd2"
        cx, y = 64, 30 - bob
        o = dict(outline=ink, width=4, tags="sorty")
        # ground shadow
        c.create_oval(cx - 40, 186, cx + 40, 196, fill="#000000", stipple="gray25", outline="", tags="sorty")
        # boots
        for bx, s in ((cx - 18, swing), (cx + 18, -swing)):
            c.create_line(bx, y + 136, bx + s * 0.6, y + 150, fill=ink, width=12, capstyle="round", tags="sorty")
            c.create_oval(bx - 15 + s * 0.6, y + 144, bx + 15 + s * 0.6, y + 162, fill="#3a3d44", **o)
        # body: a short, wide suit
        sheet_ui._round_rect(c, cx - 36, y + 74, cx + 36, y + 142, 26, fill=suit, **o)
        c.create_arc(cx - 26, y + 86, cx + 26, y + 134, start=215, extent=110, style="arc", outline=suit_shade,
                     width=7, tags="sorty")                                              # belly shading
        c.create_oval(cx - 12, y + 98, cx + 12, y + 122, fill="#f7bd2b", **o)            # badge
        c.create_line(cx - 6, y + 110, cx - 1, y + 115, cx + 7, y + 104, fill="white", width=4, capstyle="round",
                      joinstyle="round", tags="sorty")
        # arms: left one swings, right one points at the bubble
        c.create_line(cx - 34, y + 92, cx - 50, y + 116 + swing * 0.5, fill=ink, width=16, capstyle="round",
                      tags="sorty")
        c.create_line(cx - 34, y + 92, cx - 50, y + 116 + swing * 0.5, fill=suit, width=9, capstyle="round",
                      tags="sorty")
        c.create_oval(cx - 60, y + 110 + swing * 0.5, cx - 40, y + 130 + swing * 0.5, fill=helmet, **o)
        c.create_line(cx + 34, y + 90, cx + 56, y + 76 - bob, fill=ink, width=16, capstyle="round", tags="sorty")
        c.create_line(cx + 34, y + 90, cx + 56, y + 76 - bob, fill=suit, width=9, capstyle="round", tags="sorty")
        c.create_oval(cx + 47, y + 66 - bob, cx + 67, y + 86 - bob, fill=helmet, **o)
        # antenna
        c.create_line(cx + 18, y + 8, cx + 26, y - 12, fill=ink, width=4, tags="sorty")
        c.create_oval(cx + 19, y - 21, cx + 33, y - 7, fill="#f7bd2b", **o)
        # big round helmet
        c.create_oval(cx - 46, y + 2, cx + 46, y + 94, fill=helmet, **o)
        c.create_arc(cx - 40, y + 8, cx + 40, y + 88, start=210, extent=120, style="arc", outline=helmet_shade,
                     width=6, tags="sorty")
        # gold visor with the face behind it
        c.create_oval(cx - 32, y + 18, cx + 32, y + 76, fill="#ffd25e", **o)
        c.create_arc(cx - 24, y + 24, cx + 6, y + 50, start=100, extent=75, style="arc", outline="#fff4c8",
                     width=5, tags="sorty")
        for ex in (cx - 12, cx + 12):
            c.create_oval(ex - 6, y + 38, ex + 6, y + 52, fill=ink, outline="", tags="sorty")
            c.create_oval(ex - 3, y + 40, ex + 1, y + 44, fill="white", outline="", tags="sorty")
        c.create_arc(cx - 11, y + 46, cx + 11, y + 64, start=200, extent=140, style="arc", outline=ink, width=4,
                     tags="sorty")
        c.create_oval(cx - 25, y + 52, cx - 17, y + 58, fill="#f29a7a", outline="", tags="sorty")
        c.create_oval(cx + 17, y + 52, cx + 25, y + 58, fill="#f29a7a", outline="", tags="sorty")
    # ---------- end
    def finish(self):
        if self.closing:
            return
        self.closing = True
        try:
            self.root.unbind("<Activate>", self._activate)
        except tk.TclError:
            pass

        def step(p):
            self.dim.attributes("-alpha", DIM * (1 - p))
            self.guide.attributes("-alpha", 1 - p)

        def done():
            for w in (self.guide, self.dim):
                try:
                    w.destroy()
                except tk.TclError:
                    pass
            if self.on_done:
                self.on_done()

        sheet_ui.animate(self.root, 0.25, step, done=done, ease=sheet_ui.ease_in)
