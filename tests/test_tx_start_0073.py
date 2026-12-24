# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0073 item 3a: reduced checks of analysis/tx_start_0073.py (fast)."""
import pytest

from analysis import tx_start_0073 as T


def test_build_model_reproduces_the_board_figures():
    for mode, (symbols, build, shaping) in T.board().items():
        a, b, samples = T.build_parts(mode, 0, 7936)
        assert a + b == pytest.approx(build, rel=1e-9) and b == pytest.approx(shaping, rel=1e-9)
        assert samples == 8 * symbols
    assert 1e3 * T.build_s(10, 0, 7936) == pytest.approx(30.94, abs=0.01)
    assert 1e3 * T.build_s(0, 0, 7936) == pytest.approx(128.09, abs=0.01)


def test_shaping_part_scales_with_samples_not_the_rest():
    a0, b0, n0 = T.build_parts(10, 0, 7936)
    a2, b2, n2 = T.build_parts(10, 2, 7936)
    assert a2 == pytest.approx(a0) and b2 == pytest.approx(4 * b0) and n2 == 4 * n0
    assert T.build_s(10, 0, 2048) < 0.3 * T.build_s(10, 0, 7936)        # linear in symbols


def test_start_delays_ordered():
    for mode, n in ((10, 7936), (0, 7936), (10, 2048)):
        d = {v: T.start_delay_s(v, mode, 0, n) for v in T.VARIANTS}
        assert d["prep10"] == 0.010 <= d["block1024"] <= d["block2048"] < d["batch"]
        assert d["block1024"] < 0.010 + T.build_s(mode, 0, n)
        assert d["replace"] <= d["batch"]


def test_clean_loss_is_about_build_over_exchange_time():
    base = T.clean_job(("prep10", 10, 7936, 300))
    batch = T.clean_job(("batch", 10, 7936, 300))
    block = T.clean_job(("block1024", 10, 7936, 300))
    loss = base["kbps_cons"] - batch["kbps_cons"]
    assert 3.0 < loss < 4.5                                         # report: -3.7 kbit/s
    assert 0.0 < base["kbps_cons"] - block["kbps_cons"] < 0.4 * loss
    assert batch["kbps_prot"] < base["kbps_prot"]


def test_fading_cell_runs_and_batch_is_not_faster():
    a = T.fade_job(("prep10", 2048, 18.0, 20.0, 1))
    b = T.fade_job(("batch", 2048, 18.0, 20.0, 1))
    assert a["exchanges"] > 0 and a["bytes"] > 0 and b["delay_s"] > a["delay_s"]
