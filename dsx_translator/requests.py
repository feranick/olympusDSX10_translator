"""requests.py: a request's folder and the small files in it: labt's (labt 2026.12.10.6), under dsxt's names.

    <out>/run_<YYYYmmdd_HHMMSS_mmm>_<hex>/      (before 2026.12.10.3: run_<YYYYmmdd_HHMMSS>_<hex>, still found)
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

from pathlib import Path

from lab_translator import requests as _R
from lab_translator.requests import (FINISHED, cancel, cancelled, finished, heartbeat, new_id,  # noqa: F401
                                     request, result, runner_alive, set_state, state, studies, write_result)

from . import __version__, config

STORE = _R.RequestStore(config.out_dir, tool="dsxt", version=__version__)


def folder_of(req_id: str) -> Path:
    return STORE.folder_of(req_id)


def find(request_: str) -> Path | None:
    """A request by its id, its folder name or its folder."""
    return STORE.find(request_)


def create(studies_: dict, order: list[str], by: str, policy: dict | None = None, access: str = "single",
           session: dict | None = None) -> Path:
    """policy: a facility user's limits, kept for the whole run (labt: a lowered limit applies from the next
    request)."""
    return STORE.create(studies_, order, by, policy=policy, access=access, session=session,
                        extra={"mode": config.mode()})


def recent(n: int = 10) -> list[Path]:
    return STORE.recent(n)
