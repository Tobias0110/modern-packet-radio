# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0053 item 2: the RF-level latency tools (bench/latency_*.py) on synthetic data and the software stations. No radio is opened."""
import argparse
import json
import types

import numpy as np
import pytest

from bench import latency_analyze as LA
from bench import latency_blind as LB
from bench import latency_common as LC
from bench import latency_echo as LE
from bench import latency_ladder as LL
from bench import latency_lime_tx as LT
from sounder import two_station as TS

FS = LC.FS
RNG = np.random.default_rng(3)


def noise(n, var=1e-6):
    return np.sqrt(var / 2) * (RNG.standard_normal(n) + 1j * RNG.standard_normal(n))


def burst_in_noise(n, start, length, level_db=-20.0, var=1e-6, ramp=20):
    y = noise(n, var)
    t = np.arange(length)
    y[start:start + length] += 10 ** (level_db / 20) * LC.ramp_envelope(length, ramp) * np.exp(2j * np.pi * 0.04 * t)
    return y


# ---------------------------------------------------------------------------------------------------------------- detector
def test_detector_edges_and_level():
    y = burst_in_noise(60000, 12345, 9000)
    det = LC.Detector()
    segs = det.find(y, det.floor(y))
    assert len(segs) == 1
    s = segs[0]
    assert abs(s["start"] - 12345) < 25 and abs(s["end"] - (12345 + 9000)) < 25   # ramps of 20 samples
    assert s["level"] == pytest.approx(10 ** -2.0, rel=0.1)
    assert s["run_start"] <= 12345 <= s["run_start"] + det.block


def test_detector_hold_merges_dips_and_min_length_drops_blips():
    y = noise(80000)
    amp = 10 ** (-20 / 20)
    y[10000:20000] += amp
    y[20000:20500] += 0           # dip of 2.2 ms < hold 3 ms
    y[20500:30000] += amp
    y[50000:50400] += amp         # 1.8 ms blip < min_s 5 ms
    det = LC.Detector()
    segs = det.find(y, det.floor(y))
    assert len(segs) == 1 and segs[0]["start"] < 10100 and segs[0]["end"] > 29900


def test_detector_offset_and_carrier_run():
    """HackRF-like: a weak carrier before the burst is part of the run but not of the burst proper (half-level edge)."""
    y = noise(400000, 1e-8)
    y[20000:60000] += 10 ** (-45 / 20)                       # carrier leakage 30 dB below the burst
    y[60000:80000] += 10 ** (-15 / 20)
    det = LC.Detector()
    s = det.find(y, det.floor(y), offset=1000)[0]
    assert abs(s["start"] - 61000) < 10 and s["run_start"] <= 21000 + det.block


def test_stream_detector_rise_fall():
    det = LC.Detector(block_s=0.001, hold_s=0.003)
    sd = LC.StreamDetector(det, 1e-6)
    ev = [sd.push(p) for p in [1e-6] * 3 + [1e-2] * 4 + [1e-6] * 5]
    assert ev.count("rise") == 1 and ev.count("fall") == 1
    assert ev.index("rise") == 3 and ev.index("fall") == 3 + 4 + 2


def test_marker_train_matches_by_intervals():
    x, starts, mn = LC.marker_train(1.0, -12.0, seed=11)
    assert len(starts) > 100 and np.all(np.diff(starts) > mn)
    y = noise(len(x) + 4000, 1e-8)
    y[:len(x)] += x
    det = LB.marker_detector()
    segs = det.find(y, det.floor(y))
    ds = np.array([s["start"] for s in segs])
    assert len(ds) == len(starts) and np.abs(ds - starts).max() < 8
    for k in (0, 17, 80):
        got = LC.match_markers(ds[k:k + 6], starts)
        assert got is not None and got[0] == k
    assert LC.match_markers(ds[5:7], starts) is None                      # too few markers


# ---------------------------------------------------------------------------------------------------------------- step (a): fake Soapy Lime
class _R:
    def __init__(self, ret, flags=0, timeNs=0):
        self.ret, self.flags, self.timeNs = ret, flags, timeNs


