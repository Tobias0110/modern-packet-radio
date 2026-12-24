# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0073 item 5d: the C++ burst search v2 and fine timing / CFO (cpp/src/rx/) against the Python receiver (analysis/rx_v1_sync.detect with search v2,
analysis/rx_v1_sync.refine) on generated recordings: decisions (power edges, candidate count and edges, cell count, burst-found sample n0, refine start)
must be identical, estimates (CFO, rho, fractional start, refined CFO) within the stated bounds (cfo 6.91 Hz = one 1024-bin step, rho 1e-3, start_f 0.01 sample, refined CFO 0.5 Hz).

Per case (seeded generator): one of: header-only ACK burst (base rate), data burst of 1-24 B in a random mode 0..10 and payload symbol rate 0..2, two bursts
(gap 2-30 ms: exercises the merge rule), or noise only (power edges without a burst). Random header fields, lead-in 2000-6000 samples, CFO uniform +-5 kHz
(8 % up to +-12 kHz), sample-clock offset uniform +-50 ppm (applied by synth_v1.recording), Es/N0 near the detection threshold of the base-rate header
(uniform -3 .. +8 dB for 72 %, +8 .. +25 dB for 28 %). The receiver sees the float32-rounded recording (as the stored vectors). Python: S.detect(y) (search v2),
the edges of RS.window_edges(RS.decimate(y)) and S.refine of the best cell of every candidate. The comparison runs in the standalone program
cpp/tools/rx_port_check.cpp (reads a case file written here; also built with ASan + UBSan).

    python3 -m analysis.rx_port_0073 --cases 100000 --jobs 54 --build-dir /work/rx0073_build --out analysis/results/rx_port_0073   # sim-box
    python3 -m analysis.rx_port_0073 --cases 5000 --jobs 2 --binary cpp/build/rx5d/native-asan-vext/bin/rx_port_check --out <dir>   # sanitizer
    python3 -m analysis.rx_port_0073 --cases 30 --chunk 10 --out <scratch>                                                          # smoke

Chunks of --chunk cases with seeds from modem.parallel.spawn_seeds (result independent of --jobs); case files go to $TMPDIR (or --tmp-dir) and are deleted at once
(kept with --keep-failed DIR when a chunk has a mismatch). The sim-box /tmp is noexec: give --build-dir on /work there.
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import numpy as np

from analysis import rx_v1_search as RS
from analysis import rx_v1_sync as S
from analysis import synth_v1
from analysis.tx_port_0072 import PFFFT_C, PFFFT_DIR, cpp_sources, pffft_objects
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from sounder import frame_v1 as F

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CPP = os.path.join(REPO, "cpp")
TOOL = os.path.join(CPP, "tools", "rx_port_check.cpp")
CALL_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def build_binary(build_dir=None):
    """-O3 build of rx_port_check (vext kernel); reused when the sources are unchanged."""
    import glob
    srcs = [TOOL] + cpp_sources()
    h = hashlib.sha1()
    for f in srcs + sorted(glob.glob(os.path.join(CPP, "src", "*", "*.h"))) + sorted(glob.glob(os.path.join(CPP, "generated", "*.h"))) \
            + [os.path.join(PFFFT_DIR, f) for f in PFFFT_C]:
        h.update(f.encode())
        h.update(open(f, "rb").read())
    d = build_dir or os.path.join(tempfile.gettempdir(), "rx_port_0073_build")
    os.makedirs(d, exist_ok=True)
    exe = os.path.join(d, f"rx_port_check_{h.hexdigest()[:12]}")
    if not os.path.exists(exe):
        tmp = f"{exe}.{os.getpid()}.tmp"
        flags = ["-std=c++17", "-O3", "-Wall", "-Wextra", "-Wpedantic", "-Wshadow", "-Werror", "-fno-exceptions", "-fno-rtti",
                 f"-I{CPP}/src", f"-I{CPP}/generated", f"-I{CPP}/tests", f"-I{PFFFT_DIR}", "-DMODEM_SIMD_ID=1", "-DMODEM_HAVE_VEXT"]
        objs = pffft_objects(d)
        subprocess.run(["g++", *flags, "-o", tmp, *srcs, *objs, "-lm"], check=True)
        os.replace(tmp, exe)
    return exe


