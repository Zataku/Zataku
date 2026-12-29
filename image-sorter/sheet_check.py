"""The live Acrelec Assets Draft sheet (McDonald's tab) and how many QA photos each unit has.

Every Preview/Sort downloads the tab as CSV (the sheet is shared "anyone with the link
can view", so no sign-in is needed) and saves a copy as stores.csv in the program's
settings folder (%LOCALAPPDATA%\\ImageSorter). If the download fails, that copy is used.

The sheet's link is kept out of the code, in sheet_url.txt (one line: the tab's link,
either its normal ".../edit#gid=<tab id>" address or the CSV export link). Don't commit
that file: anyone with the link can read the sheet. The program looks for it:
  1. beside the program (to override the built-in one)
  2. in the settings folder
  3. built into ImageSorter.exe: build_windows.bat bundles sheet_url.txt when it's in
     the source folder, so the .exe needs no files beside it.

Rules (the same as the manual checks):
  - rows with Status Cancelled or N/A are skipped
  - a row is an RMA if "RMA" is in its Type or its Notes; an RMA can be a scale only,
    so its photos are optional
  - a unit needs at least 2 photos: one row of type "DEL/DT" is two units
"""
import csv
import io
import os
import re
import sys
import urllib.request
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

URL_FILE = "sheet_url.txt"
SAVED_NAME = "stores.csv"
TIMEOUT_SECS = 15
SKIP_STATUS = {"cancelled", "canceled", "n/a", "na"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".tif", ".tiff",
              ".bmp", ".webp", ".dng", ".cr2", ".nef", ".arw"}
UNIT_FOLDER = re.compile(r"^(\d{3,6})(?: (DT|DEL))?$")
NEEDED = 2


def app_dir():
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent


def bundled_dir():
    """Where PyInstaller unpacks files built into the .exe (the source folder when run as a script)."""
    return Path(getattr(sys, "_MEIPASS", app_dir()))


