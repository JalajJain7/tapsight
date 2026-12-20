import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "test" / "native"


@pytest.fixture(scope="session")
def sim_binary():
    if not shutil.which(os.environ.get("CXX", "g++")) or not shutil.which("make"):
        pytest.skip("needs a C++ compiler and make to build the simulator")
    subprocess.run(["make", "-s", "sim"], cwd=NATIVE, check=True)
    return NATIVE / "build" / "tapsight-sim"


def _start(sim_binary, env=None):
    return subprocess.Popen([str(sim_binary)], stdout=subprocess.PIPE, text=True, env={**os.environ, **(env or {})})


@pytest.fixture
def booting_sim_port(sim_binary):
    """A simulated board that has just restarted: deaf for 0.8 s, first frame at 1.6 s."""
    proc = _start(sim_binary, {"TAPSIGHT_SIM_BOOT_MS": "800"})
    try:
        port = proc.stdout.readline().strip()
        yield port
    finally:
        proc.kill()
        proc.wait()


@pytest.fixture
def sim_port(sim_binary):
    proc = _start(sim_binary)
    try:
        port = proc.stdout.readline().strip()
        assert port.startswith("/dev/"), port
        time.sleep(0.1)  # first frame
        yield port
    finally:
        proc.kill()
        proc.wait()
