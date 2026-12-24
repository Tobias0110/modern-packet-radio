# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 H2 (bench/hat_0090_fsu.py): the refusals, the limits, the stop and compression rules, the LO verdict arithmetic against lo_target_check,
the ACPR / OBW / P1dB arithmetic on synthetic spectra, the 64-QAM stream, and whole runs against a fake FSU, a fake board and a simulated J2 chain
(every way out runs the board `end`). No hardware."""
import json
import math
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
for p in (REPO / "tools" / "raspi-board" / "hat0088", REPO / "tools" / "raspi-board" / "hat0084", REPO / "tools"):
    sys.path.insert(0, str(p))
import sx1255_txcal as T  # noqa: E402
import txcal_stream as S  # noqa: E402
from bench import hat_0090_fsu as H  # noqa: E402
from bench import hat_group4 as G4  # noqa: E402
from bench import hat_txcal as B  # noqa: E402

PADS = ["--pads-db", "20", "--pads-watt", "1"]
CONF = ["--cabling-confirmed"]


# ---- refusals and limits ----------------------------------------------------------------------------------------------------------------------
def test_refusals_before_anything():
    for bad in (["--pads-db", "10", "--pads-watt", "1"], ["--pads-db", "20", "--pads-watt", "0.5"], PADS + ["--fsu-att-db", "10"]):
        with pytest.raises(SystemExit):
            H.parse(["lo"] + bad + CONF)
    with pytest.raises(SystemExit, match="--cabling-confirmed"):
        H.parse(["lo"] + PADS)
    with pytest.raises(SystemExit, match="--cabling-confirmed"):
        H.parse(["power"] + PADS)
    H.parse(["plan"] + PADS)                                         # plan touches nothing: no confirmation needed
    with pytest.raises(SystemExit, match="at least 5"):
        H.parse(["lo"] + PADS + CONF + ["--readings", "4"])
    with pytest.raises(SystemExit, match="3 dB"):
        H.parse(["power"] + PADS + CONF + ["--step-db", "4"])
    with pytest.raises(SystemExit):
        H.parse(["power"] + PADS + CONF + ["--mixer-codes", "4"])
    with pytest.raises(SystemExit):
        H.parse(["lo"] + PADS + CONF + ["--sweeps", "3"])
    with pytest.raises(ValueError):
        H.parse(["lo"] + PADS + CONF + ["--gains", "3,16"])
    c = H.check_cabling(20, 1, 20)
    assert c["fsu_mixer_at_limit_dbm"] == pytest.approx(-18.0) and c["pads_dissipation_w"] < 0.25


def test_limit_levels():
    c0 = H.H89.stored_c0(H.BOARD_ID, 430.0)
    c = H.c_for(c0, H.WORK_POINT)
    assert abs(c) == pytest.approx(0.1105, abs=1e-3)
    mx = H.max_level_dbfs(H.WORK_POINT, c)
    assert mx == pytest.approx(H.file_peak_limit_dbfs(c) - 0.001)             # at (3,4) the file limit comes before the J2 limit
    assert H.file_peak_limit_dbfs(c) < H.peak_limit_dbfs(c)                  # amplitude + |c| <= 0.98: the board's envelope check
    assert H.pep(H.WORK_POINT, c, mx) <= H.J2_LIMIT_DBM
    g7 = (3, 7)
    c7 = H.c_for(c0, g7)
    m7 = H.max_level_dbfs(g7, c7)
    assert H.pep(g7, c7, m7) <= H.J2_LIMIT_DBM < H.pep(g7, c7, m7 + 0.2)    # at (3,7) the J2 limit binds
    assert m7 < H.file_peak_limit_dbfs(c7)
    lv = H.levels_up(-30.0, mx, 3.0)
    assert lv[0] == -30.0 and lv[-1] == mx and all(b - a <= 3.0 + 1e-9 for a, b in zip(lv, lv[1:]))
    with pytest.raises(SystemExit):
        H.levels_up(-30.0, mx, 3.5)
    assert H.floor2(-0.9348) == -0.94 and H.floor2(-6.0) == -6.0
    assert H.limit_refusal(22.0) is None and H.limit_refusal(22.1)


def test_plan_writes_limits_and_numbers(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "OUT", tmp_path)
    assert H.main(["plan"] + PADS) == 0
    d = json.loads((tmp_path / "plan_h2.json").read_text())
    names = {l["name"] for l in d["limits"]}
    assert {"J2 limit, play steps", "FSU mixer level", "jump rule", "compression rule"} <= names
    assert d["power"]["max_pred_j2_dbm"] <= 22.0 and d["power"]["max_fsu_mixer_all_dbm"] <= -10.0
    assert [r["dbfs"] for r in d["power"]["main"]][0] == -30.0 and len(d["lo"]["gains"]) == 4
    assert d["product"]["refused_by_tool"] is None and d["total_estimate_s"] > 600   # --leak-model 0089 with the 0.2 FS box: (3,4) accepted


# ---- arithmetic -------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("gain,c", [((3, 4), 0.0819 + 0.0741j), ((3, 0), 0.19 + 0.17j), ((0, 0), 0.535 + 0.484j)])
def test_lo_verdict_reproduces_lo_target_check(gain, c):
    """With the model numbers the FSU-side ratio equals lo_target_check's: lo = LEAK_DBM_MEAS - suppression, fs = FS_TONE + gain."""
    sup = [33.0, 34.5, 31.7, 34.5, 33.9, 32.8]
    fs = T.FS_TONE_DBM_LOWEST + T.gain_scale_db(*gain)
    lo = [T.LEAK_DBM_MEAS - s for s in sup]
    v = H.lo_verdict(lo, fs, c, unc_dbm=T.LEAK_DBM_MEAS)
    ref = T.lo_target_check(sup, gain[0], gain[1], c)
    assert v["ratio_db"] == pytest.approx(ref["ratio_db"], abs=0.02) and v["margin_db"] == pytest.approx(ref["margin_db"], abs=0.02)
    assert v["met"] == ref["met"] and v["m_db"] == pytest.approx(ref["m_db"], abs=0.02)
    assert v["suppression_median_db"] == pytest.approx(ref["median_suppression_db"], abs=0.02)
    assert H.lo_verdict(lo[:4], fs, c)["met"] is None                         # fewer than 5 readings: no verdict


