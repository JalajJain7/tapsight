"""Records the screen as an animated PNG: tapsight record demo.png"""

from __future__ import annotations

import time
from typing import Callable, List, Optional, Tuple

from .device import Device, Frame
from .png import encode_apng


def record(
    device: Device,
    seconds: float,
    fps: float = 10.0,
    on_frame: Optional[Callable[[int, Frame], None]] = None,
) -> Tuple[int, int, List[Tuple[bytes, int]]]:
    """Takes screenshots for `seconds`, at most `fps` a second, and returns
    (width, height, [(rgb, delay_ms), ...]) ready for encode_apng. Only rows
    that changed cross the cable after the first picture, so a still screen
    costs almost nothing."""
    gap = 1.0 / max(0.1, fps)
    shots: List[Tuple[float, Frame]] = []
    start = time.monotonic()
    end = start + seconds
    while True:
        t = time.monotonic()
        f = device.screenshot()
        shots.append((t, f))
        if on_frame:
            on_frame(len(shots), f)
        if time.monotonic() >= end:
            break
        wait = t + gap - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, max(0.0, end - time.monotonic())))
    w, h = shots[0][1].width, shots[0][1].height
    frames = []
    for i, (t, f) in enumerate(shots):
        nxt = shots[i + 1][0] if i + 1 < len(shots) else max(t + gap, end)
        frames.append((f.rgb(), int(round((nxt - t) * 1000))))
    return w, h, frames


def record_apng(device: Device, path: str, seconds: float, fps: float = 10.0, **kw) -> Tuple[int, int]:
    """Records and writes an animated PNG; returns (pictures taken, file bytes)."""
    w, h, frames = record(device, seconds, fps, **kw)
    data = encode_apng(w, h, frames)
    with open(path, "wb") as fh:
        fh.write(data)
    return len(frames), len(data)
