"""End to end: the Python host against the real device core running on a pty."""

import asyncio
import time

import pytest

from tapsight import Device, TapsightError
from tapsight.png import decode_png_rgb, rgb565_to_rgb

W, H = 240, 280
RED, GREEN, BLUE, WHITE, BLACK, YELLOW = 0xF800, 0x07E0, 0x001F, 0xFFFF, 0x0000, 0xFFE0


def expected(taps=0, swipes=0, long_pressed=False):
    """The simulator's screen, from the formula in test/native/sim.cpp."""
    out = []
    for y in range(H):
        for x in range(W):
            c = ((x & 31) << 11) | ((y & 63) << 5) | ((x + y) & 31)
            if y < 20:
                c = WHITE if swipes & 1 else BLACK
            if 60 <= x <= 179 and 100 <= y <= 159:
                c = (RED, GREEN, BLUE)[taps % 3]
            if y >= 260 and long_pressed:
                c = YELLOW
            out.append(c)
    return out


def test_info(sim_port):
    logs = []
    with Device(sim_port, on_log=logs.append) as d:
        i = d.hello()
        assert (i.width, i.height, i.board, i.firmware) == (W, H, "simulator", "sim-1")
        assert i.can_shoot and i.can_touch
        assert d.ping() < 1000
        d.drain_logs(0.6)
    assert any(line.startswith("[app] tick") for line in logs)


@pytest.mark.parametrize("raw", [False, True])
def test_screenshot_is_pixel_exact(sim_port, raw):
    with Device(sim_port) as d:
        f = d.screenshot(raw=raw)
        assert (f.width, f.height) == (W, H)
        assert list(f.pixels) == expected()
        w, h, rgb = decode_png_rgb(f.png())
        assert (w, h) == (W, H)
        assert tuple(rgb[(120 * W + 100) * 3 : (120 * W + 100) * 3 + 3]) == rgb565_to_rgb(RED)


def test_touch_changes_the_screen(sim_port):
    with Device(sim_port) as d:
        d.tap(100, 120)
        assert list(d.screenshot().pixels) == expected(taps=1)
        d.tap(10, 220)  # outside the button: nothing
        d.tap(170, 150)
        assert list(d.screenshot().pixels) == expected(taps=2)
        d.swipe(200, 140, 20, 140)
        assert list(d.screenshot().pixels) == expected(taps=2, swipes=1)
        d.long_press(100, 200)
        assert list(d.screenshot().pixels) == expected(taps=2, swipes=1, long_pressed=True)


def test_many_shots_on_one_connection(sim_port):
    with Device(sim_port) as d:
        for _ in range(5):
            assert d.screenshot().pixel(100, 120) == RED


def test_no_device_times_out(sim_binary, tmp_path):
    import os
    import pty

    master, slave = pty.openpty()
    try:
        with Device(os.ttyname(slave), timeout=0.3) as d:
            with pytest.raises(TapsightError, match="no answer"):
                d.hello()
    finally:
        os.close(master)
        os.close(slave)