def test_lo_verdict_numbers_at_the_working_point():
    c = 0.0819 + 0.0741j
    fs = 15.96
    m64 = H.mean64_dbm(fs, c)
    assert m64 == pytest.approx(15.96 + 20 * math.log10(0.98 - 0.0819) - 7.3, abs=1e-6)
    v = H.lo_verdict([m64 - 36.0] * 5, fs, c)
    assert v["met"] and v["margin_db"] == pytest.approx(1.0, abs=0.01)
    assert H.lo_verdict([m64 - 34.0] * 3 + [m64 - 40.0] * 2, fs, c)["met"] is False        # the median (34 dB) decides, not the best readings
    assert H.lo_verdict([m64 - 34.0] * 5, fs, c)["met"] is False


def test_linear_mean_of_sweeps():
    assert H.lin_mean_dbm([-40.0, -40.0]) == pytest.approx(-40.0)
    assert H.lin_mean_dbm([-40.0, -50.0]) == pytest.approx(10 * math.log10((1e-4 + 1e-5) / 2))      # not the dB mean (-45)


def synthetic_acp(center=430e6, level_dbm=-10.0, skirt_dbc=(-50.0, -55.0), noise_dbm_bin=-105.0, bw=34e3, n=801, span=300e3):
    """A flat-top channel of `bw` at level_dbm per 34 kHz channel power (RBW 3 kHz trace), adjacent skirts, noise."""
    f = np.linspace(center - span / 2, center + span / 2, n)
    df = f[1] - f[0]
    rbw = H.ACP_RBW
    per_bin = lambda p_dbm_total, width: 10 ** (p_dbm_total / 10) * rbw / width * df / df     # noqa: E731 - bin power for a flat density
    p = np.zeros(n)
    inch = np.abs(f - center) <= bw / 2
    p[inch] = 10 ** (level_dbm / 10) * rbw / bw
    # a skirt out to +-120 kHz at the given dBc density (flat, per 34 kHz): -50 dBc 25..60 kHz, -55 dBc beyond
    near = (np.abs(f - center) > bw / 2) & (np.abs(f - center) <= 60e3)
    far = (np.abs(f - center) > 60e3) & (np.abs(f - center) <= 120e3)
    p[near] = 10 ** ((level_dbm + skirt_dbc[0]) / 10) * rbw / bw
    p[far] = 10 ** ((level_dbm + skirt_dbc[1]) / 10) * rbw / bw
    y = 10 * np.log10(p + 10 ** (noise_dbm_bin / 10))
    return f, y


