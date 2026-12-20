"""mcp_server.py: the MCP server: lets LLM-based tools run an Olympus DSX1000's studies.

Tools (JSON), phase 3:
  study_format      the study format, this instrument's choices and limits, dsxt's status. Read it first.
  validate_studies  static checks of {name: study} with time estimates (fix every error)
  run_studies       validate and start a request (its own process); returns within ~40 s
  study_status      progress or results; awaiting_confirmation when the go-ahead waits
  confirm           the person's own go-ahead answer (only when the instrument allows answers from the chat)
  cancel            STOP
  jobs              recent requests, who holds the instrument
  get_image         a study's image (PNG) to look at; a stack's height map or all-in-focus image
  get_file          a result's file as text: its interactive plot page (plot_file), a .csv or .json
  reconstruct       a stack study's reconstruction again with other settings (no instrument)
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

from . import __version__, api

try:  # MCP Python SDK 2.x
    from mcp.server.mcpserver import Image, MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # 1.x
    from mcp.server.fastmcp import FastMCP as _Server, Image
    from mcp.server.fastmcp.exceptions import ToolError

INSTRUCTIONS = """dsxt (olympusDSX10_translator) runs studies on an Olympus / Evident DSX1000 digital microscope
(DSX10-UZH) through DSX-BSW's user interface, by way of the dsxt bridge in the desktop session at the instrument PC.
Kinds that run: `image` (a 2D image at the current spot: zoom, method, brightness, exposure set as asked, optionally
DSX-BSW's autofocus first; the .dsx with its own record of the conditions, and a PNG); `focus` (DSX-BSW's
autofocus); `series` (images at the spot over time: each one's drift from the first in um and its brightness);
`calibration` (um per pixel at each zoom position from a stage micrometer's lines, against the file's own pixel
size and the profile's table: a finding, nothing is changed); `measure` (distances or an area on a finished
request's image from points you give as fractions of the image; no instrument). The stage is never moved in XY.
`efi` (DSX-BSW's 3D acquisition at the spot: moves Z through range_um, centred on the focus by default; the operator's
go-ahead first; the height map's statistics in um and a PNG of it). `stack` (dsxt's own 3D at the spot: images at Z
steps made with DSX-BSW's focus buttons, Z put back after; the operator's go-ahead first; dsxt reconstructs a height
map in um above the lowest slice and an all-in-focus image, with an interactive map page). `move` and `panorama` validate but cannot run yet
(study_format says what they wait for): say so if asked.
For `measure`, look at the image (get_image) to place the points; say they are your placement.

Only these tools reach the instrument. Never use scripts, shell commands, UI automation or DSX-BSW's files
yourself: they bypass dsxt's checks and the operator. If no tool does it, say so; do not look for a way.

Workflow: study_format once; instrument status (summary.can_image, warnings: report them); write {name: study};
validate_studies and fix every error (each says the fix); run_studies; study_status(request, wait_s=40) until it
ends. Report each study's `reliable` and, when false, `unreliable_because` word for word; show images with
get_image when the person wants to see them (a file's `index` is get_image's, also when the files list is
compacted).

Reporting: each value by itself, as returned, under its own name and unit: no link between two values, no cause,
no "as expected" or "normal", no step in DSX-BSW that an answer does not give (every instrument and study_status
answer repeats this in `reporting`: follow it). An error or a refusal: dsxt's words, as returned; do not guess its
cause.
compacted in an answer: those lists are evenly spaced items of longer ones (shown of how many, the first and the
last among them), the full data in the request's results on the instrument PC: never present them as every value,
nor compute a result from them as if complete.

Plot pages: a result's plot_file is an interactive page dsxt wrote of that result, its data whole (a stack's height
map: hover for x, y and height, zoom, the colour scale's range, contours, the CSV). When a result has one, offer it;
to show it, get_file(request, plot_file) and give the person the page exactly as returned (in the Claude app: an
artifact of that HTML). Do not draw a plot of these data of your own in its place, and never change the page: not a
number, a label or its script. The page checks its own data and says when they differ from what dsxt wrote.
A stack's heights come from dsxt's own reconstruction, not from DSX-BSW: say so, with its `about` when you report them;
reconstruct computes them again with other settings (window_px, tilt) when the person asks.
Lighting: when a result's warnings say that much of the image gave nothing to measure (image.contrast), tell the person
in its words which lighting or setting to try (MIX or DF for paper-like surfaces under BF, BF or MIX for smooth ones
in DF), and offer the study again with that setup.method; do not change the lighting without their word.

The go-ahead: autofocus, efi and stack move Z, so a person must approve them first. When study_status shows
awaiting_confirmation, show its question word for word and say where it can be answered (answer_in). Call confirm
only with the person's own answer, never your own, and only if answer_in lists the chat. STOP: cancel, at once,
whenever the person asks; never ask "are you sure" first.

Limits come from the profile a person reviewed; you cannot change them: give the person the command (dsxt profile
set KEY VALUE). On a shared facility PC (a session paired through labt-client) the limits are this account's, set by
the instrument's admin: a refusal says so and whom to ask; never suggest a way around it. Units: um, ms, s. If the bridge is not running, say what the error says (start it at the instrument
PC, in the desktop session where DSX-BSW runs); do not try to start it yourself. Past ~5 minutes of polling, say
when the request should finish and stop polling."""

try:  # serverInfo.version: dsxt's own (labt 2026.12.18.1's template: it was "")
    server = _Server("dsx-translator", instructions=INSTRUCTIONS, version=__version__)
except TypeError:  # SDK 1.x: FastMCP takes no version; its low-level server does (else it gives mcp's own)
    server = _Server("dsx-translator", instructions=INSTRUCTIONS)
    server._mcp_server.version = __version__
# what a facility user's session serves (labt.sessions.MCPTools): every tool; instrument's discover answers admins only
USER_TOOLS = ("study_format", "validate_studies", "instrument", "run_studies", "study_status", "confirm", "cancel",
              "jobs", "get_image", "get_file", "reconstruct")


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


WHOLE_IN_CHAT = ("checks_failed", "unreliable_because", "warnings", "restored", "errors", "order", "studies",
                 "answer_in", "results.*.calibration.rows")


def _compacted(out: dict) -> dict:
    """Long lists (e.g. a 100-frame series or a large stack's slices and files) cut to 30 evenly spaced items,
    said in `compacted` (labt's compact); the full data stays in the request's folder and in the CLI's answer."""
    from lab_translator import compact
    from . import requests
    full_in = out.get("folder") if isinstance(out, dict) else None
    if not full_in and isinstance(out, dict) and out.get("request"):
        f = requests.find(out["request"])
        full_in = str(f) if f else None
    return compact.answer(out, full_in=full_in, keep=WHOLE_IN_CHAT)


def wait_cap(limit: float) -> float:
    """In a facility session a tool answers within labt's TOOL_WAIT_S (labt-client gives up after 70 s); over SSH,
    dsxt's own limit."""
    try:
        from lab_translator import sessions
        return min(limit, sessions.TOOL_WAIT_S) if sessions.active() is not None else limit
    except ImportError:
        return limit


@tool
def study_format(kind: str = "") -> dict:
    """The study format (kinds with the phase that runs them, blocks with types and help, conventions, an
    example), this instrument's choices and limits from its profile, and dsxt's status (version, phase, mode,
    profile reviewed, the bridge alive). Optional kind (e.g. 'image' or 'image,efi') returns only those kinds
    and their blocks."""
    return api.study_format(kind=kind or None)


@tool
def validate_studies(studies: dict) -> dict:
    """Static checks of {name: study}: {studies: {name: {ok, kind, errors (each says the fix), warnings,
    estimate (minutes, parts, which timings are assumed), runs_from_phase}}, order, minutes}."""
    return api.validate_request(studies)


@tool
def instrument(action: str = "status", verbose: bool = False) -> dict:
    """status: the instrument as DSX-BSW shows it, read only (objective, stage XY and Z, view, zoom, method,
    brightness, exposure, AUTO, ISO, live, Auto save, busy), a one-line summary, summary.can_image and warnings
    (verbose: true includes raw UIA control maps). discover: the same plus every control saved and a profile
    proposal for a person to review (it does not change the profile in use)."""
    return api.instrument(action, verbose=verbose)


@tool
def run_studies(studies: dict, wait_s: float = 40) -> dict:
    """Validate {name: study} and start the request in its own process; returns within wait_s (<= 45) with the
    request id and its progress (or awaiting_confirmation, or the refusal with every error)."""
    return _compacted(api.run_studies(studies, wait_s=min(float(wait_s), wait_cap(45)), by="chat"))


@tool
def study_status(request: str, wait_s: float = 40) -> dict:
    """Progress (state, stage, study i of n, eta_s) or, once it ended, results per study (reliable,
    unreliable_because, setup read back, files with their recorded conditions, focus) and what was restored.
    awaiting_confirmation when the go-ahead waits. Waits up to wait_s (<= 50) for a change."""
    return _compacted(api.study_status(request, wait_s=min(float(wait_s), wait_cap(50))))


@tool
def confirm(request: str, answer: str, question_id: str = "") -> dict:
    """The person's own answer (yes or no) to the go-ahead question, only when the instrument allows answers from
    the chat (awaiting_confirmation.answer_in lists the chat). Show the person the question word for word and call
    this only with the answer they gave: never answer for the person. In a facility session: this account's
    requests only."""
    return api.confirm(request, answer, question_id or None, by="chat")


@tool
def cancel(request: str) -> dict:
    """STOP a request: it stops between steps, puts DSX-BSW's set-up back as it found it and keeps the partial
    results. No question first."""
    return api.cancel(request, by="the chat (cancel)")


@tool
def jobs() -> dict:
    """Recent requests (state, who, studies) and who holds the instrument."""
    return api.jobs()


@tool
def get_image(request: str, study: str, index: int = 0, height: bool = False, focused: bool = False):
    """A study's image (its PNG preview; index among the study's captures) to look at; height: true for an efi or
    stack study's height map instead (bright is high; red: no height found); focused: true for a stack study's
    all-in-focus image. A capture's PNG needs images: true in the study."""
    r = api.get_image(request, study, index, height, focused)
    if not r.get("ok"):
        raise ToolError("; ".join(r["errors"]))
    with open(r["path"], "rb") as fh:
        return Image(data=fh.read(), format="png")


@tool
def get_file(request: str, path: str) -> dict:
    """A file of a request's results, whole, as text: the interactive plot page a result names as plot_file (show it
    exactly as returned), or a .csv / .json of the request. Only that request's own files; on a shared PC, only your
    own requests'."""
    return api.get_file(request, path)


@tool
def reconstruct(request: str, study: str, window_px: int | None = None, tilt: bool | None = None,
                align: bool | None = None, compare: str | None = None) -> dict:
    """A finished stack study's height map and all-in-focus image computed again from its saved slices, with other
    settings: window_px (odd 3..41, larger smoother; default 21), tilt (true: the best-fit plane removed), align;
    compare: an efi study of the same request on the same field (DSX-BSW's height map against dsxt's: the
    differences in um). No instrument; its plot page and pictures are written again."""
    return _compacted(api.reconstruct(request, study, window_px=window_px, tilt=tilt, align=align, compare=compare))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="dsxt-mcp")
    ap.add_argument("--http", type=int, help="serve Streamable HTTP on this port instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args(argv)
    from . import lifecycle
    lifecycle.watch_exit()                      # the setup's request to end (it may not see this process)
    if a.http:
        server.settings.host, server.settings.port = a.host, a.http
        server.run(transport="streamable-http")
    else:
        lifecycle.watch_parents()               # over SSH: end with the connection that started it
        server.run()


if __name__ == "__main__":
    main()
