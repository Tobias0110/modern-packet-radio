# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0076 item 7, step 1: the decode model of the h3 presets fitted to the pinned board runs (route C), rule A in every measured cell, old presets unchanged."""
import hashlib
import json
from pathlib import Path

import pytest

from analysis import decode_model_0076 as M
from tests.test_ack_ready_0071 import GOLDEN_SWEEP, SCRIPTS
from tests.test_tnc_radio_ack import Script, make_burst
from tnc import hwprofile
from tnc.radio_ack import run_exchange

PIN = Path(__file__).resolve().parent.parent / "analysis" / "results" / "pinned_0076"
LOGS = dict(neon=(PIN / "board_runB0076.log", "demod_neon"), scalar=(PIN / "board_runB0076.log", "demod_none"))   # step 2 (after item 2)
needs_logs = pytest.mark.skipif(not all(p.exists() for p, _ in LOGS.values()), reason="pinned board logs of task 0076 not present")
PRESET = dict(neon=hwprofile.H3_BATCH_NEON, scalar=hwprofile.H3_BATCH_SCALAR, unknown=hwprofile.H3_UNKNOWN_PEER)


@pytest.fixture(scope="module")
def rows():
    return {k: M.board_rows(*LOGS[k]) for k in LOGS}


@needs_logs
@pytest.mark.parametrize("build", ["neon", "scalar"])
def test_presets_are_the_fit_of_the_pinned_runs_plus_the_chain(rows, build):
    assert len(rows[build]) == 198
    f = M.fit(rows[build])
    p = PRESET[build]
    assert p.decode_c0_s == pytest.approx(f["c0"] + M.CHAIN_S, rel=1e-4) and M.CHAIN_S == pytest.approx(4.04e-3, abs=1e-9)
    assert p.decode_c1_s_per_bit == pytest.approx(f["c1"], rel=1e-4)
    assert list(p.decode_c2_s_per_symbol) == pytest.approx(list(f["c2"]), rel=1e-4)
    assert f["rms"] < 0.08 and f["worst"]["rel"] > -0.25            # the model may be short by up to 23 % in the largest cell (k covers it)
    assert M.profile_from_fit(f, p) == p                             # rounding of the preset = the script's profile


def test_unknown_peer_is_the_neon_model_with_k_15_and_streaming_is_unchanged():
    n, u, s = hwprofile.H3_BATCH_NEON, hwprofile.H3_UNKNOWN_PEER, hwprofile.H3_STREAMING
    assert (u.decode_c0_s, u.decode_c1_s_per_bit, u.decode_c2_s_per_symbol, u.ack_ready_k, u.ack_ready_margin_s) == (n.decode_c0_s, n.decode_c1_s_per_bit, n.decode_c2_s_per_symbol, 1.5, 0.010)
    assert n.ack_ready_k == hwprofile.H3_BATCH_SCALAR.ack_ready_k == 1.0 and n.ack_ready_margin_s == 0.010
    assert (s.decode_c0_s, s.decode_c1_s_per_bit, s.decode_c2_s_per_symbol, s.decode_streaming) == (5.9028e-3, 3.7292e-7, (0.28328e-6, 0.28329e-6, 0.28346e-6), True)
    assert (M.OLD_NEON.decode_c0_s, M.OLD_NEON.decode_c1_s_per_bit, M.OLD_NEON.decode_c2_s_per_symbol) == (5.7644e-3, 3.7439e-7, (4.3046e-6, 7.1023e-6, 12.6915e-6))
    assert all(hwprofile.load(x).build_t0_s == n.build_t0_s for x in ("h3_batch_scalar", "h3_streaming", "h3_unknown_peer"))      # build model untouched


@needs_logs
@pytest.mark.parametrize("name", ["neon", "scalar", "unknown"])
def test_rule_a_time_out_covers_the_measured_decode_in_every_cell(rows, name):
    """The sender's time-out (ack_timeout_for) against the ACK of a receiver that needs the measured demodulate() + the 4.04 ms chain: no cell too short, also by the stricter 0075
    criterion r <= f x (1 + k) + m (without the TA / 2 turn-around)."""
    r = rows["scalar" if name == "scalar" else "neon"]
    s = M.rule_a_summary(M.rule_a(PRESET[name], r))
    assert s["rows"] == 198 and s["too_short"] == 0 and s["min_margin_ms"] >= 0 and s["strict_too_short"] == 0
    assert s["min_margin_ms"] > 40.0                                 # the actual margin of the worst cell (step 2: 54.6 / 58.5 / 74.6 ms; step 1: 51.8 / 56.0 / 71.0)


@needs_logs
def test_the_old_model_was_short_in_most_cells(rows):
    """The old counts on the pinned data (the 0075 count of 175 was on the unpinned run with the stricter criterion: 184 here)."""
    old = M.rule_a_summary(M.rule_a(M.OLD_NEON, rows["neon"]))
    assert (old["too_short"], old["strict_too_short"]) == (152, 164)   # step 2 data (run B); step 1 data gave (156, 184)
    assert M.rule_a_summary(M.rule_a(M.OLD_SCALAR, rows["scalar"]))["too_short"] == 113   # step 2 data; step 1 data gave 134


def test_144_exchange_hash_unchanged_for_the_old_presets():
    out = []
    for hw in ("protocol", "hackrf", "sdr-dev", "sdr-dev-stamped"):
        for d in (0.0, 0.01, 0.045, 0.0595, 0.09, 0.5):
            for sc in SCRIPTS:
                b, _ = make_burst()
                o = run_exchange(b, 1.0, Script(**sc), min_ack_delay_s=d, hw=hwprofile.load(hw))
                out.append((hw, d, o.t_end, o.t_deliver, o.air_s, o.bursts, o.ack_bursts, o.result.status))
    assert len(out) == 144 and hashlib.sha256(repr(out).encode()).hexdigest() == GOLDEN_SWEEP


def test_goodput_goes_through_the_preset_decode_model():
    """The receiver's ready time is drawn from the preset's own model: the new coefficients cost goodput, the old ones reproduce the 0075 figure (85.3 kbit/s)."""
    old = M.clean_job((M.OLD_NEON, 10, 7936, 800))
    new = M.clean_job((hwprofile.H3_BATCH_NEON, 10, 7936, 800))
    assert old["kbps_cons"] == pytest.approx(89.84, abs=0.2) and new["kbps_cons"] == pytest.approx(69.22, abs=0.3)   # task 0088 (85.3 / 66.5 before, header counted twice; step 1: 64.9)
    assert old["spurious_per_ex"] == new["spurious_per_ex"] == 0


def test_results_json_has_step1_with_zero_too_short_cells():
    f = M.RESULT_DIR / "results.json"
    if not f.exists():
        pytest.skip("results.json not generated")
    r = json.loads(f.read_text())["step1"]
    assert all(r["rule_a"][k]["new"]["too_short"] == 0 for k in ("neon", "scalar", "unknown"))
