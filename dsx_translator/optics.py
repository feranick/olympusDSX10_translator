"""optics.py: DSX-BSW's sliders in physical units, from what round 7 measured (tools/probe_dsx.py curve).

- Zoom: slider positions 0-15 -> the status bar's zoom, the field of view, um per image pixel (the 1200-pixel image
  keeps 1160 after the 20-pixel shake margins: pixel = view / 1160; the file agrees, 5.3850 um at x1.0).
- Exposure: slider positions -> ms; not one exponential (round 7: the fit was off by up to 1800 %), so a table
  interpolated in log(ms).

The profile carries both tables (a person can correct them); these are its defaults and the simulator's truth.
"""
from __future__ import annotations

import math
import re

# position, zoom (status bar), view um, lblOverallValue (round 7, DSX10-SXLOB3X)
ZOOM = [(0, 1.0, 6247, 24), (1, 1.1, 5830, 26), (2, 1.4, 4373, 35), (3, 1.8, 3498, 44), (4, 2.1, 2915, 53),
        (5, 2.5, 2499, 62), (6, 2.9, 2186, 70), (7, 3.6, 1749, 88), (8, 4.3, 1458, 106), (9, 5.0, 1249, 124),
        (10, 5.7, 1093, 141), (11, 6.6, 951, 163), (12, 7.1, 875, 177), (13, 8.6, 729, 212), (14, 9.3, 673, 230),
        (15, 10.0, 625, 248)]
EXPOSURE = [(0, 0.04), (25, 1.10), (50, 2.00), (75, 3.65), (100, 6.65), (150, 22.1), (200, 73.2), (250, 680.0),
            (300, 8660.0)]
PIXELS_KEPT = 1160

# Z by DSX-BSW's focus buttons (round 9, 2026-12-18, the objective then mounted taken as SXLOB3X): one fine press
# 121 um at x1.0 and 35.7 um at x2.5, so zoom^-1.33 between them; a coarse press twice a fine one; the speed setting
# does not change the step. Other zooms and objectives: assumed by the same power and in proportion to 3 / the
# objective's magnification, until measured; a stack learns the real step from its first press.
Z_FINE_UM = [(1.0, 121.0), (2.5, 35.7)]
Z_POWER = math.log(Z_FINE_UM[1][1] / Z_FINE_UM[0][1]) / math.log(Z_FINE_UM[1][0] / Z_FINE_UM[0][0])


def zoom_table() -> list[dict]:
    return [{"position": p, "zoom": z, "view_um": v, "pixel_um": round(v / PIXELS_KEPT, 4)} for p, z, v, _ in ZOOM]


def exposure_table() -> list[list[float]]:
    return [[p, ms] for p, ms in EXPOSURE]


TABLE_OBJECTIVE = "DSX10-SXLOB3X"      # the objective the measured table (ZOOM) was taken with


def magnification(prof: dict, objective: str | None) -> float | None:
    """An objective's magnification: the profile's, else the number before the X in its name (DSX10-SXLOB10X)."""
    if not objective:
        return None
    m = ((prof.get("objectives") or {}).get(objective) or {}).get("magnification")
    if m:
        return float(m)
    g = re.search(r"(\d+(?:\.\d+)?)X$", str(objective))
    return float(g.group(1)) if g else None


def table_for(prof: dict, objective: str | None = None, mag: float | None = None) -> list[dict]:
    """The zoom table for this objective (by name, or by magnification as a file records it): one measured for it
    (profile zoom.tables.<objective>), else the measured one scaled by the magnifications (the field of view and the
    pixel go as 1/magnification; the zoom positions are the same), its rows marked scaled. Unknown: the measured."""
    z = prof["zoom"]
    base_obj = z.get("objective") or TABLE_OBJECTIVE
    mag = mag or magnification(prof, objective)
    for name, t in (z.get("tables") or {}).items():
        if (objective and name == objective) or (not objective and mag and magnification(prof, name) == mag):
            return t
    base_mag = magnification(prof, base_obj)
    if not mag or not base_mag or objective == base_obj or abs(mag - base_mag) < 1e-9:
        return z["table"]
    f = base_mag / mag
    return [{**r, "view_um": round(r["view_um"] * f, 1), "pixel_um": round(r["pixel_um"] * f, 4),
             "scaled_from": base_obj} for r in z["table"]]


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


def z_step_um(zoom: float | None, objective_x: float | None = None, size: str = "fine") -> float | None:
    """One press of DSX-BSW's fine (or coarse) Z button at this zoom, um (Z_FINE_UM; assumed off its two points)."""
    if not zoom:
        return None
    fine = Z_FINE_UM[0][1] * (float(zoom) / Z_FINE_UM[0][0]) ** Z_POWER
    if objective_x:
        fine *= 3.0 / float(objective_x)
    return round(fine * (2 if size == "coarse" else 1), 2)