def test_acp_band_power_arithmetic_on_a_synthetic_spectrum():
    f, y = synthetic_acp()
    t = H.acp_table(f, y, H.ACP_RBW, 430e6, n_avg=1000)
    assert t["channel_dbm"] == pytest.approx(-10.0, abs=0.4)
    rows = {r["offset_khz"]: r for r in t["rows"]}
    assert set(rows) == {s * k for k in H.ACP_OFFSETS_KHZ for s in (-1, 1)}
    # +-25 kHz: the 34 kHz band 8..42 kHz holds 9 kHz of the channel itself (9 kHz of 34 kHz = -5.8 dB) plus skirt: dominated by the channel edge
    assert rows[25]["dbc"] == pytest.approx(10 * math.log10(9.0 / 34.0 + 10 ** -5.0 * 25.0 / 34.0), abs=0.6)
    assert rows[50]["dbc"] == pytest.approx(-50.0, abs=0.8)                  # inside the -50 dBc skirt (33..67 kHz)
    assert rows[100]["dbc"] == pytest.approx(-55.0, abs=0.8) and rows[-100]["dbc"] == pytest.approx(-55.0, abs=0.8)
    assert not rows[50]["noise_limited"]


def test_acp_subtracts_noise_and_flags_it():
    # noise -80 dBm per bin: about -59.5 dBc in a 34 kHz band against the -10 dBm channel; the skirts are -80 / -90 dBc
    f, y = synthetic_acp(skirt_dbc=(-80.0, -90.0), noise_dbm_bin=-80.0)
    t = H.acp_table(f, y, H.ACP_RBW, 430e6, n_avg=1000)
    rows = {r["offset_khz"]: r for r in t["rows"]}
    assert rows[100]["raw_dbc"] == pytest.approx(-59.5, abs=1.0) and rows[100]["noise_limited"]
    assert rows[100]["dbc"] is None or rows[100]["dbc"] < -80.0               # the subtraction removes the noise (what is left is at or below the skirt)
    f2, y2 = synthetic_acp(skirt_dbc=(-45.0, -52.0), noise_dbm_bin=-120.0)
    t2 = H.acp_table(f2, y2, H.ACP_RBW, 430e6, n_avg=1000)
    assert not any(r["noise_limited"] for r in t2["rows"] if abs(r["offset_khz"]) >= 40)
    one = H.trace_noise_dbm(f, y, 430e6, n_avg=1)
    many = H.trace_noise_dbm(f, y, 430e6, n_avg=1000)
    assert one - many == pytest.approx(1.76, abs=0.05)


def test_obw_of_a_flat_channel():
    f, y = synthetic_acp(skirt_dbc=(-90.0, -90.0), noise_dbm_bin=-130.0)
    w = H.obw_hz(f, y, 430e6, H.trace_noise_dbm(f, y, 430e6, n_avg=1000))
    assert w == pytest.approx(0.99 * 34e3, abs=1.5e3)


def test_p1db_on_a_rapp_curve():
    def out(dbfs, a_sat=9.0, p=3.0, fs=12.0):
        a_in = fs + dbfs
        return a_in - (10 / p) * math.log10(1 + 10 ** (p * (a_in - a_sat) / 10))
    rows = [{"dbfs": l, "tone_dbm": out(l), "floor_dbm": -90.0} for l in range(-30, 1, 3)]
    rows, p1 = H.p1db(rows)
    assert rows[0]["compression_db"] == pytest.approx(0.0, abs=0.01)
    assert p1 is not None and 5.0 < p1 < 11.0
    comp = [r["compression_db"] for r in rows]
    assert comp == sorted(comp) and comp[-1] > 1.0
    flat = [{"dbfs": l, "tone_dbm": 12.0 + l, "floor_dbm": -90.0} for l in range(-30, 1, 3)]
    assert H.p1db(flat)[1] is None