class FakeLimeDev:
    """Virtual Lime: the hardware time is the RX sample counter; a written burst appears in the RX stream `pipe_s` after its stamp (honoured)
    or after the call (stamp ignored / none); `reject_time`: time-stamped writes return NOT_SUPPORTED."""

    def __init__(self, pipe_s=0.0035, honour=True, reject_time=False, rx_times=True, hw_time=True):
        self.n, self.pipe, self.honour, self.reject, self.rx_times, self.hw = 0, pipe_s, honour, reject_time, rx_times, hw_time
        self.bursts, self.writes, self.active = [], [], False

    def getStreamMTU(self, s):
        return 4096

    def getHardwareTime(self, what=""):
        if not self.hw:
            raise RuntimeError("not implemented")
        return int(round(self.n / FS * 1e9))

    def activateStream(self, s):
        if s == "tx":
            self.active = True

    def deactivateStream(self, s):
        if s == "tx":
            self.active = False

    def readStream(self, s, bufs, n, flags=0, timeNs=0, timeoutUs=0):
        k = min(n, 4096)
        x = noise(k, 1e-8)
        for st, b in self.bursts:
            lo, hi = max(st, self.n), min(st + len(b), self.n + k)
            if hi > lo:
                x[lo - self.n:hi - self.n] += b[lo - st:hi - st]
        bufs[0][:k] = x
        t = int(round(self.n / FS * 1e9))
        self.n += k
        return _R(k, LT.HAS_TIME if self.rx_times else 0, t)

    def writeStream(self, s, bufs, n, flags=0, timeNs=0, timeoutUs=0):
        assert self.active, "TX stream must be active"
        self.writes.append((flags, timeNs))
        timed = bool(flags & LT.HAS_TIME)
        if timed and self.reject:
            return _R(-5)
        if timed and self.honour:
            st = int(round(timeNs / 1e9 * FS + self.pipe * FS))
        else:
            st = self.n + int(round(self.pipe * FS))
        self.bursts.append((st, np.array(bufs[0][:n])))
        return _R(n)

    def readStreamStatus(self, s, timeoutUs=0):
        return _R(-1)


def probe(**kw):
    dev = FakeLimeDev(**kw)
    soapy = types.SimpleNamespace(SOAPY_SDR_HAS_TIME=LT.HAS_TIME, SOAPY_SDR_END_BURST=LT.END_BURST, SOAPY_SDR_TIMEOUT=-1, SOAPY_SDR_OVERFLOW=-4)
    p = LT.LimeProbe(soapy, dev, "tx", "rx")
    p.read(0.3)
    floor = p.det.floor(np.concatenate([c["x"] for c in p.chunks]))
    return p, dev, floor


BURST = LC.tone_burst(0.02, -12.0)


def test_lime_tx_stamp_and_now_latency():
    p, dev, floor = probe(pipe_s=0.0035)
    metrics, info = LT.run_probe(p, BURST, floor, 4, (100.0,), log=lambda *a: None)
    st = LC.stats(metrics["lime_tx_stamp_lead100ms_hw_s"]["values"])
    nw = LC.stats(metrics["lime_tx_now_hw_s"]["values"])
    assert st["n"] == 4 and nw["n"] == 4 and info["method"] == "hw_time" and not info["fallback"]
    assert st["median"] == pytest.approx(0.0035, abs=0.0004) and st["max"] - st["min"] < 0.0006
    assert nw["median"] == pytest.approx(0.0035, abs=0.001)
    assert any(f & LT.HAS_TIME for f, _ in dev.writes) and all(f & LT.END_BURST for f, _ in dev.writes)
    assert not dev.active                                           # TX stream stopped after every burst
    host = LC.stats(metrics["lime_tx_stamp_lead100ms_host_s"]["values"])
    assert host["n"] == 4 and host["median"] > 0


def test_lime_tx_stamp_ignored_is_flagged():
    p, dev, floor = probe(pipe_s=0.003, honour=False)
    metrics, info = LT.run_probe(p, BURST, floor, 3, (100.0,), log=lambda *a: None)
    assert info["stamp_ignored"] == [100.0]
    assert any(k.endswith("_IGNORED_hw_s") for k in metrics)


def test_lime_tx_refused_stamp_falls_back_to_submit_time():
    logged = []
    p, dev, floor = probe(reject_time=True)
    metrics, info = LT.run_probe(p, BURST, floor, 3, (100.0,), log=lambda *a: logged.append(a))
    assert info["fallback"] and "NOT_SUPPORTED" in info["fallback"]
    assert any("WARNING" in str(a) for a in logged)
    assert set(metrics) == {"lime_tx_now_hw_s", "lime_tx_now_host_s"} and LC.stats(metrics["lime_tx_now_hw_s"]["values"])["n"] == 3


