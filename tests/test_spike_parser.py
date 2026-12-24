# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Tests of cpp-spike/parse_results.py (task 0035 / 0053 item 10) with a sample results file of the x86 test run."""
import copy
import importlib.util
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "tests", "data", "spike_results_x86_sample.txt")
BUDGET = os.path.join(ROOT, "docs", "cpp-port", "performance-budget.json")

spec = importlib.util.spec_from_file_location("parse_results", os.path.join(ROOT, "cpp-spike", "parse_results.py"))
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)


@pytest.fixture(scope="module")
def budget():
    with open(BUDGET) as fh:
        return json.load(fh)


@pytest.fixture(scope="module")
def res():
    return pr.parse_file(SAMPLE)


def test_parse_sections(res):
    assert res["info"]["cores"] == "4"
    assert any(c["name"] == "fft" and c["route"] == "native" for c in res["compile"])
    assert any(c["route"] == "cross" and c["name"] == "eigen_eigen" for c in res["compile"])
    assert any(d["func"] == "dot_f32" for d in res["disasm"])
    assert len(res["meas"]) > 40 and not res["errors"]


def test_budget_file_is_consistent(budget):
    crit = {c["id"]: c for c in budget["criteria"]}
    lim = {k: c["limit"] for k, c in crit.items()}
    # the review 2 placeholders, kept as informational rows (superseded by section 5, planning update 51)
    assert lim["idle_search"] == 0.25 and lim["burst_decode"] == 150 and lim["end_to_kiss"] == 50
    assert lim["whole_receiver"] == 2.0
    assert all(crit[k].get("superseded") for k in ("idle_search", "burst_decode", "end_to_kiss", "whole_receiver"))
    # section 5 criteria A-E as written in performance-budget.md
    assert lim["A_rx_load"] == 0.90 and crit["A_rx_load"]["target"] == 0.70
    assert lim["B_rx_growth"] == 1.10 and lim["B_rx_plus_tx"] == 2.0
    assert lim["C_tail_ack"] == 8
    assert lim["D_jitter_p9999"] == 1000 and lim["D_jitter_max"] == 3000
    assert all(crit[k].get("superseded") for k in ("A_rx_load", "D_jitter_p9999", "D_jitter_max"))
    # planning update 52: A1 / A2 / D1 / D2
    assert lim["A1_rx_load_exchange"] == 0.90 and crit["A1_rx_load_exchange"]["target"] == 0.70
    assert lim["A2_recovery"] == 1000 and lim["D1_ack_chain"] == 14 and lim["D2_xruns"] == 0
    assert lim["viterbi_rate"] == 133000 and lim["channel_fir"] == 1131000


def test_metrics_and_compare(res, budget):
    m = pr.compute_metrics(res, budget)
    assert 0.01 < m["idle_core_fraction"] < 0.5
    assert m["_idle_fft_variant"] == "pffft"
    rows = {r["id"]: r for r in pr.compare(m, budget)}
    # an x86 PC is far above the A7 budget; the old sample has no lines for criteria A-D (task 0061)
    for k in ("idle_search", "burst_decode", "end_to_kiss", "whole_receiver"):
        assert rows[k]["status"] == "info (superseded): PASS"
    assert rows["viterbi_rate"]["status"] == "PASS" and rows["channel_fir"]["status"] == "PASS"
    assert all(rows[k]["status"] == "n/a" for k in ("A1_rx_load_exchange", "A2_recovery", "B_rx_growth", "C_tail_ack",
                                                     "D1_ack_chain", "D2_xruns"))
    assert all(rows[k]["status"] == "info (superseded): n/a" for k in ("A_rx_load", "D_jitter_max"))
    assert pr.verdict(list(rows.values())).startswith("incomplete")


def test_fail_and_missing(res, budget):
    b = copy.deepcopy(budget)
    for c in b["criteria"]:
        if c["id"] == "idle_search":
            c["limit"] = 0.001
        if c["id"] == "viterbi_rate":
            c["limit"] = 1e12
    rows = {r["id"]: r for r in pr.compare(pr.compute_metrics(res, b), b)}
    assert rows["idle_search"]["status"] == "info (superseded): FAIL"  # informational, not in the verdict
    assert rows["viterbi_rate"]["status"] == "FAIL"
    assert "not feasible" in pr.verdict(list(rows.values()))
    rows = pr.compare({}, budget)
    assert all(r["status"].endswith("n/a") for r in rows)
    assert pr.verdict(rows).startswith("incomplete")


def test_load_table(res, budget):
    m = pr.compute_metrics(res, budget)
    loads = pr.load_table(res, budget)
    assert len(loads) == 2 + 2 * len(budget["burst_table"])
    assert abs(loads[0]["load"] - m["idle_core_fraction"]) < 1e-12
    assert loads[1]["cpu_ms"] > loads[0]["cpu_ms"]  # the impulse case costs more
    assert loads[2]["cpu_ms"] < loads[3]["cpu_ms"]  # 250 B costs less than 2 kB


