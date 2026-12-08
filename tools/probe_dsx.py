#!/usr/bin/env python3
"""probe_dsx.py - discovery probe for the Olympus DSX-BSW software (DSX1000 / DSX10-UZH)
through Windows UI Automation. Phase 0 of a DSX translator: what can be read, what can be
pressed, and from where.

Needs: Windows, Python 3.8+, comtypes (pure Python: `pip install comtypes`).
`dsxfile` alone runs anywhere with the standard library.

Commands (results go to ~/dsx_probe/<time>_<command>/, zipped beside it):

  session                    Where this Python runs (session, SSH, elevation), DSX-BSW's
                             process, version and session, and whether its UI is reachable
                             from here. Read only.
  discover [--reveal]        Every control of every DSX-BSW window with every value UI
                             Automation can read (text, ranges, toggles, selections,
                             expanded/collapsed), screenshots of the windows and of the live
                             image region. Read only. --reveal also selects each tab and
                             expands each collapsed group (UI only, no capture, focus or
                             stage control is ever pressed), dumps each state, then puts the
                             tabs and groups back as found.
  watch [--seconds N]        Logs every change of readable state while a person uses the
                             DSX UI: which controls show zoom, objective, Z, XY, light,
                             exposure, live, busy. Read only.
  action snap|af|live        Presses ONE whitelisted control (2D Acquisition, Autofocus, Live)
        [--save-dir DIR]     after you type its name, then logs what changes, new dialogs,
                             and new files in DIR (the Auto Save folder).
  dsxfile PATH               Structure and metadata of a saved .dsx file (TIFF tags, XML).

Suggested session at the DSX PC (send back the zips):
  D0  python probe_dsx.py session        (in a desktop window at the PC, then over SSH)
  D1  python probe_dsx.py discover       (DSX-BSW open, not minimized, nothing over it)
  D2  python probe_dsx.py discover --reveal
  D3  python probe_dsx.py watch --seconds 600   while you, noting the time of each:
        change zoom; change objective/lens if possible; move Z (knob, then UI);
        autofocus; move XY (joystick, then UI if motorized); change illumination
        (coaxial / ring / mixed) and brightness; change exposure / gain; live off/on;
        one 2D capture; open and close the Condition menu; load a saved condition.
  D4  python probe_dsx.py action live ;  action snap --save-dir "<Auto Save folder>" ;
      action af
  D5  python probe_dsx.py dsxfile "<a .dsx file>"
"""

import argparse
import collections
import csv
import ctypes
import datetime as dt
import json
import os
import platform
import re
import struct
import subprocess
import sys
import time
import zipfile
import zlib
from pathlib import Path

VERSION = "2026.12.08.1"
PROC_NAME = "DSX-BSW-APP.exe"
IS_WIN = sys.platform == "win32"

# The only controls this probe will ever press (action command). Nothing else is invoked.
ACTIONS = {
    "snap": {"aid": "btnAcquisitionSnapStart", "what": "2D Acquisition: takes one image "
             "(Auto Save writes a file)", "seconds": 30},
    "af": {"aid": "btnFocusMenuAF", "what": "Autofocus: MOVES THE FOCUS (Z) AXIS", "seconds": 40},
    "live": {"aid": "btnLiveState", "what": "Live: starts or stops the live view", "seconds": 10},
}

# Patterns whose current values are part of an element's state.
STATE_PATTERNS = ("Value", "RangeValue", "Toggle", "ExpandCollapse", "SelectionItem",
                  "Selection", "Text", "Window")
TOGGLE = ["off", "on", "indeterminate"]
EXPAND = ["collapsed", "expanded", "partial", "leaf"]
WINSTATE = ["normal", "maximized", "minimized"]

