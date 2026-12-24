# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0079 item 2a: instruction classes of the decoder on the Raspberry Pi 4 from perf samples (cpp/tools/run_board_perf.sh).

    python3 -m analysis.perf_class_0079 --dis DEMOD_BENCH.dis --ips-dir DIR --log LOG [--out analysis/results/raspi_double_0079]

DEMOD_BENCH.dis: `aarch64-linux-gnu-objdump -d --no-show-raw-insn -C` of the very binary that ran (the docker image raspi-spike-cross has it). Every sampled
instruction address (perf record -e cycles:u / instructions:u, folded "count ip" lines) is looked up in the disassembly and put in one class:
  ld_st      loads and stores (ldr/ldp/str/stp/ldur/ld1/st1/...; sub-split by the register: NEON vector, FP scalar d / s, integer)
  neon       Advanced SIMD with vector registers (v0.4s, v1.2d, element forms v2.d[1]); sub-split .2d / [d] (double lanes) and the rest
  fp_double  scalar FP on d registers (fadd d0, fmadd d0, fcvt d0, s1 counts as double: the result is double; scvtf d0, x1)
  fp_single  scalar FP on s registers (no d register in the operands)
  other      integer, branches, moves, system
Cycle samples carry skid (the A72 PMU attributes a sample to an instruction near the one that stalled), so the classes of cycles are a time
share by neighbourhood, not exact; the instruction samples are an unbiased instruction mix. The exact class counts of the A72 events
(LD_SPEC, ST_SPEC, DP_SPEC, ASE_SPEC, VFP_SPEC: speculative, all of FP together) come from the perf stat lines of the log, per demodulate()
= (REPS run - 1 run) / (REPS - 1).
"""
import argparse
import json
import re
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path

LDST = re.compile(r"^(ld|st)[a-z0-9]*$")
VEC = re.compile(r"\bv\d+\.(\d*)([bhsd])\b|\bv\d+\.[bhsd]\[\d+\]|\{v\d+")
VEC_D = re.compile(r"\bv\d+\.2d\b|\bv\d+\.d\[\d+\]|\{v\d+\.2d")
DREG = re.compile(r"\bd\d+\b")
SREG = re.compile(r"\bs\d+\b")
QREG = re.compile(r"\bq\d+\b")
FP_PREFIX = ("f", "scvtf", "ucvtf")
CLASSES = ("fp_double", "fp_single", "neon", "ld_st", "other")


def classify(mn, ops):
    """(class, sub-class) of one instruction."""
    ops = ops.split("//")[0]
    if LDST.match(mn) and not mn.startswith("ldaxr") or mn in ("ldr", "str"):
        if VEC.search(ops) or QREG.search(ops):
            return "ld_st", "neon"
        if DREG.search(ops):
            return "ld_st", "fp_d"
        if SREG.search(ops):
            return "ld_st", "fp_s"
        return "ld_st", "int"
    if VEC.search(ops):
        return "neon", "double" if VEC_D.search(ops) else "other"
    if mn.startswith(FP_PREFIX) or mn.startswith("fcvt"):
        if DREG.search(ops):
            return "fp_double", mn
        if SREG.search(ops):
            return "fp_single", mn
    return "other", "branch" if mn.startswith(("b", "cb", "tb", "ret", "bl")) else "int"


def read_dis(path):
    """{address: (mnemonic, operands)} and the function table [(start, name)] sorted."""
    ins, funcs = {}, []
    fre = re.compile(r"^([0-9a-f]+) <(.*)>:$")
    ire = re.compile(r"^\s+([0-9a-f]+):\s+(\S+)\s*(.*)$")
    for line in Path(path).read_text(errors="replace").splitlines():
        m = ire.match(line)
        if m:
            ins[int(m.group(1), 16)] = (m.group(2), m.group(3))
            continue
        m = fre.match(line)
        if m:
            funcs.append((int(m.group(1), 16), m.group(2)))
    funcs.sort()
    return ins, funcs


def short_name(name):
    """Function name without the argument list and return type (for the tables)."""
    depth, out = 0, []
    for ch in name:
        if ch == "(":
            depth += 1
        if depth == 0:
            out.append(ch)
        if ch == ")":
            depth -= 1
    s = "".join(out)
    return re.sub(r"\[clone [^\]]*\]", "", s).strip()


def read_ips(path):
    out = []
    for line in Path(path).read_text().splitlines():
        p = line.split()
        if len(p) == 2:
            out.append((int(p[0]), int(p[1], 16)))
    return out


def profile(ips, ins, funcs):
    """Per function and per class: sample counts; unknown ips (outside the disassembly) are counted apart."""
    starts = [f[0] for f in funcs]
    per_fn = defaultdict(lambda: defaultdict(int))
    sub = defaultdict(int)
    unknown = 0
    for n, ip in ips:
        if ip not in ins:
            unknown += n
            continue
        mn, ops = ins[ip]
        c, s = classify(mn, ops)
        fn = short_name(funcs[bisect_right(starts, ip) - 1][1]) if starts and ip >= starts[0] else "?"
        per_fn[fn][c] += n
        sub[f"{c}:{s}"] += n
    return per_fn, dict(sub), unknown


def stat_counts(log):
    """{cell: {reps: {event: count}}} from the '#stat_line CELL REPS count,,event,...' lines (perf stat -x,)."""
    out = defaultdict(lambda: defaultdict(dict))
    for line in Path(log).read_text(errors="replace").splitlines():
        if not line.startswith("#stat_line "):
            continue
        _, cell, reps, rest = line.split(" ", 3)
        f = rest.split(",")
        if len(f) > 2 and f[0].replace(".", "").isdigit():
            out[cell][int(reps)][f[2]] = float(f[0])
    return out


def per_decode(stats, reps):
    """Event counts of one demodulate(): (REPS run - 1 run) / (REPS - 1), events of both perf stat runs merged (instructions and cycles from the first)."""
    res = {}
    for cell, d in stats.items():
        hi, lo = d.get(reps, {}), d.get(1, {})
        res[cell] = {ev: (hi[ev] - lo.get(ev, 0.0)) / (reps - 1) for ev in hi if ev in lo}
    return res


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dis", required=True)
    p.add_argument("--ips-dir", required=True)
    p.add_argument("--log", required=True)
    p.add_argument("--reps", type=int, default=41)
    p.add_argument("--out", default="analysis/results/raspi_double_0079")
    a = p.parse_args(argv)
    ins, funcs = read_dis(a.dis)
    res = {"cells": {}, "per_decode_events": per_decode(stat_counts(a.log), a.reps)}
    for f in sorted(Path(a.ips_dir).glob("*.ips")):
        cell, ev = f.name.split(".")[:2]
        per_fn, sub, unknown = profile(read_ips(f), ins, funcs)
        tot = sum(sum(v.values()) for v in per_fn.values()) + unknown
        res["cells"].setdefault(cell, {})[ev] = {
            "samples": tot, "unknown": unknown,
            "classes": {c: sum(v[c] for v in per_fn.values()) for c in CLASSES},
            "sub": sub,
            "functions": {fn: dict(v) for fn, v in sorted(per_fn.items(), key=lambda kv: -sum(kv[1].values()))},
        }
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "perf_classes.json").write_text(json.dumps(res, indent=1))
    for cell, evs in res["cells"].items():
        for ev, r in evs.items():
            t = r["samples"]
            print(cell, ev, t, " ".join(f"{c} {100 * r['classes'][c] / t:.1f}%" for c in CLASSES), f"unknown {100 * r['unknown'] / t:.1f}%")
    return res


if __name__ == "__main__":
    main()
