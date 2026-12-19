"""profile.py: the machine profile: this DSX's real choices and limits, reviewed by a person.

Built-in defaults are what phase 0 measured on one DSX10-UZH (DSX-BSW 1.2.5.46, README rounds 1-7) and serve the
simulator; on the instrument nothing that changes or moves anything runs without a reviewed profile (phase 2).
`propose` makes a profile from a discovery (the bridge's `discover`), `import_` takes a reviewed one (checked,
marked reviewed with the date), `set_value` changes one value. The LLM never changes it.
"""
from __future__ import annotations

import copy
import json
import re
import time
from pathlib import Path

from . import config, optics, store

METHOD_IDS = {"rbtnMicroscopyBf": "BF", "rbtnMicroscopyPbf": "OBQ", "rbtnMicroscopyDf": "DF",
              "rbtnMicroscopyMix": "MIX", "rbtnMicroscopyPo": "PO", "rbtnMicroscopyDic": "DIC"}

DEFAULT = {
    "version": 1,
    "reviewed": False,
    "reviewed_on": None,
    "source": "built-in defaults (phase 0, one DSX10-UZH, DSX-BSW 1.2.5.46)",
    "dsx": {"process": "DSX-BSW-APP.exe", "versions": ["1.2.5.46"]},
    "objectives": {"DSX10-SXLOB3X": {"magnification": 3, "working_distance_mm": None},
                   "DSX10-SXLOB10X": {"magnification": 10, "working_distance_mm": None}},
    "zoom": {"positions": [0, 15], "pixel_um": {"0": 5.385},     # slider position -> um per image pixel (P1.7)
             "table": optics.zoom_table(),                        # round 7: position -> zoom, view, um/pixel
             "objective": optics.TABLE_OBJECTIVE,                 # ... taken with this objective
             "tables": {}},                                       # objective -> its own measured table (else scaled)
    "methods": ["BF", "OBQ", "DF", "MIX", "DIC"],                 # PO was disabled with SXLOB3X
    "brightness": {"min": 0, "max": 10000, "step": 100},
    "exposure": {"slider": [0, 373], "ms": [None, None],          # slider -> ms is not linear (P1.12)
                 "table": optics.exposure_table()},               # round 7: [position, ms], log-interpolated
    "iso": ["400"],
    "image": {"width_px": 1200, "height_px": 1200, "shake_margin_px": 20},
    "stage": {"motorized": True},
    "z": {"lower_limit_um": -25250, "limit_on": True, "start_um": 50500},
    "operator": {"chat_answers": False,   # the go-ahead may be answered in the chat (confirm): a person turns it on
                 "window": True,          # the go-ahead and STOP in a window at the PC (opened by the bridge)
                 "answer_wait_min": 10,   # no answer by then: the request ends without moving anything
                 "live_off": "remote_desktop"},  # live off during a request: remote_desktop (when one is
                                                 # connected: reads ~5x faster, 2026-12-08), always, never
    "checks": {"saturated_max": 0.01, "mean_min": 0.05, "pixel_tol": 0.02, "zoom_tol": 0.05},
    "limits": {
        "study_minutes_max": 60,
        "request_minutes_max": 240,
        "images_max": 200,
        "brightness_max": 10000,
        "z_travel_um": 0,          # how far Z may move from where the operator left it; autofocus needs > 0
                                   # (round 7: DSX-BSW's AF went 2225 um one way and back): set by a person
        "xy_travel_mm": 0,         # how far from home (phase 3)
    },
}

LIMIT_KEYS = tuple(DEFAULT["limits"])


def default() -> dict:
    return copy.deepcopy(DEFAULT)


def _merge(base: dict, over: dict, problems: list, prefix="") -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if k not in base and prefix not in ("objectives.", "zoom.pixel_um.", "zoom.tables."):
            if prefix == "" and k in ("proposed_from", "notes", "changes"):
                out[k] = v
                continue
            problems.append(f"unknown key {prefix}{k} (ignored)")
            continue
        if isinstance(base.get(k), dict) and isinstance(v, dict) and prefix + k not in ("objectives",):
            out[k] = _merge(base[k], v, problems, prefix + k + ".")
        else:
            out[k] = v
    return out


def load(path: Path | None = None) -> dict:
    """The profile in use: the file merged over the defaults, with `problems` (bad keys) reported, not stored."""
    p = Path(path or config.profile_path())
    raw, ok = store.read_json_checked(p)
    problems: list[str] = [] if ok else [f"{p} could not be read: using the defaults for this call"]
    prof = _merge(DEFAULT, raw, problems) if raw else default()
    prof["path"] = str(p)
    prof["exists"] = p.exists()
    prof["problems"] = problems
    return prof


def save(prof: dict, path: Path | None = None) -> Path:
    clean = {k: v for k, v in prof.items() if k not in ("path", "exists", "problems")}
    return store.write_json(Path(path or config.profile_path()), clean)


def _num(s):
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


