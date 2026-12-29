"""Draft an email asking the deployment team for missing licenses.

The draft follows the team's usual request: a short greeting, one table row per store
(store, DEL/DT, address, city, province, postal code, product, from the live Acrelec sheet)
and a sign-off. Nothing is sent: the draft is copied to the clipboard (with the table
intact for pasting into Outlook) or opened as an unsent Outlook draft.
"""
import html
import os
import sys
from email.message import EmailMessage
from pathlib import Path

GREETING = "Hello,"
ASK = ("We are currently missing the license for the stores listed below. Could you please provide the "
       "required license at your earliest convenience so that we can proceed with completing the device staging")
COLS = ("store", "types", "address", "city", "province", "postal", "product")


def missing_rows(results, details):
    """One row per store that has no usable license, types joined like "DEL/DT"."""
    types = {}
    for r in results:
        if r["status"] in ("NOT FOUND", "WRONG FILE") and r["type"] in ("DT", "DEL"):
            types.setdefault(r["store"], set()).add(r["type"])
    rows = []
    for store, t in types.items():
        d = details.get(store, {})
        rows.append({"store": store, "types": "/".join(sorted(t, key=lambda x: x != "DEL")),
                     "address": d.get("address", ""), "city": d.get("city", ""),
                     "province": d.get("province", ""), "postal": d.get("postal", ""),
                     "product": d.get("product", ""), "on_sheet": store in details})
    return rows


def subject(rows):
    kinds = {t for r in rows for t in r["types"].split("/")}
    label = " & ".join(k for k in ("DEL", "DT") if k in kinds)
    stores = ", ".join(r["store"] for r in rows[:4]) + (" …" if len(rows) > 4 else "")
    return f"Missing {label} License - {stores}"


def plain_text(rows, name):
    lines = [GREETING, "", ASK, ""]
    for r in rows:
        lines.append("    ".join(r[c] for c in COLS if r[c]))
    lines += ["", "Thanks,", name] if name else ["", "Thanks,"]
    return "\n".join(lines)


def html_body(rows, name):
    cell = 'style="padding:3px 18px;white-space:nowrap"'
    trs = "".join(
        '<tr style="background:#c9d7f2">' + "".join(f"<td {cell}>{html.escape(r[c])}</td>" for c in COLS) + "</tr>"
        for r in rows)
    sign = f"Thanks,<br>{html.escape(name)}" if name else "Thanks,"
    return (f'<div style="font-family:Aptos,Calibri,Arial,sans-serif;font-size:11pt">'
            f"<p>{GREETING}</p><p>{html.escape(ASK)}</p>"
            f'<table style="border-collapse:collapse;border-left:2px solid #333">{trs}</table>'
            f"<p>{sign}</p></div>")


def write_draft(path, to, cc, subj, rows, name):
    """An unsent .eml: Outlook opens it as a new draft ready to edit and send."""
    msg = EmailMessage()
    msg["X-Unsent"] = "1"
    if to:
        msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subj
    msg.set_content(plain_text(rows, name))
    msg.add_alternative(f"<html><body>{html_body(rows, name)}</body></html>", subtype="html")
    Path(path).write_bytes(bytes(msg))
    return Path(path)


def copy_to_clipboard(html_fragment, text):
    """Put the email on the clipboard as HTML (table kept when pasted into Outlook) and plain text."""
    if sys.platform != "win32":
        raise RuntimeError("Copying formatted email needs Windows.")
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

    # CF_HTML needs a header with byte offsets of the HTML and the fragment
    pre = "<html><body><!--StartFragment-->"
    post = "<!--EndFragment--></body></html>"
    header = ("Version:0.9\r\nStartHTML:{0:010d}\r\nEndHTML:{1:010d}\r\n"
              "StartFragment:{2:010d}\r\nEndFragment:{3:010d}\r\n")
    dummy = header.format(0, 0, 0, 0)
    start_html = len(dummy.encode("utf-8"))
    start_frag = start_html + len(pre.encode("utf-8"))
    end_frag = start_frag + len(html_fragment.encode("utf-8"))
    end_html = end_frag + len(post.encode("utf-8"))
    cf_html = (header.format(start_html, end_html, start_frag, end_frag) + pre + html_fragment + post).encode("utf-8")

    def put(fmt, data):
        h = kernel32.GlobalAlloc(0x0042, len(data))  # GMEM_MOVEABLE | GMEM_ZEROINIT
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(fmt, h):
            raise OSError("SetClipboardData failed")

    for _ in range(10):
        if user32.OpenClipboard(None):
            break
    else:
        raise OSError("The clipboard is busy; try again.")
    try:
        user32.EmptyClipboard()
        put(user32.RegisterClipboardFormatW("HTML Format"), cf_html + b"\0")
        put(13, (text.replace("\n", "\r\n") + "\0").encode("utf-16-le"))  # CF_UNICODETEXT
    finally:
        user32.CloseClipboard()


def open_file(path):
    if sys.platform == "win32":
        os.startfile(path)
    else:
        import subprocess
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
