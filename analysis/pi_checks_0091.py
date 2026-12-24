# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 V.4 / H.3 / H.4: the Pi checks of the current tree (cpp/build-pi91, AArch64 NEON), product placement, board logs in analysis/results/pi_checks_0091/.

- a1 (run_board_a1.sh, two passes each): V3b on (default), V3b off (MODEM_V3B=0), V3b on with 1024-sample blocks: the highest real-time second against A1 0.95,
  the load per core, the decode CPU per case (V3b cost), and the hand-over term of the Pi CHAIN_S at scan 10 ms (the mean of latency - worker wall over the
  bursts found while on air: air time >= HAND_OVER_MIN_AIR_MS; at scan 100 ms task 0080 used air > 2 x scan, which at 10 ms would take in bursts that are
  found only after their end).
- demod (run_board_demod.sh, V3b on / off): the nnls decode fit of task 0076 / 0079 (c0, c1 per info bit, c2 per symbol and rate).

    python3 -m analysis.pi_checks_0091        -> results.json and summary.md in analysis/results/pi_checks_0091/
"""
import json
from pathlib import Path

import numpy as np

from analysis import a1_load_0091 as A
from analysis import decode_model_0076 as M

OUT = Path(__file__).resolve().parent / "results" / "pi_checks_0091"
HAND_OVER_MIN_AIR_MS = 100.0
HAND_OVER_0080_MS = 18.31            # the hand-over term inside the Pi CHAIN_S (task 0080; scan 100 ms, 2048-sample margin)
VARIANTS = {"v3b_on": "board_v3b_on.log", "v3b_off": "board_v3b_off.log", "blk1024": "board_blk1024.log"}
DEMOD_LOG = "board_demod_v3b.log"
DEMOD_SECTIONS = {"v3b_on": "demod_neon_v3b1", "v3b_off": "demod_neon_v3b0"}


def hand_over(s, min_air_ms=HAND_OVER_MIN_AIR_MS):
    h = [r["hand_over_ms"] for r in s["cases"] if r["case"] != "idle" and r["air_ms"] >= min_air_ms]
    return dict(mean_ms=float(np.mean(h)), median_ms=float(np.median(h)), min_ms=float(min(h)), max_ms=float(max(h)), n=len(h), min_air_ms=min_air_ms)


def run(out=OUT):
    res = {"task": "0091 V.4 / H.3 / H.4", "a1": {}, "fit": {}}
    for k, f in VARIANTS.items():
        s = A.summary(out / f, k)
        res["a1"][k] = dict({kk: v for kk, v in A.brief(s).items() if kk not in ("hand_over_ms_mean", "hand_over_ms_range", "hand_over_cases", "log")},
                            hand_over=hand_over(s), log=f)
    for k, sec in DEMOD_SECTIONS.items():
        f = M.fit(M.board_rows(out / DEMOD_LOG, sec))
        res["fit"][k] = dict(c0_fit=f["c0"], c1=f["c1"], c2=list(f["c2"]), n=f["n"], rms=f["rms"], worst=f["worst"])
    on = res["a1"]["v3b_on"]["hand_over"]["mean_ms"]
    res["hand_over_change_ms"] = on - HAND_OVER_0080_MS
    (out / "results.json").write_text(json.dumps(res, indent=1) + "\n")
    L = ["# Task 0091: Pi checks (V.4 V3b cost, H.3 block 1024, H.4 hand-over and decode fit)", "",
         "| variant | highest RT second (A1 0.95) | case | core 2 max | core 3 max | decode fraction max | data ok / sent | hand-over ms (air >= 100 ms) |",
         "|---|---|---|---|---|---|---|---|"]
    for k, e in res["a1"].items():
        h = e["hand_over"]
        L.append(f"| {k} | {e['rt_second_max']:.3f} | {e['rt_second_max_case']} | {e['core_load_max']['2']:.3f} | {e['core_load_max']['3']:.3f} | "
                 f"{e['decode_frac_max']:.3f} | {e['data_ok']} / {e['data_sent']} | {h['mean_ms']:.2f} ({h['min_ms']:.1f} .. {h['max_ms']:.1f}, n {h['n']}) |")
    L += ["", "| decode fit | c0 fit ms | c1 ns per info bit | c2 us per symbol (rate 0 / 1 / 2) | rms | worst |", "|---|---|---|---|---|---|"]
    for k, f in res["fit"].items():
        L.append(f"| {k} | {1e3 * f['c0_fit']:.3f} | {1e9 * f['c1']:.1f} | " + " / ".join(f"{1e6 * c:.3f}" for c in f["c2"]) +
                 f" | {100 * f['rms']:.1f} % | {100 * f['worst']['rel']:+.1f} % |")
    L += ["", f"Hand-over term at scan 10 ms / 4096 (V3b on): {on:.2f} ms against {HAND_OVER_0080_MS} ms of task 0080 ({res['hand_over_change_ms']:+.2f} ms)."]
    (out / "summary.md").write_text("\n".join(L) + "\n")
    return res


if __name__ == "__main__":
    r = run()
    print((OUT / "summary.md").read_text())
