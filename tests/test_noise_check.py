# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.field_check --noise-only on synthetic recordings (no hardware)."""
import csv
import json

import numpy as np
import pytest

from analysis import field_check as FC
from analysis import record, rx_calibration
from sounder.sigmf import write_meta

FS, OFF, CENTRE = 250e3, -75e3, 144.955e6
KEY = "TUNER=49.6"


def scale_for(dbm, dbm_per_dbfs):
    """Complex-noise sigma (per component pair rms) so that the power in 34 kHz is `dbm` with the given calibration."""
    total_dbfs = dbm - dbm_per_dbfs + 10 * np.log10(FS / 34e3)   # white noise: total power = band power * FS / 34 kHz
    return np.sqrt(10 ** (total_dbfs / 10))


def make(tmp_path, noise_dbm=-116.0, dbm_per_dbfs=-30.0, secs=4.0, burst=None, spur=None, name="n", cal=True, extra=None):
    rng = np.random.default_rng(5)
    n = int(secs * FS)
    s = scale_for(noise_dbm, dbm_per_dbfs) / np.sqrt(2)
    x = s * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    t = np.arange(n) / FS
    if spur:
        x += 10 ** (spur[1] / 20) * np.exp(2j * np.pi * spur[0] * t)
    if burst:   # (fraction of the time, level dB above the noise) in 5 short bursts spread over the file
        amp = s * np.sqrt(2) * 10 ** (burst[1] / 20)
        m = int(burst[0] * n / 5)
        for k in range(5):
            i = int((k + 0.5) * n / 5)
            x[i:i + m] += amp * (rng.standard_normal(m) + 1j * rng.standard_normal(m)) / np.sqrt(2)
    path = tmp_path / f"{name}.cf32"
    x.astype(np.complex64).tofile(path)
    sd = {"nominal_offset_hz": OFF, "device": "rtlsdr", "gain_elements": {"TUNER": 49.6}, **(extra or {})}
    if cal:
        sd["calibration"] = {"dbm_per_dbfs": dbm_per_dbfs}
    write_meta(path.with_suffix(".sigmf-meta"), sample_rate=FS, center_freq=CENTRE, start_time="2026-10-24T10:00:00.000Z",
               description="test", sounder=sd)
    return path


@pytest.fixture
def calfile(tmp_path, monkeypatch):
    f = tmp_path / "cal.json"
    f.write_text(json.dumps({"device": "rtlsdr", "settings": {KEY: {"noise_dbm_34k": -116.5, "dbm_per_dbfs": -30.0, "valid": True, "offset_db": None}}}))
    monkeypatch.setattr(rx_calibration, "calibration_path", lambda device: f)
    return f


def run(tmp_path, p, *extra):
    return FC.main(["--noise-only", str(p), "--out", str(tmp_path / "o"), *extra])


def test_receiver_limited(tmp_path, calfile):
    r = run(tmp_path, make(tmp_path))
    assert abs(r["noise_dbm"]["median"] + 116) < 0.5 and abs(r["excess_db"] - 0.5) < 0.6
    assert r["verdict"] == "receiver-limited" and r["receiver_floor_dbm"] == -116.5
    assert abs(r["whiteness"]["slope_db_per_100khz"]) < 0.5 and r["whiteness"]["spurs"] == []
    assert json.loads((tmp_path / "o" / "noise_check.json").read_text())["verdict"] == "receiver-limited"


def test_site_noise_dominates(tmp_path, calfile):
    r = run(tmp_path, make(tmp_path, noise_dbm=-96.0))
    assert abs(r["excess_db"] - 20.5) < 0.7 and r["verdict"].startswith("site noise dominates (+20.")


def test_marginal(tmp_path, calfile):
    r = run(tmp_path, make(tmp_path, noise_dbm=-112.0))
    assert r["verdict"].startswith("marginal (+4.")