try:
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def prim(v):
    """A property value as plain data; UIA's 'not supported' object and the like become None."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, (tuple, list)):
        return [prim(x) for x in v]
    return None


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str),
                          encoding="utf-8")


def make_out(cmd, base):
    root = Path(base) if base else Path.home() / "dsx_probe"
    stem = dt.datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + cmd
    d, n = root / stem, 1
    while d.exists():
        n += 1
        d = root / ("%s_%d" % (stem, n))
    d.mkdir(parents=True)
    return d


def zip_dir(d):
    z = d.with_suffix(".zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(d.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(d.parent))
    return z


# ---------------------------------------------------------------- PNG (standard library)

def write_png(path, w, h, rgb):
    """rgb: bytes of w*h*3."""
    stride = w * 3
    raw = b"".join(b"\x00" + bytes(rgb[y * stride:(y + 1) * stride]) for y in range(h))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    Path(path).write_bytes(png)


def bgra_to_rgb(raw, w, h):
    rgb = bytearray(w * h * 3)
    rgb[0::3] = raw[2::4]
    rgb[1::3] = raw[1::4]
    rgb[2::3] = raw[0::4]
    return rgb


# ---------------------------------------------------------------- TIFF / .dsx (standard library)

TIFF_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8,
             13: 4, 16: 8, 17: 8, 18: 8}
TIFF_FMT = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I",
            16: "Q", 17: "q", 18: "Q"}
TIFF_TAGS = {254: "NewSubfileType", 256: "ImageWidth", 257: "ImageLength", 258: "BitsPerSample",
             259: "Compression", 262: "Photometric", 270: "ImageDescription", 271: "Make",
             272: "Model", 273: "StripOffsets", 274: "Orientation", 277: "SamplesPerPixel",
             278: "RowsPerStrip", 279: "StripByteCounts", 282: "XResolution",
             283: "YResolution", 284: "PlanarConfig", 296: "ResolutionUnit", 305: "Software",
             306: "DateTime", 315: "Artist", 317: "Predictor", 320: "ColorMap",
             322: "TileWidth", 323: "TileLength", 324: "TileOffsets", 325: "TileByteCounts",
             330: "SubIFDs", 338: "ExtraSamples", 339: "SampleFormat", 700: "XMP",
             33432: "Copyright", 33723: "IPTC", 34377: "Photoshop", 34665: "ExifIFD",
             34675: "ICCProfile", 34853: "GPSIFD", 50838: "ImageJMetaDataByteCounts",
             50839: "ImageJMetaData"}


def printable_ratio(b):
    if not b:
        return 0.0
    ok = sum(1 for c in b if 32 <= c < 127 or c in (9, 10, 13))
    return ok / len(b)


def decode_text(b):
    """Best guess at text in bytes: UTF-16LE if it looks like it, else UTF-8."""
    if len(b) >= 4 and b[1] == 0 and b[3] == 0 and printable_ratio(b[0::2]) > 0.9:
        return b.decode("utf-16-le", "replace").rstrip("\x00"), "utf-16-le"
    return b.decode("utf-8", "replace").rstrip("\x00"), "utf-8"


def parse_tiff(data, out_dir=None, prefix="dsx"):
    if data[:2] == b"II":
        e = "<"
    elif data[:2] == b"MM":
        e = ">"
    else:
        raise ValueError("not a TIFF")
    magic = struct.unpack(e + "H", data[2:4])[0]
    big = magic == 43
    if magic not in (42, 43):
        raise ValueError("TIFF magic %d" % magic)
    off = struct.unpack(e + "Q", data[8:16])[0] if big else struct.unpack(e + "I", data[4:8])[0]
    ifds, seen = [], set()
    while off and off not in seen and off < len(data) and len(ifds) < 256:
        seen.add(off)
        if big:
            n = struct.unpack(e + "Q", data[off:off + 8])[0]
            p, es = off + 8, 20
        else:
            n = struct.unpack(e + "H", data[off:off + 2])[0]
            p, es = off + 2, 12
        tags = []
        for k in range(min(n, 4096)):
            ent = data[p + k * es:p + (k + 1) * es]
            if big:
                tag, typ, cnt = struct.unpack(e + "HHQ", ent[:12])
                field = ent[12:20]
            else:
                tag, typ, cnt = struct.unpack(e + "HHI", ent[:8])
                field = ent[8:12]
            size = TIFF_SIZE.get(typ, 1) * cnt
            if size <= len(field):
                raw, voff = field[:size], None
            else:
                voff = struct.unpack(e + ("Q" if big else "I"), field)[0]
                raw = data[voff:voff + size]
            t = {"tag": tag, "hex": "0x%04X" % tag,
                 "name": TIFF_TAGS.get(tag, "private" if tag >= 32768 else "?"),
                 "type": typ, "count": cnt, "bytes": size}
            if voff is not None:
                t["offset"] = voff
            if typ == 2:
                t["value"] = raw.decode("latin-1").rstrip("\x00")[:2000]
                if size > 2000:
                    t["truncated"] = True
            elif typ in (5, 10) and cnt <= 16:
                f = e + ("%dI" if typ == 5 else "%di") % (2 * cnt)
                v = struct.unpack(f, raw[:8 * cnt])
                t["value"] = [v[i] / v[i + 1] if v[i + 1] else None for i in range(0, len(v), 2)]
            elif typ in TIFF_FMT and cnt <= 16:
                t["value"] = list(struct.unpack(e + "%d%s" % (cnt, TIFF_FMT[typ]),
                                                raw[:TIFF_SIZE[typ] * cnt]))
            elif typ in TIFF_FMT:
                t["first"] = list(struct.unpack(e + "8" + TIFF_FMT[typ], raw[:TIFF_SIZE[typ] * 8]))
            if typ in (1, 2, 7) and size > 64:
                txt, enc = decode_text(raw)
                t["printable"] = round(printable_ratio(raw if enc == "utf-8" else raw[0::2]), 3)
                if t["printable"] > 0.8:
                    t["preview"] = re.sub(r"\s+", " ", txt[:300])
                if out_dir is not None:
                    fn = "%s_ifd%d_tag%s.bin" % (prefix, len(ifds), t["hex"])
                    (Path(out_dir) / fn).write_bytes(raw)
                    t["file"] = fn
                    if t["printable"] > 0.8:
                        tf = fn[:-4] + ".txt"
                        (Path(out_dir) / tf).write_text(txt, encoding="utf-8")
                        t["text_file"] = tf
            tags.append(t)
        nxt_at = p + n * es
        off = (struct.unpack(e + "Q", data[nxt_at:nxt_at + 8])[0] if big
               else struct.unpack(e + "I", data[nxt_at:nxt_at + 4])[0])
        by = {t["tag"]: t for t in tags}

        def v(tag):
            x = by.get(tag, {}).get("value")
            return x[0] if isinstance(x, list) and len(x) == 1 else x
        ifds.append({"width": v(256), "length": v(257), "bits": v(258), "samples": v(277),
                     "compression": v(259), "photometric": v(262), "sample_format": v(339),
                     "tags": tags})
    return {"byte_order": e, "bigtiff": big, "ifds": ifds}


def find_xml(data, out_dir=None, prefix="dsx", limit=20):
    found = []
    for enc, pat, term in (("utf-8", b"<?xml", b"\x00"),
                           ("utf-16-le", "<?xml".encode("utf-16-le"), b"\x00\x00\x00")):
        pos = 0
        while len(found) < limit:
            k = data.find(pat, pos)
            if k < 0:
                break
            end = data.find(term, k)
            if end < 0:
                end = len(data)
            if enc == "utf-16-le" and (end - k) % 2:
                end += 1
            blob = data[k:min(end, k + 8 * 1024 * 1024)]
            txt = blob.decode(enc, "replace")
            m = re.search(r"<([A-Za-z_][\w:.-]*)[\s>]", txt[5:])
            item = {"offset": k, "bytes": len(blob), "encoding": enc,
                    "root": m.group(1) if m else None}
            if out_dir is not None:
                fn = "%s_xml_%d.xml" % (prefix, len(found))
                (Path(out_dir) / fn).write_text(txt, encoding="utf-8")
                item["file"] = fn
            found.append(item)
            pos = k + max(len(blob), 1)
    return found


def inspect_dsx(path, out_dir=None):
    data = Path(path).read_bytes()
    info = {"path": str(path), "bytes": len(data), "magic": data[:8].hex(" ")}
    if data[:2] in (b"II", b"MM"):
        try:
            info["tiff"] = parse_tiff(data, out_dir)
        except Exception as ex:
            info["tiff_error"] = repr(ex)
    elif data[:2] == b"PK":
        with zipfile.ZipFile(path) as zf:
            info["zip"] = [{"name": i.filename, "bytes": i.file_size} for i in zf.infolist()]
    elif data[:8] == bytes.fromhex("d0cf11e0a1b11ae1"):
        info["container"] = "OLE compound file (needs olefile to read)"
    info["xml"] = find_xml(data, out_dir)
    return info


def dsx_summary(info):
    lines = ["file %s: %d bytes, magic %s" % (info["path"], info["bytes"], info["magic"])]
    for k, ifd in enumerate(info.get("tiff", {}).get("ifds", [])):
        lines.append("  IFD %d: %sx%s bits %s samples %s compression %s photometric %s fmt %s, %d tags"
                     % (k, ifd["width"], ifd["length"], ifd["bits"], ifd["samples"],
                        ifd["compression"], ifd["photometric"], ifd["sample_format"],
                        len(ifd["tags"])))
        for t in ifd["tags"]:
            if t["name"] in ("private", "?") or t["tag"] in (270, 271, 272, 305, 306, 282, 283, 296):
                val = t.get("value", t.get("preview", t.get("first", "")))
                lines.append("    %s %-22s type %2d count %-8d %s"
                             % (t["hex"], t["name"], t["type"], t["count"], str(val)[:150]))
    for x in info.get("xml", []):
        lines.append("  XML at %d (%s, %d bytes) root <%s> -> %s"
                     % (x["offset"], x["encoding"], x["bytes"], x["root"], x.get("file")))
    if "zip" in info:
        lines += ["  zip: %s (%d bytes)" % (z["name"], z["bytes"]) for z in info["zip"]]
    if "container" in info:
        lines.append("  " + info["container"])
    return lines


# ---------------------------------------------------------------- Windows: session, process, windows

if IS_WIN:
    from ctypes import wintypes as W

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    g32 = ctypes.WinDLL("gdi32", use_last_error=True)
    ver32 = ctypes.WinDLL("version", use_last_error=True)

    k32.OpenProcess.restype = W.HANDLE
    k32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k32.CloseHandle.argtypes = [W.HANDLE]
    k32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
    k32.ProcessIdToSessionId.argtypes = [W.DWORD, ctypes.POINTER(W.DWORD)]
    ver32.GetFileVersionInfoSizeW.argtypes = [W.LPCWSTR, ctypes.POINTER(W.DWORD)]
    ver32.GetFileVersionInfoW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p]
    ver32.VerQueryValueW.argtypes = [ctypes.c_void_p, W.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                     ctypes.POINTER(W.UINT)]
    WNDENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    u32.EnumWindows.argtypes = [WNDENUMPROC, W.LPARAM]
    u32.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    u32.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    u32.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    u32.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
    u32.IsWindowVisible.argtypes = [W.HWND]
    u32.IsIconic.argtypes = [W.HWND]
    u32.GetDC.restype = W.HDC
    u32.GetDC.argtypes = [W.HWND]
    u32.ReleaseDC.argtypes = [W.HWND, W.HDC]
    g32.CreateCompatibleDC.restype = W.HDC
    g32.CreateCompatibleDC.argtypes = [W.HDC]
    g32.CreateCompatibleBitmap.restype = W.HBITMAP
    g32.CreateCompatibleBitmap.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int]
    g32.SelectObject.restype = W.HGDIOBJ
    g32.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
    g32.BitBlt.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           W.HDC, ctypes.c_int, ctypes.c_int, W.DWORD]
    g32.DeleteObject.argtypes = [W.HGDIOBJ]
    g32.DeleteDC.argtypes = [W.HDC]
    g32.GetDIBits.argtypes = [W.HDC, W.HBITMAP, W.UINT, W.UINT, ctypes.c_void_p,
                              ctypes.c_void_p, W.UINT]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                    ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
                    ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG),
                    ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD),
                    ("biClrImportant", W.DWORD)]

    try:  # physical pixels, so UIA rectangles and screenshots agree
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        safe(lambda: u32.SetProcessDPIAware())


def session_of(pid):
    sid = W.DWORD()
    return sid.value if k32.ProcessIdToSessionId(pid, ctypes.byref(sid)) else None


def session_info():
    info = {"probe_version": VERSION, "time": now(), "python": sys.version,
            "python_exe": sys.executable, "python_64bit": sys.maxsize > 2 ** 32,
            "platform": platform.platform(), "computer": platform.node(),
            "user": os.environ.get("USERNAME") or os.environ.get("USER")}
    info["comtypes"] = safe(lambda: __import__("comtypes").__version__, "missing")
    if IS_WIN:
        info["session_id"] = session_of(os.getpid())
        info["console_session_id"] = k32.WTSGetActiveConsoleSessionId()
        info["session_name"] = os.environ.get("SESSIONNAME")
        info["ssh"] = bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_CLIENT"))
        info["elevated"] = bool(safe(lambda: ctypes.windll.shell32.IsUserAnAdmin(), 0))
    return info


def file_version(path):
    res = {}
    size = ver32.GetFileVersionInfoSizeW(path, None)
    if not size:
        return res
    buf = ctypes.create_string_buffer(size)
    if not ver32.GetFileVersionInfoW(path, 0, size, buf):
        return res
    p, n = ctypes.c_void_p(), W.UINT()
    if ver32.VerQueryValueW(buf, "\\", ctypes.byref(p), ctypes.byref(n)) and n.value >= 24:
        _, _, fms, fls, pms, pls = struct.unpack("<6I", ctypes.string_at(p.value, 24))
        res["file_version"] = "%d.%d.%d.%d" % (fms >> 16, fms & 0xFFFF, fls >> 16, fls & 0xFFFF)
        res["product_version"] = "%d.%d.%d.%d" % (pms >> 16, pms & 0xFFFF, pls >> 16, pls & 0xFFFF)
    if ver32.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(p),
                            ctypes.byref(n)) and n.value >= 4:
        lang, cp = struct.unpack("<HH", ctypes.string_at(p.value, 4))
        for key in ("ProductName", "ProductVersion", "FileDescription", "CompanyName"):
            sub = "\\StringFileInfo\\%04x%04x\\%s" % (lang, cp, key)
            if ver32.VerQueryValueW(buf, sub, ctypes.byref(p), ctypes.byref(n)) and n.value:
                res[key] = ctypes.wstring_at(p.value, n.value).rstrip("\x00")
    return res


def exe_path(pid):
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = W.DWORD(1024)
        return buf.value if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else None
    finally:
        k32.CloseHandle(h)


def dsx_processes(name=PROC_NAME):
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq %s" % name],
                         capture_output=True, text=True, errors="replace").stdout
    procs = []
    for r in csv.reader(out.splitlines()):
        if len(r) >= 4 and r[0].lower() == name.lower():
            pid = int(r[1])
            p = {"pid": pid, "session_name": r[2], "session": safe(lambda: int(r[3])),
                 "memory": r[4] if len(r) > 4 else None, "exe": safe(lambda: exe_path(pid))}
            if p["exe"]:
                p.update(safe(lambda: file_version(p["exe"]), {}))
            procs.append(p)
    return procs


def top_windows(pids):
    pids, found = set(pids), []

    def cb(hwnd, _):
        pid = W.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            t = ctypes.create_unicode_buffer(512)
            c = ctypes.create_unicode_buffer(256)
            u32.GetWindowTextW(hwnd, t, 512)
            u32.GetClassNameW(hwnd, c, 256)
            r = W.RECT()
            u32.GetWindowRect(hwnd, ctypes.byref(r))
            found.append({"hwnd": int(hwnd), "pid": pid.value, "title": t.value, "class": c.value,
                          "visible": bool(u32.IsWindowVisible(hwnd)),
                          "minimized": bool(u32.IsIconic(hwnd)),
                          "rect": [r.left, r.top, r.right - r.left, r.bottom - r.top]})
        return True
    u32.EnumWindows(WNDENUMPROC(cb), 0)
    vis = [w for w in found if w["visible"] and w["rect"][2] > 0 and w["rect"][3] > 0]
    vis.sort(key=lambda w: (-bool(w["title"]), -w["rect"][2] * w["rect"][3]))
    return vis, found


def screenshot(rect, path):
    if not IS_WIN or not rect:
        return False
    l, t, w, h = rect
    if w <= 0 or h <= 0 or w * h > 50_000_000:
        return False
    hdc = u32.GetDC(None)
    mdc = g32.CreateCompatibleDC(hdc)
    bmp = g32.CreateCompatibleBitmap(hdc, w, h)
    old = g32.SelectObject(mdc, bmp)
    try:
        if not g32.BitBlt(mdc, 0, 0, w, h, hdc, l, t, 0x00CC0020 | 0x40000000):
            return False
        bmi = BITMAPINFOHEADER(biSize=40, biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not g32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bmi), 0):
            return False
        write_png(path, w, h, bgra_to_rgb(buf.raw, w, h))
        return True
    finally:
        g32.SelectObject(mdc, old)
        g32.DeleteObject(bmp)
        g32.DeleteDC(mdc)
        u32.ReleaseDC(None, hdc)


def reachability(sess, procs, wins):
    if not IS_WIN:
        return False, "not Windows"
    if not procs:
        return False, "DSX-BSW (%s) is not running." % PROC_NAME
    other = [p for p in procs if p["session"] is not None and p["session"] != sess["session_id"]]
    if other and len(other) == len(procs):
        return False, ("DSX-BSW runs in session %s (%s); this Python runs in session %s%s. "
                       "UI Automation cannot reach another session's desktop: a helper must "
                       "run in session %s (started at logon) and the SSH side talk to it."
                       % (other[0]["session"], other[0]["session_name"], sess["session_id"],
                          " (SSH)" if sess.get("ssh") else "", other[0]["session"]))
    if not wins:
        return False, ("DSX-BSW runs in this session but none of its windows is visible "
                       "(minimized to the tray, still starting, or on another desktop).")
    return True, "reachable: %d window(s), main '%s'" % (len(wins), wins[0]["title"])


# ---------------------------------------------------------------- UI Automation

class UIA:
    def __init__(self, maxtext=2000):
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        self.U = U
        self.auto = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        self.walker = self.auto.ControlViewWalker
        self.maxtext = maxtext
        self.ctypes = {getattr(U, n): n[4:-13] for n in dir(U)
                       if n.startswith("UIA_") and n.endswith("ControlTypeId")}
        self.patterns = {}
        for n in dir(U):
            m = re.fullmatch(r"UIA_(\w+?)PatternId", n)
            if m:
                avail = getattr(U, "UIA_Is%sPatternAvailablePropertyId" % m.group(1), None)
                if avail is not None:
                    self.patterns[m.group(1)] = (getattr(U, n), avail)
        # Cache requests: one cross-process call per control instead of ~50.
        self.P = {n[4:-10]: getattr(U, n) for n in dir(U)
                  if n.startswith("UIA_") and n.endswith("PropertyId")}
        basic = ["Name", "AutomationId", "ControlType", "ClassName", "LocalizedControlType",
                 "FrameworkId", "IsEnabled", "IsOffscreen", "HelpText", "ItemStatus",
                 "AccessKey", "NativeWindowHandle", "BoundingRectangle"]
        self.rec_cr = self._cache(basic + ["Is%sPatternAvailable" % p for p in self.patterns])
        self.light_props = {"value": "ValueValue", "range": "RangeValueValue",
                            "toggle": "ToggleToggleState",
                            "expand": "ExpandCollapseExpandCollapseState",
                            "selected": "SelectionItemIsSelected",
                            "window": "WindowWindowVisualState"}
        self.light_cr = self._cache(["Name", "IsEnabled", "IsOffscreen"]
                                    + list(self.light_props.values()))

    def _cache(self, names):
        cr = self.auto.CreateCacheRequest()
        for n in names:
            if n in self.P:
                safe(lambda: cr.AddProperty(self.P[n]))
        return cr

    def pattern(self, el, name, iface=None):
        p = el.GetCurrentPattern(self.patterns[name][0])
        return p.QueryInterface(getattr(self.U, iface or "IUIAutomation%sPattern" % name))

    def from_hwnd(self, hwnd):
        return self.auto.ElementFromHandle(hwnd)

    def find_all(self, root, **props):
        cond = None if props else self.auto.CreateTrueCondition()
        for prop, val in props.items():
            c = self.auto.CreatePropertyCondition(getattr(self.U, "UIA_%sPropertyId" % prop), val)
            cond = c if cond is None else self.auto.CreateAndCondition(cond, c)
        arr = root.FindAll(self.U.TreeScope_Descendants, cond)
        return [arr.GetElement(i) for i in range(arr.Length)]

    def values(self, el, pats, text_max=None):
        r = {}
        for name in pats:
            try:
                if name == "Value":
                    p = self.pattern(el, name)
                    r["value"] = p.CurrentValue
                    r["value_readonly"] = bool(p.CurrentIsReadOnly)
                elif name == "RangeValue":
                    p = self.pattern(el, name)
                    r["range"] = {"value": p.CurrentValue, "min": p.CurrentMinimum,
                                  "max": p.CurrentMaximum, "small": p.CurrentSmallChange,
                                  "large": p.CurrentLargeChange,
                                  "readonly": bool(p.CurrentIsReadOnly)}
                elif name == "Toggle":
                    r["toggle"] = TOGGLE[self.pattern(el, name).CurrentToggleState]
                elif name == "ExpandCollapse":
                    r["expand"] = EXPAND[self.pattern(el, name).CurrentExpandCollapseState]
                elif name == "SelectionItem":
                    r["selected"] = bool(self.pattern(el, name).CurrentIsSelected)
                elif name == "Selection":
                    arr = self.pattern(el, name).GetCurrentSelection()
                    r["selection"] = [arr.GetElement(i).CurrentName for i in range(arr.Length)]
                elif name == "Text":
                    r["text"] = self.pattern(el, name).DocumentRange.GetText(
                        text_max or self.maxtext)
                elif name == "Window":
                    p = self.pattern(el, name)
                    r["window"] = {"modal": bool(p.CurrentIsModal),
                                   "state": WINSTATE[p.CurrentWindowVisualState]}
                elif name == "Scroll":
                    p = self.pattern(el, name)
                    r["scroll"] = [p.CurrentHorizontalScrollPercent, p.CurrentVerticalScrollPercent]
                elif name == "Grid":
                    p = self.pattern(el, name)
                    r["grid"] = [p.CurrentRowCount, p.CurrentColumnCount]
                elif name == "LegacyIAccessible":
                    p = self.pattern(el, name)
                    lv = {"value": p.CurrentValue, "state": p.CurrentState,
                          "default_action": p.CurrentDefaultAction}
                    if lv["value"] or lv["default_action"]:
                        r["legacy"] = lv
            except Exception as ex:
                r["%s_error" % name] = str(ex)[:120]
        return r

    def record(self, el):
        try:  # one call for every basic property and every pattern's availability
            src = el.BuildUpdatedCache(self.rec_cr)
            g = lambda n: prim(safe(lambda: src.GetCachedPropertyValue(self.P[n])))
            rect = safe(lambda: src.CachedBoundingRectangle)
        except Exception:
            g = lambda n: prim(safe(lambda: el.GetCurrentPropertyValue(self.P[n])))
            rect = safe(lambda: el.CurrentBoundingRectangle)
        ct = g("ControlType")
        r = {"name": g("Name"), "automation_id": g("AutomationId"),
             "type": self.ctypes.get(ct, ct), "class": g("ClassName"),
             "localized_type": g("LocalizedControlType"), "framework": g("FrameworkId"),
             "enabled": bool(g("IsEnabled")), "offscreen": bool(g("IsOffscreen")),
             "help": g("HelpText"), "item_status": g("ItemStatus"),
             "access_key": g("AccessKey"), "hwnd": g("NativeWindowHandle") or None}
        if rect is not None and rect.right > rect.left and rect.bottom > rect.top:
            r["rect"] = [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top]
        pats = [name for name in self.patterns if g("Is%sPatternAvailable" % name)]
        r["patterns"] = pats
        r.update(self.values(el, pats))
        return r

    def light(self, el, rec):
        """The part of an element's state that a watch compares (one cached read)."""
        try:
            src = el.BuildUpdatedCache(self.light_cr)
            get = lambda n: prim(src.GetCachedPropertyValue(self.P[n]))
            s = {"name": get("Name"), "enabled": bool(get("IsEnabled")),
                 "offscreen": bool(get("IsOffscreen"))}
        except Exception:
            return {"gone": True}
        pats = set(rec.get("patterns", []))
        for k, pat in (("value", "Value"), ("range", "RangeValue"), ("toggle", "Toggle"),
                       ("expand", "ExpandCollapse"), ("selected", "SelectionItem"),
                       ("window", "Window")):
            if pat in pats:
                v = safe(lambda: get(self.light_props[k]))
                names = {"toggle": TOGGLE, "expand": EXPAND, "window": WINSTATE}.get(k)
                if names and isinstance(v, int) and 0 <= v < len(names):
                    v = names[v]
                s[k] = v
        extra = [p for p in ("Selection", "Text") if p in pats]
        if extra:
            v = self.values(el, extra, text_max=300)
            s.update({k: v[k] for k in v if not k.endswith("_error")})
        return s

    def tree(self, roots, limit=30000, progress=True):
        recs, elems = [], []
        stack = [(el, -1, 0, w) for w, el in reversed(list(enumerate(roots)))]
        t0 = time.time()
        while stack and len(recs) < limit:
            el, parent, depth, w = stack.pop()
            i = len(recs)
            r = {"i": i, "parent": parent, "depth": depth, "win": w}
            try:
                r.update(self.record(el))
            except Exception as ex:
                r["error"] = str(ex)[:200]
            recs.append(r)
            elems.append(el)
            kids = []
            try:
                c = self.walker.GetFirstChildElement(el)
                while c:
                    kids.append(c)
                    c = self.walker.GetNextSiblingElement(c)
            except Exception:
                pass
            for k in reversed(kids):
                stack.append((k, i, depth + 1, w))
            if progress and len(recs) % 250 == 0:
                print("  %d controls, %.0f s" % (len(recs), time.time() - t0), flush=True)
        for r in recs:  # the automation id of the parent, for stable keys
            r["parent_id"] = recs[r["parent"]].get("automation_id") if r["parent"] >= 0 else None
        return recs, elems


