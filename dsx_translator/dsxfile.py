"""dsxfile.py: Olympus / Evident .dsx files (TIFF with Evident's XML) and PNG writing, standard library only.

From the phase-0 probe (tools/probe_dsx.py), where it read every capture of rounds 1-6.
"""
from __future__ import annotations

import re
import struct
import zipfile
import zlib
from pathlib import Path


def write_png(path, w, h, rgb):
    """rgb: bytes of w*h*3."""
    stride = w * 3
    raw = b"".join(b"\x00" + bytes(rgb[y * stride:(y + 1) * stride]) for y in range(h))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 3)) + chunk(b"IEND", b""))
    Path(path).write_bytes(png)


def bgra_to_rgb(raw, w, h):
    rgb = bytearray(w * h * 3)
    rgb[0::3] = raw[2::4]
    rgb[1::3] = raw[1::4]
    rgb[2::3] = raw[0::4]
    return rgb


# ---------------------------------------------------------------- TIFF / .dsx (standard library)

TIFF_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8,
             13: 4, 16: 8, 17: 8, 18: 8}
TIFF_FMT = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I",
            16: "Q", 17: "q", 18: "Q"}
TIFF_TAGS = {254: "NewSubfileType", 256: "ImageWidth", 257: "ImageLength", 258: "BitsPerSample",
             259: "Compression", 262: "Photometric", 270: "ImageDescription", 271: "Make",
             272: "Model", 273: "StripOffsets", 274: "Orientation", 277: "SamplesPerPixel",
             278: "RowsPerStrip", 279: "StripByteCounts", 282: "XResolution",
             283: "YResolution", 284: "PlanarConfig", 296: "ResolutionUnit", 305: "Software",
             306: "DateTime", 315: "Artist", 317: "Predictor", 320: "ColorMap",
             322: "TileWidth", 323: "TileLength", 324: "TileOffsets", 325: "TileByteCounts",
             330: "SubIFDs", 338: "ExtraSamples", 339: "SampleFormat", 700: "XMP",
             33432: "Copyright", 33723: "IPTC", 34377: "Photoshop", 34665: "ExifIFD",
             34675: "ICCProfile", 34853: "GPSIFD", 50838: "ImageJMetaDataByteCounts",
             50839: "ImageJMetaData"}


def printable_ratio(b):
    if not b:
        return 0.0
    ok = sum(1 for c in b if 32 <= c < 127 or c in (9, 10, 13))
    return ok / len(b)


def decode_text(b):
    """Best guess at text in bytes: UTF-16LE if it looks like it, else UTF-8."""
    if len(b) >= 4 and b[1] == 0 and b[3] == 0 and printable_ratio(b[0::2]) > 0.9:
        return b.decode("utf-16-le", "replace").rstrip("\x00"), "utf-16-le"
    return b.decode("utf-8", "replace").rstrip("\x00"), "utf-8"


def parse_tiff(data, out_dir=None, prefix="dsx"):
    if data[:2] == b"II":
        e = "<"
    elif data[:2] == b"MM":
        e = ">"
    else:
        raise ValueError("not a TIFF")
    magic = struct.unpack(e + "H", data[2:4])[0]
    big = magic == 43
    if magic not in (42, 43):
        raise ValueError("TIFF magic %d" % magic)
    off = struct.unpack(e + "Q", data[8:16])[0] if big else struct.unpack(e + "I", data[4:8])[0]
    ifds, seen = [], set()
    while off and off not in seen and off < len(data) and len(ifds) < 256:
        seen.add(off)
        if big:
            n = struct.unpack(e + "Q", data[off:off + 8])[0]
            p, es = off + 8, 20
        else:
            n = struct.unpack(e + "H", data[off:off + 2])[0]
            p, es = off + 2, 12
        tags = []
        for k in range(min(n, 4096)):
            ent = data[p + k * es:p + (k + 1) * es]
            if big:
                tag, typ, cnt = struct.unpack(e + "HHQ", ent[:12])
                field = ent[12:20]
            else:
                tag, typ, cnt = struct.unpack(e + "HHI", ent[:8])
                field = ent[8:12]
            size = TIFF_SIZE.get(typ, 1) * cnt
            if size <= len(field):
                raw, voff = field[:size], None
            else:
                voff = struct.unpack(e + ("Q" if big else "I"), field)[0]
                raw = data[voff:voff + size]
            t = {"tag": tag, "hex": "0x%04X" % tag,
                 "name": TIFF_TAGS.get(tag, "private" if tag >= 32768 else "?"),
                 "type": typ, "count": cnt, "bytes": size}
            if voff is not None:
                t["offset"] = voff
            if typ == 2:
                t["value"] = raw.decode("latin-1").rstrip("\x00")[:2000]
                if size > 2000:
                    t["truncated"] = True
            elif typ in (5, 10) and cnt <= 16:
                f = e + ("%dI" if typ == 5 else "%di") % (2 * cnt)
                v = struct.unpack(f, raw[:8 * cnt])
                t["value"] = [v[i] / v[i + 1] if v[i + 1] else None for i in range(0, len(v), 2)]
            elif typ in TIFF_FMT and cnt <= 16:
                t["value"] = list(struct.unpack(e + "%d%s" % (cnt, TIFF_FMT[typ]),
                                                raw[:TIFF_SIZE[typ] * cnt]))
            elif typ in TIFF_FMT:
                t["first"] = list(struct.unpack(e + "8" + TIFF_FMT[typ], raw[:TIFF_SIZE[typ] * 8]))
            if typ in (1, 2, 7) and size > 64:
                txt, enc = decode_text(raw)
                t["printable"] = round(printable_ratio(raw if enc == "utf-8" else raw[0::2]), 3)
                if t["printable"] > 0.8:
                    t["preview"] = re.sub(r"\s+", " ", txt[:300])
                if out_dir is not None:
                    fn = "%s_ifd%d_tag%s.bin" % (prefix, len(ifds), t["hex"])
                    (Path(out_dir) / fn).write_bytes(raw)
                    t["file"] = fn
                    if t["printable"] > 0.8:
                        tf = fn[:-4] + ".txt"
                        (Path(out_dir) / tf).write_text(txt, encoding="utf-8")
                        t["text_file"] = tf
            tags.append(t)
        nxt_at = p + n * es
        off = (struct.unpack(e + "Q", data[nxt_at:nxt_at + 8])[0] if big
               else struct.unpack(e + "I", data[nxt_at:nxt_at + 4])[0])
        by = {t["tag"]: t for t in tags}

        def v(tag):
            x = by.get(tag, {}).get("value")
            return x[0] if isinstance(x, list) and len(x) == 1 else x
        ifds.append({"width": v(256), "length": v(257), "bits": v(258), "samples": v(277),
                     "compression": v(259), "photometric": v(262), "sample_format": v(339),
                     "tags": tags})
    return {"byte_order": e, "bigtiff": big, "ifds": ifds}


