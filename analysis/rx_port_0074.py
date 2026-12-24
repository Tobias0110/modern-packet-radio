# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0074 item 5: the C++ idle chain (cpp/src/rx/: fused decimating filter, power edges, ranking, gates B and D, full search, merge) against the Python
study code analysis/idle_load_0054.py (front end "fused", GATES "B" / "D", search_edge, detect) on generated recordings, with the float tie rule of
task 0074 item 6 (a decision mismatch is a "tie (float32 rule, answers page section 7: decision variables differ by < 1e-6 relative)" or a FAIL).

Per case (seeded generator): noise only (30 %, white noise 0.18-0.44 s, the natural power edges: the gate statistic distribution and the false-gate
rate) or one of the burst cases of analysis/rx_port_0073.py (header-only ACK, data burst of mode 0..10 and symbol rate 0..2, two bursts), CFO uniform
+-5 kHz (8 % up to +-12 kHz), sample-clock offset +-50 ppm, Es/N0 -3 .. +25 dB; of the burst cases 15 % have the burst at the start of the stream (power edge
at decimated index 425..600: the gate map does not exist there, the gate lets the edge through) and 15 % are cut 450..1300 decimated samples after the
first edge (the ranking and the gate map end near the stream end). The receiver sees the float32-rounded recording. Python: fused stream, window_edges, per
edge the ranking, the gate statistic and the full search (one call of idle_load_0054.search_edge with a gate of threshold 0: it computes the statistic and
searches), the candidate lists of gate off / B / D from the same per-edge results with the merge rule of idle_load_0054.detect (tests/test_rx_port_0074.py
checks that against idle_load_0054.detect). The comparison runs in cpp/tools/idle_port_check.cpp (reads a case file written here).

    python3 -m analysis.rx_port_0074 --cases 300 --jobs 4 --out <scratch>                                                      # PC smoke
    python3 -m analysis.rx_port_0074 --cases 100000 --jobs 54 --build-dir /work/idle0074_build --out analysis/results/rx_port_0074   # sim-box
    python3 -m analysis.rx_port_0074 --cases 10000 --jobs 2 --binary cpp/build/idle/native-asan-vext/bin/idle_port_check --out <dir>   # sanitizer

