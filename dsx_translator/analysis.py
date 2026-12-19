"""analysis.py: what dsxt computes from images itself (phase 3): pure functions on numpy arrays, no instrument, no files.

- gray: an image's green channel;
- drift: how far the features moved between two images (Hann-windowed FFT cross-correlation with sub-pixel DFT);
- profile / period: the repeat of a grating along x or y (a stage micrometer), from a zero-padded Hann periodogram;
- to_um / distance / path / area: points given as fractions of the image's width and height, in um.
"""
from __future__ import annotations

import math

import numpy as np


# ---------------------------------------------------------------- images
def gray(img: np.ndarray) -> np.ndarray:
    """The green channel (0-255, float)."""
    return np.asarray(img)[:, :, 1].astype(np.float64) if np.ndim(img) == 3 else np.asarray(img, dtype=np.float64)


# ---------------------------------------------------------------- drift between two images
def _overlap(a: np.ndarray, b: np.ndarray, dx: int, dy: int) -> tuple[np.ndarray, np.ndarray]:
    """The parts of a and b that show the same place when b's features sit (dx, dy) from a's."""
    h, w = a.shape
    return (a[max(0, -dy):min(h, h - dy), max(0, -dx):min(w, w - dx)],
            b[max(0, dy):min(h, h + dy), max(0, dx):min(w, w + dx)])


def _hann2d(shape: tuple[int, int]) -> np.ndarray:
    wy = np.hanning(shape[0]) if shape[0] > 1 else np.ones(1)
    wx = np.hanning(shape[1]) if shape[1] > 1 else np.ones(1)
    return np.outer(wy, wx)