def draw_case(rng, case_id):
    r = rng.random()
    kind = "noise" if r < 0.12 else "two" if r < 0.27 else "ack" if r < 0.55 else "data"
    c = {"id": case_id, "kind": kind, "seed": int(rng.integers(0, 2 ** 31)), "lead": int(rng.integers(2000, 6001)),
         "cfo": float(rng.uniform(-5000, 5000) if rng.random() < 0.92 else rng.uniform(-12000, 12000)), "sfo": float(rng.uniform(-50, 50)),
         "esn0": float(rng.uniform(-3, 8) if rng.random() < 0.72 else rng.uniform(8, 25)), "gap_ms": float(rng.uniform(2, 30)),
         "n_noise": int(rng.integers(15000, 30001))}
    c["bursts"] = []
    for _ in range(2 if kind == "two" else 1 if kind != "noise" else 0):
        data = kind == "data" or (kind == "two" and rng.random() < 0.5)
        n = int(rng.integers(1, 9))
        c["bursts"].append({"data": bool(data), "mode": int(rng.integers(0, 11)), "rate": int(rng.integers(0, 3)), "n_user": int(rng.integers(1, 25)),
                            "src": "".join(CALL_CHARS[int(i)] for i in rng.integers(0, len(CALL_CHARS), n)), "dest": int(rng.integers(0, 65536)),
                            "seq": int(rng.integers(0, 65536)), "user_seed": int(rng.integers(0, 2 ** 32))})
    return c


def make_recording(c):
    if c["kind"] == "noise":
        rng = np.random.default_rng(c["seed"])
        n = c["n_noise"]
        # unit-power noise, sometimes with a short loud pulse (a power edge without a burst)
        y = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
        if rng.random() < 0.5:
            a = int(rng.integers(2000, n - 4000))
            y[a:a + int(rng.integers(200, 3000))] *= float(rng.uniform(1.5, 6.0))
        return y
    bursts = []
    for b in c["bursts"]:
        h = F.Header(type=F.TYPE_DATA if b["data"] else F.TYPE_ACK, source=b["src"], dest=b["dest"], seq=b["seq"])
        user = np.random.default_rng(b["user_seed"]).integers(0, 256, b["n_user"], dtype=np.uint8).tobytes() if b["data"] else None
        bursts.append(F.build_burst(h, user, b["mode"] if b["data"] else None, F.PAYLOAD_RATES[b["rate"]] if b["data"] else F.BASE_RATE, None, 4))
    y, _ = synth_v1.recording(bursts, c["esn0"], gap_s=c["gap_ms"] * 1e-3, lead=c["lead"], cfo_hz=c["cfo"], sfo_ppm=c["sfo"], seed=c["seed"])
    return y


def case_bytes(c):
    """The record of one case for rx_port_check: samples (float32), Python edges, candidates (search v2) and the refine of their best cells."""
    y32 = make_recording(c).astype(np.complex64)
    y = y32.astype(complex)
    edges = RS.window_edges(RS.decimate(y))
    groups = S.detect(y)
    out = [struct.pack("<qiiii", c["id"], len(y32), len(edges), len(groups), 0), y32.astype("<c8").tobytes(), np.asarray(edges, "<i8").tobytes()]
    for g in groups:
        cells = g["cells"]
        out.append(struct.pack("<qii", g["edge"], len(cells), 0))
        for k in range(3):
            if k < len(cells):
                out.append(struct.pack("<qdd", cells[k]["n0"], cells[k]["cfo_hz"], cells[k]["rho"]))
            else:
                out.append(struct.pack("<qdd", 0, 0.0, 0.0))
        r = S.refine(y, cells[0]["n0"], cells[0]["cfo_hz"])
        if r is None:
            out.append(struct.pack("<iiqdd", 0, 0, 0, 0.0, 0.0))
        else:
            out.append(struct.pack("<iiqdd", 1, 0, int(r[0]), float(r[1]), float(r[2])))
    return b"".join(out), {"n_samples": len(y32), "n_edges": len(edges), "n_groups": len(groups)}