def test_lime_tx_without_hardware_time_uses_host_clock():
    p, dev, floor = probe(rx_times=False, hw_time=False)
    metrics, info = LT.run_probe(p, BURST, floor, 3, (100.0,), log=lambda *a: None)
    assert info["method"] == "host" and info["fallback"]
    assert LC.stats(metrics["lime_tx_now_hw_s"]["values"])["n"] == 0
    assert LC.stats(metrics["lime_tx_now_host_s"]["values"])["n"] == 3


# ---------------------------------------------------------------------------------------------------------------- steps (b), (c): software stations
def fake_args(**kw):
    ns = dict(fake_hackrf_tx_ms=20.0, fake_chunk_ms=0.0, fake_coupling_db=40.0)
    return argparse.Namespace(**(ns | kw))


@pytest.fixture(scope="module")
def bursts():
    return LC.echo_burst("OE3TEC", 20, -12.0)


def echo_run(bursts, direction, reps=3, **kw):
    pair, _ = LE.build_fake(fake_args(**kw))
    pair.start()
    lime, hrf = pair.st["a"], pair.st["b"]
    det_r = LC.Detector(block_s=0.001, thr_db=12.0, hold_s=0.003)
    det_o = LC.Detector(block_s=0.002, thr_db=12.0, hold_s=0.003)
    fl, fh = (LC.station_floor(s, det_r, 0.3) for s in (lime, hrf))
    init, resp = (lime, hrf) if direction == "b1" else (hrf, lime)
    m, rows = LE.run_echo(init, resp, lime, bursts, bursts, det_r, fh if direction == "b1" else fl, det_o, fl, reps, 0.2, None, direction,
                          log=lambda *a: None)
    return m, rows


def test_echo_b1_hackrf_responder(bursts):
    m, rows = echo_run(bursts, "b1")
    assert all(r["found"] for r in rows)
    ta = LC.stats(m["b1_turnaround_s"]["values"])
    # detector hold (3 ms) + up to one 1 ms block + the fake HackRF TX start (20 ms)
    assert 0.021 < ta["median"] < 0.028, ta
    assert LC.stats(m["b1_turnaround_excl_hold_s"]["values"])["median"] == pytest.approx(ta["median"] - 0.003)
    assert LC.stats(m["b1_init_api_to_rf_s"]["values"])["median"] == pytest.approx(0.012, abs=0.002)       # the fake Lime TX delay


def test_echo_b2_lime_responder(bursts):
    m, rows = echo_run(bursts, "b2")
    assert all(r["found"] for r in rows)
    ta = LC.stats(m["b2_turnaround_s"]["values"])
    assert 0.014 < ta["median"] < 0.021, ta                                        # hold + block + the fake Lime TX delay (12 ms)
    assert rows[0]["init_level_dbfs"] > rows[0]["resp_level_dbfs"] + 20          # the Lime answer comes through the coupling


def test_echo_b2_responder_is_observer_keeps_window(bursts):
    """Bench 2026-11-04: in b2 the Lime is responder and observer; the responder's periodic release() during a long listen (HackRF TX start
    184 ms > 200 detector blocks) dropped the observer window -> 'samples before the release point requested'. The emulator's release() is a
    no-op, so make it strict here."""
    pair, _ = LE.build_fake(fake_args(fake_hackrf_tx_ms=250.0))
    pair.start()
    lime, hrf = pair.st["a"], pair.st["b"]
    mark = {"n": 0}
    rx0 = lime.rx

    def strict_release(n):
        mark["n"] = max(mark["n"], int(n))

    def strict_rx(a, b):
        if a < mark["n"]:
            raise ValueError("samples before the release point requested")
        return rx0(a, b)
    lime.release, lime.rx = strict_release, strict_rx
    det_r = LC.Detector(block_s=0.001, thr_db=12.0, hold_s=0.003)
    det_o = LC.Detector(block_s=0.002, thr_db=12.0, hold_s=0.003)
    fl = LC.station_floor(lime, det_r, 0.3)
    m, rows = LE.run_echo(hrf, lime, lime, bursts, bursts, det_r, fl, det_o, fl, 2, 0.2, None, "b2", log=lambda *a: None)
    assert all(r["found"] for r in rows)
    assert mark["n"] > 0                                                           # release() was exercised