def label(r):
    return "#%d %s %s '%s'" % (r["i"], r.get("type"), r.get("automation_id") or "-",
                               (r.get("name") or "")[:50])


def key(r):
    """Identity of a control across snapshots: its id, or its name when it has none."""
    return (r.get("win"), r.get("type"), r.get("automation_id") or "",
            r.get("parent_id") or "", "" if r.get("automation_id") else (r.get("name") or "")[:40])


def state_text(r):
    parts = []
    for k in ("value", "range", "toggle", "expand", "selected", "selection", "window", "legacy"):
        if k in r:
            parts.append("%s=%s" % (k, json.dumps(r[k], ensure_ascii=False)))
    if "text" in r:
        parts.append("text=%s" % json.dumps(r["text"][:80], ensure_ascii=False))
    return " ".join(parts)


def stateful(r):
    if any(k in r for k in ("value", "range", "toggle", "expand", "selected", "selection",
                            "text", "legacy")):
        return True
    return r.get("type") in ("Text", "Edit") and bool(re.search(r"\d", r.get("name") or ""))


def write_tree(out, tag, recs):
    write_json(out / ("tree_%s.json" % tag), recs)
    cols = ["i", "parent", "depth", "win", "type", "automation_id", "name", "class",
            "enabled", "offscreen", "rect", "patterns", "state"]
    with open(out / ("controls_%s.csv" % tag), "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f)
        wr.writerow(cols)
        for r in recs:
            wr.writerow([r.get("i"), r.get("parent"), r.get("depth"), r.get("win"),
                         r.get("type"), r.get("automation_id"), r.get("name"), r.get("class"),
                         r.get("enabled"), r.get("offscreen"), r.get("rect"),
                         " ".join(r.get("patterns", [])), state_text(r)])


def tree_summary(recs):
    lines = []
    types = collections.Counter(r.get("type") for r in recs)
    pats = collections.Counter(p for r in recs for p in r.get("patterns", []))
    fw = collections.Counter(r.get("framework") for r in recs)
    lines.append("%d controls; frameworks %s" % (len(recs), dict(fw)))
    lines.append("types: " + ", ".join("%s %d" % kv for kv in types.most_common()))
    lines.append("patterns: " + ", ".join("%s %d" % kv for kv in pats.most_common()))
    lines.append("")
    lines.append("Readable state (values, ranges, toggles, selections, text, labels with digits):")
    for r in recs:
        if stateful(r):
            lines.append("  %-70s %s%s %s" % (label(r)[:70], "" if r.get("enabled") else "[disabled]",
                                             "[offscreen]" if r.get("offscreen") else "",
                                             state_text(r)[:200]))
    lines.append("")
    lines.append("Settable (Value not read-only, RangeValue not read-only):")
    for r in recs:
        if ("value" in r and not r.get("value_readonly")) or \
                ("range" in r and not r["range"].get("readonly")):
            lines.append("  " + label(r))
    lines.append("")
    lines.append("Pressable (Invoke / Toggle), on screen and enabled:")
    for r in recs:
        if r.get("enabled") and not r.get("offscreen") and \
                ({"Invoke", "Toggle"} & set(r.get("patterns", []))):
            lines.append("  " + label(r))
    dup = collections.Counter(r.get("automation_id") for r in recs if r.get("automation_id"))
    lines.append("")
    lines.append("Repeated automation ids: " + ", ".join("%s x%d" % (a, n) for a, n in
                                                         dup.most_common() if n > 1))
    lines.append("")
    lines.append("Whitelisted action controls:")
    for name, spec in ACTIONS.items():
        inst = [r for r in recs if r.get("automation_id") == spec["aid"]]
        ok = [r for r in inst if r.get("enabled") and not r.get("offscreen")]
        lines.append("  %-5s %-28s %d instance(s), %d enabled on screen" %
                     (name, spec["aid"], len(inst), len(ok)))
    return lines


# ---------------------------------------------------------------- commands

class Ctx:
    def __init__(self, args, cmd, need_ui=True):
        self.args = args
        self.out = make_out(cmd, args.out)
        self.log_lines = []
        self.sess = session_info()
        self.procs = dsx_processes(args.process) if IS_WIN else []
        self.wins, self.all_wins = top_windows([p["pid"] for p in self.procs]) if IS_WIN else ([], [])
        self.ok, self.why = reachability(self.sess, self.procs, self.wins)
        write_json(self.out / "session.json", {"session": self.sess, "processes": self.procs,
                                               "windows": self.all_wins, "reachable": self.ok,
                                               "why": self.why})
        self.say("probe %s, %s" % (VERSION, now()))
        self.say("python %s (%s-bit), session %s %s%s%s" % (
            platform.python_version(), 64 if self.sess.get("python_64bit") else 32,
            self.sess.get("session_id"), self.sess.get("session_name") or "",
            " SSH" if self.sess.get("ssh") else "", " elevated" if self.sess.get("elevated") else ""))
        for p in self.procs:
            self.say("DSX-BSW pid %s session %s (%s) version %s %s" % (
                p["pid"], p["session"], p["session_name"],
                p.get("ProductVersion") or p.get("product_version"), p.get("exe") or ""))
        self.say(("OK: " if self.ok else "NOT REACHABLE: ") + self.why)
        self.uia = None
        if need_ui and self.ok:
            if self.sess["comtypes"] == "missing":
                self.say("comtypes is missing: pip install comtypes")
                self.ok = False
            else:
                self.uia = UIA(args.maxtext)
                self.roots = [self.uia.from_hwnd(w["hwnd"]) for w in self.wins]

    def say(self, s):
        print(s, flush=True)
        self.log_lines.append(s)

    def finish(self, extra=()):
        self.log_lines += list(extra)
        (self.out / "summary.txt").write_text("\n".join(self.log_lines) + "\n", encoding="utf-8")
        z = zip_dir(self.out)
        print("\nResults: %s\nZip:     %s" % (self.out, z))


def cmd_session(args):
    c = Ctx(args, "session", need_ui=True)
    if c.uia:
        main = c.roots[0]
        c.say("UI Automation: main window '%s', class %s, framework %s, %s direct children" % (
            safe(lambda: main.CurrentName), safe(lambda: main.CurrentClassName),
            safe(lambda: main.CurrentFrameworkId), safe(lambda: _count_children(c.uia, main))))
    c.finish()


def _count_children(uia, el):
    n, ch = 0, uia.walker.GetFirstChildElement(el)
    while ch:
        n += 1
        ch = uia.walker.GetNextSiblingElement(ch)
    return n


def shoot_windows(c, tag):
    for k, w in enumerate(c.wins):
        if not w["minimized"]:
            screenshot(w["rect"], c.out / ("screen_%s_w%d.png" % (tag, k)))


def cmd_discover(args):
    c = Ctx(args, "discover")
    if not c.uia:
        return c.finish()
    shoot_windows(c, "base")
    c.say("Reading every control (this can take a minute)...")
    recs, elems = c.uia.tree(c.roots)
    write_tree(c.out, "base", recs)
    for r in recs:
        if r.get("automation_id") == "imgImageLiveCCD" and r.get("rect") and not r.get("offscreen"):
            if screenshot(r["rect"], c.out / "live_ccd.png"):
                c.say("live image region %s saved (live_ccd.png)" % r["rect"])
    lines = tree_summary(recs)
    if args.reveal:
        lines += [""] + reveal(c, recs, elems)
    for s in lines[:12]:
        print(s)
    c.finish([""] + lines)


def confirm(prompt, word, yes):
    if yes:
        return True
    print(prompt)
    try:
        return input("Type %s to continue: " % word).strip() == word
    except EOFError:
        return False


def expand_groups(c):
    done = []
    for _ in range(3):
        n = 0
        for root in c.roots:
            for e in safe(lambda: c.uia.find_all(root, ControlType=c.uia.U.UIA_GroupControlTypeId,
                                                 IsExpandCollapsePatternAvailable=True), []):
                try:
                    if not e.CurrentIsEnabled:
                        continue
                    p = c.uia.pattern(e, "ExpandCollapse")
                    if p.CurrentExpandCollapseState == 0:
                        p.Expand()
                        done.append((e, e.CurrentAutomationId or e.CurrentName))
                        n += 1
                        time.sleep(0.3)
                except Exception:
                    pass
        if not n:
            break
    return done


def collapse(c, done):
    for e, _ in reversed(done):
        safe(lambda: c.uia.pattern(e, "ExpandCollapse").Collapse())
        time.sleep(0.1)


def reveal(c, base_recs, base_elems):
    lines = ["Reveal (tabs selected, groups expanded, then put back):"]
    if not confirm("--reveal selects every tab and expands every collapsed group of DSX-BSW "
                   "(UI only; nothing is captured, focused or moved), then puts them back.\n"
                   "Watch the instrument the first time.", "reveal", c.args.yes):
        return lines + ["  skipped"]
    base_keys = collections.Counter(key(r) for r in base_recs)
    tabs = [(e, r) for e, r in zip(base_elems, base_recs)
            if r.get("type") == "TabItem" and "SelectionItem" in r.get("patterns", [])]
    orig = [(e, r) for e, r in tabs if r.get("selected")]
    lines.append("  %d tab items, selected now: %s" % (len(tabs), [label(r) for _, r in orig]))
    states = [(None, None)] + tabs
    for k, (e, r) in enumerate(states):
        tag = "reveal%02d" % k
        what = "groups expanded on the current tabs" if e is None else "tab " + label(r)
        if e is not None:
            try:
                c.uia.pattern(e, "SelectionItem").Select()
                time.sleep(1.0)
            except Exception as ex:
                lines.append("  %s: could not select (%s)" % (what, ex))
                continue
        done = expand_groups(c)
        time.sleep(0.5)
        shoot_windows(c, tag)
        recs, _ = c.uia.tree(c.roots, progress=False)
        write_tree(c.out, tag, recs)
        new = [x for x in recs if key(x) not in base_keys]
        lines.append("  %s: %s, %d expanded, %d controls, %d not in base"
                     % (tag, what, len(done), len(recs), len(new)))
        for x in new[:400]:
            if x.get("automation_id") or stateful(x):
                lines.append("      + %-66s %s" % (label(x)[:66], state_text(x)[:150]))
        collapse(c, done)
    for e, r in orig:  # outer tabs first (tree order)
        safe(lambda: c.uia.pattern(e, "SelectionItem").Select())
        time.sleep(0.5)
    lines.append("  tabs put back: %s" % [label(r) for _, r in orig])
    return lines


def diff(a, b):
    out = []
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            out.append("%s: %s -> %s" % (k, json.dumps(a.get(k), ensure_ascii=False)[:120],
                                         json.dumps(b.get(k), ensure_ascii=False)[:120]))
    return "; ".join(out)


def watch(c, seconds, every, rewalk, logf, on_tick=None, t_origin=None):
    """Re-reads every element's light state each tick; re-walks the tree every `rewalk` s."""
    recs, elems = c.uia.tree(c.roots, progress=False)
    states = [c.uia.light(e, r) for e, r in zip(elems, recs)]
    counts = collections.Counter()
    last = {}
    hw = {w["hwnd"]: w for w in c.all_wins}
    t0 = t_origin or time.time()
    end = time.time() + seconds
    next_walk = time.time() + rewalk
    ticks, slow = 0, 0.0

    def log(s):
        line = "%8.2f s  %s" % (time.time() - t0, s)
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()
    while time.time() < end:
        ts = time.time()
        for k, (e, r) in enumerate(zip(elems, recs)):
            s = c.uia.light(e, r)
            if s != states[k]:
                log("%s  %s" % (label(r), diff(states[k], s)))
                counts[label(r)] += 1
                last[label(r)] = s
                states[k] = s
        _, allw = top_windows([p["pid"] for p in c.procs])
        now_hw = {w["hwnd"]: w for w in allw}
        for h in set(now_hw) - set(hw):
            w = now_hw[h]
            log("WINDOW OPENED  '%s' class %s visible %s rect %s" % (w["title"], w["class"],
                                                                     w["visible"], w["rect"]))
        for h in set(hw) - set(now_hw):
            log("WINDOW CLOSED  '%s' class %s" % (hw[h]["title"], hw[h]["class"]))
        if set(now_hw) != set(hw):
            c.wins, c.all_wins = top_windows([p["pid"] for p in c.procs])
            c.roots = [c.uia.from_hwnd(w["hwnd"]) for w in c.wins]
            next_walk = 0
        hw = now_hw
        if on_tick:
            on_tick(log)
        if time.time() >= next_walk:
            nrecs, nelems = c.uia.tree(c.roots, progress=False)
            ok_, nk = collections.Counter(key(r) for r in recs), collections.Counter(key(r) for r in nrecs)
            for kk in (nk - ok_):
                r = next(x for x in nrecs if key(x) == kk)
                log("APPEARED  %s %s" % (label(r), state_text(r)[:150]))
            for kk in (ok_ - nk):
                r = next(x for x in recs if key(x) == kk)
                log("GONE      %s" % label(r))
            recs, elems = nrecs, nelems
            states = [c.uia.light(e, r) for e, r in zip(elems, recs)]
            next_walk = time.time() + rewalk
        ticks += 1
        dur = time.time() - ts
        slow = max(slow, dur)
        time.sleep(max(0.0, every - dur))
    return counts, last, ticks, slow


def cmd_watch(args):
    c = Ctx(args, "watch")
    if not c.uia:
        return c.finish()
    c.say("Watching DSX-BSW for %d s (Ctrl+C ends early). Note the time of each thing you do."
          % args.seconds)
    lines = []
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        try:
            counts, last, ticks, slow = watch(c, args.seconds, args.every, args.rewalk, logf)
            lines.append("%d ticks, slowest %.2f s" % (ticks, slow))
        except KeyboardInterrupt:
            counts, last = collections.Counter(), {}
            lines.append("stopped with Ctrl+C (see watch.log)")
    lines.append("")
    lines.append("Controls that changed (count, last state):")
    for lab, n in counts.most_common():
        lines.append("  %4d  %-70s %s" % (n, lab[:70], json.dumps(last[lab], ensure_ascii=False)[:200]))
    c.finish([""] + lines)


def cmd_action(args):
    spec = ACTIONS[args.name]
    c = Ctx(args, "action_" + args.name)
    if not c.uia:
        return c.finish()
    recs, elems = c.uia.tree(c.roots)
    write_tree(c.out, "before", recs)
    inst = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == spec["aid"]]
    ok = [(e, r) for e, r in inst if r.get("enabled") and not r.get("offscreen")
          and "Invoke" in r.get("patterns", [])]
    for _, r in inst:
        c.say("  instance %s enabled %s offscreen %s rect %s" % (label(r), r.get("enabled"),
                                                                r.get("offscreen"), r.get("rect")))
    if len(ok) != 1:
        c.say("REFUSED: %d enabled on-screen instance(s) of %s; exactly one is needed."
              % (len(ok), spec["aid"]))
        return c.finish()
    save_dir = Path(args.save_dir) if args.save_dir else None
    before = {}
    if save_dir:
        if not save_dir.is_dir():
            c.say("REFUSED: --save-dir %s is not a folder" % save_dir)
            return c.finish()
        before = {p: p.stat().st_mtime for p in save_dir.rglob("*") if p.is_file()}
        c.say("watching %s (%d files now)" % (save_dir, len(before)))
    if not confirm("About to press %s (%s): %s." % (args.name, spec["aid"], spec["what"]),
                   args.name, args.yes):
        c.say("not confirmed: nothing pressed")
        return c.finish()
    shoot_windows(c, "before")
    seen_files = {}

    def files_tick(log):
        if not save_dir:
            return
        for p in save_dir.rglob("*"):
            if p.is_file() and before.get(p) != safe(lambda: p.stat().st_mtime):
                sz = safe(lambda: p.stat().st_size)
                if seen_files.get(p) != sz:
                    log("FILE  %s  %s bytes" % (p, sz))
                    seen_files[p] = sz
    e, r = ok[0]
    t0 = time.time()
    c.uia.pattern(e, "Invoke").Invoke()
    c.say("pressed at %s (Invoke returned after %.2f s); watching %g s" %
          (now(), time.time() - t0, args.seconds or spec["seconds"]))
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        try:
            counts, last, ticks, slow = watch(c, args.seconds or spec["seconds"], args.every,
                                              args.rewalk, logf, on_tick=files_tick, t_origin=t0)
        except KeyboardInterrupt:
            counts, last = collections.Counter(), {}
    shoot_windows(c, "after")
    recs2, _ = c.uia.tree(c.roots, progress=False)
    write_tree(c.out, "after", recs2)
    lines = ["", "Controls that changed (count, last state):"]
    for lab, n in counts.most_common():
        lines.append("  %4d  %-70s %s" % (n, lab[:70], json.dumps(last[lab], ensure_ascii=False)[:200]))
    for p in seen_files:
        if p.suffix.lower() in (".dsx", ".tif", ".tiff") and p.exists():
            info = safe(lambda: inspect_dsx(p, c.out))
            if info:
                write_json(c.out / ("file_%s.json" % p.stem), info)
                lines += [""] + dsx_summary(info)
    c.finish(lines)


