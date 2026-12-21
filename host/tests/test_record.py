"""Animated PNG output and tapsight record."""

import struct
import zlib

from tapsight import Device
from tapsight.png import decode_png_rgb, encode_apng
from tapsight.record import record, record_apng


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
