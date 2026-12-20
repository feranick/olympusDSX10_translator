"""api.py: one function per tool; the CLI and the MCP server are thin layers over these.

Phase 1 reads only: dsxt's status, the study format, validation with estimates, the instrument's state (through
the bridge), discovery and the profile.
"""
from __future__ import annotations

import platform
import sys
import threading
import time
from pathlib import Path

from . import (PHASE, PROTOCOL, __version__, bridge_client, config, format as fmt, goahead, lock,
               plan, profile, requests, store)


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
        dsx = bridge_client.dsx_of(hb)
        if ok:
            bridge["dsx"] = dsx
        elif dsx:  # a stopped heartbeat is history (B8): what it last saw, labelled with its age
            bridge["dsx_last_seen"] = {**dsx, "as_of_s_ago": hb.get("age_s")}
    return {"dsxt": __version__, "phase": PHASE, "protocol": PROTOCOL, "python": platform.python_version(),
            "platform": sys.platform, "settings": config.settings(),
            "profile": {"path": prof["path"], "exists": prof["exists"], "reviewed": prof["reviewed"],
                        "reviewed_on": prof["reviewed_on"], "problems": prof["problems"]},
            "bridge": bridge, "facility": _facility().status(), "labt": _labt_version()}


def _labt_version() -> str:
    from lab_translator import __version__ as v
    return v


REPORTING = ("dsxt's own judgements (`reliable`, `unreliable_because`, `warnings`, `about`) are its text: "
             "quote them, and add none of your own about DSX-BSW, the optics or the sample.")


def _reporting_note() -> str:
    from lab_translator import reporting
    return reporting.note(REPORTING)


def study_format(kind: str | None = None) -> dict:
    fr = _facility().for_request({})                    # a facility user's: the account's limits & allowed kinds
    allowed = (fr.get("effective") or {}).get("kinds") if fr.get("mode") == "user" else None
    return {"format": fmt.describe(fr["profile"], kind=kind, allowed_kinds=allowed), "status": status()}


def validate(studies, prof: dict | None = None) -> dict:
    """Static checks with time estimates; prof: the profile to check against (a facility user's has the account's
    limits)."""
    if not isinstance(studies, dict) or not studies:
        return {"ok": False, "errors": ["a request is {name: study, ...} with at least one study"]}
    prof = profile.load() if prof is None else prof
    out, total, n_img = {}, 0.0, 0
    for name in fmt.order(studies):
        r = fmt.validate_study(name, studies[name], prof)
        if r["ok"]:
            r["estimate"] = plan.estimate(studies[name])
            m = r["estimate"].get("minutes")
            total += m or 0
            n_img += plan.images(studies[name])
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
    lim, errors = prof["limits"], []
    if lim.get("request_minutes_max") and total > lim["request_minutes_max"]:
        errors.append(f"the request is estimated at {total:.1f} min: over limits.request_minutes_max "
                      f"({lim['request_minutes_max']}); split it into requests")
    if lim.get("images_max") and n_img > lim["images_max"]:
        errors.append(f"the request takes {n_img} images: over limits.images_max ({lim['images_max']}); "
                      "split it into requests")
    return {"ok": all(r["ok"] for r in out.values()) and not errors, "studies": out, "order": fmt.order(studies),
            "minutes": round(total, 2), "images": n_img, **({"errors": errors} if errors else {})}


def _w_partial(res, st, dsx, prof):
    if res.get("partial") and not (res.get("minimized") or dsx.get("minimized")):
        return "DSX-BSW answered with only part of its controls (busy): the state is incomplete; ask again"


def _w_minimized(res, st, dsx, prof):
    if res.get("minimized") or dsx.get("minimized"):
        return "DSX-BSW is minimized: restore its window (a minimized window shows almost none of its controls)"


def _w_tutorial(res, st, dsx, prof):
    if st.get("tutorial_mode"):
        return "DSX-BSW is in Tutorial mode: switch it back to the normal mode"


def _w_version(res, st, dsx, prof):
    if dsx.get("version") and dsx["version"] not in prof["dsx"]["versions"]:
        return (f"DSX-BSW {dsx['version']} is not a version dsxt was tested on ({', '.join(prof['dsx']['versions'])}):"
                " reading only")


def _w_busy(res, st, dsx, prof):
    if st.get("cancel_buttons_on_screen"):
        return "DSX-BSW is busy: " + ", ".join(st["cancel_buttons_on_screen"])


