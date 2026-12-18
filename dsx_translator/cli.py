"""cli.py: the `dsxt` command. One small function per command, found through COMMANDS.

  dsxt status                         versions, settings, profile, the bridge (JSON)
  dsxt format                         the study format with this instrument's choices and limits
  dsxt validate FILE|-                {name: study} checked, with estimates; exit 1 if any fails
  dsxt run FILE|- [--wait S]          validate and start a request (its own runner process)
  dsxt study-status REQUEST [--wait S]  progress or results
  dsxt confirm REQUEST yes|no         the go-ahead, typed by a person (at the PC or over SSH)
  dsxt cancel REQUEST                 STOP
  dsxt jobs                           recent requests and who holds the instrument
  dsxt instrument status [--line]     the instrument as DSX-BSW shows it (through the bridge), read only
  dsxt instrument discover            the same plus every control, saved, and a profile proposal
  dsxt profile show|default|propose [DISCOVERY]|import FILE|set KEY VALUE
  dsxt session [--sim] [--minimized]  the bridge in a window, where DSX-BSW runs (Start > dsxt > dsxt session)
  dsxt bridge [--sim] [--folder DIR]  the same bridge in this console instead (Ctrl+C ends it)
  dsxt bridge status|ping|timing      the bridge's heartbeat; one round trip; how long DSX-BSW takes to read
  dsxt admin [--ssh USER@PC]          the facility's admin page (labt), in this computer's browser
  dsxt admin init [--from DIR]        make the facility folder (an elevated Administrator, once)
  dsxt admin-feed                     (internal) what `dsxt admin --ssh` reads over SSH
  dsxt run-request FOLDER             (internal) the runner of one request
  dsxt window ask|stop FOLDER         (internal) the go-ahead / STOP window at the PC
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from . import __version__


def _out(obj) -> int:
    print(json.dumps(obj, indent=1, ensure_ascii=False, default=str))
    return 0 if not isinstance(obj, dict) or obj.get("ok", True) else 1


def _studies(file: str):
    text = sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8")
    return json.loads(text)


# ================================================================ commands
def cmd_status(a):
    from . import api
    return _out(api.status())


def cmd_format(a):
    from . import api
    return _out(api.study_format())


def cmd_validate(a):
    from . import api
    try:
        return _out(api.validate(_studies(a.file)))
    except ValueError as ex:
        return _out({"ok": False, "errors": [f"not JSON: {ex}"]})


def cmd_run(a):
    from . import api
    try:
        return _out(api.run_studies(_studies(a.file), wait_s=a.wait, by="cli"))
    except ValueError as ex:
        return _out({"ok": False, "errors": [f"not JSON: {ex}"]})


def cmd_study_status(a):
    from . import api
    return _out(api.study_status(a.request, wait_s=a.wait))


def cmd_confirm(a):
    from . import api
    return _out(api.confirm(a.request, a.answer, by="cli"))


def cmd_cancel(a):
    from . import api
    return _out(api.cancel(a.request, by="dsxt cancel"))


def cmd_reconstruct(a):
    from . import api
    return _out(api.reconstruct(a.request, a.study, window_px=a.window, tilt=a.tilt, align=a.align,
                                min_ratio=a.min_ratio, compare=a.compare))


def cmd_jobs(a):
    from . import api
    return _out(api.jobs())


def cmd_instrument(a):
    from . import api
    r = api.instrument(a.action)
    if not (a.line and r.get("ok")):
        return _out(r)
    print(r["line"])
    for w in r["warnings"]:
        print("warning:", w)
    return 0


def _profile_propose(args):
    from . import config, profile, store
    if args:
        disc = store.read_json(Path(args[0]))
    else:
        found = sorted(config.discovery_dir().glob("discovery_*.json"))
        if not found:
            return {"ok": False, "errors": ["no discovery yet: dsxt instrument discover"]}
        disc = store.read_json(found[-1])
    prop = profile.propose(disc)
    p = store.write_json(config.home() / "profile.proposed.json", prop)
    return {"ok": True, "saved": str(p), "notes": prop.get("notes"), "next": f"review it, then: dsxt profile import {p}"}


def _profile_import(args):
    from . import profile
    if len(args) != 1:
        return {"ok": False, "errors": ["dsxt profile import FILE"]}
    return profile.import_(Path(args[0]), who=getpass.getuser())


def _profile_set(args):
    from . import profile
    if len(args) != 2:
        return {"ok": False, "errors": ["dsxt profile set KEY VALUE (e.g. limits.z_travel_um 3000)"]}
    return profile.set_value(args[0], args[1])


def _profile_show(args):
    from . import api
    return api.profile_show()


def _profile_default(args):
    from . import api
    return api.profile_default()


PROFILE = {"show": _profile_show, "default": _profile_default,
           "propose": _profile_propose, "import": _profile_import, "set": _profile_set}


def cmd_profile(a):
    return _out(PROFILE[a.action](a.args))


def _bridge_status(folder):
    from . import bridge_client
    hb = bridge_client.heartbeat(folder)
    ok, why = bridge_client.alive(hb, folder)
    _out({"alive": ok, "why": why, "heartbeat": hb})
    return 0 if ok else 1


def _bridge_ping(folder):
    from . import bridge_client
    try:
        return _out(bridge_client.call("ping", d=folder, timeout_s=15))
    except bridge_client.BridgeError as ex:
        return _out({"ok": False, "errors": [str(ex)]})


def _bridge_timing(folder):
    from . import bridge_client
    try:
        return _out(bridge_client.call("timing", d=folder, timeout_s=130))
    except bridge_client.BridgeError as ex:
        return _out({"ok": False, "errors": [str(ex)]})


BRIDGE = {"status": _bridge_status, "ping": _bridge_ping, "timing": _bridge_timing}


def cmd_bridge(a):
    folder = Path(a.folder) if a.folder else None
    if a.action == "serve":
        from . import bridge
        return bridge.main_serve(sim=True if a.sim else None, folder=folder)
    return BRIDGE[a.action](folder)


def cmd_session(a):
    from . import session
    return session.main(sim=True if a.sim else None, minimized=a.minimized, close_after=a.close_after)


def _session_args(p):
    p.add_argument("--sim", action="store_true", help="the simulator (any OS)")
    p.add_argument("--minimized", action="store_true", help="start with the window minimized (at log-in)")
    p.add_argument("--close-after", type=float, help="end the session after this many seconds (tests)")


def cmd_admin(a):
    from lab_translator import adminpanel, tls
    from .facility import FAC
    if a.action == "init":
        try:
            return _out({"ok": True, **FAC.init(Path(a.copy_from) if a.copy_from else None,
                                                make_cert=lambda d: tls.ensure_cert(d, "dsxt"))})
        except (PermissionError, RuntimeError) as ex:
            return _out({"ok": False, "errors": [str(ex)]})
    return adminpanel.main(FAC, ssh=a.ssh, port=a.port, open_browser=not a.no_browser)


def _admin_args(p):
    p.add_argument("action", nargs="?", default="page", choices=["page", "init"])
    p.add_argument("--ssh", help="USER@PC: the instrument PC's page from this computer, over SSH")
    p.add_argument("--port", type=int, default=0, help="the page's local port (default: any free one)")
    p.add_argument("--no-browser", action="store_true", help="print the address only")
    p.add_argument("--from", dest="copy_from", help="init: the folder to copy (default this account's DSXT_HOME)")


def cmd_admin_feed(a):
    from lab_translator import adminpanel
    from .facility import FAC
    return adminpanel.feed(adminpanel.Local(FAC))


def cmd_run_request(a):
    from . import runner
    st = runner.run(Path(a.folder))
    return 0 if st.get("state") == "finished" else 1


def cmd_window(a):
    from . import window
    return window.main([a.kind, a.folder])


# ================================================================ the table: command -> (arguments, function)
def _file(p):
    p.add_argument("file", help="a JSON file with {name: study}, or - for stdin")


def _request(p, wait=False):
    p.add_argument("request", help="the request id (run_studies / dsxt run / dsxt jobs give it)")
    if wait:
        p.add_argument("--wait", type=float, default=0, help="seconds to wait for it to end or ask (<= 50)")


def _run_args(p):
    _file(p)
    p.add_argument("--wait", type=float, default=20, help="seconds to wait for progress before returning")


def _confirm_args(p):
    _request(p)
    p.add_argument("answer", choices=["yes", "no"])


def _instrument_args(p):
    p.add_argument("action", choices=["status", "discover"])
    p.add_argument("--line", action="store_true", help="only the one-line state")


def _profile_args(p):
    p.add_argument("action", choices=list(PROFILE))
    p.add_argument("args", nargs="*")


def _bridge_args(p):
    p.add_argument("action", nargs="?", default="serve", choices=["serve", "status", "ping", "timing"])
    p.add_argument("--sim", action="store_true", help="answer from the simulator (any OS)")
    p.add_argument("--folder", help="the bridge's folder (default DSXT_BRIDGE_DIR)")


def _reconstruct_args(p):
    p.add_argument("request")
    p.add_argument("study", help="a stack study of the request")
    p.add_argument("--window", type=int, help="the sharpness window, pixels (odd, 3..41; default as before, 21)")
    p.add_argument("--tilt", action=argparse.BooleanOptionalAction, default=None,
                   help="remove the best-fit plane (--no-tilt keeps it)")
    p.add_argument("--align", action=argparse.BooleanOptionalAction, default=None,
                   help="line the slices up first (default on)")
    p.add_argument("--min-ratio", type=float, help="how clear a focus must be to give a height (default 1.3)")
    p.add_argument("--compare", help="an efi study of the same request on the same field: the two height maps compared")


def _window_args(p):
    p.add_argument("kind", choices=["ask", "stop"])
    p.add_argument("folder")


COMMANDS = {
    "status": (None, cmd_status), "format": (None, cmd_format), "validate": (_file, cmd_validate),
    "run": (_run_args, cmd_run), "study-status": (lambda p: _request(p, wait=True), cmd_study_status),
    "confirm": (_confirm_args, cmd_confirm), "cancel": (_request, cmd_cancel), "jobs": (None, cmd_jobs),
    "reconstruct": (_reconstruct_args, cmd_reconstruct),
    "instrument": (_instrument_args, cmd_instrument), "profile": (_profile_args, cmd_profile),
    "bridge": (_bridge_args, cmd_bridge), "run-request": (lambda p: p.add_argument("folder"), cmd_run_request),
    "window": (_window_args, cmd_window), "session": (_session_args, cmd_session),
    "admin": (_admin_args, cmd_admin), "admin-feed": (None, cmd_admin_feed),
}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="dsxt", description="dsxt: studies (JSON) -> an Olympus DSX1000 through "
                                                          "DSX-BSW. Phase 3: images, focus, 3D, focus stacks, series, calibration, "
                                                          "measure.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, (args, _) in COMMANDS.items():
        p = sub.add_parser(name)
        if args:
            args(p)
    return ap


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # UTF-8 always: over SSH Windows gives Python its ANSI code page, which has no "μ" (B4 showed "?m")
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    a = parser().parse_args(argv)
    return COMMANDS[a.cmd][1](a)


if __name__ == "__main__":
    sys.exit(main())