def _upsampled_dft(data: np.ndarray, region: int, upsample: int, offsets: tuple[float, float]) -> np.ndarray:
    """Matrix-multiply DFT in a region x region window around offsets (Guizar-Sicairos et al. 2008)."""
    im2pi = 1j * 2.0 * math.pi
    ny, nx = data.shape
    ky = np.fft.ifftshift(np.arange(ny) - ny // 2)[:, None]
    kx = np.fft.ifftshift(np.arange(nx) - nx // 2)[:, None]
    y_out = (np.arange(region) - offsets[0])[None, :]
    x_out = (np.arange(region) - offsets[1])[None, :]
    ker_y = np.exp((-im2pi / (ny * upsample)) * (ky * y_out))
    ker_x = np.exp((-im2pi / (nx * upsample)) * (kx * x_out))
    return np.dot(np.dot(ker_y.T, data), ker_x)


def _register(a: np.ndarray, b: np.ndarray, upsample: int) -> tuple[float, float]:
    """(dx, dy) of b's features from a's: Hann-windowed cross-correlation with sub-pixel DFT refinement."""
    win = _hann2d(a.shape)
    fa = np.fft.fft2((a - a.mean()) * win)
    fb = np.fft.fft2((b - b.mean()) * win)
    cc = fa * np.conj(fb)
    scale = float(np.max(np.abs(cc)))
    if not scale or not math.isfinite(scale):
        return 0.0, 0.0
    cc = cc / scale
    xc = np.fft.ifft2(cc)
    iy, ix = np.unravel_index(int(np.argmax(np.abs(xc))), xc.shape)
    ny, nx = a.shape
    sy = float(iy - ny if iy > ny // 2 else iy)
    sx = float(ix - nx if ix > nx // 2 else ix)
    if upsample > 1:
        sy = round(sy * upsample) / upsample
        sx = round(sx * upsample) / upsample
        region = int(math.ceil(upsample * 1.5))
        shift_off = region // 2
        up = np.conj(_upsampled_dft(np.conj(cc), region, upsample,
                                    (shift_off - sy * upsample, shift_off - sx * upsample)))
        uy, ux = np.unravel_index(int(np.argmax(np.abs(up))), up.shape)
        sy += (float(uy) - shift_off) / upsample
        sx += (float(ux) - shift_off) / upsample
    return -sx, -sy


def drift(first: np.ndarray, other: np.ndarray, upsample: int = 20) -> dict:
    """How far the features in `other` moved from where they are in `first`, in pixels (+x right, +y down; to
    1/upsample of a pixel), and how well the two then match (correlation over the overlap: ~1 the same view moved,
    low a view that changed). Twice: the whole images, then their overlap at that move for the remainder (what
    left or entered the view no longer pulls the answer toward zero)."""
    a, b = gray(first), gray(other)
    dx, dy = _register(a, b, upsample)
    ix, iy = round(dx), round(dy)
    pa, pb = _overlap(a, b, ix, iy)
    match = float(np.corrcoef(pa.ravel(), pb.ravel())[0, 1]) if pa.size > 16 and pa.std() and pb.std() else 0.0
    if min(pa.shape) >= 32:
        rx, ry = _register(pa, pb, upsample)
        dx, dy = ix + rx, iy + ry
    return {"dx_px": round(dx, 2), "dy_px": round(dy, 2), "match": round(match, 3)}


# ---------------------------------------------------------------- a grating's period
def profile(img, axis: str) -> np.ndarray:
    """The mean grey along each column (axis x: lines repeating across x) or each row (axis y)."""
    g = gray(img)
    return g.mean(axis=0) if axis == "x" else g.mean(axis=1)


def period(p, shortest_px: float = 4.0, fewest: int = 3, pad: int = 32) -> dict:
    """The strongest repeat in a profile (pixels), from a Hann-windowed periodogram zero-padded `pad` times and a
    parabola through its peak; `lines` how many fit the profile; `contrast` the peak's power against the median of
    the octave around it (a grating: thousands or more; noise or an ordinary sample: tens at most; flat: None)."""
    p = np.asarray(p, dtype=np.float64)
    n = len(p)
    if n < 2 * fewest or p.std() < 1e-3:                     # flat (to rounding): no repeat at all
        return {"period_px": None, "lines": None, "contrast": None}
    nfft = pad * n
    win = 0.5 - 0.5 * np.cos(2.0 * math.pi * np.arange(n) / n)
    spec = np.fft.rfft((p - p.mean()) * win, n=nfft)
    pw = (spec.real ** 2 + spec.imag ** 2) / (win.sum() ** 2)
    if nfft % 2 == 0:
        pw[1:-1] *= 2.0
    else:
        pw[1:] *= 2.0
    f = np.fft.rfftfreq(nfft)
    band = (f >= fewest / n) & (f <= 1.0 / shortest_px)
    if not band.any() or not pw[band].any():
        return {"period_px": None, "lines": None, "contrast": None}
    idx = np.flatnonzero(band)
    k = idx[np.argmax(pw[idx])]
    lo, mid, hi = pw[k - 1], pw[k], pw[k + 1]
    den = lo - 2 * mid + hi
    fk = f[k] + (0.5 * (lo - hi) / den if den < 0 else 0.0) * (f[1] - f[0])
    near = idx[(f[idx] >= f[k] / 2) & (f[idx] <= f[k] * 2) & (np.abs(f[idx] - f[k]) > 3.0 / n)]
    med = float(np.median(pw[near])) if near.size else 0.0    # the octave around the peak, beyond its main lobe:
                                                              # a sample's smooth spectrum (1/f) does not stand out
    return {"period_px": round(float(1.0 / fk), 3), "lines": round(float(fk * n), 2),
            "contrast": round(float(mid) / med, 1) if med > 0 else None}


# ---------------------------------------------------------------- measuring
def to_um(pt, width_px: int, height_px: int, pixel_um: float) -> tuple[float, float]:
    """A point as fractions of width and height (0..1, y down) to um from the top left corner."""
    return pt[0] * width_px * pixel_um, pt[1] * height_px * pixel_um


def distance(p, q) -> float:
    return math.hypot(q[0] - p[0], q[1] - p[1])


def path(pts: list) -> list[float]:
    """The length of each segment between consecutive points."""
    return [distance(a, b) for a, b in zip(pts, pts[1:])]


def area(pts: list) -> float:
    """The area inside a polygon (shoelace)."""
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2.0