def _w_restarted(res, st, dsx, prof):
    seen = store.read("dsx_seen.json")
    if dsx.get("start_time") and seen.get("start_time") and abs(float(dsx["start_time"]) - float(seen["start_time"])) > 2:
        return ("DSX-BSW restarted since dsxt last read it (" + time.strftime(
            "%Y-%m-%d %H:%M", time.localtime(float(dsx["start_time"]))) + "): its settings (Auto save among them) "
            "are back to DSX-BSW's own")


def _w_remote_desktop(res, st, dsx, prof):
    from . import controls
    return controls.remote_desktop(dsx)


WARNINGS = [_w_partial, _w_minimized, _w_tutorial, _w_version, _w_busy, _w_restarted, _w_remote_desktop]


def _note_seen(dsx: dict) -> None:
    if dsx.get("start_time"):
        store.write("dsx_seen.json", {"start_time": dsx["start_time"], "pid": dsx.get("pid"),
                                      "version": dsx.get("version"), "seen": round(time.time(), 3)})


def _warnings(res: dict, prof: dict) -> list[str]:
    st, dsx = res.get("state") or {}, res.get("dsx") or {}
    out = [w for w in (f(res, st, dsx, prof) for f in WARNINGS) if w]
    _note_seen(dsx)
    return out


_RAW_STATE_KEYS = ("selected", "toggles", "labels", "combos", "sliders", "status_bar")


