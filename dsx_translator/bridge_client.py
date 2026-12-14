"""bridge_client.py: talking to the bridge (bridge.py) through its folder, with labt's `bridge.Client`: any process
of the same account, in any session (over SSH too).

A command is a file written atomically; the answer is a file the bridge writes; the heartbeat says whether the
bridge is alive. Alive = a fresh heartbeat, or a busy one still within its verb's allowance; a stale heartbeat is
what *was*: its values are reported as old, never compared with anything as if they were live. All of it is labt's
(from 2026.12.13.2: planning.md section 9); this module keeps dsxt's calls (`call(verb, args, timeout_s, d=folder)`)
and its start hint.
"""
from __future__ import annotations

from pathlib import Path

from lab_translator import bridge as B

from . import PROTOCOL, config

BridgeError = B.BridgeError
FRESH_S = B.FRESH_S
START_HINT = "start it at the PC, in the desktop session where DSX-BSW runs (Start > dsxt > dsxt session)"


def folder() -> Path:
    return config.bridge_dir()


def client(d: Path | None = None) -> B.Client:
    return B.Client("dsxt", Path(d or folder()), protocol=PROTOCOL, start_hint=START_HINT)


def heartbeat(d: Path | None = None) -> dict:
    return client(d).heartbeat()


def alive(hb: dict, d: Path | None = None) -> tuple[bool, str]:
    return client(d).alive(hb)


def call(verb: str, args: dict | None = None, timeout_s: float = 30.0, d: Path | None = None,
         poll: float = 0.05, require_alive: bool = True, late_s: float = 0.0) -> dict:
    """Send one command and wait for its answer: the result dict. BridgeError when the bridge is not alive, does
    not answer within timeout_s, or answers with an error (its `answer`: the error, what the verb did, its trace).
    late_s: when the bridge took the command but is slower than timeout_s, wait that much longer for its answer
    (marked _bridge.late_answer): what it did is then known (phase 2 C1: set_autosave answered after 316 s)."""
    return client(d).call(verb, args, timeout_s=timeout_s, poll=poll, require_alive=require_alive, late_s=late_s)


def dsx_of(hb: dict | None) -> dict:
    """DSX-BSW as the heartbeat says: labt's `instrument` (from 2026.12.13.2), or `dsx` from an older dsxt bridge."""
    hb = hb or {}
    return hb.get("instrument") or hb.get("dsx") or {}
