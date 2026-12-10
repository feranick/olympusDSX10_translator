"""bridge_client.py: talking to the bridge (bridge.py) through its folder: any process of the same account, in any
session (over SSH too).

A command is a file written atomically; the answer is a file the bridge writes; the heartbeat says whether the
bridge is alive. Alive = a fresh heartbeat, or a busy one still within its verb's allowance. A stale heartbeat is
what *was*: its values are reported as old, never compared with anything as if they were live.
"""
from __future__ import annotations

import os
import socket
import time
from pathlib import Path

from . import PROTOCOL, config, store

FRESH_S = 5.0        # a heartbeat older than this, outside a busy verb's allowance, means the bridge is not running


class BridgeError(RuntimeError):
    """The bridge did not answer (not running, too slow) or refused; the message says what to do."""


def folder() -> Path:
    return config.bridge_dir()


def heartbeat(d: Path | None = None) -> dict:
    hb, ok = store.read_json_checked(Path(d or folder()) / "heartbeat.json")
    if not hb:
        return {"present": False, "readable": ok}
    hb["present"] = True
    hb["age_s"] = round(time.time() - float(hb.get("time") or 0), 1)
    return hb


def alive(hb: dict) -> tuple[bool, str]:
    if not hb.get("present"):
        return False, ("the dsxt bridge has never run with this folder: start it in the desktop session where "
                       "DSX-BSW runs (Start > dsxt > dsxt session at the PC)")
    age = hb.get("age_s", 1e9)
    if hb.get("state") == "stopped":
        return False, f"the dsxt bridge was stopped {age:.0f} s ago: start it again (Start > dsxt > dsxt session at the PC)"
    if age <= FRESH_S:
        return True, "fresh heartbeat"
    if hb.get("state") == "busy" and hb.get("since") and \
            time.time() - float(hb["since"]) <= float(hb.get("allowance_s") or 0) + FRESH_S:
        return True, f"busy with {hb.get('verb')} (within its allowance)"
    return False, (f"the dsxt bridge's heartbeat is {age:.0f} s old: it is not running (or its session is not "
                   "drawn); start it in the desktop session where DSX-BSW runs (Start > dsxt > dsxt session)")


def _seq() -> str:
    return f"{time.time_ns():020d}_{os.getpid()}"


def _answer(res_path: Path, verb: str) -> dict | None:
    if not res_path.exists():
        return None
    res, ok = store.read_json_checked(res_path)
    if not (ok and res):
        return None
    try:
        res_path.unlink()
    except OSError:
        pass
    if not res.get("ok"):
        err = BridgeError(f"the bridge refused or failed {verb}: {res.get('error')}")
        err.answer = {k: res.get(k) for k in ("error", "did", "trace", "seconds")}   # what it did before failing
        raise err
    out = res.get("result") or {}
    out.setdefault("_bridge", {"seconds": res.get("seconds"), "late": res.get("late")})
    return out


def _wait_answer(res_path: Path, verb: str, until: float, poll: float, d: Path, hb_every: float = 0.5) -> dict | None:
    """Poll for the answer until `until`; give up early if the bridge stops (heartbeat checked every hb_every s)."""
    next_hb = time.monotonic() + hb_every
    while time.time() < until:
        out = _answer(res_path, verb)
        if out is not None:
            return out
        now = time.monotonic()
        if now >= next_hb:
            if not alive(heartbeat(d))[0]:
                return None
            next_hb = now + hb_every
        time.sleep(poll)
    return None


def call(verb: str, args: dict | None = None, timeout_s: float = 30.0, d: Path | None = None,
         poll: float = 0.05, require_alive: bool = True, late_s: float = 0.0) -> dict:
    """Send one command and wait for its answer: the result dict. BridgeError when the bridge is not alive, does
    not answer within timeout_s, or answers with an error. late_s: when the bridge took the command but is slower
    than timeout_s, wait that much longer for its answer (marked _bridge.late_answer): what it did is then known
    (phase 2 C1: set_autosave answered after 316 s, when nobody was listening any more)."""
    d = Path(d or folder())
    if require_alive:
        ok, why = alive(heartbeat(d))
        if not ok:
            raise BridgeError(why)
    seq = _seq()
    cmd = {"protocol": PROTOCOL, "seq": seq, "verb": verb, "args": args or {}, "timeout_s": timeout_s,
           "sent": round(time.time(), 3), "from": f"{socket.gethostname()}:{os.getpid()}"}
    store.write_json(d / f"cmd_{seq}.json", cmd)
    res_path = d / f"res_{seq}.json"
    out = _wait_answer(res_path, verb, time.time() + timeout_s, poll, d)
    if out is not None:
        return out
    # not answered: take the command back if the bridge has not picked it up
    try:
        (d / f"cmd_{seq}.json").unlink()
        taken = False
    except OSError:
        taken = True
    if taken and late_s > 0:
        out = _wait_answer(res_path, verb, time.time() + late_s, max(poll, 0.2), d)
        if out is not None:
            out["_bridge"]["late_answer"] = True
            return out
    ok, why = alive(heartbeat(d))
    raise BridgeError(f"no answer to {verb} within {timeout_s + (late_s if taken else 0):.0f} s"
                      + ("; the bridge took the command and may still answer" if taken else "")
                      + ("" if ok else f"; {why}"))
