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
