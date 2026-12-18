import struct
import zlib

import pytest

from tapsight.compare import compare_rgb, golden_path, load_golden, save_golden
from tapsight.png import decode_png_rgb, encode_png_rgb


def _png(width, height, rows, ctype=2, filters=None):
    """Builds a PNG with the given filter per row (raw rows already filtered)."""
    raw = b"".join(bytes([f]) + r for f, r in zip(filters or [0] * height, rows))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, ctype, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def test_png_filters_and_alpha():
    # 2x2 RGBA: row 0 with Sub filter, row 1 with Up filter
    r0 = bytes([10, 20, 30, 255, 5, 5, 5, 255])  # second pixel = first + 5
    r1 = bytes([1, 1, 1, 0, 2, 2, 2, 0])  # adds to row above
    w, h, rgb = decode_png_rgb(_png(2, 2, [r0, r1], ctype=6, filters=[1, 2]))
    assert (w, h) == (2, 2)
    assert rgb == bytes([10, 20, 30, 15, 25, 35, 11, 21, 31, 17, 27, 37])


def test_png_grey_average_paeth():
    w, h, rgb = decode_png_rgb(_png(2, 2, [bytes([100, 10]), bytes([4, 6])], ctype=0, filters=[3, 4]))
    # row 0 Average: a=0,b=0 -> 100; then 10 + (100+0)//2 = 60
    # row 1 Paeth: x0 = 4 + paeth(0,100,0)=104; x1 = 6 + paeth(104,60,100) -> p=64 closest is 60 -> 66
    assert rgb == bytes([100] * 3 + [60] * 3 + [104] * 3 + [66] * 3)


def test_compare():
    a = bytes([0] * 3 * 4)
    assert compare_rgb(2, 2, a, 2, 2, a).match
    b = bytes([0] * 9 + [10, 0, 0])
    r = compare_rgb(2, 2, b, 2, 2, a)
    assert not r.match and r.diff_pixels == 1 and r.box == (1, 1, 1, 1)
    assert decode_png_rgb(r.diff_png)[2][9:12] == bytes([255, 0, 255])
    assert compare_rgb(2, 2, b, 2, 2, a, tolerance=10).match
    assert compare_rgb(2, 2, b, 2, 2, a, max_diff_fraction=0.25).match
    assert compare_rgb(2, 2, b, 2, 2, a, ignore=[(1, 1, 1, 1)]).match
    r = compare_rgb(2, 2, a, 3, 2, a + bytes(6))
    assert not r.match and "size differs" in r.summary()


def test_golden_files(tmp_path):
    png = encode_png_rgb(1, 1, b"\x01\x02\x03")
    path = save_golden(png, "home", str(tmp_path))
    assert path.endswith("home.png")
    assert load_golden("home", str(tmp_path)) == (1, 1, b"\x01\x02\x03")
    for bad in ("../x", "a/b", ".hidden", ""):
        with pytest.raises(ValueError):
            golden_path(bad, str(tmp_path))
