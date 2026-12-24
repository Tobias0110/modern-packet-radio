# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Decode-time model of task 0069 item 1: checks against the board spike (7936 B 64-QAM 5/6 burst, 500 B tail codeword, ACK build)."""
import pytest

from analysis import decode_model_0069 as D


@pytest.mark.parametrize("variant,burst,tail", [("neon", 0.0833, 0.0021), ("scalar", 0.1511, 0.0069)])
def test_board_checks(variant, burst, tail):
    assert D.decode_s(10, 0, 7936, variant) == pytest.approx(burst, rel=0.02)
    assert D.decode_s(10, 0, 7936, variant, "streaming") == pytest.approx(tail, rel=0.02)
    assert D.decode_ready_s(10, 0, 7936, variant) == pytest.approx(burst + D.ack_build_s(variant), rel=0.02)


def test_work_counts_top_burst():
    w = D.work(10, 0, 7936)
    assert (w["n_cw"], w["tail_bytes"], w["vit_steps"], w["info_bits"]) == (16, 500, 64096, 64000)
    assert w["symbols"] == 13725 and w["mf_samples"] == 13725 * 8


def test_streaming_not_slower_and_monotone():
    for v in D.VARIANTS:
        assert D.decode_ready_s(10, 0, 7936, v, "streaming") < D.decode_ready_s(10, 0, 7936, v, "batch")
        assert D.decode_ready_s(10, 0, 250, v) < D.decode_ready_s(10, 0, 2048, v) < D.decode_ready_s(10, 0, 7936, v)
    assert D.decode_ready_s(10, 0, 7936, "neon") < D.decode_ready_s(10, 0, 7936, "scalar")


def test_cap_and_grid():
    assert D.cap_size(10, 0) == 7936 and D.cap_size(0, 2) < 7936
    assert all(D.work(m, r, n)["burst_s"] <= 3.0 for m, r, n in D.grid())


def test_fit_per_rate_is_good():
    for v in ("neon", "scalar"):
        f = D.fit_coeffs(v, "batch", rates=(0,))
        assert f["max_abs_s"] < 0.0006 and f["c0"] > 0
        g = D.fit_coeffs(v, "batch", mf_term=True)
        assert g["max_abs_s"] < 0.002
        s = D.fit_coeffs(v, "streaming")
        assert s["max_abs_s"] < 0.0005
