# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sim/tnc_aggregate.py (task 0037 item 4): airtime against build_burst, packing, loss model, aggregator rules, AX.25 transfer model."""
import math

import numpy as np
import pytest

from sim import tnc_aggregate as T
from sounder import frame_v1 as F


@pytest.mark.parametrize("n,mode,rate", [(100, 0, 0), (1000, 6, 0), (496, 10, 1), (700, 3, 2)])
def test_burst_air_time_matches_build_burst(n, mode, rate):
    x, info = F.build_burst(F.Header(), bytes(n), mode=mode, symbol_rate=F.PAYLOAD_RATES[rate])
    assert T.burst_s(n, mode, rate) == pytest.approx(info["durations_ms"]["burst"] / 1e3, abs=0.003)


def test_header_only_ack_and_exchange_overhead():
    x, info = F.build_burst(F.Header(type=F.TYPE_ACK), None)
    assert T.ACK_S == pytest.approx(info["durations_ms"]["burst"] / 1e3, abs=0.003)
    assert 0.034 < T.ACK_S < 0.043
    hdr = (F.PREAMBLE_LEN + T.HDR_SYMS) / F.BASE_RATE
    # task 0088: one exchange definition, exact burst + TA + ACK; the former 90 ms (ADR 0016) = header + ACK (2.3 ms tail) + TA, the protocol time
    # without the payload symbols, never added to a burst
    assert T.TA_S + T.ACK_S == T.EXCHANGE_OVERHEAD_S == pytest.approx(0.0532124, abs=1e-7)
    assert hdr + (hdr + 0.0023) + T.TA_S == pytest.approx(0.090, abs=1e-9)


def test_loss_model_anchor_points():
    assert T.cw_per(10.0, 10.0) == pytest.approx(0.1)
    assert T.cw_per(10.0, 12.0) < 0.01 < T.cw_per(10.0, 9.0)
    for p in (0.02, 0.05, 0.1, 0.3):
        m = T.margin_for_cw_per(p)
        assert T.cw_per(10.0, 10.0 + m) == pytest.approx(p)
    o = T.opt_by(6, 0)
    assert T.cw_per(o.threshold_db, T.esn0(T.snr_for_cw_per(o, 0.05), o.symbol_rate)) == pytest.approx(0.05)


@pytest.mark.parametrize("pack", ["straddle", "offset", "nostraddle"])
def test_layout_spans(pack):
    lens = [272] * 4 + [15, 15, 100]
    n_user, spans = T.layout(lens, pack)
    sizes = T.codeword_user_sizes(n_user)
    assert len(spans) == len(lens) and sum(sizes) == n_user
    assert max(c for sp in spans for c in sp) < len(sizes)
    assert all(sp == tuple(sorted(sp)) for sp in spans)
    assert n_user >= sum(lens) + 2 * len(lens)
    if pack == "nostraddle":
        assert all(len(sp) == 1 for sp in spans)
        assert len({s for s in sizes}) <= 2                         # codewords of equal size
    if pack == "offset":
        assert n_user == sum(lens) + 2 * len(lens) + 2 * len(sizes)


def test_layout_single_frame_one_codeword_and_straddle_crosses():
    n_user, spans = T.layout([330], "straddle")
    assert n_user == 332 and spans == [(0,)]
    _, spans = T.layout([330, 330], "straddle")
    assert spans == [(0,), (1,)] or spans[1] == (1,)
    _, spans = T.layout([300, 200, 300], "straddle")
    assert spans[0] == (0,) and spans[1] == (0, 1)
    _, spans = T.layout([330, 330], "nostraddle")
    assert spans == [(0,), (1,)]


def test_survivors_rules():
    spans = [(0,), (0, 1), (2,)]
    assert T.survivors(spans, {0, 1, 2}, "all", 3) == [0, 1, 2]
    assert T.survivors(spans, {0, 2}, "all", 3) == []
    assert T.survivors(spans, {0, 2}, "part", 3) == [0, 2]


def _qf(t, n, hop, kind="I"):
    return T.QF(t, n, hop, kind)


def test_select_same_hop_order_priority_and_broadcast():
    sim = T.Sim(T.P(agg=True), 1)
    stn = sim.st["A"]
    stn.queue = [_qf(0, 100, "h1"), _qf(0, 100, "h2"), _qf(0, 100, "h1"), _qf(0, 80, "x", "UI"), _qf(0, 15, "h2", "RR"), _qf(0, 90, "h1")]
    key, take = sim._select(stn)
    assert key == "h2"                                   # urgent hop first
    assert [f.hop for f in take] == ["h2", "h2"]         # same hop only, queue order kept
    sim.p.prio = False
    key, take = sim._select(stn)
    assert key == "h1" and [f.n for f in take] == [100, 100, 90]
    stn.queue = [_qf(0, 80, "x", "UI"), _qf(0, 100, "h1"), _qf(0, 60, "y", "UI")]
    key, take = sim._select(stn)
    assert key == T.BCAST and [f.n for f in take] == [80, 60]          # broadcasts together, never with unicast
    sim.p.agg = False
    assert len(sim._select(stn)[1]) == 1