def test_mcp_tools(sim_port):
    mcp_server = pytest.importorskip("tapsight.mcp_server")

    async def go():
        server = mcp_server.build_server(sim_port)
        names = {t.name for t in await server.list_tools()}
        assert {"device_info", "screenshot", "tap", "long_press", "swipe"} <= names
        info = await server.call_tool("device_info", {})
        assert "240 x 280" in str(info)
        await server.call_tool("tap", {"x": 100, "y": 120})
        shot = await server.call_tool("screenshot", {})
        blocks = getattr(shot, "content", None) or (shot[0] if isinstance(shot, tuple) else shot)
        img = [b for b in blocks if getattr(b, "type", "") == "image"][0]
        assert (getattr(img, "mime_type", None) or getattr(img, "mimeType", None)) == "image/png"
        import base64

        w, h, rgb = decode_png_rgb(base64.b64decode(img.data))
        assert (w, h) == (W, H)
        assert tuple(rgb[(120 * W + 100) * 3 : (120 * W + 100) * 3 + 3]) == rgb565_to_rgb(GREEN)

        assert {"screen_objects", "tap_text"} <= names
        tree = str(await server.call_tool("screen_objects", {}))
        assert "Tap me" in tree and "Taps: 1" in tree
        part = await server.call_tool("screenshot", {"x": 60, "y": 100, "width": 20, "height": 10})
        pblocks = getattr(part, "content", None) or (part[0] if isinstance(part, tuple) else part)
        pimg = [b for b in pblocks if getattr(b, "type", "") == "image"][0]
        assert decode_png_rgb(base64.b64decode(pimg.data))[:2] == (20, 10)
        await server.call_tool("tap", {"x": 100, "y": 215})
        assert "typed 2" in str(await server.call_tool("type_text", {"text": "ok"}))
        assert "textarea 'ok'" in str(await server.call_tool("screen_objects", {}))
        done = str(await server.call_tool("tap_text", {"text": "Tap me"}))
        assert "tapped button" in done
        assert "Taps: 2" in str(await server.call_tool("screen_objects", {}))

    asyncio.run(go())


def test_button_and_info_extras(sim_port):
    with Device(sim_port) as d:
        i = d.hello()
        assert i.buttons == 1
        d.tap(100, 120)
        assert d.screenshot().pixel(100, 120) == GREEN
        d.press_button(0)
        assert d.wait_until_still().pixel(100, 120) == RED
        with pytest.raises(TapsightError, match="bad request"):
            d.press_button(3)
        time.sleep(1.2)
        assert d.hello().fps > 0


def test_goldens(sim_port, tmp_path):
    with Device(sim_port) as d:
        d.wait_until_still().save_golden("home", str(tmp_path))
        assert d.screenshot().compare("home", directory=str(tmp_path)).match
        d.tap(100, 120)
        r = d.wait_until_still().compare("home", directory=str(tmp_path))
        assert not r.match
        assert r.box == (60, 100, 120, 60)
        assert r.diff_pixels == 120 * 60
        assert d.screenshot().compare("home", ignore=[(60, 100, 120, 60)], directory=str(tmp_path)).match


def test_cli(sim_port, tmp_path, capsys):
    from tapsight.cli import main

    out = tmp_path / "s.png"
    assert main(["shot", str(out), "--port", sim_port]) == 0
    assert decode_png_rgb(out.read_bytes())[:2] == (W, H)
    g = str(tmp_path / "g")
    assert main(["golden", "start", "--port", sim_port, "--goldens", g]) == 0
    assert main(["compare", "start", "--port", sim_port, "--goldens", g]) == 0
    assert main(["tap", "100", "120", "--port", sim_port]) == 0
    diff = tmp_path / "d.png"
    assert main(["compare", "start", "--port", sim_port, "--goldens", g, "--diff", str(diff)]) == 1
    assert diff.exists()
    assert main(["button", "--port", sim_port]) == 0
    assert main(["info", "--port", sim_port]) == 0
    assert "simulator" in capsys.readouterr().out


def test_view_server(sim_port):
    import json
    import threading
    import urllib.request

    from tapsight.view import make_server

    with Device(sim_port) as d:
        srv = make_server(d, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        try:
            assert json.load(urllib.request.urlopen(base + "/info"))["width"] == W
            png = urllib.request.urlopen(base + "/shot.png").read()
            assert decode_png_rgb(png)[:2] == (W, H)
            req = urllib.request.Request(base + "/tap?x=100&y=120", method="POST")
            assert urllib.request.urlopen(req).read() == b"tap done"
            assert d.screenshot().pixel(100, 120) == GREEN
            # Another site's page can't drive it
            req = urllib.request.Request(base + "/tap?x=1&y=1", method="POST", headers={"Origin": "http://evil.example"})
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req)
            assert e.value.code == 403
            req = urllib.request.Request(base + "/info", headers={"Host": "evil.example"})
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req)
            assert e.value.code == 421
        finally:
            srv.shutdown()
            srv.server_close()


