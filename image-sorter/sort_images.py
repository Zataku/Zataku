#!/usr/bin/env python3
"""Sort MCD QA photos in a folder into one folder per store unit, e.g. "7958 DT".

Every photo is read on its own (see store_ocr.py): the green label "MCD7958DT",
the ATP admin screen's device name "DBLC7958DT", or the scale screen's
"Cloud (n°7958)". Photos are never paired by file number, so a store with 1, 3
or 5 photos doesn't shift the stores after it.

A photo with no readable label goes with the next labelled photo taken within
15 minutes, otherwise with the previous labelled photo within 15 minutes,
otherwise into NO_STORE/ for a manual look.

DT or DEL comes from the photo's own label; otherwise from the nearest photo of
the same store that shows it. Without either the folder is just the number.

Every run reads the live Acrelec Assets Draft sheet (McDonald's tab; see
sheet_check.py), or its last saved copy when offline, and checks every store
against it: a store not on it goes into "CHECK_7958 DT/" instead, since that's
usually a misread digit.

Duplicates are found by file content only (an identical copy of a photo in the
folder or already sorted), never by file number, and go into DUPLICATES/.
Videos (.mov, .mp4, Live Photo clips) are left in the main folder.

Usage:
    python sort_images.py FOLDER              # watch the folder, sort new uploads (Ctrl+C to stop)
    python sort_images.py FOLDER --once       # sort once and exit
    python sort_images.py FOLDER --dry-run    # just show what would happen
"""
import argparse
import csv
import hashlib
import re
import shutil
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import sheet_check
from store_ocr import label_from, store_clues, store_label

DEFAULT_FOLDER = Path.home() / "Image Inbox"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".tif", ".tiff",
              ".bmp", ".webp", ".dng", ".cr2", ".nef", ".arw"}
# Formats the OCR reads most reliably come first; raw files are a last resort.
OCR_ORDER = [".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff"]
NEIGHBOUR_SECS = 15 * 60   # an unlabelled photo joins a labelled one taken at most this far apart
SETTLE_SECS = 5            # wait until files haven't changed for this long (still uploading)
POLL_SECS = 3              # how often watch mode checks the folder
NO_STORE = "NO_STORE"
DUPLICATES = "DUPLICATES"

_hash_cache = {}   # (path, size, mtime) -> sha1, so watch mode doesn't rehash
_EXIF_DATE = re.compile(rb"(20\d\d):([01]\d):([0-3]\d) ([0-2]\d):([0-5]\d):([0-5]\d)")


def is_image(f):
    return f.is_file() and f.suffix.lower() in IMAGE_EXTS and not f.name.startswith(".")


