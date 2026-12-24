# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Oracle test (task 0040 item 4): the implemented aggregator + radio ACK against the study of task 0037 (sim/tnc_aggregate.py), quick cells.
The full comparison is `python3 -m sim.tnc_aggregator_check` (analysis/results/tnc_aggregator_20261030/results.json, checked below)."""
import json
import os

import numpy as np
import pytest

from sim import tnc_aggregate as T
from sim import tnc_aggregator_check as C
from tnc import trace as tnctrace

BASE = dict(agg=True, rack=True, pack="offset", delivery="part", max_air_s=3.0)


@pytest.mark.parametrize("window,t2", [(4, 0.1), (7, 0.1), (7, 0.5), (1, 0.1)])
def test_lossless_transfer_identical_with_ack_after_every_burst(window, t2):
    p = T.P(**dict(BASE, snr34=28.0, window=window, t2=t2, lossless=True))
    s, i = C.sim_transfer_row(p, 1), C.transfer_impl(p, 1, "all")
    for k in ("goodput_bps", "bursts", "ack_bursts", "mean_frames_per_burst", "duration_s"):
        assert i[k] == pytest.approx(s[k], rel=1e-9), k


def test_lossy_transfer_same_random_stream_same_result():
    o = T.opt_by(6, 0)
    p = T.P(**dict(BASE, snr34=T.snr_for_cw_per(o, 0.10), force=(6, 0), window=4, t2=0.1, t1_min=1.0))
    for seed in (1, 2, 3):
        s, i = C.sim_transfer_row(p, seed), C.transfer_impl(p, seed, "all")
        assert i["goodput_bps"] == pytest.approx(s["goodput_bps"], rel=1e-6)
        assert i["bursts"] == s["bursts"] and i["retries"] == s["retries"] and i["gave_up"] == s["gave_up"]
        assert s["retries"] > 0


def test_design_ack_rule_only_removes_acks_of_single_frame_bursts():
    p = T.P(**dict(BASE, snr34=28.0, window=7, t2=0.1, lossless=True))
    s, d = C.sim_transfer_row(p, 1), C.transfer_impl(p, 1, "aggregated")
    assert d["ack_bursts"] < s["ack_bursts"] and d["bursts"] < s["bursts"]
    assert d["goodput_bps"] >= s["goodput_bps"] * 0.999
    assert d["mean_frames_per_burst"] == pytest.approx(s["mean_frames_per_burst"], rel=0.02)


@pytest.mark.parametrize("name", ["transfer_p256_w7_loss0", "bbs_dialogue", "mixed_two_stations", "aprs_beacons"])
def test_trace_replay_burst_counts_equal(name):
    path = os.path.join(T.REPO, "analysis/results/kiss_synth_20261030", name + ".trace.csv")
    ev = tnctrace.read_trace(path)
    for cap in (3.0, 0.5):
        p = T.P(**dict(BASE, snr34=24.0, lossless=True, max_air_s=cap))
        s, i = T.replay(ev, p, 1), C.replay_impl(ev, p, 1, "all")
        assert i["bursts"] == s["bursts"]
        assert i["air_s"] == pytest.approx(s["air_s"], rel=1e-9)
        assert i["frames_per_burst_mean"] == pytest.approx(s["frames_per_burst_mean"])
        assert i["lat_p95_s"] == pytest.approx(s["lat_p95_s"], abs=1e-9)


def test_committed_comparison_agrees_within_statistics():
    path = os.path.join(T.REPO, "analysis/results/tnc_aggregator_20261030/results.json")
    R = json.load(open(path))
    for name, rows in R["compare"].items():
        for r in (x for x in rows if x["who"] == "all"):
            assert abs(r["ratio"] - 1.0) < 0.01 or abs(r["z"]) < 2.5, (name, r)
    assert np.isfinite([r["ratio"] for r in R["compare"]["loss_goodput"]]).all()