def _work(task):
    chunk_id, n, seed, first_id, binary, tmp_dir, keep_dir = task
    rng = np.random.default_rng(seed)
    t0 = time.time()
    cases = [draw_case(rng, first_id + i) for i in range(n)]
    fd, path = tempfile.mkstemp(prefix=f"rx0073_{chunk_id}_", suffix=".bin", dir=tmp_dir)
    stats = []
    with os.fdopen(fd, "wb") as f:
        for c in cases:
            b, st = case_bytes(c)
            f.write(b)
            stats.append(st)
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
            mism.append({"line": line, "case": cases[int(mm["case"]) - first_id]})
    ok = res is not None and p.returncode in (0, 1)
    if ok and res["bad_cases"] == 0:
        os.remove(path)
    elif keep_dir:
        os.makedirs(keep_dir, exist_ok=True)
        shutil.move(path, os.path.join(keep_dir, os.path.basename(path)))
    else:
        os.remove(path)
    cov = {"kinds": {}, "modes": {}, "cfo_abs_gt5k": 0, "esn0_lt3": 0, "samples": 0, "groups": 0, "edges": 0}
    for c, st in zip(cases, stats):
        cov["kinds"][c["kind"]] = cov["kinds"].get(c["kind"], 0) + 1
        for b in c["bursts"]:
            if b["data"]:
                cov["modes"][str(b["mode"])] = cov["modes"].get(str(b["mode"]), 0) + 1
        cov["cfo_abs_gt5k"] += int(abs(c["cfo"]) > 5000 and c["kind"] != "noise")
        cov["esn0_lt3"] += int(c["esn0"] < 3 and c["kind"] != "noise")
        cov["samples"] += st["n_samples"]
        cov["groups"] += st["n_groups"]
        cov["edges"] += st["n_edges"]
    return {"chunk": chunk_id, "result": res, "rc": p.returncode, "stderr": p.stderr[-2000:], "mismatches": mism, "t_py": t_py, "t_cpp": t_cpp, "coverage": cov}


def run(cases, chunk, seed, jobs, binary, tmp_dir=None, keep_dir=None):
    n_chunks = (cases + chunk - 1) // chunk
    seeds = spawn_seeds(seed, n_chunks)
    tasks = [(i, min(chunk, cases - i * chunk), seeds[i], i * chunk, binary, tmp_dir, keep_dir) for i in range(n_chunks)]
    return pmap(_work, tasks, jobs=jobs)


