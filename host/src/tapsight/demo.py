"""A pretend board that runs inside tapsight, for trying it without hardware.

    tapsight demo                       # the demo screen in your browser: click to tap
    tapsight shot screen.png --port demo
    claude mcp add tapsight-demo -- uvx --from "tapsight[mcp]" tapsight mcp --port demo

`--port demo` (or `Device("demo")`) starts a fresh pretend board in the same
process. It speaks the real wire protocol (docs/PROTOCOL.md), so every
command, the MCP tools, picture tests and flows work against it the same way
they work against a board. Its app has two screens:

- Home: a tap counter, "Tap me" and "Settings" buttons.
- Settings: a "Wi-Fi name" text field, a "Dark mode" switch, "Save" and
  "Back" buttons. Swiping right also goes back.

Physical button 0 resets the counter and goes home. The board prints log
lines such as "[demo] tapped Settings", like a real firmware would.
"""

from __future__ import annotations

import struct
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from . import protocol as P

W, H = 240, 280

# ---- a small pixel font: 3 x 5, drawn in capitals -----------------------------

_GLYPHS = {
    "A": "010101111101101", "B": "110101110101110", "C": "011100100100011", "D": "110101101101110",
    "E": "111100110100111", "F": "111100110100100", "G": "011100101101011", "H": "101101111101101",
    "I": "111010010010111", "J": "001001001101010", "K": "101101110101101", "L": "100100100100111",
    "M": "101111111101101", "N": "110101101101101", "O": "010101101101010", "P": "110101110100100",
    "Q": "010101101111011", "R": "110101110101101", "S": "011100010001110", "T": "111010010010010",
    "U": "101101101101111", "V": "101101101101010", "W": "101101111111101", "X": "101101010101101",
    "Y": "101101010010010", "Z": "111001010100111",
    "0": "111101101101111", "1": "010110010010111", "2": "110001010100111", "3": "110001010001110",
    "4": "101101111001001", "5": "111100110001110", "6": "011100111101111", "7": "111001010010010",
    "8": "111101111101111", "9": "111101111001110",
    " ": "000000000000000", ".": "000000000000010", ",": "000000000010100", ":": "000010000010000",
    "-": "000000111000000", "_": "000000000000111", "!": "010010010000010", "?": "110001010000010",
    "'": "010010000000000", '"': "101101000000000", "/": "001001010100100", "+": "000010111010000",
    "=": "000111000111000", "(": "010100100100010", ")": "010001001001010", "#": "101111101111101",
    "@": "010101111100011", "%": "101001010100101", "*": "000101010101000", "&": "010101010101011",
    "<": "001010100010001", ">": "100010001010100", "[": "110100100100110", "]": "011001001001011",
}
_UNKNOWN = "111101101101111"


def rgb(r: int, g: int, b: int) -> int:
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


THEMES = {
    False: {"bg": rgb(244, 245, 248), "bar": rgb(30, 41, 59), "bar_ink": rgb(255, 255, 255), "ink": rgb(30, 41, 59),
            "muted": rgb(100, 116, 139), "btn": rgb(37, 99, 235), "btn_ink": rgb(255, 255, 255),
            "btn2": rgb(226, 232, 240), "btn2_ink": rgb(30, 41, 59), "field": rgb(255, 255, 255),
            "line": rgb(148, 163, 184), "focus": rgb(37, 99, 235), "ok": rgb(22, 163, 74)},
    True: {"bg": rgb(15, 23, 42), "bar": rgb(2, 6, 23), "bar_ink": rgb(226, 232, 240), "ink": rgb(226, 232, 240),
           "muted": rgb(148, 163, 184), "btn": rgb(59, 130, 246), "btn_ink": rgb(255, 255, 255),
           "btn2": rgb(51, 65, 85), "btn2_ink": rgb(226, 232, 240), "field": rgb(30, 41, 59),
           "line": rgb(71, 85, 105), "focus": rgb(96, 165, 250), "ok": rgb(74, 222, 128)},
}