def data_dir():
    """The program's settings folder, made on first use. IMAGESORTER_DATA overrides it (for testing)."""
    base = os.environ.get("IMAGESORTER_DATA")
    d = Path(base) if base else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ImageSorter"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _date(text):
    for fmt in ("%m/%d/%Y", "%m-%d-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    return None


def parse(text):
    """Sheet rows as dicts: store, types (set of DT/DEL), rma, staged (date or None), status."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    head = [h.strip().lower() for h in rows[0]]

    def col(*names):
        for n in names:
            if n in head:
                return head.index(n)
        return None
    c_store, c_type, c_status = col("store"), col("type"), col("status")
    c_notes, c_staged = col("notes"), col("hardware returned date", "staged", "staged date")
    if c_store is None:
        c_store = 0
    get = lambda r, c: r[c].strip() if c is not None and c < len(r) else ""

    out = []
    for r in rows[1:]:
        store = get(r, c_store)
        if not store.isdigit():
            continue
        status = get(r, c_status)
        if status.lower() in SKIP_STATUS:
            continue
        kind = get(r, c_type).upper()
        words = set(re.split(r"[^A-Z]+", kind))
        out.append({
            "store": store,
            "types": {t for t in ("DT", "DEL") if t in words},
            "rma": "RMA" in words or bool(re.search(r"\bRMA\b", get(r, c_notes), re.IGNORECASE)),
            "staged": _date(get(r, c_staged)),
            "status": status,
        })
    return out


def csv_link(url):
    """Turn a sheet's normal address (.../d/<id>/edit#gid=<tab>) into its CSV export link."""
    if "gviz/tq" in url or "export?format=csv" in url:
        return url
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", url)
    if not m:
        return url
    gid = re.search(r"[#&?]gid=(\d+)", url)
    return (f"https://docs.google.com/spreadsheets/d/{m.group(1)}/gviz/tq?tqx=out:csv"
            + (f"&gid={gid.group(1)}" if gid else ""))


def read_link(name):
    """An https link kept out of the code, from a text file beside the program, in the settings
    folder, or built into the .exe; None if there isn't one."""
    for place in (app_dir(), data_dir(), bundled_dir()):
        f = place / name
        if f.is_file():
            url = f.read_text(encoding="utf-8-sig").strip()
            if url.startswith("https://"):
                return url
    return None


def sheet_url():
    """The sheet's CSV link (sheet_url.txt)."""
    url = read_link(URL_FILE)
    if not url:
        raise RuntimeError(f"no sheet link ({URL_FILE}) set")
    return csv_link(url)


def saved_copy():
    """The saved sheet copy in the settings folder; an older copy beside the program is moved in."""
    saved = data_dir() / SAVED_NAME
    old = app_dir() / SAVED_NAME
    if not saved.is_file() and old.is_file():
        try:
            saved.write_bytes(old.read_bytes())
        except OSError:
            return old
    return saved


_last_text = None   # the sheet CSV from the last load(), for store_details()


def details(text):
    """{store: {address, city, province, postal, product, staged}} from the sheet CSV, taking each
    store's most recently staged row that isn't cancelled."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return {}
    head = [h.strip().lower() for h in rows[0]]
    col = lambda *names: next((head.index(n) for n in names if n in head), None)
    c = {"store": col("store"), "address": col("address"), "city": col("city"), "province": col("province"),
         "postal": col("postal code", "postal"), "product": col("product"), "status": col("status"),
         "staged": col("hardware returned date", "staged")}
    get = lambda r, k: r[c[k]].strip() if c[k] is not None and c[k] < len(r) else ""
    out = {}
    for r in rows[1:]:
        store = get(r, "store")
        if not store.isdigit() or get(r, "status").lower() in SKIP_STATUS:
            continue
        d = {k: get(r, k) for k in ("address", "city", "province", "postal", "product")}
        d["staged"] = _date(get(r, "staged"))
        old = out.get(store)
        if old is None or (d["staged"] or date.min) >= (old["staged"] or date.min):
            out[store] = d
    return out


def store_details(log=print):
    """Address details per store, from the live sheet (or its saved copy)."""
    if _last_text is None:
        load(log)
    return details(_last_text) if _last_text else {}


def load(log=print):
    """Rows from the live sheet, else from the saved copy. Returns (rows or None, description)."""
    global _last_text
    saved = saved_copy()
    try:
        url = sheet_url()
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECS) as resp:
            text = resp.read().decode("utf-8-sig", errors="replace")
        rows = parse(text)
        _last_text = text
        if not rows:
            raise ValueError("the sheet came back empty")
        try:
            saved.write_text(text, encoding="utf-8")
        except OSError:
            pass  # e.g. the program is in a read-only folder; the live data is still used
        src = f"live Acrelec sheet, read {datetime.now():%b %d %I:%M %p}"
        log(f"Checked against live Acrelec sheet ({len({r['store'] for r in rows})} stores).")
        return rows, src
    except Exception as e:  # no internet, sheet unshared, Google down...
        if saved.is_file():
            when = datetime.fromtimestamp(saved.stat().st_mtime)
            _last_text = saved.read_text(encoding="utf-8-sig", errors="replace")
            rows = parse(_last_text)
            log(f"Sheet unreachable ({e}) - using store list from {when:%b %d, %Y %I:%M %p}.")
            return rows, f"saved store list from {when:%b %d, %Y} (sheet unreachable)"
        log(f"Sheet unreachable ({e}) and no saved store list - stores not checked.")
        return None, "sheet unreachable"


def known_stores(rows):
    """{store: {"DT", "DEL"}} for the label check."""
    known = defaultdict(set)
    for r in rows:
        known[r["store"]] |= r["types"]
    return dict(known)


def count_photos(folder, planned=()):
    """Photos per unit in folders named "7958 DT" / "7958 DEL" / "7958" anywhere under folder,
    plus planned (folder name, count) moves that haven't happened yet (Preview).
    Returns ({(store, type): n}, {store: n untyped})."""
    typed, untyped = defaultdict(int), defaultdict(int)

    def add(name, n):
        m = UNIT_FOLDER.match(name)
        if not m:
            return
        if m.group(2):
            typed[(m.group(1), m.group(2))] += n
        else:
            untyped[m.group(1)] += n

    for d in [Path(folder)] + [p for p in Path(folder).rglob("*") if p.is_dir()]:
        if UNIT_FOLDER.match(d.name):
            add(d.name, sum(1 for f in d.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTS))
    for name, n in planned:
        add(name, n)
    return typed, untyped


def report(rows, typed, untyped, today=None):
    """One line per sheet unit: store, unit, staged, status, photos, state.
    state: ok (2+), one, none, optional (RMA), notdue (still staging / staged later)."""
    today = today or date.today()
    units = {}
    for r in rows:
        for t in (sorted(r["types"]) or ["?"]):
            u = units.setdefault((r["store"], t), {"store": r["store"], "unit": t, "staged": None,
                                                    "status": "", "rma": True, "rows": 0})
            u["rows"] += 1
            u["rma"] = u["rma"] and r["rma"]
            if r["staged"] and (u["staged"] is None or r["staged"] >= u["staged"]):
                u["staged"], u["status"] = r["staged"], r["status"]
            elif not u["status"]:
                u["status"] = r["status"]

    store_units = defaultdict(list)
    for s, t in units:
        store_units[s].append(t)
    out = []
    for (s, t), u in units.items():
        if t == "?":
            n = sum(v for (st, _), v in typed.items() if st == s) + untyped.get(s, 0)
        else:
            n = typed.get((s, t), 0)
            if len(store_units[s]) == 1:
                n += untyped.get(s, 0)   # "7958" folder of a store with one unit
        if n >= NEEDED:
            state = "ok"
        elif u["rma"]:
            state = "optional"
        elif u["status"].lower() == "staging" or (u["staged"] and u["staged"] > today):
            state = "notdue"
        else:
            state = "one" if n == 1 else "none"
        out.append({**u, "photos": n, "state": state})
    out.sort(key=lambda u: (u["staged"] or date.min, u["store"]), reverse=True)
    return out