def test_cli_markdown_and_strict(tmp_path):
    out = tmp_path / "r.md"
    assert pr.main([SAMPLE, "--markdown", str(out), "--strict"]) == 1  # criteria A-D have no lines in the old sample
    text = out.read_text()
    assert "Pass / fail" in text and "Compile time" in text and "Eigen against plain (cross)" in text
    empty = tmp_path / "e.txt"
    empty.write_text("#info quick: 0\n")
    assert pr.main([str(empty), "--strict"]) == 1


def _line(**kw):
    return json.dumps(kw)


def test_section5_criteria_from_synthetic_lines(res, budget, tmp_path):
    """criteria A-D from the lines the task 0061 programs emit (bench_pipeline gated + NEON, bench_tx,
    bench_concurrent, jitter as a second file)."""
    extra = [
        _line(bench="pipeline", variant="pffft_fused_gateB", param="idle_second", mode="single", median_s=0.10),
        _line(bench="pipeline", variant="pffft_fused_gateB", param="idle_gate_fft64", mode="single", median_s=0.02),
        _line(bench="pipeline", variant="pffft_fused_gateB", param="idle_search_fft128", mode="single", median_s=0.01),
        _line(bench="pipeline", variant="i16_neon", param="viterbi_64000", mode="single", median_s=0.026, rate=64000 / 0.026),
        _line(bench="tx", variant="neon", param="tail500_plus_ack", mode="single", median_s=0.003),
        _line(bench="concurrent", variant="ratio", param="concurrent_over_alone_cpu", mode="concurrent", value=1.05),
        _line(bench="concurrent", variant="concurrent", param="rx_cpu_per_s_of_input", mode="concurrent", value=0.4),
        _line(bench="concurrent", variant="tx", param="load_at_100pct_occupancy", mode="concurrent", value=0.01),
        _line(bench="tx", variant="scalar", param="resample_226k4_to_192", mode="single", median_s=0.05),
        _line(bench="concurrent", variant="ratio", param="tx_adapt_over_alone_cpu", mode="concurrent", value=1.02),
        _line(bench="concurrent", variant="tx_adapt", param="load_at_100pct_occupancy", mode="concurrent", value=0.06),
    ]
    main = tmp_path / "main.txt"
    main.write_text(open(SAMPLE).read() + "\n".join(extra) + "\n")
    jit = tmp_path / "jitter.txt"
    jit.write_text(_line(bench="jitter", variant="sched_fifo_80", param="period_1000us", mode="single", wakeups=600000,
                         median_us=20, p999_us=80, p9999_us=150, max_us=900.0) + "\n")
    r = pr.merge([pr.parse_file(str(main)), pr.parse_file(str(jit))])
    m = pr.compute_metrics(r, budget)
    gated = pr.load_table(r, budget, gated=True)
    assert gated[0]["load"] == pytest.approx(0.10)
    assert gated[1]["cpu_ms"] == pytest.approx(100 + 0.074 * 30, rel=1e-3)  # impulse case on the gate + search FFTs
    assert m["rx_load_max_gated"] == pytest.approx(max(x.get("load_with_idle", x["load"]) for x in gated))
    assert "rx_load_max_ungated" in m  # the task 0060 table is still computed
    assert m["rx_plus_tx_cores"] == pytest.approx(0.41)
    assert m["tx_adapter_core_fraction"] == pytest.approx(0.05)
    assert m["rx_concurrent_tx_adapt_over_alone"] == pytest.approx(1.02)
    assert m["rx_plus_tx_adapt_cores"] == pytest.approx(0.46)
    assert m["tail500_plus_ack_ms"] == pytest.approx(3.0) and m["_tail_ack_variant"] == "neon"
    assert m["jitter_p9999_us"] == 150 and m["_jitter_variant"] == "sched_fifo_80"
    rows = {x["id"]: x for x in pr.compare(m, budget)}
    for k in ("B_rx_growth", "B_rx_plus_tx", "C_tail_ack", "D1_ack_chain"):
        assert rows[k]["status"].startswith("PASS"), (k, rows[k])
    for k in ("D_jitter_p9999", "D_jitter_max"):  # superseded by D1 / D2 (planning update 52)
        assert rows[k]["status"] == "info (superseded): PASS", (k, rows[k])
    assert m["d1_chain_ms"] == pytest.approx(0.67 + 0.9 + 3.0 + 0.67)
    assert rows["D2_xruns"]["status"] == "n/a"
    # A: above the 0.70 target but under the 0.90 limit is reported as such
    b = copy.deepcopy(budget)
    for c in b["criteria"]:
        if c["id"] == "A_rx_load":
            c["target"], c["limit"] = m["rx_load_max_gated"] * 0.9, m["rx_load_max_gated"] * 1.1
    a = {x["id"]: x for x in pr.compare(m, b)}["A_rx_load"]
    assert a["status"].startswith("info (superseded): PASS (above the target")
    assert pr.main([str(main), str(jit), "--markdown", str(tmp_path / "o.md")]) == 0
    assert "gate B, NEON Viterbi" in (tmp_path / "o.md").read_text()
