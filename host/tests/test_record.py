"""Animated PNG output and tapsight record."""

import json
import shutil
import struct
import subprocess
import zlib
from contextlib import nullcontext
from fractions import Fraction

import pytest

from tapsight import Device, cli
from tapsight.png import decode_png_rgb, encode_apng
from tapsight.record import record, record_apng, record_ffmpeg


def chunks(data):
    off = 8
    while off < len(data):
        (n,) = struct.unpack_from(">I", data, off)
        yield data[off + 4 : off + 8], data[off + 8 : off + 8 + n]
        off += 12 + n


def play(data):
    """A small APNG player for the files encode_apng writes (filter 0, dispose
    none, blend source): returns every frame as whole packed RGB."""
    width = height = 0
    frames, canvas, cur = [], None, None
    for tag, body in chunks(data):
        if tag == b"IHDR":
            width, height = struct.unpack_from(">II", body)
            canvas = bytearray(width * height * 3)
        elif tag == b"fcTL":
            _, w, h, x, y, delay, den, _, _ = struct.unpack(">IIIIIHHBB", body)
            cur = (w, h, x, y, delay * 1000 // den)
        elif tag in (b"IDAT", b"fdAT"):
            raw = zlib.decompress(body if tag == b"IDAT" else body[4:])
            w, h, x, y, delay = cur
            for r in range(h):
                line = raw[r * (w * 3 + 1) + 1 : (r + 1) * (w * 3 + 1)]
                o = ((y + r) * width + x) * 3
                canvas[o : o + w * 3] = line
            frames.append((bytes(canvas), delay))
    return width, height, frames


def solid(w, h, c):
    return bytes(c) * (w * h)


def test_apng_round_trip():
    w, h = 6, 4
    a = solid(w, h, (10, 20, 30))
    b = bytearray(a)
    b[(2 * w + 3) * 3 : (2 * w + 3) * 3 + 3] = bytes((255, 0, 0))  # one pixel changes
    frames = [(a, 100), (a, 50), (bytes(b), 200), (a, 100)]
    data = encode_apng(w, h, frames)
    tags = [t for t, _ in chunks(data)]
    assert tags[:3] == [b"IHDR", b"acTL", b"fcTL"] and tags[-1] == b"IEND"
    actl = dict(chunks(data))[b"acTL"]
    assert struct.unpack(">II", actl) == (3, 0)  # the repeated first frame was folded in
    seqs = [struct.unpack_from(">I", body)[0] for t, body in chunks(data) if t in (b"fcTL", b"fdAT")]
    assert seqs == list(range(len(seqs)))
    pw, ph, played = play(data)
    assert (pw, ph) == (w, h)
    assert [d for _, d in played] == [150, 200, 100]
    assert played[0][0] == a and played[1][0] == bytes(b) and played[2][0] == a
    # the second frame carries only the 1 x 1 rectangle that changed
    fctls = [struct.unpack(">IIIIIHHBB", body) for t, body in chunks(data) if t == b"fcTL"]
    assert fctls[1][1:5] == (1, 1, 3, 2)
    # ordinary PNG readers see the first frame
    assert decode_png_rgb(data) == (w, h, a)


def test_record_from_the_simulator(sim_port, tmp_path):
    with Device(sim_port) as d:
        w, h, frames = record(d, 0.6, fps=10)
        assert (w, h) == (240, 280)
        assert len(frames) >= 2
        assert sum(delay for _, delay in frames) >= 500
        out = tmp_path / "rec.png"
        n, size = record_apng(d, str(out), 0.3, fps=5)
    data = out.read_bytes()
    assert size == len(data) and n >= 1
    assert decode_png_rgb(data)[:2] == (240, 280)


@pytest.fixture
def synthetic_recording(monkeypatch):
    frames = [
        (solid(3, 3, (255, 0, 0)), 120),
        (solid(3, 3, (0, 255, 0)), 360),
        (solid(3, 3, (0, 0, 255)), 220),
    ]
    monkeypatch.setattr("tapsight.record.record", lambda *args, **kwargs: (3, 3, frames))
    monkeypatch.setattr(cli, "_device", lambda args: nullcontext(None))


@pytest.mark.parametrize("extension", [".gif", ".mp4"])
def test_record_cli_exports_with_ffmpeg(extension, synthetic_recording, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is not installed")
    if extension == ".mp4":
        encoders = subprocess.check_output([ffmpeg, "-hide_banner", "-encoders"], text=True)
        if "libx264 " not in encoders:
            pytest.skip("FFmpeg lacks the libx264 encoder")

    out = tmp_path / ("recording" + extension)
    assert cli.main(["record", str(out)]) == 0
    signature = out.read_bytes()[:8]
    if extension == ".gif":
        assert signature[:4] == b"GIF8"
    else:
        assert signature[4:] == b"ftyp"

    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        info = json.loads(subprocess.check_output(
            [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out)],
            text=True,
        ))
        video = info["streams"][0]
        assert video["codec_name"] == ("gif" if extension == ".gif" else "h264")
        padded_size = 3 if extension == ".gif" else 4
        assert (video["width"], video["height"]) == (padded_size, padded_size)
        tolerance = 0.04 if extension == ".gif" else 0.02
        assert float(info["format"]["duration"]) == pytest.approx(0.7, abs=tolerance)
        if extension == ".mp4":
            assert 0 < Fraction(video["avg_frame_rate"]) <= 60


def test_still_gif_stays_small_for_ten_seconds(monkeypatch, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is not installed")

    with Device("demo") as device:
        frame = device.screenshot()
        # Use the demo screen's real colours without waiting ten seconds.
        monkeypatch.setattr(
            "tapsight.record.record",
            lambda *args, **kwargs: (frame.width, frame.height, [(frame.rgb(), 10_000)]),
        )
        out = tmp_path / "still.gif"
        _, size = record_ffmpeg(device, out, 10, 10, ffmpeg)

    assert 0 < size == out.stat().st_size < 100_000
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        duration = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
             "default=noprint_wrappers=1:nokey=1", str(out)], text=True,
        )
        assert float(duration) == pytest.approx(10, abs=0.04)


def test_record_cli_falls_back_to_named_png(synthetic_recording, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(shutil, "which", lambda command: None)
    out = tmp_path / "recording.mp4"
    out.write_bytes(b"keep the existing video")
    fallback = out.with_suffix(".png")
    assert cli.main(["record", str(out)]) == 0
    captured = capsys.readouterr()
    assert "FFmpeg not found" in captured.err
    assert str(fallback) in captured.err and str(fallback) in captured.out
    assert out.read_bytes() == b"keep the existing video"
    assert play(fallback.read_bytes())[:2] == (3, 3)

    assert cli.main(["record", str(out)]) == 2
    assert "fallback file already exists" in capsys.readouterr().err
