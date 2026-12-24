"""Command line: tapsight shot out.png, tapsight tap 120 200, ..."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .device import Device, TapsightError, candidate_ports


def _device(args: argparse.Namespace) -> Device:
    log = (lambda line: print("device: " + line, file=sys.stderr)) if args.logs else None
    return Device(args.port or os.environ.get("TAPSIGHT_PORT"), baud=args.baud, timeout=args.timeout, on_log=log)


def cmd_doctor(args: argparse.Namespace) -> int:
    from .demo import is_demo
    from .doctor import diagnose

    if is_demo(args.port or os.environ.get("TAPSIGHT_PORT")):
        print("ok   the demo board runs inside tapsight: there is no cable or firmware to check")
        return 0
    return 1 if diagnose(args.port or os.environ.get("TAPSIGHT_PORT"), baud=args.baud) else 0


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
        print("can do:    %s" % (", ".join(n for n, ok in (("screenshot", i.can_shoot), ("touch", i.can_touch), ("buttons", i.buttons > 0), ("list objects", i.can_list), ("typing", i.can_type)) if ok) or "nothing yet"))
        print("buttons:   %d" % i.buttons)
        if i.fps:
            print("frames:    %.1f per second" % i.fps)
        if i.areas >= 0:
            print("drawn:     %d areas copied so far" % i.areas)
        print("free heap: %d bytes, PSRAM %d bytes" % (i.free_heap, i.free_psram))
        print("round trip %.1f ms" % d.ping())
    return 0


def cmd_shot(args: argparse.Namespace) -> int:
    with _device(args) as d:
        f = d.screenshot(raw=args.raw, region=args.region)
        f.save_png(args.out)
        print(
            "%s: %d x %d, %.0f ms (device %.0f ms), %d bytes over the wire"
            % (args.out, f.width, f.height, f.total_ms, f.capture_ms, f.wire_bytes)
        )
    return 0


def _region(text: str):
    try:
        parts = [int(v) for v in text.replace(" ", "").split(",")]
    except ValueError:
        parts = []
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("give the region as x,y,width,height, e.g. 0,0,120,60")
    return tuple(parts)


def cmd_type(args: argparse.Namespace) -> int:
    with _device(args) as d:
        if args.text:
            d.type_text(args.text)
        for k in args.key or []:
            d.press_key(k)
        if args.enter:
            d.press_key("enter")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .flow import FlowError, FlowResult, flow_files, format_step, load_flow, run_flow

    try:
        files = flow_files(args.flows)
    except FlowError as e:
        print("tapsight: %s" % e, file=sys.stderr)
        return 2
    results = []
    with _device(args) as d:
        for path in files:
            name = os.path.splitext(os.path.basename(path))[0]
            print(path)
            try:
                steps = load_flow(path)
            except (OSError, FlowError) as e:
                print("  FAIL can't read it: %s" % e)
                results.append(FlowResult(name, [], str(e)))
                continue
            r = run_flow(
                d, steps, name, args.goldens, args.diffs, args.save_goldens, on_step=lambda s: print(format_step(s), flush=True)
            )
            if not r.ok and len(r.steps) < len(steps):
                print("  stopped: %d later step(s) not run" % (len(steps) - len(r.steps)))
            results.append(r)
    passed = sum(1 for r in results if r.ok)
    print("%d of %d flow(s) passed" % (passed, len(results)))
    return 0 if passed == len(results) else 1


def cmd_tap(args: argparse.Namespace) -> int:
    with _device(args) as d:
        d.tap(args.x, args.y, args.ms)
    return 0


def format_tree(objs) -> List[str]:
    lines = []
    for o in objs:
        marks = [n for n in ("checked", "disabled", "focused", "hidden") if getattr(o, n)]
        text = (" %r" % o.text) if o.text else ""
        lines.append(
            "%s%s%s  at %d,%d size %dx%d%s"
            % ("  " * o.depth, o.kind, text, o.x, o.y, o.w, o.h, (" [" + ", ".join(marks) + "]") if marks else "")
        )
    return lines


def cmd_tree(args: argparse.Namespace) -> int:
    with _device(args) as d:
        objs = d.objects(visible_only=not args.all)
    if args.json:
        import json

        print(json.dumps([o.to_dict() for o in objs], indent=1, ensure_ascii=False))
    else:
        for line in format_tree(objs):
            print(line)
    return 0


def cmd_tap_text(args: argparse.Namespace) -> int:
    with _device(args) as d:
        o = d.tap_text(args.text, kind=args.kind, nth=args.nth, duration_ms=args.ms)
        print("tapped %s %r at %d,%d" % (o.kind, o.text, *o.center))
    return 0


def cmd_long_press(args: argparse.Namespace) -> int:
    with _device(args) as d:
        d.long_press(args.x, args.y, args.ms)
    return 0


def cmd_swipe(args: argparse.Namespace) -> int:
    with _device(args) as d:
        d.swipe(args.x1, args.y1, args.x2, args.y2, args.ms)
    return 0


def cmd_button(args: argparse.Namespace) -> int:
    with _device(args) as d:
        d.press_button(args.index, args.ms)
    return 0


def cmd_wait(args: argparse.Namespace) -> int:
    with _device(args) as d:
        f = d.wait_until_still(timeout=args.wait)
        if args.out:
            f.save_png(args.out)
        print("screen is still" + (", saved %s" % args.out if args.out else ""))
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    from .record import record_apng, record_ffmpeg

    out = Path(args.out)
    ffmpeg = None
    if out.suffix.lower() in (".gif", ".mp4"):
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            out = out.with_suffix(".png")
            if out.exists():
                raise TapsightError("FFmpeg not found; fallback file already exists: %s" % out)
            print("FFmpeg not found; saving animated PNG as %s instead" % out, file=sys.stderr)

    with _device(args) as d:
        print("recording %s for %.0f s; use the board as usual" % (out, args.seconds), file=sys.stderr)
        if ffmpeg is not None:
            n, size = record_ffmpeg(d, out, args.seconds, args.fps, ffmpeg)
        else:
            n, size = record_apng(d, str(out), args.seconds, args.fps)
    hint = "" if ffmpeg is not None else " (an animated PNG: browsers and GitHub play it)"
    print("%s: %d pictures, %d KB%s" % (out, n, (size + 1023) // 1024, hint))
    return 0


def cmd_golden(args: argparse.Namespace) -> int:
    with _device(args) as d:
        print("saved", d.wait_until_still().save_golden(args.name, args.goldens))
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    with _device(args) as d:
        r = d.wait_until_still().compare(args.name, args.tolerance, args.max_diff / 100.0, (), args.goldens)
    print(r.summary())
    if not r.match and args.diff and r.diff_png:
        with open(args.diff, "wb") as f:
            f.write(r.diff_png)
        print("diff picture:", args.diff)
    return 0 if r.match else 1


DEMO_HELP = """tapsight demo: a pretend board running inside tapsight, so you can try it without hardware.

