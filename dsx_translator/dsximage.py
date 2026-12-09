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
          "ImageWidth", "ImageHeight", "CameraName", "ImageType")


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


def conditions(path: Path) -> dict:
    """The conditions DSX-BSW recorded in the file (first occurrence of each field), with um conversions."""
    text = _xml_text(Path(path).read_bytes())
    out = {}
    for f in FIELDS:
        m = re.search(rf"<{f}>([^<]*)</{f}>", text)
        if m:
            out[f] = _value(m.group(1))
    if isinstance(out.get("ImageDataPerPixelX"), float):
        out["pixel_um"] = out["ImageDataPerPixelX"] / 1e6           # pm -> um
    for k in ("StagePositionX", "StagePositionY"):
        if isinstance(out.get(k), float):
            out[k.replace("StagePosition", "stage_").lower() + "_um"] = out[k] / 1000.0   # nm -> um
    z = out.get("OpiticalZoomMagnification")
    if isinstance(z, float):
        out["zoom"] = z * (out.get("DigitalZoomMagnification") if isinstance(out.get("DigitalZoomMagnification"),
                                                                             float) else 1.0)
    return out


# ---------------------------------------------------------------- pixels (tifffile, numpy, Pillow)
def pixels(path: Path) -> np.ndarray:
    """IFD 0's image as an (h, w, 3) uint8 array (tifffile reads whatever layout DSX-BSW writes)."""
    with tifffile.TiffFile(Path(path)) as tf:
        img = tf.pages[0].asarray()
    if img.ndim != 3 or img.shape[2] < 3:
        raise ValueError(f"not an RGB image: shape {img.shape}")
    return img[:, :, :3]


def size(path: Path) -> tuple[int, int]:
    """The image's width and height, from IFD 0's tags only."""
    with tifffile.TiffFile(Path(path)) as tf:
        page = tf.pages[0]
        return page.imagewidth, page.imagelength


def stats(img: np.ndarray) -> dict:
    """Saturated (any channel >= 254) and dark (mean < 13) fractions of the pixels, and the mean level (0..1)."""
    if not img.size:
        return {"pixels": 0}
    m = img.mean(axis=2)
    return {"pixels": int(m.size), "sampled": int(m.size), "saturated": round(float((img.max(axis=2) >= 254).mean()), 5),
            "dark": round(float((m < 13).mean()), 5), "mean": round(float(m.mean()) / 255, 4)}


def preview(path: Path, png: Path, max_px: int = 600) -> dict:
    """A PNG of the image, reduced by a whole factor (block means) to at most max_px on a side."""
    im = Image.fromarray(pixels(path))
    step = max(1, -(-max(im.size) // max_px))
    if step > 1:
        im = im.reduce(step)
    im.save(png, optimize=False)
    return {"path": str(png), "width": im.width, "height": im.height, "scale": step}


# ---------------------------------------------------------------- a test file (simulator)
def ramp(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return ((x.astype(int) + y.astype(int)) % 64) - 32


def write_test(path: Path, fields: dict, w: int = 240, h: int = 240, level: int = 128, pattern=ramp) -> Path:
    """A .dsx-like TIFF: one RGB image (`pattern(x, y)` around `level`, x and y arrays; a ramp by default), and the
    conditions as an XML text tag."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    grey = np.clip(level + np.broadcast_to(pattern(x, y), (h, w)), 0, 255).astype(np.uint8)
    xml = ("<?xml version=\"1.0\" encoding=\"utf-8\"?><ImageProperty>"
           + "".join(f"<{k}>{v}</{k}>" for k, v in fields.items()) + "</ImageProperty>")
    tifffile.imwrite(Path(path), np.dstack([grey] * 3), photometric="rgb", extratags=[(65000, "s", 0, xml, True)])
    return Path(path)
