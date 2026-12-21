"""tapsight doctor against the simulator and against fake boards on a pty."""

import os
import threading
import time

import pytest

from tapsight.doctor import diagnose


def run(port):
    lines = []
    problems = diagnose(port, out=lines.append)
    return problems, "\n".join(lines)


def test_healthy_board(sim_port):
    problems, text = run(sim_port)
    assert problems == 0, text
    assert "tapsight answers: simulator" in text
    assert "screenshot works" in text
    assert "no problems found" in text


class FakeBoard:
    """A pty that prints the given lines over and over, and never answers."""

    def __init__(self, lines):
        self.master, slave = os.openpty()
        self.port = os.ttyname(slave)
        self._slave = slave
        self._stop = threading.Event()
        self._lines = lines
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                for line in self._lines:
                    os.write(self.master, line.encode() + b"\r\n")
            except OSError:
                return
            time.sleep(0.3)

    def close(self):
        self._stop.set()
        self._t.join(1)
        os.close(self.master)
        os.close(self._slave)


@pytest.fixture
def fake_board():
    boards = []

    def make(lines):
        b = FakeBoard(lines)
        boards.append(b)
        return b.port

    yield make
    for b in boards:
        b.close()


def test_firmware_without_tapsight(fake_board):
    problems, text = run(fake_board(["app: temperature 24.5"]))
    assert problems == 1
    assert "tapsight isn't in the firmware" in text
    assert "TAPSIGHT_ENABLE" in text


def test_tapsight_started_but_no_poll(fake_board):
    problems, text = run(fake_board(["[tapsight] 0.2.0 on: this serial port can read the screen"]))
    assert problems == 1
    assert "isn't answering" in text and "poll()" in text


def test_boot_loop(fake_board):
    problems, text = run(fake_board(["rst:0xc (RTC_SW_CPU_RST),boot:0x8 (SPI_FAST_FLASH_BOOT)", "Guru Meditation Error: Core 1 panic'ed"]))
    assert problems == 1
    assert "crashing or restarting" in text


def test_silent_board(fake_board):
    problems, text = run(fake_board([]))
    assert problems == 1
    assert "sent nothing at all" in text