def summarise(chunks, params, wall):
    sums = {}
    flips, outside, ties = {}, {}, {}
    mx = {"max_cfo_search_hz": 0.0, "max_rho_search": 0.0, "max_start_f": 0.0, "max_cfo_refine_hz": 0.0}
    h1, h2 = np.zeros(8, int), np.zeros(8, int)
    cov = {"kinds": {}, "modes": {}, "cfo_abs_gt5k": 0, "esn0_lt3": 0, "samples": 0, "groups": 0, "edges": 0}
    errs, mism = [], []
    t_py = t_cpp = 0.0
    for c in chunks:
        r = c["result"]
        if r is None:
            errs.append({"chunk": c["chunk"], "rc": c["rc"], "stderr": c["stderr"]})
            continue
        for k in ("cases", "bad_cases", "errors", "edges", "candidates", "refines", "sum_start_f", "edge_ties", "cell_ties", "start_ties"):
            sums[k] = sums.get(k, 0) + r[k]
        for k, v in r["flips"].items():
            flips[k] = flips.get(k, 0) + v
        for k, v in r["outside_bound"].items():
            outside[k] = outside.get(k, 0) + v
        for k, (n_t, m_t) in r.get("ties", {}).items():      # task 0074 item 6: the named float tie rule, per decision kind
            a = ties.setdefault(k, [0, 0.0])
            a[0] += n_t
            a[1] = max(a[1], m_t)
        for k in mx:
            mx[k] = max(mx[k], r[k])
        h1 += np.array(r["hist_cfo_search"])
        h2 += np.array(r["hist_cfo_refine"])
        mism += c["mismatches"]
        t_py += c["t_py"]
        t_cpp += c["t_cpp"]
        for k in ("cfo_abs_gt5k", "esn0_lt3", "samples", "groups", "edges"):
            cov[k] += c["coverage"][k]
        for k in ("kinds", "modes"):
            for a, v in c["coverage"][k].items():
                cov[k][a] = cov[k].get(a, 0) + v
    n_dec = sums.get("edges", 0) + sums.get("candidates", 0) + sums.get("refines", 0)
    n_flip = sum(flips.values())
    ok = not errs and sums.get("cases") == params["cases"] and sums.get("bad_cases", 1) == 0 and sums.get("errors", 1) == 0
    return {"params": params, "wall_seconds": round(wall, 1), "cases_per_second": round(sums.get("cases", 0) / wall, 2) if wall else None,
            "cpu_seconds_python": round(t_py, 1), "cpu_seconds_cpp": round(t_cpp, 1), "totals": sums, "flips": flips, "flip_total": n_flip,
            "ties": ties, "tie_rule": "tie (float32 rule, answers page section 7: decision variables differ by < 1e-6 relative)", "decisions_compared": n_dec, "flip_rate_per_decision": (n_flip / n_dec) if n_dec else None, "outside_bound": outside, "max_errors": mx,
            "mean_start_f_error": (sums.get("sum_start_f", 0.0) / sums["refines"]) if sums.get("refines") else None,
            "hist_labels": ["0", "<1e-4", "<1e-3", "<1e-2", "<1e-1", "<1", "<6.91", ">=6.91"], "hist_cfo_search_hz": h1.tolist(), "hist_cfo_refine_hz": h2.tolist(),
            "coverage": cov, "checker_failures": errs, "first_mismatches": mism[:20], "pass": bool(ok)}


