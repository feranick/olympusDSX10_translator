"""dsximage.py: what dsxt needs from a captured .dsx: its recorded conditions, its pixels, a PNG preview.

A .dsx is a TIFF (round 6-7): IFD 0 is the image (1200 x 1200, 8-bit RGB, one uncompressed strip), then a thumbnail
and a map; Evident's XML blocks carry the conditions (ObservationMethod, OpiticalZoomMagnification [sic],
ImageDataPerPixelX in pm, Zposition in um, StagePositionX/Y in nm, BFLightBrightnessLevel, ObjectiveLensType ...).
`write_test` makes a small file of the same layout for the simulator and the tests. The pixels: tifffile; the
preview: Pillow.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

FIELDS = ("ObservationMethod", "OpiticalZoomMagnification", "DigitalZoomMagnification", "ZoomMagnification",
          "ImageDataPerPixelX", "ImageDataPerPixelY", "Zposition", "StagePositionX", "StagePositionY",
          "BFLightBrightnessLevel", "BFLight", "ObjectiveLensType", "ObjectiveLensMagnification", "PBF", "AE",
          "ImageWidth", "ImageHeight", "CameraName", "ImageType",
          # 3D (round 8): the scan as DSX-BSW recorded it, and the height map's scale (pm per count)
          "ZStartPosition", "ZEndPosition", "ZRange", "ZPitchTravel", "ZSliceTotal", "ExtendMode", "ZRangeMode",
          "ManualExtendMode", "HeightDataPerPixelZ")


# ---------------------------------------------------------------- conditions
def _xml_text(data: bytes) -> str:
    """Every XML block in the file, as text (UTF-8 or UTF-16)."""
    out, pos = [], 0
    while True:
        k = data.find(b"<?xml", pos)
        if k < 0:
            break
        end = data.find(b"\x00", k)
        out.append(data[k:end if end > 0 else len(data)].decode("utf-8", "replace"))
        pos = k + 5
    u16 = "<?xml".encode("utf-16-le")
    k = data.find(u16)
    if k >= 0:
        out.append(data[k:].decode("utf-16-le", "replace"))
    return "\n".join(out)


def _value(v: str):
    v = v.strip()
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    try:
        return float(v) if re.fullmatch(r"[-+]?[\d.]+([eE][-+]?\d+)?", v) else v
    except ValueError:
        return v


_FIELD_RE = re.compile(r"<(" + "|".join(FIELDS) + r")>([^<]*)</\1>")


def _read_metadata_bytes(path: Path) -> bytes:
    """File bytes excluding large TIFF pixel strips so reading XML never pulls multi-MB image buffers."""
    p = Path(path)
    try:
        with tifffile.TiffFile(p) as tf:
            skip = sorted((off, off + cnt) for pg in tf.pages
                          for off, cnt in zip(pg.dataoffsets, pg.databytecounts) if cnt >= 4096)
    except Exception:  # noqa: BLE001 - non-TIFF test fixtures fall back to full read
        return p.read_bytes()
    if not skip:
        return p.read_bytes()
    merged: list[tuple[int, int]] = []
    for lo, hi in skip:
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    chunks: list[bytes] = []
    pos = 0
    with p.open("rb") as fh:
        for lo, hi in merged:
            if lo > pos:
                fh.seek(pos)
                chunks.append(fh.read(lo - pos))
            pos = max(pos, hi)
        fh.seek(pos)
        tail = fh.read()
        if tail:
            chunks.append(tail)
    return b"".join(chunks)


def conditions(path: Path) -> dict:
    """The conditions DSX-BSW recorded in the file, with um conversions. A field recorded twice is read from its LAST
    record, the current one; the first, when it differs, is kept as <field>_first. Found field by field: the stage
    position (E2, 2026-12-09), the objective after a swap (2026-12-09), the digital zoom (2026-12-10: its first record
    0, so the zoom read x0.0 at x1.0 and the image was flagged)."""
    text = _xml_text(_read_metadata_bytes(path))
    found: dict[str, list] = {}
    for m in _FIELD_RE.finditer(text):
        found.setdefault(m.group(1), []).append(_value(m.group(2)))
    out = {}
    for f in FIELDS:
        vals = found.get(f)
        if vals:
            out[f] = vals[-1]
            if len(vals) > 1 and vals[0] != vals[-1]:
                out[f + "_first"] = vals[0]
    if isinstance(out.get("ImageDataPerPixelX"), float):
        out["pixel_um"] = out["ImageDataPerPixelX"] / 1e6           # pm -> um
    # The file holds two StagePosition pairs; the LAST follows the stage (E2, 2026-12-09: three 100 um jogs moved it by
    # exactly 100.000 um while the first stayed at 5130.313 / -3324.688 um in every file). stage_x_um is the last;
    # stage_x_um_first the first, when it differs.
    for k in ("StagePositionX", "StagePositionY"):
        vals = [v for v in found.get(k, ()) if isinstance(v, float)]
        if vals:
            out[k] = vals[-1]
            key = k.replace("StagePosition", "stage_").lower() + "_um"
            out[key] = vals[-1] / 1000.0                       # nm -> um
            if len(vals) > 1 and vals[0] != vals[-1]:
                out[key.replace("_um", "_um_first")] = vals[0] / 1000.0
    if isinstance(out.get("HeightDataPerPixelZ"), float):
        out["height_um_per_count"] = out["HeightDataPerPixelZ"] / 1e6     # pm -> um
    z = out.get("OpiticalZoomMagnification")
    if isinstance(z, float):
        out["zoom"] = z * (out.get("DigitalZoomMagnification") if isinstance(out.get("DigitalZoomMagnification"),
                                                                             float) else 1.0)
    return out


# ---------------------------------------------------------------- pixels (tifffile, numpy, Pillow)
def read_pixels(path: Path) -> tuple[np.ndarray, bool]:
    """IFD 0's RGB uint8 image and whether the file carries a HEIGHT page, in one TIFF open."""
    with tifffile.TiffFile(Path(path)) as tf:
        img = tf.pages[0].asarray()
        has_height = height_page(tf) is not None
    if img.ndim != 3 or img.shape[2] < 3:
        raise ValueError(f"not an RGB image: shape {img.shape}")
    return img[:, :, :3], has_height