def instrument(action: str = "status", verbose: bool = False) -> dict:
    prof = profile.load()
    if action not in ("status", "discover"):
        return {"ok": False, "errors": [f"action {action!r}: status or discover"]}
    if action == "discover" and _facility().is_user():
        return {"ok": False, "errors": ["discover is for the instrument's admin (it proposes a new profile): use "
                                        "status"]}
    try:
        if action == "status":
            res = bridge_client.call("state", {"light": True}, timeout_s=60)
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
    st_out = st if (verbose or action != "status") else {k: v for k, v in st.items() if k not in _RAW_STATE_KEYS}
    out = {"ok": True, "dsxt": __version__, "line": res.get("line"), "state": st_out, "dsx": dsx,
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
    out["reporting"] = _reporting_note()
    return out


def profile_show() -> dict:
    return profile.load()


def profile_default() -> dict:
    p = profile.save(profile.default())
    return {"ok": True, "saved": str(p), "note": "the built-in defaults, not reviewed"}


# ================================================================ phase 2: requests
def _runnable(v: dict) -> list[str]:
    """Studies this dsxt cannot run: a later phase, or a kind that waits for a probe round."""
    later = [f"{n}: {r['kind']} runs from phase {r['runs_from_phase']} (this is phase {PHASE})"
             for n, r in v["studies"].items() if r.get("runs_from_phase", 99) > PHASE]
    waiting = [f"{n}: {r['kind']} cannot run yet" for n, r in v["studies"].items() if r.get("runs") is False]
    return later + waiting


def _facility():
    from .facility import FAC
    return FAC


def checked(studies) -> tuple[dict, list, dict]:
    """(validation, every error, the facility's view): the studies against the profile with this account's limits
    (a facility user's: the policy's, its refusals in the policy's words; single and admin: the profile's)."""
    fac = _facility()
    fr = fac.for_request(studies if isinstance(studies, dict) else {})
    v = validate(studies, fr["profile"])
    errors = (list(fr["errors"]) + [f"{n}: {e}" for n, es in fr["study_errors"].items() for e in es]
              + [f"{n}: {e}" for n, r in v.get("studies", {}).items() for e in r.get("errors", [])]
              + v.get("errors", []) + (_runnable(v) if v.get("studies") else []))
    if fr["mode"] == "user" and errors:
        errors = fac.user_errors(errors, fr["user"], fr["profile"])
    return v, errors, fr


def validate_request(studies) -> dict:
    """validate_studies: as validate, for this account (a facility user's limits), every error listed."""
    v, errors, fr = checked(studies)
    return {**v, "ok": not errors, "errors": errors, **({"access": fr["mode"]} if fr["mode"] != "single" else {})}


def _session_errors(fr: dict, v: dict, offline: bool) -> list:
    """Facility rules beyond the studies: an admin's requests wait while another account has a session (its
    instrument for now, 2026-12-09); a session's requests end within it unless the account may run unsupervised."""
    if fr["mode"] == "single":
        return []
    from . import facility
    from lab_translator import sessions
    if not offline:
        other = facility.other_session()
        if other and fr["mode"] == "admin":
            return [f"{other.get('display') or other.get('user')} has a session on the DSX (since "
                    f"{time.strftime('%H:%M', time.localtime(other.get('started_at') or 0))}, until "
                    f"{other.get('until')}): end it from the admin page (dsxt admin) first, or wait for it to end"]
    s = sessions.active()
    if s is not None and not s.ended:
        why = s.check_request(float(v.get("minutes") or 0))
        if why:
            return [why]
    return []


def run_studies(studies, wait_s: float = 40, by: str = "chat", inline: bool = False) -> dict:
    """Validate, write the request folder, start its runner; return within wait_s with the progress so far."""
    v, errors, fr = checked(studies)
    if errors:
        return {"ok": False, "started": False, "errors": errors, "validation": v}
    from . import kinds
    offline = kinds.offline(studies)        # measure only: files, no instrument
    errors = _session_errors(fr, v, offline)
    if errors:
        return {"ok": False, "started": False, "errors": errors}
    alive, why = bridge_client.alive(bridge_client.heartbeat())
    if not alive and not offline:           # no request folder for a request that cannot start
        return {"ok": False, "started": False, "errors": [why]}
    held = lock.holder()
    if held and lock.alive(held) and not offline:
        return {"ok": False, "started": False, "errors": [f"the instrument is busy with request "
                                                          f"{held.get('request')}: wait, or cancel it"]}
    policy = _facility().policy_for_request() if fr["mode"] == "user" else None
    from lab_translator import sessions
    s = sessions.active()
    s = s if s is not None and not s.ended else None
    f = requests.create(studies, v["order"], by, policy=policy, access=fr["mode"],
                        session={"id": s.id, "started_at": s.started, "user": s.user} if s else None)
    if s is not None:
        s.note_request(f.name[4:])
    from . import runner
    if inline:      # tests and the simulator: the runner in a thread of this process
        threading.Thread(target=runner.run, args=(f,), daemon=True).start()
        how = "in this process (inline)"
    else:
        how = runner.spawn(f)
    out = study_status(f.name[4:], wait_s=wait_s)
    return {"ok": True, "started": True, "request": f.name[4:], "runner": how, **out}


FILE_KEYS = ("ObservationMethod", "zoom", "pixel_um", "Zposition", "stage_x_um", "stage_y_um", "stage_x_um_first",
             "stage_y_um_first", "ObjectiveLensMagnification", "ObjectiveLensMagnification_first")
FILE_KEYS_3D = ("ZStartPosition", "ZEndPosition", "ZPitchTravel", "ZSliceTotal", "ExtendMode")


def _file_summary(f: dict, index: int | None = None) -> dict:
    """A file as study_status shows it: its index among the study's captures (get_image's; kept when a long list is
    shortened for the chat), its PNG, the main recorded conditions (a 3D scan's too), its image statistics, and its
    height map's (efi)."""
    c = f["conditions"]
    three_d = bool(f.get("height"))
    if not three_d:
        if "is_3d" in f:
            three_d = bool(f["is_3d"])
        elif c.get("ZSliceTotal") is not None:
            from . import dsximage
            three_d = dsximage.is_3d(f["file"])
    keys = FILE_KEYS + (FILE_KEYS_3D if three_d else ())      # a 2D file carries the 3D panel's last settings too
    out = {"index": index, "file": f["file"], "png": (f.get("png") or {}).get("path"),
           "conditions": {k: c.get(k) for k in keys}, "image": f.get("image")}
    if f.get("height"):
        out.update(height=f["height"], height_png=(f.get("height_png") or {}).get("path"))
    return out


def _stack_summary(st: dict) -> dict:
    """A stack study's record as study_status shows it: the plan, each slice's Z, Z back, the reconstruction's
    figures and files (the slices' own files are under files)."""
    out = {k: st.get(k) for k in ("slices_planned", "presses_per_slice", "fine_um", "fine_um_guess", "zoom",
                                  "z_found_um", "start_um", "end_um", "travel_um", "to_start", "stopped", "back",
                                  "compared", "about")
           if st.get(k) is not None}
    out["slices_z_um"] = [x.get("z_um") for x in st.get("slices", [])]
    r = st.get("reconstruction")
    if r:
        out["reconstruction"] = {k: r.get(k) for k in ("height", "counts", "settings", "fit", "pixel_um", "aligned",
                                                        "plane", "height_tif", "about")}
        out["reconstruction"].update(height_png=(r.get("height_png") or {}).get("path"),
                                     focused_png=(r.get("focused_png") or {}).get("path"))
    return out


def _summary(res: dict) -> dict:
    keep = ("complete", "reliable", "unreliable_because", "warnings", "skipped", "error", "seconds", "setup",
            "focus", "files", "after", "series", "calibration", "measure", "source", "efi", "stack", "plot_file")
    out = {k: res.get(k) for k in keep if res.get(k) is not None}
    if "files" in out:
        out["files"] = [_file_summary(f, k) for k, f in enumerate(out["files"])]
    if "stack" in out:
        out["stack"] = _stack_summary(out["stack"])
    out["checks_failed"] = [c for c in res.get("checks", []) if c.get("pass") is False]
    out["checks_passed"] = sum(1 for c in res.get("checks", []) if c.get("pass") is True)
    return out


def study_status(request: str, wait_s: float = 0) -> dict:
    """Results or progress; waits up to wait_s (<= 50) for the request to finish or to ask a question."""
    f = requests.find(request)
    if not f:
        return {"ok": False, "errors": [f"request {request!r} not found (jobs lists them)"]}
    end = time.monotonic() + min(float(wait_s or 0), 50)
    while True:
        st = requests.state(f)
        q = goahead.pending(f)
        if st.get("state") in requests.FINISHED or q or time.monotonic() >= end:
            break
        time.sleep(0.2)
    out = {"ok": True, "request": f.name[4:], "state": st.get("state"), "stage": st.get("stage"),
           "study": st.get("study"), "study_index": st.get("study_index"), "studies": st.get("studies"),
           "eta_s": st.get("eta_s"), "error": st.get("error"), "folder": str(f)}
    if q:
        op = profile.load()["operator"]
        where = ["the window at the PC" if op.get("window") else None, f"dsxt confirm {f.name[4:]} yes|no",
                 "the chat (confirm, with the person's own answer)" if op.get("chat_answers") else None]
        out["awaiting_confirmation"] = {"question_id": q["id"], "question": q["text"],
                                        "answer_in": [w for w in where if w]}
    if st.get("state") in requests.FINISHED:
        out.update({k: st.get(k) for k in ("restored", "go_ahead", "stopped_from", "seconds")})
        out["results"] = {n: _summary(res) for n in requests.request(f).get("order", [])
                          if (res := requests.result(f, n))}
    out["reporting"] = _reporting_note()
    return out


def confirm(request: str, answer: str, question_id: str | None = None, by: str = "chat") -> dict:
    """The person's own answer to the go-ahead. From the chat only when profile operator.chat_answers is on."""
    f = requests.find(request)
    if not f:
        return {"ok": False, "errors": [f"request {request!r} not found"]}
    if by == "chat" and not profile.load()["operator"].get("chat_answers"):
        return {"ok": False, "errors": ["answers from the chat are off on this instrument (profile "
                                        "operator.chat_answers): the person answers in the window at the PC or with "
                                        f"dsxt confirm {f.name[4:]} yes|no"]}
    if by == "chat" and config.facility_active():
        # a facility PC: a chat answers only its own account's go-ahead (2026-12-10, with chat answers on)
        from lab_translator.facility import current_user
        owner = requests.request(f).get("user")
        if owner and owner != current_user():
            return {"ok": False, "errors": [f"request {f.name[4:]} is another account's: its go-ahead is answered "
                                            "by that account, in the session window at the PC or its own chat"]}
    return goahead.answer(f, question_id, answer, by)


def cancel(request: str, by: str = "chat") -> dict:
    """STOP: the runner stops between steps, restores the set-up and keeps partial results."""
    f = requests.find(request)
    if not f:
        return {"ok": False, "errors": [f"request {request!r} not found"]}
    if requests.state(f).get("state") in requests.FINISHED:
        return {"ok": True, "note": "the request had already ended", "state": requests.state(f).get("state")}
    return {"ok": True, "stop": requests.cancel(f, by)}


def jobs(n: int = 10) -> dict:
    rows = []
    for f in requests.recent(n):
        st, rq = requests.state(f), requests.request(f)
        rows.append({"request": f.name[4:], "state": st.get("state"), "by": rq.get("by"), "user": rq.get("user"),
                     "studies": rq.get("order"), "created": rq.get("created")})
    return {"ok": True, "holder": lock.holder() or None, "requests": rows}


def get_image(request: str, study: str, index: int = 0, height: bool = False, focused: bool = False) -> dict:
    """The PNG of a study's image (index among its captures), or with height its height map's (efi; a stack's
    reconstruction), or with focused a stack's all-in-focus image: its path, for the MCP server to send as an
    image."""
    f, refused = _own_request(request)
    if refused:
        return refused
    res = requests.result(f, study)
    rec = (res.get("stack") or {}).get("reconstruction") or {}
    if focused or (height and rec):
        png = (rec.get("focused_png" if focused else "height_png") or {}).get("path")
        if not png or not Path(png).exists():
            return {"ok": False, "errors": [f"{request}/{study} has no {'all-in-focus image' if focused else 'height map'}"
                                            ": only a stack study's reconstruction makes one (dsxt reconstruct)"]}
        return {"ok": True, "path": png, "file": rec.get("height_tif")}
    files = res.get("files") or []
    if not files or index < 0 or index >= len(files):
        return {"ok": False, "errors": [f"no image {index} in {request}/{study} (images: true makes PNGs)"]}
    png = (files[index].get("height_png" if height else "png") or {}).get("path")
    if not png or not Path(png).exists():
        return {"ok": False, "errors": [f"{request}/{study} has no {'height map ' if height else ''}PNG: "
                                        + ("only an efi or stack study has one" if height else
                                           "ask with images: true")]}
    return {"ok": True, "path": png, "file": files[index]["file"]}


def _own_request(request: str) -> tuple[Path | None, dict | None]:
    """The request's folder, or the refusal: not found, or on a facility PC another account's."""
    f = requests.find(request)
    if not f:
        return None, {"ok": False, "errors": [f"request {request!r} not found (jobs lists them)"]}
    if config.facility_active():
        from lab_translator.facility import current_user
        owner = requests.request(f).get("user")
        if owner and str(owner).lower() != str(current_user() or "").lower():
            return None, {"ok": False, "errors": [f"request {request} is another account's: only your own "
                                                  "requests' files"]}
    return f, None


def get_file(request: str, path: str) -> dict:
    """A file of a request's results, whole, as text: a plot page (.html, the plot_file a result names), a .csv or
    a .json, at most labt's OUTPUT_MAX_BYTES; only from that request's own folder, and on a facility PC only this
    account's own request (labt 2026.12.17.3's read_output)."""
    f, refused = _own_request(request)
    if refused:
        return refused
    from lab_translator import requests as _R
    return _R.read_output(f, path)


def reconstruct(request: str, study: str, window_px: int | None = None, tilt: bool | None = None,
                align: bool | None = None, min_ratio: float | None = None, compare: str | None = None) -> dict:
    """A stack study's reconstruction again, from its saved slices, with other settings (no instrument): its
    height map, all-in-focus image and map page are written again and its result updated."""
    from . import focusstack
    f, refused = _own_request(request)
    if refused:
        return refused
    if requests.state(f).get("state") not in requests.FINISHED:
        return {"ok": False, "errors": [f"request {request} is still running: reconstruct once it has finished"]}
    res = requests.result(f, study)
    st = res.get("stack") or {}
    if res.get("kind", requests.studies(f).get(study, {}).get("kind")) != "stack" or not st.get("slices"):
        return {"ok": False, "errors": [f"{request}/{study} is not a stack study with slices"]}
    if window_px is not None and not (isinstance(window_px, int) and not isinstance(window_px, bool)
                                      and 3 <= window_px <= 41 and window_px % 2):
        return {"ok": False, "errors": ["window_px: an odd whole number 3..41"]}
    old = st.get("reconstruction") or {}
    opts = {**focusstack.DEFAULTS, **(old.get("settings") or {})}
    opts.update({k: v for k, v in {"window_px": window_px, "tilt": tilt, "align": align,
                                   "min_ratio": min_ratio}.items() if v is not None})
    meta = {"title": f"{study}: height from a focus stack", "instrument": "the DSX (DSX10-UZH)",
            "request": f.name, "study": study, "slices": len(st["slices"]), "zoom": st.get("zoom"),
            "recomputed": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": f"dsxt {__version__}"}
    try:
        rec = focusstack.from_study(f / study, st["slices"], meta, **opts)
    except (ValueError, OSError) as ex:
        return {"ok": False, "errors": [f"the reconstruction could not run: {ex}"]}
    st["reconstruction"] = rec
    other = compare or (requests.studies(f).get(study, {}).get("stack") or {}).get("compare")
    if other:
        from . import steps
        st["compared"] = steps.compare_to(f, f / study, other)
    res["stack"] = st
    if rec.get("plot_html"):
        res["plot_file"] = f"{study}/plot.html"
    requests.write_result(f, study, res)
    return {"ok": True, "request": f.name[4:], "study": study, "stack": _stack_summary(st),
            "plot_file": res.get("plot_file")}
