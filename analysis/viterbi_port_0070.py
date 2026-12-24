# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0070 item 5a: the C++ Viterbi port (scalar kernel, vector-extension kernel, decode_codeword) against the int32 reference
of task 0068 on its 11 modes x 10 input classes, bit-exact (decisions, decoded bits, final metrics modulo 2^16).

Reuses the generator and the int32 reference of analysis/viterbi_wrap_0068_core.c (make_input / dec_ref through
vw_run_cell_check: the same seed gives the same codewords as vw_run_cell; checked at start on one small cell) and the
C++ sources of cpp/src/ (MODEM_SIMD=vext selection), compiled with analysis/viterbi_port_0070_shim.cpp into one shared library.
Start penalty of the reference: 4096 (the port's value; decisions and final metrics do not depend on it above 3072).

    python3 -m analysis.viterbi_port_0070 --codewords-per-cell 182000 --jobs 54 --build-dir /work/vp0070_build \\
        --out analysis/results/viterbi_port_0070          # 2.0e7 codewords (sim-box)
    python3 -m analysis.viterbi_port_0070 --codewords-per-cell 200 --chunk 100 --out <scratch dir>   # smoke test

Chunks of --chunk codewords with seeds from modem.parallel.spawn_seeds (result independent of --jobs). The sim-box /tmp is
noexec: give --build-dir on /work there.
"""
import argparse
import ctypes
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

import numpy as np

from analysis import viterbi_wrap_0068 as VW
from analysis.tx_port_0072 import PFFFT_DIR, PFFFT_C, pffft_objects
from modem import fec
from modem.parallel import add_jobs_argument, pmap, spawn_seeds

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SHIM = os.path.join(HERE, "viterbi_port_0070_shim.cpp")
CPP = os.path.join(REPO, "cpp")
INIT_PEN = 4096
VARIANTS = ["scalar", "vext", "decode_codeword"]
FIELDS = ["decisions", "bits", "metrics"]


def cpp_sources():
    """Module sources as cpp/build.py selects them for MODEM_SIMD=vext (with cpp/generated/*.cpp, the ErrorCode name table since task 0081)."""
    out = sorted(glob.glob(os.path.join(CPP, "generated", "*.cpp")))
    for f in sorted(glob.glob(os.path.join(CPP, "src", "*", "*.cpp"))):
        b = os.path.basename(f)
        if b.endswith(".test.cpp") or b.endswith("_kernel_neon.cpp") or ("_select_" in b and not b.endswith("_select_vext.cpp")):
            continue
        out.append(f)
    return out


def build_lib(build_dir=None):
    srcs = [VW.SRC, SHIM] + cpp_sources()
    h = hashlib.sha1()
    for f in srcs + sorted(glob.glob(os.path.join(CPP, "src", "*", "*.h"))) + sorted(glob.glob(os.path.join(CPP, "generated", "*.h"))) \
            + [os.path.join(PFFFT_DIR, f) for f in PFFFT_C]:
        h.update(f.encode()); h.update(open(f, "rb").read())
    tag = h.hexdigest()[:12]
    d = build_dir or os.path.join(tempfile.gettempdir(), "viterbi_port_0070_build")
    os.makedirs(d, exist_ok=True)
    so = os.path.join(d, f"port_{tag}.so")
    if not os.path.exists(so):
        tmp = f"{so}.{os.getpid()}.tmp"
        core_o = f"{so}.{os.getpid()}.core.o"
        subprocess.run(["gcc", "-O3", "-Wall", "-fPIC", "-c", VW.SRC, "-o", core_o], check=True)
        flags = ["-std=c++17", "-O3", "-Wall", "-Wextra", "-Wpedantic", "-Wshadow", "-Werror", "-fno-exceptions", "-fno-rtti", "-fPIC",
                 f"-I{CPP}/src", f"-I{CPP}/generated", f"-I{PFFFT_DIR}"]
        objs = pffft_objects(d, pic=True)
        subprocess.run(["g++", *flags, "-shared", "-o", tmp, SHIM, *cpp_sources(), *objs, core_o, "-lm"], check=True)
        os.remove(core_o)
        os.replace(tmp, so)
    lib = ctypes.CDLL(so)
    lib.vp_run_cell.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
    lib.vp_production_variant.restype = ctypes.c_char_p
    lib.vw_run_cell.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p]
    lib.vw_set_init_pen.argtypes = [ctypes.c_int]
    assert lib.vp_n_counts() == 10 and lib.vw_nstat() == len(VW.STATS)
    return lib


def _work(task):
    mode, cls, ncw, seed, build_dir = task
    lib = build_lib(build_dir)
    st = np.zeros(len(VW.STATS), np.int64)
    cnt = np.zeros(10, np.int64)
    rc = lib.vp_run_cell(mode, cls, ncw, seed, INIT_PEN, st.ctypes.data, cnt.ctypes.data)
    if rc != 0:
        raise RuntimeError(f"vp_run_cell returned {rc}")
    return mode, cls, st, cnt


def same_inputs_check(lib, seed=70051, ncw=12):
    """vw_run_cell and the check runner see the same codewords: their common statistics agree on every class (mode 3 and 10)."""
    common = ["n", "spread_max", "cmp_all", "cmp_late", "ref_err", "nontrivial"]
    idx = [VW.STATS.index(k) for k in common]
    for mode in (3, 10):
        for cls in range(len(VW.CLASSES)):
            a = np.zeros(len(VW.STATS), np.int64)
            b = np.zeros(len(VW.STATS), np.int64)
            c = np.zeros(10, np.int64)
            lib.vw_set_init_pen(INIT_PEN)
            lib.vw_run_cell(mode, cls, ncw, seed + cls, a.ctypes.data)
            lib.vp_run_cell(mode, cls, ncw, seed + cls, INIT_PEN, b.ctypes.data, c.ctypes.data)
            if not np.array_equal(a[idx], b[idx]):
                raise RuntimeError(f"generator mismatch mode {mode} class {VW.CLASSES[cls]}: {a[idx]} vs {b[idx]}")
    return True


def run(codewords_per_cell, chunk, seed, jobs, build_dir=None):
    lib = build_lib(build_dir)
    same_inputs_check(lib)
    cells = [(m, c) for m in range(len(fec.MODES)) for c in range(len(VW.CLASSES))]
    tasks = []
    for (m, c) in cells:
        left = codewords_per_cell
        while left > 0:
            tasks.append((m, c, min(chunk, left)))
            left -= chunk
    seeds = spawn_seeds(seed, len(tasks))
    out = pmap(_work, [(m, c, n, s, build_dir) for (m, c, n), s in zip(tasks, seeds)], jobs=jobs)
    agg = {}
    for m, c, st, cnt in out:
        a = agg.setdefault((m, c), [np.zeros(len(VW.STATS), np.int64), np.zeros(10, np.int64)])
        for i, k in enumerate(VW.STATS):
            a[0][i] = max(a[0][i], st[i]) if k in VW.MAXKEYS else a[0][i] + st[i]
        a[1] += cnt
    return agg, lib.vp_production_variant().decode()


def summarise(agg, params, wall, production):
    cells = []
    tot = np.zeros(10, np.int64)
    n = 0
    for (m, c), (st, cnt) in sorted(agg.items()):
        tot += cnt
        n += int(st[VW.STATS.index("n")])
        cells.append({"mode": fec.MODES[m]["name"], "class": VW.CLASSES[c], "codewords": int(st[VW.STATS.index("n")]),
                      "ref_decode_errors": int(st[VW.STATS.index("ref_err")]), "max_compare_operand": int(st[VW.STATS.index("cmp_all")]),
                      "mismatches": {v: {f: int(cnt[3 * i + j]) for j, f in enumerate(FIELDS)} for i, v in enumerate(VARIANTS)},
                      "codewords_with_any_mismatch": int(cnt[9])})
    totals = {v: {f: int(tot[3 * i + j]) for j, f in enumerate(FIELDS)} for i, v in enumerate(VARIANTS)}
    return {"params": params, "wall_seconds": round(wall, 1), "total_codewords": n, "production_kernel": production,
            "mismatches_total": totals, "codewords_with_any_mismatch": int(tot[9]), "pass": bool(tot[9] == 0), "cells": cells}


def report(res):
    p = res["params"]
    L = ["# C++ Viterbi port against the int32 reference (task 0070 item 5a)", "",
         f"Codewords: {res['total_codewords']:,} (11 modes x 10 classes of task 0068, K = 4000 + 6 tail), wall time {res['wall_seconds']} s, "
         f"params {json.dumps(p)}. Production kernel of the build: {res['production_kernel']}.", "",
         f"Result: **{'PASS' if res['pass'] else 'FAIL'}**: codewords with any mismatch {res['codewords_with_any_mismatch']}.", "",
         "| variant | decision words | decoded bits | final metrics (mod 2^16) |", "|---|---|---|---|"]
    for v in VARIANTS:
        t = res["mismatches_total"][v]
        L.append(f"| {v} | {t['decisions']} | {t['bits']} | {t['metrics']} |")
    L += ["", "## Per class (all modes)", "", "| class | codewords | mismatching codewords | REF decode errors | max compare operand |", "|---|---|---|---|---|"]
    for cn in VW.CLASSES:
        rows = [c for c in res["cells"] if c["class"] == cn]
        L.append(f"| {cn} | {sum(r['codewords'] for r in rows):,} | {sum(r['codewords_with_any_mismatch'] for r in rows)} | "
                 f"{sum(r['ref_decode_errors'] for r in rows):,} | {max(r['max_compare_operand'] for r in rows)} |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--codewords-per-cell", type=int, default=182000)
    ap.add_argument("--chunk", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=70005)
    ap.add_argument("--out", default="analysis/results/viterbi_port_0070")
    ap.add_argument("--build-dir", default=None)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    t0 = time.time()
    agg, production = run(a.codewords_per_cell, a.chunk, a.seed, a.jobs, a.build_dir)
    res = summarise(agg, {"codewords_per_cell": a.codewords_per_cell, "chunk": a.chunk, "seed": a.seed, "jobs": a.jobs, "init_pen": INIT_PEN},
                    time.time() - t0, production)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(report(res))
    print(report(res))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
