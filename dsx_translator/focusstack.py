"""focusstack.py: a height map and an all-in-focus image from a stack of images taken at known Z (the `stack` kind).

dsxt's own 3D from a focus stack (planning.md section 11), done without the instrument from the saved .dsx files,
so `dsxt reconstruct` computes it again with other settings. numpy only (planning 11: OpenCV only if real stacks
ask for it).

1. Each image's green channel (analysis.gray); optionally aligned to the middle slice (analysis.drift: a shift found
   with a good match is undone by a Fourier shift; none is applied otherwise).
2. A focus measure per pixel and slice: the sum-modified Laplacian over a square window (window_px) - how sharp the
   neighbourhood is.
3. Per pixel, the slice where it is largest; the Z of best focus between slices from a parabola fitted to the log
   of the measure around it (a Gaussian focus curve), its width the stack's own (the median over the image) and only
   its centre fitted per pixel, over the slices within about half that width (1 to 3 on each side). S4 at the DSX
   (2026-12-18, a coin, 13 slices 71 um apart): the free three-point parabola pulled heights toward the slices'
   levels (against DSX-BSW's map: a slope of 1.47 with all slices, 1.39 and 1.08 with every other one); with the
   width fixed, 1.17 (1.24 and 1.06), half the median difference. The curve's width (focus_fwhm_um) says how far
   apart slices can be: a few to its width.
4. Confidence: the peak against the pixel's mean measure over the stack (`ratio`). No height where the ratio is under
   min_ratio, where the peak is the first or last slice (the surface may lie outside the stack), where there is
   no texture at all, or where the sharpest image is nearly black around the pixel (DARK_GREY: a shadowed edge).
5. Height in um above the stack's lowest slice (far raises the readout: round 9, so a higher point focuses at a
   higher readout); optionally the best-fit plane removed (tilt: then um above the flattened map's lowest point).
6. The all-in-focus image: each pixel from its sharpest slice.

What it is not: a calibrated measurement. Z comes from DSX-BSW's readout (whole um); heights between slices are
interpolated; featureless, sloped beyond the depth of field, or shiny areas give no height. The outputs say so.
"""
from __future__ import annotations

import json
import math
import warnings
from pathlib import Path

import numpy as np
from PIL import Image

from . import analysis, dsximage, store

DEFAULTS = {"window_px": 21, "min_ratio": 1.3, "align": True, "tilt": False}   # 21: S1b and S4 at the DSX, 2026-12-18
DARK_GREY = 15             # no height where the sharpest image's neighbourhood is darker (of 255): S4 at the DSX,
                           # 2026-12-18, the darkest 2.6% (a relief's shadowed edge) differed from DSX-BSW's by 25 um
MAP_CELLS = 240            # the interactive page's map: at most this many cells on its longer side (block means)
ABOUT = ("dsxt's reconstruction from a focus stack (focusstack.py): per pixel the Z of sharpest focus between the "
         "slices; Z from DSX-BSW's readout (whole um), heights interpolated between slices; no height where the "
         "focus is not clear (featureless, outside the stack, too steep). Not a calibrated measurement; DSX-BSW's own "
         "3D (efi) is the instrument's.")


# ---------------------------------------------------------------- the focus measure
def box_mean(a: np.ndarray, r: int) -> np.ndarray:
    """The mean over a (2r+1)-square around each pixel (edges repeated), by an integral image."""
    if r <= 0:
        return a.astype(np.float64)
    p = np.pad(a.astype(np.float64), r + 1, mode="edge")
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    h, w = a.shape
    s = c[k:k + h, k:k + w] - c[0:h, k:k + w] - c[k:k + h, 0:w] + c[0:h, 0:w]
    return s / (k * k)


