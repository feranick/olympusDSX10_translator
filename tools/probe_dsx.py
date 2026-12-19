#!/usr/bin/env python3
"""probe_dsx.py - discovery probe for the Olympus DSX-BSW software (DSX1000 / DSX10-UZH)
through Windows UI Automation. Phase 0 of a DSX translator: what can be read, what can be
pressed, and from where.

Needs: Windows, Python 3.14 (standalone: runs on older Python 3 too), comtypes (`pip install comtypes`).
`dsxfile` alone runs anywhere with the standard library.

Every command prints what it is doing as it goes; Ctrl+C ends any of them and still
writes the results. Results go to ~/dsx_probe/<time>_<command>/, zipped beside it.

  session                    Where this Python runs (session, SSH, elevation), DSX-BSW's
                             process, version and session, and whether its UI is reachable
                             from here. Read only. A few seconds.
  read [--every S --count N] The instrument's state as the UI shows it: objective, stage XY,
                             Z, field of view, zoom, observation method, light, exposure,
                             sensitivity, acquisition mode, busy. Read only. A few seconds;
                             with --every, prints what changes between reads.
  discover [--reveal]        Every control of every DSX-BSW window with every value UI
                             Automation can read, screenshots. Read only. --reveal also
                             expands every collapsed group (UI panels only: it never selects
                             a tab, presses or moves anything), dumps that state, and
                             collapses them again. Under a minute.
  watch [--free]             Guides you through a checklist, one step at a time (Enter when
                             each is done), and logs every change of readable state under
                             its step. Read only. --free: no steps, just watch --seconds.
  action snap|af|live|zfar|zfar_coarse
        [--save-dir DIR]     Presses ONE whitelisted control after you type its name, then logs
                             what changes, new windows and new files (in DIR, or the Auto save
                             folder when Auto save is on); snap stops once the file is written
                             or the capture ends. live: the menu bar's LIVE toggle. zfar /
                             zfar_coarse: one fine / coarse Z step away from the sample.
  autosave FOLDER NAME [--no-transfer] [--no-saveas] | --off
                             Turns DSX-BSW's Auto save on with that folder and file name (or
                             off), opening the lazy settings panels it needs; --no-transfer: no
                             image transfer to the analysis software; --no-saveas: no Save As
                             dialog. Reads everything back with the panels closed.
  lights [--methods BF,DF]   Switches the observation method through each (default BF, DF, MIX,
                             OBQ) and back, reading what the illumination panel shows in each.
  curve exposure|zoom        Steps the exposure slider (AUTO off) or the zoom slider through
                             positions, reads the ms or the zoom, view and label at each, and puts
                             it back. Exposure: a fit of ms against position.
  stop snap|af               snap: a capture, then its Stop 2 s in, timed. af: autofocus, listing
                             the controls that could stop it (pressing nothing else).
  dsxfile PATH               Structure and metadata of a saved .dsx file (TIFF tags, XML).
  jog UM [--dirs right,up]   Sets the jog distance box to UM and presses each arrow, then its opposite (THE
                             STAGE MOVES in XY and back), measuring each move from the status bar.
  watch --round 8            The guided watch with the phase 3 checklist: 3D acquisition and stitching,
                             done by hand.
  zcontrols                  Every control that may move or show Z (the Z buttons, a Z position box, the
                             focus and 3D slice settings): id, name, type, on screen, patterns, value, whether
                             the value can be typed. Read only. A few seconds.
  zstep [--steps far_fine,far_coarse] [--repeat N] [--method invoke|legacy|mouse]
                             Presses each Z button N times AWAY from the sample, then its opposite N times
                             back (Z MOVES), measuring each step from the Z readout: the step size, its sign
                             in the readout, and how long it takes to settle (P1.3).
  watch --round 9            The guided watch with the Z checklist (the knob, the buttons, a Z box, the
                             3D settings' slices), done by hand.

Round 7 at the DSX PC (DSX-BSW in its normal mode, not minimized, live on; each asks for a typed word,
puts back what it changes; send back the zips):
  R7.1  python probe_dsx.py lights                    (about 1 min; a dialog in DSX-BSW stops it)
  R7.2  python probe_dsx.py curve exposure            (about 1 min)
  R7.3  python probe_dsx.py curve zoom                (2-3 min; the zoom moves through 0-15 and back)
  R7.4  python probe_dsx.py autosave C:\\Users\\<user>\\dsx_images probe --no-transfer --no-saveas
        python probe_dsx.py action snap               (the file name; no analysis software, no Save As)
  R7.5  python probe_dsx.py stop snap
        python probe_dsx.py stop af                   (Z moves: autofocus)
Round 8 (phase 3), DSX-BSW in its normal mode, live on, something flat under the objective:
  R8.1  python probe_dsx.py jog 100                   (XY: 100 um right and back, up and back)
  R8.2  python probe_dsx.py jog 1000 --dirs right     (one larger move: timing)
  R8.5  python probe_dsx.py jog 100 --dirs right --method legacy   (2026-12-09: Invoke did not move the stage;
                                                                    a click by hand did)
  R8.6  python probe_dsx.py jog 100 --dirs right --method mouse    (a real click; the pointer moves by itself)
  R8.3  python probe_dsx.py watch --round 8           (3D acquisition and stitching, by hand, guided)
  R8.4  python probe_dsx.py dsxfile <the 3D file R8.3 saved>
Round 9 (Z for a focus stack; planning.md section 11), DSX-BSW in its normal mode, live on, something with
texture in focus (a coin's edge), x2.5, then Z raised a few hundred um above focus by hand (the knob) so that every
first press goes AWAY from the sample with room to spare:
  R9.1  python probe_dsx.py zcontrols                (read only)
  R9.2  python probe_dsx.py watch --round 9          (by hand, guided: the knob, the buttons, a Z box, 3D slices)
  R9.3  python probe_dsx.py zstep --steps far_fine --repeat 3                  (Invoke)
  R9.4  python probe_dsx.py zstep --steps far_fine --repeat 3 --method legacy  (if R9.3 did not move Z)
  R9.5  python probe_dsx.py zstep --steps far_fine --repeat 3 --method mouse   (if neither did; needs the
                                                                                buttons on screen)
  R9.6  python probe_dsx.py zstep --steps far_coarse --repeat 2 --method <the one that worked>
Earlier rounds: session (also over SSH), read, discover --reveal, watch (guided), action live|snap|af|zfar_coarse,
set brightness|zoom|exposure, autosave.
"""

import argparse
import collections
import csv
import ctypes
import datetime as dt
import json
import os
import platform
import queue
import re
import struct
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from pathlib import Path

VERSION = "2026.12.17.2"
PROC_NAME = "DSX-BSW-APP.exe"
IS_WIN = sys.platform == "win32"

# The only controls this probe will ever press (action command). Nothing else is invoked.
ACTIONS = {
    "snap": {"aid": "btnAcquisitionSnapStart", "what": "2D Acquisition: takes one image "
             "(Auto Save writes a file)", "seconds": 90, "until_file": True},
    "af": {"aid": "btnFocusMenuAF", "what": "Autofocus: MOVES THE FOCUS (Z) AXIS", "seconds": 60},
    "live": {"child_aid": "btnMenuLive", "what": "Live: the LIVE button of the menu bar "
             "(starts or stops the live view)", "seconds": 15},
    "zfar": {"aid": "btnFarSampleDetailMove", "what": "Z: one fine step with the button "
             "'away from the sample' (btnFarSampleDetailMove): MOVES Z", "seconds": 15},
    "zfar_coarse": {"aid": "btnFarSampleRoughMove", "what": "Z: one COARSE step with the button "
                    "'away from the sample' (btnFarSampleRoughMove): MOVES Z", "seconds": 20},
}

# The only sliders `set` will move, and how to find their labels and AUTO toggles.
SETTABLE = {
    "brightness": {"slider": "sldBrightness", "label": "lblBrightnessValue",
                   "what": "sets the light's brightness slider"},
    "zoom": {"slider": "sldOverall", "label": "lblOverallValue",
             "what": "sets the zoom slider: MOVES THE ZOOM"},
    "exposure": {"slider": "sldExposure", "label": "lblExposureValue", "auto": "tglbAutoExposure",
                 "what": "turns AUTO exposure off and sets the exposure slider"},
}

TOGGLE = ["off", "on", "indeterminate"]
EXPAND = ["collapsed", "expanded", "partial", "leaf"]
WINSTATE = ["normal", "maximized", "minimized"]
# What a watch compares between two snapshots.
STATE_KEYS = ("name", "enabled", "offscreen", "value", "range", "toggle", "expand",
              "selected", "window")
# The guided watch: one thing at a time, so every change in the log belongs to one step.
CHECKLIST = [
    "Zoom: up a few steps, then back down",
    "Z: up, then down, with the buttons in the DSX-BSW window",
    "Z: up, then down, with the knob on the instrument",
    "Autofocus: press AF in the DSX-BSW window, wait until it ends",
    "XY: one jog with an arrow in the DSX-BSW window",
    "XY: a short move with the joystick",
    "Observation method: BF -> DF, then back to BF",
    "Brightness: change it, then put it back",
    "Exposure: AUTO off, change the exposure, then AUTO back on",
    "Live: off, then on again",
    "One 2D capture (wait until the image is saved)",
    "Condition menu: open it, then close it",
]
# Round 8 (phase 3): 3D acquisition and stitching, done by hand while the probe records every change.
CHECKLIST_R8 = [
    "3D: select 3D in the Acquisition panel (do not start anything)",
    "3D: open its 3D Settings; choose the Start/End tab. Focus a little ABOVE the sample's focus (about 50 um up) "
    "and press End; focus a little BELOW (about 50 um down) and press Start; Range must not be 0 and Steps at least 2 "
    "(with Start = End DSX-BSW says 'Please set the step count range between 2 and 1000.': press OK and set them "
    "again; that message is logged too). Leave the pitch as it is",
    "3D: press 3D Acquisition and wait until it is saved (note any window that opens)",
    "3D: select 2D again",
    "Stitching: open the Stitching menu (left) and look at its choices; close it WITHOUT starting",
    "Motorized stitching: if a settings panel can be opened (area, overlap), open it, look, close it WITHOUT "
    "starting",
]

CHECKLIST_R9 = [
    "Z: note the Z readout. Turn the instrument's focus knob a little AWAY from the sample (up), then back",
    "Z: find DSX-BSW's FINE Z buttons (they were off screen in round 3: a Z or focus pane, a hidden strip, the "
    "live image's edge); press 'away from the sample' once, then 'toward' once",
    "Z: the COARSE Z buttons, from well above the sample: 'away' once, then 'toward' once",
    "Z: the continuous Z buttons (up / down), if there are any: hold each briefly",
    "Z: if DSX-BSW has a box to TYPE a Z position, or a 'move to' for Z, open it and look; do not move with it",
    "Z: while turning the knob, watch a feature near the live image's edge: does the image grow or shrink with Z "
    "(magnification), or shift sideways? Note it",
    "3D: open the 3D settings and look for a way to SAVE EVERY SLICE (all images, each layer, raw data, a check box "
    "in the saving options); open it if present and note its name; start nothing",
    "3D: close the 3D settings, back to 2D",
]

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
           + chunk(b"IDAT", zlib.compress(raw, 3)) + chunk(b"IEND", b""))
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
    u32.PrintWindow.argtypes = [W.HWND, W.HDC, W.UINT]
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


def screenshot(rect, path, hwnd=None):
    """A window by its handle (PrintWindow: right even when other windows cover it), else
    the screen area."""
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
        drawn = bool(hwnd) and bool(u32.PrintWindow(hwnd, mdc, 2))  # PW_RENDERFULLCONTENT
        if not drawn and not g32.BitBlt(mdc, 0, 0, w, h, hdc, l, t, 0x00CC0020 | 0x40000000):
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

def name_of(names, v):
    return names[v] if isinstance(v, int) and 0 <= v < len(names) else v