def test_step_rules():
    # expected rise 3 dB: a rise of 5.0 passes, 5.1 stops; a rise of -0.1 (3.1 short) marks compression; 0.5 short is fine
    assert H.step_reasons((-10.0, -90.0), -27, -5.0, -90.0, 3.0) == (None, False)
    assert H.step_reasons((-10.0, -90.0), -27, -4.9, -90.0, 3.0)[0]
    assert H.step_reasons((-10.0, -90.0), -27, -10.1, -90.0, 3.0) == (None, True)
    assert H.step_reasons((-10.0, -90.0), -27, -7.5, -90.0, 3.0) == (None, False)
    assert H.step_reasons(None, -27, 0.0, -90.0, 3.0) == (None, False)
    assert H.step_reasons((-85.0, -90.0), -27, 5.0, -90.0, 3.0) == (None, False)    # last reading in the noise: not judged
    assert H.next_pred(10.0, None, 3.0) == 10.0 and H.next_pred(10.0, 5.0, 3.0) == 10.0 and H.next_pred(10.0, 6.0, 3.0) == 11.0


def test_qam64_stream_properties(tmp_path, monkeypatch):
    c = 0.0819 + 0.0741j
    x = H.build_qam64_stream(6, c=c, peak_dbfs=-8.0, seed=3)
    assert len(x) == 6 * 150000
    y = x - c
    assert np.max(np.abs(y)) == pytest.approx(10 ** (-8.0 / 20), rel=1e-6)
    papr = 20 * math.log10(np.max(np.abs(y)) / math.sqrt(np.mean(np.abs(y) ** 2)))
    assert 6.0 < papr < 10.0
    spec = np.abs(np.fft.fftshift(np.fft.fft(y[:1 << 17] * np.hanning(1 << 17)))) ** 2
    f = np.fft.fftshift(np.fft.fftfreq(1 << 17, 1 / 150000))
    cum = np.cumsum(spec) / spec.sum()
    obw = np.interp(0.995, cum, f) - np.interp(0.005, cum, f)
    assert 30e3 < obw < 38e3                                                  # 28.3 ksym/s x 1.2 = 34 kHz
    assert np.max(np.abs(np.r_[x.real, x.imag])) <= S.CLIP_FS
    monkeypatch.setattr(H, "FILES", tmp_path)
    p, chk = H.write_stream("q.i2sf", x)
    assert chk["seconds"] == pytest.approx(6.0) and chk["peak_comp_fs"] <= S.CLIP_FS


def test_suggest_points_and_parse():
    assert H.parse_points("3,4@-9 3,7@-0.5") == [((3, 4), -9.0), ((3, 7), -0.5)]
    pw = {"limits": {"main": {"gain": [3, 4], "max_level_dbfs": -0.94}},
          "rows_main": [{"gain": [3, 4], "dbfs": l, "tone_dbm": 15.96 + l, "floor_dbm": -90.0, "compression_db": 0.0} for l in (-12.0, -9.0, -6.0, -3.0, -0.94)],
          "rows_mixer": [{"gain": [3, 6], "dbfs": -3.0, "tone_dbm": 18.0, "floor_dbm": -90.0, "compression_db": 0.8}]}
    pts = H.suggest_spectrum_points(pw)
    assert pts[0][2] == "linear" and pts[0][1] == -9.0 and pts[1][1] == -0.94 and pts[2] == ((3, 6), -3.0, "near_compression")


