"""Tiny PNG writer and reader for RGB565 frames, so the host needs no image library."""

from __future__ import annotations

import struct
import zlib
from array import array
from typing import Tuple


def rgb565_to_rgb(c: int) -> Tuple[int, int, int]:
    r = (c >> 11) & 0x1F
    g = (c >> 5) & 0x3F
    b = c & 0x1F
    return (r * 527 + 23) >> 6, (g * 259 + 33) >> 6, (b * 527 + 23) >> 6


_R = bytes(((i * 527 + 23) >> 6) for i in range(32))
_G = bytes(((i * 259 + 33) >> 6) for i in range(64))


def encode_png(width: int, height: int, pixels: array) -> bytes:
    """pixels: width * height RGB565 values, row by row."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter: none
        row = pixels[y * width : (y + 1) * width]
        line = bytearray(width * 3)
        line[0::3] = bytes(_R[(c >> 11) & 0x1F] for c in row)
        line[1::3] = bytes(_G[(c >> 5) & 0x3F] for c in row)
        line[2::3] = bytes(_R[c & 0x1F] for c in row)
        raw += line

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")


def decode_png_rgb(data: bytes) -> Tuple[int, int, bytes]:
    """Reads back a PNG written by encode_png (8-bit RGB, filter none). For tests."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    off = 8
    width = height = 0
    idat = b""
    while off < len(data):
        (n,) = struct.unpack_from(">I", data, off)
        tag = data[off + 4 : off + 8]
        body = data[off + 8 : off + 8 + n]
        if tag == b"IHDR":
            width, height = struct.unpack_from(">II", body, 0)
        elif tag == b"IDAT":
            idat += body
        off += 12 + n
    raw = zlib.decompress(idat)
    stride = width * 3 + 1
    rgb = b"".join(raw[y * stride + 1 : (y + 1) * stride] for y in range(height))
    return width, height, rgb
