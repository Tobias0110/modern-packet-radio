# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.field_check on synthetic ladder recordings (no hardware)."""
import csv
import itertools
import json

import numpy as np
import pytest

from analysis import field_check as FC
from analysis import record
from sounder import frame_v1 as F
from sounder.sigmf import write_meta


def make(tmp_path, n=33, snr_db=30.0, cfo=300.0, name="rec", extra=None, lead=2000):
    x = np.concatenate([s for _, s in itertools.islice(F.ladder_blocks_v1(-12, 0.02, rates=(28300,), bursts_per_mode=3,
                                                                           payload_bytes=40), n)])
    x = np.r_[np.zeros(lead, complex), x, np.zeros(5000, complex)]
    x = x * np.exp(2j * np.pi * cfo * np.arange(len(x)) / F.FS)
    rng = np.random.default_rng(1)
    sigma = np.sqrt(10 ** (-12 / 10) * 10 ** (-snr_db / 10) / 2)
    x = x + sigma * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))
    path = tmp_path / f"{name}.cf32"
    x.astype(np.complex64).tofile(path)
    write_meta(path.with_suffix(".sigmf-meta"), sample_rate=F.FS, center_freq=144.88e6, start_time="2026-10-21T10:00:00.000Z",
               description="test", sounder={"nominal_offset_hz": 0.0, "device": "rtlsdr", "gain_elements": {"TUNER": 49.6}, "ppm": 30.0,
                                            **(extra or {})})
    return path


def check(res, n=33):
    assert res["kind"] == "v1" and res["bursts_found"] == n and res["header_ok"] == n
    assert len(res["modes"]) == 11 and all(t["per"] == 0 for t in res["modes"])
    assert res["best"]["mode"] == "64-QAM 5/6" and res["best"]["rate"] == "28.3k"
    assert 20 < res["snr_db_34k_median"] < 40 and "power_note" in res


def test_ladder_recording(tmp_path):
    f = make(tmp_path)
    card = tmp_path / "card.csv"
    res = FC.main([str(f), "--out", str(tmp_path / "o"), "--site", "Test", "--note", "x", "--site-card", str(card)])
    check(res)
    assert res["callsigns"] == [F.CALLSIGN] and abs(res["cfo_hz_median"] - 300) < 100
    out = json.loads((tmp_path / "o" / "field_check.json").read_text())
    assert out["receiver"]["device"] == "rtlsdr" and out["decode_s"] > 0
    assert len(list(csv.DictReader(open(tmp_path / "o" / "bursts.csv")))) == 33
    rows = list(csv.DictReader(open(card)))
    assert len(rows) == 1 and rows[0]["site_name"] == "Test" and rows[0]["run_id"] == "FC_rec"
    assert rows[0]["utc_start"] == "20261021T100000Z" and rows[0]["recorder_gain"] == "TUNER=49.6" and rows[0]["notes"].startswith("x; field_check: v1")


def test_chunking_matches(tmp_path):
    f = make(tmp_path)
    res = FC.main([str(f), "--out", str(tmp_path / "o"), "--window", "1.0"])
    check(res)
    seqs = [r["seq"] for r in csv.DictReader(open(tmp_path / "o" / "bursts.csv"))]
    assert sorted(map(int, seqs)) == list(range(33))


def test_calibrated_power(tmp_path):
    f = make(tmp_path, extra={"calibration": {"dbm_per_dbfs": 1.5}})
    res = FC.main([str(f), "--out", str(tmp_path / "o")])
    assert abs(res["burst_power_dbm"] - res["burst_power_db"] - 1.5) < 1e-6 and "power_note" not in res


def test_noise_is_none(tmp_path):
    f = tmp_path / "n.cf32"
    rng = np.random.default_rng(2)
    (0.01 * (rng.standard_normal(F.FS.__int__() * 2) + 1j * rng.standard_normal(F.FS.__int__() * 2))).astype(np.complex64).tofile(f)
    res = FC.main([str(f), "--out", str(tmp_path / "o")])
    assert res["kind"] == "none" and res["best"] is None


def test_device_path(tmp_path, monkeypatch):
    f = make(tmp_path, name="rec_rtlsdr_20261021T100000Z")
    seen = {}
    monkeypatch.setattr(record, "main", lambda argv: seen.setdefault("argv", argv) and f.with_suffix(""))
    res = FC.main(["--device", "rtlsdr", "--duration", "5", "--gain-elements", "TUNER=49.6", "--gps-udp", "9000", "--out", str(tmp_path / "o")])
    check(res)
    a = seen["argv"]
    assert a[a.index("--device") + 1] == "rtlsdr" and a[a.index("--gps-udp") + 1] == "9000" and a[a.index("--gain-elements") + 1] == "TUNER=49.6"