def cmd_dsxfile(args):
    out = make_out("dsxfile", args.out)
    info = inspect_dsx(args.path, out)
    write_json(out / "dsxfile.json", info)
    lines = dsx_summary(info)
    print("\n".join(lines))
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\nResults: %s\nZip:     %s" % (out, zip_dir(out)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--out", help="results folder (default ~/dsx_probe)")
        p.add_argument("--process", default=PROC_NAME, help="DSX-BSW process image name")
        p.add_argument("--maxtext", type=int, default=2000, help="characters kept from text")
        p.add_argument("--yes", action="store_true", help="skip the typed confirmation")
        p.add_argument("--every", type=float, default=0.5, help="watch tick, s")
        p.add_argument("--rewalk", type=float, default=15.0, help="re-read the whole tree, s")
    common(sub.add_parser("session", help="where this runs; is DSX-BSW reachable"))
    p = sub.add_parser("discover", help="every control and value (read only)")
    common(p)
    p.add_argument("--reveal", action="store_true", help="also select tabs / expand groups")
    p = sub.add_parser("watch", help="log every change of state (read only)")
    common(p)
    p.add_argument("--seconds", type=float, default=300)
    p = sub.add_parser("action", help="press one whitelisted control and log what changes")
    common(p)
    p.add_argument("name", choices=sorted(ACTIONS))
    p.add_argument("--save-dir", help="the Auto Save folder, to see the file appear")
    p.add_argument("--seconds", type=float, default=0, help="how long to watch afterwards")
    p = sub.add_parser("dsxfile", help="metadata of a saved .dsx file (any OS)")
    p.add_argument("path")
    p.add_argument("--out")
    args = ap.parse_args(argv)
    if args.cmd != "dsxfile" and not IS_WIN:
        sys.exit("%s needs Windows (dsxfile runs anywhere)" % args.cmd)
    {"session": cmd_session, "discover": cmd_discover, "watch": cmd_watch,
     "action": cmd_action, "dsxfile": cmd_dsxfile}[args.cmd](args)


if __name__ == "__main__":
    main()