def test_mcp_golden_tools(sim_port, tmp_path):
    mcp_server = pytest.importorskip("tapsight.mcp_server")

    def texts(res):
        blocks = getattr(res, "content", None) or (res[0] if isinstance(res, tuple) else res)
        return [getattr(b, "text", "") for b in blocks], [b for b in blocks if getattr(b, "type", "") == "image"]

    async def go():
        server = mcp_server.build_server(sim_port, goldens=str(tmp_path))
        t, _ = texts(await server.call_tool("compare", {"name": "home"}))
        assert "no reference" in t[0]
        t, _ = texts(await server.call_tool("save_golden", {"name": "home"}))
        assert "home.png" in t[0]
        t, imgs = texts(await server.call_tool("compare", {"name": "home"}))
        assert t[0].startswith("MATCH") and not imgs
        await server.call_tool("tap", {"x": 100, "y": 120})
        t, imgs = texts(await server.call_tool("compare", {"name": "home"}))
        assert t[0].startswith("MISMATCH") and len(imgs) == 1
        t, _ = texts(await server.call_tool("press_button", {"index": 0}))
        assert "button 0" in t[0]
        t, _ = texts(await server.call_tool("compare", {"name": "home"}))
        assert t[0].startswith("MATCH")
        t, _ = texts(await server.call_tool("device_log", {"lines": 5}))
        assert "[app] tick" in t[0] and len(t[0].splitlines()) <= 5
        t, _ = texts(await server.call_tool("disconnect", {}))
        assert "port closed" in t[0]
        t, _ = texts(await server.call_tool("device_info", {}))  # reconnects
        assert "240 x 280" in t[0]

    asyncio.run(go())


pytest_plugins = ["pytester"]


def test_pytest_plugin(sim_port, pytester):
    pytester.makepyfile(
        """
        def test_home(screen):
            assert screen.matches("home")
            screen.tap(100, 120)
            assert not screen.matches("home")
            screen.press_button(0)
            assert screen.matches("home")
        """
    )
    res = pytester.runpytest("--tapsight-port", sim_port)
    res.assert_outcomes(passed=1)
    assert (pytester.path / "tests" / "screens" / "home.png").exists()
    assert (pytester.path / "tests" / "screens" / ".diffs" / "home.diff.png").exists()
    res = pytester.runpytest()
    res.assert_outcomes(skipped=1)


def test_changed_rows_only(sim_port):
    with Device(sim_port) as d:
        first = d.screenshot()
        assert first.rows_sent == H
        again = d.screenshot()
        assert again.rows_sent == 0 and list(again.pixels) == expected()
        d.tap(100, 120)
        changed = d.screenshot()
        assert changed.rows_sent == 60  # the button's rows
        assert list(changed.pixels) == expected(taps=1)
        assert changed.wire_bytes < first.wire_bytes / 3
        whole = d.screenshot(changed_only=False)
        assert whole.rows_sent == H and list(whole.pixels) == expected(taps=1)
    # A new connection has no earlier picture, so it gets everything.
    with Device(sim_port) as d:
        f = d.screenshot()
        assert f.rows_sent == H and list(f.pixels) == expected(taps=1)


def test_board_that_just_restarted(booting_sim_port):
    # Opening the port restarts some boards: requests must wait for it.
    with Device(booting_sim_port) as d:
        f = d.screenshot()
        assert list(f.pixels) == expected()
        d.tap(100, 120)
        assert d.screenshot().pixel(100, 120) == GREEN


