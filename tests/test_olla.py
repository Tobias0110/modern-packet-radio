# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""OLLA rate controller (ADR 0016, task 0011 part 3): options, selection, margin loop, fallback, equivalence with sim/ratecontrol.py."""
import importlib
import sys

import numpy as np
import pytest

from analysis.v1_sweep import DESIGN_DB
from modem import fec, olla
from modem.olla import Olla, design_options, sim_options, snr34_from_report
from sounder import frame_v1 as V1

REPO = olla.REPO


def test_design_options_and_rates():
    assert olla.DESIGN_DB == DESIGN_DB
    o = design_options()
    assert len(o) == 33 and olla.RATES == tuple(V1.PAYLOAD_RATES)
    assert [x.rate for x in o] == [0] * 11 + [1] * 11 + [2] * 11
    top = o[10]
    assert (top.name, top.threshold_db, top.bps) == ("64-QAM 5/6 @ 28.30 k", 20.8, 5.0) and top.info_rate == pytest.approx(141_500)
    assert min(o, key=lambda x: x.info_rate).info_rate == pytest.approx(7075 * 1.0)


def test_selection_follows_snr_and_halving_rule():
    c = Olla(margin=0.0)
    assert c.choose() == c.base and c.base.mode == 0 and c.base.symbol_rate == 7075       # no report yet
    c.est = 40.0
    assert c.choose().name == "64-QAM 5/6 @ 28.30 k"
    # Es/N0 at 28.3 k = snr34 + 0.8 dB: 64-QAM 5/6 needs 20.8 -> 20.0 dB snr34; just below, 64-QAM 3/4 (19.5) is next
    c.est = 19.9
    assert c.choose().name == "64-QAM 3/4 @ 28.30 k"
    # below the 28.3 k thresholds the slower rates take over: +3 dB Es/N0 per halving
    c.est = 4.6 - 0.8 - 0.05
    o = c.choose()
    assert o.symbol_rate < 28300 and o.info_rate > 14150   # slower symbol rate, better than QPSK 1/2 at 14.15 k
    c.est = -5.0
    assert c.choose() == c.base                      # nothing usable: base mode (QPSK 1/2 at 7.075 k)
    c.est = 4.6 - 10 * np.log10(34e3 / 7075) + 0.01  # base threshold reached at 7.075 k
    assert c.choose() == c.base and c.usable(c.base)
    assert c.choose().info_rate == 7075
    # information rate ordering: the choice is the usable option with the highest rate
    for e in (3.0, 8.0, 12.0, 18.0, 24.0):
        c.est = e
        best = max((x for x in c.options if c.usable(x)), key=lambda x: x.info_rate, default=c.base)
        assert c.choose().info_rate == best.info_rate


def test_margin_loop_and_clipping():
    c = Olla()
    assert c.margin == 1.0
    c.update(True, [False], snr34_db=20.0)
    assert c.margin == pytest.approx(1.3) and c.est == 20.0
    c.update(True, [True] * 10, snr34_db=10.0)
    assert c.margin == pytest.approx(1.3 - 0.33) and c.est == pytest.approx(15.0)   # alpha 0.5
    c.update(True, [False] * 100)
    assert c.margin == 12.0
    c.update(True, [True] * 1000)
    assert c.margin == -2.0
    # equilibrium: one failure per ~9 successes (10 % codeword error) keeps the margin
    c = Olla(margin=3.0)
    for _ in range(20):
        c.update(True, [False] + [True] * 9)
    assert c.margin == pytest.approx(3.0 + 20 * (0.3 - 9 * 0.033))


def test_report_conversion_and_option_usage():
    used = design_options()[0]                      # 28.3 k
    assert snr34_from_report(20.0, used) == pytest.approx(20.0 - 0.8, abs=0.01)
    slow = design_options()[22]                     # 7.075 k
    assert snr34_from_report(20.0, slow) == pytest.approx(20.0 - 6.82, abs=0.01)
    c = Olla()
    c.update(True, [True], sinr_db=20.0, used=slow)
    assert c.est == pytest.approx(13.18, abs=0.01)
    c.update(True, [True], sinr_db=None, used=slow)  # report byte 255: estimate unchanged
    assert c.est == pytest.approx(13.18, abs=0.01)


