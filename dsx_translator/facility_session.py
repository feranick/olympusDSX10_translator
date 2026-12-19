"""facility_session.py: `dsxt session` on a facility PC: the bridge and labt's session window in one process.

The bridge must run in the desktop session where DSX-BSW runs, as the account logged in there: the session window
is where that account's session lives anyway. labt's window shows whose session it is, the line to pair a chat
(with its QR code), and dsxt's part through `Panel`: the bridge, DSX-BSW, the request with its go-ahead question
(Yes / No) and STOP.

End session (2026-12-09): the chat loses access at once; a running request runs on. The bridge keeps serving it, in
dsxt's own small window (the request and STOP), until it has ended and put DSX-BSW back; then the bridge stops.
"""
from __future__ import annotations

import time

from . import api, bridge, goahead, lifecycle, requests, session
from .facility import FAC, with_instructions

WHERE = "the session window at the PC"


class Panel:
    """What labt's session window shows of dsxt (labt.sessionui: view, stop, answer, close)."""

    def __init__(self, bs: session.Session):
        self.bs = bs

    def view(self) -> dict:
        snap = session.snapshot(self.bs.folder, include_log=False)
        rows = [r for r in session.lines(snap) if r[0] != "Request"]
        warnings = []
        if self.bs.thread is not None and not self.bs.thread.is_alive():
            warnings.append("The bridge stopped: close this window and start dsxt session again")
        rq = snap.get("request") or {}
        out = {"rows": rows, "warnings": warnings, "request": {}}
        if rq:
            line = (f"{rq['request']} ({rq.get('user') or '?'}): {rq.get('state')}, "
                    f"{rq.get('stage') or ''} {rq.get('study') or ''}").strip()
            f = requests.find(rq["request"])
            q = goahead.pending(f) if f else None
            out["request"] = {"request": rq["request"], "line": line, "question": (q or {}).get("text") or "",
                              "can_answer": bool(q), "can_stop": bool(f)}
        return out

    def stop(self, request: str) -> None:
        api.cancel(request, by=WHERE)

    def answer(self, request: str, yes: bool) -> None:
        f = requests.find(request)
        q = goahead.pending(f) if f else None
        if q:
            goahead.answer(f, q["id"], "yes" if yes else "no", WHERE)

    def close(self) -> None:
        pass                    # the bridge outlives the window while a request runs (main)


def main(sim: bool | None = None, minimized: bool = False) -> int:
    from lab_translator import sessions, sessionui
    bs = session.Session(sim)
    other = bs.other()
    if other:
        bs.ask_other_to_raise()
        session._tell(f"dsxt is already serving DSX-BSW here (pid {other.get('pid')}): its window was brought to "
                      "the front.")
        return 1
    if not bs.start():
        session._tell(f"The bridge did not start: {bs.error}")
        return 1
    lifecycle.watch_exit(on_exit=bs.stop_when_free)     # the installer's request: a running request put back first
    with_instructions()
    rc = 1
    try:
        rc = sessionui.main(lambda: sessions.Session(FAC), Panel(bs), minimized=minimized)
    finally:
        if bridge.request_running():                    # ended with a request running: it runs on, then the bridge
            try:                                        # stops (dsxt's window: the request and STOP)
                session._window(bs, minimized=False, close_after=None, until_free=True)
            except Exception:  # noqa: BLE001  (no Tk: wait without a window)
                bridge.wait_for_request(float("inf"))
        bs.stop()
        time.sleep(0.2)
    return rc
