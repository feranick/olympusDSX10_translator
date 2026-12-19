"""session.py: `dsxt session`, the bridge in a window at the PC (Start > dsxt > dsxt session, or at log-in).

The bridge must run in the desktop session where DSX-BSW runs; a console window (`dsxt bridge` in PowerShell) did
that until 2026.12.09.7. A session runs the same bridge (labt's, served by its `Host`: 2026.12.13.2) in a thread of
a small window that shows what it does:

  - the bridge: idle, or the verb it is answering; how many it has answered;
  - DSX-BSW: found or not, its version, minimized, over Remote Desktop;
  - the request running (whose, which study, its stage) with STOP (as `dsxt cancel`);
  - the last steps (bridge.log);
  - End session: the bridge stops (asked first when a request runs); closing the window does the same;
  - Always on top (on unless turned off, the choice kept): DSX-BSW fills the screen and would hide the window.

One at a time: a second `dsxt session` asks the first to come to the front and ends. The installer's request to end
(lifecycle) stops the bridge cleanly, its heartbeat saying stopped, and closes the window. In phnt and ls6t a
session gives remote users a QR code and a link; dsxt has no remote users yet: that would go in this window.

The window (Tk) is a thin view: what it shows comes from `snapshot` and `lines`, plain functions on the bridge's
files, tested without a display.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from lab_translator import bridge as B

from . import __version__, bridge, bridge_client, config, controls, lifecycle, lock, requests, store

POLL_MS = 1000
RAISE = B.RAISE                  # a second `dsxt session` writes it: the running one comes to the front
PREFS = "session_window.json"    # the window's own choices (Always on top), kept for the next session
LOG_LINES = 6


# ---------------------------------------------------------------- what the window shows (plain functions)
def _log_tail(folder: Path, n: int = LOG_LINES) -> list[str]:
    if n <= 0:
        return []
    max_bytes = max(4096, int(n) * 512)
    try:
        with open(folder / "bridge.log", "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    lines = data.splitlines()
    if size > max_bytes and len(lines) > 1:
        lines = lines[1:]
    return [ln.rstrip() for ln in lines[-n:]]


def _request() -> dict:
    """The request holding the instrument, if one runs: its id, who, its stage and study."""
    h = lock.holder() or {}
    if not h.get("request") or not lock.alive(h):
        return {}
    f = requests.find(h["request"])
    st = requests.state(f) if f else {}
    if st.get("state") in requests.FINISHED:
        return {}
    return {"request": h["request"], "user": h.get("user"), "state": st.get("state"), "stage": st.get("stage"),
            "study": st.get("study"), "folder": str(f) if f else None}


def snapshot(folder: Path, include_log: bool = True) -> dict:
    """Everything the window shows, from the bridge's own files."""
    return {"heartbeat": store.read_json(folder / "heartbeat.json"), "request": _request(),
            "log": _log_tail(folder) if include_log else []}


def _dsx_line(d: dict) -> str:
    if not d:
        return "not looked at yet"
    if not d.get("running"):
        return d.get("why") or "not running"
    bits = [f"DSX-BSW {d.get('version') or ''}".strip(), "reachable" if d.get("reachable") else
            f"not reachable ({d.get('why')})"]
    if d.get("minimized"):
        bits.append("MINIMIZED: restore its window")
    if d.get("remote_desktop") or controls.remote_desktop(d):
        bits.append("over Remote Desktop")
    return ", ".join(bits)


def lines(snap: dict) -> list[tuple[str, str]]:
    """(label, text) rows for the window."""
    hb, rq = snap.get("heartbeat") or {}, snap.get("request") or {}
    if hb.get("state") == "busy":
        bridge_text = f"answering {hb.get('verb')} (#{hb.get('seq')})"
    else:
        bridge_text = hb.get("state") or "starting"
    bridge_text += f"; {hb.get('handled', 0)} answered since {time.strftime('%H:%M', time.localtime(hb['started']))}" \
        if hb.get("started") else ""
    req = (f"{rq['request']} by {rq.get('user') or '?'}: {rq.get('state')}, "
           f"{rq.get('stage') or ''} {rq.get('study') or ''}".strip()) if rq else "none"
    return [("Bridge", bridge_text), ("DSX-BSW", _dsx_line(bridge_client.dsx_of(hb))), ("Request", req)]


