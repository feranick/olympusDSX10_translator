"""lifecycle.py: the installer's request to dsxt's own processes: end now (as phnt's).

The setup must end dsxt's processes before it replaces their files, and it cannot always see or end them (processes
Windows' SSH server started elevated for an administrator account: the MCP server the Claude app runs over SSH). So
the request goes the other way: the setup writes `<this Python's folder>\\dsxt-exit` and every long-running dsxt
process started before it ends by itself within a second or two (`watch_exit`): the bridge (its heartbeat says
stopped), the MCP server, the windows at the PC. A runner does not just end: `steps.Run.check_stop` treats the file
as STOP, so the request stops between steps and puts the set-up back first.

The file sits next to this Python (`sys.prefix`), which only dsxt's own installation uses; with a pip install
nobody writes it.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

NAME = "dsxt-exit"
STARTED = time.time()           # this process (the module is imported at start)


def exit_file() -> Path:
    return Path(sys.prefix) / NAME


def exit_requested(since: float = STARTED) -> bool:
    """True when the setup asked dsxt's processes started before it to end."""
    try:
        return exit_file().stat().st_mtime >= since - 1.0
    except OSError:
        return False


def watch_exit(every_s: float = 1.0, on_exit=None) -> threading.Thread:
    """A daemon thread: when the setup asks, run on_exit (best effort) and end this process."""
    def loop():
        while True:
            time.sleep(every_s)
            if exit_requested():
                try:
                    if on_exit:
                        on_exit()
                finally:
                    if sys.stderr:            # None under pythonw (the session, the windows at the PC)
                        sys.stderr.write("dsxt: ending, the setup is replacing dsxt's files\n")
                        sys.stderr.flush()
                    os._exit(0)
    t = threading.Thread(target=loop, name="dsxt-exit-watch", daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------- the MCP server outliving its connection
# The Claude app on the Mac starts dsxt-mcp over SSH. When the app quits or the connection drops, Windows' SSH server
# ends its own session process but not what it started, and the server's stdin does not always reach end of file:
# four dsxt-mcp.exe were found running on 2026-12-09 with the Claude app closed, holding the files pip had to replace.
# So the MCP server notes the processes above it when it starts (sshd's session, the shell, a launcher) and ends when
# any of them is gone.
def ancestors() -> list[tuple[int, float]]:
    """(pid, start time) of each process above this one, nearest first."""
    import psutil
    out, p = [], psutil.Process()
    try:
        for a in p.parents():
            out.append((a.pid, a.create_time()))
    except psutil.Error:
        pass
    return out


def gone(chain: list[tuple[int, float]]) -> tuple[int, float] | None:
    """The first process of chain that ended (its pid gone, or reused by a process started later)."""
    import psutil
    for pid, t0 in chain:
        try:
            if abs(psutil.Process(pid).create_time() - t0) > 1.0:
                return pid, t0
        except psutil.NoSuchProcess:
            return pid, t0
        except psutil.Error:
            continue                          # another user's or elevated: cannot tell, assume alive
    return None


def watch_parents(every_s: float = 5.0, on_gone=None, chain=None) -> threading.Thread | None:
    """A daemon thread: when a process above this one ends, run on_gone (best effort) and end this process."""
    try:
        chain = ancestors() if chain is None else chain
    except ImportError:
        return None
    if not chain:
        return None

    def loop():
        while True:
            time.sleep(every_s)
            g = gone(chain)
            if g:
                try:
                    if on_gone:
                        on_gone(g)
                finally:
                    if sys.stderr:
                        sys.stderr.write(f"dsxt: ending, the process that started this one (pid {g[0]}) ended\n")
                        sys.stderr.flush()
                    os._exit(0)
    t = threading.Thread(target=loop, name="dsxt-parent-watch", daemon=True)
    t.start()
    return t
