"""Talks to a board running the tapsight device component over a serial port."""

from __future__ import annotations

import struct
import time
from array import array
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import serial  # pyserial
from serial.tools import list_ports

from . import protocol as P
from .compare import Comparison, compare_rgb, load_golden, save_golden
from .png import encode_png, rgb565_to_rgb_bytes

# USB IDs of common ESP32 boards' USB ports: Espressif's own (S2, S3, C3, C6),
# Silicon Labs CP210x, WCH CH340/CH9102 and FTDI.
KNOWN_VIDS = {0x303A: "Espressif USB", 0x10C4: "CP210x", 0x1A86: "CH34x", 0x0403: "FTDI"}


class TapsightError(Exception):
    pass


class _NoFrameYet(Exception):
    pass


@dataclass
class Frame:
    width: int
    height: int
    pixels: array  # RGB565, row by row
    capture_ms: float  # time on the device, as it reports
    total_ms: float  # request to last byte, on this computer
    wire_bytes: int
    rows_sent: int = -1  # rows that came over the wire; fewer when only changed rows were asked for
    x: int = 0  # where this picture's top-left corner sits on the screen (parts of the screen)
    y: int = 0

    def crop(self, x: int, y: int, w: int, h: int) -> "Frame":
        """The part of this picture at (x, y), w by h, clipped to the picture."""
        x1, y1 = max(0, x), max(0, y)
        x2, y2 = min(self.width, x + w), min(self.height, y + h)
        if x2 <= x1 or y2 <= y1:
            raise TapsightError("the region %d,%d %dx%d is outside the %dx%d screen" % (x, y, w, h, self.width, self.height))
        px = array("H")
        for row in range(y1, y2):
            px.extend(self.pixels[row * self.width + x1 : row * self.width + x2])
        return Frame(x2 - x1, y2 - y1, px, self.capture_ms, self.total_ms, self.wire_bytes, y2 - y1, self.x + x1, self.y + y1)

    def png(self) -> bytes:
        return encode_png(self.width, self.height, self.pixels)

    def save_png(self, path: str) -> None:
        with open(path, "wb") as f:
            f.write(self.png())

    def pixel(self, x: int, y: int) -> int:
        return self.pixels[y * self.width + x]

    def rgb(self) -> bytes:
        return rgb565_to_rgb_bytes(self.pixels)

    def same_as(self, other: "Frame") -> bool:
        return self.width == other.width and self.height == other.height and self.pixels == other.pixels

    def compare(self, name: str, tolerance: int = 0, max_diff_fraction: float = 0.0, ignore=(), directory: Optional[str] = None) -> Comparison:
        """Compares with the saved reference picture `name` (tests/screens/<name>.png by default)."""
        rw, rh, ref = load_golden(name, directory)
        return compare_rgb(self.width, self.height, self.rgb(), rw, rh, ref, tolerance, max_diff_fraction, ignore)

    def save_golden(self, name: str, directory: Optional[str] = None) -> str:
        """Saves this frame as the reference picture `name`; returns its path."""
        return save_golden(self.png(), name, directory)


def candidate_ports() -> List[str]:
    return [p.device for p in list_ports.comports() if p.vid in KNOWN_VIDS]


def find_port() -> str:
    ports = candidate_ports()
    if len(ports) == 1:
        return ports[0]
    if not ports:
        raise TapsightError("no ESP32 serial port found; pass --port")
    raise TapsightError("several serial ports found (%s); pass --port" % ", ".join(ports))


def find_objects(objs: List[P.ScreenObject], text: str, kind: Optional[str] = None) -> List[P.ScreenObject]:
    want = text.casefold()
    scored = []
    for o in objs:
        if kind and o.kind != kind:
            continue
        if o.text == text:
            q = 0
        elif o.text.casefold() == want:
            q = 1
        elif want and want in o.text.casefold():
            q = 2
        else:
            continue
        scored.append((q, 0 if o.clickable else 1, o.index, o))
    scored.sort(key=lambda t: t[:3])
    # a button and its own label show the same text: keep just the button
    out: List[P.ScreenObject] = []
    taken = set()
    for *_, o in scored:
        if o.parent in taken and o.text == objs_by_index(objs, o.parent).text:
            continue
        taken.add(o.index)
        out.append(o)
    return out