def test_spur_found(tmp_path, calfile):
    r = run(tmp_path, make(tmp_path, spur=(-47655.0, -85.0)))
    sp = r["whiteness"]["spurs"]
    assert sp and abs(sp[0]["rel_hz"] - (-47655.0)) < 200 and abs(sp[0]["rf_hz"] - (CENTRE - 47655.0)) < 200
    assert sp[0]["above_floor_db"] > 20 and sp[0]["in_channel"] is False
    # no spur is mistaken for the DC spike
    assert r["whiteness"]["dc_spike"]["note"].endswith("expected")


def test_dc_spike_is_not_a_spur(tmp_path, calfile):
    r = run(tmp_path, make(tmp_path, spur=(0.0, -70.0)))
    assert r["whiteness"]["spurs"] == [] and r["whiteness"]["dc_spike"]["above_floor_db"] > 20


def test_slope(tmp_path, calfile):
    p = make(tmp_path, name="s")
    x = np.fromfile(p, np.complex64)
    from scipy import signal
    x = signal.lfilter([1.0, 0.9], [1.0], x).astype(np.complex64)   # tilts the spectrum
    x.tofile(p)
    r = run(tmp_path, p)
    assert abs(r["whiteness"]["slope_db_per_100khz"]) > 0.5


def test_burst_does_not_move_median(tmp_path, calfile):
    ref = run(tmp_path, make(tmp_path, name="a"))
    r5 = run(tmp_path, make(tmp_path, name="c", burst=(0.05, 20.0)))   # 5 % of the time: the median does not move
    assert abs(r5["noise_dbm"]["median"] - ref["noise_dbm"]["median"]) < 1.0
    r = run(tmp_path, make(tmp_path, name="b", burst=(0.15, 20.0)))   # more than 10 % of the windows: p90 shows it, the median still not
    assert abs(r["noise_dbm"]["median"] - ref["noise_dbm"]["median"]) < 1.0
    assert r["noise_dbm"]["p90"] - ref["noise_dbm"]["p90"] > 5 and "bursty" in r


def test_uncalibrated_and_fallback(tmp_path, calfile, monkeypatch):
    r = run(tmp_path, make(tmp_path, cal=False, name="u"))   # no metadata calibration: falls back to the file lookup (no dbm_per_dbfs there)
    assert r["noise_dbm"]["median"] is not None and "dbm_per_dbfs from" in r["calibration_note"]
    monkeypatch.setattr(rx_calibration, "calibration_path", lambda d: tmp_path / "missing.json")
    r = run(tmp_path, make(tmp_path, cal=False, name="v"))
    assert r["noise_dbm"]["median"] is None and r["excess_db"] is None and "not calibrated" in r["calibration_note"]
    assert r["verdict"].startswith("no verdict")


def test_offset_db_only_note(tmp_path, calfile):
    p = make(tmp_path, cal=False, extra={"calibration": {"offset_db": -40.0}}, name="o")
    assert "dbm_per_dbfs is missing" in run(tmp_path, p)["calibration_note"]


def test_missing_floor(tmp_path, calfile):
    calfile.write_text(json.dumps({"settings": {}}))
    r = run(tmp_path, make(tmp_path, name="m"))
    assert r["receiver_floor_dbm"] is None and "no noise floor" in r["receiver_floor_note"] and r["excess_db"] is None


def test_site_card(tmp_path, calfile):
    card = tmp_path / "card.csv"
    run(tmp_path, make(tmp_path), "--site", "Hill", "--note", "antenna on", "--site-card", str(card))
    rows = list(csv.DictReader(open(card)))
    assert len(rows) == 1 and rows[0]["site_name"] == "Hill" and rows[0]["run_id"] == "NC_n"
    assert rows[0]["notes"].startswith("antenna on; noise-only: -116.") and "receiver-limited" in rows[0]["notes"]