def test_echo_chunked_hackrf_rx_adds_delivery_lag(bursts):
    """A HackRF RX that delivers in 64 ms chunks reacts later: the turn-around grows by up to a chunk."""
    fast = LC.stats(echo_run(bursts, "b1")[0]["b1_turnaround_s"]["values"])["median"]
    slow = LC.stats(echo_run(bursts, "b1", fake_chunk_ms=64.3)[0]["b1_turnaround_s"]["values"])
    assert slow["n"] == 3 and slow["median"] > fast + 0.005


def test_echo_responder_that_hears_nothing(bursts):
    pair, _ = LE.build_fake(fake_args())
    pair.start()
    lime, hrf = pair.st["a"], pair.st["b"]
    det = LC.Detector(block_s=0.001)
    row, y = LE.echo_once(lime, hrf, lime, bursts, bursts, det, 1e3, LC.Detector(), 1e-12, answer_deadline_s=0.2)   # floor 1e3: never above
    assert row["responder_detected"] is False and y is None


def test_blind_time_from_marker_train(bursts):
    pair, _ = LE.build_fake(fake_args())
    pair.start()
    lime, hrf = pair.st["a"], pair.st["b"]
    det = LB.marker_detector()
    fl, fh = LC.station_floor(lime, det, 0.3), LC.station_floor(hrf, det, 0.3)
    train, starts, _ = LC.marker_train(1.0, -12.0, seed=7)
    m, rows = LB.run_blind(lime, hrf, train, starts, bursts, det, fl, fh, 3, 1.0, 0.1, None, log=lambda *a: None)
    ok = [r for r in rows if r["found"]]
    assert len(ok) == 3, rows
    # the fake HackRF is blind for tail (50 ms) + restart (5.6 ms) after the end of its burst
    for r in ok:
        assert r["blind_s"] == pytest.approx(0.0556, abs=0.004)
        assert r["blind_lb_s"] - 0.002 <= r["blind_s"] <= r["blind_ub_s"] + 0.002
        assert r["blind_ub_s"] - r["blind_lb_s"] < 0.012
    assert LC.stats(m["hackrf_blind_s"]["values"])["n"] == 3


def test_blind_analysis_reports_unmatched_pattern():
    x, starts, _ = LC.marker_train(0.5, -12.0, seed=7)
    y = noise(len(x), 1e-8) + x
    det = LB.marker_detector()
    junk = noise(50000, 1e-8)                                       # the HackRF stream holds no marker at all
    row = LB.analyse_rep(y, 0, junk, det, 1e-8, 1e-8, starts)
    assert row["found"] is False and "HackRF" in row["why"] or "observer" in row["why"]


# ---------------------------------------------------------------------------------------------------------------- ladder, levels, analysis, CLI
def test_port_levels_and_hackrf_gain_choice():
    lv = LC.port_levels(-20.0, -35.0)
    assert lv["at_hackrf_input_dbm"] == pytest.approx(-20.0 - 32.72, abs=0.01)
    assert lv["at_lime_rx_own_dbm"] == pytest.approx(-86.2, abs=0.05)
    assert lv["at_lime_rx_from_hackrf_dbm"] == pytest.approx(-35.0 - 32.8, abs=0.01)
    name, k, floor, rms = LC.pick_hackrf_rx(-52.7)
    assert name == "32/20" and rms <= LC.LADDER_MAX_RMS_DBFS
    assert LC.pick_hackrf_rx(-30.0) is None                          # even 16/16 would be too hot


def test_ladder_plan_covers_the_snr_range_without_clipping():
    rows = LL.plan_steps([0, 10, 20, 30, 40, 50, 60])
    ok = [r for r in rows if "refused" not in r]
    assert [r["lime_gain"] for r in ok] == [0, 10, 20, 30, 40, 50] and "refused" in rows[-1]
    assert all(r["expected_rms_dbfs"] <= LC.LADDER_MAX_RMS_DBFS for r in ok)
    assert ok[0]["expected_snr_34k_db"] == pytest.approx(14.3, abs=0.5)           # C4 table: lowest Lime gain -> 14 dB
    assert max(r["expected_snr_34k_db"] for r in ok) > 40


