# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0033 item 3c: analysis.threshold_check --split-by-shaping on a synthetic on-air log and burst list."""
import csv
import datetime as dt
import json

import numpy as np
import pytest

from analysis import threshold_check as T

MODE, RATE = "16-QAM 2/3", "28.3k"
T0 = dt.datetime(2026, 11, 2, 8, 0, 0, tzinfo=dt.timezone.utc)


def iso(t):
    return (T0 + dt.timedelta(seconds=t)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def write_log(p, first0=65500, ncyc=4, n=40, dur=20.0, with_option=True):
    """Cycles of n bursts, 20 s each, counters starting at first0 (wraps), alternating default / kaiser6."""
    rid = iso(0)
    lines = []
    for c in range(ncyc):
        lines.append({"event_utc": iso(c * dur + 1), "start_utc": rid, "callsign": "OE3TEC", "event": "ladder_cycle", "cycle": c,
                      "shaping": "kaiser6" if c % 2 else "plain", "t_s": c * dur, "first_counter": (first0 + c * n) & 0xFFFF,
                      "last_counter": (first0 + (c + 1) * n - 1) & 0xFFFF, "bursts": n})
    lines.append({"start_utc": rid, "status": "ok", "tx_start_utc": iso(0), "alternate_rrc_window": 6.0 if with_option else None})
    lines.append({"start_utc": iso(5000), "status": "ok", "tx_start_utc": iso(5000), "power_schedule": "x"})     # other run
    p.write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def write_bursts(p, rows):
    with open(p, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["seq", "mode", "rate", "status", "t_s", "snr_db", "hdr_ok", "pay_ok", "impulse", "truncated"])
        for seq, t, ok in rows:
            w.writerow([seq, MODE, RATE, "found", f"{t:.3f}", "12.0", True, ok, False, False])


def make(tmp_path, rows, **kw):
    log = tmp_path / "onair.jsonl"
    write_log(log, **kw)
    stem = "rec_rtlsdr_20261102T075950Z"           # 10 s before T0 (name stamp is the fallback, sigmf below overrides)
    meta = tmp_path / f"{stem}.sigmf-meta"
    meta.write_text(json.dumps({"global": {}, "captures": [{"core:datetime": iso(-10)}]}))
    b = tmp_path / f"{stem}_bursts.csv"
    write_bursts(b, rows)
    return log, b


def test_wilson_and_newcombe():
    lo, hi = T.wilson(0, 100)
    assert lo == 0.0 and hi == pytest.approx(0.0370, abs=1e-3)
    lo, hi = T.wilson(50, 100)
    assert (lo, hi) == pytest.approx((0.4038, 0.5962), abs=1e-3)
    d, lo, hi = T.newcombe_diff(10, 100, 20, 100)
    assert d == pytest.approx(0.1) and lo == pytest.approx(0.0001, abs=1e-3) and hi == pytest.approx(0.2, abs=2e-2)
    d, lo, hi = T.newcombe_diff(30, 300, 30, 300)
    assert d == 0 and lo == pytest.approx(-hi) and hi > 0


def test_assign_with_wrap_and_time():
    log = None
    cyc = [{"shaping": "default", "first": 65500, "n": 40, "t0": 100.0, "t1": 120.0},
           {"shaping": "kaiser6", "first": 4, "n": 40, "t0": 120.0, "t1": 140.0}]
    assert T.assign_shaping(65535, 105.0, cyc) == "default"
    assert T.assign_shaping(3, 105.0, cyc) == "default"           # wrapped part of cycle 0 (65500 + 39 = 3)
    assert T.assign_shaping(4, 125.0, cyc) == "kaiser6"
    assert T.assign_shaping(4, 105.0, cyc) is None               # seq fits cycle 1 but time does not
    assert T.assign_shaping(65535, 500.0, cyc) is None           # same seq 3.6 h later: time disambiguates
    assert T.assign_shaping(4, 141.0, cyc) == "kaiser6"          # inside tolerance
    assert T.assign_shaping(4, 200.0, cyc) is None and log is None


def test_load_cycles_skips_runs_without_option(tmp_path):
    log = tmp_path / "l.jsonl"
    write_log(log, with_option=False)
    # shaping labels contain kaiser -> still counted (option evidently used); remove them -> skipped
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    for x in lines:
        if x.get("event") == "ladder_cycle":
            x["shaping"] = "default"
    log.write_text("\n".join(json.dumps(x) for x in lines))
    assert T.load_cycles(log) == []


def test_split_counts_unassigned_and_too_small(tmp_path):
    rows = []
    # cycle 0 (default, seq 65500..65539 wrapping, t 0..20), cycle 1 (kaiser, seq 4..43, t 20..40); burst t_s relative to rec start (-10 s)
    for c, fail in ((0, 5), (1, 15)):
        for i in range(40):
            seq = (65500 + c * 40 + i) & 0xFFFF
            rows.append((seq, 10 + c * 20 + 0.4 * i, i >= fail))
    rows.append((30000, 15.0, True))                                # seq in no cycle
    rows.append((65500, 3 * 3600 + 15.0, True))                     # seq fits, time does not
    log, b = make(tmp_path, rows)
    res = T.split_by_shaping({"x": b}, log)
    info = res["runs"]["x"]
    assert info["assigned"] == 80 and info["unassigned_no_cycle"] == 2 and res["unassigned"] == 2
    assert info["start_utc_source"] == "sigmf"
    r = res["rows"][0]
    assert (r["n_default"], r["n_kaiser"]) == (40, 40) and r["too_small"]
    assert r["per_default"] == pytest.approx(5 / 40) and r["per_kaiser"] == pytest.approx(15 / 40)
    assert r["per_diff"] == pytest.approx(0.25) and r["per_diff_lo"] < 0.25 < r["per_diff_hi"]
    assert r["per_default_lo"] < r["per_default"] < r["per_default_hi"]


def test_large_groups_not_too_small_and_cli(tmp_path, capsys):
    rng = np.random.default_rng(3)
    rows = []
    n = 150
    log = tmp_path / "onair.jsonl"
    write_log(log, first0=100, ncyc=2, n=n, dur=100.0)
    for c, p in ((0, 0.05), (1, 0.30)):
        for i in range(n):
            rows.append(((100 + c * n + i) & 0xFFFF, 10 + c * 100 + 0.6 * i, bool(rng.random() >= p)))
    meta = tmp_path / "rec_rtlsdr_20261102T075950Z.sigmf-meta"
    meta.write_text(json.dumps({"global": {}, "captures": [{"core:datetime": iso(-10)}]}))
    b = tmp_path / "rec_rtlsdr_20261102T075950Z_bursts.csv"
    write_bursts(b, rows)
    out = tmp_path / "out"
    res = T.main([f"x={b}", "--split-by-shaping", str(log), "--out", str(out)])
    r = res["rows"][0]
    assert not r["too_small"] and r["per_diff"] > 0.1 and r["per_diff_lo"] > 0
    assert json.loads((out / "split_by_shaping.json").read_text())["rows"][0]["n_kaiser"] == n
    assert "too small" not in capsys.readouterr().out