def test_device_path(tmp_path, calfile, monkeypatch):
    f = make(tmp_path, name="rec_rtlsdr_20261024T100000Z")
    seen = {}
    monkeypatch.setattr(record, "main", lambda argv: seen.setdefault("argv", argv) and f.with_suffix(""))
    r = FC.main(["--noise-only", "--device", "rtlsdr", "--gain-elements", "TUNER=49.6", "--out", str(tmp_path / "o")])
    a = seen["argv"]
    assert a[a.index("--duration") + 1] == "20.0" and a[a.index("--device") + 1] == "rtlsdr" and r["verdict"] == "receiver-limited"
    seen.clear()
    FC.main(["--noise-only", "--device", "rtlsdr", "--duration", "5", "--out", str(tmp_path / "o")])
    assert seen["argv"][seen["argv"].index("--duration") + 1] == "5.0"


def test_noise_between_transmitter_bursts(tmp_path, calfile):
    """Field case: the unattended transmitter keeps sending (bursts 80 ms, gaps 20 ms, 20 dB above the noise). The 50 ms median is the
    signal, the verdict uses the noise in the gaps (bias-corrected 10th percentile of 2 ms windows) and says that bursts are present."""
    rng = np.random.default_rng(7)
    n = int(4.0 * FS)
    s = scale_for(-110.0, -30.0) / np.sqrt(2)
    x = s * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    on = (np.arange(n) % int(0.1 * FS)) < int(0.08 * FS)
    x[on] += 10 * s * (rng.standard_normal(on.sum()) + 1j * rng.standard_normal(on.sum()))
    path = tmp_path / "b.cf32"
    x.astype(np.complex64).tofile(path)
    write_meta(path.with_suffix(".sigmf-meta"), sample_rate=FS, center_freq=CENTRE, start_time="2026-10-24T10:00:00.000Z",
               description="test", sounder={"nominal_offset_hz": OFF, "device": "rtlsdr", "gain_elements": {"TUNER": 49.6},
                                            "calibration": {"dbm_per_dbfs": -30.0}})
    r = run(tmp_path, path)
    assert r["noise_dbm"]["median"] > -95 and r["bursts_detected"]
    assert abs(r["noise_gaps_dbm"] - -110.0) < 1.0 and abs(r["excess_db"] - 6.5) < 1.0


@pytest.mark.parametrize("level, limited", [(30, False), (300, True)])
def test_continuous_signal_uses_adjacent_band(tmp_path, calfile, level, limited):
    """Sounder v0 frames back to back (no gaps): a band-limited signal 25 dB above the noise fills the channel; the noise is taken
    from the band beside the channel."""
    from scipy.signal import firwin, lfilter
    rng = np.random.default_rng(9)
    n = int(4.0 * FS)
    s = scale_for(-110.0, -30.0) / np.sqrt(2)
    x = s * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    sig = lfilter(firwin(255, 14e3, fs=FS), 1, rng.standard_normal(n) + 1j * rng.standard_normal(n))
    sig *= level * s / np.std(sig) * np.exp(2j * np.pi * OFF * np.arange(n) / FS)
    path = tmp_path / "c.cf32"
    (x + sig).astype(np.complex64).tofile(path)
    write_meta(path.with_suffix(".sigmf-meta"), sample_rate=FS, center_freq=CENTRE, start_time="2026-10-24T10:00:00.000Z",
               description="test", sounder={"nominal_offset_hz": OFF, "device": "rtlsdr", "gain_elements": {"TUNER": 49.6},
                                            "calibration": {"dbm_per_dbfs": -30.0}})
    r = run(tmp_path, path)
    assert r["continuous_signal"] and not r["bursts_detected"] and r["noise_dbm"]["median"] > -90
    assert r["dynamic_range_limited"] is limited and r["verdict"].startswith("no verdict") is limited
    if not limited:   # 300x: the synthetic signal's own filter skirts reach the adjacent band, as a real strong signal's do
        assert abs(r["noise_used_dbm"] - -110.0) < 1.0 and abs(r["excess_db"] - 6.5) < 1.0