# ---- the simulated rig ------------------------------------------------------------------------------------------------------------------------
class Rig:
    """J2 chain + board + FSU in one: what the fake burst plays decides what the fake FSU shows."""

    def __init__(self, a_sat=40.0, p=3.0, gain_err_db=0.0, lo_corrected_dbm=-48.0, lo_unc_dbm=-3.1, jump_db=0.0, jump_at=None, overload_at=None):
        self.a_sat, self.p, self.gain_err_db = a_sat, p, gain_err_db
        self.lo_corrected_dbm, self.lo_unc_dbm = lo_corrected_dbm, lo_unc_dbm
        self.jump_db, self.jump_at, self.overload_at = jump_db, jump_at, overload_at
        self.cur = None
        self.bursts, self.ends, self.setups, self.args, self.n_tone = [], 0, [], [], 0
        self.rng = np.random.default_rng(1)
        self.fsu_settings = {}

    def out_dbm(self, gain, env_dbfs):
        a_in = T.FS_TONE_DBM_LOWEST + T.gain_scale_db(*gain) + self.gain_err_db + env_dbfs
        comp = (10 / self.p) * math.log10(1 + 10 ** (self.p * (a_in - self.a_sat) / 10))
        return a_in - comp


class FakeBurst:
    rig = None

    def __init__(self, *args, command=None):
        r = FakeBurst.rig
        self.args, self.command = list(args), command
        r.args.append(self.args)
        self.lines, self.t, self.temp_end, self.loop, self.result = [], {}, 50000, None, None
        self.ev = {k: threading.Event() for k in ("tx_on", "play", "tx_off", "pa_tx_on", "done")}
        kw = {}
        for i, v in enumerate(self.args):
            if v.startswith("--") and i + 1 < len(self.args) and not self.args[i + 1].startswith("--"):
                kw[v] = self.args[i + 1]
        g = (int(kw.get("--dac-gain", 0)), int(kw.get("--mixer-gain", 0)))
        c = complex(float(kw.get("--i-dc", 0)), float(kw.get("--q-dc", 0)))
        if self.args[:1] == ["play"]:
            chk = S.check_file(kw["--file"])
            hdr, w = S.F.read_file(kw["--file"])
            y = S.F.to_complex(w, hdr)
            y = y - y.mean()                                                          # the offset c is not part of the tone / stream amplitude
            chk["env_peak_dbfs"] = 20 * math.log10(float(np.max(np.abs(y))))
            assert "--fsu-cabling" in self.args and float(kw["--j2-limit-dbm"]) == H.J2_LIMIT_DBM
            pred = float(kw["--pred-dbm"])
            assert pred <= H.J2_LIMIT_DBM
            d = {"kind": "play", "gain": g, "env": chk["env_peak_dbfs"], "pred": pred, "file": kw["--file"]}
            d["tone_dbm"] = r.out_dbm(g, chk["env_peak_dbfs"])
        elif self.args[:1] == ["burst"]:
            assert float(kw["--pred-dbm"]) <= 10.0
            d = {"kind": "burst", "gain": g, "c": c, "zeros": "--zeros" in self.args, "pred": float(kw["--pred-dbm"])}
            d["tone_dbm"] = None if d["zeros"] else r.out_dbm(g, float(kw["--dbfs"]))
        else:
            d = {"kind": "other"}
        r.n_tone += 1
        if r.jump_at is not None and d.get("tone_dbm") is not None and r.n_tone == r.jump_at:
            d["tone_dbm"] += r.jump_db
        r.cur = d
        r.bursts.append(d)
        self.t["play"] = time.time()
        self.ev["play"].set()

    def wait(self, key, timeout):
        return self.ev[key].wait(0.1)

    def finish(self, timeout):
        self.ev["done"].set()
        return 0

    def stop(self):
        self.ev["done"].set()

    def text(self):
        return "\n".join(self.lines)

    def placement(self):
        return "Placement: fake"


