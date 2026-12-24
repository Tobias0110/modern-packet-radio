# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0068 item 1: do wrapping 16-bit Viterbi path metrics decide exactly like the non-wrapping reference?

Specification: docs/cpp-port/answers-to-open-questions-20261115.md section 6 (question 2 of proposal-for-matthias-20261109.md).
Decoder under test: the integer model sim/viterbi_int.py (soft values int8 +-127, branch metric bm = {a+b, a-b, b-a, -a-b}, maximising
path metric, punctured positions 0, strict tie rule, traceback from state 0). Reimplemented in C (analysis/viterbi_wrap_0068_core.c,
compiled at run time into a temp / build directory, not committed as a binary) as REF (int32, no normalisation), WRAP (uint16 add,
signed 16-bit difference compare, no normalisation), NORM1 / NORM32 (int16 saturating add, plain compare, subtract the maximum every
1 / 32 steps). Compared: all 64 decision bits of every step, the decoded bits (traceback from state 0 and from the best state) and
the final metrics (WRAP: modulo 2^16; NORM: relative to state 0).

    python3 -m analysis.viterbi_wrap_0068 --codewords-per-cell 100000 --jobs 4 --out analysis/results/viterbi_wrap_0068
    python3 -m analysis.viterbi_wrap_0068 --bound-only

