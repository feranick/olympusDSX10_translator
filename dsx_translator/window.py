"""window.py: two small windows at the PC, opened by the bridge in the desktop session where DSX-BSW runs.

    ask   the go-ahead question with Yes and No (and STOP); writes answer.json (goahead.answer)
    stop  a STOP button while a request runs; writes cancel.json (requests.cancel), no question in front of it

Each closes by itself when its question is answered elsewhere or the request ends. `spawn` starts one as its own
process (the bridge must never block on a window).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

from . import goahead, requests

POLL_MS = 500


def spawn(kind: str, folder: str, simulated: bool = False) -> dict:
    if kind not in ("ask", "stop"):
        raise ValueError(f"window {kind!r}: ask or stop")
    if simulated:
        return {"shown": False, "why": "the simulator opens no windows"}
    exe = Path(sys.executable)
    if os.name == "nt" and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"          # no console window behind the dialog
    cmd = [str(exe), "-m", "dsx_translator.window", kind, str(folder)]
    flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0       # detached, own process group
    log = open(Path(folder) / f"window_{kind}.log", "ab")           # C7: a window started but never showed
    try:
        p = subprocess.Popen(cmd, creationflags=flags, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             close_fds=True)
    finally:
        log.close()
    return {"shown": True, "pid": p.pid, "log": str(Path(folder) / f"window_{kind}.log")}


def _finished(f: Path) -> bool:
    return requests.state(f).get("state") in requests.FINISHED


def _stop(f: Path, root) -> None:
    requests.cancel(f, "the window at the PC")
    root.destroy()


def _answer(f: Path, qid: str, said: str, root) -> None:
    goahead.answer(f, qid, said, "window")
    root.destroy()


def _watch(root, f: Path, still_open, kind: str = "") -> None:
    try:
        done = _finished(f) or not still_open()
    except Exception as ex:  # noqa: BLE001  (a file being replaced: look again next time)
        _note(f, kind, f"watch: {type(ex).__name__}: {ex}")
        done = False
    if done:
        _note(f, kind, "closing: the request ended or the question was answered elsewhere")
        root.destroy()
        return
    root.after(POLL_MS, _watch, root, f, still_open, kind)


def ask_window(f: Path) -> None:
    import tkinter as tk
    q = goahead.pending(f)
    if not q:
        return
    root = tk.Tk()
    root.title("dsxt: go-ahead")
    root.attributes("-topmost", True)
    tk.Label(root, text=q["text"], wraplength=520, justify="left", padx=14, pady=12).pack()
    row = tk.Frame(root, pady=8)
    row.pack()
    tk.Button(row, text="Yes, go ahead", width=16, command=lambda: _answer(f, q["id"], "yes", root)).pack(side="left")
    tk.Button(row, text="No", width=10, command=lambda: _answer(f, q["id"], "no", root)).pack(side="left", padx=8)
    tk.Button(row, text="STOP", width=10, bg="#c62828", fg="white",
              command=lambda: _stop(f, root)).pack(side="left")
    _note(f, "ask", "shown")
    _watch(root, f, lambda: goahead.pending(f) is not None, "ask")
    root.mainloop()


def stop_window(f: Path) -> None:
    import tkinter as tk
    root = tk.Tk()
    root.title("dsxt: request running")
    root.attributes("-topmost", True)
    tk.Label(root, text=f"dsxt request {f.name}", padx=14, pady=8).pack()
    tk.Button(root, text="STOP", width=20, height=2, bg="#c62828", fg="white",
              command=lambda: _stop(f, root)).pack(padx=14, pady=10)
    _note(f, "stop", "shown")
    _watch(root, f, lambda: True, "stop")
    root.mainloop()


def _note(folder: Path, kind: str, text: str) -> None:
    try:
        with open(folder / f"window_{kind}.log", "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + text + "\n")
    except OSError:
        pass


def main(argv=None) -> int:
    """Each step written to window_<kind>.log in the request folder: started, shown, closed, or the error."""
    argv = sys.argv[1:] if argv is None else argv
    kind, folder = argv[0], Path(argv[1])
    _note(folder, kind, f"started, pid {os.getpid()}, {sys.executable}")
    from . import lifecycle
    lifecycle.watch_exit(on_exit=lambda: _note(folder, kind, "ended: the setup is replacing dsxt's files"))
    try:
        (ask_window if kind == "ask" else stop_window)(folder)
        _note(folder, kind, "closed")
        return 0
    except Exception:  # noqa: BLE001
        _note(folder, kind, "failed:\n" + traceback.format_exc())
        return 1


if __name__ == "__main__":
    sys.exit(main())
