"""format.py: the study format: one schema per block and kind, used both to validate and to describe the format.

A request is {name: study}. Each study has a `kind` and blocks; unknown keys are errors that name the allowed ones;
every error says the fix. Ranges come from the profile a person reviewed.
"""
from __future__ import annotations

import re

from . import config, optics

KINDS = {
    "image": {"phase": 2, "blocks": ["sample", "setup", "acquire", "expect", "images", "order"],
              "what": "a 2D image at the current spot (the stage is not moved), with the set-up asked; optionally "
                      "DSX-BSW's autofocus first. The .dsx (with its own record of the conditions) and a PNG"},
    "focus": {"phase": 2, "blocks": ["sample", "setup", "focus", "expect", "order"],
              "what": "DSX-BSW's autofocus (moves Z); Z before and after"},
    "efi": {"phase": 3, "blocks": ["sample", "setup", "efi", "expect", "images", "order"],
            "what": "extended focus / height map over a Z range (DSX-BSW's 3D acquisition)"},
    "series": {"phase": 3, "blocks": ["sample", "setup", "acquire", "series", "expect", "images", "order"],
               "what": "images at one spot over time"},
    "move": {"phase": 3, "blocks": ["sample", "move", "order"],
             "what": "the stage to an offset from where the operator left it"},
    "panorama": {"phase": 3, "blocks": ["sample", "setup", "panorama", "expect", "images", "order"],
                 "what": "tiles stitched into one image"},
    "calibration": {"phase": 3, "blocks": ["sample", "setup", "calibration", "order"],
                    "what": "um per pixel per zoom position on a stage micrometer"},
    "measure": {"phase": 3, "blocks": ["sample", "measure", "order"],
                "what": "distances, heights, areas from a finished request's image, computed by dsxt"},
}

# block -> {key: (type, help)}; types: "num", "int", "bool", "str", "enum:<list>", "auto|num", "list"
BLOCKS = {
    "sample": {"name": ("str", "what the sample is"), "notes": ("str", "anything the operator should know"),
               "sensitive": ("bool", "lowers the light cap (profile limits.brightness_max / 2)")},
    "setup": {
        "zoom_position": ("int", "DSX-BSW's zoom slider position 0-15 (profile zoom.table); left out: as it is"),
        "zoom": ("num", "the zoom factor as DSX-BSW's status bar shows it (x1.0 ... x10.0, one of profile "
                        "zoom.table); instead of zoom_position"),
        "method": ("enum:methods", "observation method; left out: as it is"),
        "brightness": ("num", "the light's level (profile brightness.min..max, step); left out: as it is"),
        "exposure": ("auto|num", "\"auto\" (DSX-BSW's AE) or the exposure slider position (profile exposure.slider); "
                                 "left out: as it is"),
        "exposure_ms": ("num", "the exposure in ms (AUTO off), turned into a slider position with profile "
                               "exposure.table; instead of exposure"),
    },
    "acquire": {"autofocus": ("bool", "DSX-BSW's autofocus before the image (moves Z); default false"),
                "count": ("int", "images in a row at the spot (1..10); default 1")},
    "focus": {"method": ("enum:auto", "auto: DSX-BSW's autofocus")},
    "efi": {"from_um": ("num", "Z start, from the operator's focus"), "to_um": ("num", "Z end"),
            "step_um": ("num", "Z step")},
    "series": {"count": ("int", "images"), "interval_s": ("num", "seconds between them")},
    "move": {"x_um": ("num", "offset from home, +x right"), "y_um": ("num", "offset from home, +y up"),
             "stay": ("bool", "make this the new home")},
    "panorama": {"x_um": ("num", "width"), "y_um": ("num", "height"), "overlap": ("num", "0.05..0.5")},
    "calibration": {"target": ("enum:micrometer", "a stage micrometer"), "pitch_um": ("num", "its pitch")},
    "measure": {"request": ("str", "a finished request id"), "study": ("str", "its study"),
                "what": ("enum:distance,area,height", "what to measure")},
}
TOP = {"kind", "sample", "setup", "acquire", "focus", "efi", "series", "move", "panorama", "calibration",
       "measure", "expect", "images", "order"}

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
EXAMPLE = {
    "1_overview": {"kind": "image", "sample": {"name": "solder joint"},
                   "setup": {"zoom": 1.0, "method": "BF", "exposure": "auto"},
                   "acquire": {"autofocus": True}, "images": True},
    "2_focus": {"kind": "focus", "focus": {"method": "auto"}},
}