Cells: 11 modes x 10 input classes (alt, zero, wrong, right, erase, segment, uniform, randsign, noise, extra); 100000 codewords per
cell give 1.1e7 codewords. Chunks of --chunk codewords with seeds from modem.parallel.spawn_seeds (the result does not depend on --jobs).
Noise class: Es/N0 = threshold of ADR 0014 (PER 10 %, 250 byte, AWGN) -2, 0, +2 dB, interleaver of ADR 0018, 8 bit adaptive scale 0.5.
"""
import argparse
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

import numpy as np

from modem import fec
from modem.parallel import add_jobs_argument, pmap, spawn_seeds

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "viterbi_wrap_0068_core.c")
K_INFO = 4000                      # 496 user bytes + CRC-32 (longest codeword)
NSTEP = K_INFO + fec.TAIL
NLLR = 2 * NSTEP
QMAX = 127                         # sim/viterbi_int.py quantise(): symmetric +-127 for 8 bit
INIT_PEN = 16384                   # start metric of unreachable states = -pm_min/2 of sim/viterbi_int.py
THR_DB = [3.04, 4.81, 5.60, 6.55, 8.83, 10.83, 11.90, 13.10, 16.15, 17.48, 18.75]   # ADR 0014, PER 10 %
CLASSES = ["alt", "zero", "wrong", "right", "erase", "segment", "uniform", "randsign", "noise", "extra"]
STATS = ["n", "dec_w", "bits0_w", "bitsb_w", "met_w", "dec_n1", "bits0_n1", "bitsb_n1", "met_n1", "dec_n32", "bits0_n32",
         "bitsb_n32", "met_n32", "sat_n1", "sat_n32", "spread_max", "cmp_all", "cmp_late", "ref_err", "nontrivial"]
MAXKEYS = {"spread_max", "cmp_all", "cmp_late"}


# ---------------------------------------------------------------- bound
def mode_bound(md, qmax=QMAX, init_pen=INIT_PEN):
    """Spread bound of the decoder for one mode.

    Branch metric of step t: bm in {+-a +-b}, range (largest minus smallest) R_t = 2 (|a_t| + |b_t|) <= 2 qmax w_t with
    w_t in {0, 1, 2} the number of kept (not punctured) soft values of the step. After 6 = K-1 steps every state is reachable from every
    state: at step t the best path metric of step t-6 plus the six branch metrics bounds all 64 metrics from both sides, so
    max - min <= sum of R over any 6 consecutive steps (t >= 6). The operand of the wrapping compare is c1 - c0 = (pm1 - pm0) + (bm1 - bm0)
    and so is bounded by spread + R_t; in the first 6 steps the penalty of the unreachable start states adds init_pen."""
    pat = np.resize(np.array(fec.PUNCT[md["rate"]], int), NLLR)
    w = pat[0::2] + pat[1::2]                              # kept values per trellis step
    win = max(int(w[i:i + 6].sum()) for i in range(0, NSTEP - 5))
    r_step = 2 * qmax * int(w.max())
    spread = 2 * qmax * win                                # = (K-1) x B_max for the unpunctured code (win = 12): 6 x 508
    cmp_late = spread + r_step
    cmp_early = init_pen + spread + r_step
    need = int(np.ceil(np.log2(max(cmp_early, cmp_late) + 1))) + 1   # signed width that holds the compare operand
    need_late = int(np.ceil(np.log2(cmp_late + 1))) + 1
    return {"mode": md["name"], "kept_per_step_max": int(w.max()), "kept_in_6_steps_max": win, "B_max_range_per_step": r_step,
            "spread_bound": spread, "cmp_bound_late": cmp_late, "cmp_bound_early": cmp_early, "bits_needed_signed": need, "bits_needed_signed_late": need_late,
            "margin_vs_2^15": round(32768 / max(cmp_early, cmp_late), 2),
            "spread_bound_qmax128": 2 * 128 * win, "cmp_bound_early_qmax128": init_pen + 2 * 128 * win + 2 * 128 * int(w.max())}


# ---------------------------------------------------------------- C library
def build_lib(build_dir=None):
    src = open(SRC, "rb").read()
    tag = hashlib.sha1(src).hexdigest()[:12]
    d = build_dir or os.path.join(tempfile.gettempdir(), "viterbi_wrap_0068_build")
    os.makedirs(d, exist_ok=True)
    so = os.path.join(d, f"core_{tag}.so")
    if not os.path.exists(so):
        tmp = so + f".{os.getpid()}.tmp"
        subprocess.run(["gcc", "-O3", "-Wall", "-shared", "-fPIC", "-o", tmp, SRC, "-lm"], check=True)
        os.replace(tmp, so)
    lib = ctypes.CDLL(so)
    lib.vw_run_cell.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p]
    lib.vw_set_init_pen.argtypes = [ctypes.c_int]
    lib.vw_decode.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
    lib.vw_encode.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.vw_interleaver.argtypes = [ctypes.c_int, ctypes.c_void_p]
    lib.vw_noise_llr.argtypes = [ctypes.c_int, ctypes.c_double, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_void_p]
    assert lib.vw_nstat() == len(STATS) and lib.vw_nclass() == len(CLASSES) and lib.vw_nstep() == NSTEP
    return lib


def _work(task):
    mode, cls, ncw, seed, build_dir, init_pen = task
    lib = build_lib(build_dir)
    lib.vw_set_init_pen(init_pen)
    st = np.zeros(len(STATS), np.int64)
    lib.vw_run_cell(mode, cls, ncw, seed, st.ctypes.data)
    return mode, cls, st


def run(codewords_per_cell, chunk, seed, jobs, build_dir=None, init_pen=INIT_PEN):
    build_lib(build_dir)                                   # compile once before the workers start
    cells = [(m, c) for m in range(len(fec.MODES)) for c in range(len(CLASSES))]
    tasks = []
    for (m, c) in cells:
        left = codewords_per_cell
        while left > 0:
            tasks.append((m, c, min(chunk, left)))
            left -= chunk
    seeds = spawn_seeds(seed, len(tasks))
    out = pmap(_work, [(m, c, n, s, build_dir, init_pen) for (m, c, n), s in zip(tasks, seeds)], jobs=jobs)
    agg = {}
    for m, c, st in out:
        a = agg.setdefault((m, c), np.zeros(len(STATS), np.int64))
        for i, k in enumerate(STATS):
            a[i] = max(a[i], st[i]) if k in MAXKEYS else a[i] + st[i]
    return agg


def summarise(agg, params, wall):
    bounds = [mode_bound(md, init_pen=params["init_pen"]) for md in fec.MODES]
    modes = []
    tot = {k: 0 for k in STATS if k not in MAXKEYS}
    for m, md in enumerate(fec.MODES):
        row = {"mode": md["name"], "bound": bounds[m], "classes": {}}
        mt = {k: 0 for k in STATS if k not in MAXKEYS}
        mx = {k: 0 for k in MAXKEYS}
        for c, cn in enumerate(CLASSES):
            d = dict(zip(STATS, (int(x) for x in agg[(m, c)])))
            row["classes"][cn] = d
            for k in mt:
                mt[k] += d[k]
            for k in mx:
                mx[k] = max(mx[k], d[k])
        row["totals"] = {**mt, **mx}
        row["spread_vs_bound"] = round(mx["spread_max"] / bounds[m]["spread_bound"], 3)
        modes.append(row)
        for k in tot:
            tot[k] += mt[k]
    mism = {v: sum(tot[f"{x}_{v}"] for x in ("dec", "bits0", "bitsb", "met")) for v in ("w", "n1", "n32")}
    ok = mism["w"] == 0 and all(b["cmp_bound_early"] < 32768 for b in bounds)
    return {"params": params, "wall_seconds": round(wall, 1), "total_codewords": tot["n"], "mismatches_total": mism,
            "totals": tot, "modes": modes, "pass": bool(ok)}


def report(res):
    L = ["# Wrapping Viterbi metrics: bound and extreme-input test (task 0068 item 1)", "",
         f"Codewords: {res['total_codewords']:,} (K = {K_INFO} info bits + 6 tail, 4006 steps), wall time {res['wall_seconds']} s, "
         f"params {json.dumps(res['params'])}.", "",
         f"Result: **{'PASS' if res['pass'] else 'FAIL'}**. Mismatch counts (sum of decision words, bits from state 0, bits from best "
         f"state, final metrics): WRAP16 {res['mismatches_total']['w']}, NORM every step {res['mismatches_total']['n1']}, "
         f"NORM every 32 steps {res['mismatches_total']['n32']}. Saturation events of the normalising variants: "
         f"{res['totals']['sat_n1']} / {res['totals']['sat_n32']} codewords.", "",
         "## Bound per mode (soft values int8 +-127, branch metric = 2 x float metric)", "",
         "Spread (max - min path metric, t >= 6) <= sum over 6 = K-1 consecutive steps of the branch-metric range (2 (|a|+|b|) <= 508 "
         "unpunctured, 254 per kept value); the wrapping compare needs |c1 - c0| < 2^15, c1 - c0 <= spread + one branch range "
         f"(+ {INIT_PEN} start penalty of the unreachable states in the first 6 steps).", "",
         "| mode | kept values / 6 steps | spread bound | compare bound (late / early) | signed bits needed (late / incl. start penalty) | headroom vs 2^15 | max spread seen | seen / bound | max compare seen |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in res["modes"]:
        b, t = r["bound"], r["totals"]
        L.append(f"| {r['mode']} | {b['kept_in_6_steps_max']} | {b['spread_bound']} | {b['cmp_bound_late']} / {b['cmp_bound_early']} | "
                 f"{b['bits_needed_signed_late']} / {b['bits_needed_signed']} | x{b['margin_vs_2^15']} | {t['spread_max']} | {r['spread_vs_bound']} | "
                 f"{t['cmp_late']} (all steps {t['cmp_all']}) |")
    L += ["", "## Per class (all modes together)", "", "| class | codewords | WRAP mismatches | NORM1 | NORM32 | REF decode errors |", "|---|---|---|---|---|---|"]
    for cn in CLASSES:
        s = {k: sum(r["classes"][cn][k] for r in res["modes"]) for k in STATS if k not in MAXKEYS}
        w = s["dec_w"] + s["bits0_w"] + s["bitsb_w"] + s["met_w"]
        n1 = s["dec_n1"] + s["bits0_n1"] + s["bitsb_n1"] + s["met_n1"]
        n32 = s["dec_n32"] + s["bits0_n32"] + s["bitsb_n32"] + s["met_n32"]
        L.append(f"| {cn} | {s['n']:,} | {w} | {n1} | {n32} | {s['ref_err']:,} |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--codewords-per-cell", type=int, default=100000)
    ap.add_argument("--chunk", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=68001)
    ap.add_argument("--out", default="analysis/results/viterbi_wrap_0068")
    ap.add_argument("--build-dir", default=None)
    ap.add_argument("--init-pen", type=int, default=INIT_PEN, help="start penalty of the unreachable states (model: 16384; spike: 4000)")
    ap.add_argument("--bound-only", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    if a.bound_only:
        for md in fec.MODES:
            print(json.dumps(mode_bound(md, init_pen=a.init_pen)))
        return 0
    t0 = time.time()
    agg = run(a.codewords_per_cell, a.chunk, a.seed, a.jobs, a.build_dir, a.init_pen)
    res = summarise(agg, {"codewords_per_cell": a.codewords_per_cell, "chunk": a.chunk, "seed": a.seed, "jobs": a.jobs, "init_pen": a.init_pen},
                    time.time() - t0)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(report(res))
    print(report(res))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