class UIA:
    """Reads a whole window's tree in one cross-process call (a cache request over the
    subtree), then walks the cached copy locally."""

    def __init__(self):
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        self.U = U
        self.auto = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        self.ctypes = {getattr(U, n): n[4:-13] for n in dir(U)
                       if n.startswith("UIA_") and n.endswith("ControlTypeId")}
        self.patterns = {}
        for n in dir(U):
            m = re.fullmatch(r"UIA_(\w+?)PatternId", n)
            if m:
                avail = getattr(U, "UIA_Is%sPatternAvailablePropertyId" % m.group(1), None)
                if avail is not None:
                    self.patterns[m.group(1)] = (getattr(U, n), avail)
        self.P = {n[4:-10]: getattr(U, n) for n in dir(U)
                  if n.startswith("UIA_") and n.endswith("PropertyId")}
        values = ["ValueValue", "ValueIsReadOnly", "RangeValueValue", "RangeValueMinimum",
                  "RangeValueMaximum", "RangeValueSmallChange", "RangeValueLargeChange",
                  "RangeValueIsReadOnly", "ToggleToggleState", "ExpandCollapseExpandCollapseState",
                  "SelectionItemIsSelected", "WindowIsModal", "WindowWindowVisualState",
                  "LegacyIAccessibleValue", "LegacyIAccessibleState",
                  "LegacyIAccessibleDefaultAction"]
        basic = ["Name", "AutomationId", "ControlType", "IsEnabled", "IsOffscreen"]
        more = ["ClassName", "LocalizedControlType", "FrameworkId", "HelpText", "ItemStatus",
                "AccessKey", "NativeWindowHandle", "BoundingRectangle"]
        light_pats = ["Value", "RangeValue", "Toggle", "ExpandCollapse", "SelectionItem", "Window"]
        self.full_cr = self._cache(basic + more + values +
                                   ["Is%sPatternAvailable" % p for p in self.patterns])
        self.light_cr = self._cache(basic + values[:3] + values[8:13] +
                                    ["Is%sPatternAvailable" % p for p in light_pats])
        self.light_pats = light_pats
        self.last_seconds = 0.0

    def _cache(self, names):
        cr = self.auto.CreateCacheRequest()
        for n in names:
            if n in self.P:
                safe(lambda: cr.AddProperty(self.P[n]))
        cr.TreeScope = self.U.TreeScope_Subtree
        cr.TreeFilter = self.auto.ControlViewCondition
        return cr

    def from_hwnd(self, hwnd):
        return self.auto.ElementFromHandle(hwnd)

    def find_all(self, root, **props):
        cond = None if props else self.auto.CreateTrueCondition()
        for prop, val in props.items():
            c = self.auto.CreatePropertyCondition(getattr(self.U, "UIA_%sPropertyId" % prop), val)
            cond = c if cond is None else self.auto.CreateAndCondition(cond, c)
        arr = root.FindAll(self.U.TreeScope_Descendants, cond)
        return [arr.GetElement(i) for i in range(arr.Length)]

    def pattern(self, el, name, iface=None):
        p = el.GetCurrentPattern(self.patterns[name][0])
        return p.QueryInterface(getattr(self.U, iface or "IUIAutomation%sPattern" % name))

    def fields(self, el, full):
        g = lambda n: prim(safe(lambda: el.GetCachedPropertyValue(self.P[n])))
        ct = g("ControlType")
        r = {"name": g("Name"), "automation_id": g("AutomationId"),
             "type": self.ctypes.get(ct, ct), "enabled": bool(g("IsEnabled")),
             "offscreen": bool(g("IsOffscreen"))}
        if full:
            r.update({"class": g("ClassName"), "localized_type": g("LocalizedControlType"),
                      "framework": g("FrameworkId"), "help": g("HelpText"),
                      "item_status": g("ItemStatus"), "access_key": g("AccessKey"),
                      "hwnd": g("NativeWindowHandle") or None})
            rect = safe(lambda: el.CachedBoundingRectangle)
            if rect is not None and rect.right > rect.left and rect.bottom > rect.top:
                r["rect"] = [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top]
            pats = [p for p in self.patterns if g("Is%sPatternAvailable" % p)]
            r["patterns"] = pats
        else:
            pats = [p for p in self.light_pats if g("Is%sPatternAvailable" % p)]
        if "Value" in pats:
            r["value"] = g("ValueValue")
            if full:
                r["value_readonly"] = bool(g("ValueIsReadOnly"))
        if "RangeValue" in pats:
            r["range"] = ({"value": g("RangeValueValue"), "min": g("RangeValueMinimum"),
                           "max": g("RangeValueMaximum"), "small": g("RangeValueSmallChange"),
                           "large": g("RangeValueLargeChange"),
                           "readonly": bool(g("RangeValueIsReadOnly"))}
                          if full else g("RangeValueValue"))
        if "Toggle" in pats:
            r["toggle"] = name_of(TOGGLE, g("ToggleToggleState"))
        if "ExpandCollapse" in pats:
            r["expand"] = name_of(EXPAND, g("ExpandCollapseExpandCollapseState"))
        if "SelectionItem" in pats:
            r["selected"] = bool(g("SelectionItemIsSelected"))
        if "Window" in pats:
            st = name_of(WINSTATE, g("WindowWindowVisualState"))
            r["window"] = {"modal": bool(g("WindowIsModal")), "state": st} if full else st
        if full and "LegacyIAccessible" in pats:
            lv = {"value": g("LegacyIAccessibleValue"), "state": g("LegacyIAccessibleState"),
                  "default_action": g("LegacyIAccessibleDefaultAction")}
            if lv["value"] or lv["default_action"]:
                r["legacy"] = lv
        return r

    def snapshot(self, roots, full=True):
        """Records and (cached) elements of every window, in tree order."""
        cr = self.full_cr if full else self.light_cr
        recs, elems = [], []
        t0 = time.time()
        for w, root in enumerate(roots):
            try:
                top = root.BuildUpdatedCache(cr)
            except Exception as ex:
                recs.append({"i": len(recs), "parent": -1, "depth": 0, "win": w,
                             "error": str(ex)[:200]})
                elems.append(root)
                continue
            stack = [(top, -1, 0)]
            while stack:
                el, parent, depth = stack.pop()
                i = len(recs)
                r = {"i": i, "parent": parent, "depth": depth, "win": w}
                try:
                    r.update(self.fields(el, full))
                except Exception as ex:
                    r["error"] = str(ex)[:200]
                recs.append(r)
                elems.append(el)
                kids = safe(lambda: el.GetCachedChildren())
                n = safe(lambda: kids.Length, 0) if kids else 0
                for k in range(n - 1, -1, -1):
                    kid = safe(lambda: kids.GetElement(k))
                    if kid:
                        stack.append((kid, i, depth + 1))
        for r in recs:  # where each control sits: its ancestors' ids
            chain, p = [], r["parent"]
            while p >= 0 and len(chain) < 4:
                q = recs[p]
                chain.append(q.get("automation_id") or q.get("type") or "?")
                p = q["parent"]
            r["parent_id"] = chain[0] if chain else None
            r["path"] = "/".join(chain)
        if full:  # selected items of combo boxes, lists, tabs: a few pattern calls
            for r, el in zip(recs, elems):
                if "Selection" in r.get("patterns", []):
                    try:
                        arr = self.pattern(el, "Selection").GetCurrentSelection()
                        r["selection"] = [arr.GetElement(i).CurrentName for i in range(arr.Length)]
                    except Exception as ex:
                        r["selection_error"] = str(ex)[:120]
        self.last_seconds = time.time() - t0
        return recs, elems


def key(r):
    """Identity of a control across snapshots (with an occurrence count): window, type,
    id and where it sits, not its name, so a label whose text changes stays the same."""
    return (r.get("win"), r.get("type"), r.get("automation_id") or "", r.get("path") or "")


def index(recs):
    d, occ = {}, collections.Counter()
    for r in recs:
        k = key(r)
        occ[k] += 1
        d[k + (occ[k],)] = r
    return d


def label(r):
    return "%s %s '%s' <%s" % (r.get("type"), r.get("automation_id") or "-",
                               (r.get("name") or "").replace("\n", " ")[:40],
                               (r.get("path") or "")[:60])


def state_text(r):
    parts = []
    for k in ("value", "range", "toggle", "expand", "selected", "selection", "window", "legacy"):
        if k in r:
            parts.append("%s=%s" % (k, json.dumps(r[k], ensure_ascii=False)))
    return " ".join(parts)


def stateful(r):
    if any(k in r for k in ("value", "range", "toggle", "expand", "selected", "selection")):
        return True
    return r.get("type") in ("Text", "Edit") and bool(re.search(r"\d", r.get("name") or ""))


