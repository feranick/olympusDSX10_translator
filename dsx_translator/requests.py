"""requests.py: a request's folder, and the small files in it.

    <out>/run_<YYYYmmdd_HHMMSS>_<hex>/
        request.json     who, when, which dsxt (written once, by api.run_studies)
        studies.json     the studies as asked (written once)
        state.json       progress and the end (one writer: the runner)
        question.json    the go-ahead question while one is open (the runner)
        answer.json      its answer (the window at the PC, `dsxt confirm`, or the chat when allowed)
        cancel.json      STOP: who and when (anyone)
        runner.log       the runner's output
        <study>/         its .dsx files, PNGs and result.json (the runner)

One writer per file (white paper 6.3): state.json is the runner's only; a STOP or an answer is its own file.
"""
from __future__ import annotations

import getpass
import os
import secrets
import socket
import time
from pathlib import Path

from . import __version__, config, store

FINISHED = ("finished", "stopped", "failed", "refused")


def new_id() -> str:
    return time.strftime("%Y%m%d_%H%M%S") + "_" + secrets.token_hex(2)


def folder_of(req_id: str) -> Path:
    return config.out_dir() / f"run_{req_id}"


def find(request: str) -> Path | None:
    """A request by its id, its folder name or its folder."""
    for p in (Path(request), folder_of(request), config.out_dir() / request):
        if (p / "request.json").exists():
            return p
    return None


def create(studies: dict, order: list[str], by: str, policy: dict | None = None, access: str = "single",
           session: dict | None = None) -> Path:
    """policy: a facility user's limits, kept for the whole run (labt: a lowered limit applies from the next
    request)."""
    from lab_translator.facility import current_user
    req_id = new_id()
    f = folder_of(req_id)
    f.mkdir(parents=True)
    store.write_json(f / "request.json", {"id": req_id, "by": by, "user": current_user(),
                                          "host": socket.gethostname(), "created": time.time(),
                                          "dsxt": __version__, "mode": config.mode(), "order": order,
                                          "access": access, **({"policy": policy} if policy else {}),
                                          **({"session": session} if session else {})})
    store.write_json(f / "studies.json", studies)
    store.write_json(f / "state.json", {"state": "queued", "updated": time.time()})
    for name in order:
        (f / name).mkdir()
    return f


def request(f: Path) -> dict:
    return store.read_json(f / "request.json")


def studies(f: Path) -> dict:
    return store.read_json(f / "studies.json")


def state(f: Path) -> dict:
    return store.read_json(f / "state.json")


def set_state(f: Path, **changes) -> dict:
    st = {**state(f), **changes, "updated": time.time()}
    store.write_json(f / "state.json", st)
    return st


def result(f: Path, study: str) -> dict:
    return store.read_json(f / study / "result.json")


def write_result(f: Path, study: str, res: dict) -> Path:
    return store.write_json(f / study / "result.json", res)


def cancel(f: Path, by: str) -> dict:
    """STOP: no question in front of it (white paper 5.4)."""
    c = {"by": by, "time": time.time(), "user": getpass.getuser(), "pid": os.getpid()}
    store.write_json(f / "cancel.json", c)
    return c


def cancelled(f: Path) -> dict | None:
    return store.read_json(f / "cancel.json") or None


def recent(n: int = 10) -> list[Path]:
    try:
        names = sorted((e.name for e in os.scandir(config.out_dir())
                        if e.name.startswith("run_") and e.is_dir()), reverse=True)
    except OSError:
        return []
    return [config.out_dir() / x for x in names[:n]]