def test_lost_ack_fallback():
    c = Olla()
    c.update(True, [True] * 4, snr34_db=40.0)
    assert c.choose().name == "64-QAM 5/6 @ 28.30 k"
    m = c.margin
    c.update(False)
    assert c.margin == pytest.approx(m + 1.0) and c.lost == 1 and c.est == 40.0
    assert c.choose().name != c.base.name                      # one lost ACK: repeat in the controller's mode
    c.update(False)
    assert c.choose() == c.base                                # two lost: base mode
    c.update(True, [True], snr34_db=40.0)
    assert c.lost == 0 and c.choose() != c.base
    c = Olla(min_snr_db=17.0)
    c.update(True, [True], snr34_db=15.0)
    assert c.choose() == c.base


# ---------------------------------------------------------------- equivalence with sim/ratecontrol.py
@pytest.fixture(scope="module")
def rc():
    import os
    old = os.getcwd()
    os.chdir(REPO / "sim")
    sys.path.insert(0, str(REPO / "sim"))
    try:
        mod = importlib.import_module("ratecontrol")
    finally:
        os.chdir(old)
    yield mod
    sys.path.remove(str(REPO / "sim"))


def drive(rc, snr_peak, fd, B, T, seed, lower_db=0.0, **olla_kw):
    """sim.ratecontrol.run(strategy 'olla') with the decisions and feedback of modem.olla.Olla (same random draws)."""
    base = next(o for o in sim_options(lower_db=lower_db) if o.mode == 0 and o.symbol_rate == rc.BASE_RS)
    ctrl = Olla(sim_options(lower_db=lower_db), base=base, margin=1.0, **olla_kw)
    lut = {(fec.mode(m["key"])["id"], rs): (m, rs) for m, rs in rc.OPTIONS}
    rng = np.random.default_rng(seed)
    tt = np.arange(int(T * rc.FS)) / rc.FS
    g = np.abs(rc.jakes(rng, fd, tt, 1, M=24)[0]) ** 2
    t, good, bursts, cwfail, cwtot, usage = 1.0, 0.0, 0, 0, 0, {}
    while t < T - 2.0:
        o = ctrl.choose()
        opt = lut[(o.mode, o.symbol_rate)]
        usage[(opt[0]["name"], int(opt[1]))] = usage.get((opt[0]["name"], int(opt[1])), 0) + 1
        ph, pers, pack, dt, sizes = rc.eval_burst(opt, B, t, snr_peak, g)
        hdr_ok = rng.random() > ph
        ok = [hdr_ok and (rng.random() > p) for p in pers]
        cwtot += len(ok)
        cwfail += sum(1 for x in ok if not x)
        good += sum(s for s, x in zip(sizes, ok) if x)
        ack_ok = hdr_ok and (rng.random() > pack)
        if ack_ok:
            m = opt[0]
            g_eff_db = rc.eesm_db(10 ** ((snr_peak - rc.PAPR[m["mod"]]) / 10) * rc.window(g, t, dt - rc.ACK_S - 2 * rc.TURN - rc.GAP),
                                  rc.ab[m["mod"]]["beta"])
            rep = g_eff_db + rc.PAPR[m["mod"]] + rng.normal(0, 1.0)
            ctrl.update(True, ok, snr34_db=rep)
        else:
            ctrl.update(False)
        t += dt
        bursts += 1
    return dict(goodput_kbps=good * 8 / (t - 1.0) / 1e3, cw_per=cwfail / max(cwtot, 1), bursts=bursts, margin=ctrl.margin, usage=usage)


@pytest.mark.parametrize("snr,fd,B", [(25.0, 5.0, 2048), (12.0, 13.4, 512), (35.0, 0.5, 4096)])
def test_reproduces_sim_ratecontrol(rc, snr, fd, B):
    rc.set_base(14150)
    ref = rc.run(snr, fd, B, "olla", 60.0, seed=3)
    got = drive(rc, snr, fd, B, 60.0, seed=3)
    assert got["bursts"] == ref["bursts"] and got["goodput_kbps"] == pytest.approx(ref["goodput_kbps"])
    assert got["cw_per"] == pytest.approx(ref["cw_per"]) and got["margin"] == pytest.approx(ref["margin"])
    assert got["usage"] == ref["usage"]