Click its screen in the browser tab to tap. Any command works on it with --port demo:
  tapsight shot screen.png --port demo
  tapsight tree --port demo
  tapsight run flows/ --port demo
Give a coding agent the same board:
  claude mcp add tapsight-demo -- uvx --from "tapsight[mcp]" tapsight mcp --port demo
Each command starts its own fresh demo board; the MCP server keeps one for the whole session.
"""


def cmd_demo(args: argparse.Namespace) -> int:
    from .view import serve

    print(DEMO_HELP)
    args.port = "demo"
    d = _device(args)
    try:
        serve(d, port=args.http_port, open_browser=not args.no_browser)
    finally:
        d.close()
    return 0


def cmd_view(args: argparse.Namespace) -> int:
    from .view import serve

    d = _device(args)
    try:
        serve(d, port=args.http_port, open_browser=not args.no_browser)
    finally:
        d.close()
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import run

    run(args.port or os.environ.get("TAPSIGHT_PORT"), baud=args.baud, timeout=args.timeout, goldens=args.goldens)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tapsight", description="See and tap a real device screen over USB serial.")
    ap.add_argument("--version", action="version", version="tapsight " + __version__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--port", "-p", help="serial port (default: $TAPSIGHT_PORT, or the only ESP32 port found); 'demo' for a pretend board")
    common.add_argument("--baud", type=int, default=115200, help="ignored by native USB ports (default 115200)")
    common.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for an answer")
    common.add_argument("--logs", action="store_true", help="print the firmware's own log lines to stderr")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ports", help="list serial ports that look like ESP32 boards").set_defaults(fn=cmd_ports)
    sub.add_parser("doctor", parents=[common], help="find out why tapsight can't reach the board, and what to change").set_defaults(fn=cmd_doctor)
    sub.add_parser("info", parents=[common], help="show the device's screen size and what it supports").set_defaults(fn=cmd_info)

    s = sub.add_parser("shot", parents=[common], help="save a screenshot as PNG")
    s.add_argument("out", help="PNG file to write")
    s.add_argument("--raw", action="store_true", help="ask for uncompressed pixels (for debugging)")
    s.add_argument("--region", type=_region, metavar="X,Y,W,H", help="only this part of the screen")
    s.set_defaults(fn=cmd_shot)

    t = sub.add_parser("tap", parents=[common], help="tap a point")
    t.add_argument("x", type=int)
    t.add_argument("y", type=int)
    t.add_argument("--ms", type=int, default=0, help="how long the finger stays down (default 80)")
    t.set_defaults(fn=cmd_tap)

    tt = sub.add_parser("tap-text", parents=[common], help="tap the button (or other object) that shows this text")
    tt.add_argument("text")
    tt.add_argument("--kind", help="only objects of this kind, e.g. button or checkbox")
    tt.add_argument("--nth", type=int, default=0, help="which match when several show the text (0 = best)")
    tt.add_argument("--ms", type=int, default=0, help="how long the finger stays down (default 80)")
    tt.set_defaults(fn=cmd_tap_text)

    ty = sub.add_parser("type", parents=[common], help="type text into the focused field (tap it first)")
    ty.add_argument("text", nargs="?", default="")
    ty.add_argument("--key", action="append", help="then press a key: enter, backspace, tab, left, right, ... (repeatable)")
    ty.add_argument("--enter", action="store_true", help="press Enter at the end")
    ty.set_defaults(fn=cmd_type)

    tr = sub.add_parser("tree", parents=[common], help="list the objects on screen with their text and position")
    tr.add_argument("--json", action="store_true", help="print JSON")
    tr.add_argument("--all", action="store_true", help="include hidden objects")
    tr.set_defaults(fn=cmd_tree)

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

    b = sub.add_parser("button", parents=[common], help="press a physical button")
    b.add_argument("index", type=int, nargs="?", default=0)
    b.add_argument("--ms", type=int, default=0, help="how long it stays down (default 120)")
    b.set_defaults(fn=cmd_button)

    w = sub.add_parser("wait", parents=[common], help="wait until the screen stops changing")
    w.add_argument("out", nargs="?", help="also save that screen as PNG")
    w.add_argument("--wait", type=float, default=5.0, help="give up after this many seconds")
    w.set_defaults(fn=cmd_wait)

    goldens = argparse.ArgumentParser(add_help=False)
    goldens.add_argument("--goldens", help="folder of reference pictures (default: $TAPSIGHT_GOLDENS or tests/screens)")

    r = sub.add_parser("record", parents=[common], help="record the screen as an animated PNG, GIF, or MP4")
    r.add_argument("out", help="file to write (.png, .gif, or .mp4)")
    r.add_argument("--seconds", "-s", type=float, default=10.0, help="how long to record (default 10)")
    r.add_argument("--fps", type=float, default=10.0, help="most pictures a second (default 10)")
    r.set_defaults(fn=cmd_record)

    fl = sub.add_parser("run", parents=[common, goldens], help="run UI flows from YAML files (exit 1 if any step fails)")
    fl.add_argument("flows", nargs="+", help="flow files, folders of them, or globs like 'flows/*.yaml'")
    fl.add_argument("--diffs", default="tapsight-diffs", help="where diff pictures of failed checks go (default tapsight-diffs)")
    fl.add_argument("--save-goldens", action="store_true", help="save each 'expect' screen as its reference picture instead of comparing")
    fl.set_defaults(fn=cmd_run)

    g = sub.add_parser("golden", parents=[common, goldens], help="save the screen as a reference picture")
    g.add_argument("name")
    g.set_defaults(fn=cmd_golden)

    c = sub.add_parser("compare", parents=[common, goldens], help="compare the screen with a reference picture (exit 1 if it differs)")
    c.add_argument("name")
    c.add_argument("--tolerance", type=int, default=0, help="allowed difference per colour channel, 0-255")
    c.add_argument("--max-diff", type=float, default=0.0, help="percent of pixels allowed to differ")
    c.add_argument("--diff", help="write the diff picture here when it differs")
    c.set_defaults(fn=cmd_compare)

    v = sub.add_parser("view", parents=[common], help="mirror the screen in your browser; click to tap")
    v.add_argument("--http-port", type=int, default=8722)
    v.add_argument("--no-browser", action="store_true")
    v.set_defaults(fn=cmd_view)

    dm = sub.add_parser("demo", parents=[common], help="try tapsight without a board: a pretend board in your browser")
    dm.add_argument("--http-port", type=int, default=8722)
    dm.add_argument("--no-browser", action="store_true")
    dm.set_defaults(fn=cmd_demo)

    m = sub.add_parser("mcp", parents=[common, goldens], help="run as an MCP server for coding agents (needs tapsight[mcp])")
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
