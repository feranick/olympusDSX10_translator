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
            "what": "DSX-BSW's 3D acquisition at the current spot (moves Z through a range; the operator's "
                    "go-ahead): the all-in-focus image and its height map (heights in um, a PNG of the map)"},
    "stack": {"phase": 3, "blocks": ["sample", "setup", "stack", "expect", "images", "order"],
              "what": "dsxt's own 3D at the current spot: images at Z steps by DSX-BSW's focus buttons (moves Z; the "
                      "operator's go-ahead), Z back where it was after; from them dsxt reconstructs a height map "
                      "(um) and an all-in-focus image, with an interactive map page (plot_file)"},
    "series": {"phase": 3, "blocks": ["sample", "setup", "series", "expect", "images", "order"],
               "what": "images at one spot over time (nothing moves): how far each drifted from the first, "
                       "and its brightness"},
    "move": {"phase": 3, "needs": "the next version: DSX-BSW's XY arrows answer only a real mouse click "
             "(round 8)", "blocks": ["sample", "move", "order"],
             "what": "the stage to an offset from where the operator left it"},
    "panorama": {"phase": 3, "needs": "XY moves (move) first",
                 "blocks": ["sample", "setup", "panorama", "expect", "images", "order"],
                 "what": "tiles stitched into one image"},
    "calibration": {"phase": 3, "blocks": ["sample", "setup", "calibration", "images", "order"],
                    "what": "um per pixel at each zoom position asked, from a stage micrometer's lines; against "
                            "the file's own pixel size and the profile's zoom table"},
    "measure": {"phase": 3, "blocks": ["sample", "measure", "order"],
                "what": "distances or an area on a finished request's image, from points you give (fractions "
                        "of the image), in um; no instrument"},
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
    "efi": {"range_um": ("num", "the Z range to scan, um (DSX-BSW picks the pitch from the zoom and mode: about "
                                "140 um at x2.5 Fast or x1.4 Fine, 480 um at x1.0 Fast; 2 steps at least)"),
            "mode": ("enum:fine,fast", "DSX-BSW's acquisition mode; default fine (a finer pitch, slower)"),
            "around": ("enum:center,current", "center (default): the range centred on the focus; current: from "
                                              "the focus up")},
    "stack": {"range_um": ("num", "the Z range to cover, um (the slices fill it in whole steps)"),
              "step_um": ("num", "Z between slices, um, rounded to whole presses of DSX-BSW's fine button (one press: "
                                 "~121 um at x1.0, ~36 at x2.5, ~6 at x10). Default two presses, DSX-BSW's own Fine "
                                 "pitch (71 um at x2.5): slices closer than the depth of field cannot be told apart "
                                 "(S1 at the DSX: 36 um at x2.5 gave a height for 12% of the image)"),
              "around": ("enum:center,current", "center (default): the range centred on the focus; current: from "
                                                "the focus up (away from the sample)"),
              "window_px": ("int", "the sharpness window, pixels (3..41, odd; default 21): larger is smoother, "
                                   "less detailed"),
              "tilt": ("bool", "remove the best-fit plane from the height map (default false)"),
              "align": ("bool", "line the slices up on the middle one before comparing them (default true)"),
              "compare": ("str", "an efi study of the same request, run before this one on the same field: dsxt's "
                                 "height map compared with DSX-BSW's (differences in um, their spread, a PNG)")},
    "series": {"count": ("int", "images at the spot, 2..100"),
               "interval_s": ("num", "seconds from one image's start to the next (a capture takes ~5-15 s); "
                                     "default 0: one after the other")},
    "move": {"x_um": ("num", "offset from home, +x right"), "y_um": ("num", "offset from home, +y up"),
             "stay": ("bool", "make this the new home")},
    "panorama": {"x_um": ("num", "width"), "y_um": ("num", "height"), "overlap": ("num", "0.05..0.5")},
    "calibration": {"target": ("enum:micrometer", "a stage micrometer under the objective, lines in view"),
                    "pitch_um": ("num", "the micrometer's line pitch in um (e.g. 10)"),
                    "zoom_positions": ("list", "zoom slider positions to measure at (0-15); default: as it is"),
                    "axis": ("enum:x,y", "which way the lines repeat across the image: x (the lines run up and "
                                         "down) or y; default x"),
                    "region": ("list", "[left, top, right, bottom] as fractions of the image (0..1): only that part "
                                       "is analysed, for a scale that fills a strip (a chip's vernier); default the "
                                       "whole image")},
    "measure": {"request": ("str", "a finished request id"), "study": ("str", "its study"),
                "index": ("int", "which of the study's images (default 0)"),
                "what": ("enum:distance,area", "distance: each segment between the points and the total; "
                                               "area: inside the points"),
                "points": ("list", "[[fx, fy], ...]: fractions of the image's width and height (0..1, from "
                                   "the top left); distance: 2 or more, area: 3 or more")},
}
TOP = {"kind", "sample", "setup", "acquire", "focus", "efi", "stack", "series", "move", "panorama", "calibration",
       "measure", "expect", "images", "order"}

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
EXAMPLE = {
    "1_overview": {"kind": "image", "sample": {"name": "solder joint"},
                   "setup": {"zoom": 1.0, "method": "BF", "exposure": "auto"},
                   "acquire": {"autofocus": True}, "images": True},
    "2_focus": {"kind": "focus", "focus": {"method": "auto"}},
}


