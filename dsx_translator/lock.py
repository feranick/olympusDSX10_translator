"""lock.py: the instrument lock, one request at a time: labt's InstrumentLock (labt 2026.12.10.6), under the names
dsxt's callers use.

An operating-system lock on <lock.json>.lock, freed by the system when its process ends however it ends (a log-off, a
crash), and lock.json saying who holds it (request, account, since, pid and its start time). Whoever gets the
operating-system lock owns the DSX, so a record a dead process left is never a holder (before 2026.12.10.3 a pid that
Windows gave to another process kept the DSX "busy"). One file in the home folder (sim: the output folder); on a
facility PC in live\\, shared by every account.
"""
from __future__ import annotations

from pathlib import Path

from lab_translator import procs
from lab_translator.lock import InstrumentLock

from . import config, store


def path() -> Path:
    """This account's home (sim: output) folder; with a facility folder its live\\ folder, shared by every account
    (one request at a time, whoever's)."""
    if config.facility_active():
        return config.facility_dir() / "live" / (("sim_" if config.simulated() else "") + "lock.json")
    return store.path("lock.json")


def _lock() -> InstrumentLock:
    return InstrumentLock(path())


def holder() -> dict:
    """The holder's record while it holds the DSX, else {}."""
    return _lock().holder() or {}


def alive(h: dict | None) -> bool:
    """Whether h is a holder (holder() gives only holders since labt's lock: kept for its callers)."""
    return bool(h and h.get("request"))


def pid_alive(pid, started: float | None = None) -> bool:
    return procs.pid_alive(pid, started)


def acquire(request: str) -> tuple[bool, dict]:
    """(True, the record now) or (False, the holder)."""
    busy = _lock().take(request)
    return (True, _lock().record()) if busy is None else (False, busy)


def release(request: str) -> bool:
    return _lock().release(request)