def pixels(path: Path) -> np.ndarray:
    """IFD 0's image as an (h, w, 3) uint8 array (tifffile reads whatever layout DSX-BSW writes)."""
    return read_pixels(path)[0]


def size(path: Path) -> tuple[int, int]:
    """The image's width and height, from IFD 0's tags only."""
    with tifffile.TiffFile(Path(path)) as tf:
        page = tf.pages[0]
        return page.imagewidth, page.imagelength


def stats(img: np.ndarray) -> dict:
    """Saturated (any channel >= 254) and dark (mean < 13) fractions of the pixels, and the mean level (0..1)."""
    if not img.size:
        return {"pixels": 0}
    s = img[..., 0].astype(np.uint16)
    s += img[..., 1]
    s += img[..., 2]
    return {"pixels": int(s.size), "sampled": int(s.size), "saturated": round(float((img.max(axis=2) >= 254).mean()), 5),
            "dark": round(float((s < 39).mean()), 5), "mean": round(float(s.mean()) / (3 * 255), 4)}


def preview(path: Path, png: Path, max_px: int = 600, img: np.ndarray | None = None) -> dict:
    """A PNG of the image, reduced by a whole factor (block means) to at most max_px on a side."""
    im = Image.fromarray(pixels(path) if img is None else img)
    step = max(1, -(-max(im.size) // max_px))
    if step > 1:
        im = im.reduce(step)
    im.save(png, optimize=False)
    return {"path": str(png), "width": im.width, "height": im.height, "scale": step}


def texture(img: np.ndarray, tile: int = 40, low: float = 1.5, block: int = 4) -> dict:
    """How much fine detail the image has to focus on: the green channel in `block`-pixel means (camera noise down by
    the block's side), minus its 5-block local mean (shading out), its spread (grey levels) in each `tile`-pixel
    tile; the share of tiles under `low`, split by how dark they are. Calibrated on the DSX (2026-12-18): a coin's
    tiles ~20; letter paper in MIX in focus ~2 (heights on 95% of it), out of focus ~0.75; paper under BF ~1 (no
    heights). Single-pixel spreads could not tell paper's faint fibres (MIX, ~2) from camera noise on a polished
    surface (~1.5-4): the first version of this check (6 grey levels, single pixels) called a measurable paper
    featureless. One image judges only what is in focus in it."""
    g = np.asarray(img)[..., 1].astype(np.float64) if np.ndim(img) == 3 else np.asarray(img, dtype=np.float64)
    h, w = (g.shape[0] // block) * block, (g.shape[1] // block) * block
    if h < tile or w < tile:
        return {}
    d = g[:h, :w].reshape(h // block, block, w // block, block).mean(axis=(1, 3))
    H, W = d.shape
    p = np.pad(d, 3, mode="edge")
    c = p.cumsum(0).cumsum(1)
    s = c[5:5 + H, 5:5 + W] - c[0:H, 5:5 + W] - c[5:5 + H, 0:W] + c[0:H, 0:W]
    hp = d - s / 25.0
    t = max(1, tile // block)
    TH, TW = H // t, W // t
    sd = hp[:TH * t, :TW * t].reshape(TH, t, TW, t).std(axis=(1, 3))
    mn = d[:TH * t, :TW * t].reshape(TH, t, TW, t).mean(axis=(1, 3))
    lo = sd < low
    return {"median_std": round(float(np.median(sd)), 2), "low_fraction": round(float(lo.mean()), 3),
            "low_dark_fraction": round(float((lo & (mn < 70)).mean()), 3),
            "low_bright_fraction": round(float((lo & (mn >= 120)).mean()), 3), "low_below": low, "tile_px": tile,
            "block_px": block}


# ---------------------------------------------------------------- the height map (3D files)
def height_page(tf: tifffile.TiffFile):
    """The page DSX-BSW names HEIGHT (round 8: 1200 x 1200, 16-bit, IFD 2), or None in a 2D file."""
    return next((pg for pg in tf.pages if (pg.description or "").strip() == "HEIGHT"), None)


def is_3d(path: Path) -> bool:
    """The file has a height map (a 3D scan's). A 2D file also carries the 3D panel's last settings (ZSliceTotal,
    ZStartPosition... G6, 2026-12-09): they do not make it 3D."""
    try:
        with tifffile.TiffFile(Path(path)) as tf:
            return height_page(tf) is not None
    except Exception:  # noqa: BLE001
        return False


def height(path: Path, um_per_count: float) -> np.ndarray | None:
    """The height map in um above the scan's start (counts x HeightDataPerPixelZ), or None in a 2D file."""
    with tifffile.TiffFile(Path(path)) as tf:
        pg = height_page(tf)
        return None if pg is None else pg.asarray().astype(np.float64) * um_per_count


def height_stats(h: np.ndarray, top_um: float | None = None) -> dict:
    """Heights in um: the robust span (1st to 99th percentile) and the extremes; with top_um (the 16-bit maximum
    in um), the fraction of the map there: no height found (G1 Fast, 2026-12-09: all of it)."""
    p1, p50, p99 = np.percentile(h, [1, 50, 99])
    # no_height: the share at the 16-bit maximum, where DSX-BSW found no height (not the top slice: G6, 2026-12-09)
    extra = {"no_height": round(float((h >= top_um * (1 - 1e-6)).mean()), 4)} if top_um else {}
    return {"min_um": round(float(h.min()), 2), "p1_um": round(float(p1), 2), "median_um": round(float(p50), 2),
            "p99_um": round(float(p99), 2), "max_um": round(float(h.max()), 2), "span_um": round(float(p99 - p1), 2),
            "mean_um": round(float(h.mean()), 2), **extra}


def height_preview(h: np.ndarray, png: Path, max_px: int = 600) -> dict:
    """A PNG of the height map, grey from the 1st (black) to the 99th percentile (white)."""
    lo, hi = np.percentile(h, [1, 99])
    g = np.clip((h - lo) / ((hi - lo) or 1.0) * 255.0, 0, 255).astype(np.uint8)
    im = Image.fromarray(g)
    step = max(1, -(-max(im.size) // max_px))
    if step > 1:
        im = im.reduce(step)
    im.save(png)
    return {"path": str(png), "width": im.width, "height": im.height, "black_um": round(float(lo), 2),
            "white_um": round(float(hi), 2)}


# ---------------------------------------------------------------- a test file (simulator)
def ramp(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return ((x.astype(int) + y.astype(int)) % 64) - 32


def write_test(path: Path, fields: dict, w: int = 240, h: int = 240, level: int = 128, pattern=ramp,
               heights: np.ndarray | None = None) -> Path:
    """A .dsx-like TIFF: one RGB image (`pattern(x, y)` around `level`, x and y arrays; a ramp by default), and the
    conditions as an XML text tag; with heights (uint16 counts), a HEIGHT page after it, as a 3D file."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    grey = np.clip(level + np.broadcast_to(pattern(x, y), (h, w)), 0, 255).astype(np.uint8)
    xml = ("<?xml version=\"1.0\" encoding=\"utf-8\"?><ImageProperty>"
           + "".join(f"<{k}>{v}</{k}>" for k, v in fields.items()) + "</ImageProperty>")
    with tifffile.TiffWriter(Path(path)) as tw:
        tw.write(np.dstack([grey] * 3), photometric="rgb", extratags=[(65000, "s", 0, xml, True)])
        if heights is not None:
            tw.write(np.asarray(heights, dtype=np.uint16), photometric="minisblack", description="HEIGHT")
    return Path(path)