def write_tree(out, tag, recs):
    write_json(out / ("tree_%s.json" % tag), recs)
    cols = ["i", "parent", "depth", "win", "type", "automation_id", "name", "path", "class",
            "enabled", "offscreen", "rect", "patterns", "state"]
    with open(out / ("controls_%s.csv" % tag), "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f)
        wr.writerow(cols)
        for r in recs:
            wr.writerow([r.get("i"), r.get("parent"), r.get("depth"), r.get("win"),
                         r.get("type"), r.get("automation_id"), r.get("name"), r.get("path"),
                         r.get("class"), r.get("enabled"), r.get("offscreen"), r.get("rect"),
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
    lines.append("Readable state (values, ranges, toggles, selections, labels with digits):")
    seen = set()
    for r in recs:
        if stateful(r) and not r.get("type") in ("Thumb",) and \
                r.get("automation_id") not in ("DecreaseLarge", "IncreaseLarge", "DecreaseSmall",
                                               "IncreaseSmall", "VerticalScrollBar",
                                               "HorizontalScrollBar"):
            s = "#%-5d %-70s %s%s %s" % (r["i"], label(r)[:70],
                                       "" if r.get("enabled") else "[disabled]",
                                       "[offscreen]" if r.get("offscreen") else "",
                                       state_text(r)[:160])
            k = (r.get("automation_id"), r.get("name"), r.get("path"))
            if k not in seen:  # WPF repeats each label as a child Text
                seen.add(k)
                lines.append("  " + s)
    lines.append("")
    lines.append("Settable (Value or RangeValue not read-only):")
    for r in recs:
        if ("value" in r and not r.get("value_readonly")) or \
                (isinstance(r.get("range"), dict) and not r["range"].get("readonly")):
            lines.append("  #%-5d %s" % (r["i"], label(r)))
    lines.append("")
    lines.append("Pressable (Invoke / Toggle), on screen and enabled:")
    for r in recs:
        if r.get("enabled") and not r.get("offscreen") and \
                ({"Invoke", "Toggle"} & set(r.get("patterns", []))):
            lines.append("  #%-5d %s" % (r["i"], label(r)))
    dup = collections.Counter(r.get("automation_id") for r in recs if r.get("automation_id"))
    lines.append("")
    lines.append("Repeated automation ids: " + ", ".join("%s x%d" % (a, n) for a, n in
                                                         dup.most_common() if n > 1))
    lines.append("")
    lines.append("Whitelisted action controls:")
    for name, spec in ACTIONS.items():
        if spec.get("child_aid"):
            inst = [recs[r["parent"]] for r in recs if r.get("automation_id") == spec["child_aid"]
                    and r["parent"] >= 0 and recs[r["parent"]].get("type") == "Button"]
        else:
            inst = [r for r in recs if r.get("automation_id") == spec["aid"]]
        ok = [r for r in inst if r.get("enabled") and not r.get("offscreen")]
        lines.append("  %-5s %-28s %d instance(s), %d enabled on screen" %
                     (name, spec.get("aid") or "Button of " + spec["child_aid"], len(inst), len(ok)))
    return lines


# ---------------------------------------------------------------- the instrument's state

def _num(s):
    return safe(lambda: float(s.replace(",", "")))


def extract_state(recs):
    """The instrument as DSX-BSW shows it, from the on-screen controls."""
    on = [r for r in recs if not r.get("offscreen") and r.get("enabled") is not None]
    st = {"window": recs[0].get("window") if recs else None}

    def texts(where):
        out = []
        for r in on:
            n = (r.get("name") or "").strip()
            if r.get("type") == "Text" and n and where in (r.get("path") or "") \
                    and (not out or out[-1] != n):
                out.append(n)
        return out
    obj = [n for n in texts("frmLensSetting") if n.startswith("DSX")]
    st["objective"] = obj[0] if obj else None
    sb = texts("frmStatusBar")
    st["status_bar"] = sb
    for k, n in enumerate(sb):
        m = re.match(r"\(X,Y\):\(\s*([-+\d.,]+)\s*,\s*([-+\d.,]+)\s*\)\s*(\S+)", n)
        if m:
            st["stage_xy"] = [_num(m.group(1)), _num(m.group(2))]
            st["stage_xy_unit"] = m.group(3)
        m = re.match(r"View:\s*([\d.,]+)\s*[x\u00d7]\s*([\d.,]+)\s*(\S+)", n)
        if m:
            st["view"] = [_num(m.group(1)), _num(m.group(2))]
            st["view_unit"] = m.group(3)
        m = re.match(r"Zoom:\s*x?([\d.]+)", n)
        if m:
            st["zoom"] = _num(m.group(1))
        m = re.match(r"Rotate:\s*([-\d.]+)", n)
        if m:
            st["rotate_deg"] = _num(m.group(1))
        if re.fullmatch(r"-?[\d.,]+", n) and k + 1 < len(sb) and not re.search(r"\d", sb[k + 1]):
            st["z"] = _num(n)          # a bare number followed by its unit: Z
            st["z_unit"] = sb[k + 1]
    radios, toggles, labels, combos, sliders, busy = {}, {}, {}, {}, {}, []
    for r in on:
        aid = r.get("automation_id") or ""
        if not aid:
            continue
        if r.get("type") == "RadioButton" and r.get("selected"):
            radios[aid] = r.get("name")
        elif "toggle" in r and aid not in ("HeaderSite",):
            toggles[aid] = r["toggle"]
        elif r.get("type") == "Text" and aid.startswith("lbl") and re.search(r"\d", r.get("name") or ""):
            labels[aid] = r.get("name")
        elif r.get("type") == "ComboBox" and r.get("selection"):
            combos[aid] = [s.strip() for s in r["selection"]]
        elif r.get("type") == "Slider" and isinstance(r.get("range"), dict):
            sliders[aid] = r["range"].get("value")
        if aid.endswith("Cancel") and r.get("enabled"):
            busy.append(aid)
    st.update({"selected": radios, "toggles": toggles, "labels": labels,
               "combos": combos, "sliders": sliders, "cancel_buttons_on_screen": busy})
    au = {}
    for r in recs:  # on screen or not: the Auto save panel is usually collapsed
        a = r.get("automation_id") or ""
        if r.get("type") == "CheckBox" and r.get("name") == "Enable auto save":
            au["on"] = r.get("toggle") == "on"
        elif a == "txtAutoSaveFolder":
            au["folder"] = r.get("value")
        elif a == "txtAutoSaveFileName":
            au["name"] = r.get("value")
        elif a == "txtAutoSaveFileCounter":
            au["counter"] = r.get("value")
        elif a == "btnMenuLive" and r["parent"] >= 0 and "toggle" in recs[r["parent"]]:
            st["live"] = recs[r["parent"]]["toggle"] == "on"
    if au:
        st["autosave"] = au
    return st


def state_line(st):
    sel = st.get("selected", {})
    obs = [v for k, v in sel.items() if k.startswith("rbtnMicroscopy")]
    mode = [v for k, v in sel.items() if k in ("rbtnSnap", "rbtnThreeDimensional", "rbtnMovingImage")]
    lab = st.get("labels", {})
    exp = [v for k, v in lab.items() if k.startswith("lblExposureValue")]
    bri = [v for k, v in lab.items() if k.startswith("lblBrightnessValue")]
    auto = [v for k, v in st.get("toggles", {}).items() if k.startswith("tglbAutoExposure")]
    iso = [v[0] for k, v in st.get("combos", {}).items() if k.startswith("cmbSensitivity") and v]
    return ("%s | XY %s %s | Z %s %s | view %s %s | zoom x%s (%s) | %s | bright %s | exp %s AUTO %s "
            "| ISO %s | %s%s" % (
                st.get("objective"), st.get("stage_xy"), st.get("stage_xy_unit", ""),
                st.get("z"), st.get("z_unit", ""), st.get("view"), st.get("view_unit", ""),
                st.get("zoom"), lab.get("lblOverallValue"), "/".join(o.replace(" ", "") for o in obs),
                ",".join(bri), ",".join(exp), ",".join(auto), ",".join(iso), "/".join(mode),
                " | BUSY " + ",".join(st["cancel_buttons_on_screen"])
                if st.get("cancel_buttons_on_screen") else "")
            + " | live %s | autosave %s" % (
                {True: "on", False: "off"}.get(st.get("live"), "?"),
                ("on -> %s\\%s" % ((st.get("autosave") or {}).get("folder"),
                                    (st.get("autosave") or {}).get("name")))
                if (st.get("autosave") or {}).get("on") else "off"))


def flat(d, prefix=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(flat(v, prefix + k + "."))
        else:
            out[prefix + k] = v
    return out


# ---------------------------------------------------------------- commands

CURRENT = []  # the running command's context, so Ctrl+C anywhere still writes the results


class Ctx:
    def __init__(self, args, cmd, need_ui=True):
        CURRENT.append(self)
        self.finished = False
        self.args = args
        self.out = make_out(cmd, args.out)
        self.log_lines = []
        print("probe %s: %s -> %s" % (VERSION, cmd, self.out), flush=True)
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
        if self.ok and any(w["minimized"] for w in self.wins[:1]):
            self.say("WARNING: DSX-BSW is minimized; a minimized window shows almost none of "
                     "its controls. Restore it and run again.")
        self.uia = None
        self.roots = []
        if need_ui and self.ok:
            if self.sess["comtypes"] == "missing":
                self.say("comtypes is missing: pip install comtypes")
                self.ok = False
            else:
                self.uia = UIA()
                self.roots = [self.uia.from_hwnd(w["hwnd"]) for w in self.wins]

    def say(self, s):
        print(s, flush=True)
        self.log_lines.append(s)

    def snap(self, full=True, what="reading DSX-BSW"):
        print("  %s..." % what, end=" ", flush=True)
        recs, elems = self.uia.snapshot(self.roots, full)
        print("%d controls in %.1f s" % (len(recs), self.uia.last_seconds), flush=True)
        return recs, elems

    def refresh_windows(self):
        self.wins, self.all_wins = top_windows([p["pid"] for p in self.procs])
        self.roots = [self.uia.from_hwnd(w["hwnd"]) for w in self.wins]

    def finish(self, extra=()):
        if self.finished:
            return
        self.finished = True
        self.log_lines += list(extra)
        (self.out / "summary.txt").write_text("\n".join(self.log_lines) + "\n", encoding="utf-8")
        print("  writing the zip...", flush=True)
        z = zip_dir(self.out)
        print("\nResults: %s\nZip:     %s" % (self.out, z))


def shoot_windows(c, tag):
    for k, w in enumerate(c.wins):
        if not w["minimized"]:
            screenshot(w["rect"], c.out / ("screen_%s_w%d.png" % (tag, k)))  # screen: PrintWindow
            # draws only DSX-BSW's frame (round 2)


def cmd_session(args):
    c = Ctx(args, "session")
    if c.uia:
        recs, _ = c.snap()
        c.say("UI Automation: %d controls read in %.1f s; main window '%s', framework %s" % (
            len(recs), c.uia.last_seconds, recs[0].get("name"), recs[0].get("framework")))
    c.finish()


def cmd_read(args):
    c = Ctx(args, "read")
    if not c.uia:
        return c.finish()
    reads, prev, lines = [], None, []
    try:
        for k in range(max(1, args.count)):
            t = time.time()
            recs, _ = c.uia.snapshot(c.roots, full=True)
            st = extract_state(recs)
            st["read_s"] = round(time.time() - t, 2)
            st["time"] = now()
            reads.append(st)
            if prev is None:
                c.say("read in %.1f s (%d controls)" % (st["read_s"], len(recs)))
                c.say(state_line(st))
                write_tree(c.out, "read", recs)
            else:
                a, b = flat(prev), flat(st)
                ch = ["%s: %s -> %s" % (x, a.get(x), b.get(x)) for x in sorted(set(a) | set(b))
                      if x not in ("read_s", "time") and a.get(x) != b.get(x)]
                c.say("[%s, %.1f s] %s" % (st["time"][11:], st["read_s"],
                                          "; ".join(ch) if ch else "no change"))
            prev = st
            if k + 1 < args.count:
                time.sleep(max(0.0, args.every - (time.time() - t)))
    except KeyboardInterrupt:
        c.say("stopped with Ctrl+C")
    write_json(c.out / "read.json", reads)
    lines += [""] + json.dumps(reads[0] if reads else {}, indent=1,
                               ensure_ascii=False).splitlines()
    c.finish(lines)


def cmd_discover(args):
    c = Ctx(args, "discover")
    if not c.uia:
        return c.finish()
    print("  screenshots...", flush=True)
    shoot_windows(c, "base")
    recs, elems = c.snap()
    write_tree(c.out, "base", recs)
    for r in recs:
        if r.get("automation_id") == "imgImageLiveCCD" and r.get("rect") and not r.get("offscreen"):
            if screenshot(r["rect"], c.out / "live_ccd.png"):
                c.say("live image region %s saved (live_ccd.png)" % r["rect"])
    st = extract_state(recs)
    write_json(c.out / "state.json", st)
    c.say(state_line(st))
    lines = tree_summary(recs)
    if args.reveal:
        try:
            lines += [""] + reveal(c, recs, elems)
        except KeyboardInterrupt:
            lines += ["", "reveal stopped with Ctrl+C: groups may be left expanded"]
    c.finish([""] + lines)


def confirm(prompt, word, yes):
    if yes:
        return True
    print(prompt)
    try:
        return input("Type %s to continue: " % word).strip() == word
    except EOFError:
        return False


def minimized(recs):
    w = recs[0].get("window") if recs else None
    return (w.get("state") if isinstance(w, dict) else w) == "minimized"


def reveal(c, base_recs, base_elems):
    """Expands every collapsed, enabled group (WPF Expanders: UI panels only), up to three
    rounds as expanding shows more; dumps that state; collapses them again in reverse."""
    lines = ["Reveal (groups expanded, then collapsed again; no tab is selected):"]
    if not confirm("--reveal expands every collapsed group of DSX-BSW (UI panels only; it "
                   "selects no tab and presses nothing), then collapses them again.",
                   "reveal", c.args.yes):
        return lines + ["  skipped"]
    recs, elems = base_recs, base_elems
    done = []
    for rnd in range(3):
        todo = [(e, r) for e, r in zip(elems, recs) if r.get("type") == "Group"
                and r.get("expand") == "collapsed" and r.get("enabled")]
        if not todo:
            break
        print("  round %d: expanding %d groups" % (rnd + 1, len(todo)), flush=True)
        for n, (e, r) in enumerate(todo, 1):
            print("    [%d/%d] %s" % (n, len(todo), label(r)[:90]), flush=True)
            try:
                c.uia.pattern(e, "ExpandCollapse").Expand()
                done.append((e, r))
                time.sleep(0.15)
            except Exception as ex:
                lines.append("  could not expand %s: %s" % (label(r), str(ex)[:80]))
        time.sleep(0.5)
        recs, elems = c.snap(what="reading after round %d" % (rnd + 1))
        if minimized(recs):
            lines.append("  STOPPED: DSX-BSW became minimized")
            break
    shoot_windows(c, "reveal")
    write_tree(c.out, "reveal", recs)
    base = index(base_recs)
    new = [r for k, r in index(recs).items() if k not in base]
    lines.append("  %d groups expanded; %d controls, %d not in the base"
                 % (len(done), len(recs), len(new)))
    seen = set()
    for r in new:
        if stateful(r) and r.get("automation_id") not in (
                "DecreaseLarge", "IncreaseLarge", "DecreaseSmall", "IncreaseSmall",
                "VerticalScrollBar", "HorizontalScrollBar"):
            k = (r.get("automation_id"), r.get("name"), r.get("path"))
            if k not in seen:
                seen.add(k)
                lines.append("    + %-70s %s" % (label(r)[:70], state_text(r)[:150]))
    print("  collapsing %d groups..." % len(done), flush=True)
    for e, r in reversed(done):
        safe(lambda: c.uia.pattern(e, "ExpandCollapse").Collapse())
        time.sleep(0.05)
    time.sleep(0.5)
    after, _ = c.snap(what="checking")
    still = [r for r in after if r.get("type") == "Group" and r.get("expand") == "expanded"
             and key(r) in {key(x) for _, x in done}]
    lines.append("  put back: %d of %d groups collapsed again%s" % (
        len(done) - len(still), len(done),
        "" if not still else "; still expanded: " + ", ".join(label(r) for r in still[:10])))
    return lines


class Watcher:
    """Compares fast snapshots tick by tick; logs every change, summarises bulk ones."""
    BULK = 25

    def __init__(self, c, logf, t0):
        self.c, self.logf, self.t0 = c, logf, t0
        self.counts, self.last = collections.Counter(), {}
        self.ticks, self.changes, self.slowest = 0, 0, 0.0
        self.prev = None
        self.vis = {w["hwnd"] for w in c.wins}
        self.step = 0
        self.by_step = collections.defaultdict(collections.Counter)
        self.step_names = {0: "before the first step"}
        self.opened = []

    def log(self, s, console=True):
        line = "%8.2f s  %s%s" % (time.time() - self.t0,
                                  "[S%d] " % self.step if self.step else "", s)
        self.logf.write(line + "\n")
        self.logf.flush()
        if console:
            print(line, flush=True)

    def baseline(self):
        recs, _ = self.c.uia.snapshot(self.c.roots, full=False)
        self.prev = index(recs)
        return len(recs)

    def tick(self):
        ts = time.time()
        recs, _ = self.c.uia.snapshot(self.c.roots, full=False)
        dur = time.time() - ts
        self.ticks += 1
        self.slowest = max(self.slowest, dur)
        if dur > 3:
            self.log("UI answered slowly: %.1f s for one read (DSX-BSW busy?)" % dur)
        cur = index(recs)
        if self.prev is None:
            self.prev = cur
        if len(cur) < 0.6 * len(self.prev):  # DSX-BSW busy: only part of the tree came back
            self.busy_reads = getattr(self, "busy_reads", 0) + 1
            self.log("incomplete read: %d of %d controls (DSX-BSW busy); read again"
                     % (len(cur), len(self.prev)), console=self.busy_reads <= 3)
            return len(recs), dur
        changed = []
        for k in cur.keys() & self.prev.keys():
            a, b = self.prev[k], cur[k]
            d = [f for f in STATE_KEYS if a.get(f) != b.get(f)]
            if d:
                changed.append((b, "; ".join("%s: %s -> %s" % (
                    f, json.dumps(a.get(f), ensure_ascii=False)[:80],
                    json.dumps(b.get(f), ensure_ascii=False)[:80]) for f in d)))
        appeared = [cur[k] for k in cur.keys() - self.prev.keys()]
        gone = [self.prev[k] for k in self.prev.keys() - cur.keys()]
        changed.sort(key=lambda x: x[0]["i"])
        for n, (r, d) in enumerate(changed):
            self.log("%s  %s" % (label(r), d), console=n < self.BULK)
            self.counts[label(r)] += 1
            self.by_step[self.step][label(r)] += 1
            self.last[label(r)] = d
        if len(changed) > self.BULK:
            print("          ... %d more changes in this read (all in watch.log)"
                  % (len(changed) - self.BULK), flush=True)
        for what, rs in (("APPEARED", appeared), ("GONE", gone)):
            if rs:
                self.by_step[self.step]["%s (%d controls)" % (what, len(rs))] += 1
            for n, r in enumerate(sorted(rs, key=lambda x: x["i"])):
                self.log("%-8s %s %s" % (what, label(r), state_text(r)[:100]),
                         console=n < 10)
            if len(rs) > 10:
                print("          ... %d controls %s in this read (all in watch.log)"
                      % (len(rs), what.lower()), flush=True)
        self.changes += len(changed) + len(appeared) + len(gone)
        self.prev = cur
        vis, _ = top_windows([p["pid"] for p in self.c.procs])
        now_vis = {w["hwnd"]: w for w in vis}
        for h in set(now_vis) - self.vis:
            w = now_vis[h]
            self.log("WINDOW OPENED '%s' class %s rect %s" % (w["title"], w["class"], w["rect"]))
            self.opened.append(w["title"] or w["class"])
        for h in self.vis - set(now_vis):
            self.log("WINDOW CLOSED hwnd %s" % h)
        if set(now_vis) != self.vis:
            self.vis = set(now_vis)
            self.c.refresh_windows()
            self.prev = None
        return len(recs), dur

    def summary(self):
        lines = ["%d reads, slowest %.1f s, %d changes" % (self.ticks, self.slowest, self.changes)]
        if len(self.step_names) > 1:
            lines += ["", "By step (controls that changed during each step):"]
            for k in sorted(self.step_names):
                lines.append("  S%d %s" % (k, self.step_names[k]))
                for lab, n in self.by_step[k].most_common(40):
                    lines.append("      %4d  %s" % (n, lab[:110]))
                if not self.by_step[k]:
                    lines.append("      (nothing changed)")
        lines += ["", "Controls that changed (count, last change):"]
        for lab, n in self.counts.most_common():
            lines.append("  %4d  %-90s %s" % (n, lab[:90], self.last[lab][:200]))
        return lines


def run_watch(c, w, seconds, every, stop=None, beat=10.0):
    end = time.time() + seconds
    last_beat = time.time()
    while time.time() < end:
        ts = time.time()
        n, dur = w.tick()
        if stop and stop(w):
            break
        if time.time() - last_beat >= beat:
            print("  [%4.0f s] %d reads, %d changes, %d controls, %.2f s per read, %.0f s left%s"
                  % (time.time() - w.t0, w.ticks, w.changes, n, dur, max(0, end - time.time()),
                     ("\n  NOW: step %d of %d: %s  (Enter when done, s+Enter to skip)"
                      % (w.step, len(CHECKLIST), CHECKLIST[w.step - 1])
                      if getattr(w, "guided", False) and 0 < w.step <= len(CHECKLIST) else "")),
                  flush=True)
            last_beat = time.time()
        time.sleep(max(0.0, every - (time.time() - ts)))


def cmd_watch(args):
    global CHECKLIST
    rnd = getattr(args, "round", None)
    if rnd == 8:
        CHECKLIST = CHECKLIST_R8
    elif rnd == 9:
        CHECKLIST = CHECKLIST_R9
    c = Ctx(args, "watch_r%d" % rnd if rnd in (8, 9) else "watch")
    if not c.uia:
        return c.finish()
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        w = Watcher(c, logf, time.time())
        n = w.baseline()
        if args.free:
            c.say("Watching %d controls for %g s (one read takes %.1f s). Ctrl+C ends early; "
                  "note the time of each thing you do." % (n, args.seconds, c.uia.last_seconds))
            try:
                run_watch(c, w, args.seconds, args.every)
            except KeyboardInterrupt:
                c.say("stopped with Ctrl+C")
            return c.finish([""] + w.summary())
        c.say("Guided watch: %d steps, one at a time; %d controls, one read takes %.1f s.\n"
              "Do each step in DSX-BSW (or at the instrument), then come back here and press "
              "Enter.\nType s and Enter to skip a step you cannot do; Ctrl+C ends early. "
              "Changes print as they happen." % (len(CHECKLIST), n, c.uia.last_seconds))
        w.guided = True
        answers = queue.Queue()

        def prompts():  # input() in its own thread; UI Automation stays in this one
            for k, text in enumerate(CHECKLIST, 1):
                answers.put(("start", k))
                print("\n>>> Step %d of %d: %s\n    Enter when done, s+Enter to skip: "
                      % (k, len(CHECKLIST), text), end="", flush=True)
                try:
                    a = input().strip().lower()
                except EOFError:
                    a = "s"
                answers.put(("skip" if a.startswith("s") else "done", k))
            answers.put(("end", 0))
        threading.Thread(target=prompts, daemon=True).start()
        state = {"end": None}

        def stop(wt):
            while not answers.empty():
                what, k = answers.get()
                if what == "start":
                    wt.step = k
                    wt.step_names[k] = CHECKLIST[k - 1]
                    wt.log("=== STEP %d START: %s" % (k, CHECKLIST[k - 1]), console=False)
                elif what in ("done", "skip"):
                    wt.log("=== STEP %d %s" % (k, "DONE" if what == "done" else "SKIPPED"),
                           console=False)
                    if what == "skip":
                        wt.step_names[k] += " (skipped)"
                else:
                    state["end"] = time.time() + 3  # a last few reads after the last step
            return state["end"] is not None and time.time() > state["end"]
        try:
            run_watch(c, w, args.seconds, args.every, stop=stop, beat=15.0)
        except KeyboardInterrupt:
            c.say("stopped with Ctrl+C")
        c.say("Steps done: %d of %d" % (sum(1 for k in w.step_names if k and "(skipped)"
                                             not in w.step_names[k]), len(CHECKLIST)))
    c.finish([""] + w.summary())


def cmd_action(args):
    spec = ACTIONS[args.name]
    c = Ctx(args, "action_" + args.name)
    if not c.uia:
        return c.finish()
    recs, elems = c.snap()
    write_tree(c.out, "before", recs)
    st = extract_state(recs)
    c.say("before: " + state_line(st))
    if spec.get("child_aid"):  # the button that holds the Text with this id
        inst = [(elems[r["parent"]], recs[r["parent"]]) for r in recs
                if r.get("automation_id") == spec["child_aid"] and r["parent"] >= 0
                and recs[r["parent"]].get("type") == "Button"]
    else:
        inst = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == spec["aid"]]
    ok = [(e, r) for e, r in inst if r.get("enabled") and not r.get("offscreen")
          and {"Invoke", "Toggle"} & set(r.get("patterns", []))]
    for _, r in inst:
        c.say("  instance %s enabled %s offscreen %s rect %s" % (
            label(r), r.get("enabled"), r.get("offscreen"), r.get("rect")))
    if len(ok) != 1:
        c.say("REFUSED: %d enabled on-screen instance(s) of %s; exactly one is needed."
              % (len(ok), spec.get("aid") or "the Button of " + spec["child_aid"]))
        return c.finish()
    save_dir = Path(args.save_dir) if args.save_dir else None
    autosave = st.get("autosave") or {}
    if not save_dir and spec.get("until_file") and autosave.get("on") and autosave.get("folder"):
        save_dir = Path(autosave["folder"])
        c.say("Auto save is on: %s, file name %s, counter %s" % (
            autosave["folder"], autosave.get("name"), autosave.get("counter")))
    elif spec.get("until_file") and not save_dir:
        c.say("Auto save is off and no --save-dir: the image stays in DSX-BSW (not saved); the "
              "probe stops when the capture's Cancel button goes away.")
    before = {}
    if save_dir:
        if not save_dir.is_dir():
            c.say("REFUSED: --save-dir %s is not a folder" % save_dir)
            return c.finish()
        before = {p: p.stat().st_mtime for p in save_dir.rglob("*") if p.is_file()}
        c.say("watching %s for new files (%d files now)" % (save_dir, len(before)))
    if not confirm("About to press %s (%s): %s." % (args.name, spec.get("aid") or
                                                   "the Button of " + spec["child_aid"], spec["what"]),
                   args.name, args.yes):
        c.say("not confirmed: nothing pressed")
        return c.finish()
    shoot_windows(c, "before")
    seconds = args.seconds or spec["seconds"]
    files, stable = {}, {}
    lines = []
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        w = Watcher(c, logf, 0)
        w.baseline()  # before the press, so every change after it is seen
        target, trec = ok[0]
        how = "Invoke" if "Invoke" in trec.get("patterns", []) else "Toggle"
        w.t0 = time.time()
        if how == "Invoke":
            c.uia.pattern(target, "Invoke").Invoke()
        else:
            c.uia.pattern(target, "Toggle").Toggle()
        c.say("pressed (%s) at %s, returned after %.2f s; watching up to %.0f s%s" % (
            how, now(), time.time() - w.t0, seconds,
            ", until the file is written" if spec.get("until_file") and save_dir else
            ", until the capture ends" if spec.get("until_file") else ""))
        busy = {"seen": None, "gone": None}

        def stop(wt):
            if not save_dir:
                if not spec.get("until_file"):
                    return False
                on = light_rec(wt, "btnAcquisitionSnapCancel") is not None
                if on and busy["seen"] is None:
                    busy["seen"] = time.time()
                    wt.log("capture running (Cancel on screen)")
                if busy["seen"] and not on and busy["gone"] is None:
                    busy["gone"] = time.time()
                    wt.log("capture ended (Cancel gone) %.1f s after the press" % (busy["gone"] - wt.t0))
                return bool(busy["gone"] and time.time() - busy["gone"] > 5)
            for p in save_dir.rglob("*"):
                if not p.is_file():
                    continue
                sz = safe(lambda: p.stat().st_size)
                mt = safe(lambda: p.stat().st_mtime)
                if before.get(p) == mt:
                    continue
                if files.get(p) != sz:
                    wt.log("FILE %s %s bytes" % (p, sz))
                    files[p] = sz
                    stable[p] = time.time()
            done = [p for p in files if time.time() - stable[p] > 3]
            return bool(spec.get("until_file") and done and len(done) == len(files))
        try:
            run_watch(c, w, seconds, args.every, stop=stop, beat=5.0)
        except KeyboardInterrupt:
            c.say("stopped with Ctrl+C")
        if files:
            c.say("file(s) written: %s; last write %.1f s after the press" % (
                ", ".join(p.name for p in files), max(stable.values()) - w.t0))
    shoot_windows(c, "after")
    recs2, _ = c.snap(what="reading after")
    write_tree(c.out, "after", recs2)
    c.say("after:  " + state_line(extract_state(recs2)))
    lines += [""] + w.summary()
    for p in files:
        if p.suffix.lower() in (".dsx", ".tif", ".tiff") and p.exists():
            info = safe(lambda: inspect_dsx(p, c.out))
            if info:
                write_json(c.out / ("file_%s.json" % p.stem), info)
                lines += [""] + dsx_summary(info)
    c.finish(lines)


def light_rec(w, aid):
    """The latest light record of the on-screen control with this id."""
    for r in (w.prev or {}).values():
        if r.get("automation_id") == aid and not r.get("offscreen"):
            return r
    return None


def wait_until(c, w, cond, seconds, every):
    hit = {"ok": False}

    def stop(wt):
        if cond(wt):
            hit["ok"] = True
            return True
        return False
    t = time.time()
    run_watch(c, w, seconds, every, stop=stop, beat=5.0)
    return hit["ok"], time.time() - t


def cmd_set(args):
    spec = SETTABLE[args.name]
    c = Ctx(args, "set_" + args.name)
    if not c.uia:
        return c.finish()
    recs, elems = c.snap()
    write_tree(c.out, "before", recs)
    st0 = extract_state(recs)
    c.say("before: " + state_line(st0))
    sl = [(e, r) for e, r in zip(elems, recs) if r.get("type") == "Slider" and not r.get("offscreen")
          and (r.get("automation_id") or "").startswith(spec["slider"])]
    for _, r in sl:
        c.say("  slider %s enabled %s range %s" % (label(r), r.get("enabled"),
                                                    json.dumps(r.get("range"))))
    if len(sl) != 1:
        c.say("REFUSED: %d on-screen sliders %s*; exactly one is needed." % (len(sl), spec["slider"]))
        return c.finish()
    se, sr = sl[0]
    aid = sr["automation_id"]
    suffix = aid[len(spec["slider"]):]
    lab_aid = spec["label"] + suffix if suffix else spec["label"]
    rng = sr.get("range") or {}
    orig, lo, hi = rng.get("value"), rng.get("min"), rng.get("max")
    step = rng.get("small") or 1.0
    if None in (orig, lo, hi):
        c.say("REFUSED: the slider reports no range")
        return c.finish()
    auto = None
    if spec.get("auto"):
        au = [(e, r) for e, r in zip(elems, recs) if not r.get("offscreen")
              and r.get("automation_id") == spec["auto"] + suffix and "Toggle" in r.get("patterns", [])]
        if len(au) != 1:
            c.say("REFUSED: %d on-screen %s%s; exactly one is needed." % (len(au), spec["auto"], suffix))
            return c.finish()
        auto = au[0]
    elif rng.get("readonly") or not sr.get("enabled"):
        c.say("REFUSED: the slider is read-only or disabled now")
        return c.finish()
    target = args.value
    if target is None:  # a nearby value: half way down, or a few steps up for the zoom
        if args.name == "zoom":
            target = orig + 2 * step if orig + 2 * step <= hi else orig - 2 * step
        else:
            target = round((orig + lo) / 2 / step) * step if orig - lo > 2 * step else orig + 2 * step
    if not lo <= target <= hi:
        c.say("REFUSED: %s is outside %s..%s" % (target, lo, hi))
        return c.finish()
    auto_was = auto[1].get("toggle") if auto else None
    if not confirm("About to %s: %s from %s to %s (range %s..%s)%s%s." % (
            spec["what"], aid, orig, target, lo, hi,
            "" if args.keep else ", then back to %s" % orig,
            "; AUTO exposure is %s and is turned off first%s" % (
                auto_was, "" if args.keep else ", then on again") if auto_was == "on" else ""),
            "set", args.yes):
        c.say("not confirmed: nothing changed")
        return c.finish()
    shoot_windows(c, "before")
    close = lambda v, t: v is not None and abs(float(v) - float(t)) <= step / 2
    res = {"slider": aid, "label": lab_aid, "from": orig, "to": target, "auto_was": auto_was}
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        w = Watcher(c, logf, time.time())
        w.baseline()
        lab0 = (light_rec(w, lab_aid) or {}).get("name")
        try:
            if auto_was == "on":
                c.uia.pattern(auto[0], "Toggle").Toggle()
                w.log("AUTO exposure toggled")
                ok, dt_ = wait_until(c, w, lambda wt: (light_rec(wt, aid) or {}).get("enabled") and
                                     (light_rec(wt, auto[1]["automation_id"]) or {}).get("toggle") == "off",
                                     args.seconds, args.every)
                c.say("AUTO off: %s after %.1f s" % ("seen" if ok else "NOT seen", dt_))
                res["auto_off_s"] = round(dt_, 1) if ok else None
            t0 = time.time()
            c.uia.pattern(se, "RangeValue").SetValue(float(target))
            w.log("SetValue(%s) on %s" % (target, aid))
            ok, dt_ = wait_until(c, w, lambda wt: close((light_rec(wt, aid) or {}).get("range"), target),
                                 args.seconds, args.every)
            run_watch(c, w, 2.5, args.every, beat=99)  # let the label and the optics settle
            r = light_rec(w, aid) or {}
            res.update({"read_back": r.get("range"), "reached": ok, "seconds": round(dt_, 1),
                        "label_before": lab0, "label_after": (light_rec(w, lab_aid) or {}).get("name")})
            c.say("set %s: %s -> %s; read back %s %s after %.1f s; label %s -> %s" % (
                aid, orig, target, r.get("range"), "(reached)" if ok else "(NOT reached)",
                time.time() - t0, lab0, res["label_after"]))
            recs1, _ = c.snap(what="reading the new state")
            write_tree(c.out, "set", recs1)
            st1 = extract_state(recs1)
            c.say("set:    " + state_line(st1))
            shoot_windows(c, "set")
            if not args.keep:
                c.uia.pattern(se, "RangeValue").SetValue(float(orig))
                w.log("SetValue(%s) on %s (back)" % (orig, aid))
                ok, dt_ = wait_until(c, w, lambda wt: close((light_rec(wt, aid) or {}).get("range"), orig),
                                     args.seconds, args.every)
                res["put_back"] = ok
                c.say("back to %s: %s after %.1f s" % (orig, "reached" if ok else "NOT reached", dt_))
                if auto_was == "on":
                    c.uia.pattern(auto[0], "Toggle").Toggle()
                    w.log("AUTO exposure toggled back")
                    ok, dt_ = wait_until(c, w, lambda wt: (light_rec(wt, auto[1]["automation_id"]) or {})
                                         .get("toggle") == "on", args.seconds, args.every)
                    res["auto_back"] = ok
                    c.say("AUTO on again: %s after %.1f s" % ("seen" if ok else "NOT seen", dt_))
                run_watch(c, w, 2.5, args.every, beat=99)
        except KeyboardInterrupt:
            c.say("stopped with Ctrl+C: check %s in DSX-BSW" % aid)
        except Exception as ex:
            c.say("ERROR: %s" % str(ex)[:200])
            res["error"] = str(ex)[:200]
    recs2, _ = c.snap(what="reading after")
    write_tree(c.out, "after", recs2)
    st2 = extract_state(recs2)
    c.say("after:  " + state_line(st2))
    a, b = flat(st0), flat(st2)
    volatile = ("labels.lblExposureValue", "sliders.sldExposure")  # AUTO exposure moves these
    diff_ = ["%s: %s -> %s" % (k, a.get(k), b.get(k)) for k in sorted(set(a) | set(b))
             if a.get(k) != b.get(k) and not k.startswith(volatile)]
    c.say("compared with before: %s" % ("; ".join(diff_) if diff_ else "the same"))
    res["differences_after"] = diff_
    write_json(c.out / "set.json", res)
    c.finish([""] + w.summary())


DETAIL = "frmPhotographyDetailSettingPage"
METHODS = {"BF": "rbtnMicroscopyBf", "OBQ": "rbtnMicroscopyPbf", "DF": "rbtnMicroscopyDf",
           "MIX": "rbtnMicroscopyMix", "PO": "rbtnMicroscopyPo", "DIC": "rbtnMicroscopyDic"}


def has_aid(recs, aid):
    return any(r.get("automation_id") == aid for r in recs)


def toggle_of(recs, aid):
    for r in recs:
        if r.get("automation_id") == aid and "toggle" in r:
            return r["toggle"]
    return None


def open_settings(c, recs, elems, needs):
    """DSX-BSW builds its acquisition settings lazily: the page when the Acquisition panel's expander first
    opens, each section (Auto save, Image transfer, Save As) when its own expander first opens; they stay built
    until DSX-BSW restarts (rounds 4-6). needs: {section expander id: predicate(recs) -> built}. Opens what is
    missing; returns (recs, elems, opened) for closing again in reverse."""
    opened = []

    def missing(recs):
        return [x for x, ok in needs.items() if not ok(recs)]

    def expand(exp_id, where):
        nonlocal recs, elems
        exp = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == exp_id
               and where in (r.get("path") or "") and r.get("expand") == "collapsed" and r.get("enabled")]
        if len(exp) != 1:
            return False
        c.say("opening %s (DSX-BSW builds its settings when first opened)" % exp_id)
        try:
            c.uia.pattern(exp[0][0], "ExpandCollapse").Expand()
            opened.append((exp[0][0], exp_id))
        except Exception as ex:
            c.say("could not open %s: %s" % (exp_id, str(ex)[:120]))
            return False
        time.sleep(1.0)
        recs, elems = c.snap(what="reading")
        return True
    if missing(recs):
        expand("expPhotographySettingPage", "")
        for _ in range(6):
            if has_aid(recs, DETAIL):
                break
            time.sleep(1.0)
            recs, elems = c.snap(what="waiting for the settings page")
        for sub in missing(recs):
            expand(sub, DETAIL)
            for _ in range(4):
                if needs[sub](recs):
                    break
                time.sleep(1.0)
                recs, elems = c.snap(what="waiting for %s" % sub)
    return recs, elems, opened


def close_settings(c, opened):
    for e, exp_id in reversed(opened):
        if safe(lambda: c.uia.pattern(e, "ExpandCollapse").Collapse(), "failed") != "failed":
            c.say("%s closed again" % exp_id)
        time.sleep(0.3)


def cmd_autosave(args):
    """Turns DSX-BSW's Auto save on (or off with --off) with a folder and file name; with --no-transfer also
    "Do not transfer images" (no analysis software after each capture), with --no-saveas the Save As dialog off."""
    c = Ctx(args, "autosave")
    if not c.uia:
        return c.finish()
    want_on = not args.off
    if want_on and (not args.folder or not Path(args.folder).is_dir()):
        c.say("REFUSED: give an existing folder on this PC: autosave \"C:\\...\\images\" probe")
        return c.finish()
    recs, elems = c.snap()
    write_tree(c.out, "before", recs)
    st0 = extract_state(recs)
    c.say("before: autosave %s" % json.dumps(st0.get("autosave"), ensure_ascii=False))
    autosave_built = lambda rs: has_aid(rs, "txtAutoSaveFolder") and has_aid(rs, "txtAutoSaveFileName") and \
        any(r.get("type") == "CheckBox" and r.get("name") == "Enable auto save" for r in rs)
    needs = {"expAutoSavePage": autosave_built}
    if getattr(args, "no_transfer", False):
        needs["expImageTransfer"] = lambda rs: has_aid(rs, "lblIsTransferToOLS")
    if getattr(args, "no_saveas", False):
        needs["expSaveAsDialog"] = lambda rs: has_aid(rs, "lblSaveAsDialogCheckBox")
    recs, elems, opened = open_settings(c, recs, elems, needs)
    if opened:
        write_tree(c.out, "opened", recs)
    pick = lambda f: [(e, r) for e, r in zip(elems, recs) if f(r)]
    box = pick(lambda r: r.get("type") == "CheckBox" and r.get("name") == "Enable auto save"
               and "Toggle" in r.get("patterns", []))
    folder = pick(lambda r: r.get("automation_id") == "txtAutoSaveFolder" and "Value" in r.get("patterns", []))
    name = pick(lambda r: r.get("automation_id") == "txtAutoSaveFileName" and "Value" in r.get("patterns", []))
    checks = {}  # aid -> wanted state
    if getattr(args, "no_transfer", False):
        checks.update({"lblIsTransferToOLS": "on", "lblIsMakeOLSTop": "on"})
    if getattr(args, "no_saveas", False):
        checks["lblSaveAsDialogCheckBox"] = "off"
    boxes = {aid: pick(lambda r, a=aid: r.get("automation_id") == a and "Toggle" in r.get("patterns", []))
             for aid in checks}
    bad = [aid for aid, b in boxes.items() if len(b) != 1]
    if len(box) != 1 or len(folder) != 1 or len(name) != 1 or bad:
        close_settings(c, opened)
        c.say("REFUSED: found %d 'Enable auto save' boxes, %d folder and %d file name fields%s; exactly one "
              "of each is needed" % (len(box), len(folder), len(name),
                                     "; not found once: " + ", ".join(bad) if bad else ""))
        return c.finish()
    plan_ = ["Auto save %s" % ("on, folder %s, file name %s" % (args.folder, args.name) if want_on else "off")]
    plan_ += ["%s %s (now %s)" % (aid, want, boxes[aid][0][1].get("toggle")) for aid, want in checks.items()]
    if not confirm("About to set in DSX-BSW: " + "; ".join(plan_) + ".", "autosave", args.yes):
        c.say("not confirmed: nothing changed")
        close_settings(c, opened)
        return c.finish()
    res = {"before": st0.get("autosave"), "name_attempts": []}
    try:
        if (box[0][1].get("toggle") == "on") != want_on:
            c.uia.pattern(box[0][0], "Toggle").Toggle()
            c.say("Enable auto save toggled")
            time.sleep(1.0)
        if want_on:
            fe, ne = folder[0][0], name[0][0]
            for attempt in range(10):  # enabled once the box is ticked
                try:
                    c.uia.pattern(fe, "Value").SetValue(str(Path(args.folder)))
                    break
                except Exception:
                    time.sleep(0.5)
            c.say("set txtAutoSaveFolder = %s" % Path(args.folder))
            # round 6: SetValue alone did not hold for the name (the folder did). Try with focus in and out,
            # so a binding that commits on LostFocus sees an edit
            for how in ("SetValue", "focus, SetValue, focus out"):
                try:
                    if how != "SetValue":
                        ne.SetFocus()
                    c.uia.pattern(ne, "Value").SetValue(args.name)
                    if how != "SetValue":
                        time.sleep(0.3)
                        fe.SetFocus()
                except Exception as ex:
                    res["name_attempts"].append({"how": how, "error": str(ex)[:120]})
                    continue
                time.sleep(0.8)
                now_ = safe(lambda: c.uia.pattern(ne, "Value").CurrentValue)
                res["name_attempts"].append({"how": how, "reads": now_})
                c.say("file name, %s: reads %r" % (how, now_))
        for aid, want in checks.items():
            e, r = boxes[aid][0]
            if r.get("toggle") != want:
                if not r.get("enabled"):
                    c.say("%s is disabled: left %s" % (aid, r.get("toggle")))
                    continue
                c.uia.pattern(e, "Toggle").Toggle()
                c.say("%s toggled (wanted %s)" % (aid, want))
                time.sleep(0.5)
    except Exception as ex:
        c.say("ERROR: %s" % str(ex)[:200])
        res["error"] = str(ex)[:200]
    close_settings(c, opened)
    time.sleep(1.0)
    recs2, _ = c.snap(what="reading back (panels closed)")
    write_tree(c.out, "after", recs2)
    au = extract_state(recs2).get("autosave") or {}
    res["after"] = au
    res["checks"] = {aid: {"wanted": want, "reads": toggle_of(recs2, aid)} for aid, want in checks.items()}
    ok = (au.get("on") == want_on and (not want_on or (
        os.path.normcase(str(au.get("folder") or "")) == os.path.normcase(str(Path(args.folder)))
        and au.get("name") == args.name)))
    ok = ok and all(v["reads"] == v["wanted"] for v in res["checks"].values())
    res["ok"] = ok
    c.say("after:  autosave %s; %s -> %s" % (
        json.dumps(au, ensure_ascii=False), json.dumps(res["checks"]), "as asked" if ok else "NOT as asked"))
    write_json(c.out / "autosave.json", res)
    c.finish()


def illumination_view(recs):
    """What the illumination panel shows on screen: sliders, labels with numbers, toggles."""
    out = {"sliders": {}, "labels": {}, "toggles": {}}
    for r in recs:
        if r.get("offscreen") or "frmIlluminationSetting" not in (r.get("path") or "") + (r.get("automation_id") or ""):
            continue
        aid = r.get("automation_id") or ""
        if not aid or aid in ("DecreaseLarge", "IncreaseLarge", "DecreaseSmall", "IncreaseSmall", "HeaderSite"):
            continue
        if r.get("type") == "Slider" and isinstance(r.get("range"), dict):
            out["sliders"][aid] = {k: r["range"].get(k) for k in ("value", "min", "max", "readonly")}
            out["sliders"][aid]["enabled"] = r.get("enabled")
        elif r.get("type") == "Text" and aid.startswith("lbl") and re.search(r"\d", r.get("name") or ""):
            out["labels"][aid] = r.get("name")
        elif "toggle" in r:
            out["toggles"][aid] = r["toggle"]
    return out


def cmd_lights(args):
    """Switches the observation method through each one asked (default BF, DF, MIX, OBQ), reading what the
    illumination panel shows in each, then back to the method it found (P1.2, P1.11)."""
    c = Ctx(args, "lights")
    if not c.uia:
        return c.finish()
    recs, elems = c.snap()
    radios = {m: [r for r in recs if r.get("automation_id") == aid and "frmSpeculum" in (r.get("path") or "")
                  and not r.get("offscreen")] for m, aid in METHODS.items()}
    current = [m for m, rs in radios.items() if rs and rs[0].get("selected")]
    if len(current) != 1:
        c.say("REFUSED: cannot tell the current method (%s)" % current)
        return c.finish()
    current = current[0]
    wanted = [m.upper() for m in (args.methods.split(",") if args.methods else ["BF", "DF", "MIX", "OBQ"])]
    usable = [m for m in wanted if m in radios and radios[m] and radios[m][0].get("enabled")]
    skipped = [m for m in wanted if m not in usable]
    c.say("now %s; will go through %s%s, then back to %s" % (
        current, ", ".join(usable), " (not available: %s)" % ", ".join(skipped) if skipped else "", current))
    if not confirm("About to switch DSX-BSW's observation method through %s and back to %s (the light changes; "
                   "nothing moves)." % (", ".join(usable), current), "lights", args.yes):
        c.say("not confirmed: nothing changed")
        return c.finish()
    results, lines = {}, []
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        w = Watcher(c, logf, time.time())
        w.baseline()
        for m in usable + [current]:
            recs, elems = c.snap(what="finding %s" % m)
            el = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == METHODS[m]
                  and "frmSpeculum" in (r.get("path") or "") and not r.get("offscreen")]
            if len(el) != 1:
                c.say("%s: %d radio buttons on screen; stopped" % (m, len(el)))
                break
            n_open = len(w.opened)
            t0 = time.time()
            try:
                c.uia.pattern(el[0][0], "SelectionItem").Select()
            except Exception as ex:
                c.say("%s: Select failed: %s" % (m, str(ex)[:120]))
                results[m] = {"error": str(ex)[:200]}
                continue
            ok, dt = wait_until(c, w, lambda wt: (light_rec(wt, METHODS[m]) or {}).get("selected"),
                                args.seconds, args.every)
            run_watch(c, w, 2.5, args.every, beat=99)
            if len(w.opened) > n_open:
                c.say("a window opened in DSX-BSW after selecting %s: %s. Stopped: answer it in DSX-BSW" % (
                    m, w.opened[n_open:]))
                results[m] = {"selected": ok, "seconds": round(dt, 1), "window_opened": w.opened[n_open:]}
                break
            recs, elems = c.snap(what="reading %s" % m)
            st = extract_state(recs)
            view = illumination_view(recs)
            results[m] = {"selected": ok, "seconds": round(time.time() - t0, 1), "line": state_line(st),
                          "illumination": view}
            c.say("%s: %s after %.1f s | %s" % (m, "selected" if ok else "NOT selected", dt, state_line(st)))
            lines.append("%s: labels %s; sliders %s" % (
                m, json.dumps(view["labels"], ensure_ascii=False),
                json.dumps({k: v["value"] for k, v in view["sliders"].items() if v.get("enabled")})))
    write_json(c.out / "lights.json", results)
    c.finish([""] + lines + [""] + w.summary())


def num(s):
    m = re.search(r"-?\d+(?:\.\d+)?", s or "")
    return float(m.group()) if m else None


def cmd_curve(args):
    """Steps the exposure slider (AUTO off) or the zoom slider through positions, reading what each gives, then
    puts it back (P1.12, P1.7)."""
    c = Ctx(args, "curve_" + args.what)
    if not c.uia:
        return c.finish()
    recs, elems = c.snap()
    write_tree(c.out, "before", recs)
    st0 = extract_state(recs)
    c.say("before: " + state_line(st0))
    prefix = "sldExposure" if args.what == "exposure" else "sldOverall"
    sl = [(e, r) for e, r in zip(elems, recs) if r.get("type") == "Slider" and not r.get("offscreen")
          and (r.get("automation_id") or "").startswith(prefix)]
    if len(sl) != 1:
        c.say("REFUSED: %d on-screen sliders %s*" % (len(sl), prefix))
        return c.finish()
    se, sr = sl[0]
    aid = sr["automation_id"]
    suffix = aid[len("sldExposure"):] if args.what == "exposure" else ""
    rng = sr.get("range") or {}
    orig, lo, hi = rng.get("value"), rng.get("min"), rng.get("max")
    auto = None
    if args.what == "exposure":
        au = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == "tglbAutoExposure" + suffix
              and not r.get("offscreen")]
        if len(au) != 1:
            c.say("REFUSED: the AUTO exposure toggle not found once")
            return c.finish()
        auto = au[0]
        positions = [float(p) for p in (args.positions.split(",") if args.positions else
                                        "0,25,50,75,100,150,200,250,300".split(","))]
        label_aid = "lblExposureValue" + suffix
    else:
        positions = [float(p) for p in (args.positions.split(",") if args.positions else
                                        [str(i) for i in range(int(lo), int(hi) + 1)])]
        label_aid = "lblOverallValue"
    positions = [p for p in positions if lo <= p <= hi]
    auto_was = auto[1].get("toggle") if auto else None
    if not confirm("About to step %s through %s and put it back to %s%s." % (
            aid, ", ".join("%g" % p for p in positions), orig,
            " (AUTO exposure off first, on again at the end)" if auto_was == "on" else "")
            + (" THE ZOOM MOVES." if args.what == "zoom" else ""), "curve", args.yes):
        c.say("not confirmed: nothing changed")
        return c.finish()
    table = []
    close = lambda v, t: v is not None and abs(float(v) - float(t)) <= 0.5
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        w = Watcher(c, logf, time.time())
        w.baseline()
        try:
            if auto_was == "on":
                c.uia.pattern(auto[0], "Toggle").Toggle()
                ok, _ = wait_until(c, w, lambda wt: (light_rec(wt, aid) or {}).get("enabled"), args.seconds,
                                   args.every)
                c.say("AUTO off: %s" % ("seen" if ok else "NOT seen"))
            for k, p in enumerate(positions, 1):
                t0 = time.time()
                c.uia.pattern(se, "RangeValue").SetValue(p)
                ok, dt = wait_until(c, w, lambda wt: close((light_rec(wt, aid) or {}).get("range"), p),
                                    args.seconds, args.every)
                run_watch(c, w, 2.5 if args.what == "zoom" else 1.5, args.every, beat=99)
                st = extract_state(list(w.prev.values()))
                lab = (light_rec(w, label_aid) or {}).get("name")
                row = {"position": p, "reached": ok, "seconds": round(time.time() - t0, 1), "label": lab}
                if args.what == "exposure":
                    row["ms"] = num(lab)
                else:
                    row.update({"zoom": st.get("zoom"), "view_um": (st.get("view") or [None])[0]})
                    if row["view_um"]:
                        row["pixel_um"] = round(row["view_um"] / 1160, 4)
                table.append(row)
                c.say("[%d/%d] %s" % (k, len(positions), json.dumps(row, ensure_ascii=False)))
        except KeyboardInterrupt:
            c.say("stopped with Ctrl+C: putting it back")
        except Exception as ex:
            c.say("ERROR: %s: putting it back" % str(ex)[:200])
        finally:
            safe(lambda: c.uia.pattern(se, "RangeValue").SetValue(float(orig)))
            ok, _ = wait_until(c, w, lambda wt: close((light_rec(wt, aid) or {}).get("range"), orig), args.seconds,
                               args.every)
            c.say("back to %s: %s" % (orig, "reached" if ok else "NOT reached"))
            if auto_was == "on":
                safe(lambda: c.uia.pattern(auto[0], "Toggle").Toggle())
                ok, _ = wait_until(c, w, lambda wt: (light_rec(wt, auto[1]["automation_id"]) or {})
                                   .get("toggle") == "on", args.seconds, args.every)
                c.say("AUTO on again: %s" % ("seen" if ok else "NOT seen"))
    lines = []
    if args.what == "exposure":
        pts = [(r["position"], r["ms"]) for r in table if r.get("ms")]
        if len(pts) >= 3:
            import math
            xs, ys = [p for p, _ in pts], [math.log(m) for _, m in pts]
            n = len(xs)
            mx, my = sum(xs) / n, sum(ys) / n
            b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
            a = my - b * mx
            worst = max(abs(math.exp(a + b * x) / m - 1) for x, m in pts)
            fit = {"ms_at_0": round(math.exp(a), 4), "per_position": round(b, 5),
                   "doubles_every": round(math.log(2) / b, 1) if b else None, "worst_error": round(worst, 3)}
            lines.append("fit: ms = %.4f * exp(%.5f * position): doubles every %s positions; worst error %.1f %%"
                         % (fit["ms_at_0"], b, fit["doubles_every"], 100 * worst))
            write_json(c.out / "curve.json", {"table": table, "fit": fit})
        else:
            write_json(c.out / "curve.json", {"table": table})
    else:
        write_json(c.out / "curve.json", {"table": table})
        for r in table:
            lines.append("position %2g: zoom x%s, view %s um, pixel %s um, label %s" % (
                r["position"], r.get("zoom"), r.get("view_um"), r.get("pixel_um"), r.get("label")))
    for line in lines:
        c.say(line)
    recs2, _ = c.snap(what="reading after")
    c.say("after:  " + state_line(extract_state(recs2)))
    c.finish()


