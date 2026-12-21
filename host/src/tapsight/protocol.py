"""tapsight wire protocol: packets, CRC and the picture encoding.

Mirrors src/tapsight_core.h on the device. See docs/PROTOCOL.md.
"""

from __future__ import annotations

import struct
from array import array
from dataclasses import dataclass
from typing import Iterator, List, Optional, Tuple, Union

SYNC = b"\xa5T"
PROTOCOL_VERSION = 1
HEADER = 5
TRAILER = 2
MAX_PAYLOAD = 4096

# host -> device
HELLO = 0x01
SHOT = 0x02
TOUCH = 0x03
PING = 0x04
BUTTON = 0x05
UI = 0x06
TEXT = 0x07
# device -> host
INFO = 0x81
SHOT_BEGIN = 0x82
SHOT_ROWS = 0x83
SHOT_END = 0x84
ACK = 0x85
UI_ITEMS = 0x86
PONG = 0x87

SHOT_RAW = 1
SHOT_CHANGED = 2

RAW565 = 0
RLE565 = 1

TAP = 1
LONG_PRESS = 2
SWIPE = 3

CAP_SHOT = 1
CAP_TOUCH = 2
CAP_BUTTONS = 4
CAP_UI = 8
CAP_TEXT = 16

TEXT_CHUNK = 60  # bytes of UTF-8 per TEXT packet (the device takes 64-byte packets)

# flags on each object in UI_ITEMS
UI_HIDDEN = 1
UI_CHECKED = 2
UI_DISABLED = 4
UI_CLICKABLE = 8
UI_FOCUSED = 16

STATUS = {
    0: "ok",
    1: "busy",
    2: "not supported by this firmware",
    3: "bad request",
    4: "no frame drawn yet (the firmware hasn't passed any drawn area to Tapsight.area(): is the flush hook in place?)",
    5: "the app never read the injected touch or keys",
    6: "nothing on screen has focus to type into; tap the text field first",
}


