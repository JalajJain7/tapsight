"""End to end: the Python host against the real device core running on a pty."""

import asyncio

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

    asyncio.run(go())