JOGS = {"right": "cmdRight", "left": "cmdLeft", "up": "cmdUp", "down": "cmdDown"}
BACK = {"right": "left", "left": "right", "up": "down", "down": "up"}


def _xy(recs):
    return extract_state(recs).get("stage_xy")


def _settled_xy(c, w, xy0, seconds, every, still_s=5.0):
    """Read until the stage has moved from xy0 and reads the same twice (stopped); or until still_s with no move
    at all (the press did nothing); or until `seconds`."""
    last, t0, moved = None, time.time(), False
    while time.time() - t0 < seconds:
        run_watch(c, w, 0.1, every, beat=99)
        xy = extract_state(list(w.prev.values())).get("stage_xy")
        moved = moved or (xy is not None and xy != xy0)
        if moved and xy == last:
            return xy, round(time.time() - t0, 1)
        if not moved and time.time() - t0 > still_s:
            return xy, round(time.time() - t0, 1)
        last = xy
    return last, round(time.time() - t0, 1)


def _set_distance(c, recs, elems, um):
    """The jog distance box: focus in, SetValue, focus out (the Auto save fields needed that)."""
    hit = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == "txbSpecificationDistance"]
    if len(hit) != 1:
        return "the distance box found %d times" % len(hit)
    e, r = hit[0]
    before = r.get("value")
    try:
        safe(lambda: e.SetFocus())
        c.uia.pattern(e, "Value").SetValue(str(um))
        other = [x for x, rr in zip(elems, recs) if rr.get("automation_id") == "sldOverall"]
        if other:
            safe(lambda: other[0].SetFocus())
    except Exception as ex:
        return "could not set it: %s" % str(ex)[:150]
    return "set (it read %r before)" % before


