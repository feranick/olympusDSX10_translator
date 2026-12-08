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

It acts only on the verbs in VERBS, each with its tier; phase 1 has tier 0 (reading) only. A read that comes back
much smaller than the last full one (DSX-BSW busy, phase 0 round 2) is read again, then reported as partial.
"""
from __future__ import annotations

import json
import os
import threading
import time
import traceback
from pathlib import Path

from . import PROTOCOL, __version__, config, store, uia

# verb -> (tier, allowance in s: how long the bridge may be busy with it before the heartbeat looks stuck)
VERBS = {
    "ping": (0, 5),
    "state": (0, 60),
    "discover": (0, 120),
    "windows": (0, 10),
}
PHASE_TIERS = {0}           # tiers this phase's bridge acts on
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

    def _procs_wins(self):
        procs = self.w.dsx_processes()
        wins, _ = self.w.top_windows([p["pid"] for p in procs])
        return procs, wins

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

    def snapshot(self) -> list[dict]:
        procs, wins = self._procs_wins()
        if not wins:
            raise RuntimeError("DSX-BSW has no visible window in this session")
        if self._uia is None:
            self._uia = uia.UIA()
        roots = [self._uia.from_hwnd(w["hwnd"]) for w in wins]
        recs, _ = self._uia.snapshot(roots, full=True)
        return recs


class Bridge:
    def __init__(self, backend, folder: Path | None = None):
        self.b = backend
        self.dir = Path(folder or config.bridge_dir())
        self.dir.mkdir(parents=True, exist_ok=True)
        self.started = time.time()
        self.instance = f"{os.getpid()}-{time.time_ns()}"   # pid alone is not enough: tests run two in one process
        self.state, self.verb, self.seq, self.since, self.allowance = "idle", None, None, None, None
        self.last_full = 0          # controls in the last full read
        self.dsx: dict = {}
        self._dsx_at = 0.0
        self._stop = threading.Event()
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

    # ---------------------------------------------------------------- verbs
    def read_tree(self) -> tuple[list[dict], bool, int]:
        """The whole tree; read again (up to 3 times) when it comes back partial. A minimized window is partial
        by nature (B7: 105 controls, read 4 times in 6.5 s for nothing): answered at once."""
        for attempt in range(4):
            recs = self.b.snapshot()
            if uia.minimized(recs):
                return recs, True, attempt + 1
            if not self.last_full or len(recs) >= PARTIAL * self.last_full:
                self.last_full = max(len(recs), int(self.last_full * 0.9)) if self.last_full else len(recs)
                return recs, False, attempt + 1
            time.sleep(1.0)
        return recs, True, attempt + 1

    def v_ping(self, args):
        return {"pong": True, "bridge": __version__, "protocol": PROTOCOL, "mode": self.b.mode,
                "session": self.b.session(), "dsx": self.b.info()}

    def v_state(self, args):
        t = time.time()
        recs, partial, reads = self.read_tree()
        st = uia.extract_state(recs)
        return {"state": st, "line": uia.state_line(st), "controls": len(recs), "partial": partial,
                "minimized": uia.minimized(recs), "reads": reads, "read_s": round(time.time() - t, 2),
                "dsx": self.b.info()}

    def v_discover(self, args):
        t = time.time()
        recs, partial, reads = self.read_tree()
        st = uia.extract_state(recs)
        out = {"controls": len(recs), "partial": partial, "reads": reads, "read_s": round(time.time() - t, 2),
               "state": st, "line": uia.state_line(st), "dsx": self.b.info(), "session": self.b.session()}
        save = args.get("save")
        if save:  # the tree can be ~1 MB: written where the caller asked (the same account), not in the answer
            store.write_json(Path(save), {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **out, "tree": recs})
            out["saved"] = str(save)
        else:
            out["tree"] = recs
        return out

    def v_windows(self, args):
        return {"dsx": self.b.info()}

    # ---------------------------------------------------------------- commands
    def handle(self, cmd: dict) -> dict:
        seq, verb = cmd.get("seq"), cmd.get("verb")
        t0 = time.time()
        res = {"protocol": PROTOCOL, "seq": seq, "verb": verb}
        if cmd.get("protocol") != PROTOCOL:
            return {**res, "ok": False, "error": f"protocol {cmd.get('protocol')} (this bridge speaks {PROTOCOL}): "
                                                 "update dsxt on both sides"}
        if verb not in VERBS:
            return {**res, "ok": False, "error": f"unknown verb {verb!r}: this bridge does {', '.join(VERBS)}"}
        tier, allowance = VERBS[verb]
        if tier not in PHASE_TIERS:
            return {**res, "ok": False, "error": f"{verb} is tier {tier}: not in this phase's bridge"}
        timeout = float(cmd.get("timeout_s") or allowance)
        with self._lock:
            self.state, self.verb, self.seq, self.since, self.allowance = "busy", verb, seq, round(t0, 3), allowance
        try:
            out = getattr(self, "v_" + verb)(dict(cmd.get("args") or {}))
            res.update(ok=True, result=out)
        except Exception as ex:  # noqa: BLE001
            res.update(ok=False, error=f"{type(ex).__name__}: {ex}"[:1000],
                       trace=traceback.format_exc()[-2000:])
        finally:
            with self._lock:
                self.state, self.verb, self.seq, self.since, self.allowance = "idle", None, None, None, None
                self.handled += 1
        dt = time.time() - t0
        res["seconds"] = round(dt, 3)
        res["late"] = dt > 0.95 * timeout
        return res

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
        print(f"Another dsxt bridge (pid {other.get('pid')}) is serving {b.dir}: stop it first.")
        return 1
    hb = b.heartbeat()
    print(f"dsxt bridge {__version__} ({b.b.mode}) serving {b.dir}")
    print(f"DSX-BSW: {hb['dsx'].get('why')}")
    print("Ctrl+C stops it.")
    try:
        b.serve()
    except KeyboardInterrupt:
        print("stopped")
    return 0


def describe(hb: dict) -> str:
    return json.dumps(hb, indent=1, ensure_ascii=False)
