"""What a picture says besides the picture. Phones write the place, the time and the device into every photo; a model does not need that,
and a service outside should not get it. Only the orientation stays, because without it a photo lies on its side."""

from __future__ import annotations

import struct
import zlib


class UnknownBuild(ValueError):
    """The picture is not built as its format says, so nobody can say what of it is the picture and what is data about it."""


# What belongs to the picture itself and how it is shown. Everything else is left out, whatever program has written it.
_PNG_PARTS = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"cHRM", b"gAMA", b"iCCP", b"sBIT", b"sRGB", b"cICP", b"mDCV", b"cLLI", b"bKGD", b"hIST", b"pHYs", b"sPLT",
              b"acTL", b"fcTL", b"fdAT"}
_WEBP_PARTS = {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}


def _orientation(exif: bytes) -> int:
    """The orientation (1 to 8) in the data of an Exif block; 1 if there is none."""
    order = {b"II": "<", b"MM": ">"}.get(exif[:2])
    if order is None or len(exif) < 14:
        return 1
    at = struct.unpack(order + "I", exif[4:8])[0]
    if at + 2 > len(exif):
        return 1
    for i in range(struct.unpack(order + "H", exif[at:at + 2])[0]):
        e = exif[at + 2 + 12 * i:at + 14 + 12 * i]
        if len(e) == 12 and struct.unpack(order + "H", e[:2])[0] == 0x0112:
            v = struct.unpack(order + "H", e[8:10])[0]
            return v if 1 <= v <= 8 else 1
    return 1


def _exif(orientation: int) -> bytes:
    return b"MM\x00\x2a\x00\x00\x00\x08" + struct.pack(">HHHIHHI", 1, 0x0112, 3, 1, orientation, 0, 0)


def _jpeg(data: bytes) -> bytes:
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG file")
    out, i, turned = bytearray(b"\xff\xd8"), 2, 1
    while i + 4 <= len(data) and data[i] == 0xFF:
        kind = data[i + 1]
        if kind == 0xFF:
            i += 1
            continue
        if kind == 0xDA:  # the picture itself begins; a second picture behind it (some phones add one) would have its own block
            end = _end_of_scan(data, i)
            block = _exif(turned)
            head = b"\xff\xe1" + struct.pack(">H", len(block) + 8) + b"Exif\x00\x00" + block if turned != 1 else b""
            return bytes(out[:2]) + head + bytes(out[2:]) + data[i:end if end > 0 else len(data)]
        size = struct.unpack(">H", data[i + 2:i + 4])[0]
        part = data[i:i + 2 + size]
        if len(part) != 2 + size:
            break
        if kind == 0xE1 and part[4:10] == b"Exif\x00\x00":
            turned = _orientation(part[10:])
        # kept: JFIF (E0), the colour profile (E2, only this use of it), Adobe's colour information (EE), tables. Not kept: texts, Exif, XMP, IPTC.
        elif not (0xE0 <= kind <= 0xEF or kind == 0xFE) or kind in (0xE0, 0xEE) or (kind == 0xE2 and part[4:15] == b"ICC_PROFILE"):
            out += part
        i += 2 + size
    raise ValueError("not a complete JPEG file")


def _end_of_scan(data: bytes, i: int) -> int:
    """The place behind the end mark of the picture whose first scan begins at ``i``. Between the scans of a progressive picture are tables,
    and these may contain the two bytes of the end mark by chance."""
    i += 2 + int(struct.unpack(">H", data[i + 2:i + 4])[0])
    while (i := data.find(b"\xff", i)) >= 0 and i + 1 < len(data):
        kind = data[i + 1]
        if kind == 0xD9:
            return i + 2
        if kind == 0xFF:
            i += 1
        elif kind == 0 or 0xD0 <= kind <= 0xD7:
            i += 2
        else:
            i += 2 + int(struct.unpack(">H", data[i + 2:i + 4])[0])
    return -1


def _png(data: bytes) -> bytes:
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    out, i, turned = bytearray(data[:8]), 8, 1
    while i + 12 <= len(data):
        size, kind = struct.unpack(">I", data[i:i + 4])[0], data[i + 4:i + 8]
        if kind == b"eXIf":
            turned = _orientation(data[i + 8:i + 8 + size])
        elif kind in _PNG_PARTS:
            out += data[i:i + 12 + size]
        i += 12 + size
        if kind == b"IEND":
            break
    else:
        raise ValueError("not a complete PNG file")
    if turned != 1:
        block = _exif(turned)
        chunk = struct.pack(">I", len(block)) + b"eXIf" + block + struct.pack(">I", zlib.crc32(b"eXIf" + block))
        out[33:33] = chunk  # behind the header of the file (8) and its first chunk (25)
    return bytes(out)


def _webp(data: bytes) -> bytes:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not a WebP file")
    out, i = bytearray(), 12
    while i + 8 <= len(data):
        kind, size = data[i:i + 4], struct.unpack("<I", data[i + 4:i + 8])[0]
        if i + 8 + size > len(data):
            raise ValueError("not a complete WebP file")
        part = bytearray(data[i:i + 8 + size + size % 2])
        if kind == b"VP8X" and len(part) > 8:
            part[8] &= ~0x0C  # it no longer has Exif and XMP
        if kind in _WEBP_PARTS:
            out += part
        i += 8 + size + size % 2
    return b"RIFF" + struct.pack("<I", len(out) + 4) + b"WEBP" + bytes(out)


def _gif(data: bytes) -> bytes:
    """Without comments and without the blocks of applications, except the one that says how often a moving picture is repeated."""
    def blocks(i: int) -> int:
        while data[i]:
            i += data[i] + 1
        return i + 1

    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise ValueError("not a GIF file")
    i = 13 + (3 << (data[10] & 7) + 1 if data[10] & 0x80 else 0)
    out = bytearray(data[:i])
    while data[i] != 0x3B:
        if data[i] == 0x21:
            end = blocks(i + 2)
            keep = data[i + 1] in (0xF9, 0x01) or (data[i + 1] == 0xFF and data[i + 3:i + 14] in (b"NETSCAPE2.0", b"ANIMEXTS1.0"))
        elif data[i] == 0x2C:
            table = data[i + 9]
            end, keep = blocks(i + 11 + (3 << (table & 7) + 1 if table & 0x80 else 0)), True
        else:
            raise ValueError("not a complete GIF file")
        if keep:
            out += data[i:end]
        i = end
    return bytes(out) + b";"


_FORMATS = {"image/jpeg": _jpeg, "image/png": _png, "image/webp": _webp, "image/gif": _gif}


def without_metadata(data: bytes, mime: str) -> bytes:
    """The same picture without the data about it. One that is not built as expected raises ``UnknownBuild``: its data could not be removed, and the user
    was told that they are."""
    try:
        return _FORMATS[mime](data)
    except (ValueError, struct.error, IndexError, KeyError) as exc:
        raise UnknownBuild("it is damaged or built in an unusual way, so the data about place, time and device could not be removed from it."
                           " Open it in a program for pictures and save it again") from exc
