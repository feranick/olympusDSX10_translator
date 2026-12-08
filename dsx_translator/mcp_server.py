"""mcp_server.py: the MCP server: lets LLM-based tools read an Olympus DSX1000 and prepare its studies.

Tools (JSON), phase 1:
  study_format      the study format, this instrument's choices and limits, dsxt's status. Read it first.
  validate_studies  static checks of {name: study} with time estimates (fix every error)
  instrument        status: the instrument as DSX-BSW shows it (read only); discover: every control, saved, and
                    a profile proposal for a person to review

Run:  dsxt-mcp            (stdio, what a chat app starts; over SSH too: the bridge is a separate process)
      dsxt-mcp --http 8773 [--host 127.0.0.1]
Needs the MCP Python SDK: pip install "mcp>=1.2".
"""
from __future__ import annotations

import argparse
import functools
import inspect

from . import api

try:  # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # 1.x
    from mcp.server.fastmcp import FastMCP as _Server
    from mcp.server.fastmcp.exceptions import ToolError

INSTRUCTIONS = """dsxt (olympusDSX10_translator) reads an Olympus / Evident DSX1000 digital microscope (DSX10-UZH)
through DSX-BSW's user interface, by way of the dsxt bridge running in the desktop session at the instrument PC.
This is phase 1: it reads only. It reports the instrument's state (objective, stage XY and Z in um, field of view,
zoom, observation method, brightness, exposure and AUTO, ISO, live, Auto save, busy), discovers DSX-BSW's controls
for a profile a person reviews, and checks studies (image, focus; efi, series, move, panorama, calibration, measure
later) with time estimates. Nothing is acquired, set or moved in this phase: say so if asked.
Only these tools reach the instrument. Never use scripts, shell commands, UI automation or DSX-BSW's files
yourself: they bypass dsxt's checks and the operator. If no tool does it, say so; do not look for a way.
Workflow: study_format once; instrument status (summary.can_image, warnings: report them); write {name: study};
validate_studies and fix every error (each says the fix).
If the bridge is not running, say what the error says (start it at the instrument PC, in the desktop session where
DSX-BSW runs); do not try to start it yourself.
Limits come from the profile a person reviewed; the LLM cannot change them: give the person the command (dsxt
profile set KEY VALUE). Units: um, ms, s. Exposure in a study is DSX-BSW's slider position or "auto"."""

server = _Server("dsx-translator", instructions=INSTRUCTIONS)


def _errors_said(fn):
    """A tool's failure with its text (SDK 2.x otherwise answers 'Error executing tool X' only)."""
    @functools.wraps(fn)
    def wrapper(*a, **k):
        try:
            return fn(*a, **k)
        except ToolError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"{fn.__name__} failed: {type(exc).__name__}: {exc}"[:2000]) from exc
    assert not inspect.iscoroutinefunction(fn)
    return wrapper


def tool(fn):
    return server.tool()(_errors_said(fn))


@tool
def study_format() -> dict:
    """The study format (kinds with the phase that runs them, blocks with types and help, conventions, an
    example), this instrument's choices and limits from its profile, and dsxt's status (version, phase, mode,
    profile reviewed, the bridge alive)."""
    return api.study_format()


@tool
def validate_studies(studies: dict) -> dict:
    """Static checks of {name: study}: {studies: {name: {ok, kind, errors (each says the fix), warnings,
    estimate (minutes, parts, which timings are assumed), runs_from_phase}}, order, minutes}."""
    return api.validate(studies)


@tool
def instrument(action: str = "status") -> dict:
    """status: the instrument as DSX-BSW shows it, read only (objective, stage XY and Z, view, zoom, method,
    brightness, exposure, AUTO, ISO, live, Auto save, busy), a one-line summary, summary.can_image and warnings.
    discover: the same plus every control saved and a profile proposal for a person to review (it does not change
    the profile in use)."""
    return api.instrument(action)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="dsxt-mcp")
    ap.add_argument("--http", type=int, help="serve Streamable HTTP on this port instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args(argv)
    if a.http:
        server.settings.host, server.settings.port = a.host, a.http
        server.run(transport="streamable-http")
    else:
        server.run()


if __name__ == "__main__":
    main()
