# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Two-station bench (task 0038 item 3) with the software pair: no hardware."""
import argparse

import numpy as np
import pytest
from scipy.signal import firwin, lfilter

from analysis import link_test as LT
from analysis import two_station_loop as TL
from modem.olla import Olla
from sounder import frame_v1 as V1
from sounder import two_station as TS
from sounder.rx_impair import Dropouts, RxImpair, burst_power

FS = V1.FS


def make_pair(native=100.0, chunk_ms=64.3, hrf_tx_ms=20.0, data_from="a", seed=1):
    bus = TS.FakeBus()
    var = 10 ** (-12 / 10) * (FS / 34e3) / 10 ** (native / 10)
    lime = TS.FakeStation(bus, "lime", var, tx_delay_s=0.012, coupling_db=66.0, seed=seed)
    hrf = TS.FakeStation(bus, "hackrf", var, tx_delay_s=hrf_tx_ms / 1e3, half_duplex=True, tail_s=0.05, rx_restart_s=0.0056,
                         chunk_s=chunk_ms / 1e3, seed=seed + 1)
    pair = TS.StationPair(lime, hrf, data_from, build_rms=-12.0)
    pair.sigma2, pair.floor = {"a": var, "b": var}, {"a": var, "b": var}
    return pair, bus


def test_dropout_profile():
    d = Dropouts(period_s=30, duration_s=3, depth_db=30, start_s=10)
    assert d.gain_db(5) == 0 and d.gain_db(10.5) == -30 and d.gain_db(13.1) == 0 and d.gain_db(40.5) == -30 and d.gain_db(44) == 0
    r = Dropouts(period_s=30, duration_s=4, depth_db=20, start_s=0, ramp_s=1)
    assert r.gain_db(0) == 0 and r.gain_db(0.5) == pytest.approx(-10) and r.gain_db(2) == -20 and r.gain_db(3.5) == pytest.approx(-10)