def _press_invoke(c, el, main_hwnd):
    c.uia.pattern(el, "Invoke").Invoke()


def _press_legacy(c, el, main_hwnd):
    c.uia.pattern(el, "LegacyIAccessible").DoDefaultAction()


def _press_mouse(c, el, main_hwnd):
    """A real left click at the button's centre (SendInput: down, 150 ms, up), DSX-BSW brought to the front and
    the cursor first rested on the button so the hidden arrows show; the cursor is put back afterwards. Needs a
    drawn desktop (not a disconnected Remote Desktop)."""
    class PT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    r = el.CurrentBoundingRectangle
    if r.right <= r.left or r.bottom <= r.top:
        raise RuntimeError("the button has no rectangle on screen")
    x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    old = PT()
    u32.GetCursorPos(ctypes.byref(old))
    if main_hwnd:
        u32.SetForegroundWindow(main_hwnd)
    try:
        u32.SetCursorPos(x, y)
        time.sleep(0.6)                       # the arrows show while the cursor is over the image
        u32.mouse_event(0x0002, 0, 0, 0, 0)   # left down
        time.sleep(0.15)
        u32.mouse_event(0x0004, 0, 0, 0, 0)   # left up
        time.sleep(0.2)
    finally:
        u32.SetCursorPos(old.x, old.y)