class FakeFSU:
    def __init__(self, rig):
        self.rig, self.idn, self.cfg, self.closed, self.cont = rig, "FAKE FSU", {}, False, False

    def setup(self, center, span, rbw, points=1251, detector="RMS", att=20, ref=10, mode="WRIT", count=1, level_offset=None, **k):
        self.cfg = dict(center=center, span=span, rbw=rbw, points=points, detector=detector, att=att, ref=ref, mode=mode, count=count, offset=level_offset)
        assert att >= 20 and level_offset == 20.0

    def send(self, cmd):
        self.rig.fsu_settings.setdefault("sent", []).append(cmd)

    def query(self, q):
        return '"B10,B16,B25"' if q == "*OPT?" else "x"

    def single(self):
        pass

    def continuous(self):
        self.cont = True

    def close(self):
        self.closed = True

    def overload(self):
        r = self.rig
        if r.overload_at is not None and len([1 for _ in r.bursts]) >= r.overload_at:
            return {"raw": 1, "rf": True}
        return {"raw": 0}

    def trace(self):
        r, d, cfg = self.rig, self.rig.cur, self.cfg
        n, span, c = cfg["points"], cfg["span"], cfg["center"]
        f = np.linspace(c - span / 2, c + span / 2, n)
        floor = -100.0
        p = np.full(n, 10 ** (floor / 10)) * (1 + 0.05 * r.rng.standard_normal(n))
        add = lambda f0, dbm, w=0.0: p.__iadd__(10 ** (dbm / 10) * (np.abs(f - f0) <= max(w, span / (n - 1)) / 2 + 1e-9))   # noqa: E731
        if d["kind"] == "burst" and span <= 6e3:                                       # the LO line sweeps of `lo`
            lo = r.lo_unc_dbm if d["c"] == 0 else r.lo_corrected_dbm + 0.6 * r.rng.standard_normal()
            add(c, lo, 400.0)
        elif span == 40e3:                                                              # group 4b sweep: LO, tone, image
            tone = d["tone_dbm"] if d["tone_dbm"] is not None else -90.0
            add(c, r.lo_corrected_dbm, 300.0)
            add(c + 10e3, tone, 300.0)
            add(c - 10e3, tone - 47.0, 300.0)
        elif span == H.ACP_SPAN:                                                        # 64-QAM stream: channel at the file's mean level
            f2, y2 = synthetic_acp(center=c, level_dbm=r.out_dbm(d["gain"], d["env"]) - 7.5, noise_dbm_bin=-105.0, n=n, span=span)
            return f2, y2
        elif span == H.WIDE_SPAN:
            add(c + 3.2e6, -75.0, 25e3)
            add(c - 6.0e6, -80.0, 25e3)
        elif span == H.HARM_SPAN:
            add(c, -70.0 if abs(c - 860e6) < 1 else -85.0, 25e3)
        y = 10 * np.log10(p)
        if r.jump_at is None and d.get("kind") == "x":
            pass
        return f, y


@pytest.fixture
def rig(monkeypatch, tmp_path):
    r = Rig()
    FakeBurst.rig = r
    monkeypatch.setattr(B, "TxBurst", FakeBurst)
    monkeypatch.setattr(B, "board_setup", lambda res, a, freq_mhz=None, offset_hz=0, rx=None: res.update(board_id=a.board_id))
    monkeypatch.setattr(B, "sync_up", lambda: None)

    def end(res):
        r.ends += 1
        res["end"] = {"rc": 0}
        return True
    monkeypatch.setattr(B, "board_end", end)
    monkeypatch.setattr(G4, "open_fsu", lambda a: FakeFSU(r))
    monkeypatch.setattr(H, "FILES", tmp_path / "files")
    monkeypatch.setattr(H, "OUT", tmp_path / "out")
    monkeypatch.setattr(H, "sync_file", lambda p: str(p))
    r.tmp = tmp_path
    return r


def run(step, *extra):
    return H.main([step] + PADS + CONF + list(extra))


def result(rig, step):
    return json.loads((rig.tmp / "out" / ("%s.json" % step)).read_text())


