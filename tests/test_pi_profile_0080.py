# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0080: the pi4_* presets of tnc/hwprofile.py equal what analysis/pi_profile_0080.py computes from the committed Pi logs (TX build fit, CHAIN_S terms, decode fit),
rule A finds no short cell, and the H3 presets are untouched (no goodput simulation here: the tables are in analysis/results/pi_profile_0080/)."""
import pytest

from analysis import pi_profile_0080 as P
from analysis import ack_ready_sim_0069 as S
from analysis import decode_model_0076 as M
from tnc import hwprofile


HAND_OVER_CHANGE_S = 0.01831 - 0.0074042     # task 0092 B: the measurement changed (scan 10 ms / 1024 blocks: 7.404 ms; task 0091 H.4 at 4096: 8.34), the task 0080 logs still give 21.11 ms


@pytest.fixture(scope="module")
def computed():
    terms = P.a1_terms(P.a1_rows())
    ch = P.chain(terms)
    bf = P.build_fit()
    pre, fits, rows = P.presets(ch["total_s"] - HAND_OVER_CHANGE_S, bf)       # the presets carry the task 0092 B hand-over (7.40 ms instead of 18.31)
    return ch, bf, pre, rows


def test_presets_equal_the_analysis(computed):
    _, _, pre, _ = computed
    for name, hw in pre.items():
        assert hwprofile.PRESETS[name] == hw, name


def test_chain_terms_and_build_fit(computed):
    ch, bf, _, _ = computed
    assert ch["total_s"] == pytest.approx(0.02111, abs=2e-5) and len(ch["parts"]) == 7
    assert 15.0 < ch["hand_over_range_ms"][0] and ch["hand_over_range_ms"][1] < 24.0                 # hand-over of the bursts found while on air
    assert bf["n"] == 264 and bf["rms"] < 0.05 and abs(bf["largest"]["rel"]) < 0.11
    assert S.CHAIN_S == pytest.approx(4.04e-3)                                                        # the H3 chain is unchanged


def test_rule_a_no_short_cell(computed):
    ch, _, pre, rows = computed
    for name, k in (("pi4_batch_neon", "neon"), ("pi4_batch_scalar", "scalar"), ("pi4_unknown_peer", "neon")):
        s = M.rule_a_summary(M.rule_a(pre[name], rows[k], chain_s=ch["total_s"] - HAND_OVER_CHANGE_S))
        assert s["rows"] == 198 and s["too_short"] == 0, name


def test_h3_presets_untouched():
    n = hwprofile.H3_BATCH_NEON
    assert (n.decode_c0_s, n.build_t0_s) == (0.021396, 1.5241e-3) and hwprofile.H3_UNKNOWN_PEER.ack_ready_k == 1.5
