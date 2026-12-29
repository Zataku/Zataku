"""MCD license checks: is there a proper Drive-thru (DT) / Delivery (DEL) license for a store?

Looks inside the DT and DEL folders of the licenses folder ("MCD DT" / "MCD DEL", or a
OneDrive-synced copy of SharePoint's "040 - POS LICENSES" with "POS DRIVE THRU LICENSES" /
"POS DELIVERY LICENSES") and reads each license file (*.atpbs) to see what it really is:
  - a POS adaptor has CONNECTOR_TYPE: DRIVE_THRU -> DT, DELIVERY -> DEL, ALL -> both
  - an app license is DT when DRIVE is true or its RESTAURANT_ID ends in "-drive", else DEL
A store's unit is OK when it has both an app license and a POS adaptor of the right type,
sitting in the right folder. ro.rddept* files are generic templates and are skipped.

Usage:
    python license_check.py "10007 DEL" "10001 DT" 41428     # no type = check both
"""
import json
import re
import sys
from pathlib import Path

LINE = re.compile(r"(\d{3,6})\s*[,;\t:\- ]*\s*([A-Za-z/ \-]*)")


def folder_type(name):
    """DT / DEL for a licenses folder: "MCD DT" / "MCD DEL" locally, or SharePoint's
    "POS DRIVE THRU LICENSES" / "POS DELIVERY LICENSES"; None for anything else."""
    n = name.upper()
    if n == "MCD DT" or re.search(r"DRIVE[- ]?THRU", n):
        return "DT"
    if n == "MCD DEL" or "DELIVERY" in n:
        return "DEL"
    return None


def license_tops(base):
    """The DT and DEL folders under base, as (folder, type)."""
    base = Path(base)
    tops = [(d, folder_type(d.name)) for d in sorted(base.iterdir()) if d.is_dir()] if base.is_dir() else []
    return sorted([(d, t) for d, t in tops if t], key=lambda x: (x[1] != "DT", x[0].name))  # DT first


def default_base():
    """The licenses folder: beside the program if it holds "MCD DT", else Desktop\\MCD Licenses."""
    here = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    if license_tops(here):
        return here
    return Path.home() / "Desktop" / "MCD Licenses"


def license_files(base):
    files = []
    for d, kind in license_tops(base):
        files += [(kind, f) for f in d.rglob("*.atpbs") if f.is_file()]
    return files