PRESS = {"invoke": _press_invoke, "legacy": _press_legacy, "mouse": _press_mouse}


# ---- round 9: Z for a focus stack (P1.3; planning.md section 11) ------------------------------------------
# "far" is away from the sample (DSX-BSW's own word: btnFarSample...), "near" toward it. Every zstep presses
# "far" first and then comes back by as many "near" presses, so Z ends where it began and the first move gives
# room. Round 6: btnFarSampleRoughMove (Invoke) did nothing at Z 50500 um (the top of the travel, it seems):
# start lower (the knob), with the sample in focus and then a few hundred um above it.
ZSTEPS = {"far_fine": "btnFarSampleDetailMove", "near_fine": "btnNearSampleDetailMove",
          "far_coarse": "btnFarSampleRoughMove", "near_coarse": "btnNearSampleRoughMove"}
ZBACK = {"far_fine": "near_fine", "far_coarse": "near_coarse"}
ZWORDS = re.compile(r"(^|[^a-z])z($|[^a-z])|zpos|zstart|zend|zrange|zpitch|sample(rough|detail)?move|"
                    r"continuousmove|focus|height|layer|slice|pitch|lowerlimit|upperlimit|allimage|eachimage",
                    re.I)


def cmd_zcontrols(args):
    """Every control whose id or name speaks of Z (and not of zoom): what it is, whether it is on screen, its
    patterns, its value, whether a value can be typed. Read only (P1.3)."""
    c = Ctx(args, "zcontrols")
    if not c.uia:
        return c.finish()
    recs, _ = c.snap()
    write_tree(c.out, "tree", recs)
    c.say("Z now: " + state_line(extract_state(recs)))
    hits = []
    for r in recs:
        text = "%s %s" % (r.get("automation_id") or "", r.get("name") or "")
        if "zoom" in text.lower() or not ZWORDS.search(text):
            continue
        row = {k: r.get(k) for k in ("automation_id", "name", "type", "enabled", "offscreen", "rect", "patterns",
                                     "value", "value_readonly", "range", "toggle", "path")}
        hits.append(row)
        c.say("  %-38s %-28s %-10s %s %s %s%s" % (
            (row["automation_id"] or "-")[:38], (row["name"] or "")[:28], row["type"] or "",
            "on" if not row["offscreen"] else "OFF-screen", "enabled" if row["enabled"] else "disabled",
            " ".join(row["patterns"] or []),
            (" value=%r%s" % (row["value"], " (typed)" if row["value_readonly"] is False else ""))
            if row["value"] is not None else ""))
    typed = [h for h in hits if h["value_readonly"] is False]
    c.say("%d Z controls; %d take a typed value%s" % (len(hits), len(typed), (": " + ", ".join(
        h["automation_id"] or h["name"] or "?" for h in typed)) if typed else ""))
    write_json(c.out / "zcontrols.json", {"z": extract_state(recs).get("z"), "controls": hits})
    c.finish()


