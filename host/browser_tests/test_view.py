"""Optional browser regression: pip install playwright pytest; playwright install chromium.

From host/, run: pytest browser_tests
"""

import os
import re
import threading
from datetime import datetime, timezone

import pytest
from playwright.sync_api import expect, sync_playwright

from tapsight import Device
from tapsight.view import make_server


@pytest.fixture
def page():
    with Device("demo") as d, make_server(d, port=0) as server, sync_playwright() as pw:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH")) as browser:
                page = browser.new_page(reduced_motion="reduce", viewport={"width": 1000, "height": 1000})
                page.clock.install(time=datetime(2025, 1, 1, tzinfo=timezone.utc))
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                expect(page.locator("#screen")).to_have_css("width", "480px")
                expect(page.locator("#screen")).to_have_attribute("src", re.compile("^blob:"))
                page.get_by_role("button", name="pause", exact=True).click()
                page.clock.pause_at(datetime(2025, 1, 2, tzinfo=timezone.utc))
                yield page
        finally:
            server.shutdown()
            worker.join()


def test_feedback_tracks_gestures_through_zoom(page):
    img = page.locator("#screen")
    overlay = page.locator("#feedback")
    # The test clock is paused; send native input without waiting for
    # animation frames while Playwright checks whether the button is stable.
    zoom = page.get_by_role("button", name="3x").bounding_box()
    page.mouse.click(zoom["x"] + zoom["width"] / 2, zoom["y"] + zoom["height"] / 2)
    bounds = img.bounding_box()
    left, top = bounds["x"], bounds["y"]

    # A real pointer click should use device coords, not CSS pixels.
    with page.expect_response(lambda res: "/tap?" in res.url) as receipt:
        page.mouse.click(left + 60, top + 90)
    assert receipt.value.ok
    ring = overlay.locator("circle")
    expect(ring).to_have_attribute("cx", "20")
    expect(ring).to_have_attribute("cy", "30")
    expect(overlay).to_have_css("pointer-events", "none")
    expect(ring).to_have_css("animation-name", "none")

    # The captured pointer finishes outside the left edge; the line and the
    # device must agree on the edge coordinate, not report a negative x.
    page.mouse.move(left + 150, top + 180)
    page.mouse.down()
    page.mouse.move(left - 6, top + 270)
    with page.expect_response(lambda res: "/swipe?" in res.url) as receipt:
        page.mouse.up()
    assert receipt.value.ok and "x2=0" in receipt.value.url
    line = overlay.locator("line")
    for key, value in {"x1": "50", "y1": "60", "x2": "0", "y2": "90"}.items():
        expect(line).to_have_attribute(key, value)
    page.clock.run_for(510)
    expect(overlay.locator("*")).to_have_count(0)


def test_only_successful_device_input_gets_feedback(page):
    screen = page.locator("#screen")
    screen.focus()
    with page.expect_response(lambda res: "/swipe?" in res.url) as sent:
        page.keyboard.press("ArrowUp")
    assert sent.value.ok
    line = page.locator("#feedback line")
    for key, value in {"x1": "120", "y1": "140", "x2": "120", "y2": "70"}.items():
        expect(line).to_have_attribute(key, value)
    page.clock.run_for(510)

    page.route("**/tap?*", lambda req: req.fulfill(status=503, body="device disconnected"))
    with page.expect_response(lambda res: "/tap?" in res.url):
        box = screen.bounding_box()
        page.mouse.click(box["x"] + 32, box["y"] + 32)
    expect(page.locator("#status")).to_have_text("device disconnected")
    expect(page.locator("#feedback circle")).to_have_count(0)


def test_hold_is_marked_at_its_start(page):
    screen = page.locator("#screen")
    box = screen.bounding_box()
    page.mouse.move(box["x"] + 30, box["y"] + 50)
    page.mouse.down()
    page.clock.run_for(600)
    with page.expect_response(lambda res: "/long_press?" in res.url) as sent:
        page.mouse.up()
    assert sent.value.ok
    ring = page.locator("#feedback circle")
    expect(ring).to_have_attribute("cx", "15")
    expect(ring).to_have_attribute("cy", "25")
