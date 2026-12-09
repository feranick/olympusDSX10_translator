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
    "go_ahead": (0.0, "the operator's time is not part of the estimate"),
    "restore": (10.0, "measured: one read per setting put back (C2)"),
}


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
    else:
        return {"minutes": None, "parts": {}, "note": f"{kind}: estimated from phase {3}"}
    parts.append(("restore", TIMES["restore"][0]))
    total = sum(v for _, v in parts)
    assumed = sorted({k.split(" ")[0] for k, _ in parts
                      if TIMES.get(k.split(" ")[0], TIMES["setting"])[1].startswith("assumed")})
    return {"minutes": round(total / 60, 2), "seconds": round(total, 1),
            "parts": {k: round(v, 1) for k, v in parts}, "assumed": assumed}
