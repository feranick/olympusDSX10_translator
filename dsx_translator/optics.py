"""optics.py: DSX-BSW's sliders in physical units, from what round 7 measured (tools/probe_dsx.py curve).

- Zoom: slider positions 0-15 -> the status bar's zoom, the field of view, um per image pixel (the 1200-pixel image
  keeps 1160 after the 20-pixel shake margins: pixel = view / 1160; the file agrees, 5.3850 um at x1.0).
- Exposure: slider positions -> ms; not one exponential (round 7: the fit was off by up to 1800 %), so a table
  interpolated in log(ms).

The profile carries both tables (a person can correct them); these are its defaults and the simulator's truth.
"""
from __future__ import annotations

import math

# position, zoom (status bar), view um, lblOverallValue (round 7, DSX10-SXLOB3X)
ZOOM = [(0, 1.0, 6247, 24), (1, 1.1, 5830, 26), (2, 1.4, 4373, 35), (3, 1.8, 3498, 44), (4, 2.1, 2915, 53),
        (5, 2.5, 2499, 62), (6, 2.9, 2186, 70), (7, 3.6, 1749, 88), (8, 4.3, 1458, 106), (9, 5.0, 1249, 124),
        (10, 5.7, 1093, 141), (11, 6.6, 951, 163), (12, 7.1, 875, 177), (13, 8.6, 729, 212), (14, 9.3, 673, 230),
        (15, 10.0, 625, 248)]
EXPOSURE = [(0, 0.04), (25, 1.10), (50, 2.00), (75, 3.65), (100, 6.65), (150, 22.1), (200, 73.2), (250, 680.0),
            (300, 8660.0)]
PIXELS_KEPT = 1160


def zoom_table() -> list[dict]:
    return [{"position": p, "zoom": z, "view_um": v, "pixel_um": round(v / PIXELS_KEPT, 4)} for p, z, v, _ in ZOOM]


def exposure_table() -> list[list[float]]:
    return [[p, ms] for p, ms in EXPOSURE]


def zoom_row(table: list[dict], position: int) -> dict | None:
    return next((r for r in table if int(r["position"]) == int(position)), None)


def position_for_zoom(table: list[dict], zoom: float, tol: float = 0.05) -> int | None:
    """The slider position whose zoom is this one (within tol); None when no position has it."""
    best = min(table, key=lambda r: abs(r["zoom"] - zoom))
    return int(best["position"]) if abs(best["zoom"] - zoom) <= tol else None


def _interp(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def _segment(table, x, key):
    pts = sorted(table, key=lambda r: r[key])
    for a, b in zip(pts, pts[1:]):
        if a[key] <= x <= b[key]:
            return a, b
    return None


def ms_at(table: list[list[float]], position: float) -> float | None:
    """ms at a slider position: log-linear between the measured points; None outside them."""
    seg = _segment(table, position, 0)
    if not seg:
        return None
    (p0, m0), (p1, m1) = seg
    return math.exp(_interp(position, p0, p1, math.log(m0), math.log(m1)))


def position_for_ms(table: list[list[float]], ms: float) -> int | None:
    """The slider position for ms (rounded to a whole position); None outside the measured range."""
    if ms <= 0:
        return None
    seg = _segment(table, ms, 1)
    if not seg:
        return None
    (p0, m0), (p1, m1) = seg
    return int(round(_interp(math.log(ms), math.log(m0), math.log(m1), p0, p1)))


def ms_range(table: list[list[float]]) -> tuple[float, float]:
    ms = [m for _, m in table]
    return min(ms), max(ms)