# ---------------------------------------------------------------- lower_db candidate (task 0032)
def test_lower_db_options_and_controller():
    base = design_options()
    assert design_options(lower_db=0.0) == base and Olla(lower_db=0.0).options == base
    low = design_options(lower_db=1.0)
    assert len(low) == len(base)
    assert [(a.mode, a.rate, a.bps) for a in low] == [(a.mode, a.rate, a.bps) for a in base]
    assert all(l.threshold_db == pytest.approx(b.threshold_db - 1.0, abs=1e-12) for l, b in zip(low, base))
    assert Olla(lower_db=1.0).options == low
    assert all(l.threshold_db == pytest.approx(b.threshold_db - 0.5) for l, b in zip(sim_options(lower_db=0.5), sim_options()))


@pytest.mark.parametrize("lower", [0.0, 1.0])
def test_lower_db_in_sim_ratecontrol(rc, lower):
    rc.set_base(14150)
    ref = rc.run(25.0, 5.0, 2048, "olla", 60.0, seed=3)
    assert ref["lower_db"] == 0.0 and ref["rung_low_frac"] is None and ref["mode_changes_per_min"] >= 0
    got = rc.run(25.0, 5.0, 2048, "olla", 60.0, seed=3, lower_db=lower, rung_metric=True)
    assert got["lower_db"] == lower and 0.0 <= got["rung_low_frac"] <= 1.0
    if lower == 0.0:
        assert got["goodput_kbps"] == ref["goodput_kbps"] and got["usage"] == ref["usage"]    # bit-identical
    else:
        assert got["usage"] != ref["usage"]
    # modem.olla with sim_options(lower_db) takes the same decisions as the sim's inline threshold - lower_db
    d = drive(rc, 25.0, 5.0, 2048, 60.0, 3, lower)
    assert d["usage"] == got["usage"] and d["goodput_kbps"] == pytest.approx(got["goodput_kbps"])


# ---------------------------------------------------------------- dropout-recovery rule (task 0033)
def _dropout_ctrl(rule, **kw):
    c = Olla(dropout_rule=rule, **kw)
    for _ in range(10):                                  # settle: good codewords, margin well above its floor
        c.update(True, [True, True], snr34_db=25.0)
    return c


def test_dropout_rule_default_is_unchanged():
    a, b = Olla(), Olla(dropout_rule="none")
    for c in (a, b):
        for ack in (True, False, False, False, True, True):
            c.update(ack, [True, False], snr34_db=20.0)
    assert a.margin == b.margin and a.est == b.est and Olla().dropout_rule == "none"
    with pytest.raises(ValueError):
        Olla(dropout_rule="x")


def test_dropout_rule_needs_a_run_of_n():
    for rule in ("a", "b", "c"):
        ref, c = _dropout_ctrl("none"), _dropout_ctrl(rule)
        for x in (ref, c):
            x.update(False)                              # a single lost ACK: not a dropout
            x.update(True, [True, True], snr34_db=25.0)
        assert c.margin == pytest.approx(ref.margin)


def test_dropout_rule_b_resets_when_snr_is_back():
    ref, c = _dropout_ctrl("none"), _dropout_ctrl("b")
    pre = c.margin
    for x in (ref, c):
        for _ in range(8):
            x.update(False)
    assert c.margin == pytest.approx(pre + 8) and c.lost == 8
    ref.update(True, [True, True], snr34_db=24.0)
    c.update(True, [True, True], snr34_db=24.0)          # within 3 dB of 25
    assert c.margin == pytest.approx(pre - 2 * c.down) and ref.margin > pre + 7
    c2 = _dropout_ctrl("b")
    for _ in range(4):
        c2.update(False)
    c2.update(True, [True, True], snr34_db=18.0)         # SNR 7 dB lower: no reset, normal decay
    assert c2.margin == pytest.approx(pre + 4 - 2 * c2.down)