def file_hash(f):
    st = f.stat()
    key = (str(f), st.st_size, st.st_mtime)
    if key not in _hash_cache:
        h = hashlib.sha1()
        with open(f, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        _hash_cache[key] = h.hexdigest()
    return _hash_cache[key]


def taken_time(files):
    """When the photo was taken: the camera's EXIF date if it has one, else the file's modified time."""
    for f in files:
        try:
            with open(f, "rb") as fh:
                head = fh.read(256 * 1024)
        except OSError:
            continue
        m = _EXIF_DATE.search(head)  # the first date in the EXIF block is DateTime / DateTimeOriginal
        if m:
            try:
                return datetime(*map(int, m.groups())).timestamp()
            except ValueError:
                pass
    return min(f.stat().st_mtime for f in files)


def file_number(stem):
    m = re.search(r"\d+", stem)
    return int(m.group()) if m else -1


def read_clues(files):
    """Every store reading from the first of these files (one photo, several formats) that has one."""
    rank = lambda f: OCR_ORDER.index(f.suffix.lower()) if f.suffix.lower() in OCR_ORDER else len(OCR_ORDER)
    for f in sorted(files, key=rank):
        clues = store_clues(f)
        if clues:
            return clues
    return {}


def read_label(files):
    """(store, type) from the first of these files (one photo, several formats) that has a label."""
    return label_from(read_clues(files))


def verify_with_cloud(photos, known, log):
    """The green label decides the store. When its reading isn't certain (look-alike letters had
    to be fixed, or the number isn't on the sheet), check it against the store number on that QA's
    screen photos - the scale's "OuiCheck Cloud (n°…)" first, then the ATP's DBLC name - and use
    the screen's number if they differ. Returns (confirmed, corrected, unverified) counts."""
    labels = [i for i, p in enumerate(photos) if "label" in p["clues"]]
    confirmed = corrected = unverified = 0
    for n, i in enumerate(labels):
        p = photos[i]
        store, kind, sure = p["clues"]["label"]
        on_sheet = known is None or store in known
        end = labels[n + 1] if n + 1 < len(labels) else len(photos)
        qa = [p] + [q for q in photos[i + 1:end] if q["time"] - p["time"] <= NEIGHBOUR_SECS]
        screens = [q["clues"]["cloud"] for q in qa if "cloud" in q["clues"]] or \
                  [q["clues"]["dblc"][0] for q in qa if "dblc" in q["clues"]]
        screen = Counter(screens).most_common(1)[0][0] if screens else None
        source = "OuiCheck Cloud" if any("cloud" in q["clues"] for q in qa) else "ATP screen"
        if screen and screen != store:
            # the screen photos belong to this label's QA either way
            for q in qa[1:]:
                if q["store"] in (screen, None):
                    q["store"] = store
        if sure and on_sheet:
            if screen and screen != store:
                log(f"NOTE {p['stem']}: label clearly reads {store}, but the {source} screen shows {screen}; "
                    f"kept the label.")
            continue
        why = "look-alike characters in the label" if not sure else f"{store} isn't on the sheet"
        if screen is None:
            unverified += 1
            log(f"UNSURE {p['stem']}: label read as {store} ({why}) and that QA has no OuiCheck Cloud "
                f"screen to check against.")
        elif screen == store:
            confirmed += 1
        elif known is not None and screen not in known and on_sheet:
            unverified += 1
            log(f"UNSURE {p['stem']}: label {store}, {source} screen {screen} (not on the sheet); kept the label.")
        else:
            corrected += 1
            log(f"FIXED {p['stem']}: label read as {store} ({why}); the {source} screen shows {screen}, "
                f"so using {screen}{' ' + kind if kind else ''}.")
            p["store"] = screen
            for q in qa[1:]:
                if q["store"] == store:
                    q["store"] = screen
    return confirmed, corrected, unverified


def similar_stores(store, known):
    """Stores on the list one digit away from a misread number."""
    out = []
    for k in known:
        if len(k) == len(store) and sum(a != b for a, b in zip(k, store)) == 1:
            out.append(k)
        elif abs(len(k) - len(store)) == 1:
            short, long_ = sorted((k, store), key=len)
            if any(long_[:i] + long_[i + 1:] == short for i in range(len(long_))):
                out.append(k)
    return sorted(out)


# ---- sorting

def plan(photos):
    """Fill in store and type for unlabelled photos. photos: dicts with stem, time, store, kind, sorted by time."""
    for p in photos:
        p["own"] = bool(p["store"])

    def nearest(i, step):
        j = i + step
        while 0 <= j < len(photos):
            if photos[j]["own"]:
                return j if abs(photos[j]["time"] - photos[i]["time"]) <= NEIGHBOUR_SECS else None
            j += step
        return None

    # Store: own label, else the next labelled photo, else the previous one (both within 15 minutes).
    # A QA is shot label first, then the screens, so the next label usually starts the next store;
    # but when a label is only on the screen photo, the photo before it belongs to it.
    for i, p in enumerate(photos):
        if p["own"]:
            continue
        j = nearest(i, 1)
        if j is None:
            j = nearest(i, -1)
        if j is not None:
            p["store"] = photos[j]["store"]

    # Type: own label, else the nearest photo of the same store that shows one (forward first)
    for i, p in enumerate(photos):
        if p["kind"] or not p["store"]:
            continue
        for step in (1, -1):
            j = i + step
            while 0 <= j < len(photos) and photos[j]["store"] == p["store"]:
                if photos[j]["own"] and photos[j]["kind"]:
                    p["kind"] = photos[j]["kind"]
                    break
                j += step
            if p["kind"]:
                break


def folder_name(p, known):
    if not p["store"]:
        return NO_STORE
    name = f"{p['store']} {p['kind']}" if p["kind"] else p["store"]
    if known is not None and p["store"] not in known:
        return f"CHECK_{name}"
    return name


def sort_folder(folder, dry_run=False, move_odd=False, settle=0, quiet=False, log=print, progress=None):
    """Sort the photos in folder. move_odd: also sort trailing unlabelled photos that may still be waiting
    for their label photo (watch mode leaves them until more photos arrive).

    Returns the sheet check for the app: {"rows", "source", "typed", "untyped", "folder"}, counting
    photos already in store folders plus the ones this run moves (or, in a preview, would move).
    Returns None if nothing was checked (still uploading, or watch mode with nothing new)."""
    folder = Path(folder)
    cutoff = time.time() - settle
    by_stem = defaultdict(list)
    for f in folder.iterdir():
        if is_image(f):
            st = f.stat()
            if max(st.st_mtime, st.st_ctime) > cutoff:
                return None  # something is still uploading; try again next time
            by_stem[f.stem].append(f)
    if not by_stem and quiet:
        return None

    rows, source = sheet_check.load(log)
    known = sheet_check.known_stores(rows) if rows is not None else None

    def result(planned=()):
        typed, untyped = sheet_check.count_photos(folder, planned)
        return {"rows": rows, "source": source, "typed": typed, "untyped": untyped, "folder": folder}

    if not by_stem:
        log("No loose photos to sort; showing the photos already in store folders.")
        return result()

    # Duplicates: identical content to a photo already sorted, or to another loose photo.
    seen = set()
    for sub in folder.iterdir():
        if sub.is_dir() and not sub.name.startswith("."):
            for f in sub.rglob("*"):
                if is_image(f):
                    seen.add(file_hash(f))
    moves = []   # (folder name, stem)
    photos = []
    # Plainest name first, so "IMG_0735" wins over "IMG_0735 (1)".
    for stem in sorted(by_stem, key=lambda s: (file_number(s), len(s), s)):
        hashes = {file_hash(f) for f in by_stem[stem]}
        if hashes & seen:
            moves.append((DUPLICATES, stem))
        else:
            photos.append({"stem": stem, "time": taken_time(by_stem[stem])})
        seen |= hashes

    total = len(photos)
    if progress:
        progress(0, total)
    for n, p in enumerate(photos, 1):
        try:
            p["clues"] = read_clues(by_stem[p["stem"]])
            p["store"], p["kind"] = label_from(p["clues"])
        except RuntimeError as e:  # no OCR on this computer
            log(f"Can't read store labels: {e}")
            return result()
        if progress:
            progress(n, total)

    photos.sort(key=lambda p: (p["time"], file_number(p["stem"]), p["stem"]))
    confirmed, corrected, unverified = verify_with_cloud(photos, known, log)
    if confirmed or corrected or unverified:
        log(f"Unsure labels checked against OuiCheck Cloud: {confirmed} confirmed, {corrected} corrected, "
            f"{unverified} couldn't be checked.")
    plan(photos)
    if photos and not any(p["own"] for p in photos):
        log("No store labels could be read in any photo.")

    # Watch mode: unlabelled photos at the end may belong to a label photo that hasn't arrived yet.
    if not move_odd:
        while photos and not photos[-1]["own"] and time.time() - photos[-1]["time"] < NEIGHBOUR_SECS:
            p = photos.pop()
            if not quiet:
                log(f"Leaving {p['stem']} in place until the next labelled photo arrives.")

    for p in photos:
        moves.append((folder_name(p, known), p["stem"]))
        if known is not None and p["store"] and p["own"]:
            if p["store"] not in known:
                near = similar_stores(p["store"], known)
                hint = f" Maybe {' or '.join(near)}?" if near else ""
                log(f"WARNING {p['stem']}: store {p['store']} isn't on the store list.{hint}")
            elif p["kind"] and known[p["store"]] and p["kind"] not in known[p["store"]]:
                log(f"WARNING {p['stem']}: store {p['store']} is {p['kind']} here, but the list only has "
                    f"{'/'.join(sorted(known[p['store']]))}.")
        if not p["store"]:
            log(f"{p['stem']}: no label, and no labelled photo within 15 minutes.")

    # Count before moving: a preview counts what would move, a sort counts what is about to.
    planned = defaultdict(int)
    for name, stem in moves:
        planned[name] += sum(1 for f in by_stem[stem] if not (folder / name / f.name).exists())
    report = result(planned.items())

    summary = defaultdict(int)
    for name, stem in moves:
        dest = folder / name
        if not dry_run:
            dest.mkdir(exist_ok=True)
        for f in by_stem[stem]:
            target = dest / f.name
            if target.exists():
                log(f"SKIP {f.name}: already exists in {dest.name}/")
                continue
            log(f"{f.name} -> {dest.name}/")
            summary[name] += 1
            if not dry_run:
                shutil.move(str(f), str(target))

    if summary:
        stores = [n for n in summary if n not in (NO_STORE, DUPLICATES)]
        log(f"\n{sum(summary.values())} files into {len(stores)} store folders"
            + "".join(f", {summary[n]} {n}" for n in (NO_STORE, DUPLICATES) if n in summary) + ".")
        few = [n for n in stores if summary[n] < 2 and not n.startswith("CHECK_")]
        if few:
            log("Only 1 photo: " + ", ".join(sorted(few)))
        checks = [n for n in stores if n.startswith("CHECK_")]
        if checks:
            log("Not on the store list (check the label): " + ", ".join(sorted(checks)))
    elif not quiet:
        log("Nothing to sort.")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path, nargs="?", default=DEFAULT_FOLDER)
    p.add_argument("--once", action="store_true", help="sort once and exit instead of watching")
    p.add_argument("--dry-run", action="store_true", help="show moves without doing them (implies --once)")
    args = p.parse_args()

    folder = args.folder.expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)

    if args.once or args.dry_run:
        sort_folder(folder, args.dry_run, move_odd=True)
        return

    print(f"Watching {folder} — drop images in to sort them. Press Ctrl+C to stop.")
    try:
        while True:
            sort_folder(folder, settle=SETTLE_SECS, quiet=True)
            time.sleep(POLL_SECS)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