# ---------------------------------------------------------------- the bridge in a thread
class Session:
    """The bridge, served by labt's `bridge.Host` in a thread of this process (the window keeps the main thread).
    Ending it waits for a running request to put DSX-BSW back (`bridge.request_running`) before the bridge stops."""

    def __init__(self, sim: bool | None = None, folder: Path | None = None):
        self.sim = config.simulated() if sim is None else sim
        self.folder = Path(folder or config.bridge_dir())
        self.bridge: bridge.Bridge | None = None
        self.host: B.Host | None = None
        self.error: str | None = None
        try:
            self.bridge = bridge.make_bridge(self.sim, self.folder, kind="session")
            self.host = B.Host(self.bridge, holding=bridge.request_running)
        except Exception as ex:  # noqa: BLE001  (the backend could not be made: said when the session starts)
            self.error = f"{type(ex).__name__}: {ex}"

    @property
    def thread(self) -> threading.Thread | None:
        return self.host.thread if self.host else None

    def other(self) -> dict | None:
        """A live bridge or session already serving this folder (its heartbeat: pid, kind)."""
        if self.host is not None:
            return self.host.other()
        hb = store.read_json(self.folder / "heartbeat.json")
        if hb and hb.get("state") != "stopped" and time.time() - float(hb.get("time") or 0) < 5 * bridge.HEARTBEAT_S \
                and lock.pid_alive(hb.get("pid")) and hb.get("pid") != os.getpid():
            return hb
        return None

    def start(self, timeout: float = 30) -> bool:
        if self.host is None:
            return False
        if not self.host.start():
            self.error = self.host.error
            return False
        return True

    def stop(self, timeout: float = 5) -> bool:
        return self.host.stop(timeout) if self.host else True

    def stop_when_free(self, timeout: float = bridge.RESTORE_WAIT_S) -> bool:
        """The installer's request to end: a running request (it took that as STOP) puts DSX-BSW back first."""
        return self.host.end_when_free(timeout) if self.host else True

    def raise_asked(self) -> bool:
        return self.host.raise_asked() if self.host else False

    def on_top(self) -> bool:
        """Always on top: on unless the person turned it off (DSX-BSW fills the screen and would hide the window and
        its STOP: 2026-12-09, H4)."""
        return bool(store.read_json(self.folder / PREFS).get("on_top", True))

    def set_on_top(self, on: bool) -> None:
        store.write_json(self.folder / PREFS, {"on_top": bool(on)})

    def ask_other_to_raise(self) -> None:
        store.write_json(self.folder / B.RAISE, {"pid": os.getpid(), "time": time.time()})