def test_ladder_commands_use_the_conducted_flags():
    a = LL.build_parser().parse_args(["--raw", "/tmp/x"])
    rec, tx = LL.commands(a, LL.plan_steps([20])[0], "/tmp/h", "/tmp/l", 20.0)
    assert "--conducted" in tx and "--no-switch" in tx and "--callsign" in tx and tx[tx.index("--tx-gain") + 1] == "20"
    assert rec[rec.index("--device") + 1] == "hackrf" and rec[rec.index("--rate") + 1] == "2037600.0" and "--no-gps" in rec


def test_ladder_recording_check(tmp_path):
    """As recorded on the bench (2026-11-04): HackRF DC spike at -27 dBFS at 0 Hz, bursts at -75 kHz with 20 ms gaps (90 % duty)."""
    n = int(12 * FS)
    t = np.arange(n)
    y = noise(n, 1e-8) + 10 ** (-27 / 20)
    amp = 10 ** (-25 / 20)
    for k in range(6):
        s = int((1.5 + k * 1.52) * FS)
        m = int(1.5 * FS)
        y[s:s + m] += amp * np.exp(2j * np.pi * (-75e3 + 3e3) * t[s:s + m] / FS)
    LC.to_cf32(tmp_path / "r.cf32", y)
    c = LL.analyse_recording(tmp_path / "r.cf32", -53.2, 6)
    assert c["n_bursts_found"] == 6 and c["level_dbfs_median"] == pytest.approx(-25, abs=0.5) and not c["clipped"]
    assert c["level_dbm_median"] == pytest.approx(-25 - 53.2, abs=0.5)
    assert c["floor_dbfs"] < -60                                                  # the DC spike is not the floor


def test_ladder_recording_check_low_snr(tmp_path):
    """Gain 0 of the ladder: about 14 dB SNR in 34 kHz, i.e. about 6 dB over the whole 226.4 kHz; found after the 40 kHz low-pass."""
    n = int(8 * FS)
    t = np.arange(n)
    nv = 1e-6
    y = noise(n, nv) + 10 ** (-27 / 20)
    p_sig = nv * (34e3 / FS) * 10 ** (14 / 10)
    for k in range(4):
        s = int((1.5 + k * 1.5) * FS)
        m = int(1.0 * FS)
        y[s:s + m] += np.sqrt(p_sig) * np.exp(2j * np.pi * -75e3 * t[s:s + m] / FS)
    LC.to_cf32(tmp_path / "r.cf32", y)
    c = LL.analyse_recording(tmp_path / "r.cf32", -53.2, 4)
    assert c["n_bursts_found"] == 4
    assert c["snr_34k_db_est"] == pytest.approx(14, abs=1.5)


