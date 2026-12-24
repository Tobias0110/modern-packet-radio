# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 1: TX build model of the h3 presets (build_s = t0 + t1 x info bits + t2 x symbols), start delay = prep_s + build_s, protocol presets unchanged."""
import hashlib
from dataclasses import replace

import pytest

from analysis import tx_build_model_0075 as M
from analysis import tx_start_0073 as T
from tests.test_ack_ready_0071 import GOLDEN_SWEEP, SCRIPTS
from tests.test_tnc_radio_ack import Script, make_burst
from tnc import hwprofile
from tnc.radio_ack import run_exchange
from tnc.radiolink import radio_pair

H3 = ("h3_batch_neon", "h3_batch_scalar", "h3_streaming", "h3_unknown_peer")
PI4 = ("pi4_batch_neon", "pi4_batch_scalar", "pi4_unknown_peer", "pi4_hat150")         # task 0080: the Pi build model (its own fit), one set for the three
OTHER = tuple(n for n in hwprofile.PRESETS if n not in H3 + PI4)
FIRST_BLOCK_TERM_PENDING = True     # h3_streaming: the first-block term (start after the first block, task 0073 item 3b) is added when the TX path streams


def test_prep_s_is_back_to_the_sensing_value_and_only_h3_has_a_build_model():
    """(task 0080: and the pi4 presets, with the Pi fit)"""
    assert set(hwprofile.PRESETS) == set(H3) | set(PI4) | set(OTHER)
    for n, p in hwprofile.PRESETS.items():
        assert p.prep_s == 0.010, n
        assert p.has_build_model == (n in H3 + PI4), n
        if n in OTHER:
            assert (p.build_t0_s, p.build_t1_s_per_bit, p.build_t2_s_per_symbol) == (0.0, 0.0, (0.0, 0.0, 0.0))
            assert p.build_s(10, 0, 7936) == 0.0 and p.start_delay_s(10, 0, 7936) == 0.010


def test_one_build_kernel_one_coefficient_set():
    for group, ref in ((H3, hwprofile.H3_BATCH_NEON), (PI4, hwprofile.PI4_BATCH_NEON)):      # one set per board (task 0080)
        for n in group:
            p = hwprofile.load(n)
            assert (p.build_t0_s, p.build_t1_s_per_bit, p.build_t2_s_per_symbol) == (ref.build_t0_s, ref.build_t1_s_per_bit, ref.build_t2_s_per_symbol)


def test_first_block_term_is_pending_for_the_streaming_preset():
    """Marker: when render_block streams, h3_streaming gets a first-block term and this test is changed with it."""
    assert FIRST_BLOCK_TERM_PENDING
    assert hwprofile.H3_STREAMING.build_s(10, 0, 7936) == hwprofile.H3_BATCH_NEON.build_s(10, 0, 7936) > 0.030


def test_144_exchange_hash_unchanged_for_the_old_presets():
    out = []
    for hw in ("protocol", "hackrf", "sdr-dev", "sdr-dev-stamped"):
        for d in (0.0, 0.01, 0.045, 0.0595, 0.09, 0.5):
            for sc in SCRIPTS:
                b, _ = make_burst()
                o = run_exchange(b, 1.0, Script(**sc), min_ack_delay_s=d, hw=hwprofile.load(hw))
                out.append((hw, d, o.t_end, o.t_deliver, o.air_s, o.bursts, o.ack_bursts, o.result.status))
    assert len(out) == 144 and hashlib.sha256(repr(out).encode()).hexdigest() == GOLDEN_SWEEP


def test_rule_a_does_not_see_the_build_time():
    """run_exchange (ACK path, time-out rule A) is the same with and without a build model: the build is before the sender's own burst."""
    b, _ = make_burst()
    h = hwprofile.H3_BATCH_NEON
    no = replace(h, build_t0_s=0.0, build_t1_s_per_bit=0.0, build_t2_s_per_symbol=(0.0, 0.0, 0.0))
    assert h.ack_timeout_for(b) == no.ack_timeout_for(b)
    a, c = run_exchange(b, 1.0, Script(), hw=h), run_exchange(b, 1.0, Script(), hw=no)
    assert (a.t_end, a.t_deliver, a.air_s) == (c.t_end, c.t_deliver, c.air_s)


def test_fit_reproduces_the_profile_constants_and_the_board():
    """The profile constants are the full-model fit of both passes of tx_board_0075 (264 rows), rounded to 5 significant digits."""
    f = M.fit()
    h = hwprofile.H3_BATCH_NEON
    assert len(f["rows"]) == 264
    assert f["t0"] == pytest.approx(h.build_t0_s, rel=1e-4)
    assert f["t1"] == pytest.approx(h.build_t1_s_per_bit, rel=1e-4)
    assert f["t2"] == pytest.approx(h.build_t2_s_per_symbol, rel=1e-4)
    res = M.residuals(h)
    assert max(abs(r["rel"]) for r in res) < 0.09                          # report: largest 8.8 % (2048 B, rate 2, mode 7)
    assert (sum(r["rel"] ** 2 for r in res) / len(res)) ** 0.5 < 0.03     # report: rms 2.7 %
    assert max(abs(r["abs_ms"]) for r in res if r["bytes"] == 64) < 0.2   # small bursts: 0.16 ms at most
    for t in M.residual_table(res):
        assert t["max_rel"] < 0.09 and (t["bytes"] != 7936 or t["max_rel"] < 0.025)