class Canvas:
    def __init__(self, w: int, h: int) -> None:
        self.w, self.h = w, h
        self.px = [0] * (w * h)

    def fill(self, x: int, y: int, w: int, h: int, c: int) -> None:
        x1, y1, x2, y2 = max(0, x), max(0, y), min(self.w, x + w), min(self.h, y + h)
        if x2 <= x1:
            return
        row = [c] * (x2 - x1)
        for yy in range(y1, y2):
            self.px[yy * self.w + x1 : yy * self.w + x2] = row

    def frame(self, x: int, y: int, w: int, h: int, c: int, t: int = 2) -> None:
        self.fill(x, y, w, t, c)
        self.fill(x, y + h - t, w, t, c)
        self.fill(x, y, t, h, c)
        self.fill(x + w - t, y, t, h, c)

    def text(self, x: int, y: int, s: str, c: int, scale: int = 3) -> None:
        for i, ch in enumerate(s.upper()):
            g = _GLYPHS.get(ch, _UNKNOWN)
            for r in range(5):
                for k in range(3):
                    if g[r * 3 + k] == "1":
                        self.fill(x + i * 4 * scale + k * scale, y + r * scale, scale, scale, c)

    @staticmethod
    def text_width(s: str, scale: int = 3) -> int:
        return max(0, len(s) * 4 * scale - scale)


# ---- the app ------------------------------------------------------------------------


class Widget:
    def __init__(self, kind: str, text: str, x: int, y: int, w: int, h: int, depth: int = 1, **kw) -> None:
        self.kind, self.text, self.x, self.y, self.w, self.h, self.depth = kind, text, x, y, w, h, depth
        self.clickable = kw.get("clickable", kind in ("button", "switch", "textarea"))
        self.checked = kw.get("checked", False)
        self.focused = kw.get("focused", False)
        self.disabled = kw.get("disabled", False)
        self.name = kw.get("name", text)

    def hit(self, x: int, y: int) -> bool:
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h

    def flags(self) -> int:
        return (
            (P.UI_CHECKED if self.checked else 0)
            | (P.UI_DISABLED if self.disabled else 0)
            | (P.UI_CLICKABLE if self.clickable else 0)
            | (P.UI_FOCUSED if self.focused else 0)
        )


