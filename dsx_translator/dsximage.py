"""dsximage.py: what dsxt needs from a captured .dsx: its recorded conditions, its pixels, a PNG preview.

A .dsx is a TIFF (round 6-7): IFD 0 is the image (1200 x 1200, 8-bit RGB, one uncompressed strip), then a thumbnail
and a map; Evident's XML blocks carry the conditions (ObservationMethod, OpiticalZoomMagnification [sic],
ImageDataPerPixelX in pm, Zposition in um, StagePositionX/Y in nm, BFLightBrightnessLevel, ObjectiveLensType ...).
`write_test` makes a small file of the same layout for the simulator and the tests.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

from . import dsxfile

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


# ---------------------------------------------------------------- pixels
def _tag(ifd: dict, tag: int):
    t = next((t for t in ifd["tags"] if t["tag"] == tag), {})
    v = t.get("value")
    return v[0] if isinstance(v, list) and len(v) == 1 else v


def pixels(path: Path) -> tuple[int, int, bytes]:
    """IFD 0's RGB bytes (8-bit, 3 samples, one uncompressed strip, as DSX-BSW writes them)."""
    data = Path(path).read_bytes()
    ifd = dsxfile.parse_tiff(data)["ifds"][0]
    if ifd["compression"] not in (1, None) or ifd["samples"] != 3:
        raise ValueError(f"image layout not read by dsxt: compression {ifd['compression']}, "
                         f"samples {ifd['samples']}")
    off, n = _tag(ifd, 273), _tag(ifd, 279)
    if not isinstance(off, int) or not isinstance(n, int):
        raise ValueError("the image is in more than one strip: not read by dsxt")
    return ifd["width"], ifd["length"], data[off:off + n]


def stats(rgb: bytes) -> dict:
    """Saturated (any channel >= 254) and dark fractions of the pixels, and the mean level (0..1)."""
    n = len(rgb) // 3
    if not n:
        return {"pixels": 0}
    step = max(1, n // 200_000)                 # a sample of at most ~200k pixels
    sat = dark = total = count = 0
    for k in range(0, n * 3, 3 * step):
        r, g, b = rgb[k], rgb[k + 1], rgb[k + 2]
        sat += max(r, g, b) >= 254
        m = (r + g + b) / 3
        dark += m < 13
        total += m
        count += 1
    return {"pixels": n, "sampled": count, "saturated": round(sat / count, 5), "dark": round(dark / count, 5),
            "mean": round(total / count / 255, 4)}


def preview(path: Path, png: Path, max_px: int = 600) -> dict:
    """A PNG of the image, scaled down by whole steps to at most max_px on a side."""
    w, h, rgb = pixels(path)
    step = max(1, -(-max(w, h) // max_px))
    rows = []
    for y in range(0, h, step):
        row = rgb[y * w * 3:(y + 1) * w * 3]
        rows.append(b"".join(row[x * 3:x * 3 + 3] for x in range(0, w, step)))
    pw, ph = len(range(0, w, step)), len(rows)
    dsxfile.write_png(png, pw, ph, b"".join(rows))
    return {"path": str(png), "width": pw, "height": ph, "scale": step}


# ---------------------------------------------------------------- a test file (simulator)
def write_test(path: Path, fields: dict, w: int = 240, h: int = 240, level: int = 128) -> Path:
    """A .dsx-like TIFF: one RGB strip (a ramp around `level`), and the conditions as an XML text tag."""
    rgb = bytes(min(255, max(0, level + ((x + y) % 64) - 32)) for y in range(h) for x in range(w) for _ in range(3))
    xml = ("<?xml version=\"1.0\" encoding=\"utf-8\"?><ImageProperty>"
           + "".join(f"<{k}>{v}</{k}>" for k, v in fields.items()) + "</ImageProperty>").encode() + b"\x00"
    entries = [(256, 3, 1, w), (257, 3, 1, h), (258, 3, 3, None), (259, 3, 1, 1), (262, 3, 1, 2),
               (273, 4, 1, None), (277, 3, 1, 3), (278, 3, 1, h), (279, 4, 1, len(rgb)), (284, 3, 1, 1),
               (65000, 2, len(xml), None)]
    ifd_size = 2 + 12 * len(entries) + 4
    bits_at = 8 + ifd_size
    pix_at = bits_at + 6
    xml_at = pix_at + len(rgb)
    out = bytearray(b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", len(entries)))
    for tag, typ, cnt, val in entries:
        if tag == 258:
            field = struct.pack("<I", bits_at)
        elif tag == 273:
            field = struct.pack("<I", pix_at)
        elif tag == 65000:
            field = struct.pack("<I", xml_at)
        elif typ == 3:
            field = struct.pack("<HH", val, 0)
        else:
            field = struct.pack("<I", val)
        out += struct.pack("<HHI", tag, typ, cnt) + field
    out += struct.pack("<I", 0) + struct.pack("<3H", 8, 8, 8) + rgb + xml
    Path(path).write_bytes(bytes(out))
    return Path(path)
