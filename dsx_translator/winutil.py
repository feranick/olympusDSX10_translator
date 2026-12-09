"""winutil.py: the Windows side that is not UI Automation: this process's session, DSX-BSW's processes (pid,
session, version, start time), its top-level windows, screen captures. Everything is a no-op off Windows.

From the phase-0 probe (tools/probe_dsx.py).
"""
from __future__ import annotations

import csv
import ctypes
import os
import platform
import struct
import subprocess
import sys
import time

from . import __version__

PROC_NAME = "DSX-BSW-APP.exe"
IS_WIN = sys.platform == "win32"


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
    k32.GetProcessTimes.argtypes = [W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4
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
    info = {"dsxt": __version__, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version,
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


def start_time(pid):
    """A process's start as Unix seconds (None when it cannot be read): DSX-BSW restarting resets its settings."""
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        t = [W.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            return None
        ft = (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
        return round((ft - 116444736000000000) / 1e7, 3)
    finally:
        k32.CloseHandle(h)


def dsx_processes(name=PROC_NAME):
    # CREATE_NO_WINDOW: under pythonw (dsxt session) each run would otherwise flash a console (the heartbeat runs
    # this every few seconds: 2026-12-09)
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq %s" % name],
                         capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    procs = []
    for r in csv.reader(out.splitlines()):
        if len(r) >= 4 and r[0].lower() == name.lower():
            pid = int(r[1])
            p = {"pid": pid, "session_name": r[2], "session": safe(lambda: int(r[3])),
                 "memory": r[4] if len(r) > 4 else None, "exe": safe(lambda: exe_path(pid))}
            if p["exe"]:
                p.update(safe(lambda: file_version(p["exe"]), {}))
            p["start_time"] = safe(lambda: start_time(pid))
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
        from PIL import Image
        Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1).save(path)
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

