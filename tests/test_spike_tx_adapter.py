# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""TX adapter 226.4 -> 192 kS/s of the C++ spike (task 0063 item 3a): builds the native bench_tx and runs `bench_tx --check`
(DC gain, tone amplitude, largest spurious of a polyphase 240/283 resampler, Kaiser beta 9, 16 taps per phase)."""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPIKE = os.path.join(ROOT, "cpp-spike")

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ missing")


@pytest.fixture(scope="module")
def check_values():
    exe = os.path.join(SPIKE, "build", "native", "bin", "bench_tx")
    b = subprocess.run(["./build.sh", "native"], cwd=SPIKE, capture_output=True, text=True, timeout=900)
    assert os.path.exists(exe), b.stdout + b.stderr
    r = subprocess.run([exe, "--check"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    vals = {}
    for line in r.stdout.splitlines():
        d = json.loads(line)
        if d.get("bench") == "txcheck":
            vals[d["param"]] = d["value"]
    return vals


def test_dc_gain(check_values):
    assert abs(check_values["dc_gain_min"] - 1) < 1e-3 and abs(check_values["dc_gain_max"] - 1) < 1e-3


def test_passband_tones(check_values):
    assert abs(check_values["tone_10k_amp_db"]) < 0.01
    assert abs(check_values["tone_17k_amp_db"]) < 0.01
    assert check_values["tone_10k_spur_db"] < -60
    assert check_values["tone_17k_spur_db"] < -60


def test_alias_input_is_attenuated(check_values):
    # input tone at 100 kHz folds to 92 kHz: must come out far below the passband gain
    assert check_values["tone_100k_alias_amp_db"] < -40
