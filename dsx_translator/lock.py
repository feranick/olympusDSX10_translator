"""lock.py: the instrument lock: one request at a time.

One file in the home folder (sim: the output folder). It names its holder (request, pid, host, account, since) and
is taken over only when the holder's process is gone (white paper 3.2).
"""
from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path

from . import config, store


def path() -> Path:
    """This account's home (sim: output) folder; with a facility folder its live\\ folder, shared by every account
    (one request at a time, whoever's)."""
    if config.facility_active():
        return config.facility_dir() / "live" / (("sim_" if config.simulated() else "") + "lock.json")
    return store.path("lock.json")


def holder() -> dict:
    return store.read_json(path())


def pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259                       # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def alive(h: dict | None) -> bool:
    """The lock's process still runs: the same process, by the start time recorded with its pid (labt's
    procs.record_alive, 2026-12-10): after a log-off Windows gives the pid to another process, which must not hold
    the DSX (the Phenom, 10 Dec: a session ended by a log-off refused the next one). An older lock without it: not a
    process started after the lock was taken."""
    if not h or not h.get("pid"):
        return False
    from lab_translator import procs
    return procs.record_alive(h, "since_at")


def _mine(request: str) -> dict:
    from lab_translator import procs
    from lab_translator.facility import current_user
    return {"request": request, "pid": os.getpid(), "pid_started": procs.started_at(), "host": socket.gethostname(),
            "user": current_user(), "since": time.strftime("%Y-%m-%dT%H:%M:%S"), "since_at": time.time()}


def _create(h: dict) -> bool:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(h))
    return True


def acquire(request: str) -> tuple[bool, dict]:
    """(True, mine) or (False, the live holder)."""
    mine = _mine(request)
    if _create(mine):
        return True, mine
    h = holder()
    if h and h.get("host") == socket.gethostname() and alive(h):
        return False, h
    try:                                   # the holder's process is gone: take it over
        path().unlink()
    except OSError:
        pass
    return (True, {**mine, "took_over_from": h}) if _create(mine) else (False, holder())


def release(request: str) -> bool:
    h = holder()
    if h.get("request") == request and int(h.get("pid") or -1) == os.getpid():
        try:
            path().unlink()
            return True
        except OSError:
            return False
    return False
