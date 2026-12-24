# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0087 item B: the corrected exchange accounting equals the IQ loop's exchange for the five reference cases.

The loop (sim/iqloop, real C++ bursts, ideal timing, no offsets) is run per case; TA is an input of the loop (profile `protocol`), so what is
compared are the real burst and ACK lengths. Tolerances:
- corrected formula against the PHYSICAL exchange (real burst + TA + real ACK): 1e-6 s. The exact burst formula reproduces the C++ sample count
  (differences 1e-16 s over 99 points); 1e-6 s is a quarter of a sample at 226.4 kS/s, far above float noise and far below any real effect.
- corrected formula against the loop's LINK CLOCK (= run_exchange with the model air times): 1 ms. The model's burst is 0.887 ms longer at rate 0
  (RAMP_S = 2.3 ms is the ACK tail), plus 0.039 ms for the ACK; 1 ms bounds both and fails if a 36.75 ms header term returns.
- hwprofile.exchange_time_s minus the loop: the header (36.75 ms) + 0.925 ms within 1e-6 s (the double count, pinned).
Skipped without the release build of modem_native (as tests/test_iqloop_0086.py).
"""
import os

import pytest

from analysis import exchange_accounting_0087 as X
from sim.iqloop import layer as L
from tnc import airtime, hwprofile

BIN = None
pytestmark = pytest.mark.skipif(not L.available(), reason="modem_native not built (python3 cpp/build.py release)")


@pytest.fixture(scope="module")
def loop():
    lp = X.Loop(BIN)
    yield lp
    lp.close()


@pytest.fixture(scope="module")
def rows(loop):
    return [(label, mode, n, loop.exchange(mode, n, 0)) for label, mode, n in X.CASES]


def test_corrected_equals_physical_exchange(rows):
    for label, mode, n, r in rows:
        assert X.corrected_exchange_s(n, mode, 0) == pytest.approx(r["physical_s"], abs=1e-6), label


def test_corrected_within_1ms_of_loop_link_clock(rows):
    for label, mode, n, r in rows:
        assert abs(X.corrected_exchange_s(n, mode, 0) - r["exchange_s"]) < 1e-3, label


def test_run_exchange_is_the_loop_link_clock(rows):
    for label, mode, n, r in rows:
        assert r["exchange_s"] == pytest.approx(airtime.burst_s(n, mode, 0) + hwprofile.PROTOCOL.ta_s + hwprofile.PROTOCOL.ack_s, abs=1e-9), label


def test_hwprofile_equals_the_physical_exchange(rows):
    # Task 0088 A: the double count is removed; until then (task 0087) this was header + ramp overrun + ACK difference (37.6 ms), pinned as the double count.
    hw = hwprofile.PROTOCOL
    for label, mode, n, r in rows:
        extra = hw.exchange_time_s(airtime.burst_s(n, mode, 0)) - r["physical_s"]
        assert extra == pytest.approx(0.0, abs=1e-6), label


def test_exact_burst_matches_cpp_at_every_rate(loop):
    for rate in range(3):
        for mode, n in ((0, 1), (6, 250), (10, 1000), (10, 2000)):
            assert X.exact_burst_s(n, mode, rate) == pytest.approx(loop.real_burst_s(mode, n, rate), abs=1e-9), (mode, n, rate)
            # task 0088 A.2: the model burst has the exact tails (the overrun RAMP_S - tail_s(rate), 0.85 ms at rate 0, is gone)
            assert airtime.burst_s(n, mode, rate) - loop.real_burst_s(mode, n, rate) == pytest.approx(0.0, abs=1e-9)
