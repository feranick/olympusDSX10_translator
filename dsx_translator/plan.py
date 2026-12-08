"""plan.py: time estimates, from what phase 0 measured on the instrument (README rounds 2-6).

Each estimate lists its parts and which timings are still assumed; phase 2 replaces them with learned ones.
"""
from __future__ import annotations

# seconds, with where each number comes from
TIMES = {
    "read": (3.0, "measured: one cached read of DSX-BSW's tree, 2-4 s"),
    "setting": (2.0, "measured: a slider or toggle set and read back, 1-4 s"),
    "zoom": (5.0, "measured: zoom 0 -> 2 reached in 4.2 s"),
    "method": (8.0, "assumed: BF -> DF by hand took ~6 s in round 2"),
    "autofocus": (8.0, "measured: about 7 s (round 2)"),
    "snap": (6.0, "measured: 3.5 s to the file with Auto save on (round 6); 13.5 s without (round 4)"),
    "png": (1.0, "assumed: the PNG preview from the .dsx"),
    "go_ahead": (0.0, "the operator's time is not part of the estimate"),
    "restore": (6.0, "assumed: putting the set-up back"),
}


def estimate(st: dict) -> dict:
    kind = st.get("kind")
    setup = st.get("setup") if isinstance(st.get("setup"), dict) else {}
    acq = st.get("acquire") if isinstance(st.get("acquire"), dict) else {}
    parts: list[tuple[str, float]] = [("read", TIMES["read"][0])]
    if "zoom_position" in setup:
        parts.append(("zoom", TIMES["zoom"][0]))
    if "method" in setup:
        parts.append(("method", TIMES["method"][0]))
    for k in ("brightness", "exposure"):
        if k in setup:
            parts.append((k, TIMES["setting"][0]))
    if kind == "image":
        if acq.get("autofocus"):
            parts.append(("autofocus", TIMES["autofocus"][0]))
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