Chunks of --chunk cases with seeds from modem.parallel.spawn_seeds (the result does not depend on --jobs); case files go to $TMPDIR (or --tmp-dir) and are
deleted at once (kept with --keep-failed DIR when a chunk has a mismatch). The C++ is built with cpp/build.py release (PFFFT included) under --build-dir.
"""
import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import numpy as np

from analysis import idle_load_0054 as IL
from analysis import rx_port_0073 as B73
from analysis import rx_v1_search as RS
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from sounder import frame_v1 as F

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GSTAT = {"step": 4, "nfft": 64, "hyp": "all", "thr": 0.0}     # the statistic of every edge; thr 0 lets every edge through to the full search
THR = {"off": None, "B": IL.GATES["B"]["thr"], "D": IL.GATES["D"]["thr"]}
N_HIST = 500
TIE_RULE = "tie (float32 rule, answers page section 7: decision variables differ by < 1e-6 relative)"


def build_binary(build_dir):
    """cpp/build.py release (-O3, vext, PFFFT included) under build_dir; returns the path of idle_port_check. cpp/build.py recompiles what changed."""
    r = subprocess.run([sys.executable, os.path.join(REPO, "cpp", "build.py"), "release", "--simd", "vext", "--jobs", "8", "--build-dir", build_dir],
                       capture_output=True, text=True)
    exe = os.path.join(build_dir, "native-release-vext", "bin", "idle_port_check")
    if r.returncode != 0 or not os.path.exists(exe):
        raise RuntimeError("cpp/build.py release failed:\n" + r.stdout[-2000:] + r.stderr[-2000:])
    return exe


def draw_case(rng, case_id):
    if rng.random() < 0.30:
        return {"id": case_id, "kind": "noise", "seed": int(rng.integers(0, 2 ** 31)), "n_noise": int(rng.integers(40000, 100001)), "bursts": [], "variant": "mid"}
    c = B73.draw_case(rng, case_id)
    while c["kind"] == "noise":
        c = B73.draw_case(rng, case_id)
    v = rng.random()
    c["variant"] = "start" if v < 0.15 else "end" if v < 0.30 else "mid"
    if c["variant"] == "start":
        c["lead"] = int(rng.integers(1700, 2400))
    if c["variant"] == "end":
        c["end_off"] = int(rng.integers(450, 1300))
    return c


def make_recording(c):
    if c["kind"] == "noise":
        rng = np.random.default_rng(c["seed"])
        n = c["n_noise"]
        return (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    return B73.make_recording(c)


def fused(y):
    return IL.FRONT_ENDS["fused"](np.asarray(y, complex))


def edge_rows(z):
    """Per power edge: ranking existence, gate statistic (None near the stream ends) and the best cell of the full search (no gate)."""
    rows = []
    for e in (int(v) for v in RS.window_edges(z)):
        info = {}
        best = IL.search_edge(z, e, GSTAT, IL.Counters(), info)
        rk = RS.rank_hypotheses(z, 0, e // 4)      # the ranking again (cheap): the order of the ranking (first, second, band) and the nine scores (decision variables of the order)
        hyps = [int(rk[0][0]), int(rk[0][1]), int(rk[2])] if rk is not None else []      # best, second best (the two ranked hypotheses of the search) and the band hypothesis
        rows.append({"edge": e, "ranked": "rank_score" in info, "stat": info.get("gate_stat"), "best": best, "hyps": hyps, "scores": [float(v) for v in rk[1]] if rk is not None else [0.0] * 9})
    return rows


def merge_candidates(rows, thr):
    """idle_load_0054.detect from per-edge results: the gate (threshold thr or None), the 0.3 rule and the merge rule."""
    out = []
    for r in rows:
        best = r["best"]
        if thr is not None and r["stat"] is not None and r["stat"] < thr:
            continue
        if best and best[0][2] >= 0.3:
            if out and abs(out[-1]["n0"] - best[0][0]) < 64 * F.BASE_SPS:
                if out[-1]["rho"] >= best[0][2]:
                    continue
                out.pop()
            out.append({"edge": r["edge"], "n0": int(best[0][0]), "cfo": float(best[0][1]), "rho": float(best[0][2])})
    return out


def case_bytes(c):
    y32 = make_recording(c).astype(np.complex64)
    if c.get("end_off") is not None:
        e0 = RS.window_edges(fused(y32))
        if len(e0):
            y32 = y32[:min(len(y32), 4 * (int(e0[0]) // 4 + c["end_off"]))]
    z = fused(y32)
    rows = edge_rows(z)
    out = [struct.pack("<qiiii", c["id"], len(y32), len(rows), len(z), 0 if c["kind"] == "noise" else 1), y32.astype("<c8").tobytes(), z.astype(np.complex64).astype("<c8").tobytes()]
    for r in rows:
        best = r["best"]
        hy = (r["hyps"] + [-1, -1, -1])[:3]
        out.append(struct.pack("<qiidiiqddiiii9d", r["edge"], int(r["ranked"]), int(r["stat"] is not None), r["stat"] if r["stat"] is not None else 0.0, int(bool(best)), 0,
                               int(best[0][0]) if best else 0, float(best[0][1]) if best else 0.0, float(best[0][2]) if best else 0.0, hy[0], hy[1], hy[2], len(r["hyps"]), *r["scores"]))
    cands = {k: merge_candidates(rows, THR[k]) for k in ("off", "B", "D")}
    for k in ("off", "B", "D"):
        out.append(struct.pack("<ii", len(cands[k]), 0))
        for m in cands[k]:
            out.append(struct.pack("<qqdd", m["edge"], m["n0"], m["cfo"], m["rho"]))
    return b"".join(out), {"n_samples": len(y32), "n_edges": len(rows), "n_ranked": sum(r["ranked"] for r in rows), "n_cands": {k: len(v) for k, v in cands.items()}}


def _work(task):
    chunk_id, n, seed, first_id, binary, tmp_dir, keep_dir = task
    rng = np.random.default_rng(seed)
    t0 = time.time()
    cases = [draw_case(rng, first_id + i) for i in range(n)]
    fd, path = tempfile.mkstemp(prefix=f"idle0074_{chunk_id}_", suffix=".bin", dir=tmp_dir)
    stats, py_errors, kept = [], [], []
    with os.fdopen(fd, "wb") as f:
        for c in cases:
            try:
                b, st = case_bytes(c)
            except Exception as e:      # a failure of the Python reference on one case must not lose a multi-hour run: recorded, reported, makes the run FAIL
                py_errors.append({"case": c, "error": repr(e)[:300]})
                continue
            f.write(b)
            stats.append(st)
            kept.append(c)
    cases = kept
    t_py = time.time() - t0
    t1 = time.time()
    p = subprocess.run([binary, path, "--max-listed", "20"], capture_output=True, text=True)
    t_cpp = time.time() - t1
    res, mism = None, []
    for line in p.stdout.splitlines():
        if line.startswith("RESULT "):
            res = json.loads(line[7:])
        elif line.startswith("MISMATCH"):
            mm = dict(kv.split("=", 1) for kv in line.split()[1:])
            mism.append({"line": line, "case": {c["id"]: c for c in cases}[int(mm["case"])]})
    ok = res is not None and p.returncode in (0, 1)
    if ok and res["bad_cases"] == 0:
        os.remove(path)
    elif keep_dir:
        os.makedirs(keep_dir, exist_ok=True)
        shutil.move(path, os.path.join(keep_dir, os.path.basename(path)))
    else:
        os.remove(path)
    cov = {"variants": {}, "kinds": {}, "modes": {}, "cfo_abs_gt5k": 0, "esn0_lt3": 0, "samples": 0, "edges": 0, "ranked": 0}
    for c, st in zip(cases, stats):
        cov["kinds"][c["kind"]] = cov["kinds"].get(c["kind"], 0) + 1
        cov["variants"][c["variant"]] = cov["variants"].get(c["variant"], 0) + 1
        for b in c["bursts"]:
            if b["data"]:
                cov["modes"][str(b["mode"])] = cov["modes"].get(str(b["mode"]), 0) + 1
        if c["kind"] != "noise":
            cov["cfo_abs_gt5k"] += int(abs(c["cfo"]) > 5000)
            cov["esn0_lt3"] += int(c["esn0"] < 3)
        cov["samples"] += st["n_samples"]
        cov["edges"] += st["n_edges"]
        cov["ranked"] += st["n_ranked"]
    return {"chunk": chunk_id, "result": res, "rc": p.returncode, "stderr": p.stderr[-2000:], "mismatches": mism, "t_py": t_py, "t_cpp": t_cpp, "coverage": cov,
            "python_errors": py_errors}


def run(cases, chunk, seed, jobs, binary, tmp_dir=None, keep_dir=None):
    n_chunks = (cases + chunk - 1) // chunk
    seeds = spawn_seeds(seed, n_chunks)
    tasks = [(i, min(chunk, cases - i * chunk), seeds[i], i * chunk, binary, tmp_dir, keep_dir) for i in range(n_chunks)]
    return pmap(_work, tasks, jobs=jobs)


def _quantile(hist, q):
    """Quantile of the gate statistic from the 0.002-wide histogram (upper edge of the bin where the cumulative count reaches q)."""
    h = np.asarray(hist, float)
    if h.sum() == 0:
        return None
    k = int(np.searchsorted(np.cumsum(h) / h.sum(), q))
    return round((k + 1) * 0.002, 3)


def summarise(chunks, params, wall):
    tot = {"cases": 0, "bad_cases": 0, "errors": 0, "edges": 0, "ranked_edges": 0, "gate_decisions": 0, "cells_compared": 0, "downstream_of_ranking_tie": 0}
    cands = np.zeros(3, int)
    ties = {}
    flips = {}
    outside = {"gate_statistic": 0, "rho": 0, "cfo": 0, "fused_stream": 0}
    mx = {"max_fused_rel_rms": 0.0, "max_stat_rel": 0.0, "max_rho": 0.0, "max_cfo_hz": 0.0}
    seconds = np.zeros(2)
    w_edges = np.zeros(2, int)
    w_search = np.zeros((2, 3), int)
    w_maps = np.zeros((2, 3), int)
    g_eval = np.zeros((2, 2), int)
    g_cpp = np.zeros((2, 2), int)
    g_py = np.zeros((2, 2), int)
    h_cpp = np.zeros((2, N_HIST), int)
    h_py = np.zeros((2, N_HIST), int)
    cov = {"variants": {}, "kinds": {}, "modes": {}, "cfo_abs_gt5k": 0, "esn0_lt3": 0, "samples": 0, "edges": 0, "ranked": 0}
    errs, mism, py_errors = [], [], []
    t_py = t_cpp = 0.0
    for c in chunks:
        py_errors += c.get("python_errors", [])
        r = c["result"]
        if r is None:
            errs.append({"chunk": c["chunk"], "rc": c["rc"], "stderr": c["stderr"]})
            continue
        for k in tot:
            tot[k] += r[k]
        cands += np.array(r["candidates"])
        for k, (n, m) in r["ties"].items():
            a = ties.setdefault(k, [0, 0.0])
            a[0] += n
            a[1] = max(a[1], m)
        for k, v in r["flips"].items():
            flips[k] = [x + y for x, y in zip(flips.get(k, [0] * len(v)), v)] if isinstance(v, list) else flips.get(k, 0) + v
        for k in outside:
            outside[k] += r["outside_bound"][k]
        for k in mx:
            mx[k] = max(mx[k], r[k])
        seconds += np.array(r["seconds"])
        w_edges += np.array(r["work_edges"])
        w_search += np.array(r["work_searches"])
        w_maps += np.array(r["work_coarse_maps"])
        g_eval += np.array(r["gate_evals"])
        g_cpp += np.array(r["gate_pass_cpp"])
        g_py += np.array(r["gate_pass_py"])
        h_cpp += np.array(r["hist_cpp"])
        h_py += np.array(r["hist_py"])
        mism += c["mismatches"]
        t_py += c["t_py"]
        t_cpp += c["t_cpp"]
        for k in ("cfo_abs_gt5k", "esn0_lt3", "samples", "edges", "ranked"):
            cov[k] += c["coverage"][k]
        for k in ("variants", "kinds", "modes"):
            for a, v in c["coverage"][k].items():
                cov[k][a] = cov[k].get(a, 0) + v
    flip_total = sum(sum(v) if isinstance(v, list) else v for v in flips.values())
    n_dec = tot["edges"] + tot["gate_decisions"] + int(cands.sum()) + tot["cells_compared"]
    ok = not errs and not py_errors and tot["cases"] == params["cases"] and tot["bad_cases"] == 0 and tot["errors"] == 0
    s0 = seconds[0] if seconds[0] > 0 else 1.0
    return {"params": params, "tie_rule": TIE_RULE, "wall_seconds": round(wall, 1), "cases_per_second": round(tot["cases"] / wall, 2) if wall else None,
            "cpu_seconds_python": round(t_py, 1), "cpu_seconds_cpp": round(t_cpp, 1), "totals": tot, "candidates_python_off_B_D": cands.tolist(), "ties": ties, "flips": flips,
            "flip_total": flip_total, "decisions_compared": n_dec, "outside_bound": outside, "max_errors": mx,
            "noise_only": {"seconds": round(float(seconds[0]), 3), "edges_per_s": round(float(w_edges[0] / s0), 2),
                           "full_searches_per_s": {k: round(float(w_search[0][i] / s0), 3) for i, k in enumerate(("off", "B", "D"))},
                           "coarse_maps_per_s": {k: round(float(w_maps[0][i] / s0), 3) for i, k in enumerate(("off", "B", "D"))},
                           "gate_stat_cpp": {"median": _quantile(h_cpp[0], 0.5), "p99": _quantile(h_cpp[0], 0.99), "p999": _quantile(h_cpp[0], 0.999), "n": int(h_cpp[0].sum())},
                           "gate_stat_python": {"median": _quantile(h_py[0], 0.5), "p99": _quantile(h_py[0], 0.99), "p999": _quantile(h_py[0], 0.999), "n": int(h_py[0].sum())},
                           "false_gate_pass_rate_cpp": {k: (float(g_cpp[0][i] / g_eval[0][i]) if g_eval[0][i] else None) for i, k in enumerate(("B", "D"))},
                           "false_gate_pass_rate_python": {k: (float(g_py[0][i] / g_eval[0][i]) if g_eval[0][i] else None) for i, k in enumerate(("B", "D"))},
                           "gate_evaluations": g_eval[0].tolist()},
            "with_bursts": {"seconds": round(float(seconds[1]), 3), "gate_stat_cpp": {"median": _quantile(h_cpp[1], 0.5), "n": int(h_cpp[1].sum())},
                            "gate_pass_rate_cpp": {k: (float(g_cpp[1][i] / g_eval[1][i]) if g_eval[1][i] else None) for i, k in enumerate(("B", "D"))},
                            "gate_pass_rate_python": {k: (float(g_py[1][i] / g_eval[1][i]) if g_eval[1][i] else None) for i, k in enumerate(("B", "D"))}},
            "hist_noise_cpp": h_cpp[0].tolist(), "hist_noise_python": h_py[0].tolist(), "coverage": cov, "checker_failures": errs, "python_errors": py_errors[:20], "n_python_errors": len(py_errors), "first_mismatches": mism[:20], "pass": bool(ok)}


def report(res, written_for=None):
    p, t = res["params"], res["totals"]
    n = max(t["cases"], 1)
    per = 1e5 / n
    nz = res["noise_only"]
    L = ["# C++ idle chain (fused filter, gates B and D, search) against the Python study code (task 0074 item 5)", ""]
    if written_for:
        L += [written_for, ""]
    L += ["Reused: `analysis/idle_load_0054.py` (fused front end, gates B / D, `search_edge`, `detect`, unchanged), `analysis/rx_v1_search.py` (`window_edges`, unchanged), the case "
          "generator of `analysis/rx_port_0073.py` (`draw_case`, `make_recording`), `modem/parallel.py`, `cpp/build.py release`; the checker `cpp/tools/idle_port_check.cpp` shares the tie "
          "rule (`cpp/tools/tie_rule.h`) with `rx_port_check.cpp` (task 0073's differential, now classified by the same rule).", ""]
    L += [f"Cases: {t['cases']:,} recordings ({res['coverage']['samples']:,} samples at 226.4 kS/s, {res['coverage']['kinds']}), {t['edges']:,} power edges of the C++ chain "
          f"({t['ranked_edges']:,} with a ranking and a gate evaluation or a let-through), {t['gate_decisions']:,} gate decisions (B and D), {t['cells_compared']:,} full-search cells, "
          f"candidates in Python (off / B / D) {res['candidates_python_off_B_D']}. Wall time {res['wall_seconds']} s ({res['cases_per_second']} cases/s on {p['jobs']} jobs; CPU Python "
          f"{res['cpu_seconds_python']} s, C++ checker {res['cpu_seconds_cpp']} s). Params {json.dumps({k: v for k, v in p.items() if k != 'binary'})}.", "",
          f"Result: **{'PASS' if res['pass'] else 'FAIL'}** (cases with any difference: {t['bad_cases']}).", "",
          f"## Decision mismatches by the float tie rule (item 6)", "", f"Rule: **{res['tie_rule']}**; every other mismatch is a FAIL (a flip).", "",
          "| decision kind | ties | ties per 1e5 cases | largest relative difference of a tie | FAIL |", "|---|---:|---:|---:|---:|"]
    flip_of = {"ranking": res["flips"].get("ranked", 0), "power_edge": res["flips"].get("edges", 0), "gate_B": res["flips"].get("gate_B", 0), "gate_D": res["flips"].get("gate_D", 0), "cell_n0": res["flips"].get("cell_n0", 0), "cell_peak_row": 0, "ranking_band": 0,
               "candidate_count": sum(res["flips"].get("candidate_count", [0])), "candidate_edge_label": sum(res["flips"].get("candidate_edge", [0])),
               "candidate_n0": sum(res["flips"].get("candidate_n0", [0]))}
    for k, (cnt, mxr) in res["ties"].items():
        L.append(f"| {k} | {cnt} | {cnt * per:.2f} | {mxr:.3g} | {flip_of.get(k, 0)} |")
    other = {k: v for k, v in res["flips"].items() if k in ("ranked", "gate_statistic_present", "cell_valid") and v}
    L += ["", f"`ranking`: the first two places of the hypothesis ranking (the hypotheses the search runs on; the decision variable is the score of the two hypotheses that swap) and the "
          f"band hypothesis (`ranking_band`: the argmax of the band power after the edge; a different band is a tie when the two band powers differ by less than 1e-6, computed in double from either stream); "
          f"the failures of the `ranking` row include a ranking that exists in one language only. `cell_peak_row`: two coarse rows of one hypothesis map whose peaks differ by less than 1e-6 "
          f"(the argmax of `_cells` takes another row, whose fine stage gives another cell: re-running the C++ selection with the pair reversed gives the Python cell). Everything downstream of an edge with a "
          f"ranking tie is not compared (its statistic, gates, cell); candidate differences in a case with such an edge are counted as consequences: {t['downstream_of_ranking_tie']}.", "",
          f"Flips of kinds without a tie classification (gate statistic exists, cell exists): {json.dumps({k: res['flips'].get(k, 0) for k in ('gate_statistic_present', 'cell_valid')})}. "
          f"Total flips (FAIL): {res['flip_total']} of {res['decisions_compared']:,} decisions (edges + gate decisions + candidates + full-search cells).", "",
          "## Estimates (C++ float32 against Python float64) and the fused stream", "",
          f"Fused stream: largest error {res['max_errors']['max_fused_rel_rms']:.3g} of the RMS per case (bound 1e-4). Gate statistic: largest relative error "
          f"{res['max_errors']['max_stat_rel']:.3g} (bound 1e-3). Full-search rho: largest error {res['max_errors']['max_rho']:.3g} (bound 1e-3); CFO {res['max_errors']['max_cfo_hz']:.4g} Hz (bound 6.91). "
          f"Outside the bounds: {json.dumps(res['outside_bound'])}.", "",
          "## Noise only: gate statistic and false-gate rate (against `docs/cpp-port/idle-load-0054.md` section 4: median 0.13-0.15, 99.9 % at 0.23-0.24)", "",
          f"{nz['gate_evaluations'][0]:,} gate evaluations in {nz['seconds']:.0f} s of white noise ({nz['edges_per_s']} power edges per s; the study: 25.1).", "",
          "| | median | 99 % | 99.9 % | n |", "|---|---:|---:|---:|---:|",
          f"| C++ (float32) | {nz['gate_stat_cpp']['median']} | {nz['gate_stat_cpp']['p99']} | {nz['gate_stat_cpp']['p999']} | {nz['gate_stat_cpp']['n']:,} |",
          f"| Python (float64) | {nz['gate_stat_python']['median']} | {nz['gate_stat_python']['p99']} | {nz['gate_stat_python']['p999']} | {nz['gate_stat_python']['n']:,} |", "",
          "(0.002-wide bins: the value is the upper edge of the bin.)", "",
          "| gate | false-pass rate C++ (noise edges passing) | Python | full searches per s of noise (edges that pass) | coarse maps per s (2-3 per search) |", "|---|---:|---:|---:|---:|"]
    for i, (k, name) in enumerate((("off", "off"), ("B", "B (0.20)"), ("D", "D (0.17)"))):
        rc = nz["false_gate_pass_rate_cpp"].get(k) if k != "off" else 1.0
        rp = nz["false_gate_pass_rate_python"].get(k) if k != "off" else 1.0
        L.append(f"| {name} | {rc:.4f} | {rp:.4f} | {nz['full_searches_per_s'][k]} | {nz['coarse_maps_per_s'][k]} |")
    L += ["", "The study (idle-load-0054.md section 1 and the sim-box table): 61 coarse searches per s without a gate, 0.85 with gate B, 6.6 with gate D (white noise through the "
          "receiver's path, 25 edges per s).", "",
          f"With bursts: gate pass rate of the ranked edges B {res['with_bursts']['gate_pass_rate_cpp']['B']}, D {res['with_bursts']['gate_pass_rate_cpp']['D']} (Python B {res['with_bursts']['gate_pass_rate_python']['B']}, D {res['with_bursts']['gate_pass_rate_python']['D']}).", "",
          "## Coverage", "", f"Cases: {json.dumps(res['coverage']['kinds'])}; position of the burst: {json.dumps(res['coverage']['variants'])} (start: power edge at decimated index 425-600, the gate map does not exist; "
          f"end: stream cut 450-1300 samples after the first edge). Payload modes of data bursts: {json.dumps(dict(sorted(res['coverage']['modes'].items(), key=lambda kv: int(kv[0]))))}. "
          f"Bursts with |CFO| above 5 kHz: {res['coverage']['cfo_abs_gt5k']}, Es/N0 below 3 dB: {res['coverage']['esn0_lt3']}, edges {res['coverage']['edges']}, ranked {res['coverage']['ranked']}.", ""]
    for m in res["first_mismatches"][:5]:
        L.append("MISMATCH " + m["line"] + " " + json.dumps(m["case"]))
    for x in res["checker_failures"][:3]:
        L.append("CHECKER FAILURE " + json.dumps(x))
    if res["n_python_errors"]:
        L.append(f"PYTHON REFERENCE ERRORS: {res['n_python_errors']} cases (excluded from the comparison; the run is a FAIL): " + json.dumps(res["python_errors"][:3]))
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", type=int, default=100000)
    ap.add_argument("--chunk", type=int, default=25)
    ap.add_argument("--seed", type=int, default=74005)
    ap.add_argument("--out", default="analysis/results/rx_port_0074")
    ap.add_argument("--build-dir", default=None, help="cpp/build.py --build-dir (default: cpp/build-idle0074 inside the repository)")
    ap.add_argument("--binary", default=None, help="prebuilt idle_port_check (e.g. the ASan + UBSan build of cpp/build.py)")
    ap.add_argument("--tmp-dir", default=None)
    ap.add_argument("--keep-failed", default=None, help="directory for the case files of chunks with a mismatch")
    ap.add_argument("--written-for", default="Written for: the project owner and Matthias (review of the C++ port, task 0074).")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    binary = a.binary or build_binary(a.build_dir or os.path.join(REPO, "cpp", "build-idle0074"))
    t0 = time.time()
    chunks = run(a.cases, a.chunk, a.seed, a.jobs, binary, a.tmp_dir, a.keep_failed)
    params = {"cases": a.cases, "chunk": a.chunk, "seed": a.seed, "jobs": a.jobs, "binary": os.path.basename(binary)}
    res = summarise(chunks, params, time.time() - t0)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(report(res, a.written_for))
    print(report(res, a.written_for))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