def test_objects_and_tap_text(sim_port):
    with Device(sim_port) as d:
        assert d.hello().can_list
        objs = d.objects()
        assert [o.kind for o in objs] == ["screen", "button", "label", "label", "button", "textarea"]
        btn = objs[1]
        assert (btn.text, btn.x, btn.y, btn.w, btn.h, btn.clickable) == ("Tap me", 60, 100, 120, 60, True)
        assert objs[2].parent == 1 and objs[1].parent == 0
        assert objs[3].text == "Taps: 0"
        assert objs[4].disabled
        assert "Secret" in [o.text for o in d.objects(visible_only=False)]

        hit = d.tap_text("tap me")  # any case
        assert hit.kind == "button" and hit.center == (120, 130)
        assert d.find("Taps")[0].text == "Taps: 1"
        assert list(d.screenshot().pixels) == expected(taps=1)
        d.tap_text("Tap", kind="button")  # part of the text
        assert d.find("Taps: 2")
        with pytest.raises(TapsightError, match="disabled"):
            d.tap_text("Off")
        with pytest.raises(TapsightError, match="nothing on screen shows 'Secret'"):
            d.tap_text("Secret")


def test_tree_and_tap_text_commands(sim_port, capsys):
    from tapsight.cli import main

    assert main(["tree", "-p", sim_port]) == 0
    out = capsys.readouterr().out
    assert "  button 'Tap me'  at 60,100 size 120x60" in out
    assert "[disabled]" in out and "Secret" not in out
    assert main(["tap-text", "-p", sim_port, "Tap me"]) == 0
    assert "tapped button 'Tap me' at 120,130" in capsys.readouterr().out
    assert main(["tree", "-p", sim_port, "--json"]) == 0
    assert '"text": "Taps: 1"' in capsys.readouterr().out


def test_type_text(sim_port):
    with Device(sim_port) as d:
        assert d.hello().can_type
        with pytest.raises(TapsightError, match="tap the text field first"):
            d.type_text("hi")
        d.tap(100, 215)
        d.type_text("Wi-Fi caf\u00e9 \u20ac" + "x" * 70)  # more than one packet
        assert d.find("Wi-Fi", kind="textarea")[0].text == "Wi-Fi caf\u00e9 \u20ac" + "x" * 70
        d.press_key("backspace", 72)
        assert d.find("Wi-Fi", kind="textarea")[0].text == "Wi-Fi caf\u00e9"
        with pytest.raises(TapsightError, match="unknown key"):
            d.press_key("f13")
        d.press_key("enter")  # the field lets go of focus
        with pytest.raises(TapsightError, match="tap the text field first"):
            d.type_text("more")


def test_region_screenshot(sim_port):
    with Device(sim_port) as d:
        full = d.screenshot()
        part = d.screenshot(region=(50, 90, 40, 30))
        assert (part.width, part.height, part.x, part.y) == (40, 30, 50, 90)
        assert list(part.pixels) == list(full.crop(50, 90, 40, 30).pixels)
        edge = d.screenshot(region=(230, 270, 50, 50))  # clipped at the corner
        assert (edge.width, edge.height) == (10, 10)
        # a later whole picture still sends only changed rows
        again = d.screenshot()
        assert again.rows_sent == 0 and again.same_as(full)
        with pytest.raises(TapsightError):
            d.screenshot(region=(0, 0, 0, 10))


def test_type_and_region_commands(sim_port, tmp_path, capsys):
    from tapsight.cli import main
    from tapsight.png import decode_png_rgb

    out = tmp_path / "part.png"
    assert main(["shot", "-p", sim_port, str(out), "--region", "60,100,20,10"]) == 0
    w, h, _ = decode_png_rgb(out.read_bytes())
    assert (w, h) == (20, 10)
    assert main(["tap", "-p", sim_port, "100", "215"]) == 0
    assert main(["type", "-p", sim_port, "hello", "--key", "backspace"]) == 0
    capsys.readouterr()
    assert main(["tree", "-p", sim_port]) == 0
    assert "textarea 'hell'" in capsys.readouterr().out
