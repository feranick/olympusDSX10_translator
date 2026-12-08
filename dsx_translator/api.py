"""api.py: one function per tool; the CLI and the MCP server are thin layers over these.

Phase 1 reads only: dsxt's status, the study format, validation with estimates, the instrument's state (through
the bridge), discovery and the profile.
"""
from __future__ import annotations

import platform
import sys
import time

from . import PHASE, PROTOCOL, __version__, bridge_client, config, format as fmt, plan, profile, store


def status() -> dict:
    prof = profile.load()
    hb = bridge_client.heartbeat()
    ok, why = bridge_client.alive(hb)
    bridge = {"alive": ok, "why": why, "folder": str(bridge_client.folder())}
    if hb.get("present"):
        bridge.update({k: hb.get(k) for k in ("version", "protocol", "mode", "pid", "state", "verb", "age_s")})
        if hb.get("protocol") not in (None, PROTOCOL):
            bridge["warning"] = f"the bridge speaks protocol {hb.get('protocol')}, this dsxt {PROTOCOL}: update both"
        elif hb.get("version") and hb.get("version") != __version__:
            bridge["warning"] = f"the bridge is dsxt {hb.get('version')}, this is {__version__}: restart the bridge"
        if ok:
            bridge["dsx"] = hb.get("dsx")
        elif hb.get("dsx"):  # a stopped heartbeat is history (B8): what it last saw, labelled with its age
            bridge["dsx_last_seen"] = {**hb["dsx"], "as_of_s_ago": hb.get("age_s")}
    return {"dsxt": __version__, "phase": PHASE, "protocol": PROTOCOL, "python": platform.python_version(),
            "platform": sys.platform, "settings": config.settings(),
            "profile": {"path": prof["path"], "exists": prof["exists"], "reviewed": prof["reviewed"],
                        "reviewed_on": prof["reviewed_on"], "problems": prof["problems"]},
            "bridge": bridge}


def study_format() -> dict:
    prof = profile.load()
    return {"format": fmt.describe(prof), "status": status()}


def validate(studies) -> dict:
    if not isinstance(studies, dict) or not studies:
        return {"ok": False, "errors": ["a request is {name: study, ...} with at least one study"]}
    prof = profile.load()
    out, total = {}, 0.0
    for name in fmt.order(studies):
        r = fmt.validate_study(name, studies[name], prof)
        if r["ok"]:
            r["estimate"] = plan.estimate(studies[name])
            m = r["estimate"].get("minutes")
            total += m or 0
            if m and m > prof["limits"]["study_minutes_max"]:
                r["ok"] = False
                r["errors"].append(f"estimated {m:.1f} min: over limits.study_minutes_max "
                                   f"({prof['limits']['study_minutes_max']}); split it")
            envmax = config.max_minutes_env()
            if m and envmax and m > envmax:
                r["ok"] = False
                r["errors"].append(f"estimated {m:.1f} min: over DSXT_MAX_MINUTES ({envmax:g})")
            if r["runs_from_phase"] > PHASE:
                r["warnings"].append(f"{r['kind']} runs from phase {r['runs_from_phase']} (this is phase {PHASE}): "
                                     "it validates now, it cannot run yet")
        out[name] = r
    return {"ok": all(r["ok"] for r in out.values()), "studies": out, "order": fmt.order(studies),
            "minutes": round(total, 2)}


def _warnings(res: dict, prof: dict) -> list[str]:
    w = []
    st, dsx = res.get("state") or {}, res.get("dsx") or {}
    if res.get("partial") and not (res.get("minimized") or dsx.get("minimized")):
        w.append("DSX-BSW answered with only part of its controls (busy): the state is incomplete; ask again")
    if res.get("minimized") or dsx.get("minimized"):
        w.append("DSX-BSW is minimized: restore its window (a minimized window shows almost none of its controls)")
    if st.get("tutorial_mode"):
        w.append("DSX-BSW is in Tutorial mode: switch it back to the normal mode")
    if dsx.get("version") and dsx["version"] not in prof["dsx"]["versions"]:
        w.append(f"DSX-BSW {dsx['version']} is not a version dsxt was tested on ({', '.join(prof['dsx']['versions'])}):"
                 " reading only")
    if st.get("cancel_buttons_on_screen"):
        w.append("DSX-BSW is busy: " + ", ".join(st["cancel_buttons_on_screen"]))
    seen = store.read("dsx_seen.json")
    if dsx.get("start_time") and seen.get("start_time") and abs(float(dsx["start_time"]) - float(seen["start_time"])) > 2:
        w.append("DSX-BSW restarted since dsxt last read it (" + time.strftime(
            "%Y-%m-%d %H:%M", time.localtime(float(dsx["start_time"]))) + "): its settings (Auto save among them) "
            "are back to DSX-BSW's own")
    if dsx.get("start_time"):
        store.write("dsx_seen.json", {"start_time": dsx["start_time"], "pid": dsx.get("pid"),
                                      "version": dsx.get("version"), "seen": round(time.time(), 3)})
    return w


def instrument(action: str = "status") -> dict:
    prof = profile.load()
    if action not in ("status", "discover"):
        return {"ok": False, "errors": [f"action {action!r}: status or discover"]}
    try:
        if action == "status":
            res = bridge_client.call("state", timeout_s=60)
        else:
            path = config.discovery_dir() / f"discovery_{time.strftime('%Y%m%d_%H%M%S')}.json"
            res = bridge_client.call("discover", {"save": str(path)}, timeout_s=120)
            disc = store.read_json(path)
            disc["saved"] = str(path)                 # the proposal names the discovery it came from
            proposal = profile.propose(disc)
            ppath = store.write_json(config.home() / "profile.proposed.json",
                                     {k: v for k, v in proposal.items() if k not in ("path", "exists", "problems")})
            res["proposal"] = {"path": str(ppath), "notes": proposal.get("notes"),
                               "next": f"review it, then: dsxt profile import {ppath}"}
    except bridge_client.BridgeError as ex:
        return {"ok": False, "errors": [str(ex)], "bridge": status()["bridge"]}
    st = res.get("state") or {}
    dsx = res.get("dsx") or {}
    warnings = _warnings(res, prof)
    can_image = bool(dsx.get("reachable") and not dsx.get("minimized") and not res.get("minimized")
                     and not res.get("partial")
                     and not st.get("tutorial_mode") and not st.get("cancel_buttons_on_screen"))
    out = {"ok": True, "line": res.get("line"), "state": st, "dsx": dsx,
           "summary": {"can_image": can_image, "live": st.get("live"),
                       "autosave": st.get("autosave") or {"on": None, "why": "unknown: DSX-BSW builds its Auto save "
                                                          "panel only when it is first opened (after a restart it "
                                                          "is not built); dsxt sets it itself before capturing "
                                                          "(phase 2)"},
                       "profile_reviewed": prof["reviewed"]},
           "warnings": warnings, "read": {"controls": res.get("controls"), "seconds": res.get("read_s"),
                                          "reads": res.get("reads"), "partial": res.get("partial")}}
    for k in ("saved", "proposal"):
        if k in res:
            out[k] = res[k]
    return out


def profile_show() -> dict:
    return profile.load()


def profile_default() -> dict:
    p = profile.save(profile.default())
    return {"ok": True, "saved": str(p), "note": "the built-in defaults, not reviewed"}
