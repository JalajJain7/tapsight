"""MCP server: gives a coding agent screenshot, tap, long_press and swipe tools.

    claude mcp add tapsight -- uvx "tapsight[mcp]" mcp --port /dev/cu.usbmodem101

The serial port stays open for the whole session, because opening it can
restart some boards.
"""

from __future__ import annotations

import threading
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


def build_server(port: Optional[str], baud: int = 115200, timeout: float = 5.0, device: Optional[Device] = None) -> FastMCP:
    server = FastMCP("tapsight")
    lock = threading.Lock()
    state = {"dev": device}

    def dev() -> Device:
        if state["dev"] is None:
            state["dev"] = Device(port, baud=baud, timeout=timeout)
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
            caps = [n for n, ok in (("screenshot", i.can_shoot), ("touch", i.can_touch)) if ok]
            return (
                f"board: {i.board or '-'}\nfirmware: {i.firmware or '-'}\nscreen: {i.width} x {i.height} pixels\n"
                f"supports: {', '.join(caps) or 'nothing'}\nfree heap: {i.free_heap} bytes, PSRAM: {i.free_psram} bytes\n"
                "coordinates: x from the left edge, y from the top, in screen pixels"
            )

        return run(f)

    @server.tool()
    def screenshot() -> Image:
        """Takes a picture of the real device screen (what the firmware drew) and returns it as PNG."""
        return run(lambda d: Image(data=d.screenshot().png(), format="png"))

    @server.tool()
    def tap(x: int, y: int) -> str:
        """Taps the screen at (x, y) in screen pixels. Take a screenshot afterwards to see the result."""
        run(lambda d: d.tap(x, y))
        return f"tapped ({x}, {y})"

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

    return server


def run(port: Optional[str], baud: int = 115200, timeout: float = 5.0) -> None:
    build_server(port, baud, timeout).run()