def report(res):
    p, t = res["params"], res["totals"]
    L = ["# C++ burst search v2 and fine timing against the Python receiver (task 0073 item 5d)", "",
         f"Cases: {t.get('cases', 0):,} recordings ({res['coverage']['samples']:,} samples, 226.4 kS/s), {t.get('edges', 0):,} power edges, {t.get('candidates', 0):,} candidates compared, "
         f"{t.get('refines', 0):,} refines. Wall time {res['wall_seconds']} s ({res['cases_per_second']} cases/s on {p['jobs']} jobs; CPU Python {res['cpu_seconds_python']} s, "
         f"C++ checker {res['cpu_seconds_cpp']} s). Params {json.dumps({k: v for k, v in p.items() if k != 'binary'})}.", "",
         f"Result: **{'PASS' if res['pass'] else 'FAIL'}** (cases with any difference: {t.get('bad_cases')}).", "",
         "## Decision flips (integer decisions, must be 0)", "", "| decision | cases with a difference |", "|---|---|"]
    for k, v in res["flips"].items():
        L.append(f"| {k} | {v} |")
    L += ["", f"Documented near-ties (not flips): {t.get('edge_ties', 0)} candidates whose best cell is identical but whose surviving power edge (and secondary cells) differ: the same cell was found from two edges and the merge rule compares two rho values that differ by rounding noise (1e-16 in Python, 1e-7 in float32); the edge is only a stored metric. Other float32 ties (not flips): {t.get('cell_ties', 0)} cells whose n0 differs from Python's but whose rho is equal within 1e-6 (two cells swap places, e.g. fine timing n-1 / n / n+1), {t.get('start_ties', 0)} refines whose integer start differs by one sample with the same fractional start within 1e-3 (the correlation peak lies exactly between two samples, start_f = k + 0.5). Flip rate: {res['flip_total']} of {res['decisions_compared']:,} decisions (edges + candidates + refines) = {res['flip_rate_per_decision']}.", "",
          "## Estimates (C++ float32 against Python float64)", "",
          "Search CFO error (Hz, bound 6.91): max %.4g; rho error (bound 1e-3): max %.3g; refine start_f error (bound 0.01 sample): max %.3g, mean %s; refined CFO error (bound 0.5 Hz): max %.3g." % (
              res["max_errors"]["max_cfo_search_hz"], res["max_errors"]["max_rho_search"], res["max_errors"]["max_start_f"], res["mean_start_f_error"], res["max_errors"]["max_cfo_refine_hz"]),
          f"Estimates outside the bound: {json.dumps(res['outside_bound'])}.", "", "| CFO error (Hz) | " + " | ".join(res["hist_labels"]) + " |", "|---|" + "---|" * 8,
          "| search cells | " + " | ".join(str(v) for v in res["hist_cfo_search_hz"]) + " |", "| refine | " + " | ".join(str(v) for v in res["hist_cfo_refine_hz"]) + " |", "",
          "## Coverage", "", f"Kinds: {json.dumps(res['coverage']['kinds'])}. Payload modes of data bursts: {json.dumps(dict(sorted(res['coverage']['modes'].items(), key=lambda kv: int(kv[0]))))}. "
          f"Bursts with |CFO| above 5 kHz: {res['coverage']['cfo_abs_gt5k']}, Es/N0 below 3 dB: {res['coverage']['esn0_lt3']}, candidates: {res['coverage']['groups']}.", ""]
    if res.get("ties"):      # task 0074 item 6: classification by the named rule (cpp/tools/tie_rule.h)
        per = 1e5 / max(t.get("cases", 1), 1)
        L += ["", "## Float tie rule (task 0074 item 6)", "", f"Every decision mismatch is classified as **{res['tie_rule']}** or as a FAIL (a flip).", "",
              "| decision kind | ties | per 1e5 cases | largest relative difference | FAIL |", "|---|---:|---:|---:|---:|"]
        fl = {"power_edge": res["flips"].get("edges", 0), "candidate_edge_label": res["flips"].get("candidate_edge", 0), "cell_n0": res["flips"].get("cell_n0", 0),
              "cell_count": res["flips"].get("cell_count", 0), "candidate_count": res["flips"].get("candidate_count", 0), "refine_start": res["flips"].get("refine_start", 0)}
        for k, (n_t, m_t) in res["ties"].items():
            L.append(f"| {k} | {n_t} | {n_t * per:.2f} | {m_t:.3g} | {fl.get(k, 0)} |")
        L.append("")
    for m in res["first_mismatches"][:5]:
        L.append("MISMATCH " + m["line"] + " " + json.dumps(m["case"]))
    for x in res["checker_failures"][:3]:
        L.append("CHECKER FAILURE " + json.dumps(x))
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", type=int, default=100000)
    ap.add_argument("--chunk", type=int, default=20)
    ap.add_argument("--seed", type=int, default=73005)
    ap.add_argument("--out", default="analysis/results/rx_port_0073")
    ap.add_argument("--build-dir", default=None)
    ap.add_argument("--binary", default=None, help="prebuilt rx_port_check (e.g. the ASan + UBSan build of cpp/build.py)")
    ap.add_argument("--tmp-dir", default=None)
    ap.add_argument("--keep-failed", default=None, help="directory for the case files of chunks with a mismatch")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    binary = a.binary or build_binary(a.build_dir)
    t0 = time.time()
    chunks = run(a.cases, a.chunk, a.seed, a.jobs, binary, a.tmp_dir, a.keep_failed)
    params = {"cases": a.cases, "chunk": a.chunk, "seed": a.seed, "jobs": a.jobs, "binary": os.path.basename(binary)}
    res = summarise(chunks, params, time.time() - t0)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(report(res))
    print(report(res))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