def describe(prof: dict) -> dict:
    """The format with this instrument's choices: what study_format returns."""
    def b(name):
        return {k: {"type": t.replace("enum:methods", "enum:" + ",".join(prof["methods"])), "help": h}
                for k, (t, h) in BLOCKS[name].items()}
    return {
        "request": "{name: study}; names of letters, digits, _ and - (1-64); studies run in the order of their "
                   "names (numbers as numbers), or of `order` when given",
        "kinds": {k: {"phase": v["phase"], "what": v["what"], "blocks": v["blocks"]} for k, v in KINDS.items()},
        "blocks": {k: b(k) for k in BLOCKS},
        "expect": "[{quantity: a dotted result path, value, tol}]: checked after the run",
        "images": "true: PNG previews (results images.<name>.path)",
        "conventions": "Units in key names (um, ms, s). Positions are offsets from where the operator left the "
                       "stage; Z from the operator's focus. A setup key left out keeps what DSX-BSW has (recorded "
                       "in the result).",
        "this_instrument": {"objectives": prof["objectives"], "methods": prof["methods"],
                            "zoom": [{k: r[k] for k in ("position", "zoom", "view_um", "pixel_um")}
                                     for r in prof["zoom"]["table"]],
                            "brightness": prof["brightness"], "brightness_note": "not in DF (its light is a ring)",
                            "exposure_slider": prof["exposure"]["slider"],
                            "exposure_ms": list(optics.ms_range(prof["exposure"]["table"])),
                            "limits": prof["limits"]},
        "example": EXAMPLE,
    }


def _type_ok(t: str, v, prof: dict) -> str | None:
    if t == "num":
        return None if isinstance(v, (int, float)) and not isinstance(v, bool) else "a number"
    if t == "int":
        return None if isinstance(v, int) and not isinstance(v, bool) else "a whole number"
    if t == "bool":
        return None if isinstance(v, bool) else "true or false"
    if t == "str":
        return None if isinstance(v, str) else "text"
    if t == "auto|num":
        return None if v == "auto" or (isinstance(v, (int, float)) and not isinstance(v, bool)) else \
            "\"auto\" or a number"
    if t.startswith("enum:"):
        allowed = prof["methods"] if t == "enum:methods" else t[5:].split(",")
        return None if v in allowed else "one of " + ", ".join(allowed)
    return None


def _top_keys(kind: str, st: dict) -> list[str]:
    allowed = set(KINDS[kind]["blocks"]) | {"kind"}
    errs = []
    for k in st:
        if k not in TOP:
            errs.append(f"{k}: not a study key; a {kind} study takes {', '.join(sorted(allowed))}")
        elif k not in allowed:
            errs.append(f"{k}: a {kind} study does not take it; it takes {', '.join(sorted(allowed))}")
    return errs


def _block_keys(kind: str, st: dict, prof: dict) -> list[str]:
    errs = []
    for blk, keys in BLOCKS.items():
        if blk not in st or blk not in KINDS[kind]["blocks"]:
            continue
        if not isinstance(st[blk], dict):
            errs.append(f"{blk}: an object with {', '.join(keys)}")
            continue
        for k, v in st[blk].items():
            bad = f"unknown; {blk} takes {', '.join(keys)}" if k not in keys else _type_ok(keys[k][0], v, prof)
            if bad:
                errs.append(f"{blk}.{k}: {bad}" if k not in keys else f"{blk}.{k} = {v!r}: {bad}")
    return errs


def _acquire(kind: str, st: dict, prof: dict) -> tuple[list[str], list[str]]:
    acq = st.get("acquire") if isinstance(st.get("acquire"), dict) else {}
    errs, warns = [], []
    cnt = acq.get("count", 1)
    if isinstance(cnt, int) and not 1 <= cnt <= 10:
        errs.append(f"acquire.count = {cnt}: 1..10")
    if (acq.get("autofocus") or kind == "focus") and not prof["limits"].get("z_travel_um"):
        msg = ("autofocus moves Z (round 7: 2225 um one way and back): profile limits.z_travel_um is 0; a person "
               "sets it (dsxt profile set limits.z_travel_um 3000)")
        (warns if config.simulated() else errs).append(msg)
    return errs, warns


