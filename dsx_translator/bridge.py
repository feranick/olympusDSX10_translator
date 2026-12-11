"""bridge.py: the only process that touches DSX-BSW.

It runs in the desktop session where DSX-BSW runs (UI Automation cannot cross sessions: phase 0 found an SSH
command in session 0 cannot reach it), started at logon or with `dsxt bridge`. Everything else (CLI, MCP server,
runner; over SSH too) talks to it through files in its folder (config.bridge_dir()):

  cmd_<seq>.json   {"protocol", "seq", "verb", "args", "timeout_s", "sent", "from"}   written atomically by the caller
  res_<seq>.json   {"protocol", "seq", "verb", "ok", "result" | "error", "seconds", "late"}   the bridge's answer
  heartbeat.json   rewritten about once a second: the bridge (pid, version, protocol, mode, session), its state
                   (idle / busy, the verb, since when, how long it may stay silent), and DSX-BSW (running,
                   reachable, drawn, pid, start time, version)
  bridge.log       one line per command

It acts only on the verbs in verbs.TABLE, each with its tier (0 reads, 1 sets, 2 moves); handle() is the shim
that checks and dispatches, each verb is a small function in verbs.py. A read that comes back
much smaller than the last full one (DSX-BSW busy, phase 0 round 2) is read again, then reported as partial.
"""
from __future__ import annotations

import os
import threading
import time
import traceback
from pathlib import Path

from . import PROTOCOL, __version__, actions, config, store, uia, verbs

PHASE_TIERS = {0, 1, 2}     # tiers this phase's bridge acts on (verbs.TABLE has each verb's tier)
HEARTBEAT_S = 1.0
INFO_EVERY_S = 5.0          # how often the heartbeat re-reads DSX-BSW's process and windows
PARTIAL = 0.6               # a read under 60 % of the last full one is partial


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


class Bridge:
    def __init__(self, backend, folder: Path | None = None, kind: str = "console"):
        self.b = backend
        self.kind = kind                     # console (`dsxt bridge`) or session (`dsxt session`, a window)
        self.dir = Path(folder or config.bridge_dir())
        self.dir.mkdir(parents=True, exist_ok=True)
        self.started = time.time()
        self.instance = f"{os.getpid()}-{time.time_ns()}"   # pid alone is not enough: tests run two in one process
        self.state, self.verb, self.seq, self.since, self.allowance = "idle", None, None, None, None
        self.last_full = 0          # controls in the last full read
        self.last_recs: list[dict] = []
        self.dsx: dict = {}
        self._dsx_at = 0.0
        self._stop = threading.Event()
        self.stopped = threading.Event()     # set once the heartbeat says stopped
        self._lock = threading.Lock()
        self.handled = 0

    # ---------------------------------------------------------------- heartbeat
    def heartbeat(self) -> dict:
        now = time.time()
        if now - self._dsx_at >= INFO_EVERY_S or not self.dsx:
            try:
                self.dsx = self.b.info()
            except Exception as ex:  # noqa: BLE001
                self.dsx = {"running": None, "reachable": False, "why": f"could not read: {ex}"[:200]}
            self._dsx_at = now
        with self._lock:
            hb = {"protocol": PROTOCOL, "version": __version__, "mode": self.b.mode, "pid": os.getpid(),
                  "kind": self.kind,
                  "instance": self.instance,
                  "started": round(self.started, 3), "time": round(now, 3), "state": self.state,
                  "verb": self.verb, "seq": self.seq, "since": self.since, "allowance_s": self.allowance,
                  "handled": self.handled, "dsx": self.dsx}
        store.write_json(self.dir / "heartbeat.json", hb)
        return hb

    def _beat(self):
        while not self._stop.is_set():
            try:
                self.heartbeat()
            except Exception:  # noqa: BLE001  (a heartbeat that failed once is written again next time)
                pass
            self._stop.wait(HEARTBEAT_S)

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

    # ---------------------------------------------------------------- commands
    def handle(self, cmd: dict) -> dict:
        """The shim: protocol, verb and tier checked here; the verb itself is verbs.TABLE[verb].fn."""
        seq, verb = cmd.get("seq"), cmd.get("verb")
        t0 = time.time()
        res = {"protocol": PROTOCOL, "seq": seq, "verb": verb}
        refused = self.refuse(cmd)
        if refused:
            return {**res, "ok": False, "error": refused}
        v = verbs.TABLE[verb]
        timeout = float(cmd.get("timeout_s") or v.allowance_s)
        ctx = verbs.Ctx(self, dict(cmd.get("args") or {}), deadline=t0 + 0.95 * timeout)
        self._busy(verb, seq, t0, v.allowance_s)
        try:
            res.update(ok=True, result=verbs.run(ctx, verb))
        except Exception as ex:  # noqa: BLE001
            res.update(ok=False, error=f"{type(ex).__name__}: {ex}"[:1000], did=ctx.done,
                       trace=traceback.format_exc()[-2000:])
        finally:
            self._busy(None, None, None, None)
        dt = time.time() - t0
        res["seconds"] = round(dt, 3)
        res["late"] = dt > 0.95 * timeout
        return res

    def refuse(self, cmd: dict) -> str | None:
        verb = cmd.get("verb")
        if cmd.get("protocol") != PROTOCOL:
            return f"protocol {cmd.get('protocol')} (this bridge speaks {PROTOCOL}): update dsxt on both sides"
        if verb not in verbs.TABLE:
            return f"unknown verb {verb!r}: this bridge does {', '.join(verbs.TABLE)}"
        if verbs.TABLE[verb].tier not in PHASE_TIERS:
            return f"{verb} is tier {verbs.TABLE[verb].tier}: not in this phase's bridge"
        return None

    def _busy(self, verb, seq, since, allowance) -> None:
        with self._lock:
            if verb is None:
                self.handled += 1
            self.state = "busy" if verb else "idle"
            self.verb, self.seq, self.allowance = verb, seq, allowance
            self.since = round(since, 3) if since else None

    def pending(self) -> list[Path]:
        try:
            names = [e.name for e in os.scandir(self.dir) if e.name.startswith("cmd_") and e.name.endswith(".json")]
        except OSError:
            return []
        return [self.dir / n for n in sorted(names)]

    def serve_once(self) -> int:
        """Answer every waiting command. Nothing a command does or sends stops the bridge: an error is its answer."""
        n = 0
        for p in self.pending():
            cmd, ok = store.read_json_checked(p)
            if not ok or not cmd:
                continue                    # being written: the next pass reads it
            try:
                p.unlink()
            except OSError:
                continue
            t0 = time.time()
            try:
                res = self.handle(cmd)
            except Exception as ex:  # noqa: BLE001
                res = {"protocol": PROTOCOL, "seq": cmd.get("seq"), "verb": cmd.get("verb"), "ok": False,
                       "error": f"bridge error: {type(ex).__name__}: {ex}"[:1000]}
            res.setdefault("seconds", round(time.time() - t0, 3))
            res.setdefault("late", False)
            try:
                store.write_json(self.dir / f"res_{cmd.get('seq')}.json", res)
                with open(self.dir / "bridge.log", "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {cmd.get('seq')} {cmd.get('verb')} "
                            f"{'ok' if res.get('ok') else 'FAILED ' + str(res.get('error'))[:120]} "
                            f"{res['seconds']:.2f}s from {cmd.get('from', '?')}\n")
            except OSError:
                pass
            n += 1
        return n

    def other_bridge(self) -> dict | None:
        """A live bridge already serving this folder (another process): two would answer the same commands."""
        hb = store.read_json(self.dir / "heartbeat.json")
        if hb and hb.get("instance") != self.instance and hb.get("state") != "stopped" \
                and time.time() - float(hb.get("time") or 0) < 5 * HEARTBEAT_S:
            return hb
        return None

    def serve(self, poll: float = 0.1, stop: threading.Event | None = None) -> None:
        if stop is not None:
            self._stop = stop
        beat = threading.Thread(target=self._beat, daemon=True)
        beat.start()
        try:
            while not self._stop.is_set():
                try:
                    busy = self.serve_once()
                except Exception:  # noqa: BLE001  (the folder unreadable for a moment: try again)
                    busy = 0
                if not busy:
                    self._stop.wait(poll)
        finally:
            self._stop.set()
            beat.join(timeout=2)
            with self._lock:
                self.state = "stopped"
            store.write_json(self.dir / "heartbeat.json", {**store.read_json(self.dir / "heartbeat.json"),
                                                           "state": "stopped", "time": round(time.time(), 3)})
            self.stopped.set()

    def stop_and_wait(self, timeout: float = 5.0) -> bool:
        """Stop serving and wait until the heartbeat says stopped (the setup's request to end: lifecycle ends the
        process right after this returns; 2026.12.09.2's run on GitHub found the heartbeat still 'idle')."""
        self._stop.set()
        return self.stopped.wait(timeout)


