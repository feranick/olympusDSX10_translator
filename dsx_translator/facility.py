"""facility.py: dsxt on a shared facility PC, through labt (lab_translator), as ls6t and phnt.

dsxt describes itself once (`INSTRUMENT`) and labt does the rest: who is asking (single, admin, user), the admin's
policy and each account's limits, the usage log, the session (pairing, `/mcp` over HTTPS, the session window), the
admin page, labt-client.

  The facility folder   %ProgramData%\\dsxt (DSXT_FACILITY to choose another; none on other systems unless set),
                        active once `dsxt admin init` made facility.json. Then every account's dsxt reads the profile
                        there (a person reviewed it; users cannot change it) and takes the lock in its live\\ folder
                        (one request at a time, whoever's). Requests and results stay in each account's own output
                        folder; each account's bridge folder stays its own (the bridge runs in the desktop session of
                        the account logged in at the PC: DSX-BSW's).
  Limits                the profile's (a person reviewed them) are the instrument's own; the policy lowers them per
                        account (below). A request keeps the limits it was validated with for its whole run.
  The session           `dsxt session` with a facility folder: the bridge and labt's session window in one process
                        (the window shows the bridge, DSX-BSW, the request and the go-ahead). End session: the chat
                        loses access at once; a running request runs on and puts DSX-BSW back before the window and
                        the bridge close (2026-12-09).
  Admin requests        the admin's own chat entry (SSH, `dsxt-mcp`) reaches the admin's own bridge; while another
                        account has a session, its requests are refused with the reason (2026-12-09): end that
                        session from the admin page first.
"""
from __future__ import annotations

from lab_translator.facility import Facility
from lab_translator.instrument import Instrument, Limit

from . import __version__, config, profile

KINDS = ("image", "focus", "series", "calibration", "measure", "efi", "stack")
DEFAULT_KINDS = ("image", "series", "measure")          # no Z moves until an admin allows focus, efi or stack

LIMITS = [
    Limit("study_minutes_max", "longest study", "min", "study_minutes_max"),
    Limit("request_minutes_max", "longest request", "min", "request_minutes_max"),
    Limit("images_max", "most images in a request", "", "images_max", integer=True),
    Limit("z_travel_um", "farthest Z move from the operator's focus (autofocus, 3D)", "um", "z_travel_um"),
]


def _holder() -> dict | None:
    from . import lock
    h = lock.holder() or {}
    if not h.get("request") or not lock.alive(h):
        return None
    return {"request": h["request"], "user": h.get("user"), "since": h.get("since"), "pid": h.get("pid")}


def _cancel(request: str, by: str) -> dict:
    from . import api
    return api.cancel(request, by)


def _reach() -> dict:
    """Can this account reach DSX-BSW? Only the bridge in this account's desktop session can (the session window
    runs it); its heartbeat says."""
    from . import bridge_client
    hb = bridge_client.heartbeat()
    alive, why = bridge_client.alive(hb)
    if not alive:
        return {"ok": False, "error": why, "note": "The bridge is not serving DSX-BSW"}
    d = bridge_client.dsx_of(hb)
    if d and not d.get("running"):
        return {"ok": False, "error": d.get("why") or "DSX-BSW is not running", "note": "Start DSX-BSW"}
    return {"ok": True}


def _tools():
    from lab_translator.sessions import MCPTools
    from . import mcp_server
    return MCPTools(mcp_server.server, names=mcp_server.USER_TOOLS)


class _LazyTools:
    """The MCP server's tools, imported when a session first lists them (the mcp package only where it is used)."""

    def __init__(self):
        self._t = None

    def _get(self):
        if self._t is None:
            self._t = _tools()
        return self._t

    def list(self) -> list:
        out = []
        for t in self._get().list():
            if t.get("name") == "instrument":
                desc = ("status: the instrument as DSX-BSW shows it, read only (objective, stage XY and Z, view, "
                        "zoom, method, brightness, exposure, AUTO, ISO, live, Auto save, busy), a one-line summary, "
                        "summary.can_image and warnings. In a facility session only action 'status' answers.")
                out.append({**t, "description": desc})
                continue
            out.append(t)
        return out

    def call(self, name: str, args: dict) -> dict:
        return self._get().call(name, args)


INSTRUMENT = Instrument(
    tool="dsxt", title="the DSX", prefix="DSXT", port=8873, version=__version__,
    repo="https://github.com/feranick/olympusDSX10_translator",     # its releases hold labt-client-dsxt (labt .26)
    home=config.home, facility_dir=config.facility_dir,
    profile=profile.load, profile_path=config.profile_path,
    limits=LIMITS, kinds=KINDS, default_kinds=DEFAULT_KINDS,
    live_names=("lock.json", "lock.json.lock", "sim_lock.json", "sim_lock.json.lock"), usage_columns=("images",),
    init_skip=("bridge", "discovery", "session_window.json", "lock.json", "lock.json.lock"),     # a lock is not carried (labt .17
                                                                                # copies live names into live\)
    tools=_LazyTools(), instrument_name=lambda: "DSX10-UZH",
    lock_holder=_holder, cancel=_cancel, reach_check=_reach)
FAC = Facility(INSTRUMENT)


def with_instructions() -> Instrument:
    """INSTRUMENT with the MCP server's instructions (imported only where a session serves them)."""
    if not INSTRUMENT.instructions:
        from . import mcp_server
        INSTRUMENT.instructions = mcp_server.INSTRUCTIONS
    return INSTRUMENT


def active() -> bool:
    return FAC.active()


def session_window_open() -> bool:
    """A facility session's window is open on this PC (its process alive): it shows the request with STOP and the
    go-ahead's Yes / No, so dsxt opens no windows of its own beside it (2026-12-09, L7: a person pressed the small
    STOP window when they meant End session)."""
    from lab_translator.sessions import Files
    try:
        return FAC.active() and Files(FAC).current() is not None
    except Exception:  # noqa: BLE001 - in doubt, dsxt's own windows
        return False


def other_session() -> dict | None:
    """Another account's live session on this PC (admin requests are refused while one runs)."""
    from lab_translator.facility import norm
    from lab_translator.sessions import Files
    if not FAC.active():
        return None
    cur = Files(FAC).current()
    if cur and norm(cur.get("user")) != norm(FAC.access()["user"]):
        return cur
    return None
