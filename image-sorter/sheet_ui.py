"""Mac-style sheets for Tk: the window dims and a rounded panel glides down from its top edge.

Sheet(root, width, height) gives a panel whose .body frame you fill; close() glides it away.
info(), ask() and warn() replace tkinter's message boxes with sheets.
"""
import time
import tkinter as tk

BG = "#2b2d31"
FG = "#e8e8e8"
MUTED = "#9aa0a6"
UI = "Segoe UI"
KEY = "#010203"          # painted where the panel's rounded corners are cut away
RADIUS = 18
DIM = 0.45               # how dark the window behind gets
OPEN_SECS, CLOSE_SECS = 0.28, 0.18
DROP = 46                # how far the panel glides, in pixels


def ease_out(t):
    return 1 - (1 - t) ** 3


def ease_in(t):
    return t ** 3


def animate(widget, secs, step, done=None, ease=ease_out):
    """Call step(p) with p eased from 0 to 1 over secs, about 60 times a second."""
    start = time.perf_counter()

    def frame():
        t = min(1.0, (time.perf_counter() - start) / secs)
        try:
            step(ease(t))
        except tk.TclError:
            return  # widget gone
        if t < 1:
            widget.after(14, frame)
        elif done:
            done()

    frame()


def _round_rect(c, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


class Sheet:
    open_sheet = None   # one sheet at a time per program

    def __init__(self, root, width, height, bg=BG, on_close=None):
        self.root, self.bg, self.on_close = root, bg, on_close
        self.closing = False
        self.offset, self.shown = -DROP, False
        rw, rh = max(root.winfo_width(), 300), max(root.winfo_height(), 200)
        self.w, self.h = min(width, rw - 40), min(height, rh - 30)

        self.dim = tk.Toplevel(root, bg="black")
        self.dim.overrideredirect(True)
        self.dim.attributes("-alpha", 0.0)
        self.dim.bind("<Button-1>", lambda e: self.close())

        self.win = tk.Toplevel(root, bg=KEY)
        self.win.overrideredirect(True)
        self.win.attributes("-transparentcolor", KEY, "-alpha", 0.0)
        c = tk.Canvas(self.win, bg=KEY, highlightthickness=0, width=self.w, height=self.h)
        c.pack()
        _round_rect(c, 1, 1, self.w - 2, self.h - 2, RADIUS, fill=bg, outline="#5a5e66")
        self.body = tk.Frame(c, bg=bg)
        c.create_window(3, RADIUS // 2, anchor="nw", window=self.body, width=self.w - 6, height=self.h - RADIUS)
        self.win.bind("<Escape>", lambda e: self.close())

        Sheet.open_sheet = self
        self._place()
        self._raise()
        self._activate = root.bind("<Activate>", lambda e: self._raise(), add="+")
        animate(root, OPEN_SECS, self._open_step, done=lambda: self.win.focus_force())
        self._follow()

    def _raise(self):
        """Keep the dimming and the sheet just above the window (not above other programs)."""
        try:
            self.dim.lift(); self.win.lift()
        except tk.TclError:
            pass

    def _open_step(self, p):
        self.dim.attributes("-alpha", DIM * p)
        self.win.attributes("-alpha", min(1.0, p * 1.25))
        self.offset = -DROP * (1 - p)
        self._place()

    def _place(self):
        r = self.root
        rx, ry, rw, rh = r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height()
        self.dim.geometry(f"{rw}x{rh}+{rx}+{ry}")
        self.win.geometry(f"{self.w}x{self.h}+{rx + (rw - self.w) // 2}+{ry + 10 + int(self.offset)}")

    def _follow(self):
        """Keep the sheet on the window when it's moved, resized or minimised."""
        if self.closing:
            return
        try:
            if self.root.state() == "iconic":
                if self.dim.winfo_viewable():
                    self.dim.withdraw(); self.win.withdraw()
            else:
                if not self.dim.winfo_viewable():
                    self.dim.deiconify(); self.win.deiconify(); self._raise()
                self._place()
        except tk.TclError:
            return
        self.root.after(30, self._follow)

    def close(self, *_):
        if self.closing:
            return
        self.closing = True
        try:
            self.root.unbind("<Activate>", self._activate)
        except tk.TclError:
            pass
        start_alpha = float(self.win.attributes("-alpha"))

        def step(p):
            self.dim.attributes("-alpha", DIM * (1 - p) * start_alpha)
            self.win.attributes("-alpha", start_alpha * (1 - p))
            self.offset = -DROP * 0.6 * p
            self._place()

        def done():
            for w in (self.win, self.dim):
                try:
                    w.destroy()
                except tk.TclError:
                    pass
            if Sheet.open_sheet is self:
                Sheet.open_sheet = None
            try:
                self.root.focus_force()
            except tk.TclError:
                pass
            if self.on_close:
                self.on_close()

        animate(self.root, CLOSE_SECS, step, done=done, ease=ease_in)


def _message(root, title, text, buttons, accent, on_done=None):
    """A small sheet with a title, text and buttons [(label, value, primary)]; calls on_done(value)."""
    from image_sorter_app import BG as APP_BG, Button  # the apps' own look
    lines = text.count("\n") + len(text) // 70 + 1
    s = Sheet(root, 520, 150 + 20 * min(lines, 14), bg=APP_BG)
    chosen = {"v": buttons[-1][1] if len(buttons) > 1 else None}
    s.on_close = lambda: on_done and on_done(chosen["v"])
    tk.Frame(s.body, bg=accent, height=4, width=60).pack(anchor="w", padx=22, pady=(8, 0))
    tk.Label(s.body, text=title, bg=s.bg, fg="white", font=(UI, 14, "bold"), anchor="w").pack(
        fill="x", padx=22, pady=(8, 2))
    tk.Label(s.body, text=text, bg=s.bg, fg="#c9cdd2", font=(UI, 10), anchor="nw", justify="left",
             wraplength=s.w - 60).pack(fill="both", expand=True, padx=22)
    row = tk.Frame(s.body, bg=s.bg)
    row.pack(fill="x", padx=22, pady=(4, 12))

    def pick(v):
        chosen["v"] = v
        s.close()

    for label, value, primary in reversed(buttons):
        kw = dict(colour=accent, text_colour="white") if primary else {}
        Button(row, label, lambda v=value: pick(v), **kw).pack(side="right", padx=(8, 0))
    primary_value = next((v for _, v, p in buttons if p), buttons[0][1])
    s.win.bind("<Return>", lambda e: pick(primary_value))
    return s


def info(root, title, text, on_done=None):
    return _message(root, title, text, [("OK", True, True)], "#3fa34d", on_done)


def warn(root, title, text, on_done=None):
    return _message(root, title, text, [("OK", True, True)], "#d9822b", on_done)


def ask(root, title, text, on_done, yes="Yes", no="Cancel"):
    """on_done(True) for yes, on_done(False) for no / Esc / clicking outside."""
    return _message(root, title, text, [(yes, True, True), (no, False, False)], "#2b6cb0", on_done)


def count_up(frame, secs=0.6):
    """Make the numbers on a row of badge labels count up from 0 (e.g. "12  ok")."""
    import re
    for lab in frame.winfo_children():
        try:
            text = lab.cget("text")
        except tk.TclError:
            continue
        m = re.match(r"(\d+)(.*)", text, re.S)
        if not m or int(m.group(1)) == 0:
            continue
        n, rest = int(m.group(1)), m.group(2)
        animate(lab, secs, lambda p, lab=lab, n=n, rest=rest: lab.configure(text=f"{round(n * p)}{rest}"))