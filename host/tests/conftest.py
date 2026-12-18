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


@pytest.fixture
def sim_port(sim_binary):
    proc = subprocess.Popen([str(sim_binary)], stdout=subprocess.PIPE, text=True)
    try:
        port = proc.stdout.readline().strip()
        assert port.startswith("/dev/"), port
        time.sleep(0.1)  # first frame
        yield port
    finally:
        proc.kill()
        proc.wait()