def focus_measure(g: np.ndarray, window_px: int) -> np.ndarray:
    """The sum-modified Laplacian: |2g - left - right| + |2g - up - down|, averaged over the window."""
    p = np.pad(g, 1, mode="edge")
    c = p[1:-1, 1:-1]
    ml = np.abs(2 * c - p[1:-1, :-2] - p[1:-1, 2:]) + np.abs(2 * c - p[:-2, 1:-1] - p[2:, 1:-1])
    return box_mean(ml, max(0, int(window_px) // 2)).astype(np.float32)


def _shift_phase(h: int, w: int, dx: float, dy: float) -> np.ndarray:
    """Fourier phase ramp for shifting a real (h, w) image by (-dx, -dy) in rfft2 space."""
    ky = np.fft.fftfreq(h)[:, None]
    kx = np.fft.rfftfreq(w)[None, :]
    return np.exp(2j * np.pi * (kx * dx + ky * dy))


def fourier_shift(a: np.ndarray, dx: float, dy: float, phase: np.ndarray | None = None) -> np.ndarray:
    """a moved by (-dx, -dy): a feature found dx right and dy down of where it is in the reference goes back."""
    h, w = a.shape
    ph = _shift_phase(h, w, dx, dy) if phase is None else phase
    return np.fft.irfft2(np.fft.rfft2(a) * ph, s=(h, w))


# ---------------------------------------------------------------- the reconstruction
def _curvature_at(L: np.ndarray, z: np.ndarray, sy: np.ndarray, sx: np.ndarray, bs: np.ndarray,
                  half: int, scale: float) -> np.ndarray:
    """Per-pixel log-parabola curvature over best-half..best+half, evaluated only on the 1D selected pixels (sy, sx)
    by closed-form 3x3 normal equations (no (h, w, 3, 3) tensor allocation)."""
    n, m = len(z), len(bs)
    zb = z[bs]
    inv = 1.0 / scale
    s0 = np.zeros(m, dtype=np.float64)
    s1 = np.zeros(m, dtype=np.float64)
    s2 = np.zeros(m, dtype=np.float64)
    s3 = np.zeros(m, dtype=np.float64)
    s4 = np.zeros(m, dtype=np.float64)
    t0 = np.zeros(m, dtype=np.float64)
    t1 = np.zeros(m, dtype=np.float64)
    t2 = np.zeros(m, dtype=np.float64)
    for d in range(-half, half + 1):
        k = bs + d
        ok = (k >= 0) & (k < n)
        kc = np.clip(k, 0, n - 1)
        zc = np.where(ok, (z[kc] - zb) * inv, 0.0)
        w = ok.astype(np.float64)
        lk = L[kc, sy, sx].astype(np.float64)
        w1 = w * zc
        w2 = w1 * zc
        s0 += w
        s1 += w1
        s2 += w2
        s3 += w2 * zc
        s4 += w2 * zc * zc
        t0 += w * lk
        t1 += w1 * lk
        t2 += w2 * lk
    d0 = s0 + 1e-9
    d2 = s2 + 1e-9
    d4 = s4 + 1e-9
    c00 = d2 * d0 - s1 * s1
    c10 = s1 * s2 - s3 * d0
    c20 = s3 * s1 - d2 * s2
    det = d4 * c00 + s3 * c10 + s2 * c20
    with np.errstate(invalid="ignore", divide="ignore"):
        return ((t2 * c00 + t1 * c10 + t0 * c20) / det) * (inv * inv)


def peak_z(fm: np.ndarray, z: np.ndarray, best: np.ndarray, sure: np.ndarray) -> tuple[np.ndarray, dict]:
    """The Z of best focus per pixel: a log-parabola (a Gaussian focus curve) whose width is the stack's own (the
    median curvature over the pixels `sure` of their peak) and whose centre is fitted per pixel, by least squares
    over the slices within about half the curve's width of the peak (1 to 3 on each side)."""
    n = len(z)
    zb0 = z[best].astype(np.float64)
    sy, sx = np.nonzero(sure)
    if len(sy) < 50:                                # too few clear peaks for a width: the slice's own Z
        return zb0, {"how": "slice", "why": "too few clear focus peaks for a curve width"}
    eps = np.float32(1e-6 * max(float(np.percentile(fm.max(axis=0), 99)), 1e-12))
    L = np.log(fm.astype(np.float32, copy=False) + eps)
    step = float(np.median(np.diff(z)))
    scale = step if step > 0 else 1.0
    bs = best[sy, sx]
    a1 = _curvature_at(L, z, sy, sx, bs, 1, scale)
    neg1 = a1[a1 < 0]
    if len(neg1) < 50:                              # too few clear peaks for a width: the slice's own Z
        return zb0, {"how": "slice", "why": "too few clear focus peaks for a curve width"}
    fwhm = 2 * math.sqrt(math.log(2) / -float(np.median(neg1)))
    half = int(min(3, max(1, round(fwhm / (2 * step)))))
    if half > 1:
        a_h = _curvature_at(L, z, sy, sx, bs, half, scale)
        negh = a_h[a_h < 0]
        a = float(np.median(negh)) if len(negh) >= 50 else float(np.median(neg1))
    else:
        a = float(np.median(neg1))
    fwhm = 2 * math.sqrt(math.log(2) / -a)
    # a fixed: L - a zc^2 = beta zc + gamma, least squares per pixel (streamed over offsets)
    s0 = np.zeros(best.shape, dtype=np.float64)
    s1 = np.zeros(best.shape, dtype=np.float64)
    s2 = np.zeros(best.shape, dtype=np.float64)
    t0 = np.zeros(best.shape, dtype=np.float64)
    t1 = np.zeros(best.shape, dtype=np.float64)
    lo = np.full(best.shape, np.inf, dtype=np.float64)
    hi = np.full(best.shape, -np.inf, dtype=np.float64)
    for d in range(-half, half + 1):
        k = best + d
        ok = (k >= 0) & (k < n)
        kc = np.clip(k, 0, n - 1)
        zc = np.where(ok, z[kc] - zb0, 0.0)
        lk = np.take_along_axis(L, kc[None], 0)[0].astype(np.float64)
        ri = np.where(ok, lk - a * zc * zc, 0.0)
        s0 += ok
        s1 += zc
        s2 += zc * zc
        t0 += ri
        t1 += zc * ri
        lo = np.where(ok, np.minimum(lo, zc), lo)
        hi = np.where(ok, np.maximum(hi, zc), hi)
    det = s0 * s2 - s1 * s1
    with np.errstate(invalid="ignore", divide="ignore"):
        beta = np.where(det > 0, (s0 * t1 - s1 * t0) / det, 0.0)
    v = np.clip(np.nan_to_num(-beta / (2 * a)), lo, hi)
    return zb0 + v, {"how": "log-parabola, the stack's width, centre per pixel", "points_each_side": half,
                     "focus_fwhm_um": round(fwhm, 1), "step_um": round(step, 2),
                     "slices_per_fwhm": round(fwhm / step, 2)}


def reconstruct(paths: list, z_um: list, window_px: int = DEFAULTS["window_px"], min_ratio: float = 1.3,
                align: bool = True, tilt: bool = False) -> dict:
    """The height map (um above the lowest slice; nan: no height), the all-in-focus RGB image and what was done."""
    if len(paths) != len(z_um) or len(paths) < 3:
        raise ValueError("a stack needs 3 images or more, each with its Z")
    order = np.argsort(np.asarray(z_um, dtype=np.float64), kind="stable")
    paths = [Path(paths[k]) for k in order]
    z = np.asarray(z_um, dtype=np.float64)[order]
    if np.any(np.diff(z) <= 0):
        raise ValueError(f"two slices at the same Z ({z.tolist()}): the readout did not move between them")
    n, mid = len(paths), len(paths) // 2
    ref_img = dsximage.pixels(paths[mid])
    ref = analysis.gray(ref_img)
    h, w = ref.shape
    shifts, fm = [], np.empty((n, h, w), dtype=np.float32)
    best = np.zeros((h, w), dtype=np.intp)
    best_fm = np.full((h, w), -np.inf, dtype=np.float32)
    aif = np.zeros((h, w, 3), dtype=np.uint8)
    for k, p in enumerate(paths):
        img = ref_img if k == mid else dsximage.pixels(p)
        if img.shape[:2] != (h, w):
            raise ValueError(f"{p.name} is {img.shape[1]} x {img.shape[0]}, the stack's middle slice {w} x {h}")
        g = ref if k == mid else analysis.gray(img)
        sh = {"dx_px": 0.0, "dy_px": 0.0, "match": 1.0, "applied": False}
        ph = None
        if align and k != mid:
            d = analysis.drift(ref, g)
            sh = {**d, "applied": bool(d["match"] >= 0.5 and 0.25 <= math.hypot(d["dx_px"], d["dy_px"]) <= 40)}
            if sh["applied"]:
                ph = _shift_phase(h, w, d["dx_px"], d["dy_px"])
                g = fourier_shift(g, d["dx_px"], d["dy_px"], phase=ph)
        shifts.append(sh)
        fmk = focus_measure(g, window_px)
        fm[k] = fmk
        better = fmk > best_fm
        if better.any():
            best_fm[better] = fmk[better]
            best[better] = k
            if ph is not None:
                aif[better, 0] = np.clip(fourier_shift(img[..., 0].astype(np.float64), sh["dx_px"],
                                                       sh["dy_px"], phase=ph)[better], 0, 255).astype(np.uint8)
                aif[better, 1] = np.clip(g[better], 0, 255).astype(np.uint8)
                aif[better, 2] = np.clip(fourier_shift(img[..., 2].astype(np.float64), sh["dx_px"],
                                                       sh["dy_px"], phase=ph)[better], 0, 255).astype(np.uint8)
            else:
                aif[better] = img[better]
    fmax = best_fm.astype(np.float64)
    mean = fm.mean(axis=0, dtype=np.float64)
    ratio = fmax / np.maximum(mean, 1e-12)
    inner = (best > 0) & (best < n - 1)
    zb, fit = peak_z(fm, z, best, inner & (ratio >= min_ratio))
    textured = fmax > 0.02 * float(np.percentile(fmax, 99))
    margin = int(math.ceil(max([abs(s["dx_px"]) for s in shifts if s["applied"]]
                               + [abs(s["dy_px"]) for s in shifts if s["applied"]] + [0])))
    edge = np.zeros((h, w), dtype=bool)
    if margin:
        edge[:margin], edge[-margin:], edge[:, :margin], edge[:, -margin:] = True, True, True, True
    dark = box_mean(analysis.gray(aif), max(0, int(window_px) // 2)) < DARK_GREY
    ok = (ratio >= min_ratio) & inner & textured & ~edge & ~dark
    height = np.where(ok, zb - z[0], np.nan)
    plane = None
    if tilt and ok.sum() >= 100:
        yy, xx = np.nonzero(ok)
        pick = np.linspace(0, len(xx) - 1, min(len(xx), 50000)).astype(int)
        a = np.c_[xx[pick], yy[pick], np.ones(len(pick))]
        coef, *_ = np.linalg.lstsq(a, height[yy[pick], xx[pick]], rcond=None)
        gy, gx = np.mgrid[0:h, 0:w]
        height = height - (coef[0] * gx + coef[1] * gy + coef[2])
        height -= np.nanmin(height)              # flattened: um above its lowest point
        plane = {"um_per_px_x": float(coef[0]), "um_per_px_y": float(coef[1])}
    return {"height": height, "aif": aif, "best": best, "ratio": ratio, "ok": ok, "edge": edge, "z": z.tolist(),
            "files": [str(p) for p in paths], "shifts": shifts, "plane": plane, "fit": fit,
            "counts": {"pixels": int(h * w), "with_height": int(ok.sum()), "at_first_or_last": int((~inner).sum()),
                       "unclear": int(((ratio < min_ratio) & inner).sum()), "featureless": int((~textured).sum()),
                       "dark": int(dark.sum()),
                       "edge": int(edge.sum())},
            "settings": {"window_px": int(window_px), "min_ratio": float(min_ratio), "align": bool(align),
                         "tilt": bool(tilt)}}


# ---------------------------------------------------------------- outputs
def height_stats(height: np.ndarray) -> dict:
    v = height[np.isfinite(height)]
    if not v.size:
        return {"with_height": 0.0}
    p1, p50, p99 = np.percentile(v, [1, 50, 99])
    return {"with_height": round(float(v.size / height.size), 4), "min_um": round(float(v.min()), 2),
            "p1_um": round(float(p1), 2), "median_um": round(float(p50), 2), "p99_um": round(float(p99), 2),
            "max_um": round(float(v.max()), 2), "span_um": round(float(p99 - p1), 2)}


def height_png(height: np.ndarray, png: Path, max_px: int = 600) -> dict:
    """Grey from the 1st (black) to the 99th percentile (white) of the heights found; red where none was found."""
    v = height[np.isfinite(height)]
    lo, hi = (np.percentile(v, [1, 99]) if v.size else (0.0, 1.0))
    g = np.clip((np.nan_to_num(height, nan=lo) - lo) / ((hi - lo) or 1.0) * 255, 0, 255).astype(np.uint8)
    rgb = np.dstack([g, g, g])
    rgb[~np.isfinite(height)] = (200, 40, 40)
    im = Image.fromarray(rgb)
    step = max(1, -(-max(im.size) // max_px))
    if step > 1:
        im = im.reduce(step)
    im.save(png)
    return {"path": str(png), "width": im.width, "height": im.height, "black_um": round(float(lo), 2),
            "white_um": round(float(hi), 2), "red": "no height found"}


def map_cells(height: np.ndarray, pixel_um: float, cells: int = MAP_CELLS) -> tuple[list, list, list]:
    """The height map in block means (nan ignored; a block with no height: None) at most `cells` on a side, with the
    blocks' centres in um from the image's top left."""
    h, w = height.shape
    b = max(1, -(-max(h, w) // cells))
    hh, ww = h // b * b, w // b * b
    blk = height[:hh, :ww].reshape(hh // b, b, ww // b, b)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)          # a block with no height at all: nan, said None
        m = np.nanmean(blk, axis=(1, 3))
    x = [round((j + 0.5) * b * pixel_um, 2) for j in range(m.shape[1])]
    y = [round((i + 0.5) * b * pixel_um, 2) for i in range(m.shape[0])]
    z = [[None if not np.isfinite(v) else round(float(v), 2) for v in row] for row in m]
    return x, y, z


def write_outputs(folder: Path, rec: dict, pixel_um: float | None, meta: dict) -> dict:
    """In the study's folder: stack_height.tif (float32 um, nan: no height), stack_height.png, stack_focused.png
    (the all-in-focus image, full size) and stack_focused_preview.png (at most 600 px: get_image), plot.html (the interactive map, labt's plotpage) and stack.json (what was done)."""
    folder = Path(folder)
    import tifffile
    tif = folder / "stack_height.tif"
    tifffile.imwrite(tif, rec["height"].astype(np.float32), description=json.dumps(
        {"what": "height um above the stack's lowest slice; nan: no height found", "pixel_um": pixel_um,
         "about": ABOUT}))
    hp = height_png(rec["height"], folder / "stack_height.png")
    fim = Image.fromarray(rec["aif"])
    fim.save(folder / "stack_focused.png")                 # full size (S1, 2026-12-18: 4.9 MB, too large for a chat)
    step = max(1, -(-max(fim.size) // 600))
    small = fim.reduce(step) if step > 1 else fim
    small.save(folder / "stack_focused_preview.png")
    st = height_stats(rec["height"])
    out = {"height_tif": str(tif), "height_png": hp,
           "focused_png": {"path": str(folder / "stack_focused_preview.png"), "width": small.width,
                           "height": small.height, "scale": step, "full": str(folder / "stack_focused.png")},
           "height": st}
    try:
        from lab_translator import plotpage
        write_map = plotpage.write_map
    except (ImportError, AttributeError):          # labt before 2026.12.17.8: no map page
        write_map = None
    if write_map and pixel_um:
        try:
            x, y, z = map_cells(rec["height"], pixel_um)
            write_map(folder / "plot.html", meta.get("title") or "Height from the focus stack", "um", "x (um)", "y (um)",
                      x, y, z, {**{k: v for k, v in meta.items() if k != "title"}, "about": ABOUT},
                      meta.get("tool") or "dsxt")
            out["plot_html"] = str(folder / "plot.html")
        except Exception as ex:  # noqa: BLE001 - a plot-page error never aborts a finished reconstruction
            out["plot_html_error"] = f"{type(ex).__name__}: {ex}"[:300]
    store.write_json(folder / "stack.json", {
        "z_um": rec["z"], "files": rec["files"], "shifts": rec["shifts"], "plane": rec["plane"], "fit": rec["fit"],
        "counts": rec["counts"], "settings": rec["settings"], "height": st, "pixel_um": pixel_um, "about": ABOUT})
    return out


def missing_where(rec: dict) -> dict:
    """Where the stack found no height, by how the all-in-focus image looks there (the stack's own evidence: the
    paper test, 2026-12-18, MIX: the paper had heights on 95% though one image's texture called it featureless):
    the share of the image (the alignment's margin left out) without a height, and of it dark (grey < 70) and bright
    (>= 120)."""
    inside = ~rec["edge"]
    none = ~np.isfinite(rec["height"]) & inside
    g = analysis.gray(rec["aif"])
    n = max(1, int(inside.sum()))
    return {"fraction": round(float(none.sum() / n), 3), "dark_fraction": round(float((none & (g < 70)).sum() / n), 3),
            "bright_fraction": round(float((none & (g >= 120)).sum() / n), 3)}


def from_study(study_dir: Path, slices: list[dict], meta: dict, **settings) -> dict:
    """Reconstruct a stack study's slices ([{file, z_um}]) and write its outputs; the summary for its result."""
    use = [s for s in slices if s.get("file") and s.get("z_um") is not None and Path(s["file"]).exists()]
    opts = {**DEFAULTS, **{k: v for k, v in settings.items() if v is not None and k in DEFAULTS}}
    rec = reconstruct([s["file"] for s in use], [s["z_um"] for s in use], **opts)
    px = dsximage.conditions(Path(use[0]["file"])).get("pixel_um")
    out = write_outputs(Path(study_dir), rec, px, meta)
    applied = [s for s in rec["shifts"] if s["applied"]]
    return {"slices_used": len(use), "settings": rec["settings"], "pixel_um": px, "counts": rec["counts"],
            "fit": rec["fit"], "missing": missing_where(rec), "texture": dsximage.texture(rec["aif"]),
            "aligned": {"applied": len(applied), "largest_px": round(max([math.hypot(s["dx_px"], s["dy_px"])
                                                                          for s in applied] or [0.0]), 2)},
            "plane": rec["plane"], **out, "about": ABOUT}


# ---------------------------------------------------------------- against DSX-BSW's own height map (efi)
def _resample(a: np.ndarray, scale: float, shape: tuple[int, int], dx: float = 0.0, dy: float = 0.0) -> np.ndarray:
    """a seen on another grid: output pixel (i, j) at a's (i - c) * scale + c' + dy, (j - c) * scale + c' + dx
    (centres matched), bilinear; nan outside a or where a neighbour is nan."""
    h, w = shape
    ah, aw = a.shape
    yy = (np.arange(h) - (h - 1) / 2) * scale + (ah - 1) / 2 + dy
    xx = (np.arange(w) - (w - 1) / 2) * scale + (aw - 1) / 2 + dx
    y, x = np.meshgrid(yy, xx, indexing="ij")
    y0, x0 = np.floor(y).astype(int), np.floor(x).astype(int)
    fy, fx = y - y0, x - x0
    ok = (y0 >= 0) & (x0 >= 0) & (y0 < ah - 1) & (x0 < aw - 1)
    y0c, x0c = np.clip(y0, 0, ah - 2), np.clip(x0, 0, aw - 2)
    v = (a[y0c, x0c] * (1 - fy) * (1 - fx) + a[y0c + 1, x0c] * fy * (1 - fx) + a[y0c, x0c + 1] * (1 - fy) * fx
         + a[y0c + 1, x0c + 1] * fy * fx)
    return np.where(ok, v, np.nan)


def compare(stack_h: np.ndarray, stack_px: float, stack_img: np.ndarray, efi_h: np.ndarray, efi_px: float,
            efi_img: np.ndarray) -> tuple[dict, np.ndarray]:
    """dsxt's height map against DSX-BSW's on the same field: dsxt's taken onto the efi file's grid (its own pixel
    size: a 3D file's is ~1.7% smaller, G6), lined up by the two images (analysis.drift), each map's own origin
    removed (their medians): the differences' median, spread and the fit of one on the other."""
    scale = efi_px / stack_px
    g = analysis.gray(stack_img).astype(np.float64)
    moved = _resample(g, scale, efi_h.shape)
    ref = analysis.gray(efi_img).astype(np.float64)
    fill = np.where(np.isfinite(moved), moved, np.nanmean(moved))
    d = analysis.drift(ref, fill)
    dx, dy = (d["dx_px"], d["dy_px"]) if d["match"] >= 0.3 else (0.0, 0.0)
    s = _resample(stack_h, scale, efi_h.shape, dx * scale, dy * scale)
    e = efi_h.astype(np.float64)
    both = np.isfinite(s) & np.isfinite(e)
    if both.sum() < 100:
        return {"pixels_compared": int(both.sum()), "why": "too few pixels with a height in both"}, s - e
    sv, ev = s[both] - np.median(s[both]), e[both] - np.median(e[both])
    diff = np.full(e.shape, np.nan)
    diff[both] = sv - ev
    ad = np.abs(sv - ev)
    slope, icept = np.polyfit(ev, sv, 1)
    p1s, p99s = np.percentile(sv, [1, 99])
    p1e, p99e = np.percentile(ev, [1, 99])
    return {"pixels_compared": int(both.sum()), "fraction": round(float(both.mean()), 4),
            "lined_up_px": {"dx": round(dx, 2), "dy": round(dy, 2), "match": d["match"]},
            "median_abs_diff_um": round(float(np.median(ad)), 2), "p90_abs_diff_um": round(float(np.percentile(ad,
                                                                                                             90)), 2),
            "rms_diff_um": round(float(np.sqrt(np.mean((sv - ev) ** 2))), 2),
            "correlation": round(float(np.corrcoef(sv, ev)[0, 1]), 3),
            "slope_dsxt_on_efi": round(float(slope), 3),
            "span_dsxt_um": round(float(p99s - p1s), 2), "span_efi_um": round(float(p99e - p1e), 2),
            "about": "both maps with their own median removed (their origins differ); dsxt's taken onto the efi "
                     "file's grid; differences in um, dsxt minus DSX-BSW"}, diff


def diff_png(diff: np.ndarray, png: Path, max_px: int = 600) -> dict:
    """The difference map: grey 0 um, white dsxt higher, black DSX-BSW higher, full scale +-p99 of |diff|; red: not
    compared."""
    v = np.abs(diff[np.isfinite(diff)])
    top = float(np.percentile(v, 99)) if v.size else 1.0
    g = np.clip(128 + np.nan_to_num(diff) / (top or 1.0) * 127, 0, 255).astype(np.uint8)
    rgb = np.dstack([g, g, g])
    rgb[~np.isfinite(diff)] = (200, 40, 40)
    im = Image.fromarray(rgb)
    step = max(1, -(-max(im.size) // max_px))
    if step > 1:
        im = im.reduce(step)
    im.save(png)
    return {"path": str(png), "full_scale_um": round(top, 2)}


def compare_with_efi(study_dir: Path, efi_file: Path, name: str = "efi") -> dict:
    """The stack study's written height map (stack_height.tif, stack_focused.png) against an efi file's: compare's
    figures and the difference PNG (stack_vs_<name>.png)."""
    import tifffile
    study_dir, efi_file = Path(study_dir), Path(efi_file)
    c = dsximage.conditions(efi_file)
    per = c.get("height_um_per_count")
    eh = dsximage.height(efi_file, per) if per else None
    if eh is None:
        return {"ok": False, "why": f"{efi_file.name} has no height map (not a 3D file)"}
    info = json.loads((study_dir / "stack.json").read_text(encoding="utf-8"))
    sh = tifffile.imread(study_dir / "stack_height.tif").astype(np.float64)
    simg = np.asarray(Image.open(study_dir / "stack_focused.png").convert("RGB"))
    out, diff = compare(sh, info["pixel_um"], simg, eh, c["pixel_um"], dsximage.pixels(efi_file))
    if "median_abs_diff_um" in out:
        out["diff_png"] = diff_png(diff, study_dir / f"stack_vs_{name}.png")
    return {"ok": "median_abs_diff_um" in out, "efi_file": str(efi_file), **out}