def test_jobs_equal(tmp_path):
    """Windows, not jobs, define the result: --jobs 1 and --jobs 2 give identical bursts, table and noise estimate."""
    f = make(tmp_path)
    r1 = FC.main([str(f), "--out", str(tmp_path / "o1"), "--window", "1.0", "--jobs", "1"])
    r2 = FC.main([str(f), "--out", str(tmp_path / "o2"), "--window", "1.0", "--jobs", "2"])
    check(r2)
    for key in ("bursts_found", "header_ok", "modes", "best", "snr_db_34k_median", "noise_power_db", "burst_power_db", "cfo_hz_median"):
        assert r1[key] == r2[key], key
    assert (tmp_path / "o1" / "bursts.csv").read_text() == (tmp_path / "o2" / "bursts.csv").read_text()


def test_cu8_window_and_resampling(tmp_path):
    """A cu8 recording at 2.4 MS/s with a signal offset is read window by window (memmap) and decoded like the baseband one."""
    from scipy.signal import resample_poly
    x = np.concatenate([s for _, s in itertools.islice(F.ladder_blocks_v1(-12, 0.02, rates=(28300,), bursts_per_mode=1, payload_bytes=40), 11)])
    x = np.r_[np.zeros(3000, complex), x, np.zeros(9000, complex)]
    fs, off = 2_264_000.0, 100e3   # 10 x the baseband rate
    xr = resample_poly(x, 10, 1) * np.exp(2j * np.pi * off * np.arange(len(x) * 10) / fs)
    xr = xr / np.abs(xr).max() * 0.9
    raw = np.empty(2 * len(xr), np.uint8)
    raw[0::2], raw[1::2] = np.round(xr.real * 127.5 + 127.5), np.round(xr.imag * 127.5 + 127.5)
    path = tmp_path / "r.cu8"
    raw.tofile(path)
    write_meta(path.with_suffix(".sigmf-meta"), sample_rate=fs, center_freq=144.88e6, start_time="2026-10-21T10:00:00.000Z",
               description="test", sounder={"nominal_offset_hz": off, "device": "rtlsdr"})
    m = path.with_suffix(".sigmf-meta")
    m.write_text(m.read_text().replace("cf32_le", "cu8"))
    r1 = FC.main([str(path), "--out", str(tmp_path / "o1"), "--window", "0.6", "--jobs", "1"])
    r2 = FC.main([str(path), "--out", str(tmp_path / "o2"), "--window", "0.6", "--jobs", "2"])
    assert r1["bursts_found"] == 11 and r1["header_ok"] == 11 and r1["modes"] == r2["modes"]


def test_search_flag_reaches_receiver(tmp_path, monkeypatch):
    """--search sets rx_v1_sync.METHOD in the worker (jobs=1: in this process) and is recorded in the JSON (task 0036); default v2 (ADR 0025)."""
    from analysis import rx_v1_search as RS, rx_v1_sync as S
    monkeypatch.setattr(S, "METHOD", S.METHOD)      # restored after the test
    f = make(tmp_path, n=3, lead=6000)   # search v2 needs >= 4096 samples before the first burst (reported to the lead)
    RS.OPS.clear()
    res = FC.main([str(f), "--out", str(tmp_path / "o1"), "--jobs", "1", "--no-compare", "--search", "v1", "--site-card", str(tmp_path / "c.csv")])
    assert res["search"] == "v1" and not RS.OPS.get("searches")
    res = FC.main([str(f), "--out", str(tmp_path / "o2"), "--jobs", "1", "--no-compare", "--site-card", str(tmp_path / "c.csv")])
    assert res["search"] == "v2" and RS.OPS.get("searches", 0) > 0 and res["header_ok"] == 3
    assert json.loads((tmp_path / "o2" / "field_check.json").read_text())["search"] == "v2"


def test_noise_power_with_long_bursts():
    # task 0044 item 4: with 4096- / 7936-byte bursts the transmitter is on air 94-96 % of the time; the 10th percentile of the
    # 2 ms blocks then lies inside the bursts. The quiet blocks give the noise; with >= 10 % quiet blocks the old value stays.
    rng = np.random.default_rng(0)
    for quiet_frac in (0.04, 0.07):
        n = 5000
        blocks = np.where(rng.random(n) < quiet_frac, 1.0, 300.0) * (1 + 0.05 * rng.standard_normal(n))
        assert FC.noise_power([(0, None, blocks)]) == pytest.approx(1.0, rel=0.03)
    blocks = np.where(rng.random(5000) < 0.14, 1.0, 300.0) * (1 + 0.05 * rng.standard_normal(5000))
    assert FC.noise_power([(0, None, blocks)]) == float(np.percentile(blocks, 10))   # field ladder recordings: unchanged