def find_xml(data, out_dir=None, prefix="dsx", limit=20):
    found = []
    for enc, pat, term in (("utf-8", b"<?xml", b"\x00"),
                           ("utf-16-le", "<?xml".encode("utf-16-le"), b"\x00\x00\x00")):
        pos = 0
        while len(found) < limit:
            k = data.find(pat, pos)
            if k < 0:
                break
            end = data.find(term, k)
            if end < 0:
                end = len(data)
            if enc == "utf-16-le" and (end - k) % 2:
                end += 1
            blob = data[k:min(end, k + 8 * 1024 * 1024)]
            txt = blob.decode(enc, "replace")
            m = re.search(r"<([A-Za-z_][\w:.-]*)[\s>]", txt[5:])
            item = {"offset": k, "bytes": len(blob), "encoding": enc,
                    "root": m.group(1) if m else None}
            if out_dir is not None:
                fn = "%s_xml_%d.xml" % (prefix, len(found))
                (Path(out_dir) / fn).write_text(txt, encoding="utf-8")
                item["file"] = fn
            found.append(item)
            pos = k + max(len(blob), 1)
    return found


def inspect_dsx(path, out_dir=None):
    data = Path(path).read_bytes()
    info = {"path": str(path), "bytes": len(data), "magic": data[:8].hex(" ")}
    if data[:2] in (b"II", b"MM"):
        try:
            info["tiff"] = parse_tiff(data, out_dir)
        except Exception as ex:
            info["tiff_error"] = repr(ex)
    elif data[:2] == b"PK":
        with zipfile.ZipFile(path) as zf:
            info["zip"] = [{"name": i.filename, "bytes": i.file_size} for i in zf.infolist()]
    elif data[:8] == bytes.fromhex("d0cf11e0a1b11ae1"):
        info["container"] = "OLE compound file (needs olefile to read)"
    info["xml"] = find_xml(data, out_dir)
    return info


def dsx_summary(info):
    lines = ["file %s: %d bytes, magic %s" % (info["path"], info["bytes"], info["magic"])]
    for k, ifd in enumerate(info.get("tiff", {}).get("ifds", [])):
        lines.append("  IFD %d: %sx%s bits %s samples %s compression %s photometric %s fmt %s, %d tags"
                     % (k, ifd["width"], ifd["length"], ifd["bits"], ifd["samples"],
                        ifd["compression"], ifd["photometric"], ifd["sample_format"],
                        len(ifd["tags"])))
        for t in ifd["tags"]:
            if t["name"] in ("private", "?") or t["tag"] in (270, 271, 272, 305, 306, 282, 283, 296):
                val = t.get("value", t.get("preview", t.get("first", "")))
                lines.append("    %s %-22s type %2d count %-8d %s"
                             % (t["hex"], t["name"], t["type"], t["count"], str(val)[:150]))
    for x in info.get("xml", []):
        lines.append("  XML at %d (%s, %d bytes) root <%s> -> %s"
                     % (x["offset"], x["encoding"], x["bytes"], x["root"], x.get("file")))
    if "zip" in info:
        lines += ["  zip: %s (%d bytes)" % (z["name"], z["bytes"]) for z in info["zip"]]
    if "container" in info:
        lines.append("  " + info["container"])
    return lines


# ---------------------------------------------------------------- Windows: session, process, windows

