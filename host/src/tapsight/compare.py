"""Compares a screenshot with a saved reference picture ("golden")."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .png import decode_png_rgb, encode_png_rgb

Rect = Tuple[int, int, int, int]  # x, y, width, height


@dataclass
class Comparison:
    match: bool
    width: int
    height: int
    diff_pixels: int
    total_pixels: int
    box: Optional[Rect]  # smallest rectangle holding every differing pixel
    diff_png: bytes  # reference greyed out, differences in magenta (empty when identical)
    reason: str = ""

    @property
    def fraction(self) -> float:
        return self.diff_pixels / self.total_pixels if self.total_pixels else 0.0

    def summary(self) -> str:
        if self.reason:
            return self.reason
        if self.match and not self.diff_pixels:
            return "matches exactly"
        x = "%d of %d pixels differ (%.2f%%)" % (self.diff_pixels, self.total_pixels, self.fraction * 100)
        if self.box:
            x += ", inside x=%d y=%d w=%d h=%d" % self.box
        return ("within tolerance: " if self.match else "differs: ") + x


def _in_rects(x: int, y: int, rects: Sequence[Rect]) -> bool:
    for rx, ry, rw, rh in rects:
        if rx <= x < rx + rw and ry <= y < ry + rh:
            return True
    return False


def compare_rgb(
    width: int,
    height: int,
    actual: bytes,
    ref_width: int,
    ref_height: int,
    reference: bytes,
    tolerance: int = 0,
    max_diff_fraction: float = 0.0,
    ignore: Sequence[Rect] = (),
) -> Comparison:
    """actual and reference are packed 8-bit RGB. tolerance: largest allowed
    difference per colour channel (0-255). max_diff_fraction: share of pixels
    allowed to differ. ignore: rectangles left out (a clock, a spinner)."""
    if (width, height) != (ref_width, ref_height):
        return Comparison(
            False, width, height, width * height, width * height, None, b"",
            "size differs: screen is %dx%d, reference is %dx%d" % (width, height, ref_width, ref_height),
        )
    if actual == reference:
        return Comparison(True, width, height, 0, width * height, None, b"")
    diff = bytearray(len(reference))
    # grey, dimmed copy of the reference as the background
    for i in range(0, len(reference), 3):
        g = (reference[i] * 30 + reference[i + 1] * 59 + reference[i + 2] * 11) // 100
        g = 64 + g // 3
        diff[i] = diff[i + 1] = diff[i + 2] = g
    count = 0
    counted = 0
    x0 = y0 = 1 << 30
    x1 = y1 = -1
    for y in range(height):
        for x in range(width):
            if ignore and _in_rects(x, y, ignore):
                i = (y * width + x) * 3
                diff[i], diff[i + 1], diff[i + 2] = 40, 60, 120  # ignored: blue
                continue
            counted += 1
            i = (y * width + x) * 3
            if (
                abs(actual[i] - reference[i]) > tolerance
                or abs(actual[i + 1] - reference[i + 1]) > tolerance
                or abs(actual[i + 2] - reference[i + 2]) > tolerance
            ):
                count += 1
                diff[i], diff[i + 1], diff[i + 2] = 255, 0, 255
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
    box = (x0, y0, x1 - x0 + 1, y1 - y0 + 1) if count else None
    ok = count == 0 or (counted and count / counted <= max_diff_fraction)
    return Comparison(bool(ok), width, height, count, counted, box, encode_png_rgb(width, height, bytes(diff)))


def golden_dir(path: Optional[str] = None) -> str:
    return path or os.environ.get("TAPSIGHT_GOLDENS") or os.path.join("tests", "screens")


def golden_path(name: str, directory: Optional[str] = None) -> str:
    if not name or any(c in name for c in "/\\") or name.startswith("."):
        raise ValueError("a reference name is a plain file name, like 'settings' or 'home-dark'")
    if not name.endswith(".png"):
        name += ".png"
    return os.path.join(golden_dir(directory), name)


def load_golden(name: str, directory: Optional[str] = None) -> Tuple[int, int, bytes]:
    with open(golden_path(name, directory), "rb") as f:
        return decode_png_rgb(f.read())


def save_golden(png: bytes, name: str, directory: Optional[str] = None) -> str:
    path = golden_path(name, directory)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)
    return path