def _button(text: str, x: int, y: int, w: int, h: int) -> List[Widget]:
    """A button and the label inside it, the way LVGL builds one."""
    scale = 3 if h > 50 else 2
    tw = Canvas.text_width(text, scale)
    return [Widget("button", text, x, y, w, h), Widget("label", text, x + (w - tw) // 2, y + (h - 5 * scale) // 2, tw, 5 * scale, 2)]


class DemoApp:
    def __init__(self, log: Callable[[str], None]) -> None:
        self.log = log
        self.screen = "home"
        self.taps = 0
        self.wifi = ""
        self.saved_wifi = ""
        self.field_focus = False
        self.dark = False
        self.saved_until = 0.0
        self.dirty = True

    # what's on screen, parents first
    def widgets(self) -> List[Widget]:
        out = [Widget("screen", "", 0, 0, W, H, 0, clickable=True)]
        if self.screen == "home":
            out += [
                Widget("label", "tapsight demo", 0, 0, W, 40),
                Widget("label", "Taps: %d" % self.taps, 20, 58, 200, 24),
                *_button("Tap me", 20, 96, 200, 52),
                *_button("Settings", 20, 162, 200, 52),
            ]
            if self.saved_wifi:
                out.append(Widget("label", "Wi-Fi: " + self.saved_wifi, 20, 232, 200, 16))
        else:
            out += [
                Widget("label", "Settings", 0, 0, W, 40),
                Widget("label", "Wi-Fi name", 20, 52, 200, 16),
                Widget("textarea", self.wifi, 20, 72, 200, 38, focused=self.field_focus),
                Widget("label", "Dark mode", 20, 130, 120, 16, clickable=True),  # tapping the words flips the switch too
                Widget("switch", "", 168, 124, 52, 28, checked=self.dark, name="Dark mode"),
                *_button("Save", 20, 172, 96, 48),
                *_button("Back", 124, 172, 96, 48),
            ]
            if time.monotonic() < self.saved_until:
                out.append(Widget("label", "Saved", 20, 236, 200, 16))
        return out

    def draw(self, c: Canvas) -> None:
        t = THEMES[self.dark]
        c.fill(0, 0, W, H, t["bg"])
        c.fill(0, 0, W, 40, t["bar"])
        title = "tapsight demo" if self.screen == "home" else "Settings"
        c.text((W - Canvas.text_width(title, 2)) // 2, 15, title, t["bar_ink"], 2)
        for w in self.widgets():
            if w.kind == "button":
                primary = w.text in ("Tap me", "Save")
                c.fill(w.x, w.y, w.w, w.h, t["btn"] if primary else t["btn2"])
                ink = t["btn_ink"] if primary else t["btn2_ink"]
                scale = 3 if w.h > 50 else 2
                c.text(w.x + (w.w - Canvas.text_width(w.text, scale)) // 2, w.y + (w.h - 5 * scale) // 2, w.text, ink, scale)
            elif w.kind == "label" and w.depth == 1 and w.y >= 40:
                big = w.text.startswith("Taps")
                c.text(w.x, w.y, w.text, t["ok"] if w.text == "Saved" else (t["ink"] if big else t["muted"]), 3 if big else 2)
            elif w.kind == "textarea":
                c.fill(w.x, w.y, w.w, w.h, t["field"])
                c.frame(w.x, w.y, w.w, w.h, t["focus"] if w.focused else t["line"])
                shown = w.text[-21:]
                c.text(w.x + 8, w.y + 14, shown, t["ink"], 2)
                if w.focused:
                    c.fill(w.x + 8 + Canvas.text_width(shown, 2) + 3, w.y + 10, 2, 18, t["focus"])
            elif w.kind == "switch":
                c.fill(w.x, w.y, w.w, w.h, t["btn"] if w.checked else t["line"])
                knob = w.x + w.w - 24 if w.checked else w.x + 4
                c.fill(knob, w.y + 4, 20, w.h - 8, rgb(255, 255, 255))

    # input
    def _clickable_at(self, x: int, y: int) -> Optional[Widget]:
        for w in reversed(self.widgets()):
            if w.clickable and w.depth > 0 and w.hit(x, y):
                return w
        return None

    def tap(self, x: int, y: int) -> None:
        w = self._clickable_at(x, y)
        self.field_focus = bool(w and w.kind == "textarea")
        if w is None:
            self.dirty = True
            return
        self.log("tapped %s" % (w.name or w.kind))
        if self.screen == "home":
            if w.text == "Tap me":
                self.taps += 1
            elif w.text == "Settings":
                self.screen = "settings"
                self.wifi = self.saved_wifi
        else:
            if w.kind == "switch" or w.text == "Dark mode":
                self.dark = not self.dark
                self.log("dark mode %s" % ("on" if self.dark else "off"))
            elif w.text == "Save":
                self.saved_wifi = self.wifi
                self.saved_until = time.monotonic() + 2.0
                self.log("saved Wi-Fi name %r" % self.wifi)
            elif w.text == "Back":
                self.screen = "home"
        self.dirty = True

    def long_press(self, x: int, y: int) -> None:
        w = self._clickable_at(x, y)
        if w is not None and w.text == "Tap me":
            self.taps += 10  # a long press counts ten
            self.log("long-pressed Tap me")
            self.dirty = True

    def swipe(self, x1: int, y1: int, x2: int, y2: int) -> None:
        if self.screen == "settings" and x2 - x1 > 60:
            self.screen = "home"
            self.field_focus = False
            self.log("swiped back")
            self.dirty = True

    def button(self, index: int) -> None:
        if index == 0:
            self.taps = 0
            self.screen = "home"
            self.field_focus = False
            self.log("button 0: counter reset")
            self.dirty = True

    def key(self, c: int) -> None:
        if c == 8:
            self.wifi = self.wifi[:-1]
        elif c in (10, 9, 27):  # Enter, Tab and Esc leave the field
            self.field_focus = False
        elif c >= 32 and c != 127 and len(self.wifi) < 32:
            self.wifi += chr(c)
        self.dirty = True

    def tick(self, now: float) -> None:
        if self.saved_until and now >= self.saved_until:
            self.saved_until = 0.0
            self.dirty = True


# ---- the board: the device side of the wire protocol --------------------------------

TAP_MS, LONG_MS, SWIPE_MS, BUTTON_MS = 80, 800, 250, 120


class DemoBoard:
    """Stands in for a pyserial port: Device writes requests and reads answers."""

    timeout = 0.02

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._out = bytearray()
        self._in = bytearray()
        self._closed = False
        self.app = DemoApp(self._log)
        self.canvas = Canvas(W, H)
        self._hashes: Optional[List[int]] = None
        self._last_shot = -1
        self._jobs: List[Tuple[float, Callable[[], None]]] = []  # (when, what), touches and buttons in play
        self._touching = False
        self._frames = 0
        self._log("tapsight demo board ready: %dx%d, tapsight protocol %d" % (W, H, P.PROTOCOL_VERSION))

    # serial-port surface used by Device
    @property
    def in_waiting(self) -> int:
        self._tick()
        with self._lock:
            return len(self._out)

    def read(self, n: int = 1) -> bytes:
        end = time.monotonic() + self.timeout
        while True:
            self._tick()
            with self._lock:
                if self._out:
                    data = bytes(self._out[:n])
                    del self._out[:n]
                    return data
            if self._closed or time.monotonic() >= end:
                return b""
            time.sleep(0.002)

    def write(self, data: bytes) -> int:
        with self._lock:
            self._in += data
        self._parse()
        return len(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self._closed = True

    # plumbing
    def _log(self, text: str) -> None:
        with self._lock:
            self._out += ("[demo] %s\r\n" % text).encode()

    def _send(self, msg_type: int, payload: bytes = b"") -> None:
        with self._lock:
            self._out += P.encode_packet(msg_type, payload)

    def _ack(self, rid: int, status: int) -> None:
        self._send(P.ACK, struct.pack("<HB", rid, status))

    def _parse(self) -> None:
        with self._lock:
            buf = self._in
        while True:
            i = buf.find(P.SYNC)
            if i < 0:
                del buf[: max(0, len(buf) - 1)]
                return
            del buf[:i]
            if len(buf) < 5:
                return
            length = struct.unpack_from("<H", buf, 3)[0]
            if length > 64:
                del buf[:1]
                continue
            if len(buf) < 7 + length:
                return
            body = bytes(buf[2 : 5 + length])
            (crc,) = struct.unpack_from("<H", buf, 5 + length)
            del buf[: 7 + length]
            if P.crc16(body) == crc:
                self._handle(body[0], body[3:])

    def _tick(self) -> None:
        now = time.monotonic()
        due = [j for j in self._jobs if j[0] <= now]
        if due:
            self._jobs = [j for j in self._jobs if j[0] > now]
            for _, fn in due:
                fn()
        self.app.tick(now)

    def _render(self) -> List[int]:
        if self.app.dirty:
            self.app.draw(self.canvas)
            self.app.dirty = False
            self._frames += 1
        return self.canvas.px

    # requests
    def _handle(self, t: int, p: bytes) -> None:
        if t == P.HELLO:
            caps = P.CAP_SHOT | P.CAP_TOUCH | P.CAP_BUTTONS | P.CAP_UI | P.CAP_TEXT
            fw, board = b"demo-" + _version().encode(), b"tapsight demo"
            payload = struct.pack("<BHHBBII", P.PROTOCOL_VERSION, W, H, 1, caps, 0, 0)
            payload += bytes([len(fw)]) + fw + bytes([len(board)]) + board
            payload += struct.pack("<BHI", 1, 200, self._frames)
            self._send(P.INFO, payload)
        elif t == P.PING:
            self._send(P.PONG, p)
        elif t == P.SHOT and len(p) >= 3:
            rid, flags = struct.unpack_from("<HB", p)
            base = struct.unpack_from("<H", p, 3)[0] if len(p) >= 5 else -1
            rect = struct.unpack_from("<HHHH", p, 5) if len(p) >= 13 else None
            self._shot(rid, flags, base, rect)
        elif t == P.TOUCH and len(p) >= 13:
            rid, kind, x1, y1, x2, y2, ms = struct.unpack_from("<HBhhhhH", p)
            if self._touching:
                return self._ack(rid, 1)
            x1, x2 = (min(max(v, 0), W - 1) for v in (x1, x2))
            y1, y2 = (min(max(v, 0), H - 1) for v in (y1, y2))
            ms = ms or {P.TAP: TAP_MS, P.LONG_PRESS: LONG_MS, P.SWIPE: SWIPE_MS}.get(kind, TAP_MS)
            if kind not in (P.TAP, P.LONG_PRESS, P.SWIPE):
                return self._ack(rid, 3)
            self._touching = True

            def done() -> None:
                if kind == P.TAP:
                    self.app.tap(x1, y1)
                elif kind == P.LONG_PRESS:
                    self.app.long_press(x1, y1)
                else:
                    self.app.swipe(x1, y1, x2, y2)
                self._touching = False
                self._ack(rid, 0)

            self._jobs.append((time.monotonic() + ms / 1000.0, done))
        elif t == P.BUTTON and len(p) >= 5:
            rid, index, ms = struct.unpack_from("<HBH", p)
            if index != 0:
                return self._ack(rid, 3)

            def pressed() -> None:
                self.app.button(0)
                self._ack(rid, 0)

            self._jobs.append((time.monotonic() + (ms or BUTTON_MS) / 1000.0 + 0.03, pressed))
        elif t == P.UI and len(p) >= 2:
            self._ui(struct.unpack_from("<H", p)[0])
        elif t == P.TEXT and len(p) >= 2:
            rid = struct.unpack_from("<H", p)[0]
            try:
                text = p[2:].decode("utf-8")
            except UnicodeDecodeError:
                return self._ack(rid, 3)
            if text and not self.app.field_focus:
                return self._ack(rid, 6)
            for ch in text:
                self.app.key(ord(ch))
            self._ack(rid, 0)
        elif len(p) >= 2 and t in (P.SHOT, P.TOUCH, P.BUTTON):
            self._ack(struct.unpack_from("<H", p)[0], 3)

    def _shot(self, rid: int, flags: int, base: int, rect: Optional[Tuple[int, int, int, int]]) -> None:
        px = self._render()
        part = rect is not None and rect[2] > 0 and rect[3] > 0
        x0, y0, pw, ph = 0, 0, W, H
        if part:
            x1, y1 = min(rect[0], W), min(rect[1], H)
            x2, y2 = min(rect[0] + rect[2], W), min(rect[1] + rect[3], H)
            if x2 <= x1 or y2 <= y1:
                return self._ack(rid, 3)
            x0, y0, pw, ph = x1, y1, x2 - x1, y2 - y1
        raw = bool(flags & P.SHOT_RAW)
        delta = (not part) and bool(flags & P.SHOT_CHANGED) and self._hashes is not None and base == self._last_shot
        enc = P.RAW565 if raw else P.RLE565
        self._send(P.SHOT_BEGIN, struct.pack("<HHHBBHH", rid, pw, ph, enc, 1 if delta else 0, x0, y0))
        hashes = list(self._hashes) if self._hashes else [None] * H
        chunk, first, rows, sent, total = bytearray(), 0, 0, 0, 0

        def flush() -> None:
            nonlocal chunk, rows, total
            if rows:
                self._send(P.SHOT_ROWS, struct.pack("<HHH", rid, first, rows) + bytes(chunk))
                total += len(chunk)
            chunk, rows = bytearray(), 0

        for y in range(y0, y0 + ph):
            row = px[y * W + x0 : y * W + x0 + pw]
            if not part:
                h = hash(tuple(row))
                same = hashes[y] == h
                hashes[y] = h
                if delta and same:
                    flush()
                    continue
            data = struct.pack("<%dH" % pw, *row) if raw else P.rle_encode_row(row)
            if len(chunk) + len(data) + 6 > P.MAX_PAYLOAD:
                flush()
            if not rows:
                first = y - y0
            chunk += data
            rows += 1
            sent += 1
        flush()
        if not part:
            self._hashes, self._last_shot = hashes, rid
        self._send(P.SHOT_END, struct.pack("<HIIBH", rid, 1000, total, 0, sent))

    def _ui(self, rid: int) -> None:
        items = []
        for w in self.app.widgets():
            kind, text = w.kind.encode(), w.text.encode("utf-8")[:96]
            items.append(struct.pack("<BBhhHH", w.depth, w.flags(), w.x, w.y, w.w, w.h) + bytes([len(kind)]) + kind + bytes([len(text)]) + text)
        for i in range(0, len(items), 60):
            group = items[i : i + 60]
            self._send(P.UI_ITEMS, struct.pack("<HB", rid, len(group)) + b"".join(group))
        self._ack(rid, 0)


def _version() -> str:
    from . import __version__

    return __version__


def is_demo(port: Optional[str]) -> bool:
    return (port or "").strip().lower() == "demo"
