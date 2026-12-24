# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 item 1c: reduced checks of analysis/ack_mismatch_0072.py."""
import pytest

from analysis import ack_mismatch_0072 as M


def cell(real, assumed, k=1.0, mode=10, n=7936, n_ex=1500):
    return M.clean_job((real, assumed, k, mode, n, n_ex))


def test_matched_models_reproduce_0071():
    assert cell("neon", "neon", n_ex=4000)["kbps_cons"] == pytest.approx(95.476, abs=0.01)        # task 0088: one exchange definition (90.357 before, header counted twice); 0069 / 0071 recommended setting
    assert cell("scalar", "scalar", n_ex=4000)["kbps_cons"] == pytest.approx(86.674, abs=0.01)       # 82.434 before task 0088
    assert cell("neon", "neon", n=2048, n_ex=4000)["kbps_cons"] == pytest.approx(66.902, abs=0.01)       # 57.982 before task 0088


def test_scalar_peer_assumed_neon_has_late_acks_and_k_removes_them():
    bad, ok, matched = cell("scalar", "neon"), cell("scalar", "neon", k=1.5), cell("scalar", "scalar")
    assert bad["spurious_per_ex"] > 0.005 and matched["spurious_per_ex"] == 0
    assert bad["kbps_cons"] < matched["kbps_cons"] - 1.0
    assert ok["spurious_per_ex"] == 0 and ok["kbps_cons"] == pytest.approx(matched["kbps_cons"], abs=0.01)


def test_neon_peer_assumed_scalar_or_larger_k_costs_nothing():
    a = cell("neon", "neon")
    assert cell("neon", "scalar")["kbps_cons"] == pytest.approx(a["kbps_cons"], abs=1e-9)
    assert cell("neon", "neon", k=1.5)["kbps_cons"] == pytest.approx(a["kbps_cons"], abs=1e-9)


def test_unknown_peer_preset_against_real_neon_scalar_streaming():
    """Task 0073 item 1b: unknown-peer preset (h3_unknown_peer, NEON coefficients, k 1.5), 64-QAM 5/6, 7936 B, clean."""
    from tnc import hwprofile
    assert M.assumed_hw("unknown").ack_ready_k == 1.5 and hwprofile.PRESETS["h3_unknown_peer"].ack_ready_k == 1.5     # the H3 unknown-peer preset (default until task 0080)
    neon, scalar, stream = (cell(r, "unknown", n_ex=4000) for r in ("neon", "scalar", "streaming"))
    assert scalar["kbps_cons"] == pytest.approx(86.67, abs=0.01) and neon["kbps_cons"] == pytest.approx(95.48, abs=0.01)     # task 0088 (82.43 / 90.36 before)
    assert neon["spurious_per_ex"] == scalar["spurious_per_ex"] == stream["spurious_per_ex"] == 0
    assert stream["kbps_cons"] == pytest.approx(cell("streaming", "neon", n_ex=4000)["kbps_cons"], abs=1e-9)          # no cost for a streaming peer