# ---- whole runs --------------------------------------------------------------------------------------------------------------------------------
def test_power_complete_run_stays_below_the_limit(rig):
    assert run("power") == 0
    d = result(rig, "power")
    assert rig.ends == 1 and d["end_ok"] and d["stop"] is None
    rows = d["rows_main"]
    assert [r["dbfs"] for r in rows][:3] == [-30.0, -27.0, -24.0] and rows[-1]["dbfs"] == pytest.approx(d["limits"]["main"]["max_level_dbfs"])
    assert all(b["pred"] <= 22.0 for b in rig.bursts if b["kind"] == "play") and all(r["max_dbm"] <= 22.0 for r in rows + d["rows_mixer"])
    assert all(a for a in rig.args if a[0] == "play")                         # every burst of power is a play step with the file
    tone = [r["tone_dbm"] for r in rows]
    assert tone[1] - tone[0] == pytest.approx(3.0, abs=0.3)                   # the AM/AM of an ideal chain: slope 1
    assert d["p1db_main_dbm"] is None and d["summary"]["max_j2_dbm"] <= 22.0
    assert {r["gain"][1] for r in d["rows_mixer"]} == {5, 6, 7}
    r7 = [r for r in d["rows_mixer"] if r["gain"][1] == 7]
    assert all(r["pred_j2_dbm"] <= 22.0 for r in r7)
    for r in rows:
        assert r["fsu_mixer_dbm"] == pytest.approx(r["max_dbm"] - 40.0)


def test_power_compression_marks_and_ends_the_sweep(rig):
    rig.a_sat, rig.p = 9.0, 10.0                                              # hard knee at +9 dBm input-referred
    assert run("power") == 0
    d = result(rig, "power")
    rows = d["rows_main"]
    assert rows[-1].get("compression_marker") and "compression" in d["ended"]["main"]
    assert rows[-1]["compression_db"] >= H.COMPRESSION_END_DB and rows[-1]["dbfs"] < d["limits"]["main"]["max_level_dbfs"] - 0.5   # ended before the peak limit
    assert d["p1db_main_dbm"] is not None and 5.0 < d["p1db_main_dbm"] < 10.0
    assert rig.ends == 1 and d["summary"]["compression_marked"]


def test_power_a_jump_stops_the_run_and_runs_end(rig):
    rig.jump_db, rig.jump_at = 6.0, 4                                         # the 4th reading rises 6 dB more than expected
    assert run("power") == 1
    d = result(rig, "power")
    assert "rose" in d["stop"] and len(d["rows_main"]) == 4 and rig.ends == 1 and d["end_ok"]


def test_power_overload_stops_and_runs_end(rig):
    rig.overload_at = 3
    assert run("power") == 1
    d = result(rig, "power")
    assert "overload" in d["stop"].lower() and rig.ends == 1


def test_power_a_level_above_the_j2_limit_is_never_started(rig, monkeypatch):
    monkeypatch.setattr(H, "J2_LIMIT_DBM", 5.0)                               # tightened: the first steps pass, the ones above it end the sweep
    assert run("power", "--mixer-codes", "5") == 0
    d = result(rig, "power")
    assert all(b["pred"] <= 5.0 for b in rig.bursts if b["kind"] == "play") and rig.bursts
    assert "main" in d["ended"] and "above" in d["ended"]["main"] and rig.ends == 1


@pytest.mark.parametrize("exc", [KeyboardInterrupt, RuntimeError])
def test_every_exception_runs_end(rig, monkeypatch, exc):
    n = {"k": 0}
    orig = FakeFSU.single

    def boom(self):
        n["k"] += 1
        if n["k"] == 3:
            raise exc("boom")
    monkeypatch.setattr(FakeFSU, "single", boom)
    with pytest.raises(exc):
        run("power")
    assert rig.ends == 1
    d = result(rig, "power")
    assert d["end_ok"] and "boom" in d["exception"]
    monkeypatch.setattr(FakeFSU, "single", orig)


def test_end_runs_when_the_fsu_does_not_open(rig, monkeypatch):
    def nope(a):
        raise OSError("no FSU")
    monkeypatch.setattr(G4, "open_fsu", nope)
    with pytest.raises(OSError):
        run("lo")
    assert rig.ends == 1


