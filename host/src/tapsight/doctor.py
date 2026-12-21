"""tapsight doctor: finds the usual reasons tapsight can't reach a board,
and says what to change."""

from __future__ import annotations

import sys
from typing import Callable, List, Optional

import serial
from serial.tools import list_ports

from . import protocol as P
from .device import KNOWN_VIDS, Device, TapsightError, candidate_ports


class _Report:
    def __init__(self, out: Callable[[str], None]) -> None:
        self.out = out
        self.problems = 0

    def ok(self, text: str) -> None:
        self.out("  ok    " + text)

    def bad(self, text: str, fix: str = "") -> None:
        self.problems += 1
        self.out("  FIX   " + text)
        for line in fix.splitlines():
            self.out("        " + line)

    def note(self, text: str) -> None:
        self.out("  note  " + text)


def _pick_port(r: _Report, port: Optional[str]) -> Optional[str]:
    if port:
        r.ok("using %s" % port)
        return port
    found = candidate_ports()
    if len(found) == 1:
        r.ok("board found on %s" % found[0])
        return found[0]
    if len(found) > 1:
        r.bad(
            "several boards found: %s" % ", ".join(found),
            "Pick one with --port, or set TAPSIGHT_PORT.",
        )
        return None
    others = ["%s (%s)" % (p.device, p.description) for p in list_ports.comports()]
    r.bad(
        "no ESP32 board found on USB",
        "Use a cable that carries data (many charge-only cables don't).\n"
        "Boards with a CP210x or CH34x chip may need its driver on Windows and older macOS.\n"
        "Known USB chips: %s.\n" % ", ".join(sorted(KNOWN_VIDS.values()))
        + ("Other serial ports seen: %s; pass one with --port if it's your board." % ", ".join(others) if others else "No serial ports at all are visible."),
    )
    return None


def _open(r: _Report, port: str, baud: int, logs: List[str]) -> Optional[Device]:
    try:
        return Device(port, baud=baud, timeout=6.0, on_log=logs.append)
    except (serial.SerialException, OSError) as e:
        text = str(e)
        if "busy" in text.lower() or "access is denied" in text.lower() or "exclusively" in text.lower():
            r.bad(
                "another program has %s open" % port,
                "Close the serial monitor, tapsight view, or the Claude Code session whose\n"
                "tapsight MCP server holds it (ask it to call the disconnect tool).",
            )
        elif "permission" in text.lower():
            r.bad(
                "no permission to open %s" % port,
                "On Linux, add yourself to the dialout group (sudo usermod -aG dialout $USER), then log in again.",
            )
        else:
            r.bad("could not open %s: %s" % (port, text))
        return None


def _explain_silence(r: _Report, logs: List[str]) -> None:
    text = "\n".join(logs)
    crashes = sum(text.count(k) for k in ("Guru Meditation", "abort() was called", "Backtrace:"))
    boots = text.count("rst:")
    if crashes or boots > 1:
        r.bad(
            "the firmware keeps crashing or restarting (%d restarts, %d crash reports seen)" % (boots, crashes),
            "Read the log with: tapsight info --logs\n"
            "A common cause: Tapsight.begin() before Serial.begin(), or too little memory for useShadowBuffer().",
        )
    elif "[tapsight]" in text:
        r.bad(
            "tapsight started on the board but isn't answering",
            "Call Tapsight.poll() often, from loop() (or your UI task with ESP-IDF).\n"
            "Make sure nothing else reads this serial port in the firmware.",
        )
    elif logs:
        r.bad(
            "the board is running and printing, but tapsight isn't in the firmware",
            "Turn it on: build_flags = -D TAPSIGHT_ENABLE (PlatformIO), #define TAPSIGHT_ENABLE above\n"
            "#include <tapsight.h> (Arduino IDE), or CONFIG_TAPSIGHT_ENABLE=y (ESP-IDF).\n"
            "Then call Tapsight.begin() on the serial port this cable is connected to.",
        )
        r.note("last line from the board: %s" % logs[-1][:100])
    else:
        r.bad(
            "the board sent nothing at all in 6 seconds",
            "ESP32-S3 / C3 boards on their own USB port: build with ARDUINO_USB_CDC_ON_BOOT=1.\n"
            "Check that Tapsight.begin() uses the same Serial as this cable, and the baud rate\n"
            "matches (--baud; tapsight's default is 115200).\n"
            "Press the board's RST button, or unplug it and plug it back in.",
        )


def diagnose(port: Optional[str] = None, baud: int = 115200, out: Callable[[str], None] = print) -> int:
    """Runs the checks and prints what it finds. Returns the number of problems."""
    r = _Report(out)
    out("tapsight doctor")
    p = _pick_port(r, port)
    if not p:
        return r.problems
    logs: List[str] = []
    d = _open(r, p, baud, logs)
    if d is None:
        return r.problems
    with d:
        try:
            info = d.hello()
        except TapsightError:
            d.drain_logs(0.5)
            _explain_silence(r, logs)
            return r.problems
        r.ok("tapsight answers: %s, firmware %s" % (info.board or "board not named", info.firmware or "not named"))
        if info.protocol != P.PROTOCOL_VERSION:
            r.bad(
                "the board speaks protocol %d and this tapsight speaks %d" % (info.protocol, P.PROTOCOL_VERSION),
                "Update the library in the firmware, or this program (pip install -U tapsight).",
            )
        r.ok("screen %d x %d" % (info.width, info.height))
        ms = d.ping()
        (r.ok if ms < 50 else r.note)("round trip %.1f ms" % ms)
        if not info.can_shoot:
            r.bad(
                "the board has no picture to send",
                "Call Tapsight.useShadowBuffer() after begin(), or give Tapsight.setRowReader() a function\n"
                "that reads rows from your frame buffer (tapsight_pixels.h has ones for other formats).",
            )
        else:
            try:
                f = d.screenshot()
                r.ok("screenshot works: %.0f ms, %d bytes over the wire" % (f.total_ms, f.wire_bytes))
                if all(px == f.pixels[0] for px in f.pixels):
                    r.note("the screenshot is one flat colour; if the panel shows more, check what you pass to Tapsight.area()")
            except TapsightError as e:
                fix = (
                    "Nothing has been copied yet: call Tapsight.area() from your display's flush callback\n"
                    "(tapsight_lvgl_flush() for LVGL), before any byte swap."
                    if info.areas == 0
                    else ""
                )
                r.bad(str(e), fix)
        if info.can_touch:
            r.ok("taps are on")
        else:
            r.note("taps are off; turn them on with Tapsight.enableTouch() or tapsight_lvgl_add_touch()")
        if info.buttons:
            r.ok("%d physical button(s) can be pressed from the laptop" % info.buttons)
    out("")
    out("no problems found" if not r.problems else "%d thing(s) to fix" % r.problems)
    return r.problems


if __name__ == "__main__":  # pragma: no cover
    sys.exit(1 if diagnose(sys.argv[1] if len(sys.argv) > 1 else None) else 0)
