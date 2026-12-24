"""The pretend board behind --port demo."""

import asyncio
import json
import threading
import time
import urllib.request

import pytest

from tapsight import Device, TapsightError
from tapsight.flow import parse_flow, run_flow


def test_info_and_pictures():
    with Device("demo") as d:
        i = d.hello()
        assert (i.width, i.height, i.board) == (240, 280, "tapsight demo")
        assert i.can_shoot and i.can_touch and i.can_list and i.can_type and i.buttons == 1
        f = d.screenshot()
        assert (f.width, f.height) == (240, 280)
        again = d.screenshot()
        assert again.rows_sent == 0 and again.same_as(f)  # nothing changed, nothing sent
        raw = d.screenshot(raw=True, changed_only=False)
        assert raw.same_as(f)
        part = d.screenshot(region=(20, 96, 100, 52))
        assert (part.width, part.height, part.x, part.y) == (100, 52, 20, 96)
        assert list(part.pixels) == list(f.crop(20, 96, 100, 52).pixels)
        assert d.ping() < 1000


def test_the_app():
    logs = []
    with Device("demo", on_log=logs.append) as d:
        assert [o.text for o in d.find("Taps:")] == ["Taps: 0"]
        d.tap_text("Tap me")
        d.long_press(*d.find("Tap me")[0].center)
        assert d.find("Taps:")[0].text == "Taps: 11"
        home = d.screenshot()

        d.tap_text("Settings")
        with pytest.raises(TapsightError, match="tap the text field first"):
            d.type_text("x")
        field = d.find("", kind="textarea")[0]
        d.tap(*field.center)
        assert d.find("", kind="textarea")[0].focused
        d.type_text("cafe-wifi!")
        d.press_key("backspace")
        d.press_key("enter")
        assert d.find("cafe", kind="textarea")[0].text == "cafe-wifi"
        d.tap_text("Dark mode")
        assert [o for o in d.objects() if o.kind == "switch"][0].checked
        d.tap_text("Save")
        assert d.find("Saved")
        d.swipe(30, 140, 200, 140)
        assert d.find("Wi-Fi: cafe-wifi")
        dark_home = d.screenshot()
        assert not dark_home.same_as(home)
        d.press_button(0)
        assert d.find("Taps:")[0].text == "Taps: 0"
        d.drain_logs(0.05)
    text = "\n".join(logs)
    assert "[demo] tapped Settings" in text and "saved Wi-Fi name 'cafe-wifi'" in text and "button 0" in text


def test_flow_and_goldens(tmp_path):
    flow = parse_flow(
        """
- tap: Settings
- tap: [120, 90]
- type: demo-net
  enter: true
- tap: Save
- see: Saved
- gone: Saved
  timeout: 4
- tap: Back
- see: "Wi-Fi: demo-net"
- expect: home
"""
    )
    with Device("demo") as d:
        r = run_flow(d, flow, "demo", str(tmp_path), save_goldens=True)
        assert r.ok, [s.message for s in r.steps]
    with Device("demo") as d:
        r = run_flow(d, flow, "demo", str(tmp_path))  # a fresh board draws the same screens
        assert r.ok, [s.message for s in r.steps]


def test_cli(tmp_path, capsys):
    from tapsight.cli import main
    from tapsight.png import decode_png_rgb

    out = tmp_path / "s.png"
    assert main(["shot", "--port", "demo", str(out)]) == 0
    assert decode_png_rgb(out.read_bytes())[:2] == (240, 280)
    assert main(["tree", "--port", "demo"]) == 0
    assert "button 'Settings'" in capsys.readouterr().out
    assert main(["tap-text", "--port", "demo", "Settings"]) == 0
    assert main(["info", "--port", "demo"]) == 0
    assert "tapsight demo" in capsys.readouterr().out


def test_demo_command_serves_the_view(monkeypatch, capsys):
    from tapsight import cli, view

    started = threading.Event()
    servers = []
    real = view.make_server

    def make_server(device, host="127.0.0.1", port=8722):
        srv = real(device, host, 0)
        servers.append(srv)
        started.set()
        return srv

    monkeypatch.setattr(view, "make_server", make_server)
    t = threading.Thread(target=lambda: cli.main(["demo", "--no-browser"]), daemon=True)
    t.start()
    assert started.wait(5)
    time.sleep(0.2)
    port = servers[0].server_address[1]
    png = urllib.request.urlopen("http://127.0.0.1:%d/shot.png" % port, timeout=5).read()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    servers[0].shutdown()
    t.join(5)
    assert "--port demo" in capsys.readouterr().out


def test_mcp_on_the_demo():
    mcp_server = pytest.importorskip("tapsight.mcp_server")

    async def go():
        server = mcp_server.build_server("demo")
        await server.call_tool("tap_text", {"text": "Tap me"})
        tree = str(await server.call_tool("screen_objects", {}))
        assert "Taps: 1" in tree  # one board for the whole session
        await server.call_tool("tap_text", {"text": "Tap me"})
        assert "Taps: 2" in str(await server.call_tool("screen_objects", {}))

    asyncio.run(go())
