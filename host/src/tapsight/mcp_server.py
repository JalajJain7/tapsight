"""MCP server: gives a coding agent the screen.

Tools: device_info, screenshot (whole screen or a part), screen_objects, tap,
tap_text, type_text, long_press, swipe, press_button, wait_until_still,
save_golden, compare, run_flow, device_log and disconnect (before flashing).

    claude mcp add tapsight -- uvx --from "tapsight[mcp]" tapsight mcp

The serial port stays open for the whole session, because opening it can
restart some boards.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Optional

try:  # MCP Python SDK 2.x
    from mcp.server.mcpserver import Image
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:  # 1.x
        from mcp.server.fastmcp import FastMCP, Image
    except ImportError as e:  # pragma: no cover
        raise SystemExit("the MCP server needs the mcp package: pip install 'tapsight[mcp]'") from e

from .device import Device, TapsightError


def build_server(
    port: Optional[str],
    baud: int = 115200,
    timeout: float = 5.0,
    device: Optional[Device] = None,
    goldens: Optional[str] = None,
) -> FastMCP:
    server = FastMCP("tapsight")
    lock = threading.Lock()
    state = {"dev": device}
    log: deque = deque(maxlen=400)  # the firmware's own log lines, newest last
    started = time.monotonic()

    def keep(line: str) -> None:
        log.append("%7.1f s  %s" % (time.monotonic() - started, line))

    if device is not None and device.on_log is None:
        device.on_log = keep

    def dev() -> Device:
        if state["dev"] is None:
            state["dev"] = Device(port, baud=baud, timeout=timeout, on_log=keep)
        return state["dev"]

    def run(fn):
        with lock:
            try:
                return fn(dev())
            except TapsightError:
                raise
            except Exception as e:  # serial errors: reconnect next time
                if state["dev"] is not None:
                    try:
                        state["dev"].close()
                    except Exception:
                        pass
                state["dev"] = None
                raise TapsightError("lost the device: %s" % e) from e

    @server.tool()
    def device_info() -> str:
        """Screen size, board, firmware version, free memory and what the device supports."""

        def f(d: Device) -> str:
            i = d.hello()
            caps = [n for n, ok in (("screenshot", i.can_shoot), ("touch", i.can_touch), ("screen_objects and tap_text", i.can_list), ("type_text", i.can_type)) if ok]
            return (
                f"board: {i.board or '-'}\nfirmware: {i.firmware or '-'}\nscreen: {i.width} x {i.height} pixels\n"
                f"supports: {', '.join(caps) or 'nothing'}\nfree heap: {i.free_heap} bytes, PSRAM: {i.free_psram} bytes\n"
                f"physical buttons: {i.buttons}\n"
                + (f"frame rate: {i.fps:.1f} fps\n" if i.fps else "")
                + "coordinates: x from the left edge, y from the top, in screen pixels"
            )

        return run(f)

    @server.tool()
    def screenshot(x: int = 0, y: int = 0, width: int = 0, height: int = 0) -> Image:
        """Takes a picture of the real device screen (what the firmware drew) and returns it as PNG.
        Give width and height (and x, y for the top-left corner) to get only that part of the
        screen, which is quicker on big screens and enough to check one widget."""
        if width > 0 and height > 0:
            return run(lambda d: Image(data=d.screenshot(region=(x, y, width, height)).png(), format="png"))
        return run(lambda d: Image(data=d.screenshot().png(), format="png"))

    @server.tool()
    def tap(x: int, y: int) -> str:
        """Taps the screen at (x, y) in screen pixels. Take a screenshot afterwards to see the result."""
        run(lambda d: d.tap(x, y))
        return f"tapped ({x}, {y})"

    @server.tool()
    def screen_objects() -> str:
        """Lists what is on screen (buttons, labels, checkboxes, sliders...) with each
        one's text, position and state, as an indented tree. Cheaper than a screenshot
        when you only need to know what's there. Needs an LVGL app (or firmware that
        registers an object walker)."""
        from .cli import format_tree

        objs = run(lambda d: d.objects())
        return "\n".join(format_tree(objs)) or "nothing on screen"

    @server.tool()
    def tap_text(text: str, kind: str = "") -> str:
        """Taps the object that shows this text, e.g. a button labelled "Settings".
        Exact text wins, then the same text in any case, then text that contains it.
        kind narrows it to one kind of object, e.g. "button" or "checkbox"."""
        o = run(lambda d: d.tap_text(text, kind=kind or None))
        x, y = o.center
        return f"tapped {o.kind} {o.text!r} at ({x}, {y})"

    @server.tool()
    def type_text(text: str, enter: bool = False) -> str:
        """Types text into the field that has focus on the device: tap the text field first
        (tap or tap_text). Set enter to press Enter afterwards. Inside text, "\\b" is Backspace
        and "\\t" moves to the next field."""
        run(lambda d: d.type_text(text + ("\n" if enter else "")))
        return f"typed {len(text)} character(s)" + (" and pressed Enter" if enter else "")

    @server.tool()
    def run_flow(flow: str) -> str:
        """Runs a UI flow: YAML steps such as "- tap: Settings", "- type: hello", "- key: enter",
        "- see: Saved", "- expect: home" (compare with a reference picture), "- wait: still".
        Pass the YAML itself or the path of a .yaml file. Stops at the first failing step and
        reports each step's result."""
        import os

        from .flow import FlowError, format_step, load_flow, parse_flow
        from .flow import run_flow as run_steps

        try:
            if flow.strip().endswith((".yaml", ".yml")) and "\n" not in flow.strip() and os.path.exists(flow.strip()):
                steps, name = load_flow(flow.strip()), os.path.splitext(os.path.basename(flow.strip()))[0]
            else:
                steps, name = parse_flow(flow), "flow"
        except (OSError, FlowError) as e:
            return "can't read the flow: %s" % e
        r = run(lambda d: run_steps(d, steps, name, goldens))
        lines = [format_step(s) for s in r.steps]
        if not r.ok and len(r.steps) < len(steps):
            lines.append("  stopped: %d later step(s) not run" % (len(steps) - len(r.steps)))
        lines.append("passed" if r.ok else "failed")
        return "\n".join(lines)

    @server.tool()
    def long_press(x: int, y: int, ms: int = 800) -> str:
        """Presses and holds at (x, y) for ms milliseconds."""
        run(lambda d: d.long_press(x, y, ms))
        return f"long-pressed ({x}, {y}) for {ms} ms"

    @server.tool()
    def swipe(x1: int, y1: int, x2: int, y2: int, ms: int = 250) -> str:
        """Drags a finger from (x1, y1) to (x2, y2) over ms milliseconds."""
        run(lambda d: d.swipe(x1, y1, x2, y2, ms))
        return f"swiped ({x1}, {y1}) to ({x2}, {y2})"

    @server.tool()
    def device_log(lines: int = 50) -> str:
        """The firmware's own recent log lines (Serial prints, ESP_LOG output,
        crash reports and boot messages), newest last, with seconds since the
        server started. Useful after flashing, or when the screen looks wrong."""

        def f(d: Device) -> str:
            d.drain_logs(0.3)
            got = list(log)[-max(1, min(lines, 400)) :]
            return "\n".join(got) if got else "no log lines from the firmware yet"

        return run(f)

    @server.tool()
    def disconnect() -> str:
        """Closes the serial port. Call this before flashing the board (pio run -t
        upload, idf.py flash), because the flasher needs the port to itself. The
        next tapsight tool call opens it again, finding the port by itself."""
        with lock:
            if state["dev"] is not None:
                try:
                    state["dev"].close()
                except Exception:
                    pass
                state["dev"] = None
        return "port closed; flash now, then call screenshot or device_info to reconnect"

    @server.tool()
    def press_button(index: int = 0, ms: int = 0) -> str:
        """Presses one of the board's physical buttons (device_info says how many)."""
        run(lambda d: d.press_button(index, ms))
        return f"pressed button {index}"

    @server.tool()
    def wait_until_still(timeout_s: float = 5.0) -> Image:
        """Waits until the screen stops changing (animations done) and returns that screenshot."""
        return run(lambda d: Image(data=d.wait_until_still(timeout=timeout_s).png(), format="png"))

    @server.tool()
    def save_golden(name: str) -> str:
        """Saves the current screen as the reference picture `name` (tests/screens/<name>.png)."""
        path = run(lambda d: d.wait_until_still().save_golden(name, goldens))
        return f"saved {path}"

    @server.tool()
    def compare(name: str, tolerance: int = 0, max_diff_percent: float = 0.0) -> list:
        """Compares the current screen with the reference picture `name`. Returns
        a summary and, when they differ, a diff image (differences in magenta)."""

        def f(d: Device):
            frame = d.wait_until_still()
            try:
                r = frame.compare(name, tolerance, max_diff_percent / 100.0, (), goldens)
            except FileNotFoundError:
                return [f"no reference picture named {name!r} yet; save one with save_golden"]
            out = [("MATCH: " if r.match else "MISMATCH: ") + r.summary()]
            if not r.match and r.diff_png:
                out.append(Image(data=r.diff_png, format="png"))
            return out

        return run(f)

    return server


def run(port: Optional[str], baud: int = 115200, timeout: float = 5.0, goldens: Optional[str] = None) -> None:
    build_server(port, baud, timeout, goldens=goldens).run()