def objs_by_index(objs: List[P.ScreenObject], i: int) -> P.ScreenObject:
    for o in objs:
        if o.index == i:
            return o
    raise KeyError(i)


def clickable_holder(objs: List[P.ScreenObject], o: P.ScreenObject) -> P.ScreenObject:
    """The object itself if it is clickable, else the nearest one holding it
    (a label inside a button), not counting the screen. Falls back to the object."""
    cur: Optional[P.ScreenObject] = o
    while cur is not None and cur.depth > 0:
        if cur.clickable:
            return cur
        cur = objs_by_index(objs, cur.parent) if cur.parent is not None else None
    return o


class Device:
    """One open connection. Keep it open: on some boards opening the port resets them."""

    def __init__(
        self,
        port: Optional[str] = None,
        baud: int = 115200,
        timeout: float = 5.0,
        on_log: Optional[Callable[[str], None]] = None,
        _serial: Optional[serial.Serial] = None,
    ) -> None:
        self.port = port or find_port()
        self.timeout = timeout
        self.on_log = on_log
        self._parser = P.PacketParser()
        self._pending: List[P.Packet] = []
        self._next_id = 1
        self.info: Optional[P.Info] = None
        self._last: Optional[Frame] = None  # last whole picture, for changed-rows-only requests
        self._last_id = 0
        if _serial is None and (self.port or "").strip().lower() == "demo":
            from .demo import DemoBoard

            _serial = DemoBoard()  # a pretend board in this process: tapsight demo
        if _serial is not None:
            self._ser = _serial
        else:
            s = serial.Serial()
            s.port = self.port
            s.baudrate = baud
            s.timeout = 0.02
            # ESP32 boards reset when RTS is on while DTR is off (that's how
            # esptool restarts them). Opening a port turns both on, so match
            # that, then turn RTS off before DTR: the reset combination never
            # appears. Some USB chips restart the board on open anyway, which
            # is why requests below retry while it boots.
            s.dtr = True
            s.rts = True
            s.open()
            try:
                s.rts = False
                s.dtr = False
            except OSError:  # no modem lines (pseudo-terminals, some adapters)
                pass
            self._ser = s
        self._opened = time.monotonic()

    # -- plumbing -------------------------------------------------------------

    def close(self) -> None:
        self._ser.close()

    def __enter__(self) -> "Device":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _id(self) -> int:
        i = self._next_id
        self._next_id = (self._next_id % 0xFFFF) + 1
        return i

    def _send(self, msg_type: int, payload: bytes = b"") -> None:
        self._ser.write(P.encode_packet(msg_type, payload))
        self._ser.flush()

    def _events(self, deadline: float) -> List[P.Event]:
        while True:
            n = self._ser.in_waiting
            data = self._ser.read(n if n else 1)
            if data:
                events = self._parser.feed(data)
                packets = []
                for e in events:
                    if isinstance(e, P.LogLine):
                        if self.on_log:
                            self.on_log(e.text)
                    else:
                        packets.append(e)
                if packets:
                    return packets
            if time.monotonic() > deadline:
                raise TapsightError(
                    "no answer from the device on %s; is tapsight built in (TAPSIGHT_ENABLE) and poll() called?" % self.port
                )

    def _wait(self, want: Callable[[P.Packet], bool], timeout: Optional[float] = None) -> P.Packet:
        # Packets that arrive together are queued; ones nobody waits for (late
        # answers to an earlier request) are dropped as they are passed over.
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            while self._pending:
                p = self._pending.pop(0)
                if want(p):
                    return p
            self._pending.extend(self._events(deadline))

    def drain_logs(self, seconds: float = 0.0) -> None:
        end = time.monotonic() + seconds
        while True:
            data = self._ser.read(self._ser.in_waiting or 1)
            if data:
                for e in self._parser.feed(data):
                    if isinstance(e, P.LogLine) and self.on_log:
                        self.on_log(e.text)
            if time.monotonic() >= end:
                return

    # -- requests -------------------------------------------------------------

    BOOT_GRACE = 5.0  # seconds after opening the port in which the board may still be starting

    def _booting(self) -> bool:
        return time.monotonic() - self._opened < self.BOOT_GRACE

    def _ready(self) -> None:
        """Right after the port opens, wait until the firmware answers."""
        if self.info is None and self._booting():
            self.hello()

    def hello(self) -> P.Info:
        # Ask again every second: a request sent while the board restarts is lost.
        deadline = time.monotonic() + self.timeout
        while True:
            self._send(P.HELLO, bytes([P.PROTOCOL_VERSION]))
            try:
                p = self._wait(lambda p: p.type == P.INFO, timeout=min(1.0, max(0.05, deadline - time.monotonic())))
                break
            except TapsightError:
                if time.monotonic() >= deadline:
                    raise
        self.info = P.Info.parse(p.payload)
        return self.info

    def ping(self, data: bytes = b"ping") -> float:
        t0 = time.monotonic()
        self._send(P.PING, data)
        self._wait(lambda p: p.type == P.PONG and p.payload == data)
        return (time.monotonic() - t0) * 1000

    def screenshot(self, raw: bool = False, changed_only: bool = True, region: Optional[Tuple[int, int, int, int]] = None) -> Frame:
        """Takes a screenshot. With changed_only, the device sends just the
        rows that changed since the last picture this connection received.
        region=(x, y, w, h) asks for only that part of the screen, which is
        quicker on big screens; the Frame's x and y say where it sits."""
        self._ready()
        if region is not None:
            x, y, w, h = (int(v) for v in region)
            if w <= 0 or h <= 0 or x < 0 or y < 0:
                raise TapsightError("region needs x, y >= 0 and a width and height above 0")
        while True:
            try:
                if region is not None:
                    return self._region(raw, x, y, w, h)
                return self._screenshot(raw, changed_only)
            except _NoFrameYet:
                if not self._booting():
                    raise TapsightError("screenshot failed: " + P.status_text(4))
                time.sleep(0.25)  # the app hasn't drawn its first frame yet

    def _region(self, raw: bool, x: int, y: int, w: int, h: int) -> Frame:
        if self.info is None:
            self.hello()
        frame = self._screenshot(raw, False, (x, y, w, h))
        if frame.x == 0 and frame.y == 0 and (frame.width, frame.height) == (self.info.width, self.info.height) and (w, h) != (frame.width, frame.height):
            # firmware older than 0.3 sends the whole screen: cut the part here
            return frame.crop(x, y, w, h)
        return frame

    def _screenshot(self, raw: bool, changed_only: bool, region: Optional[Tuple[int, int, int, int]] = None) -> Frame:
        rid = self._id()
        t0 = time.monotonic()
        flags = (P.SHOT_RAW if raw else 0) | (P.SHOT_CHANGED if changed_only and self._last else 0)
        if region is None:
            self._send(P.SHOT, struct.pack("<HBH", rid, flags, self._last_id))
        else:
            self._send(P.SHOT, struct.pack("<HBHHHHH", rid, flags, self._last_id, *region))
        last, self._last = self._last, None  # forgotten until this one arrives whole

        def mine(p: P.Packet) -> bool:
            return p.type in (P.SHOT_BEGIN, P.SHOT_ROWS, P.SHOT_END, P.ACK) and struct.unpack_from("<H", p.payload)[0] == rid

        first = self._wait(mine)
        if first.type == P.ACK:
            if first.payload[2] == 4:
                self._last = last
                raise _NoFrameYet()
            raise TapsightError("screenshot failed: " + P.status_text(first.payload[2]))
        if first.type != P.SHOT_BEGIN:
            raise TapsightError("screenshot: unexpected packet 0x%02x" % first.type)
        _, w, h, enc = struct.unpack_from("<HHHB", first.payload)
        delta = len(first.payload) > 7 and first.payload[7] == 1
        ox, oy = struct.unpack_from("<HH", first.payload, 8) if len(first.payload) >= 12 else (0, 0)
        part = (ox, oy) != (0, 0) or (self.info is not None and (w, h) != (self.info.width, self.info.height))
        if delta:
            if last is None or (last.width, last.height) != (w, h):
                raise TapsightError("device sent only changed rows, but there is no earlier picture to add them to")
            pixels = array("H", last.pixels)
        else:
            pixels = array("H", bytes(w * h * 2))
        seen = 0
        wire = 0
        while True:
            p = self._wait(mine)
            if p.type == P.SHOT_ROWS:
                wire += len(p.payload)
                for y, row in P.iter_rows(p.payload, w, enc):
                    if y >= h:
                        raise TapsightError("row %d is outside the %d-row screen" % (y, h))
                    pixels[y * w : (y + 1) * w] = row
                    seen += 1
            elif p.type == P.SHOT_END:
                _, cap_us, _total = struct.unpack_from("<HII", p.payload)
                status = p.payload[10] if len(p.payload) > 10 else 0
                sent = struct.unpack_from("<H", p.payload, 11)[0] if len(p.payload) >= 13 else h
                if status:
                    raise TapsightError("screenshot failed: " + P.status_text(status))
                break
        if seen != sent or (not delta and seen != h):
            raise TapsightError("screenshot incomplete: %d of %d rows arrived" % (seen, sent if delta else h))
        frame = Frame(w, h, pixels, cap_us / 1000.0, (time.monotonic() - t0) * 1000, wire, seen, ox, oy)
        if part:
            self._last = last  # a part of the screen leaves "changed rows only" as it was
        else:
            self._last, self._last_id = frame, rid
        return frame

    def wait_until_still(self, timeout: float = 5.0, settle: int = 2) -> Frame:
        """Takes screenshots until `settle` in a row are identical (animations
        done), and returns the last one. Raises if the screen keeps changing."""
        deadline = time.monotonic() + timeout
        last = self.screenshot()
        same = 1
        while same < settle:
            if time.monotonic() > deadline:
                raise TapsightError("the screen kept changing for %.1f s" % timeout)
            f = self.screenshot()
            same = same + 1 if f.same_as(last) else 1
            last = f
        return last

    # -- what's on screen ------------------------------------------------------

    def objects(self, visible_only: bool = True) -> List[P.ScreenObject]:
        """Lists the objects on screen (buttons, labels, switches...) with their
        text and position, in depth-first order. Needs firmware that registers
        an object walker: tapsight_lvgl_add_touch() does it for LVGL apps."""
        self._ready()
        rid = self._id()
        self._send(P.UI, struct.pack("<H", rid))
        out: List[P.ScreenObject] = []

        def mine(p: P.Packet) -> bool:
            return p.type in (P.UI_ITEMS, P.ACK) and struct.unpack_from("<H", p.payload)[0] == rid

        while True:
            p = self._wait(mine)
            if p.type == P.UI_ITEMS:
                out.extend(P.parse_ui_items(p.payload))
                continue
            if p.payload[2] == 2:
                raise TapsightError(
                    "this firmware can't list what's on screen; LVGL apps get it from tapsight_lvgl_add_touch() "
                    "(tapsight 0.3 or newer), other apps can call Tapsight.setUiWalker()"
                )
            if p.payload[2]:
                raise TapsightError("listing objects failed: " + P.status_text(p.payload[2]))
            break
        P.link_objects(out)
        if visible_only:
            out = [o for o in out if not o.hidden]
        return out

    def find(self, text: str, kind: Optional[str] = None, objects: Optional[List[P.ScreenObject]] = None) -> List[P.ScreenObject]:
        """Objects whose text matches, best first: exact text, then the same text
        in any case, then text that contains it. Clickable ones come first
        within each group."""
        objs = self.objects() if objects is None else objects
        return find_objects(objs, text, kind)

    def tap_text(self, text: str, kind: Optional[str] = None, nth: int = 0, duration_ms: int = 0) -> P.ScreenObject:
        """Taps the object that shows `text` (a button's label, a checkbox's
        text...). Taps the middle of the nearest clickable object holding it.
        Returns the object it tapped."""
        objs = self.objects(visible_only=False)
        shown = [o for o in objs if not o.hidden]
        hits = find_objects(shown, text, kind)
        if not hits:
            names = sorted({o.text for o in shown if o.text})
            raise TapsightError(
                "nothing on screen shows %r%s" % (text, "; texts on screen: " + ", ".join(repr(n) for n in names[:20]) if names else "")
            )
        if nth >= len(hits):
            raise TapsightError("only %d object(s) show %r" % (len(hits), text))
        hit = hits[nth]
        target = clickable_holder(objs, hit)
        if target.disabled:
            raise TapsightError("%r is disabled" % text)
        # Tap the middle of the text itself: the UI library passes the tap to
        # whatever clickable object holds it.
        cx, cy = hit.center
        if self.info and self.info.width and self.info.height:
            cx = min(max(cx, 0), self.info.width - 1)
            cy = min(max(cy, 0), self.info.height - 1)
        self.tap(cx, cy, duration_ms)
        return target

    # -- typing --------------------------------------------------------------------

    KEYS = {
        "enter": "\n", "backspace": "\b", "tab": "\t", "shift+tab": "\x0b", "esc": "\x1b", "delete": "\x7f",
        "up": "\x11", "down": "\x12", "right": "\x13", "left": "\x14", "home": "\x02", "end": "\x03",
    }

    def type_text(self, text: str) -> None:
        """Types text into whatever has focus on the device (tap a text field
        first). Control characters act as keys: "\\n" is Enter, "\\b" Backspace,
        "\\t" moves to the next field; see Device.KEYS and press_key()."""
        self._ready()
        data = text.encode("utf-8")
        # split into packets of at most 60 bytes, never inside a character
        start = 0
        while start < len(data):
            end = min(start + P.TEXT_CHUNK, len(data))
            while end < len(data) and (data[end] & 0xC0) == 0x80:
                end -= 1
            self._type_chunk(data[start:end])
            start = end

    def press_key(self, name: str, times: int = 1) -> None:
        """Presses a key by name: enter, backspace, tab, shift+tab, esc, delete,
        up, down, left, right, home or end."""
        k = self.KEYS.get(name.lower())
        if k is None:
            raise TapsightError("unknown key %r; known: %s" % (name, ", ".join(sorted(self.KEYS))))
        self.type_text(k * times)

    def _type_chunk(self, data: bytes) -> None:
        rid = self._id()
        self._send(P.TEXT, struct.pack("<H", rid) + data)
        p = self._wait(lambda p: p.type == P.ACK and struct.unpack_from("<H", p.payload)[0] == rid, self.timeout + 2.5)
        status = p.payload[2]
        if status == 2:
            raise TapsightError(
                "this firmware can't take typed text; LVGL apps get it from tapsight_lvgl_add_touch() "
                "(tapsight 0.3 or newer), other apps call Tapsight.enableText() and read Tapsight.key()"
            )
        if status:
            raise TapsightError("typing failed: " + P.status_text(status))

    def press_button(self, index: int, duration_ms: int = 0) -> None:
        """Presses one of the board's physical buttons, if the firmware exposes it."""
        self._ready()
        rid = self._id()
        self._send(P.BUTTON, struct.pack("<HBH", rid, index, duration_ms))
        wait = self.timeout + duration_ms / 1000.0 + 2.5
        p = self._wait(lambda p: p.type == P.ACK and struct.unpack_from("<H", p.payload)[0] == rid, wait)
        if p.payload[2]:
            raise TapsightError("button press failed: " + P.status_text(p.payload[2]))

    def _touch(self, kind: int, x1: int, y1: int, x2: int = 0, y2: int = 0, duration_ms: int = 0) -> None:
        self._ready()
        rid = self._id()
        self._send(P.TOUCH, P.touch_payload(rid, kind, x1, y1, x2, y2, duration_ms))
        wait = self.timeout + duration_ms / 1000.0 + 2.5
        p = self._wait(lambda p: p.type == P.ACK and struct.unpack_from("<H", p.payload)[0] == rid, wait)
        if p.payload[2]:
            raise TapsightError("touch failed: " + P.status_text(p.payload[2]))

    def tap(self, x: int, y: int, duration_ms: int = 0) -> None:
        self._touch(P.TAP, x, y, duration_ms=duration_ms)

    def long_press(self, x: int, y: int, duration_ms: int = 0) -> None:
        self._touch(P.LONG_PRESS, x, y, duration_ms=duration_ms)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 0) -> None:
        self._touch(P.SWIPE, x1, y1, x2, y2, duration_ms)
