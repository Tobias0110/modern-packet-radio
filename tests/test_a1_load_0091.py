# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis/a1_load_0091.py: the summary of run_board_a1.sh logs (task 0091 U / V.4 / H.3 / H.4)."""
import json

from analysis import a1_load_0091 as A


def _res(case, air, exch, scan, rt, c2, c3, dec, lat_ms, wall_ms, cpu_ms):
    return "RESULT " + json.dumps({
        "case": case, "burst_air_ms": air, "exchange_ms": exch, "exchanges": 5, "stream_s": 10.0, "block": 4096, "scan_ms": scan,
        "load_core": {"0": 0.5, "1": 0.5, "2": c2, "3": c3}, "rt_second_max": rt, "rt_second": {}, "decode_frac": dec, "idle_frac": 0.07,
        "a1_verdict": "PASS", "decoded": {"data_ok": 5, "data_sent": 5},
        "latency_s": {"data_mean": lat_ms / 1e3}, "worker": {"decode_wall_ms": {"mean": wall_ms}, "decode_cpu_ms": {"mean": cpu_ms}},
        "io": {"max_late_ms": 0.02}, "lag_s": {"max": 0.01}})


def _log(tmp_path, name, rt_big, cpu_big):
    lines = ["#info a1_bench_options --span 8 --tx-core 2", "#pass 1",
             _res("idle", 0, 0, 10, 0.09, 0.01, 0.07, 0.0, 0, 0, 0),
             _res("10:7936:0", 523.0, 576.0, 10, rt_big, 0.12, 0.08, 0.10, 40.0, 25.0, cpu_big),
             _res("10:64:0", 15.0, 68.0, 10, 0.2, 0.05, 0.2, 0.02, 12.0, 4.0, 3.0),
             "#pass 2",
             _res("10:7936:0", 523.0, 576.0, 10, rt_big + 0.01, 0.12, 0.08, 0.11, 42.0, 25.0, cpu_big)]
    p = tmp_path / name
    p.write_text("\n".join(lines) + "\n")
    return p


def test_summary_fields(tmp_path):
    s = A.summary(_log(tmp_path, "a.log", 0.30, 20.0), "on")
    assert s["passes"] == 2 and s["results"] == 4
    assert abs(s["rt_second_max"] - 0.31) < 1e-12 and s["rt_second_max_case"] == "10:7936:0"
    assert s["core_load_max"]["2"] == 0.12 and s["core_load_max"]["3"] == 0.2
    assert s["options"] == "--span 8 --tx-core 2"
    # hand-over: only cases with air > 2 x scan (the 15 ms burst of 10:64:0 is not), latency - wall
    assert s["hand_over_cases"] == 2
    assert abs(s["hand_over_ms_mean"] - (15.0 + 17.0) / 2) < 1e-9
    lo, hi = s["burst_frac_range"]
    assert abs(lo - 15 / 68) < 1e-12 and abs(hi - 523 / 576) < 1e-12
    assert s["all_pass"] and s["data_ok"] == 20


def test_compare(tmp_path):
    a = A.summary(_log(tmp_path, "a.log", 0.30, 20.0), "off")
    b = A.summary(_log(tmp_path, "b.log", 0.35, 23.0), "on")
    md = A.compare_md(a, b, "off", "on")
    assert "| 10:7936:0 | 0.310 | 0.360 | 20.00 | 23.00 | +3.00 |" in md
    assert "limit 0.95" in md


def test_pi_checks_hand_over_threshold():
    from analysis import pi_checks_0091 as P
    s = {"cases": [dict(case="idle", air_ms=0, hand_over_ms=None), dict(case="a", air_ms=40, hand_over_ms=60.0),
                   dict(case="b", air_ms=150, hand_over_ms=8.0), dict(case="c", air_ms=500, hand_over_ms=10.0)]}
    h = P.hand_over(s)
    assert h["n"] == 2 and h["mean_ms"] == 9.0 and h["max_ms"] == 10.0
