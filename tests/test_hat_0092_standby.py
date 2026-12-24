# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0092 H.3 (bench/hat_0092_standby.py): refusals, state order, the readings' arithmetic, whole runs against a fake FSU and a fake board
(every way out runs the board `end`), the result fields, and a plan that touches nothing. No hardware."""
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
from bench import hat_0090_fsu as H90  # noqa: E402
from bench import hat_0091_lo as L  # noqa: E402
from bench import hat_0092_standby as S  # noqa: E402
from bench import hat_group4 as G4  # noqa: E402
from bench import hat_txcal as B  # noqa: E402

PADS = ["--pads-db", "20", "--pads-watt", "1"]
CONF = ["--cabling-confirmed"]


class Rig:
    def __init__(self):
        self.events, self.ends, self.args = [], 0, []
        self.line = {"A": -90.0, "Bt": -75.0, "B": -40.0, "Ct": -80.0, "C": -52.0}
        self.cur = "A"
        self.overload_at = None
        self.n_sweeps = 0


class FakeBurst:
    rig = None

    def __init__(self, *args, command=None):
        r = FakeBurst.rig
        self.args = list(args)
        r.args.append(self.args)
        kw = {self.args[i]: self.args[i + 1] for i in range(len(self.args) - 1) if self.args[i].startswith("--")}
        mode = kw["--mode-bits"]
        corr = "c_d" in kw["--file"]
        r.cur = {("tx-only", False): "Bt", ("tx-driver", False): "B", ("tx-only", True): "Ct", ("tx-driver", True): "C"}[(mode, corr)]
        r.events.append(("burst", r.cur))
        assert "--fsu-cabling" in self.args and float(kw["--j2-limit-dbm"]) == H90.J2_LIMIT_DBM and float(kw["--pred-dbm"]) <= H90.J2_LIMIT_DBM
        self.t, self.temp_end = {"play": time.time()}, 50000
        self.ev = {"play": threading.Event()}
        self.ev["play"].set()

    def wait(self, key, timeout):
        return True

    def finish(self, timeout):
        return 0

    def stop(self):
        FakeBurst.rig.events.append(("stop", FakeBurst.rig.cur))

    def text(self):
        return ""

    def placement(self):
        return "Placement: fake"


class FakeFSU:
    def __init__(self, rig):
        self.rig, self.idn, self.cfg, self.closed, self.cont = rig, "FAKE FSU", {}, False, False

    def setup(self, center, span, rbw, points=1251, detector="RMS", att=20, ref=10, mode="WRIT", count=1, level_offset=None, **k):
        assert att >= 20 and level_offset == 20.0
        self.cfg = dict(center=center, span=span, rbw=rbw, points=points, detector=detector)

    def single(self):
        self.rig.n_sweeps += 1

    def continuous(self):
        self.cont = True

    def close(self):
        self.closed = True

    def overload(self):
        r = self.rig
        return {"raw": 1 if r.overload_at is not None and r.n_sweeps >= r.overload_at else 0}

    def trace(self):
        r, c = self.rig, self.cfg
        f = np.linspace(c["center"] - c["span"] / 2, c["center"] + c["span"] / 2, c["points"])
        p = np.full(len(f), 10 ** (-140.0 / 10) * c["rbw"])                # -140 dBm/Hz density: flat noise
        p = p + 10 ** (r.line[r.cur] / 10) * (np.abs(f - c["center"]) <= max(300.0, c["span"] / len(f)))
        return f, 10 * np.log10(p)


@pytest.fixture
def rig(monkeypatch, tmp_path):
    r = Rig()
    FakeBurst.rig = r
    monkeypatch.setattr(B, "TxBurst", FakeBurst)
    monkeypatch.setattr(B, "board_setup", lambda res, a, freq_mhz=None, offset_hz=0, rx=None: r.events.append(("setup", None)))
    monkeypatch.setattr(B, "sync_up", lambda: None)

    def end(res):
        r.ends += 1
        res["end"] = {"rc": 0}
        return True
    monkeypatch.setattr(B, "board_end", end)
    monkeypatch.setattr(G4, "open_fsu", lambda a: FakeFSU(r))
    monkeypatch.setattr(S, "OUT", tmp_path / "out")
    monkeypatch.setattr(H90, "sync_file", lambda p: str(p))
    monkeypatch.setattr(L, "FILES", tmp_path / "files")
    (tmp_path / "files").mkdir()
    for n in ("idle_zeros.i2sf", "idle_c_d3m4.i2sf"):
        (tmp_path / "files" / n).write_bytes(b"")
    monkeypatch.setattr(S, "SB_SWEEP_S", 0.0)
    monkeypatch.setattr(H90, "SWEEP_S", 0.0)
    r.tmp = tmp_path
    return r


def run(*extra, step="run"):
    return S.main([step] + PADS + CONF + list(extra))


def result(rig, label="run"):
    return json.loads((rig.tmp / "out" / ("standby_%s.json" % label)).read_text())


# ---- refusals ---------------------------------------------------------------------------------------------------------------------------------
def test_refusals_before_anything(rig):
    for bad in (["--pads-db", "10", "--pads-watt", "1"], ["--pads-db", "20", "--pads-watt", "0.5"], PADS + ["--fsu-att-db", "10"]):
        with pytest.raises(SystemExit):
            S.parse(["run"] + bad + CONF)
    with pytest.raises(SystemExit, match="--cabling-confirmed"):
        S.parse(["run"] + PADS)
    S.parse(["plan"] + PADS)
    for bad in ("A,A", "X", "A,B,D0", ""):
        with pytest.raises(SystemExit):
            S.parse(["plan"] + PADS + ["--states", bad])
    assert rig.events == [] and rig.ends == 0


def test_a_prediction_above_the_limit_is_refused_before_the_tx_bits(rig, monkeypatch):
    monkeypatch.setattr(S, "state_pred", lambda n, c0: None if n == "A" else H90.J2_LIMIT_DBM + 0.1)
    with pytest.raises(SystemExit, match="above the limit"):
        run()
    assert not [e for e in rig.events if e[0] == "burst"] and rig.events == []        # nothing touched, not even the board setup
    with pytest.raises(SystemExit):
        S.build_plan(S.parse(["plan"] + PADS))


# ---- arithmetic ---------------------------------------------------------------------------------------------------------------------------------
def test_channel_reading_density_and_exclusion():
    f = np.linspace(430e6 - 25e3, 430e6 + 25e3, 1001)
    p = np.full(1001, 10 ** (-110 / 10))                                   # dBm per bin, RBW 300 Hz
    p[np.abs(f - 430e6) <= 300] += 1e-3                                    # a strong line inside the excluded +-1 kHz
    r = S.channel_reading(f, [10 * np.log10(p)] * 3, 430e6)
    assert r["density_dbm_hz"] == pytest.approx(-110 - 10 * math.log10(300.0), abs=1e-6)
    assert r["channel_dbm"] == pytest.approx(-110 - 10 * math.log10(300.0) + 10 * math.log10(r["bins"] * 50.0), abs=1e-6)
    assert r["bins"] == int(((np.abs(f - 430e6) <= 17e3) & (np.abs(f - 430e6) > 1e3)).sum())


def test_standby_reading_against_the_limit():
    f = np.linspace(429e6, 431e6, 401)
    y = np.full(401, -100.0)
    y[200] = -50.0
    r = S.standby_reading(f, [y, y - 3], 430e6)
    assert r["max_dbm"] == -50.0 and r["at_center_dbm"] == pytest.approx(10 * math.log10((1e-5 + 10 ** -5.3) / 2))
    assert r["margin_db"] == pytest.approx(-7.0) and r["below_limit"] is False
    y[200] = -70.0
    assert S.standby_reading(f, [y], 430e6)["below_limit"] is True
    assert "not the antenna port" in r["note"]


def test_differences_are_on_minus_off():
    st = {"B": {"lo": {"lo_dbm": -40.0}, "channel": {"channel_dbm": -90.0, "density_dbm_hz": -140.0}, "standby": {"max_dbm": -50.0, "at_center_dbm": -50.0}},
          "Bt": {"lo": {"lo_dbm": -75.0}, "channel": {"channel_dbm": -95.0, "density_dbm_hz": -141.0}, "standby": {"max_dbm": -80.0, "at_center_dbm": -80.0}}}
    d = S.differences(st)
    assert d == {"B_minus_Bt": {"lo_db": 35.0, "channel_db": 5.0, "density_db": 1.0, "standby_max_db": 30.0, "standby_at_center_db": 30.0}}


# ---- plan --------------------------------------------------------------------------------------------------------------------------------------
def test_plan_touches_nothing_and_prints(rig, capsys):
    assert S.main(["plan"] + PADS) == 0
    out = capsys.readouterr().out
    assert "-57" in out and "not the antenna port" in out and "time estimate" in out and "RBW 100 kHz" in out
    assert rig.events == [] and rig.ends == 0 and rig.n_sweeps == 0
    d = json.loads((rig.tmp / "out" / "standby_plan_run.json").read_text())
    assert d["order"] == ["A", "Bt", "B", "Ct", "C"] and d["estimate_s"] > 60
    assert [r["state"] for r in d["states"]] == d["order"] and d["states"][0]["pred_j2_dbm"] is None
    assert all(r["pred_j2_dbm"] <= H90.J2_LIMIT_DBM for r in d["states"][1:])
    assert d["limits"]["min_pads_db"] == 20.0 and d["limits"]["standby_limit_dbm"] == -57.0


# ---- whole runs ---------------------------------------------------------------------------------------------------------------------------------
def test_run_order_result_fields_and_end(rig):
    assert run("--label", "t1") == 0
    d = result(rig, "t1")
    order = [e for e in rig.events if e[0] in ("setup", "burst")]
    assert order[0] == ("setup", None)
    assert [e[1] for e in order[1:]] == ["Bt", "Bt", "B", "B", "Ct", "Ct", "C", "C"]       # two bursts per TX state, in the given order
    assert list(d["states"]) == ["A", "Bt", "B", "Ct", "C"] and d["end_ok"] and d["stop"] is None and rig.ends == 1
    assert "J2 -> pads 20 dB" in d["cabling_text"] and d["standby_limit"]["value_dbm"] == -57.0
    for n, e in d["states"].items():
        assert {"lo", "channel", "standby"} <= set(e)
        assert e["standby"]["note"].startswith("at J2, not the antenna port")
    assert d["states"]["B"]["lo"]["lo_dbm"] == pytest.approx(-40.0, abs=0.3)
    assert d["states"]["A"]["lo"]["lo_dbm"] == pytest.approx(-90.0, abs=0.3)
    assert d["differences"]["B_minus_Bt"]["lo_db"] == pytest.approx(35.0, abs=0.5)
    assert d["differences"]["C_minus_Ct"]["lo_db"] == pytest.approx(28.0, abs=0.5)
    assert all(b["rc"] == 0 for e in d["states"].values() for b in e.get("bursts", []))
    modes = [(a[a.index("--mode-bits") + 1]) for a in rig.args]
    assert modes == ["tx-only", "tx-only", "tx-driver", "tx-driver", "tx-only", "tx-only", "tx-driver", "tx-driver"]


def test_custom_state_order(rig):
    assert run("--states", "C,A") == 0
    assert [e[1] for e in rig.events if e[0] == "burst"] == ["C", "C"] and list(result(rig)["states"]) == ["C", "A"]


@pytest.mark.parametrize("exc", [KeyboardInterrupt, RuntimeError])
def test_every_exception_runs_end(rig, monkeypatch, exc):
    n = {"k": 0}

    def boom(self):
        n["k"] += 1
        if n["k"] == 20:
            raise exc("boom")
    monkeypatch.setattr(FakeFSU, "single", boom)
    with pytest.raises(exc):
        run()
    assert rig.ends == 1
    d = result(rig)
    assert d["end_ok"] and "boom" in d["exception"]
    assert [e for e in rig.events if e[0] == "stop"]                                       # the burst in flight was stopped


def test_overload_stops_and_runs_end(rig):
    rig.overload_at = 25
    assert run() == 1
    d = result(rig)
    assert "overload" in d["stop"] and rig.ends == 1 and d["end_ok"]


def test_end_runs_when_the_fsu_does_not_open(rig, monkeypatch):
    def nope(a):
        raise OSError("no FSU")
    monkeypatch.setattr(G4, "open_fsu", nope)
    with pytest.raises(OSError):
        run()
    assert rig.ends == 1 and rig.events == []


def test_missing_idle_file_stops_before_the_tx(rig):
    (rig.tmp / "files" / "idle_c_d3m4.i2sf").unlink()
    assert run("--states", "A,Ct") == 1
    assert "idle file" in result(rig)["stop"] and not [e for e in rig.events if e[0] == "burst"] and rig.ends == 1


def test_state_a_above_the_idle_limit_stops(rig):
    rig.line["A"] = -10.0
    assert run("--states", "A,B") == 1
    assert "TX off" in result(rig)["stop"] or "above" in result(rig)["stop"]
    assert not [e for e in rig.events if e[0] == "burst"] and rig.ends == 1
