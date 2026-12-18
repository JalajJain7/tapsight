"""Command line: tapsight shot out.png, tapsight tap 120 200, ..."""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional

from . import __version__
from .device import Device, TapsightError, candidate_ports


def _device(args: argparse.Namespace) -> Device:
    log = (lambda line: print("device: " + line, file=sys.stderr)) if args.logs else None
    return Device(args.port or os.environ.get("TAPSIGHT_PORT"), baud=args.baud, timeout=args.timeout, on_log=log)


def cmd_ports(args: argparse.Namespace) -> int:
    ports = candidate_ports()
    for p in ports:
        print(p)
    if not ports:
        print("no ESP32 serial ports found", file=sys.stderr)
        return 1
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    with _device(args) as d:
        i = d.hello()
        print("port:      %s" % d.port)
        print("board:     %s" % (i.board or "-"))
        print("firmware:  %s" % (i.firmware or "-"))
        print("screen:    %d x %d, RGB565" % (i.width, i.height))
        print("can do:    %s" % (", ".join(n for n, ok in (("screenshot", i.can_shoot), ("touch", i.can_touch)) if ok) or "nothing yet"))
        print("free heap: %d bytes, PSRAM %d bytes" % (i.free_heap, i.free_psram))
        print("round trip %.1f ms" % d.ping())
    return 0


def cmd_shot(args: argparse.Namespace) -> int:
    with _device(args) as d:
        f = d.screenshot(raw=args.raw)
        f.save_png(args.out)
        print(
            "%s: %d x %d, %.0f ms (device %.0f ms), %d bytes over the wire"
            % (args.out, f.width, f.height, f.total_ms, f.capture_ms, f.wire_bytes)
        )
    return 0


def cmd_tap(args: argparse.Namespace) -> int:
    with _device(args) as d:
        d.tap(args.x, args.y, args.ms)
    return 0


def cmd_long_press(args: argparse.Namespace) -> int:
    with _device(args) as d:
        d.long_press(args.x, args.y, args.ms)
    return 0


def cmd_swipe(args: argparse.Namespace) -> int:
    with _device(args) as d:
        d.swipe(args.x1, args.y1, args.x2, args.y2, args.ms)
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import run

    run(args.port or os.environ.get("TAPSIGHT_PORT"), baud=args.baud, timeout=args.timeout)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tapsight", description="See and tap a real device screen over USB serial.")
    ap.add_argument("--version", action="version", version="tapsight " + __version__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--port", "-p", help="serial port (default: $TAPSIGHT_PORT, or the only ESP32 port found)")
    common.add_argument("--baud", type=int, default=115200, help="ignored by native USB ports (default 115200)")
    common.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for an answer")
    common.add_argument("--logs", action="store_true", help="print the firmware's own log lines to stderr")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ports", help="list serial ports that look like ESP32 boards").set_defaults(fn=cmd_ports)
    sub.add_parser("info", parents=[common], help="show the device's screen size and what it supports").set_defaults(fn=cmd_info)

    s = sub.add_parser("shot", parents=[common], help="save a screenshot as PNG")
    s.add_argument("out", help="PNG file to write")
    s.add_argument("--raw", action="store_true", help="ask for uncompressed pixels (for debugging)")
    s.set_defaults(fn=cmd_shot)

    t = sub.add_parser("tap", parents=[common], help="tap a point")
    t.add_argument("x", type=int)
    t.add_argument("y", type=int)
    t.add_argument("--ms", type=int, default=0, help="how long the finger stays down (default 80)")
    t.set_defaults(fn=cmd_tap)

    lp = sub.add_parser("long-press", parents=[common], help="press and hold a point")
    lp.add_argument("x", type=int)
    lp.add_argument("y", type=int)
    lp.add_argument("--ms", type=int, default=0, help="hold time (default 800)")
    lp.set_defaults(fn=cmd_long_press)

    sw = sub.add_parser("swipe", parents=[common], help="swipe from one point to another")
    for n in ("x1", "y1", "x2", "y2"):
        sw.add_argument(n, type=int)
    sw.add_argument("--ms", type=int, default=0, help="swipe time (default 250)")
    sw.set_defaults(fn=cmd_swipe)

    m = sub.add_parser("mcp", parents=[common], help="run as an MCP server for coding agents (needs tapsight[mcp])")
    m.set_defaults(fn=cmd_mcp)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except TapsightError as e:
        print("tapsight: %s" % e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
