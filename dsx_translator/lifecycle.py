"""lifecycle.py: dsxt's processes ending when they should, through labt's (its first version was dsxt's own).

- The installer's request: the setup writes `<this Python's folder>\\dsxt-exit` and every long-running dsxt process
  started before it ends by itself within a second or two (`watch_exit`): the bridge (its heartbeat says stopped),
  the MCP server, the session window, the windows at the PC. A runner does not just end: `steps.Run.check_stop`
  treats the file as STOP, so the request stops between steps and puts the set-up back first.
- The MCP server outliving its SSH connection (2026-12-09: four dsxt-mcp.exe found running with the Claude app
  closed, holding the files pip had to replace): `watch_parents` ends it when a process above it is gone.
"""
from __future__ import annotations

from lab_translator.lifecycle import STARTED, Lifecycle

LIFE = Lifecycle("dsxt")
NAME = "dsxt-exit"


def exit_file():
    return LIFE.exit_file()


def exit_requested(since: float = STARTED) -> bool:
    return LIFE.exit_requested(since)


def watch_exit(every_s: float = 1.0, on_exit=None):
    return LIFE.watch_exit(every_s, on_exit)


ancestors = Lifecycle.ancestors
gone = Lifecycle.gone


def watch_parents(every_s: float = 5.0, on_gone=None, chain=None):
    return LIFE.watch_parents(every_s, on_gone, chain)