def test_ladder_decimate_recording(tmp_path):
    """Device-rate recording (2.0376 MS/s) -> 226.4 kS/s with the recorder's filter; a tone at -72 kHz keeps its level, the big file is deleted."""
    import json
    fs_in = LL.HACKRF_DEVICE_RATE
    n = int(0.5 * fs_in)
    x = (0.1 * np.exp(2j * np.pi * -72e3 * np.arange(n) / fs_in)).astype(np.complex64)
    src = tmp_path / "rec_full"
    x.tofile(src.with_suffix(".cf32"))
    src.with_suffix(".sigmf-meta").write_text(json.dumps({"global": {"core:sample_rate": fs_in, "sounder:decimation": 1}}))
    dst = LL.decimate_recording(src, tmp_path / "rec")
    y = np.fromfile(dst.with_suffix(".cf32"), np.complex64)
    g = json.loads(dst.with_suffix(".sigmf-meta").read_text())["global"]
    assert len(y) == -(-n // 9) and g["core:sample_rate"] == FS and g["sounder:decimation"] == 9
    assert 20 * np.log10(np.abs(y[200:]).mean() / 0.1) == pytest.approx(0, abs=0.1)
    assert not src.with_suffix(".cf32").exists()


def test_ladder_burst_times_cover_33_combinations():
    t = LL.ladder_burst_times(250)
    assert len(t) == 33 and {r for _, r, _ in t} == {28300.0, 14150.0, 7075.0} or len({r for _, r, _ in t}) == 3
    assert all(d > 0.02 for *_, d in t)


def test_transmit_needs_conducted():
    for mod in (LT, LE, LB):
        with pytest.raises(SystemExit, match="conducted"):
            mod.main(["--transmit"])
    with pytest.raises(SystemExit, match="conducted"):
        LL.main(["--transmit", "--raw", "/tmp/x"])


def test_dry_runs_open_no_device(tmp_path, monkeypatch, capsys):
    def boom(*a, **k):
        raise AssertionError("a device was opened in a dry run")
    monkeypatch.setattr("sounder.lime.LimeTx.__init__", boom)
    monkeypatch.setattr("sounder.hackrf.HackRfTx.__init__", boom)
    for mod in (LT, LE, LB):
        assert mod.main(["--raw", str(tmp_path / mod.__name__)]) == 0
    out = capsys.readouterr().out
    assert out.count("DRY RUN") == 3 and "Lime TX gain" in out


def test_fake_cli_runs_and_analysis_table(tmp_path, capsys):
    assert LE.main(["--fake", "--reps", "3", "--out", str(tmp_path / "e"), "--direction", "both", "--gap-s", "0.1"]) == 0
    assert LB.main(["--fake", "--reps", "2", "--out", str(tmp_path / "b"), "--train-s", "1.0", "--gap-s", "0.1"]) == 0
    res = json.loads((tmp_path / "e" / "results.json").read_text())
    assert res["metrics"]["b1_turnaround_s"]["stats"]["n"] == 3
    assert LA.main([str(tmp_path), "--out", str(tmp_path / "sum")]) == 0
    s = json.loads((tmp_path / "sum" / "summary.json").read_text())
    rows = {r["path"]: r for r in s["table"]}
    assert 20 < rows["b1_turnaround_s"]["median"] < 30 and rows["b1_turnaround_s"]["p90"] >= rows["b1_turnaround_s"]["median"]
    assert rows["b1_turnaround_s"]["unit"] == "ms" and "hackrf_blind_s" in rows
    md = (tmp_path / "sum" / "summary.md").read_text()
    assert "| median | p90 | max |" in md and "b2_turnaround_s" in md


def test_analysis_notes_and_ladder_table(tmp_path):
    p, dev, floor = probe(reject_time=True)
    metrics, info = LT.run_probe(p, BURST, floor, 2, (100.0,), log=lambda *a: None)
    LC.write_results(tmp_path / "t", "bench.latency_lime_tx", "lime_tx", argparse.Namespace(x=1), metrics, info=info)
    (tmp_path / "l").mkdir()
    rows = LL.plan_steps([20])
    rows[0]["check"] = {"level_dbfs_median": -20.0, "level_dbm_median": -73.2, "snr_34k_db_est": 31.0, "n_bursts_found": 99, "n_bursts_expected_min": 99,
                        "clipped": False}
    (tmp_path / "l" / "results.json").write_text(json.dumps({"tool": "bench.latency_ladder", "step": "ladder", "metrics": {}, "ladder": {"rows": rows}}))
    res = LA.load([tmp_path])
    md = LA.markdown(LA.table_rows(res), LA.ladder_rows(res), LA.notes(res), res)
    assert "fell back to submit-time" in md and "Known-level ladder" in md and "99 / 99" in md


def test_stats_percentile_definition():
    s = LC.stats(list(range(1, 11)))
    assert s["median"] == 5.5 and s["p90"] == 9 and s["max"] == 10 and s["n"] == 10
    assert LC.stats([None, float("nan")]) == {"n": 0}


def test_c4_constants_agree_with_the_results_file():
    f = LC.REPO / "bench" / "results" / "combiner_c4_20261031" / "results.json"
    if not f.exists():
        pytest.skip("no C4 results in this checkout")
    r = json.loads(f.read_text())
    for name, (k, fl) in LC.HACKRF_RX_K.items():
        if name in r.get("lime_to_hackrf", {}):
            assert r["lime_to_hackrf"][name]["k_db"] == pytest.approx(k, abs=0.1)
    for g, (k, fl) in LC.LIME_RX_K.items():
        assert r["hackrf_to_lime"][f"{g:g}"]["k_db"] == pytest.approx(k, abs=0.1)
