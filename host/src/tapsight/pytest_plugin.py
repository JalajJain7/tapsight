"""pytest plugin: picture tests against a real board.

    def test_settings_page(screen):
        screen.tap(200, 30)
        assert screen.matches("settings")

Run with --tapsight-port /dev/cu.usbmodem101 (or TAPSIGHT_PORT). Tests that
use the `screen` fixture are skipped when no port is given. Reference
pictures live in tests/screens/ (--tapsight-goldens). A missing reference is
saved from the screen and the check passes; --tapsight-update saves them all
again. A mismatch writes <name>.diff.png and <name>.actual.png next to the
references in a .diffs folder.
"""

from __future__ import annotations

import os
from typing import Optional, Sequence

import pytest

from .compare import Rect, golden_dir, golden_path
from .device import Device, Frame


def pytest_addoption(parser):
    g = parser.getgroup("tapsight")
    g.addoption("--tapsight-port", default=None, help="serial port of the device under test (or TAPSIGHT_PORT)")
    g.addoption("--tapsight-goldens", default=None, help="folder of reference pictures (default tests/screens)")
    g.addoption("--tapsight-update", action="store_true", help="save every checked screen as its new reference")


class Match:
    """Result of screen.matches(): true when it matched, and says why when not,
    so a failing assert shows the difference."""

    def __init__(self, ok: bool, message: str) -> None:
        self.ok = ok
        self.message = message

    def __bool__(self) -> bool:
        return self.ok

    def __repr__(self) -> str:
        return "<screen %s>" % self.message


class Screen:
    """The device under test, with picture checks."""

    def __init__(self, device: Device, goldens: str, update: bool) -> None:
        self.device = device
        self.goldens = goldens
        self.update = update
        self.last_message = ""

    def __getattr__(self, name):  # tap, swipe, long_press, press_button, hello, ...
        return getattr(self.device, name)

    def shot(self) -> Frame:
        return self.device.screenshot()

    def matches(
        self,
        name: str,
        tolerance: int = 0,
        max_diff_fraction: float = 0.0,
        ignore: Sequence[Rect] = (),
        settle: float = 3.0,
    ) -> Match:
        frame = self.device.wait_until_still(timeout=settle) if settle else self.device.screenshot()
        path = golden_path(name, self.goldens)
        if self.update or not os.path.exists(path):
            frame.save_golden(name, self.goldens)
            self.last_message = "saved reference %s" % path
            return Match(True, self.last_message)
        result = frame.compare(name, tolerance, max_diff_fraction, ignore, self.goldens)
        self.last_message = "%s: %s" % (name, result.summary())
        if not result.match:
            out = os.path.join(self.goldens, ".diffs")
            os.makedirs(out, exist_ok=True)
            base = os.path.join(out, name)
            frame.save_png(base + ".actual.png")
            if result.diff_png:
                with open(base + ".diff.png", "wb") as f:
                    f.write(result.diff_png)
            self.last_message += " (see %s.diff.png)" % base
        return Match(result.match, self.last_message)


@pytest.fixture(scope="session")
def tapsight_device(request) -> Device:
    port: Optional[str] = request.config.getoption("--tapsight-port") or os.environ.get("TAPSIGHT_PORT")
    if not port:
        pytest.skip("no device: pass --tapsight-port or set TAPSIGHT_PORT")
    d = Device(port)
    d.hello()
    yield d
    d.close()


@pytest.fixture
def screen(request, tapsight_device) -> Screen:
    goldens = golden_dir(request.config.getoption("--tapsight-goldens"))
    return Screen(tapsight_device, goldens, request.config.getoption("--tapsight-update"))