def _settled_z(c, w, z0, seconds, every, still_s=5.0):
    """Read until Z has moved from z0 and reads the same twice; or until still_s with no move (the press did
    nothing); or until `seconds`."""
    last, t0, moved = None, time.time(), False
    while time.time() - t0 < seconds:
        run_watch(c, w, 0.1, every, beat=99)
        z = extract_state(list(w.prev.values())).get("z")
        moved = moved or (z is not None and z != z0)
        if moved and z == last:
            return z, round(time.time() - t0, 1)
        if not moved and time.time() - t0 > still_s:
            return z, round(time.time() - t0, 1)
        last = z
    return last, round(time.time() - t0, 1)


def cmd_zstep(args):
    """Each Z button pressed `repeat` times away from the sample, then its opposite as many times back toward it,
    each step measured from the Z readout (size, sign, settling time). Z MOVES (P1.3)."""
    c = Ctx(args, "zstep")
    if not c.uia:
        return c.finish()
    recs, elems = c.snap()
    write_tree(c.out, "before", recs)
    c.say("before: " + state_line(extract_state(recs)))
    steps = [s for s in args.steps.split(",") if s in ZBACK]
    if not steps:
        c.say("REFUSED: --steps takes far_fine and/or far_coarse (each comes back with its near_ twin)")
        return c.finish()
    btn = {}
    for s in steps + [ZBACK[s] for s in steps]:
        inst = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == ZSTEPS[s]]
        for _, r in inst:
            c.say("  %s (%s): enabled %s, offscreen %s, rect %s, patterns %s" % (
                s, ZSTEPS[s], r.get("enabled"), r.get("offscreen"), r.get("rect"), " ".join(r.get("patterns", []))))
        usable = [(e, r) for e, r in inst if r.get("enabled")]
        if args.method == "mouse":
            usable = [(e, r) for e, r in usable if not r.get("offscreen")]
        if len(usable) != 1:
            c.say("REFUSED: %s: %d usable instance(s) for --method %s (exactly one is needed)%s" % (
                ZSTEPS[s], len(usable), args.method,
                "; a mouse click needs it on screen" if args.method == "mouse" else ""))
            return c.finish()
        btn[s] = usable[0]
    if not confirm("About to press %s, %d time(s) each AWAY from the sample, then the same number back TOWARD it "
                   "(%s). Z MOVES. Start with the objective well above the sample (focus, then raise Z a few "
                   "hundred um with the knob).%s" % (
                       ", ".join(ZSTEPS[s] for s in steps), args.repeat, args.method,
                       " The mouse pointer will move by itself: do not touch the mouse." if args.method == "mouse"
                       else ""), "move", args.yes):
        c.say("not confirmed: nothing changed")
        return c.finish()
    main_hwnd = c.wins[0]["hwnd"] if getattr(c, "wins", None) else None
    rows = []
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        w = Watcher(c, logf, time.time())
        w.baseline()
        start = extract_state(list(w.prev.values())).get("z")
        c.say("start Z: %s" % start)
        try:
            for s in steps:
                for press in [s] * args.repeat + [ZBACK[s]] * args.repeat:
                    z0 = extract_state(list(w.prev.values())).get("z")
                    t0 = time.time()
                    try:
                        PRESS[args.method](c, btn[press][0], main_hwnd)
                        err = None
                    except Exception as ex:
                        err = str(ex)[:150]
                    z1, secs = _settled_z(c, w, z0, args.seconds, args.every)
                    dz = round(z1 - z0, 3) if z0 is not None and z1 is not None else None
                    rows.append({"press": press, "button": ZSTEPS[press], "from": z0, "to": z1, "dz_um": dz,
                                 "seconds": round(time.time() - t0, 1), "settle_s": secs, "error": err})
                    c.say("%-11s Z %s -> %s: %s um in %.1f s%s" % (press, z0, z1, dz, rows[-1]["seconds"],
                                                                     (" ERROR " + err) if err else ""))
        except KeyboardInterrupt:
            c.say("stopped with Ctrl+C")
        end = extract_state(list(w.prev.values())).get("z")
        c.say("end Z: %s (start %s)" % (end, start))
    summary = {}
    for press in sorted({r["press"] for r in rows}):
        d = [r["dz_um"] for r in rows if r["press"] == press and r["dz_um"]]
        summary[press] = {"presses": sum(1 for r in rows if r["press"] == press), "moved": len(d),
                          "dz_um": d, "mean_um": round(sum(d) / len(d), 3) if d else None}
        c.say("%-11s moved %d of %d presses; mean step %s um" % (press, len(d), summary[press]["presses"],
                                                                  summary[press]["mean_um"]))
    write_json(c.out / "zstep.json", {"method": args.method, "start": start, "end": end, "steps": rows,
                                      "summary": summary})
    c.finish()