def test_first_fit_of_item_1_is_kept_for_history_and_was_wrong_for_small_bursts():
    f1, h = M.fit_item1(), hwprofile.H3_BATCH_NEON
    assert f1["t0"] == 0.0 and f1["t1"] == pytest.approx(1.077e-7, rel=1e-3)
    old = hwprofile.replace(h, build_t0_s=f1["t0"], build_t1_s_per_bit=f1["t1"], build_t2_s_per_symbol=f1["t2"])
    worst = max(abs(r["rel"]) for r in M.residuals(old) if r["bytes"] == 64)
    assert worst > 0.5                                                    # 0.33 against 2.0 ms at 64 B (about -83 %)


def test_per_mode_build_against_the_board_and_against_0073():
    h = hwprofile.H3_BATCH_NEON
    for mode, n in ((10, 7936), (10, 2048), (0, 7936), (0, 2048)):
        # the 0073 per-mode build was an estimate (linear in symbols, t0 = 0); the measured 2048 B build is up to 1.4 ms longer
        assert h.build_s(mode, 0, n) == pytest.approx(T.build_s(mode, 0, n), abs=0.0015)
    row = next(r for r in M.fit()["rows"] if (r["mode"], r["bytes"], r["rate"], r["pass"]) == (10, 2048, 0, 1))
    assert 1e3 * h.build_s(10, 0, 2048) == pytest.approx(row["board_ms"], rel=0.03)


def test_radiolink_start_delay_is_prep_s_plus_build_and_nothing_else_moves():
    """Same h3 profile with and without the build coefficients: the exchange ends exactly build_s later (the ACK path and the burst are unchanged)."""
    h = hwprofile.H3_BATCH_NEON
    no = replace(h, build_t0_s=0.0, build_t1_s_per_bit=0.0, build_t2_s_per_symbol=(0.0, 0.0, 0.0))

    def one(hw):
        a, b = radio_pair(hw=hw, fd_hz=0, mode=10, rate=0)
        a.send_native("OE3BBB", b"x" * 2000, done=lambda r: None)
        a.medium.advance(a.agg.oldest_t() + a.medium.prep_s + 100.0)
        return a.medium.busy_until, a.medium.prep_s
    (t_new, p_new), (t_old, p_old) = one(h), one(no)
    assert p_new == p_old == 0.010
    assert h.build_s(10, 0, 2000) < t_new - t_old < h.build_s(10, 0, 2100)       # n_user of the burst = the message plus the native framing


def test_table_reproduces_the_0073_batch_column():
    """Clean cells: loss against prep10 with the board-fitted model: -3.77 / -0.94 / -1.73 kbit/s conservative (300 exchanges, within 0.05). The 0073 batch column (-3.71 / -0.94 /
    -1.50, estimated per-mode builds) differs by 0.06 / 0.00 / 0.23 kbit/s: the measured 2048 B build is 1.2 ms longer than the 0073 estimate. ALPINE: model vs batch variant on the same seed."""
    # task 0088: -3.77 / -0.94 / -1.73 before (header counted twice; the same fixed time loss on a shorter exchange)
    for (mode, n), want in (((10, 7936), -4.19), ((0, 7936), -0.97), ((10, 2048), -2.27)):
        base = T.clean_job(("prep10", mode, n, 300))["kbps_cons"]
        got = T.clean_job(("model", mode, n, 300))["kbps_cons"] - base
        assert got == pytest.approx(want, abs=0.05), (mode, n)
    # ALPINE 18 dB: the closed-loop path of one seed is chaotic against a start delay change of 0.3 ms (4-seed cells differ by 0.4 kbit/s between runs), so the check is the
    # mean start delay of the cell (0073 batch: 54.8 / 21.5 ms, model 55.2 / 22.7), not the goodput; the goodput columns of the report use 24 seeds.
    for cap in (7936, 2048):
        m = [T.fade_job(("model", cap, 18.0, 600.0, sd)) for sd in (1, 2)]
        bt = [T.fade_job(("batch", cap, 18.0, 600.0, sd)) for sd in (1, 2)]
        dm, db = (1e3 * sum(x["delay_s"] for x in g) / sum(x["exchanges"] for x in g) for g in (m, bt))
        assert dm == pytest.approx(db, abs=2.0), cap          # model 55.2 / 22.7 ms against batch 54.8 / 21.5 ms (measured small builds are longer)


def test_validation_and_json_roundtrip():
    h = hwprofile.from_dict(hwprofile.H3_BATCH_NEON.to_dict())
    assert h == hwprofile.H3_BATCH_NEON
    with pytest.raises(ValueError):
        hwprofile.from_dict(dict(build_t2_s_per_symbol=[1e-6, 1e-6]))
    with pytest.raises(ValueError):
        hwprofile.from_dict(dict(build_t1_s_per_bit=1.0))
