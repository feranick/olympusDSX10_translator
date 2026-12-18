"""plan.py: time estimates, from what phase 0 measured on the instrument (README rounds 2-7).

Each estimate lists its parts and which timings are still assumed; phase 2 replaces them with learned ones.
"""
from __future__ import annotations

# seconds, with where each number comes from
TIMES = {
    "read": (8.0, "measured: one light read of DSX-BSW's tree, ~7.5 s (C2, 2026-12-08)"),
    "setting": (10.0, "measured: one read, a slider or toggle set and read back (C2)"),
    "zoom": (18.0, "measured: one read and the slider (C2: 18 s for 3 steps)"),
    "method": (10.0, "measured: one read, select, ~1 s (C2)"),
    "exposure": (12.0, "measured: one read, AUTO off, ~3 s to settle (C2)"),
    "autosave": (10.0, "measured: one read, the fields with focus in and out (C1, C2)"),
    "autofocus": (15.0, "measured: one read and ~7 s (C4)"),
    "snap": (17.0, "measured: two reads and 2.5-5 s to the file (C1, C2)"),
    "png": (1.0, "assumed: the PNG preview from the .dsx"),
    "setup_3d": (20.0, "assumed: 3D selected, mode, Range tab, Manual, base, range (one read each)"),
    "scan_step": (3.0, "assumed: one Z step of DSX-BSW's 3D scan"),
    "z_press": (4.5, "measured: one press of DSX-BSW's Z button settled, 3-4.8 s (round 9)"),
    "z_call": (8.0, "assumed: the read before a Z move (a light read, C2)"),
    "reconstruct": (10.0, "assumed: dsxt's reconstruction of a stack (numpy; ~0.4 s per 256 px slice set here)"),
    "analysis": (0.5, "assumed: dsxt's own computing per image (numpy: drift 0.03 s, period 0.02 s, the file read)"),
    "go_ahead": (0.0, "the operator's time is not part of the estimate"),
    "restore": (10.0, "measured: one read per setting put back (C2)"),
}


def _block(st: dict, name: str) -> dict:
    return st.get(name) if isinstance(st.get(name), dict) else {}


def _series(st: dict, parts: list) -> list:
    b = _block(st, "series")
    n = b.get("count") if isinstance(b.get("count"), int) else 2
    gap = b.get("interval_s", 0) if isinstance(b.get("interval_s", 0), (int, float)) else 0
    each = max(float(gap), TIMES["snap"][0])
    return parts + [("autosave", TIMES["autosave"][0]), (f"snap x{n}", TIMES["snap"][0] + (n - 1) * each),
                    ("analysis", n * TIMES["analysis"][0]), ("restore", TIMES["restore"][0])]


def _calibration(st: dict, parts: list) -> list:
    zp = _block(st, "calibration").get("zoom_positions") or [None]
    n = len(zp) if isinstance(zp, list) else 1
    moves = sum(1 for z in zp if z is not None) if isinstance(zp, list) else 0
    return parts + [("autosave", TIMES["autosave"][0]), (f"zoom x{moves}", moves * TIMES["zoom"][0]),
                    (f"snap x{n}", n * TIMES["snap"][0]), ("analysis", n * TIMES["analysis"][0]),
                    ("restore", TIMES["restore"][0])]


def _measure(st: dict, parts: list) -> list:
    return [("analysis", TIMES["analysis"][0])]


def _efi(st: dict, parts: list) -> list:
    """The scan's steps are DSX-BSW's to pick (round 8: ~140 um at x1.4 Fine, x2.5 Fast): estimated at 140 um."""
    r = _block(st, "efi").get("range_um")
    steps = int(r // 140) + 1 if isinstance(r, (int, float)) and r > 0 else 2
    return parts + [("autosave", TIMES["autosave"][0]), ("setup_3d", TIMES["setup_3d"][0]),
                    (f"scan_step x{steps}", TIMES["scan_step"][0] * steps + TIMES["snap"][0]),
                    ("back to 2D", TIMES["setting"][0]), ("analysis", TIMES["analysis"][0]),
                    ("restore", TIMES["restore"][0] + TIMES["setup_3d"][0])]


def _stack(st: dict, parts: list) -> list:
    """Each slice: a Z move (a read and its presses) and a capture; Z to the start and back; estimated at 15 slices
    of one press when the zoom is not asked."""
    from . import format as F, profile
    n = F.stack_slices(st, profile.load()) or 15
    move = TIMES["z_call"][0] + TIMES["z_press"][0]
    return parts + [("autosave", TIMES["autosave"][0]),
                    ("to start and back", 2 * (TIMES["z_call"][0] + (n - 1) / 2 * TIMES["z_press"][0])),
                    (f"z_step x{n - 1}", (n - 1) * move), (f"snap x{n}", n * TIMES["snap"][0]),
                    ("reconstruct", TIMES["reconstruct"][0]), ("restore", TIMES["restore"][0])]


def images(st: dict) -> int:
    """How many images a study takes (limits.images_max is per request)."""
    kind = st.get("kind")
    if kind == "image":
        acq = _block(st, "acquire")
        return acq.get("count", 1) if isinstance(acq.get("count", 1), int) else 1
    if kind == "series":
        n = _block(st, "series").get("count")
        return n if isinstance(n, int) else 2
    if kind == "calibration":
        zp = _block(st, "calibration").get("zoom_positions")
        return len(zp) if isinstance(zp, list) and zp else 1
    if kind == "stack":
        from . import format as F, profile
        return F.stack_slices(st, profile.load()) or 15
    return 1 if kind == "efi" else 0


KIND_PARTS = {"stack": _stack, "efi": _efi, "series": _series, "calibration": _calibration, "measure": _measure}


def estimate(st: dict) -> dict:
    kind = st.get("kind")
    setup = st.get("setup") if isinstance(st.get("setup"), dict) else {}
    acq = st.get("acquire") if isinstance(st.get("acquire"), dict) else {}
    parts: list[tuple[str, float]] = [("read", TIMES["read"][0])]
    for keys, part in ((("zoom", "zoom_position"), "zoom"), (("method",), "method"), (("brightness",), "setting"),
                       (("exposure", "exposure_ms"), "exposure")):
        if any(k in setup for k in keys):
            parts.append((part if part != "setting" else "brightness", TIMES[part][0]))
    if kind == "image":
        if acq.get("autofocus"):
            parts.append(("autofocus", TIMES["autofocus"][0]))
        parts.append(("autosave", TIMES["autosave"][0]))
        n = acq.get("count", 1) if isinstance(acq.get("count", 1), int) else 1
        parts.append((f"snap x{n}", n * TIMES["snap"][0]))
        if st.get("images"):
            parts.append(("png", n * TIMES["png"][0]))
    elif kind == "focus":
        parts.append(("autofocus", TIMES["autofocus"][0]))
    elif kind in KIND_PARTS:
        parts = KIND_PARTS[kind](st, parts)
    else:
        return {"minutes": None, "parts": {}, "note": f"{kind}: estimated from phase {3}"}
    if kind not in KIND_PARTS:
        parts.append(("restore", TIMES["restore"][0]))
    total = sum(v for _, v in parts)
    assumed = sorted({k.split(" ")[0] for k, _ in parts
                      if TIMES.get(k.split(" ")[0], TIMES["setting"])[1].startswith("assumed")})
    return {"minutes": round(total / 60, 2), "seconds": round(total, 1),
            "parts": {k: round(v, 1) for k, v in parts}, "assumed": assumed}
