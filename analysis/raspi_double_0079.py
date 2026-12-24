# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0079 item 2c/2d: tables of the double-precision profile of the decoder on the Raspberry Pi 4 (no code built, arithmetic only).

    python3 -m analysis.raspi_double_0079 --dis DEMOD_BENCH.dis [--jobs N] [--n-ex 4000]

Inputs: `analysis/results/raspi_double_0079/board_perf0079.log` and `ips/*.ips` (cpp/tools/run_board_perf.sh, the 0078 NEON binary), the disassembly of that
binary (`aarch64-linux-gnu-objdump -d --no-show-raw-insn -C`, not committed: 15 MB, made again in the docker image raspi-spike-cross), the classes of
`analysis.perf_class_0079`. Per cell: the decode time is the counted cycles of one demodulate() (perf stat, (41 runs - 1 run) / 40) at 1.5 GHz; a function's
time = its cycle samples x period / 1.5 GHz / 41 (the samples include the burst generation of the bench, about 7 %, listed as "bench").
Bound (item 2c): saving of a function that became F times faster = its time x (1 - 1/F); goodput by the 0077 method (`a1_worker_0077.goodput_job`,
the Pi NEON candidate profile of `analysis.decode_model_pi_0079` scaled with `scaled_profile` so that its ready time for the cell = measured decode - saving
+ CHAIN_S). Writes tables.md and results.json to analysis/results/raspi_double_0079/.
"""
import argparse
import json
from pathlib import Path

from analysis import a1_worker_0077 as W
from analysis import decode_model_pi_0079 as PI
from analysis import perf_class_0079 as PC
from analysis.decode_model_0076 import CHAIN_S
from modem.parallel import add_jobs_argument, pmap

OUT = Path("analysis/results/raspi_double_0079")
HZ = 1.5e9
REPS = 41
PERIOD = {"cycles": 20011, "instructions": 30011}
CELLS = {"b7936_r0_m0": (0, 0, 7936, "7936 B QPSK 1/2"), "b7936_r0_m10": (10, 0, 7936, "7936 B 64-QAM 5/6"), "b512_r0_m0": (0, 0, 512, "512 B QPSK 1/2")}
FACTORS = (1.0, 1.5, 2.0)
# Hot functions with double arithmetic: source, stage(s) of the 0078 stage timers, kind of the double work, grid-only flag (clock_grid.cpp and what only it calls).
# kind: element-wise = independent outputs, 2 lanes keep every result bit-identical; reduction = a sum whose order changes when split into lanes
# (bit-identical only when the lanes are other outputs with the same per-output order); libcall = a libgcc / libm routine.
HOT = {
    "modem::lagrange_at": ("rx/equalizer.cpp", "grid regressors, payload equaliser rows, header equaliser", "element-wise (one cubic interpolation per position; 4-term sum in fixed order)", False),
    "modem::eq_regressors": ("rx/equalizer.cpp", "grid regressors, payload equaliser rows, header equaliser", "element-wise (positions, range check per tap)", False),
    "modem::::train_core": ("rx/equalizer.cpp", "grid PRESS+training, payload training, header equaliser", "reduction over rows per matrix entry (lanes = two entries keep the order), Cholesky 9x9 sequential", False),
    "__divdc3": ("libgcc (complex<double> division)", "grid rest (row / gain), payload tracking (v / g), header", "libcall, element-wise (one division per tap and row)", False),
    "__sincos": ("libm", "tracking (phase ramps), matched filter rotation, refine", "libcall, element-wise", False),
    "modem::PilotTracker::local_fit": ("rx/tracking.cpp", "grid tracking, payload tracking", "reduction (local regression sums over a window)", False),
    "modem::PilotTracker::estimate_ramp": ("rx/tracking.cpp", "grid tracking, payload tracking (ramp search)", "mixed: element-wise ramp, peak search", False),
    "modem::eq_apply": ("rx/equalizer.cpp", "grid rest, payload equaliser rows, header equaliser", "reduction over 9 taps per output (lanes = two outputs keep the order)", False),
    "modem::Demodulator::matched_filter": ("rx/demodulator.cpp", "payload matched filter", "element-wise rotation (double phase), float filter", False),
    "__ieee754_atan2": ("libm", "tracking, refine", "libcall, element-wise", False),
    "modem::PilotTracker::expand_all": ("rx/tracking.cpp", "payload tracking", "element-wise", False),
    "modem::ClockGrid::cost": ("rx/clock_grid.cpp", "grid rest", "mixed (cost sums)", True),
    "modem::PilotTracker::global_fit": ("rx/tracking.cpp", "header / grid / payload tracking", "reduction", False),
    "modem::::sinr_of": ("rx/demodulator.cpp", "SINR", "reduction", False),
}


def function_table(res, cell):
    cyc, ins = res["cells"][cell]["cycles"], res["cells"][cell]["instructions"]
    rows = []
    for fn, v in cyc["functions"].items():
        n = sum(v.values())
        iv = ins["functions"].get(fn, {})
        ni = sum(iv.values()) or 1
        rows.append({"fn": fn, "ms": n * PERIOD["cycles"] / HZ / REPS * 1e3,
                     "cyc": {c: v.get(c, 0) / n for c in PC.CLASSES}, "ins": {c: iv.get(c, 0) / ni for c in PC.CLASSES},
                     "dbl_ms": v.get("fp_double", 0) * PERIOD["cycles"] / HZ / REPS * 1e3})
    return sorted(rows, key=lambda r: -r["ms"])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dis", required=True)
    p.add_argument("--n-ex", type=int, default=4000)
    add_jobs_argument(p)
    a = p.parse_args(argv)
    res = PC.main(["--dis", a.dis, "--ips-dir", str(OUT / "ips"), "--log", str(OUT / "board_perf0079.log"), "--reps", str(REPS), "--out", str(OUT)])
    pi = PI.pi_profiles(PI.pi_rows())["neon"][1]
    out = {"cells": {}}
    jobs, meta = [], []
    for cell, (mode, rate, n, label) in CELLS.items():
        ev = res["per_decode_events"][cell]
        t_ms = ev["cycles:u"] / HZ * 1e3
        ft = function_table(res, cell)
        hot = [r for r in ft if r["fn"] in HOT]
        tot_s = res["cells"][cell]["cycles"]["samples"]
        classes = {k: res["cells"][cell][e]["classes"] for k, e in (("cycles", "cycles"), ("instructions", "instructions"))}
        dbl_ms = classes["cycles"]["fp_double"] * PERIOD["cycles"] / HZ / REPS * 1e3
        out["cells"][cell] = {"label": label, "decode_ms": t_ms, "events_per_decode": ev, "sampled_ms_per_rep": tot_s * PERIOD["cycles"] / HZ / REPS * 1e3,
                              "classes": {k: {c: v / sum(d.values()) for c, v in d.items()} for k, d in classes.items()},
                              "fp_double_cycles_ms": dbl_ms, "top": ft[:25], "hot": hot}
        targets = {"measured": t_ms}
        for r in hot:
            for f in FACTORS[1:]:
                targets[f"{r['fn']}|{f}"] = t_ms - r["ms"] * (1 - 1 / f)
        hot_ms = sum(r["ms"] for r in hot)
        for f in FACTORS[1:]:
            targets[f"all hot|{f}"] = t_ms - hot_ms * (1 - 1 / f)
            targets[f"all fp_double instructions|{f}"] = t_ms - dbl_ms * (1 - 1 / f)
        for k, t in targets.items():
            hw, _ = W.scaled_profile(pi, mode, rate, n, t / 1e3 + CHAIN_S)
            jobs.append((hw, mode, rate, n, a.n_ex))
            meta.append((cell, k, t))
    gp = pmap(W.goodput_job, jobs, jobs=a.jobs)
    for (cell, k, t), g in zip(meta, gp):
        out["cells"][cell].setdefault("goodput", {})[k] = {"decode_ms": t, **g}
    (OUT / "results.json").write_text(json.dumps(out, indent=1))
    lines = ["Written for: the project owner, Matthias and the planning chat (task 0079 item 2; tables of report.md).", ""]
    for cell, d in out["cells"].items():
        lines += [f"## {d['label']} (rate 0): decode {d['decode_ms']:.1f} ms (counted), sampled {d['sampled_ms_per_rep']:.1f} ms per repetition", "",
                  "| class | share of cycles (samples) | share of instructions (samples) |", "|---|---:|---:|"]
        for c in PC.CLASSES:
            lines.append(f"| {c} | {100 * d['classes']['cycles'][c]:.1f} % | {100 * d['classes']['instructions'][c]:.1f} % |")
        ev = d["events_per_decode"]
        ins = ev["instructions:u"]
        lines += ["", "Counted per demodulate() (A72 events, speculative): " + ", ".join(
            f"{name} {ev[k] / 1e6:.1f} M ({100 * ev[k] / ins:.1f} % of instructions)" for name, k in
            (("LD_SPEC", "r70:u"), ("ST_SPEC", "r71:u"), ("DP_SPEC (integer)", "r73:u"), ("ASE_SPEC (NEON)", "r74:u"), ("VFP_SPEC (scalar FP)", "r75:u"),
             ("BR_IMMED_SPEC", "r78:u"))) + f"; instructions {ins / 1e6:.1f} M, cycles {ev['cycles:u'] / 1e6:.1f} M (IPC {ins / ev['cycles:u']:.2f}).", "",
                  "| function | ms | share | double | single | NEON | ld/st | other (cycles) | double of instructions |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in d["top"][:20]:
            c = r["cyc"]
            lines.append(f"| `{r['fn'][:70]}` | {r['ms']:.2f} | {100 * r['ms'] / d['decode_ms']:.1f} % | {100 * c['fp_double']:.0f} % | {100 * c['fp_single']:.0f} % | "
                         f"{100 * c['neon']:.0f} % | {100 * c['ld_st']:.0f} % | {100 * c['other']:.0f} % | {100 * r['ins']['fp_double']:.0f} % |")
        lines += ["", "| function (double work) | source | stages (0078 timers) | kind | grid only | ms | saving at 1.5x / 2.0x, ms | goodput cons / prot at 1.0x, 1.5x, 2.0x, kbit/s |",
                  "|---|---|---|---|---|---:|---:|---|"]
        g = d["goodput"]
        g0 = g["measured"]
        for r in d["hot"]:
            src, st, kind, grid = HOT[r["fn"]]
            s15, s20 = r["ms"] * (1 - 1 / 1.5), r["ms"] * 0.5
            gp = " / ".join(f"{g[k]['kbps_cons']:.2f}, {g[k]['kbps_prot']:.2f}" for k in ("measured", f"{r['fn']}|1.5", f"{r['fn']}|2.0"))
            lines.append(f"| `{r['fn']}` | {src} | {st} | {kind} | {'yes' if grid else 'no'} | {r['ms']:.2f} | {s15:.2f} / {s20:.2f} | {gp} |")
        for k in ("all hot", "all fp_double instructions"):
            gp = " / ".join(f"{g[x]['kbps_cons']:.2f}, {g[x]['kbps_prot']:.2f}" for x in ("measured", f"{k}|1.5", f"{k}|2.0"))
            lines.append(f"| **{k}** | | | | | | "
                         f"{d['decode_ms'] - g[k + '|1.5']['decode_ms']:.2f} / {d['decode_ms'] - g[k + '|2.0']['decode_ms']:.2f} | {gp} |")
        lines.append("")
    (OUT / "tables.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