RESTORE_WAIT_S = 50.0           # the setup's end script gives running requests 60 s


def request_running() -> dict | None:
    """The request holding the instrument, its runner alive: it still needs the bridge (a stopped request puts
    DSX-BSW back through it before it lets the instrument go)."""
    from . import lock
    h = lock.holder() or {}
    return h if h.get("request") and lock.alive(h) else None


def wait_for_request(timeout: float = RESTORE_WAIT_S, poll: float = 0.5) -> bool:
    """Wait while a request holds the instrument (True: none any more). Before the bridge stops for the setup or
    for End session: H7, 2026-12-09, ended the bridge right after STOP and the request could not put Auto save
    and live view back."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not request_running():
            return True
        time.sleep(poll)
    return not request_running()


def end_when_free(b: "Bridge", timeout: float = RESTORE_WAIT_S) -> None:
    """The setup's request to end (lifecycle): a running request sees it as STOP and puts DSX-BSW back through
    this bridge first; then the bridge stops (its heartbeat says stopped)."""
    wait_for_request(timeout)
    b.stop_and_wait()


def make_backend(sim: bool | None = None):
    if sim is None:
        sim = config.simulated()
    if sim:
        from .sim import SimBackend
        return SimBackend()
    return UIABackend()


def main_serve(sim: bool | None = None, folder: Path | None = None) -> int:
    b = Bridge(make_backend(sim), folder)
    other = b.other_bridge()
    if other:
        where = "A dsxt session window" if other.get("kind") == "session" else "Another dsxt bridge"
        print(f"{where} (pid {other.get('pid')}) is serving {b.dir}: stop it first.")
        return 1
    hb = b.heartbeat()
    print(f"dsxt bridge {__version__} ({b.b.mode}) serving {b.dir}")
    print(f"DSX-BSW: {hb['dsx'].get('why')}")
    print("Ctrl+C stops it.")
    from . import lifecycle
    lifecycle.watch_exit(on_exit=lambda: end_when_free(b))   # after a running request put DSX-BSW back
    try:
        b.serve()
    except KeyboardInterrupt:
        print("stopped")
    return 0
