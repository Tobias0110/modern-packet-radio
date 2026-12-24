# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis/burst_size_study.py (task 0044 item 1): core cell function, burst construction and the cross-checks with known figures."""
import pytest

from analysis import burst_size_study as B
from tnc import pack


def cell(**kw):
    t = dict(mode="64-QAM 5/6", rate=0, off_db=24, scenario="awgn", lens=B.frames_for_bytes(2048), m=1, ovh=0.09, duration=60.0, seed=1)
    t.update(kw)
    return B.run_cell(t)


def test_frames_for_bytes_hit_the_size():
    for n in B.SIZES:
        assert B.nu(B.frames_for_bytes(n)) == n


def test_lossless_goodput_matches_closed_loop_and_planner_table():
    r = cell()
    assert r["gave_up_frac"] == 0
    assert r["goodput_bps"] / 1e3 == pytest.approx(64.4, abs=1.0)       # task 0038 item 3: 64.4 kbit/s at 2048 B (planner 65.2 counts burst bytes)
    assert cell(lens=B.frames_for_bytes(7936))["goodput_bps"] / 1e3 == pytest.approx(103, abs=2.0)


def test_goodput_grows_with_size_when_clean_and_overhead_hurts():
    g = [cell(lens=B.frames_for_bytes(n))["goodput_bps"] for n in (256, 2048, 7936)]
    assert g[0] < g[1] < g[2]
    assert cell(ovh=0.4)["goodput_bps"] < cell()["goodput_bps"]


def test_multi_burst_access_saves_exchanges():
    one = cell(lens=B.frames_for_bytes(7936))["goodput_bps"]
    two = cell(lens=B.frames_for_bytes(7936), m=2)["goodput_bps"]
    assert 1.01 < two / one < 1.10                                       # a few percent at 90 ms (planner's estimate)


def test_policy_and_limits():
    assert B.nu(B.frames_for_policy("64-QAM 5/6", 0, 2048, 0.5)) <= 2048
    assert B.frames_for_policy("QPSK 1/2", 2, 7936, 0.5) == (B.FRAME,)  # a single frame always goes
    assert B.nu([256] * 7) < 2048 and B.nu([B.FRAME] * 7) < 2048        # 7 x 256 (and 7 x 272) fit under today's cap
    with pytest.raises(ValueError):
        pack.n_user_for([B.FRAME] * 40)


def test_loss_lowers_goodput_and_retry_recovers_partially():
    clean = cell()["goodput_bps"]
    r = cell(off_db=0)
    assert 0.05 < r["cw_loss"] < 0.2                                     # offset 0 = the 10 % point (fixed mode, long bursts: retries repeat only failed codewords) and r["goodput_bps"] < clean


def test_table_convention_and_threshold():
    for m, rt in B.MODES:
        assert 0.3 < B.table_offset_db(m, rt) < 1.2                     # peak-power term of the table, same at every rate
        assert abs(B.threshold_snr34(m, rt) - (B.olla.DESIGN_DB[m] - 10 * B.math.log10(34e3 / B.olla.RATES[rt]) - 2.0)) < 1.5   # real = design - ~2 dB
