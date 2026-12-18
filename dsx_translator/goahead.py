"""goahead.py: the operator's go-ahead before the first move (white paper 5.3).

dsxt asks before DSX-BSW's autofocus (it moves Z: round 7, 2225 um one way and back). The question is written to
the request folder (question.json); the answer is its own file (answer.json), written by:

- the window at the PC, opened by the bridge in the desktop session (window.py), when `operator.window` is on;
- `dsxt confirm <request> yes|no`, typed by a person (at the PC or over SSH);
- the chat's `confirm` tool, only when `operator.chat_answers` is on (a person turns it on), with the person's own
  answer.

The result records go_ahead {answer, answered_in, waited_s}. No answer within `operator.answer_wait_min`: the
request ends without moving. The protocol (the question's id, the answer checked against it, STOP and the time limit
while waiting) is labt's goahead (labt 2026.12.10.6); what is asked, and when, is dsxt's.
"""
from __future__ import annotations

from pathlib import Path

from lab_translator import goahead as _G

WHERE = {"window": "the window at the PC", "cli": "dsxt confirm", "chat": "the chat (confirm)"}


def moves_z(study: dict) -> bool:
    acq = study.get("acquire") if isinstance(study.get("acquire"), dict) else {}
    return study.get("kind") in ("focus", "efi", "stack") or bool(acq.get("autofocus"))


def needed(studies: dict, order: list[str]) -> list[str]:
    return [n for n in order if moves_z(studies[n])]


def question_text(names: list[str], found: dict, objective: str | None, what: str = "autofocus") -> str:
    own = "DSX-BSW's autofocus or 3D scan cannot be stopped from dsxt once started; " if (
        "autofocus" in what or "3D scan" in what) else ""
    return (f"dsxt will run DSX-BSW's {what} in {', '.join(names)}: it MOVES Z (focus) from "
            f"{found.get('z')} um, at the current spot, with {objective or 'the objective DSX-BSW shows'} at zoom "
            f"x{found.get('zoom')} (before the study's own set-up). {own}STOP acts between steps. Is the sample "
            "clear of the objective, and may Z move? Answer yes or no.")


def what_moves(studies: dict, names: list[str]) -> str:
    """The question's words for what moves Z: autofocus, the 3D scan (and its range), or both."""
    scans = [studies[n]["efi"].get("range_um") for n in names if studies[n].get("kind") == "efi"]
    stacks = [studies[n]["stack"].get("range_um") for n in names if studies[n].get("kind") == "stack"]
    focus = [n for n in names if studies[n].get("kind") not in ("efi", "stack")]
    scan = f"3D scan (up to {max(scans):g} um of Z)" if scans else ""
    stack = (f"Z buttons for a focus stack (up to {max(stacks):g} um of Z, then back where it was)"
             if stacks else "")
    return " and ".join(x for x in ("autofocus" if focus else "", scan, stack) if x)


def pending(f: Path) -> dict | None:
    return _G.pending(f)


def answer(f: Path, question_id: str | None, said: str, where: str) -> dict:
    return _G.answer(f, question_id, said, WHERE.get(where, where))


def ask(f: Path, text: str, wait_s: float, show_window=None, poll: float = 0.2) -> dict:
    """Ask, wait for the answer, STOP or the time limit; the question is withdrawn after (labt's goahead).
    show_window(folder) opens the window at the PC; what it said is the result's 'window'."""
    a = _G.ask(f, text, wait_s, show=show_window, poll_s=poll)
    a["window"] = a.pop("shown", None) or {"shown": False}
    return a