def test_select_limits():
    sim = T.Sim(T.P(agg=True, max_bytes=700), 1)
    sim.st["A"].queue = [_qf(0, 272, "h") for _ in range(5)]
    assert len(sim._select(sim.st["A"])[1]) == 2         # 2 x 274 = 548 <= 700 < 822
    sim = T.Sim(T.P(agg=True, max_air_s=0.2, snr34=2.0, lossless=True), 1)
    sim.st["A"].queue = [_qf(0, 272, "h") for _ in range(5)]
    assert len(sim._select(sim.st["A"])[1]) == 1         # slow mode: one frame already exceeds the cap, still sent


def test_modes_never_mixed_between_hops_in_one_burst():
    ev = [dict(t_s=0.0, dir="tx", type="I", sub="", len=100, hop="a" if i % 2 else "b", peer="a") for i in range(10)]
    r = T.replay(ev, T.P(hop_snr={"a": 28.0, "b": 4.0}, lossless=True))
    assert r["bursts"] == 2 and r["frames_per_burst_max"] == 5


def test_lossless_transfer_agg_beats_single():
    base = dict(lossless=True, t2=0.1, window=4, total_bytes=8192)
    a = T.transfer(T.P(**base, **T.VARIANTS["agg"]), 1)
    s = T.transfer(T.P(**base, **T.VARIANTS["single"]), 1)
    assert a["done"] and s["done"]
    assert a["bursts"] < s["bursts"] and a["goodput_bps"] > s["goodput_bps"]
    assert a["t1_timeouts"] == 0 and a["retx_frames"] == 0
    assert T.transfer(T.P(**base, **T.VARIANTS["agg"]), 1) == a          # deterministic


def test_t2_dominates_small_window():
    fast = T.transfer(T.P(lossless=True, t2=0.05, window=1, total_bytes=4096), 1)
    slow = T.transfer(T.P(lossless=True, t2=1.5, window=1, total_bytes=4096), 1)
    assert fast["goodput_bps"] > 5 * slow["goodput_bps"]


def test_radio_ack_costs_ack_bursts_and_recovers_loss():
    base = dict(t2=0.1, window=4, total_bytes=8192, force=(6, 0), t1_min=3.0)
    o = T.opt_by(6, 0)
    snr = T.snr_for_cw_per(o, 0.2)
    plain = [T.transfer(T.P(snr34=snr, **base, **T.VARIANTS["agg"]), s) for s in range(6)]
    rack = [T.transfer(T.P(snr34=snr, **base, **T.VARIANTS["agg+rack"]), s) for s in range(6)]
    assert all(r["done"] for r in rack)
    assert np.mean([r["t1_timeouts"] for r in rack]) < np.mean([r["t1_timeouts"] for r in plain])
    assert np.mean([r["goodput_bps"] for r in rack]) > np.mean([r["goodput_bps"] for r in plain])
    assert all(r["ack_bursts"] > 0 for r in rack) and all(r["ack_bursts"] == 0 for r in plain)


def test_replay_counts_and_urgent_priority():
    ev = [dict(t_s=0.0 + 0.001 * i, dir="tx", type="I", sub="", len=272, hop="slow", peer="slow") for i in range(8)]
    ev.append(dict(t_s=0.05, dir="tx", type="S", sub="RR", len=15, hop="fast", peer="fast"))
    ev.append(dict(t_s=0.0, dir="rx", type="I", sub="", len=272, hop="slow", peer="slow"))      # rx events are ignored
    kw = dict(hop_snr={"slow": 2.0, "fast": 28.0}, lossless=True)
    s = T.replay(ev, T.P(agg=False, prio=False, **kw))
    p = T.replay(ev, T.P(agg=False, prio=True, **kw))
    assert s["frames"] == 9 and s["bursts"] == 9
    assert p["lat_hop"]["fast"]["mean_s"] < s["lat_hop"]["fast"]["mean_s"] / 3
    cap = T.replay(ev, T.P(agg=True, prio=True, max_air_s=0.5, **kw))
    big = T.replay(ev, T.P(agg=True, prio=True, **kw))
    assert cap["lat_hop"]["fast"]["mean_s"] < big["lat_hop"]["fast"]["mean_s"]


def test_isolated_frame_latency_independent_of_aggregation():
    rows = T.isolated_latency()
    for r in rows:
        if r["agg"]:
            other = [x for x in rows if not x["agg"] and x["snr34"] == r["snr34"] and x["frame_bytes"] == r["frame_bytes"]][0]
            assert other["latency_s"] == pytest.approx(r["latency_s"])


def test_option_selection_and_mean_rows():
    assert T.option_for(28.0, 3.0).mode == 10 and T.option_for(2.0, 3.0) == T.BASE
    rows = [dict(a=1, x=1.0), dict(a=1, x=3.0), dict(a=2, x=5.0)]
    out = T.mean_rows(rows, ["a"], ["x"])
    assert {r["a"]: r["x"] for r in out} == {1: 2.0, 2: 5.0}


def test_main_quick_writes_results(tmp_path):
    R = T.main(["--quick", "--jobs", "2", "--out", str(tmp_path)])
    assert (tmp_path / "results.json").exists() and (tmp_path / "results.md").exists()
    assert R["constants"]["turnaround_s"] > 0 and R["E3_replay"] and R["E2_loss"]
