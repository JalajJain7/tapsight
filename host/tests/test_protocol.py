import random
import struct
from array import array

import pytest

from tapsight import protocol as P
from tapsight.png import decode_png_rgb, encode_png, rgb565_to_rgb


def test_crc():
    assert P.crc16(b"123456789") == 0x29B1


def test_packet_round_trip_and_logs():
    pkt = P.encode_packet(P.PONG, b"\x01\x02")
    stream = b"boot ok\r\nhalf a li" + pkt + b"ne\n" + P.encode_packet(P.ACK, b"\x05\x00\x00")
    parser = P.PacketParser()
    events = []
    for b in stream:  # one byte at a time, like a slow port
        events += parser.feed(bytes([b]))
    assert events == [
        P.LogLine("boot ok"),
        P.Packet(P.PONG, b"\x01\x02"),
        P.LogLine("half a line"),
        P.Packet(P.ACK, b"\x05\x00\x00"),
    ]


def test_corrupt_packet_becomes_log_and_next_one_survives():
    bad = bytearray(P.encode_packet(P.PONG, b"abc"))
    bad[-1] ^= 0xFF
    good = P.encode_packet(P.PONG, b"xyz")
    events = P.PacketParser().feed(bytes(bad) + good)
    assert [e for e in events if isinstance(e, P.Packet)] == [P.Packet(P.PONG, b"xyz")]


def test_sync_bytes_inside_log_text_do_not_stall():
    events = P.PacketParser().feed(b"\xa5T\xff\xff\xffjunk\n" + P.encode_packet(P.PONG))
    assert P.Packet(P.PONG, b"") in events


def _row_round_trip(px):
    enc = P.rle_encode_row(px)
    out = array("H")
    assert P.rle_decode_row(enc, 0, len(px), out) == len(enc)
    assert list(out) == px


def test_rle():
    _row_round_trip([0x1234])
    _row_round_trip([7] * 1000)
    _row_round_trip(list(range(300)))
    rnd = random.Random(2)
    for _ in range(300):
        w = rnd.randint(1, 400)
        row = []
        for i in range(w):
            row.append(rnd.randrange(65536) if rnd.random() < 0.3 or not row else row[-1])
        _row_round_trip(row)
    assert P.rle_encode_row([0] * 240) == b"\xff\x00\x00\xed\x00\x00"


def test_rle_rejects_short_data():
    with pytest.raises(ValueError):
        P.rle_decode_row(b"\x05\x01\x02", 0, 6, array("H"))


def test_touch_payload_layout():
    p = P.touch_payload(3, P.SWIPE, -1, 2, 300, 4, 250)
    assert struct.unpack("<HBhhhhH", p) == (3, P.SWIPE, -1, 2, 300, 4, 250)
    assert len(p) == 13


def test_png_round_trip():
    px = array("H", [0xF800, 0x07E0, 0x001F, 0xFFFF, 0x0000, 0x8410])
    w, h, rgb = decode_png_rgb(encode_png(3, 2, px))
    assert (w, h) == (3, 2)
    assert rgb[:9] == bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])
    assert rgb[9:12] == bytes([255, 255, 255])
    assert rgb565_to_rgb(0x8410) == tuple(rgb[15:18])