def crc16(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE. crc16(b"123456789") == 0x29B1."""
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def encode_packet(msg_type: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too long")
    body = bytes([msg_type]) + struct.pack("<H", len(payload)) + payload
    return SYNC + body + struct.pack("<H", crc16(body))


@dataclass
class Packet:
    type: int
    payload: bytes


@dataclass
class LogLine:
    text: str


Event = Union[Packet, LogLine]


class PacketParser:
    """Splits a serial byte stream into packets and the firmware's own log text.

    Bytes that are not part of a valid packet (wrong CRC, no sync) are treated
    as log output, so normal Serial.print() lines can share the port.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self._line = bytearray()

    def feed(self, data: bytes) -> List[Event]:
        self._buf += data
        out: List[Event] = []
        while self._buf:
            i = self._buf.find(SYNC)
            if i < 0:
                # keep a trailing 0xA5 in case the 'T' is still on its way
                keep = 1 if self._buf[-1:] == SYNC[:1] else 0
                self._log(bytes(self._buf[: len(self._buf) - keep]), out)
                del self._buf[: len(self._buf) - keep]
                break
            if i:
                self._log(bytes(self._buf[:i]), out)
                del self._buf[:i]
            if len(self._buf) < HEADER:
                break
            length = struct.unpack_from("<H", self._buf, 3)[0]
            if length > MAX_PAYLOAD:
                self._log(bytes(self._buf[:1]), out)
                del self._buf[:1]
                continue
            total = HEADER + length + TRAILER
            if len(self._buf) < total:
                break
            body = bytes(self._buf[2 : HEADER + length])
            (want,) = struct.unpack_from("<H", self._buf, HEADER + length)
            if crc16(body) != want:
                self._log(bytes(self._buf[:1]), out)
                del self._buf[:1]
                continue
            out.append(Packet(body[0], body[3:]))
            del self._buf[:total]
        return out

    def _log(self, data: bytes, out: List[Event]) -> None:
        self._line += data
        while True:
            j = self._line.find(b"\n")
            if j < 0:
                break
            text = self._line[:j].decode("utf-8", "replace").rstrip("\r")
            del self._line[: j + 1]
            out.append(LogLine(text))
        if len(self._line) > 4096:  # a line with no end: flush it anyway
            out.append(LogLine(self._line.decode("utf-8", "replace")))
            self._line.clear()


def rle_decode_row(data: bytes, offset: int, width: int, out: array) -> int:
    """Decodes one row into out (appending width pixels). Returns the new offset."""
    x = 0
    n = len(data)
    while x < width:
        if offset >= n:
            raise ValueError("picture data ended early")
        h = data[offset]
        offset += 1
        if h < 0x80:
            count = h + 1
            end = offset + count * 2
            if x + count > width or end > n:
                raise ValueError("bad picture data")
            out.frombytes(data[offset:end]) if _LE else out.extend(struct.unpack_from("<%dH" % count, data, offset))
            offset = end
        else:
            count = h - 0x80 + 2
            if x + count > width or offset + 2 > n:
                raise ValueError("bad picture data")
            (c,) = struct.unpack_from("<H", data, offset)
            offset += 2
            out.extend([c] * count)
        x += count
    return offset


def rle_encode_row(px: List[int]) -> bytes:
    """Host-side encoder, used by tests to check against the device's output."""
    out = bytearray()
    i, w = 0, len(px)
    while i < w:
        c = px[i]
        run = 1
        while i + run < w and run < 129 and px[i + run] == c:
            run += 1
        if run >= 2:
            out += bytes([0x80 + run - 2]) + struct.pack("<H", c)
            i += run
            continue
        lit: List[int] = []
        while i < w and len(lit) < 128:
            if i + 1 < w and px[i] == px[i + 1]:
                break
            lit.append(px[i])
            i += 1
        out += bytes([len(lit) - 1]) + struct.pack("<%dH" % len(lit), *lit)
    return bytes(out)


_LE = array("H", [1]).tobytes() == b"\x01\x00"


def _str(payload: bytes, off: int) -> Tuple[str, int]:
    n = payload[off]
    return payload[off + 1 : off + 1 + n].decode("utf-8", "replace"), off + 1 + n


@dataclass
class Info:
    protocol: int
    width: int
    height: int
    pixel_format: int
    caps: int
    free_heap: int
    free_psram: int
    firmware: str
    board: str
    buttons: int = 0
    fps: float = 0.0  # frames per second the app reports, 0 if it doesn't
    areas: int = -1  # drawn rectangles the device has copied so far (-1: older firmware)

    @property
    def can_shoot(self) -> bool:
        return bool(self.caps & CAP_SHOT)

    @property
    def can_touch(self) -> bool:
        return bool(self.caps & CAP_TOUCH)

    @property
    def can_type(self) -> bool:
        """The firmware takes typed text."""
        return bool(self.caps & CAP_TEXT)

    @property
    def can_list(self) -> bool:
        """The firmware can list the objects on screen (LVGL apps)."""
        return bool(self.caps & CAP_UI)

    @classmethod
    def parse(cls, p: bytes) -> "Info":
        proto, w, h, fmt, caps, heap, psram = struct.unpack_from("<BHHBBII", p, 0)
        fw, off = _str(p, 15)
        board, off = _str(p, off)
        buttons, fps, areas = 0, 0.0, -1
        if len(p) >= off + 3:
            buttons = p[off]
            fps = struct.unpack_from("<H", p, off + 1)[0] / 10.0
        if len(p) >= off + 7:
            areas = struct.unpack_from("<I", p, off + 3)[0]
        return cls(proto, w, h, fmt, caps, heap, psram, fw, board, buttons, fps, areas)


@dataclass
class ScreenObject:
    """One object on screen, as the device's UI library sees it."""

    kind: str  # "button", "label", "checkbox", "slider", ... or "object"
    text: str  # what it shows; a button takes its label's text; sliders give their value
    x: int
    y: int
    w: int
    h: int
    depth: int  # 0 for the screen, 1 for what sits on it, and so on
    flags: int
    index: int = 0  # position in the list (depth-first order)
    parent: Optional[int] = None  # index of the object that holds this one

    @property
    def hidden(self) -> bool:
        return bool(self.flags & UI_HIDDEN)

    @property
    def checked(self) -> bool:
        return bool(self.flags & UI_CHECKED)

    @property
    def disabled(self) -> bool:
        return bool(self.flags & UI_DISABLED)

    @property
    def clickable(self) -> bool:
        return bool(self.flags & UI_CLICKABLE)

    @property
    def focused(self) -> bool:
        return bool(self.flags & UI_FOCUSED)

    @property
    def center(self) -> Tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    def to_dict(self) -> dict:
        d = {"kind": self.kind, "text": self.text, "x": self.x, "y": self.y, "w": self.w, "h": self.h, "depth": self.depth}
        for name in ("hidden", "checked", "disabled", "clickable", "focused"):
            if getattr(self, name):
                d[name] = True
        return d


def parse_ui_items(payload: bytes) -> List[ScreenObject]:
    """Objects in one UI_ITEMS payload (index and parent are filled in later)."""
    count = payload[2]
    off = 3
    out: List[ScreenObject] = []
    for _ in range(count):
        depth, flags, x, y, w, h = struct.unpack_from("<BBhhHH", payload, off)
        off += 10
        kind, off = _str(payload, off)
        text, off = _str(payload, off)
        out.append(ScreenObject(kind, text, x, y, w, h, depth, flags))
    return out


def link_objects(objs: List[ScreenObject]) -> List[ScreenObject]:
    """Numbers the objects and works out each one's parent from the depths."""
    stack: List[int] = []
    for i, o in enumerate(objs):
        o.index = i
        while stack and objs[stack[-1]].depth >= o.depth:
            stack.pop()
        o.parent = stack[-1] if stack else None
        stack.append(i)
    return objs


def touch_payload(req_id: int, kind: int, x1: int, y1: int, x2: int = 0, y2: int = 0, duration_ms: int = 0) -> bytes:
    return struct.pack("<HBhhhhH", req_id & 0xFFFF, kind, x1, y1, x2, y2, duration_ms)


def iter_rows(payload: bytes, width: int, encoding: int) -> Iterator[Tuple[int, array]]:
    """Yields (y, row pixels) from one SHOT_ROWS payload."""
    _, y0, rows = struct.unpack_from("<HHH", payload, 0)
    off = 6
    for y in range(y0, y0 + rows):
        row = array("H")
        if encoding == RLE565:
            off = rle_decode_row(payload, off, width, row)
        else:
            end = off + width * 2
            if end > len(payload):
                raise ValueError("picture data ended early")
            row.frombytes(payload[off:end])
            if not _LE:
                row.byteswap()
            off = end
        yield y, row
    if off != len(payload):
        raise ValueError("extra bytes after picture rows")


def status_text(code: int) -> str:
    return STATUS.get(code, "status %d" % code)


def find_packet(events: List[Event], msg_type: int) -> Optional[Packet]:
    for e in events:
        if isinstance(e, Packet) and e.type == msg_type:
            return e
    return None