EXAMPLE_FALLBACK_NOTE = "no example of the kinds shown: these show a study's shape; use a kind listed in kinds"


def _example_for(kinds) -> tuple[dict, bool]:
    """The examples of these kinds, plus whether the full EXAMPLE was used as a fallback (never empty: a format
    without an example leaves a model guessing the shape of a study)."""
    out = {n: ex for n, ex in EXAMPLE.items() if ex.get("kind") in kinds}
    return (out, False) if out else (dict(EXAMPLE), True)


def describe(prof: dict, kind: str | None = None, allowed_kinds=None) -> dict:
    """The format with this instrument's choices: what study_format returns.
    Optional kind (single or comma-separated) and allowed_kinds filter kinds/blocks to save LLM context."""
    def b(name):
        return {k: {"type": t.replace("enum:methods", "enum:" + ",".join(prof["methods"])), "help": h}
                for k, (t, h) in BLOCKS[name].items()}
    avail = [k for k in KINDS if allowed_kinds is None or k in allowed_kinds]
    extra: dict = {}
    example_fallback = False
    if kind:
        req = [x.strip() for x in re.split(r"[,\s]+", str(kind)) if x.strip()]
        picked = [k for k in req if k in avail]
        unknown = [k for k in req if k not in avail]
        kinds_sel = picked
        used_blocks = {blk for k in picked for blk in KINDS[k]["blocks"] if blk in BLOCKS}
        extra["all_kinds"] = avail
        if unknown:
            extra["unknown_kinds"] = unknown
        example_out, example_fallback = _example_for(picked)
    else:
        kinds_sel = avail
        # omit block schemas for unrunnable kinds (move, panorama) unless explicitly requested via kind=
        used_blocks = {blk for k in avail if not KINDS[k].get("needs") for blk in KINDS[k]["blocks"] if blk in BLOCKS}
        if allowed_kinds is not None:
            example_out, example_fallback = _example_for(avail)
        else:
            example_out = dict(EXAMPLE)
    return {
        "request": "{name: study}; names of letters, digits, _ and - (1-64); studies run in the order of their "
                   "names (numbers as numbers), or of `order` when given",
        "kinds": {k: {"phase": KINDS[k]["phase"], "what": KINDS[k]["what"], "blocks": KINDS[k]["blocks"],
                      **({"not_yet": "waits for " + KINDS[k]["needs"]} if KINDS[k].get("needs") else {})}
                  for k in kinds_sel},
        **extra,
        "blocks": {k: b(k) for k in BLOCKS if k in used_blocks},
        "expect": "[{quantity: a dotted result path, value, tol}]: checked after the run",
        "images": "true: PNG previews (results images.<name>.path)",
        "conventions": "Units in key names (um, ms, s). Positions are offsets from where the operator left the "
                       "stage; Z from the operator's focus. A setup key left out keeps what DSX-BSW has (recorded "
                       "in the result).",
        "this_instrument": {"objectives": prof["objectives"], "methods": prof["methods"],
                            "zoom": [{k: r[k] for k in ("position", "zoom", "view_um", "pixel_um")}
                                     for r in prof["zoom"]["table"]],
                            "zoom_objective": prof["zoom"].get("objective") or optics.TABLE_OBJECTIVE,
                            "pixel_um_by_objective": {
                                o: {"pixel_um": [r["pixel_um"] for r in optics.table_for(prof, o)],
                                    "measured": o in (prof["zoom"].get("tables") or {})
                                    or o == (prof["zoom"].get("objective") or optics.TABLE_OBJECTIVE)}
                                for o in prof["objectives"]},
                            "brightness": prof["brightness"], "brightness_note": "not in DF (its light is a ring)",
                            "exposure_slider": prof["exposure"]["slider"],
                            "exposure_ms": list(optics.ms_range(prof["exposure"]["table"])),
                            "limits": prof["limits"]},
        "example": example_out,
        **({"example_note": EXAMPLE_FALLBACK_NOTE} if example_fallback else {}),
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
    if t == "list":
        return None if isinstance(v, list) else "a list"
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
    if kind in KIND_CHECKS:
        errors += KIND_CHECKS[kind](st, prof)
    if KINDS[kind].get("needs"):
        warnings.append(f"{kind} validates but cannot run yet: it waits for {KINDS[kind]['needs']}")
    return {"ok": not errors, "kind": kind, "errors": errors, "warnings": warnings,
            "runs_from_phase": KINDS[kind]["phase"], "runs": not KINDS[kind].get("needs")}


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


# ---------------------------------------------------------------- kind checks: one small function each
def _block(st: dict, name: str) -> dict:
    return st.get(name) if isinstance(st.get(name), dict) else {}


def check_series(st, prof) -> list[str]:
    b = _block(st, "series")
    n, gap = b.get("count"), b.get("interval_s", 0)
    errs = [] if isinstance(n, int) and 2 <= n <= 100 else ["series.count: 2..100 images"]
    if _num(gap) and gap < 0:
        errs.append("series.interval_s: 0 or more")
    if not errs and _num(gap) and n * max(gap, 10) / 60 > prof["limits"]["study_minutes_max"]:
        errs.append(f"series: {n} images every {max(gap, 10):g} s is longer than limits.study_minutes_max "
                    f"({prof['limits']['study_minutes_max']} min)")
    return errs


def check_calibration(st, prof) -> list[str]:
    b = _block(st, "calibration")
    errs = [] if _num(b.get("pitch_um")) and b["pitch_um"] > 0 else ["calibration.pitch_um: the micrometer's "
                                                                     "pitch in um, more than 0"]
    lo, hi = prof["zoom"]["positions"]
    zp = b.get("zoom_positions", [])
    if not isinstance(zp, list) or not all(isinstance(z, int) and not isinstance(z, bool) and lo <= z <= hi for z in zp) or len(zp) > 16:
        errs.append(f"calibration.zoom_positions: up to 16 whole numbers {lo}..{hi}")
    if "zoom" in _block(st, "setup") or "zoom_position" in _block(st, "setup"):
        if zp:
            errs.append("calibration: zoom_positions or setup's zoom, not both")
    r = b.get("region")
    if r is not None and not (isinstance(r, list) and len(r) == 4 and all(_num(v) and 0 <= v <= 1 for v in r)
                              and r[0] < r[2] and r[1] < r[3]):
        errs.append("calibration.region: [left, top, right, bottom], fractions 0..1, left < right and top < bottom")
    return errs


def _point_ok(p) -> bool:
    return isinstance(p, list) and len(p) == 2 and all(_num(v) and 0 <= v <= 1 for v in p)


def check_measure(st, prof) -> list[str]:
    b = _block(st, "measure")
    errs = [f"measure.{k}: needed" for k in ("request", "study", "what", "points") if k not in b]
    pts = b.get("points") if isinstance(b.get("points"), list) else []
    if pts and not all(_point_ok(p) for p in pts):
        errs.append("measure.points: [[fx, fy], ...], each between 0 and 1")
    need = 3 if b.get("what") == "area" else 2
    if "points" in b and len(pts) < need:
        errs.append(f"measure.points: {need} or more for {b.get('what')}")
    return errs


def check_efi(st, prof) -> list[str]:
    b = _block(st, "efi")
    r = b.get("range_um")
    errs = [] if _num(r) and r > 0 else ["efi.range_um: the Z range in um, more than 0"]
    lim = prof["limits"].get("z_travel_um") or 0
    if not errs and lim:
        far = r / 2 if b.get("around", "center") == "center" else r
        if far > lim:
            errs.append(f"efi: the scan reaches {far:g} um from the focus (range_um {r:g}, around "
                        f"{b.get('around', 'center')}): more than limits.z_travel_um ({lim})")
    if not lim and not config.simulated():
        errs.append("efi moves Z: profile limits.z_travel_um is 0; a person sets it (dsxt profile set "
                    "limits.z_travel_um 3000)")
    return errs


def stack_slices(st: dict, prof: dict) -> int | None:
    """How many slices a stack study takes, when its zoom is known (asked in setup), else None (worked out at the
    instrument from the zoom shown)."""
    from . import optics
    b, setup = _block(st, "stack"), _block(st, "setup")
    zoom = setup.get("zoom")
    if zoom is None and isinstance(setup.get("zoom_position"), int) and not isinstance(setup.get("zoom_position"), bool):
        zoom = (optics.zoom_row(prof["zoom"]["table"], setup["zoom_position"]) or {}).get("zoom")
    fine = optics.z_step_um(zoom) if _num(zoom) else None
    if not fine or not _num(b.get("range_um")) or b["range_um"] <= 0:
        return None
    presses = max(1, round(float(b["step_um"]) / fine)) if b.get("step_um") else DEFAULT_PRESSES
    return int(b["range_um"] // (presses * fine)) + 1


DEFAULT_PRESSES = 2      # DSX-BSW's own Fine pitch: 241.7 um at x1.0 (round 8), 71.0 at x2.5 (S4): two fine presses


def check_stack(st, prof) -> list[str]:
    b = _block(st, "stack")
    r, step = b.get("range_um"), b.get("step_um")
    errs = [] if _num(r) and r > 0 else ["stack.range_um: the Z range in um, more than 0"]
    if step is not None and not (_num(step) and step > 0):
        errs.append("stack.step_um: um between slices, more than 0")
    if "compare" in b and not (isinstance(b["compare"], str) and b["compare"]):
        errs.append("stack.compare: the name of an efi study of this request")
    w = b.get("window_px")
    if w is not None and not (isinstance(w, int) and not isinstance(w, bool) and 3 <= w <= 41 and w % 2):
        errs.append("stack.window_px: an odd whole number 3..41")
    lim = prof["limits"].get("z_travel_um") or 0
    if not errs and lim:
        far = r / 2 if b.get("around", "center") == "center" else r
        if far > lim:
            errs.append(f"stack: it reaches {far:g} um from the focus (range_um {r:g}, around "
                        f"{b.get('around', 'center')}): more than limits.z_travel_um ({lim})")
    if not lim and not config.simulated():
        errs.append("stack moves Z: profile limits.z_travel_um is 0; a person sets it (dsxt profile set "
                    "limits.z_travel_um 3000)")
    n = stack_slices(st, prof) if not errs else None
    if n is not None and n < 3:
        errs.append(f"stack: {n} slice(s) at this zoom; 3 or more are needed (a larger range_um or smaller step_um)")
    if n is not None and n > 100:
        errs.append(f"stack: {n} slices; at most 100 (a larger step_um or a smaller range_um)")
    return errs


KIND_CHECKS = {"stack": check_stack, "efi": check_efi, "series": check_series, "calibration": check_calibration,
               "measure": check_measure}


def order(studies: dict) -> list[str]:
    def k(name):
        st = studies[name] if isinstance(studies[name], dict) else {}
        parts = re.split(r"(\d+)", name)
        return (st.get("order", 0) if isinstance(st.get("order"), int) and not isinstance(st.get("order"), bool) else 0,
                [int(p) if p.isdigit() else p for p in parts])
    return sorted(studies, key=k)
