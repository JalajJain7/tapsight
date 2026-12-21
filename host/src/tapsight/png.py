"""Small PNG writer and reader, so the host needs no image library."""

from __future__ import annotations

import struct
import zlib
from array import array
from typing import Tuple

_R = bytes(((i * 527 + 23) >> 6) for i in range(32))
_G = bytes(((i * 259 + 33) >> 6) for i in range(64))


def rgb565_to_rgb(c: int) -> Tuple[int, int, int]:
    return _R[(c >> 11) & 0x1F], _G[(c >> 5) & 0x3F], _R[c & 0x1F]


def rgb565_to_rgb_bytes(pixels: array) -> bytes:
    """RGB565 values to packed 8-bit RGB."""
    out = bytearray(len(pixels) * 3)
    out[0::3] = bytes(_R[(c >> 11) & 0x1F] for c in pixels)
    out[1::3] = bytes(_G[(c >> 5) & 0x3F] for c in pixels)
    out[2::3] = bytes(_R[c & 0x1F] for c in pixels)
    return bytes(out)


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    """Writes packed 8-bit RGB as a PNG."""
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += rgb[y * stride : (y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + _chunk(b"IEND", b"")


def encode_png(width: int, height: int, pixels: array) -> bytes:
    """pixels: width * height RGB565 values, row by row."""
    return encode_png_rgb(width, height, rgb565_to_rgb_bytes(pixels))


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode_png_rgb(data: bytes) -> Tuple[int, int, bytes]:
    """Reads an 8-bit RGB, RGBA, grey or grey+alpha PNG (not interlaced, no
    palette) into packed 8-bit RGB. Alpha is dropped."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    off = 8
    width = height = depth = ctype = interlace = 0
    idat = bytearray()
    while off + 8 <= len(data):
        (n,) = struct.unpack_from(">I", data, off)
        tag = data[off + 4 : off + 8]
        body = data[off + 8 : off + 8 + n]
        if tag == b"IHDR":
            width, height, depth, ctype, _, _, interlace = struct.unpack_from(">IIBBBBB", body, 0)
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
        off += 12 + n
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(ctype)
    if depth != 8 or channels is None or interlace:
        raise ValueError("only 8-bit, non-interlaced RGB, RGBA or grey PNGs are supported")
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    prev = bytearray(stride)
    out = bytearray(width * height * 3)
    pos = 0
    for y in range(height):
        f = raw[pos]
        line = bytearray(raw[pos + 1 : pos + 1 + stride])
        pos += 1 + stride
        bpp = channels
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                ul = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(left, prev[i], ul)) & 0xFF
        elif f != 0:
            raise ValueError("bad PNG filter %d" % f)
        o = y * width * 3
        if channels == 3:
            out[o : o + width * 3] = line
        elif channels == 4:
            px = bytearray(width * 3)
            px[0::3], px[1::3], px[2::3] = line[0::4], line[1::4], line[2::4]
            out[o : o + width * 3] = px
        else:
            g = line[0::channels]
            px = bytearray(width * 3)
            px[0::3] = px[1::3] = px[2::3] = g
            out[o : o + width * 3] = px
        prev = line
    return width, height, bytes(out)


def _changed_box(width: int, height: int, a: bytes, b: bytes):
    """The smallest rectangle (x, y, w, h) holding every pixel that differs
    between two packed RGB images, or None when they are the same."""
    stride = width * 3
    rows = [y for y in range(height) if a[y * stride : (y + 1) * stride] != b[y * stride : (y + 1) * stride]]
    if not rows:
        return None
    y0, y1 = rows[0], rows[-1]
    x0, x1 = width, -1
    for y in rows:
        ra, rb = a[y * stride : (y + 1) * stride], b[y * stride : (y + 1) * stride]
        for x in range(width):
            if ra[x * 3 : x * 3 + 3] != rb[x * 3 : x * 3 + 3]:
                x0 = min(x0, x)
                break
        for x in range(width - 1, -1, -1):
            if ra[x * 3 : x * 3 + 3] != rb[x * 3 : x * 3 + 3]:
                x1 = max(x1, x)
                break
    return x0, y0, x1 - x0 + 1, y1 - y0 + 1


def _crop_rows(width: int, rgb: bytes, x: int, y: int, w: int, h: int) -> bytes:
    raw = bytearray()
    for yy in range(y, y + h):
        raw.append(0)
        raw += rgb[(yy * width + x) * 3 : (yy * width + x + w) * 3]
    return zlib.compress(bytes(raw), 6)


def encode_apng(width: int, height: int, frames, loops: int = 0) -> bytes:
    """Writes an animated PNG from (rgb, delay_ms) pairs, each rgb packed 8-bit
    RGB of the whole screen. Frames that don't change anything are folded into
    the one before, and later frames carry only the rectangle that changed.
    Browsers and GitHub show it as an animation; other viewers show frame 1."""
    merged = []
    for rgb, delay in frames:
        if merged and merged[-1][0] == rgb:
            merged[-1][1] += delay
        else:
            merged.append([rgb, delay])
    if not merged:
        raise ValueError("no frames")
    out = [b"\x89PNG\r\n\x1a\n", _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))]
    out.append(_chunk(b"acTL", struct.pack(">II", len(merged), loops)))
    seq = 0
    prev = None
    for rgb, delay in merged:
        delay = max(1, min(int(delay), 65535))
        if prev is None:
            box = (0, 0, width, height)
        else:
            box = _changed_box(width, height, prev, rgb) or (0, 0, 1, 1)
        x, y, w, h = box
        out.append(_chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, w, h, x, y, delay, 1000, 0, 0)))
        seq += 1
        data = _crop_rows(width, rgb, x, y, w, h)
        if prev is None:
            out.append(_chunk(b"IDAT", data))
        else:
            out.append(_chunk(b"fdAT", struct.pack(">I", seq) + data))
            seq += 1
        prev = rgb
    out.append(_chunk(b"IEND", b""))
    return b"".join(out)
