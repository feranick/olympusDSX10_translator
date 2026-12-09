"""goahead.py: the operator's go-ahead before the first move (white paper 5.3).

dsxt asks before DSX-BSW's autofocus (it moves Z: round 7, 2225 um one way and back). The question is written to
the request folder (question.json); the answer is its own file (answer.json), written by:

- the window at the PC, opened by the bridge in the desktop session (window.py), when `operator.window` is on;
- `dsxt confirm <request> yes|no`, typed by a person (at the PC or over SSH);
- the chat's `confirm` tool, only when `operator.chat_answers` is on (a person turns it on), with the person's own
  answer.

The result records go_ahead {answer, answered_in, waited_s}. No answer within `operator.answer_wait_min`: the
request ends without moving.
"""
from __future__ import annotations

import secrets
import time
from pathlib import Path

from . import requests, store

WHERE = {"window": "the window at the PC", "cli": "dsxt confirm", "chat": "the chat (confirm)"}


def moves_z(study: dict) -> bool:
    acq = study.get("acquire") if isinstance(study.get("acquire"), dict) else {}
    return study.get("kind") in ("focus", "efi") or bool(acq.get("autofocus"))


def needed(studies: dict, order: list[str]) -> list[str]:
    return [n for n in order if moves_z(studies[n])]


def question_text(names: list[str], found: dict, objective: str | None, what: str = "autofocus") -> str:
    return (f"dsxt will run DSX-BSW's {what} in {', '.join(names)}: it MOVES Z (focus) from "
            f"{found.get('z')} um, at the current spot, with {objective or 'the objective DSX-BSW shows'} at zoom "
            f"x{found.get('zoom')}. DSX-BSW's {what} cannot be stopped from dsxt once started (STOP acts "
            "between steps). Is the sample clear of the objective, and may Z move? Answer yes or no.")


def what_moves(studies: dict, names: list[str]) -> str:
    """The question's words for what moves Z: autofocus, the 3D scan (and its range), or both."""
    scans = [studies[n]["efi"].get("range_um") for n in names if studies[n].get("kind") == "efi"]
    focus = [n for n in names if studies[n].get("kind") != "efi"]
    scan = f"3D scan (up to {max(scans):g} um of Z)" if scans else ""
    return " and ".join(x for x in ("autofocus" if focus else "", scan) if x)


def pending(f: Path) -> dict | None:
    q = store.read_json(f / "question.json")
    a = store.read_json(f / "answer.json")
    return q if q and a.get("id") != q.get("id") and not requests.cancelled(f) else None


def answer(f: Path, question_id: str | None, said: str, where: str) -> dict:
    q = pending(f)
    if not q:
        return {"ok": False, "error": "no question is waiting in this request"}
    if question_id and question_id != q["id"]:
        return {"ok": False, "error": f"question {question_id} is not the one waiting ({q['id']})"}
    yes = str(said).strip().lower() in ("yes", "y", "ok", "go", "true")
    no = str(said).strip().lower() in ("no", "n", "stop", "false")
    if not (yes or no):
        return {"ok": False, "error": "answer yes or no"}
    a = {"id": q["id"], "answer": "yes" if yes else "no", "answered_in": WHERE.get(where, where),
         "time": time.time()}
    store.write_json(f / "answer.json", a)
    return {"ok": True, **a}


def _wait(f: Path, qid: str, wait_s: float, poll: float) -> dict:
    t0 = time.time()
    while time.time() - t0 < wait_s:
        a = store.read_json(f / "answer.json")
        if a.get("id") == qid:
            return a
        if requests.cancelled(f):
            return {"answer": "stopped"}
        time.sleep(poll)
    return {"answer": "none"}


def ask(f: Path, text: str, wait_s: float, show_window=None, poll: float = 0.2) -> dict:
    """Ask, wait for the answer, STOP or the time limit; the question is withdrawn after. show_window(folder) opens
    the window at the PC."""
    q = {"id": secrets.token_hex(3), "text": text, "asked": time.time()}
    store.write_json(f / "question.json", q)
    shown = show_window(f) if show_window else {"shown": False}
    try:
        a = _wait(f, q["id"], wait_s, poll)
    finally:
        try:
            (f / "question.json").unlink()
        except OSError:
            pass
    shown = {k: v for k, v in (shown or {}).items() if k in ("shown", "why", "pid")}
    return {**a, "question": text, "waited_s": round(time.time() - q["asked"], 1), "window": shown}