def propose(discovery: dict) -> dict:
    """A profile from a discovery dump (the bridge's discover, saved): what this DSX offers, for a person to
    review. Limits stay the defaults (a person sets them)."""
    tree = discovery.get("tree") or []
    st = discovery.get("state") or {}
    dsx = discovery.get("dsx") or {}
    prof = default()
    prof["reviewed"] = False
    prof["source"] = "proposed from a discovery"
    prof["proposed_from"] = discovery.get("saved") or discovery.get("time")
    notes = []
    if dsx.get("version"):
        prof["dsx"]["versions"] = [dsx["version"]]
    if st.get("objective"):
        mag = re.search(r"(\d+(?:\.\d+)?)X$", st["objective"])
        prof["objectives"].setdefault(st["objective"], {"magnification": _num(mag.group(1)) if mag else None,
                                                        "working_distance_mm": None})
    methods = [METHOD_IDS[r["automation_id"]] for r in tree
               if r.get("automation_id") in METHOD_IDS and r.get("enabled") and "frmSpeculum" in (r.get("path") or "")]
    if methods:
        prof["methods"] = sorted(set(methods), key=list(METHOD_IDS.values()).index)
    for r in tree:
        aid = r.get("automation_id") or ""
        rng = r.get("range") if isinstance(r.get("range"), dict) else None
        if aid == "sldOverall" and rng:
            prof["zoom"]["positions"] = [int(rng["min"]), int(rng["max"])]
        elif aid.startswith("sldBrightness") and rng and not r.get("offscreen"):
            prof["brightness"] = {"min": rng["min"], "max": rng["max"], "step": rng.get("small") or 1}
        elif aid.startswith("sldExposure") and rng and not r.get("offscreen"):
            prof["exposure"]["slider"] = [rng["min"], rng["max"]]
        elif aid.startswith("cmbSensitivity") and r.get("selection") and not r.get("offscreen"):
            prof["iso"] = [s.strip() for s in r["selection"]]
    # Z limit: the number that follows the "Z limit" check box in the focus panel
    for k, r in enumerate(tree):
        if r.get("type") == "CheckBox" and r.get("name") == "Z limit":
            for q in tree[k + 1:k + 8]:
                if q.get("type") == "Text" and re.fullmatch(r"-?\d+(?:\.\d+)?", (q.get("name") or "").strip()):
                    prof["z"]["lower_limit_um"] = _num(q["name"])
                    prof["z"]["limit_on"] = r.get("toggle") == "on"
                    break
            break
    prof["stage"]["motorized"] = any((r.get("automation_id") or "") in ("cmdUp", "cmdDown", "cmdLeft", "cmdRight")
                                     for r in tree)
    if st.get("view") and st.get("zoom") is not None:
        width = prof["image"]["width_px"] - 2 * prof["image"]["shake_margin_px"]
        pos = next((int(r["range"]["value"]) for r in tree if r.get("automation_id") == "sldOverall"
                    and isinstance(r.get("range"), dict)), None)
        if pos is not None and width > 0:
            prof["zoom"]["pixel_um"] = {str(pos): round(st["view"][0] / width, 4)}
            notes.append(f"pixel size at zoom position {pos} from the UI's view ({st['view'][0]} um / {width} px); "
                         "to check with a stage micrometer (calibration)")
    if not st.get("autosave"):
        notes.append("the Auto save fields were not built in DSX-BSW's UI at discovery (lazy panels): normal")
    prof["notes"] = notes
    return prof


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check(prof: dict) -> list[str]:
    """What is wrong with a profile a person wants to import: errors that say the fix."""
    errs = []
    lim = prof.get("limits") or {}
    for k in LIMIT_KEYS:
        v = lim.get(k, DEFAULT["limits"][k])
        if not _is_num(v) or v < 0:
            errs.append(f"limits.{k} = {v!r}: a number >= 0")
    b = prof.get("brightness") or {}
    if not (_is_num(b.get("min")) and _is_num(b.get("max")) and b["min"] < b["max"]):
        errs.append("brightness: min < max, numbers")
    zp = (prof.get("zoom") or {}).get("positions")
    if not (isinstance(zp, list) and len(zp) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in zp)
            and zp[0] <= zp[1]):
        errs.append("zoom.positions: [first, last]")
    bad = [m for m in prof.get("methods") or [] if m not in METHOD_IDS.values()]
    if bad or not prof.get("methods"):
        errs.append(f"methods: some of {', '.join(METHOD_IDS.values())}" + (f" (not {bad})" if bad else ""))
    if not (prof.get("dsx") or {}).get("versions"):
        errs.append("dsx.versions: the DSX-BSW versions dsxt was tested on, e.g. [\"1.2.5.46\"]")
    return errs


def import_(path: Path, who: str = "") -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    problems: list[str] = []
    prof = _merge(DEFAULT, raw, problems)
    errs = check(prof) + problems
    if errs:
        return {"ok": False, "errors": errs}
    prof["reviewed"] = True
    prof["reviewed_on"] = time.strftime("%Y-%m-%d")
    prof["source"] = f"imported from {path}" + (f" by {who}" if who else "")
    p = save(prof)
    return {"ok": True, "saved": str(p), "profile": load()}


def _parse(v: str):
    try:
        return json.loads(v)
    except ValueError:
        return v


def set_value(key: str, value: str) -> dict:
    """KEY as a dotted path (limits.z_travel_um); VALUE as JSON when it parses (numbers, lists), else text."""
    prof = load()
    parts = key.split(".")
    node = prof
    for k in parts[:-1]:
        if not isinstance(node.get(k), dict):
            return {"ok": False, "errors": [f"{key}: no such setting (see dsxt profile show)"]}
        node = node[k]
    if parts[-1] not in node and parts[0] not in ("objectives", "zoom"):
        return {"ok": False, "errors": [f"{key}: no such setting (see dsxt profile show)"]}
    old = node.get(parts[-1])
    node[parts[-1]] = _parse(value)
    errs = check(prof)
    if errs:
        return {"ok": False, "errors": errs}
    prof.setdefault("changes", []).append({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "key": key,
                                           "from": old, "to": node[parts[-1]]})
    save(prof)
    return {"ok": True, "key": key, "from": old, "to": node[parts[-1]]}