def cmd_jog(args):
    """Jogs the stage once each way with DSX-BSW's arrows (moves XY), measuring each move from the status bar;
    then the opposite way, back to the start (P1.4)."""
    c = Ctx(args, "jog")
    if not c.uia:
        return c.finish()
    recs, elems = c.snap()
    write_tree(c.out, "before", recs)
    c.say("before: " + state_line(extract_state(recs)))
    dirs = [d for d in args.dirs.split(",") if d in JOGS]
    btn = {}
    for d in set(dirs) | {BACK[d] for d in dirs}:
        hit = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == JOGS[d]]
        if len(hit) != 1:
            c.say("REFUSED: %s found %d times" % (JOGS[d], len(hit)))
            return c.finish()
        btn[d] = hit[0]
        c.say("%s: enabled %s, offscreen %s" % (JOGS[d], hit[0][1].get("enabled"), hit[0][1].get("offscreen")))
    if not confirm("About to set the jog distance to %g um and press %s (%s), each followed by the opposite "
                   "arrow. THE STAGE MOVES IN XY by %g um each time and back. Clear the objective's path.%s" % (
                       args.distance, ", ".join(dirs), args.method, args.distance,
                       " The mouse pointer will move by itself: do not touch the mouse." if args.method == "mouse"
                       else ""), "move", args.yes):
        c.say("not confirmed: nothing changed")
        return c.finish()
    c.say("distance box: " + _set_distance(c, recs, elems, args.distance))
    main_hwnd = c.wins[0]["hwnd"] if getattr(c, "wins", None) else None
    c.say("press method: %s" % args.method)
    rows = []
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        w = Watcher(c, logf, time.time())
        w.baseline()
        start = extract_state(list(w.prev.values())).get("stage_xy")
        c.say("start XY: %s" % start)
        try:
            for d in dirs:
                for step in (d, BACK[d]):
                    xy0 = extract_state(list(w.prev.values())).get("stage_xy")
                    t0 = time.time()
                    try:
                        PRESS[args.method](c, btn[step][0], main_hwnd)
                        err = None
                    except Exception as ex:
                        err = str(ex)[:150]
                    xy1, secs = _settled_xy(c, w, xy0, args.seconds, args.every)
                    moved = [round(b - a, 1) for a, b in zip(xy0, xy1)] if xy0 and xy1 else None
                    row = {"press": step, "button": JOGS[step], "from": xy0, "to": xy1, "moved_um": moved,
                           "seconds": round(time.time() - t0, 1), "settle_s": secs, "error": err}
                    rows.append(row)
                    c.say("%-5s %s -> %s: moved %s um in %.1f s%s" % (step, xy0, xy1, moved, row["seconds"],
                                                                       (" ERROR " + err) if err else ""))
        except KeyboardInterrupt:
            c.say("stopped with Ctrl+C")
        end = extract_state(list(w.prev.values())).get("stage_xy")
        c.say("end XY: %s (start %s)" % (end, start))
    write_json(c.out / "jog.json", {"distance_um": args.distance, "start": start, "end": end, "moves": rows})
    c.finish()


def cmd_stop(args):
    """snap: a 2D capture, then its Stop after --after s, timed. af: autofocus, then only lists the controls
    that look like a way to stop it (presses nothing but AF) (P1.5)."""
    c = Ctx(args, "stop_" + args.what)
    if not c.uia:
        return c.finish()
    recs, elems = c.snap()
    st0 = extract_state(recs)
    c.say("before: " + state_line(st0))
    start_aid = "btnAcquisitionSnapStart" if args.what == "snap" else "btnFocusMenuAF"
    st = [(e, r) for e, r in zip(elems, recs) if r.get("automation_id") == start_aid and r.get("enabled")
          and not r.get("offscreen")]
    if len(st) != 1:
        c.say("REFUSED: %d enabled on-screen %s" % (len(st), start_aid))
        return c.finish()
    au = st0.get("autosave") or {}
    folder = Path(au["folder"]) if au.get("on") and au.get("folder") else None
    before_files = set(folder.iterdir()) if folder and folder.is_dir() else set()
    what = ("press 2D Acquisition, then its Stop %g s after the capture starts" % args.after if args.what == "snap"
            else "press Autofocus (MOVES Z) and only list what could stop it")
    if not confirm("About to " + what + ".", "stop", args.yes):
        c.say("not confirmed: nothing pressed")
        return c.finish()
    base_buttons = {(r.get("automation_id"), r.get("name"), r.get("path")) for r in recs
                    if r.get("type") == "Button" and r.get("enabled") and not r.get("offscreen")}
    res = {"what": args.what}
    with open(c.out / "watch.log", "w", encoding="utf-8") as logf:
        w = Watcher(c, logf, time.time())
        w.baseline()
        w.t0 = time.time()
        c.uia.pattern(st[0][0], "Invoke").Invoke()
        c.say("pressed %s" % start_aid)
        if args.what == "snap":
            ok, dt = wait_until(c, w, lambda wt: light_rec(wt, "btnAcquisitionSnapCancel") is not None, 15,
                                args.every)
            res["running_after_s"] = round(dt, 1) if ok else None
            c.say("capture running (Stop on screen): %s after %.1f s" % ("seen" if ok else "NOT seen", dt))
            if ok:
                run_watch(c, w, args.after, args.every, beat=99)
                stops = []
                for root in c.roots:
                    for e in safe(lambda: c.uia.find_all(root, AutomationId="btnAcquisitionSnapCancel"), []):
                        if safe(lambda: e.CurrentIsEnabled) and not safe(lambda: e.CurrentIsOffscreen, True):
                            stops.append(e)
                if len(stops) != 1:
                    c.say("%d Stop buttons on screen: not pressed" % len(stops))
                else:
                    t_stop = time.time()
                    c.uia.pattern(stops[0], "Invoke").Invoke()
                    c.say("Stop pressed %.1f s after the capture started" % (t_stop - w.t0 - dt))
                    ok2, dt2 = wait_until(c, w, lambda wt: light_rec(wt, "btnAcquisitionSnapCancel") is None, 60,
                                          args.every)
                    res.update({"stop_pressed_after_s": round(t_stop - w.t0, 1),
                                "stopped_in_s": round(dt2, 1) if ok2 else None})
                    c.say("capture %s %.1f s after Stop" % ("ended" if ok2 else "NOT ended", dt2))
                    run_watch(c, w, 5, args.every, beat=99)
            if folder:
                new = sorted(set(folder.iterdir()) - before_files)
                res["new_files"] = [p.name for p in new]
                c.say("new files in the Auto save folder: %s" % ([p.name for p in new] or "none"))
        else:
            cands = {}
            end = time.time() + args.seconds
            while time.time() < end:
                w.tick()
                for r in (w.prev or {}).values():
                    k = (r.get("automation_id"), r.get("name"), r.get("path"))
                    if r.get("type") == "Button" and r.get("enabled") and not r.get("offscreen") \
                            and k not in base_buttons and k not in cands:
                        cands[k] = round(time.time() - w.t0, 1)
                        c.say("new on-screen button at %.1f s: %s" % (cands[k], label(r)))
                if light_rec(w, "btnFocusMenuAF") and (light_rec(w, "btnFocusMenuAF") or {}).get("enabled") \
                        and time.time() - w.t0 > 3:
                    break
                time.sleep(args.every)
            res["candidates"] = [{"automation_id": k[0], "name": k[1], "path": k[2], "at_s": v}
                                 for k, v in cands.items()]
            res["af_seconds"] = round(time.time() - w.t0, 1)
    recs2, _ = c.snap(what="reading after")
    c.say("after:  " + state_line(extract_state(recs2)))
    write_json(c.out / "stop.json", res)
    c.finish([""] + w.summary())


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
        p.add_argument("--yes", action="store_true", help="skip the typed confirmation")
        p.add_argument("--every", type=float, default=0.5, help="seconds between reads")
        return p
    common(sub.add_parser("session", help="where this runs; is DSX-BSW reachable"))
    p = common(sub.add_parser("read", help="the instrument's state as the UI shows it"))
    p.add_argument("--count", type=int, default=1, help="how many reads")
    p = common(sub.add_parser("discover", help="every control and value (read only)"))
    p.add_argument("--reveal", action="store_true", help="also expand collapsed groups")
    p = common(sub.add_parser("watch", help="log every change of state, guided step by step "
                                         "(read only)"))
    p.add_argument("--seconds", type=float, default=1800, help="longest watch (default 30 min)")
    p.add_argument("--free", action="store_true", help="no steps: just watch for --seconds")
    p.add_argument("--round", type=int, default=7, help="8: the phase 3 checklist (3D, stitching); 9: Z")
    p = common(sub.add_parser("zcontrols", help="every control that may move or show Z (read only)"))
    p = common(sub.add_parser("zstep", help="press Z buttons away from the sample and back, measuring each step "
                                           "(moves Z)"))
    p.add_argument("--steps", default="far_fine", help="far_fine, far_coarse (each pressed N times, then its "
                                                       "opposite N times: back to the start)")
    p.add_argument("--repeat", type=int, default=3, help="presses each way (default 3)")
    p.add_argument("--seconds", type=float, default=20, help="longest wait for a step to settle")
    p.add_argument("--method", choices=sorted(PRESS), default="invoke",
                   help="invoke (UI Automation), legacy (LegacyIAccessible DoDefaultAction), mouse (a real click; "
                        "the pointer moves; the button must be on screen; needs a drawn desktop)")
    p = common(sub.add_parser("jog", help="jog the stage once each way and back, measuring each move (moves XY)"))
    p.add_argument("distance", type=float, help="um per jog (the distance box)")
    p.add_argument("--dirs", default="right,up", help="right, left, up, down (each followed by its opposite)")
    p.add_argument("--seconds", type=float, default=30, help="longest wait for a move to settle")
    p.add_argument("--method", choices=sorted(PRESS), default="invoke",
                   help="how to press: invoke (UI Automation), legacy (LegacyIAccessible DoDefaultAction), mouse (a "
                        "real click; the pointer moves; needs a drawn desktop)")
    p = common(sub.add_parser("action", help="press one whitelisted control, log what changes"))
    p.add_argument("name", choices=sorted(ACTIONS))
    p.add_argument("--save-dir", help="the Auto Save folder, to see the file appear")
    p.add_argument("--seconds", type=float, default=0, help="longest watch afterwards")
    p = common(sub.add_parser("set", help="set one whitelisted slider, read it back, put it back"))
    p.add_argument("name", choices=sorted(SETTABLE))
    p.add_argument("value", nargs="?", type=float, help="slider value (default: a nearby one)")
    p.add_argument("--keep", action="store_true", help="leave the new value (default: put back)")
    p.add_argument("--seconds", type=float, default=15, help="longest wait for each change")
    p = common(sub.add_parser("autosave", help="turn Auto save on with a folder and file name"))
    p.add_argument("folder", nargs="?", help="an existing folder on this PC")
    p.add_argument("name", nargs="?", default="dsx", help="file name (default dsx)")
    p.add_argument("--off", action="store_true", help="turn Auto save off")
    p.add_argument("--no-transfer", action="store_true", help="also: do not transfer images to the analysis "
                                                              "software, nor bring it to the front")
    p.add_argument("--no-saveas", action="store_true", help="also: the Save As dialog off")
    p = common(sub.add_parser("lights", help="each observation method in turn: what the light panel shows"))
    p.add_argument("--methods", help="comma list (default BF,DF,MIX,OBQ)")
    p.add_argument("--seconds", type=float, default=20, help="longest wait for each switch")
    p = common(sub.add_parser("curve", help="step the exposure or zoom slider, read each, put it back"))
    p.add_argument("what", choices=["exposure", "zoom"])
    p.add_argument("--positions", help="comma list of slider positions")
    p.add_argument("--seconds", type=float, default=15, help="longest wait for each position")
    p = common(sub.add_parser("stop", help="snap: capture then its Stop, timed; af: what could stop autofocus"))
    p.add_argument("what", choices=["snap", "af"])
    p.add_argument("--after", type=float, default=2.0, help="seconds after the capture starts (snap)")
    p.add_argument("--seconds", type=float, default=20, help="longest watch (af)")
    p = sub.add_parser("dsxfile", help="metadata of a saved .dsx file (any OS)")
    p.add_argument("path")
    p.add_argument("--out")
    args = ap.parse_args(argv)
    if args.cmd != "dsxfile" and not IS_WIN:
        sys.exit("%s needs Windows (dsxfile runs anywhere)" % args.cmd)
    try:
        {"session": cmd_session, "read": cmd_read, "discover": cmd_discover, "watch": cmd_watch,
         "action": cmd_action, "set": cmd_set, "autosave": cmd_autosave, "lights": cmd_lights,
         "curve": cmd_curve, "stop": cmd_stop, "jog": cmd_jog, "zcontrols": cmd_zcontrols, "zstep": cmd_zstep,
         "dsxfile": cmd_dsxfile}[args.cmd](args)
    except KeyboardInterrupt:
        if CURRENT and not CURRENT[-1].finished:
            CURRENT[-1].finish(["", "stopped with Ctrl+C"])


if __name__ == "__main__":
    main()