def read_license(path):
    """(kind, type): kind APP / POS / BAD, type DT / DEL / BOTH / ?"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        values = {s.get("ControlInternalName"): s.get("CurrentValue") for s in data}
    except (OSError, ValueError, AttributeError, TypeError):
        return "BAD", "?"
    if "CONNECTOR_TYPE" in values:
        kind = {"DRIVE_THRU": "DT", "DELIVERY": "DEL", "ALL": "BOTH"}.get(str(values["CONNECTOR_TYPE"]).upper(), "?")
        return "POS", kind
    drive = values.get("DRIVE")
    rid = str(values.get("RESTAURANT_ID") or "")
    is_dt = drive is True or str(drive).lower() == "true" or rid.lower().endswith("-drive")
    return "APP", "DT" if is_dt else "DEL"


def build_index(base, progress=None):
    """Every store license under base, as dicts: num, kind, type, folder, in_store_folder, path."""
    base = Path(base)
    files = license_files(base)
    index = []
    for n, (folder, f) in enumerate(files, 1):
        if progress:
            progress(n, len(files))
        if f.name.lower().startswith("ro.rddept"):
            continue
        m = re.search(r"OuiCheck-(\d+)", f.name)
        if not m:
            continue
        kind, kind_type = read_license(f)
        rel = f.relative_to(base)
        index.append({"num": m.group(1), "kind": kind, "type": kind_type, "folder": folder,
                      "in_store_folder": len(rel.parts) > 2, "path": str(rel)})
    return index


def wanted_types(text):
    t = text.strip().upper()
    if re.fullmatch(r"DT|DRIVE|DRIVE[- ]?THRU|DRIVETHRU|D/T", t):
        return ["DT"]
    if re.fullmatch(r"DEL|DELIVERY|DELI|DLV", t):
        return ["DEL"]
    if t == "":
        return ["DT", "DEL"]
    return ["?"]


def check_one(index, num, want):
    """(status, notes, files) for one store unit."""
    if want == "?":
        return "Unknown type", "Use DT or DEL", ""
    every = [x for x in index if x["num"] == num]
    good = [x for x in every if x["type"] in (want, "BOTH")]
    app = [x for x in good if x["kind"] == "APP"]
    pos = [x for x in good if x["kind"] == "POS"]
    wrong_place = [x for x in good if x["folder"] != want]
    mislabeled = [x for x in every if x["folder"] == want and x["type"] not in (want, "BOTH")]
    other = "DEL" if want == "DT" else "DT"

    notes = []
    if not app and not pos:
        if mislabeled:
            status = "WRONG FILE"
            notes.append(f"Files in MCD {want} are really {other} licenses")
        elif any(x["type"] == other for x in every):
            status = "NOT FOUND"
            notes.append(f"Only a {other} license exists")
        else:
            status = "NOT FOUND"
    else:
        status = "OK" if app and pos else "INCOMPLETE"
        if not app:
            notes.append("Missing app license")
        if not pos:
            notes.append("Missing POS adaptor")
        if len(app) > 1 or len(pos) > 1:
            notes.append("Duplicates found")
        if wrong_place:
            status = "WRONG FOLDER"
            notes.append(f"Sitting in MCD {other}")
        if mislabeled:
            status = "CHECK"
            notes.append(f"Also a {other} license inside MCD {want}")
        if any(not x["in_store_folder"] for x in good):
            notes.append("Loose file (not in a store subfolder)")
    paths = list(dict.fromkeys(x["path"] for x in good + mislabeled))
    return status, "; ".join(notes), "  |  ".join(paths)


SHAREPOINT_FILE = "sharepoint_url.txt"


def sharepoint_search(folder_link, store):
    """Browser link that searches a SharePoint document folder for a store number.

    folder_link is the folder as opened in the browser (.../Forms/AllItems.aspx?id=<folder>&...);
    only its address and id are kept. SharePoint matches "29726", not "OuiCheck-29726"."""
    from urllib.parse import parse_qs, quote, urlsplit
    parts = urlsplit(folder_link)
    folder = parse_qs(parts.query).get("id", [""])[0]
    query = (f"id={quote(folder, safe='')}&" if folder else "") + f"q={quote(str(store))}&searchScope=folder&view=7"
    return f"{parts.scheme}://{parts.netloc}{parts.path}?{query}"


SEARCH_CHUNK = 20      # stores per SharePoint search, to keep the browser address short


def sharepoint_searches(folder_link, stores):
    """Browser links that search for several stores at once: SharePoint finds any of them when the
    numbers are joined with OR ("29726 OR 41365"); a plain space would need both in one file name.
    Long lists are split into a few searches."""
    stores = list(dict.fromkeys(str(s) for s in stores))
    return [sharepoint_search(folder_link, " OR ".join(stores[i:i + SEARCH_CHUNK]))
            for i in range(0, len(stores), SEARCH_CHUNK)]


def check_lines(index, lines):
    """One result dict per store unit in the pasted lines."""
    out = []
    for line in lines:
        m = LINE.search(line)
        if not m:
            continue
        num = m.group(1)
        for want in wanted_types(m.group(2)):
            status, notes, files = check_one(index, num, want)
            out.append({"store": num, "type": want, "status": status, "notes": notes, "files": files})
    return out


if __name__ == "__main__":
    idx = build_index(default_base())
    for r in check_lines(idx, sys.argv[1:]):
        print(f"{r['store']}\t{r['type']}\t{r['status']}\t{r['notes']}\t{r['files']}")
