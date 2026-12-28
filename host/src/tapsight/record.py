"""Record the screen as APNG, GIF, or MP4."""

from __future__ import annotations

import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .device import Device, Frame, TapsightError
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


def record_ffmpeg(
    device: Device, path: Path, seconds: float, fps: float, ffmpeg: str
) -> Tuple[int, int]:
    """Record a GIF or MP4 with an installed FFmpeg; return frame and byte counts."""
    extension = path.suffix.lower()
    if extension == ".gif":
        # Use the recording's colours so a still screen stays still across GIF frames.
        options = [
            "-filter_complex",
            "fps=25,split[frames][sample];[sample]palettegen[palette];"
            "[frames][palette]paletteuse=dither=none",
        ]
    elif extension == ".mp4":
        # Pad odd screen sizes for 4:2:0, which is widely supported by players.
        options = [
            "-vf", "fps=50,pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        ]
    else:
        raise ValueError("expected a .gif or .mp4 output")

    w, h, frames = record(device, seconds, fps)
    path = path.absolute()
    # APNG retains the real delays. FFmpeg samples those timestamps, rather
    # than treating each screen capture as if it took exactly 1/fps seconds.
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        source = Path(directory) / "screen.png"
        source.write_bytes(encode_apng(w, h, frames, loops=1))
        video = Path(directory) / ("screen" + extension)
        try:
            subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
                 "-f", "apng", "-i", str(source), "-an", *options, str(video)],
                check=True, capture_output=True, text=True, errors="replace",
            )
        except subprocess.CalledProcessError as exc:
            raise TapsightError("FFmpeg could not write %s: %s" % (
                path.name, exc.stderr.strip() or "exit code %d" % exc.returncode,
            )) from exc
        size = video.stat().st_size
        video.replace(path)
    return len(frames), size