def test_dropout_rule_a_fast_decay_to_pre_run_margin():
    c = _dropout_ctrl("a")
    pre = c.margin
    for _ in range(5):
        c.update(False)
    c.update(True, [True, True], snr34_db=18.0)          # SNR changed: rule a decays anyway
    assert c.margin == pytest.approx(pre + 5 - 1.0)
    for _ in range(10):
        c.update(True, [True, True], snr34_db=18.0)
    assert pre - 12 * c.down - 1e-9 <= c.margin <= pre - 11 * c.down + 1e-9   # 8 fast steps down to pre, then normal for the rest
    m = c.margin
    c.update(True, [True, False], snr34_db=18.0)         # a failed codeword still adds +up
    assert c.margin == pytest.approx(m - c.down + c.up)


def test_dropout_rule_c_is_b_then_a():
    c = _dropout_ctrl("c")
    pre = c.margin
    for _ in range(6):
        c.update(False)
    c.update(True, [True], snr34_db=25.0)
    assert c.margin == pytest.approx(pre - c.down)       # reset branch
    m = c.margin
    for _ in range(6):
        c.update(False)
    c.update(True, [True], snr34_db=10.0)
    assert c.margin == pytest.approx(m + 6 - 0.5)        # fast-decay branch


@pytest.mark.parametrize("rule", ["none", "a", "b", "c"])
def test_dropout_rule_in_sim_ratecontrol(rc, rule):
    """modem.olla and sim.ratecontrol take the same decisions with the rule; 'none' is bit-identical to the old run()."""
    rc.set_base(14150)
    g = rc.np.ones(int(100 * rc.FS))
    g[int(20 * rc.FS):int(26 * rc.FS)] *= 1e-3             # 30 dB dropout, 6 s
    got = rc.run(25.0, 0.0, 2048, "olla", 60.0, seed=3, g=g, dropout_rule=rule, lost_to_base=2)
    if rule == "none":
        ref = rc.run(25.0, 0.0, 2048, "olla", 60.0, seed=3, g=g, lost_to_base=2)
        assert got["goodput_kbps"] == ref["goodput_kbps"] and got["usage"] == ref["usage"]
    assert got["stale"] > 0
    rng_g = g
    base = next(o for o in sim_options() if o.mode == 0 and o.symbol_rate == rc.BASE_RS)
    ctrl = Olla(sim_options(), base=base, margin=1.0, dropout_rule=rule)
    lut = {(fec.mode(m["key"])["id"], rs): (m, rs) for m, rs in rc.OPTIONS}
    rng = np.random.default_rng(3)
    rng.standard_normal(0)
    # re-drive: same draw order as run(): the channel is given, so the rng is only used for the bursts
    t, good, usage = 1.0, 0.0, {}
    while t < 60.0 - 2.0:
        o = ctrl.choose()
        opt = lut[(o.mode, o.symbol_rate)]
        usage[(opt[0]["name"], int(opt[1]))] = usage.get((opt[0]["name"], int(opt[1])), 0) + 1
        ph, pers, pack, dt, sizes = rc.eval_burst(opt, 2048, t, 25.0, rng_g)
        hdr_ok = rng.random() > ph
        ok = [hdr_ok and (rng.random() > p) for p in pers]
        good += sum(s for s, x in zip(sizes, ok) if x)
        if hdr_ok and (rng.random() > pack):
            m = opt[0]
            rep = rc.eesm_db(10 ** ((25.0 - rc.PAPR[m["mod"]]) / 10) * rc.window(rng_g, t, dt - rc.ACK_S - 2 * rc.TURN - rc.GAP),
                             rc.ab[m["mod"]]["beta"]) + rc.PAPR[m["mod"]] + rng.normal(0, 1.0)
            ctrl.update(True, ok, snr34_db=rep)
        else:
            ctrl.update(False)
        t += dt
    assert usage == got["usage"] and good * 8 / (t - 1.0) / 1e3 == pytest.approx(got["goodput_kbps"])
