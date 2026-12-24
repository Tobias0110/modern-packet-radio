# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.trace and sim/trace_rc.py on synthetic Rayleigh frame sequences (task 0014 part 2)."""
import pathlib
import sys

import numpy as np
import pytest

from analysis import trace as T

REPO = pathlib.Path(__file__).resolve().parent.parent
TF = 0.02


def rayleigh(fd, seconds, seed, fs=1000.0, m=48):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * fs)) / fs
    ang = rng.uniform(0, 2 * np.pi, m); ph = rng.uniform(0, 2 * np.pi, m)
    g = np.exp(1j * (2 * np.pi * fd * np.cos(ang)[:, None] * t[None, :] + ph[:, None])).sum(0) / np.sqrt(m)
    return t, g


def frames_from(t, g, snr34_db=25.0, cfo_sigma=6.0, f_true=0.3, seed=1, lag=1.5):
    """frame dict as analysis.analyze writes it: box-averaged complex gain, tap phase carrying 2 pi (f_true - cfo_i) t_c, noise-equivalent residual
    N + exponential intra-frame term, total power from the box mean power."""
    rng = np.random.default_rng(seed)
    n = int((t[-1] - 2 * lag) / TF)
    ts = lag + TF * np.arange(n)                        # recording time of the frame start (emulator time = ts + lag)
    a = np.round((ts + lag) * 1000).astype(int)
    cs = np.r_[0, np.cumsum(g)]; cp = np.r_[0, np.cumsum(np.abs(g) ** 2)]
    box = (cs[a + 20] - cs[a]) / 20; pw = (cp[a + 20] - cp[a]) / 20
    cfo = f_true + rng.normal(0, cfo_sigma, n)
    tc = ts + TF / 2
    h = box * np.exp(1j * 2 * np.pi * (f_true - cfo) * tc)
    N = pw.mean() / 10 ** (snr34_db / 10)
    nres = N + rng.exponential(4 * N, n)
    return {"t": ts, "counter": np.arange(n) + 100, "crc_ok": np.ones(n, bool), "cfo_hz": cfo, "snr_db": 10 * np.log10(pw / nres),
            "power_db": 10 * np.log10(pw), "sinr_eq15_db": np.full(n, 20.0), "h": h}, N, lag


@pytest.fixture(scope="module")
def synth():
    t, g = rayleigh(5.0, 70.0, 3)
    fr, N, lag = frames_from(t, g)
    fr["hc"], fr["phase_info"] = T.coherent_gain(fr)
    return t, g, fr, N, lag


def test_phase_restored(synth):
    t, g, fr, N, lag = synth
    assert fr["phase_info"]["phase"] == "corrected"
    assert fr["phase_info"]["coherence_raw"] < 0.2 and fr["phase_info"]["coherence_corrected"] > 0.8


def test_extraction_follows_true_gain(synth):
    t, g, fr, N, lag = synth
    tr = T.extract(fr)
    ts = tr.tg + lag + TF / 2
    k = np.round(ts * 1000).astype(int); ok = k < len(g)
    st = T.compare_traces(tr.g[ok], np.abs(g[k[ok]]) ** 2)
    assert st["corr_linear"] > 0.97 and st["rms_db_above_floor"] < 1.5
    assert tr.interp == "bandlimited" and tr.n_missing == 0
    old = T.extract(fr, amp="snr", interp="linear")           # snr_db as amplitude is much worse
    st_old = T.compare_traces(old.g[ok], np.abs(g[k[ok]]) ** 2)
    assert st["rms_db_above_floor"] < st_old["rms_db_above_floor"]


def test_raw_phase_is_incoherent_and_falls_back_to_linear(synth):
    t, g, fr, N, lag = synth
    fr2 = dict(fr); fr2["hc"] = None; fr2["phase_info"] = {}
    tr = T.extract(fr2, phase="auto")
    assert "linear" in tr.interp


def test_alignment_recovers_lag(synth):
    t, g, fr, N, lag = synth
    # frames were taken at emulator time ts + lag: align() must find the same lag
    est, c = T.align(fr["t"], 10 ** (fr["power_db"] / 10), t, g, t_frame=TF, search=(0.5, 3.0), step=0.002)
    assert abs(est - lag) < 0.0015 and c > 0.9