def _other(kind: str, st: dict) -> list[str]:
    errs = []
    if kind == "focus" and not isinstance(st.get("focus"), dict):
        errs.append("focus: {\"method\": \"auto\"}")
    exp = st.get("expect")
    if exp is not None and not (isinstance(exp, list) and all(isinstance(e, dict) and "quantity" in e
                                                               and "value" in e for e in exp)):
        errs.append("expect: [{\"quantity\": \"<dotted result path>\", \"value\": ..., \"tol\": ...}]")
    if "images" in st and not isinstance(st["images"], bool):
        errs.append("images: true or false")
    if "order" in st and not (isinstance(st["order"], int) and not isinstance(st["order"], bool)):
        errs.append("order: a whole number (studies run in this order)")
    return errs


def validate_study(name: str, st, prof: dict) -> dict:
    errors = [] if NAME_RE.match(str(name)) else [f"name {name!r}: use letters, digits, _ and - (1-64 characters)"]
    if not isinstance(st, dict):
        return {"ok": False, "errors": errors + ["a study is an object: {\"kind\": ..., blocks}"], "warnings": []}
    kind = st.get("kind")
    if kind not in KINDS:
        return {"ok": False, "errors": errors + [f"kind {kind!r}: one of {', '.join(KINDS)}"], "warnings": [],
                "kind": kind}
    setup = st.get("setup") if isinstance(st.get("setup"), dict) else {}
    errors += _top_keys(kind, st) + _block_keys(kind, st, prof)
    for check in SETUP_CHECKS:
        errors += check(setup, st, prof)
    acq_errors, warnings = _acquire(kind, st, prof)
    errors += acq_errors + _other(kind, st)
    return {"ok": not errors, "kind": kind, "errors": errors, "warnings": warnings,
            "runs_from_phase": KINDS[kind]["phase"]}


# ---------------------------------------------------------------- setup checks: one small function each
def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _one_of(setup, a, b) -> list[str]:
    return [f"setup: {a} or {b}, not both"] if a in setup and b in setup else []


def check_zoom(setup, st, prof) -> list[str]:
    errs = _one_of(setup, "zoom", "zoom_position")
    lo, hi = prof["zoom"]["positions"]
    zp = setup.get("zoom_position")
    if isinstance(zp, int) and not isinstance(zp, bool) and not lo <= zp <= hi:
        errs.append(f"setup.zoom_position = {zp}: {lo}..{hi}")
    z = setup.get("zoom")
    if _num(z) and optics.position_for_zoom(prof["zoom"]["table"], z) is None:
        errs.append(f"setup.zoom = {z}: one of " + ", ".join(f"{r['zoom']:g}" for r in prof["zoom"]["table"]))
    return errs


def check_brightness(setup, st, prof) -> list[str]:
    br = setup.get("brightness")
    if not _num(br):
        return []
    if setup.get("method") == "DF":
        return ["setup.brightness: DF has no brightness slider (its light is a ring): leave brightness out"]
    cap = min(prof["brightness"]["max"], prof["limits"]["brightness_max"])
    if isinstance(st.get("sample"), dict) and st["sample"].get("sensitive"):
        cap = cap / 2
    if not prof["brightness"]["min"] <= br <= cap:
        return [f"setup.brightness = {br}: {prof['brightness']['min']}..{cap:g}"
                + (" (a sensitive sample halves the cap)" if cap < prof["brightness"]["max"] else "")]
    return []


def check_exposure(setup, st, prof) -> list[str]:
    errs = _one_of(setup, "exposure", "exposure_ms")
    ex = setup.get("exposure")
    lo, hi = prof["exposure"]["slider"]
    if _num(ex) and not lo <= ex <= hi:
        errs.append(f"setup.exposure = {ex}: \"auto\" or a slider position {lo:g}..{hi:g}")
    ms = setup.get("exposure_ms")
    a, b = optics.ms_range(prof["exposure"]["table"])
    if _num(ms) and not a <= ms <= b:
        errs.append(f"setup.exposure_ms = {ms}: {a:g}..{b:g} ms (profile exposure.table)")
    return errs


SETUP_CHECKS = [check_zoom, check_brightness, check_exposure]


def order(studies: dict) -> list[str]:
    def k(name):
        st = studies[name] if isinstance(studies[name], dict) else {}
        parts = re.split(r"(\d+)", name)
        return (st.get("order", 0) if isinstance(st.get("order"), int) else 0,
                [int(p) if p.isdigit() else p for p in parts])
    return sorted(studies, key=k)
