"""bridge.py: the only process that touches DSX-BSW: labt's bridge, with dsxt's verbs and DSX-BSW's tree reading.

It runs in the desktop session where DSX-BSW runs (UI Automation cannot cross sessions: phase 0 found an SSH
command in session 0 cannot reach it), started at logon, in `dsxt session`'s window, or with `dsxt bridge`.
Everything else (CLI, MCP server, runner; over SSH too) talks to it through files in its folder
(config.bridge_dir()), with labt's `bridge.Client` (bridge_client.py):

  cmd_<seq>.json   {"protocol", "seq", "verb", "args", "timeout_s", "sent", "from"}   written atomically by the caller
  res_<seq>.json   {"protocol", "seq", "verb", "ok", "result" | "error", "seconds", "late"}   the bridge's answer
  heartbeat.json   rewritten about once a second: the bridge (pid, version, protocol, mode, kind), its state (idle /
                   busy, the verb, since when, its allowance; stopped), and DSX-BSW in `instrument` (running,
                   reachable, pid, start time, version, windows, minimized)
  bridge.log       one line per command

The bridge itself is labt's (`lab_translator.bridge`, from 2026.12.13.2; labt's was made from this one in
2026-12-11 and has grown since: planning.md section 9). dsxt gives it the verbs in verbs.TABLE as labt `Verb`s, each
with its tier (0 reads, 1 sets, 2 moves) and allowance; a context that builds dsxt's `verbs.Ctx` (its deadline on the
monotonic clock), on the serving thread with COM initialised; and DSX-BSW's process and windows as `info`. labt's
`dialogs=` is not used: it would refuse `dismiss` too, the verb that closes DSX-BSW's message window, and
`verbs.guard` already refuses tier 1-2 verbs while one shows (from the tree, with its text). Nor its watcher yet (a
light read costs 1.6-7.6 s: planning.md 9, step 5). A read that comes back much smaller than the last full one
(DSX-BSW busy, phase 0 round 2) is read again, then reported as partial (`read_tree`).
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from lab_translator import bridge as B

from . import PROTOCOL, __version__, actions, config, uia, verbs

PHASE_TIERS = {0, 1, 2}     # tiers this phase's bridge acts on (verbs.TABLE has each verb's tier)
HEARTBEAT_S = B.HEARTBEAT_S
PARTIAL = 0.6               # a read under 60 % of the last full one is partial
RESTORE_WAIT_S = B.END_WAIT_S   # the setup's end script gives running requests 60 s


class UIABackend:
    """DSX-BSW through Windows UI Automation (Windows, the desktop session)."""
    mode = "instrument"

    def __init__(self):
        from . import winutil
        self.w = winutil
        self._uia = None
        self._procs: list[tuple[int, float]] = []      # DSX-BSW's (pid, start time) at the last tasklist

    def _procs_wins(self):
        procs = self.w.dsx_processes()
        self._procs = [(p["pid"], p["start_time"]) for p in procs if p.get("start_time") is not None]
        wins, _ = self.w.top_windows([p["pid"] for p in procs])
        return procs, wins

    def window_count(self) -> int:
        """Visible DSX-BSW windows without spawning tasklist.exe on every poll: the processes of the last tasklist that
        still run, each judged by its pid AND its start time (a pid Windows gave to another program after DSX-BSW
        restarted is not DSX-BSW's: 2026.12.10.14); none left: tasklist again."""
        alive = [pid for pid, st in self._procs if self.w.safe(lambda p=pid: self.w.start_time(p)) == st]
        if alive:
            wins, _ = self.w.top_windows(alive)
            return len(wins)
        _, wins = self._procs_wins()
        return len(wins)

    def session(self) -> dict:
        s = self.w.session_info()
        return {k: s.get(k) for k in ("session_id", "console_session_id", "session_name", "ssh", "elevated",
                                      "user", "computer", "python", "comtypes")}

    def info(self) -> dict:
        sess = self.w.session_info()
        procs, wins = self._procs_wins()
        ok, why = self.w.reachability(sess, procs, wins)
        p = procs[0] if procs else {}
        return {"running": bool(procs), "reachable": ok, "why": why, "pid": p.get("pid"),
                "start_time": p.get("start_time"), "version": p.get("ProductVersion") or p.get("product_version"),
                "session": p.get("session"), "session_name": p.get("session_name"), "windows": len(wins),
                "minimized": bool(wins and wins[0].get("minimized")), "title": wins[0]["title"] if wins else None}

    def read(self, light: bool = False) -> tuple[list[dict], list]:
        """Every window's records and their elements (the handles act() takes). light: only the properties the
        verbs use (several times faster than the full read)."""
        procs, wins = self._procs_wins()
        if not wins:
            raise RuntimeError("DSX-BSW has no visible window in this session")
        if self._uia is None:
            self._uia = uia.UIA()
        roots = [self._uia.from_hwnd(w["hwnd"]) for w in wins]
        return self._uia.snapshot(roots, full=not light)

    def refresh(self, handle) -> dict:
        """One control's light record now."""
        return self._uia.refresh(handle)

    def act(self, handle, op: str, value=None):
        """The one access call that changes DSX-BSW (actions.OPS)."""
        return actions.act(self._uia, handle, op, value)

    def unminimize(self) -> bool:
        """DSX-BSW's main window back from minimized (ShowWindow SW_RESTORE); True when it was minimized."""
        _, wins = self._procs_wins()
        if not wins or not wins[0].get("minimized"):
            return False
        import ctypes
        ctypes.windll.user32.ShowWindow(wins[0]["hwnd"], 9)
        return True


def _verbs() -> dict:
    """verbs.TABLE as labt Verbs: each runs through verbs.run (guard for tier 1-2, the tree read first)."""
    return {name: B.Verb(fn=lambda ctx, n=name: verbs.run(ctx, n), allowance_s=v.allowance_s, tier=v.tier)
            for name, v in verbs.TABLE.items()}


class Bridge(B.Bridge):
    """labt's bridge with dsxt's verbs; `b` is the backend (UI Automation or the simulator)."""

    def __init__(self, backend, folder: Path | None = None, kind: str = "console"):
        self.b = backend
        self.last_full = 0          # controls in the last full read
        self.last_recs: list[dict] = []
        self._com = threading.local()
        super().__init__("dsxt", _verbs(), folder or config.bridge_dir(), version=__version__, protocol=PROTOCOL,
                         info=backend.info, mode=backend.mode, kind=kind, tiers=PHASE_TIERS, context=self._context)

    @property
    def dsx(self) -> dict:
        """DSX-BSW as the heartbeat last read it (the translator's `info`)."""
        return self._info

    def forget_dsx(self) -> None:
        """The next heartbeat reads DSX-BSW again (tests)."""
        self._info, self._info_at = {}, 0.0

    def _context(self, bridge, args: dict, deadline: float, seq=None) -> "verbs.Ctx":
        self._com_init()
        return verbs.Ctx(self, args, deadline=deadline)

    def _com_init(self) -> None:
        """UI Automation is COM: the thread that runs the verbs needs it initialised, once (labt serves on a thread of
        its own in a session window; comtypes initialises only the thread that imports it)."""
        if os.name != "nt" or self.b.mode != "instrument" or getattr(self._com, "done", False):
            return
        try:
            import comtypes
            comtypes.CoInitializeEx()
        except OSError:
            pass                    # already initialised on this thread, in another mode: it works as it is
        self._com.done = True

    # ---------------------------------------------------------------- reading
    def read_tree(self, light: bool = False) -> tuple[list[dict], list, bool, int]:
        """The whole tree and its handles; read again (up to 3 times) when it comes back partial. A minimized
        window is partial by nature (B7: 105 controls, read 4 times in 6.5 s for nothing): answered at once."""
        for attempt in range(4):
            recs, handles = self.b.read(light=light)
            self.last_recs = recs
            if uia.minimized(recs):
                return recs, handles, True, attempt + 1
            if not self.last_full or len(recs) >= PARTIAL * self.last_full:
                self.last_full = max(len(recs), int(self.last_full * 0.9)) if self.last_full else len(recs)
                return recs, handles, False, attempt + 1
            time.sleep(1.0 * float(getattr(self.b, "settle_scale", 1.0)))
        return recs, handles, True, attempt + 1


def request_running() -> dict | None:
    """The request holding the instrument, its runner alive: it still needs the bridge (a stopped request puts
    DSX-BSW back through it before it lets the instrument go). labt's `holding`."""
    from . import lock
    h = lock.holder() or {}
    return h if h.get("request") and lock.alive(h) else None


def wait_for_request(timeout: float = RESTORE_WAIT_S, poll: float = 0.5) -> bool:
    """Wait while a request holds the instrument (True: none any more). Before the bridge stops for the setup or
    for End session: H7, 2026-12-09, ended the bridge right after STOP and the request could not put Auto save
    and live view back."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if not request_running():
            return True
        time.sleep(poll)
    return not request_running()


def make_bridge(sim: bool | None = None, folder: Path | None = None, kind: str = "console") -> Bridge:
    return Bridge(make_backend(sim), folder, kind=kind)


def make_backend(sim: bool | None = None):
    if sim is None:
        sim = config.simulated()
    if sim:
        from .sim import SimBackend
        return SimBackend()
    return UIABackend()


def main_serve(sim: bool | None = None, folder: Path | None = None) -> int:
    """`dsxt bridge`: labt's main_serve, in this console (tests, diagnosis); `dsxt session` is the usual way."""
    from . import lifecycle
    return B.main_serve(make_bridge(sim, folder), lifecycle=lifecycle.LIFE, holding=request_running,
                        start_hint="dsxt session (Start > dsxt > dsxt session) is the usual way.")