def test_mean_snr_floor_beats_mean_of_snr(synth):
    t, g, fr, N, lag = synth
    true = 25.0
    floor = T.mean_snr34_db(fr["power_db"], fr["snr_db"], "floor")
    old = T.mean_snr34_db(fr["power_db"], fr["snr_db"], "snr")
    assert abs(floor - true) < 1.0
    assert true - old > 3.0          # intra-frame residual caps snr_db


def test_noise_floor_exponential_model():
    rng = np.random.default_rng(0)
    n = 1.0 + rng.exponential(5.0, 4000)
    assert abs(10 * np.log10(T.noise_floor_lin(n))) < 0.8
    assert abs(10 * np.log10(T.noise_floor_lin(np.full(500, 2.0) * (1 + 0.01 * rng.standard_normal(500)))) - 3.0) < 0.2


def test_missing_frames_are_filled_and_flagged(synth):
    t, g, fr, N, lag = synth
    keep = np.ones(len(fr["t"]), bool); keep[400:403] = False; keep[900] = False
    sub = {k: (v[keep] if isinstance(v, np.ndarray) else v) for k, v in fr.items()}
    ref = T.extract(fr)
    for fill in ("wiener", "linear"):
        tr = T.extract(sub, fill=fill)
        assert tr.n_missing == 4 and tr.bridged.any()
        n = min(len(tr.g), len(ref.g))
        st = T.compare_traces(tr.g[:n], ref.g[:n])
        assert st["rms_db_above_floor"] < 2.5
    assert T.extract(sub, fill="wiener").fd_fit == pytest.approx(5.0, abs=2.0)


def test_fade_stats_match_rayleigh_theory():
    t, g = rayleigh(10.0, 400.0, 5)
    p = np.abs(g) ** 2
    fs = T.fade_stats(p / p.mean(), thresholds_db=(-10.0,))
    lcr, afd = T.rayleigh_lcr_afd(10.0, -10.0)
    assert fs["-10"]["lcr_per_s"] == pytest.approx(lcr, rel=0.2)
    assert fs["-10"]["afd_ms"] == pytest.approx(afd, rel=0.25)


def test_snr_convention():
    assert T.ES_N0_OFFSET_DB == pytest.approx(0.797, abs=0.001)
    assert T.snr_for_model(20.0, "avg") == 20.0
    assert T.snr_for_model(20.0, "pep") == pytest.approx(25.41)
    # same mean power for every mode (loopback convention): the model's QPSK and 16-QAM options see the same average SNR, 'pep' lowers 16-QAM by 1.7 dB
    with T.ratecontrol_model("avg", 7075.0) as rc:
        assert all(v == 0.0 for v in rc.PAPR.values())
    with T.ratecontrol_model("pep", 7075.0) as rc:
        assert rc.PAPR["16QAM"] == pytest.approx(7.12)
    with T.ratecontrol_model("pep", 7075.0) as rc:
        assert rc.PAPR["QPSK"] == pytest.approx(5.41)


def test_trace_rc_backward_compatible(synth):
    t, g, fr, N, lag = synth
    sys.path.insert(0, str(REPO / "sim"))
    import trace_rc
    tg, gg, mean = trace_rc.gain_series(fr["t"], fr["snr_db"], fr["hc"])
    assert gg.mean() == pytest.approx(1.0, abs=1e-6) and len(tg) == len(gg)
    assert mean == pytest.approx(25.0 + T.ES_N0_OFFSET_DB, abs=1.0)      # returned as Es/N0 at 28.3 k
    tg2, g2, _ = trace_rc.gain_series(fr["t"], fr["snr_db"], None)       # no tap: snr_db amplitude, still runs
    assert len(g2) > 1000
    for name in ("load_trace", "gain_series", "availability"):
        assert callable(getattr(trace_rc, name))


def test_trace_rc_load_trace_on_emulator_results():
    d = REPO / "analysis" / "results" / "emu_v0_0014" / "snr20_fd5"
    if not (d / "frames.csv").exists():
        pytest.skip("emulator results not present")
    sys.path.insert(0, str(REPO / "sim"))
    import trace_rc
    t, snr, sinr, h = trace_rc.load_trace(d)
    assert h is not None and T._coherence(h) > 0.8
    tg, g, mean = trace_rc.gain_series(t, snr, h)
    assert 19.5 < mean - T.ES_N0_OFFSET_DB < 21.5