def synth_window(snr_native=60.0, n=40000):
    """A burst-like window: noise sigma2 (in-band variance per sample) plus a burst of power 10^-1.2 (-12 dBFS)."""
    rng = np.random.default_rng(5)
    p = 10 ** -1.2
    sigma2 = p * (FS / 34e3) / 10 ** (snr_native / 10)
    y = np.sqrt(sigma2 / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    y[8000:32000] += np.sqrt(p) * np.exp(2j * np.pi * rng.random(24000))     # constant-modulus: power exactly p
    return y, p, sigma2


@pytest.mark.parametrize("target", [30.0, 12.0, 6.0])
def test_noise_gives_the_target_snr(target):
    y, p, s2 = synth_window()
    imp = RxImpair(target, seed=3)
    out, st = imp.apply(y, s2, 0.0, "a", s2 * 6.66)
    assert st["burst_found"] and st["native_snr_db"] == pytest.approx(60.0, abs=0.15) and st["eff_snr_db"] == pytest.approx(target, abs=0.01)
    # measured: signal power over the noise power in 34 kHz of the output
    noise = out[:6000]
    meas = 10 * np.log10(p / (np.mean(np.abs(noise) ** 2) * 34e3 / FS))
    assert meas == pytest.approx(target, abs=0.4)


def test_native_and_dropout_keep_noise_constant():
    y, p, s2 = synth_window(snr_native=40.0)
    imp = RxImpair(None, Dropouts(period_s=10, duration_s=3, depth_db=30, start_s=0), seed=3)
    out, st = imp.apply(y, s2, 1.0, "a", s2 * 6.66)           # inside the dropout
    assert st["added_noise_var"] == 0 and st["eff_snr_db"] == pytest.approx(10.0, abs=0.01)
    assert np.mean(np.abs(out[:6000]) ** 2) == pytest.approx(np.mean(np.abs(y[:6000]) ** 2), rel=0.1)   # noise level unchanged
    assert np.mean(np.abs(out[10000:30000]) ** 2) / p == pytest.approx(10 ** -3 + s2 / p, rel=0.3)
    _, st = imp.apply(y, s2, 5.0, "a", s2 * 6.66)
    assert st["gain_db"] == 0 and st["eff_snr_db"] == pytest.approx(40.0, abs=0.01)
    # target above the native SNR: nothing is added
    _, st = RxImpair(50.0).apply(y, s2, 0.0, "a")
    assert st["added_noise_var"] == 0 and st["eff_snr_db"] == pytest.approx(40.0, abs=0.01)


def test_burst_power_without_burst():
    rng = np.random.default_rng(1)
    y = (rng.standard_normal(20000) + 1j * rng.standard_normal(20000)) * 1e-3
    assert burst_power(y, 2e-6) is None


def test_decimator_matches_filter_decimate():
    rng = np.random.default_rng(2)
    x = (rng.standard_normal(9 * 5000) + 1j * rng.standard_normal(9 * 5000)).astype(np.complex64)
    d = TS._Decimator(9)
    parts = [d(x[i:j]) for i, j in ((0, 1000), (1000, 1007), (1007, 20000), (20000, len(x)))]
    y = np.concatenate(parts)
    ref = lfilter(firwin(24 * 9 + 1, 0.8 / 9), 1.0, x)[0::9]
    assert len(y) == len(ref) and np.allclose(y, ref, atol=1e-5)


def test_segments_and_gap():
    rng = np.random.default_rng(1)
    n = int(0.6 * FS)
    y = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * 1e-4
    a0, a1, b0, b1 = int(0.05 * FS), int(0.09 * FS), int(0.19 * FS), int(0.25 * FS)
    y[a0:a1] += 0.01
    y[b0:b1] += 0.1
    gap, seg = TL.gap_between(y, 2e-8)
    assert len(seg) == 2 and gap == pytest.approx((b0 - a1) / FS, abs=0.002)
    # carrier leakage before the second burst (HackRF TX on, no data yet): the gap is to the burst proper, carrier_gap_s to the leak
    y2 = y.copy()
    y2[b0 - int(0.05 * FS):b0] += 0.01
    gap2, seg2 = TL.gap_between(y2, 2e-8)
    assert gap2 == pytest.approx((b0 - a1) / FS, abs=0.002) and seg2[1]["carrier_gap_s"] == pytest.approx((b0 - a1) / FS - 0.05, abs=0.003)
    assert TL.gap_between(y[:a1 + 100], 2e-8)[0] is None


def test_noise_floor_measurement_on_fake():
    pair, _ = make_pair(native=60.0)
    sig, full = TS.measure_noise(pair.st["a"], 0.5)
    var = 10 ** (-12 / 10) * (FS / 34e3) / 10 ** 6
    assert sig == pytest.approx(var, rel=0.1) and full == pytest.approx(var, rel=0.1)


@pytest.mark.parametrize("direction", ["a2b", "b2a"])
def test_link_over_the_fake_pair(direction):
    pair, bus = make_pair(native=60.0, data_from="a" if direction == "a2b" else "b")
    pair.impair = RxImpair(None)
    link = LT.Link(pair, Olla(), 512, -12.0, None)
    LT.calibrate(link)
    rows = link.run(1e9, max_exchanges=4)
    assert all(r["header_rx"] and r["ack_rx"] and r["cw_ok"] == r["cw_total"] for r in rows)
    assert [r["seq"] for r in rows] == [0, 1, 2, 3]
    by = {}
    for b in pair.bursts:
        by.setdefault(b["kind"], []).append(b)
    assert len(by["data"]) == 4 and len(by["ack"]) == 4
    d, a = by["data"][-1], by["ack"][-1]
    if direction == "a2b":
        assert (d["sender"], d["receiver"], a["sender"]) == ("lime", "hackrf", "hackrf")
    else:
        assert (d["sender"], d["receiver"], a["sender"]) == ("hackrf", "lime", "lime")
    for b in (d, a):
        assert b["found_index"] > b["rx_index_call"] and 0.0 < b["latency_s"] < 0.2 and b["impair"]["native_snr_db"] == pytest.approx(60, abs=1.5)
        assert "t_api" in b and "t_first_write" in b
    waits = [b["wait_receiver_ready_s"] for b in pair.bursts if b["receiver"] == "hackrf"]
    assert max(waits) < 0.12


def test_pair_waits_for_the_hackrf_stream():
    pair, bus = make_pair(native=100.0)
    pair.impair = None
    x, _ = V1.build_burst(V1.Header(type=V1.TYPE_ACK, source="OE3TEC", seq=1), None, None, V1.BASE_RATE, -12.0)
    pair.tx(x, {"kind": "ack", "seq": 1})                   # a2b: the ACK is sent by the HackRF (its RX stops)
    assert not pair.st["b"].rx_ready()
    pair.tx(x, {"kind": "data", "seq": 2})                   # data towards the HackRF: waits until its stream is back
    log = pair.cur
    assert log["wait_receiver_ready_s"] == pytest.approx(0.02 + len(x) / FS + 0.05 + 0.0056, abs=0.002)
    assert pair.st["b"].rx_ready()
    pair.wait_ready = False
    pair.tx(x, {"kind": "ack", "seq": 3})
    pair.tx(x, {"kind": "data", "seq": 4})                   # no waiting: the burst falls into the blind period and is lost
    assert pair.cur["wait_receiver_ready_s"] == 0.0


def test_dropout_and_snr_cell(tmp_path):
    pair, _ = make_pair(native=60.0)
    a = argparse.Namespace(seed=1, burst=512, callsign="OE3TEC", protocol_s=3.0, max_exchanges=14, max_wall=60.0, verbose=False)
    drop = {"duration_s": 0.5, "period_s": 1.5, "depth_db": 35.0, "start_s": 0.5, "ramp_s": 0.0}
    s = TL.run_cell(pair, "a2b", "20", drop, "c", a, tmp_path, log=lambda *x: None)
    assert s["exchanges"] >= 5 and s["eff_snr_db"]["median"] == pytest.approx(20.0, abs=0.1) and s["bursts_in_dropout"] > 0
    assert s["dropout_rule"] == "c" and (tmp_path / "exchanges_a2b_snr20_drop_c.csv").exists()
    assert s["no_feedback_fraction"] > 0                  # 35 dB fade at 20 dB SNR: header lost


def test_turnaround_on_the_fake_pair(monkeypatch):
    # the ACK-catch timing depends on the decode time: the 5-point clock grid (default since task 0047) decodes about 20 ms faster,
    # which puts the Lime's ACK at the fake HackRF's RX restart (test_turnaround_ack_margin); this test keeps the full grid's timing
    monkeypatch.setattr(TL.rx_v1, "SFO_GRID", "full")
    pair, _ = make_pair(native=100.0, chunk_ms=64.3, hrf_tx_ms=20.0)
    rows, s = TL.run_turnaround(pair, "a2b", 3, 60, "OE3TEC", log=lambda *x: None)
    assert s["measured"] == 3 and s["decoded"] == 3
    # HackRF responder: 3 ms hold + up to one 64 ms chunk + decode + 20 ms switch / TX start
    for r in rows:
        assert 0.02 + 0.003 < r["gap_s"] < 0.003 + 0.0643 + 0.02 + r["decode_s"] + 0.03
    rows, s = TL.run_turnaround(pair, "b2a", 3, 60, "OE3TEC", log=lambda *x: None)
    assert s["measured"] == 3
    for r in rows:                                          # Lime responder: hold + decode + 12 ms queue (chunk 0)
        assert r["gap_s"] == pytest.approx(0.003 + r["decode_s"] + 0.012, abs=0.006)
        assert r["ack_caught"]                              # fake restart: 5.6 ms + 50 ms tail, the ACK comes later


def test_power_limits_refused():
    a = argparse.Namespace(lime_dbm=-9.0, hackrf_dbm=-35.0, hackrf_amp=False, hackrf_max_vga=30)
    with pytest.raises(SystemExit):
        TL.hw_settings(a)
    a.lime_dbm, a.hackrf_dbm = -20.0, -5.0
    with pytest.raises(SystemExit):
        TL.hw_settings(a)
    a.hackrf_dbm = -35.0
    lime, hrf = TL.hw_settings(a)
    assert hrf["amp"] is False and hrf["vga"] <= 30 and lime["lime_dbm"] == pytest.approx(-20.0, abs=0.1)


def test_turnaround_ack_margin():
    """Task 0047: with the default grid the HackRF sender catches the ACK whenever it starts at least 5 ms after its RX restart."""
    pair, _ = make_pair(native=100.0, chunk_ms=64.3, hrf_tx_ms=20.0)
    rows, s = TL.run_turnaround(pair, "b2a", 3, 60, "OE3TEC", log=lambda *x: None)
    assert s["measured"] == 3
    for r in rows:
        assert r["ack_margin_s"] is not None and r["ack_margin_s"] > -0.01
        if r["ack_margin_s"] > 0.005:
            assert r["ack_caught"]


def test_min_ack_delay_protects_the_hackrf_sender(monkeypatch):
    """Task 0047: a fast receiver (5-point clock grid) answers into the blind period of a half-duplex HackRF sender; the minimum ACK delay
    (end of the data burst -> start of the ACK) = tail + restart + 5 ms of the fake puts every ACK after its RX restart."""
    monkeypatch.setattr(TL.rx_v1, "SFO_GRID", "proposal")
    monkeypatch.setattr(TL, "DECODE_S", 0.002)                  # a fast receiver, independent of this PC's speed
    pair, _ = make_pair(native=100.0, chunk_ms=64.3, hrf_tx_ms=20.0)
    rows0, s0 = TL.run_turnaround(pair, "b2a", 4, 60, "OE3TEC", log=lambda *x: None)
    assert s0["measured"] == 4
    assert min(r["ack_margin_s"] for r in rows0) < 0.002          # delay 0: the ACK starts at (or before) the HackRF RX restart: the reason for the setting
    delay = 0.050 + 0.0056 + 0.005
    pair, _ = make_pair(native=100.0, chunk_ms=64.3, hrf_tx_ms=20.0)
    rows, s = TL.run_turnaround(pair, "b2a", 4, 60, "OE3TEC", log=lambda *x: None, min_ack_delay_s=delay)
    assert s["measured"] == 4 and s["decoded"] == 4
    for r in rows:
        assert r["ack_hold_s"] > 0 and r["ack_margin_s"] >= 0.004 and r["ack_caught"]
    assert s["ack_caught"] == 4
