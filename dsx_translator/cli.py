"""cli.py: the `dsxt` command.

  dsxt status                         versions, settings, profile, the bridge (JSON)
  dsxt format                         the study format with this instrument's choices and limits
  dsxt validate FILE|-                {name: study} checked, with estimates; exit 1 if any fails
  dsxt instrument status [--line]     the instrument as DSX-BSW shows it (through the bridge), read only
  dsxt instrument discover            the same plus every control, saved, and a profile proposal
  dsxt profile show|default|propose [DISCOVERY]|import FILE|set KEY VALUE
  dsxt bridge [--sim] [--folder DIR]  run the bridge here: in the desktop session where DSX-BSW runs
  dsxt bridge status|ping             the bridge's heartbeat; one round trip
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from . import __version__, api, bridge, bridge_client, config, profile, store


def _out(obj) -> None:
    print(json.dumps(obj, indent=1, ensure_ascii=False, default=str))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # UTF-8 always: over SSH Windows gives Python its ANSI code page, which has no "\u03bc" (B4 showed "?m")
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(prog="dsxt", description="dsxt: studies (JSON) -> an Olympus DSX1000 through "
                                                          "DSX-BSW. Phase 1: reading.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("format")
    p = sub.add_parser("validate")
    p.add_argument("file", help="a JSON file with {name: study}, or - for stdin")
    p = sub.add_parser("instrument")
    p.add_argument("action", choices=["status", "discover"])
    p.add_argument("--line", action="store_true", help="only the one-line state")
    p = sub.add_parser("profile")
    p.add_argument("action", choices=["show", "default", "propose", "import", "set"])
    p.add_argument("args", nargs="*")
    p = sub.add_parser("bridge")
    p.add_argument("action", nargs="?", default="serve", choices=["serve", "status", "ping"])
    p.add_argument("--sim", action="store_true", help="answer from the simulator (any OS)")
    p.add_argument("--folder", help="the bridge's folder (default DSXT_BRIDGE_DIR)")
    a = ap.parse_args(argv)

    if a.cmd == "status":
        _out(api.status())
    elif a.cmd == "format":
        _out(api.study_format())
    elif a.cmd == "validate":
        text = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
        try:
            studies = json.loads(text)
        except ValueError as ex:
            _out({"ok": False, "errors": [f"not JSON: {ex}"]})
            return 1
        r = api.validate(studies)
        _out(r)
        return 0 if r["ok"] else 1
    elif a.cmd == "instrument":
        r = api.instrument(a.action)
        if a.line and r.get("ok"):
            print(r["line"])
            for w in r["warnings"]:
                print("warning:", w)
        else:
            _out(r)
        return 0 if r.get("ok") else 1
    elif a.cmd == "profile":
        if a.action == "show":
            _out(api.profile_show())
        elif a.action == "default":
            _out(api.profile_default())
        elif a.action == "propose":
            if a.args:
                disc = store.read_json(Path(a.args[0]))
            else:
                found = sorted(config.discovery_dir().glob("discovery_*.json"))
                if not found:
                    _out({"ok": False, "errors": ["no discovery yet: dsxt instrument discover"]})
                    return 1
                disc = store.read_json(found[-1])
            prop = profile.propose(disc)
            p = store.write_json(config.home() / "profile.proposed.json", prop)
            _out({"ok": True, "saved": str(p), "notes": prop.get("notes"),
                  "next": f"review it, then: dsxt profile import {p}"})
        elif a.action == "import":
            if len(a.args) != 1:
                _out({"ok": False, "errors": ["dsxt profile import FILE"]})
                return 1
            r = profile.import_(Path(a.args[0]), who=getpass.getuser())
            _out(r)
            return 0 if r["ok"] else 1
        elif a.action == "set":
            if len(a.args) != 2:
                _out({"ok": False, "errors": ["dsxt profile set KEY VALUE (e.g. limits.z_travel_um 2000)"]})
                return 1
            r = profile.set_value(a.args[0], a.args[1])
            _out(r)
            return 0 if r["ok"] else 1
    elif a.cmd == "bridge":
        folder = Path(a.folder) if a.folder else None
        if a.action == "serve":
            return bridge.main_serve(sim=True if a.sim else None, folder=folder)
        if a.action == "status":
            hb = bridge_client.heartbeat(folder)
            ok, why = bridge_client.alive(hb)
            _out({"alive": ok, "why": why, "heartbeat": hb})
            return 0 if ok else 1
        try:
            _out(bridge_client.call("ping", d=folder, timeout_s=15))
        except bridge_client.BridgeError as ex:
            _out({"ok": False, "errors": [str(ex)]})
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