# ---------------------------------------------------------------- the window (Tk)
def _window(s: Session, minimized: bool, close_after: float | None, until_free: bool = False) -> int:
    """until_free: after a facility session ended with a request running (facility_session): the window shows the
    request and STOP and closes by itself once the request has let the instrument go."""
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title(f"dsxt session {__version__}" + (" (simulator)" if s.sim else "")
               + (": the session ended, its request runs on" if until_free else ""))
    root.minsize(560, 300)
    if until_free:          # DSX-BSW fills the screen: the window says itself why it is there (no title bar seen)
        tk.Label(root, text="The session ended. Its request runs on: dsxt serves it until it has put DSX-BSW back, "
                            "then this window closes. STOP ends it now (DSX-BSW is put back first).",
                 font=("Segoe UI", 10, "bold"), fg="#8a4b00", anchor="w", justify="left", wraplength=540,
                 padx=12, pady=8).pack(fill="x")
    rows, vals = tk.Frame(root, padx=12, pady=10), {}
    rows.pack(fill="x")
    for r, label in enumerate(("Bridge", "DSX-BSW", "Request")):
        tk.Label(rows, text=label + ":", font=("Segoe UI", 10, "bold"), anchor="w").grid(row=r, column=0, sticky="nw")
        vals[label] = tk.Label(rows, text="", anchor="w", justify="left", wraplength=470, font=("Segoe UI", 10))
        vals[label].grid(row=r, column=1, sticky="w", padx=(8, 0))
    tk.Label(root, text="Last steps", font=("Segoe UI", 9, "bold"), anchor="w", padx=12).pack(fill="x")
    log = tk.Label(root, text="", anchor="nw", justify="left", font=("Consolas", 8), padx=12, fg="#444")
    log.pack(fill="both", expand=True)
    bar = tk.Frame(root, padx=12, pady=10)
    bar.pack(fill="x")
    state = {"request": {}}

    def stop_request():
        rq = state["request"]
        if rq.get("folder"):
            requests.cancel(Path(rq["folder"]), "the session window at the PC")

    ending = {"t0": None}

    def finish():
        """After STOP: the request puts DSX-BSW back through this bridge, then lets the instrument go; then the
        bridge stops (H7, 2026-12-09: stopping it at once left Auto save on and live view off)."""
        if bridge.request_running() and time.monotonic() - ending["t0"] < bridge.RESTORE_WAIT_S:
            root.after(500, finish)
            return
        s.stop()
        root.destroy()

    def end():
        if ending["t0"] is not None:
            return
        ask = (f"Request {state['request']['request']} is running. Stop it now? DSX-BSW is put back first, then "
               "this window closes." if until_free else
               f"Request {state['request']['request']} is running. Stop it and end the session? DSX-BSW is put "
               "back first.") if state["request"] else ""
        if state["request"] and not messagebox.askyesno("dsxt session", ask):
            return
        ending["t0"] = time.monotonic()
        if state["request"] or bridge.request_running():
            stop_request()
            vals["Request"].config(text="stopping: DSX-BSW is being put back, then the session ends")
            stop_btn.config(state="disabled")
        finish()

    stop_btn = tk.Button(bar, text="STOP the request", fg="white", bg="#b00020", activebackground="#d0002a",
                         font=("Segoe UI", 10, "bold"), command=stop_request, state="disabled")
    stop_btn.pack(side="left")
    if not until_free:      # after a facility session's end there is no session to end: STOP is the one control
        tk.Button(bar, text="End session", command=end, font=("Segoe UI", 10)).pack(side="right")
    on_top = tk.BooleanVar(value=s.on_top())

    def apply_on_top():
        root.attributes("-topmost", bool(on_top.get()))
        s.set_on_top(on_top.get())

    tk.Checkbutton(bar, text="Always on top", variable=on_top, command=apply_on_top,
                   font=("Segoe UI", 9)).pack(side="right", padx=12)
    root.attributes("-topmost", bool(on_top.get()))
    root.protocol("WM_DELETE_WINDOW", end)

    def poll():
        snap = snapshot(s.folder)
        state["request"] = snap["request"]
        for label, text in lines(snap):
            vals[label].config(text=text)
        log.config(text="\n".join(snap["log"]) or "(none yet)")
        stop_btn.config(state="normal" if snap["request"] and ending["t0"] is None else "disabled")
        if ending["t0"] is not None and snap["request"]:
            vals["Request"].config(text="stopping: DSX-BSW is being put back, then the session ends")
        if s.raise_asked():
            root.deiconify()
            root.lift()
            root.attributes("-topmost", True)
            root.after(500, lambda: root.attributes("-topmost", bool(on_top.get())))
        if s.thread is not None and not s.thread.is_alive():
            root.destroy()                       # the bridge ended (the installer's request): nothing to show
            return
        if until_free and not snap["request"] and not bridge.request_running():
            root.destroy()                       # the request ended and put DSX-BSW back: the bridge can stop
            return
        root.after(POLL_MS, poll)

    if minimized:
        root.iconify()
    if close_after:
        root.after(int(close_after * 1000), end)
    poll()
    root.mainloop()
    return 0


def main(sim: bool | None = None, minimized: bool = False, close_after: float | None = None) -> int:
    if config.facility_active() and not close_after:     # a facility PC: labt's session (pairing, policy, the line)
        from . import facility_session
        return facility_session.main(sim, minimized)
    s = Session(sim)
    other = s.other()
    if other:
        s.ask_other_to_raise()
        _tell(f"dsxt is already serving DSX-BSW here: {'a session' if other.get('kind') == 'session' else 'a bridge in '
              'a console'} (pid {other.get('pid')}). "
              + ("Its window was brought to the front." if other.get("kind") == "session" else
                 "Stop it (Ctrl+C in its window) to use a session instead."))
        return 1
    if not s.start():
        _tell(f"The bridge did not start: {s.error}")
        return 1
    lifecycle.watch_exit(on_exit=s.stop_when_free)  # the installer's request: a running request put back first
    try:
        return _window(s, minimized, close_after)
    except Exception as ex:  # noqa: BLE001  (no Tk: the bridge serves without a window, as `dsxt bridge`)
        _tell(f"no window ({type(ex).__name__}: {ex}); the bridge serves until Ctrl+C")
        try:
            while s.thread.is_alive():
                time.sleep(1)
        except KeyboardInterrupt:
            s.stop()
        return 0


def _tell(msg: str) -> None:
    """A message the person sees: a dialog under pythonw (no console), else the console."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo("dsxt session", msg)
        r.destroy()
    except Exception:  # noqa: BLE001
        import sys
        if sys.stderr:
            sys.stderr.write(msg + "\n")