def test_lo_verdict_run_met_and_not_met(rig):
    fs = T.FS_TONE_DBM_LOWEST + T.gain_scale_db(3, 4)
    c = H.c_for(H.H89.stored_c0(H.BOARD_ID, 430.0), (3, 4))
    m64 = H.mean64_dbm(fs, c)
    rig.lo_corrected_dbm = m64 - 38.0
    assert run("lo", "--gains", "0,0 3,4") == 0
    d = result(rig, "lo")
    v = d["verdict"]
    assert len(v["lo_readings_dbm"]) == 5 and v["met"] and abs(v["ratio_db"] - 38.0) < 2.0
    assert rig.ends == 1 and d["compare_0089"]["loop_suppression_db"] == 33.9
    assert d["points"][0]["gain"] == [0, 0]                                   # ascending order: the lowest gain first
    assert all(b["pred"] <= 10.0 for b in rig.bursts if b["kind"] == "burst")
    assert all(a[0] == "burst" for a in rig.args)                             # the LO steps never use `play`
    # not met: a worse residual
    rig.bursts.clear()
    rig.args.clear()
    rig.lo_corrected_dbm = m64 - 31.0
    assert run("lo", "--gains", "3,4") == 0
    v2 = result(rig, "lo")["verdict"]
    assert v2["met"] is False and v2["margin_db"] < 0 and "NOT MET" in v2["verdict"]
    assert rig.ends == 2


def test_lo_uncorrected_jump_stops(rig, monkeypatch):
    calls = {"n": 0}

    class Bad(FakeFSU):
        def trace(self):
            f, y = super().trace()
            if self.cfg["span"] <= 6e3 and self.rig.cur["c"] == 0:
                calls["n"] += 1
                if calls["n"] > 8:                                            # the second gain's uncorrected line is 10 dB higher
                    y = y + 10.0
            return f, y
    monkeypatch.setattr(G4, "open_fsu", lambda a: Bad(rig))
    assert run("lo", "--gains", "0,0 3,0") == 1
    d = result(rig, "lo")
    assert "uncorrected LO line rose" in d["stop"] and rig.ends == 1


def test_spectrum_run_acpr_obw_harmonics(rig):
    assert run("spectrum", "--levels", "3,4@-6.94 3,4@-1.22", "--qam-seconds", "6", "--tone-seconds", "4") == 0
    d = result(rig, "spectrum")
    assert len(d["points"]) == 2 and rig.ends == 1
    for pt in d["points"]:
        acp = pt["acp"]
        assert acp["obw99_hz"] == pytest.approx(0.99 * 34e3, abs=2e3)
        rows = {r["offset_khz"]: r["dbc"] for r in acp["rows"]}
        assert rows[50] == pytest.approx(-50.0, abs=1.0) and rows[100] == pytest.approx(-55.0, abs=1.0)
        assert pt["spurs"]["harm2_dbc"] == pytest.approx(-70.0 - acp["channel_dbm"], abs=3.0)
        assert pt["spurs"]["wide"]["lines"] and pt["image_dbc"] == pytest.approx(-47.0, abs=1.5)
        assert pt["file"]["papr_db"] > 6.0
    plays = [b for b in rig.bursts if b["kind"] == "play"]
    assert len(plays) == 6 and all(b["pred"] <= 22.0 for b in plays)
    assert any("SENS:AVER:TYPE LIN" in s for s in rig.fsu_settings["sent"])


def test_spectrum_refuses_a_level_above_the_limit_before_any_burst(rig):
    assert run("spectrum", "--levels", "3,4@-0.2", "--qam-seconds", "6") == 1
    d = result(rig, "spectrum")
    assert "above the limit" in d["stop"] and not rig.bursts and rig.ends == 1
    assert run("spectrum", "--qam-seconds", "6") == 1                         # no power.json and no --levels
    assert "power.json" in result(rig, "spectrum")["stop"]


def test_options_reports_the_missing_evm_option(rig):
    assert run("options") == 0
    d = result(rig, "options")
    assert d["options"] == ["B10", "B16", "B25"] and d["evm_option"] is False and rig.ends == 0 and not rig.bursts


def test_product_is_refused_by_the_tool_before_any_step(rig):
    assert run("product", "--product-max-dc", "0.5") == 1                    # a box of 0.5 FS at (3,4): above +10 dBm even with the 0089 model
    d = result(rig, "product")
    assert "refuses before any step" in d["stop"] and d["refused_by_tool"] and not rig.bursts and rig.ends == 1
    assert "--target-readings" in d["tool_argv"] and d["tool_argv"][d["tool_argv"].index("--dac-gain") + 1] == "3"
