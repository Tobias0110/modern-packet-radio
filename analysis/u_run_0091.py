# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 U: compact summary of the 1 h i2s_duplex runs with the realistic load (xruns, mlock, decodes, load).

Reads the per-cycle run and decode records of bench/hat_0090 (analysis/results/hat_txcal_0090/h1_{run,decode}_LABEL_cN.json,
not tracked: 2.9 MB) and the a1_bench load logs (analysis/a1_load_0091.summary), and writes analysis/results/u_run_0091/summary.json.

    python3 analysis/u_run_0091.py --hour u=LOAD_LOG_1 --hour u2=LOAD_LOG_2
"""
import argparse
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import a1_load_0091 as a1  # noqa: E402

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
SRC = os.path.join(RES, "hat_txcal_0090")
OUT = os.path.join(RES, "u_run_0091")


def hour(label, cycles=16):
    starts = xr_play = xr_cap = mlock_bad = 0
    xruns, ok, n, sinr, lost = [], 0, 0, [], []
    for c in range(1, cycles + 1):
        run = json.load(open(os.path.join(SRC, f"h1_run_{label}_c{c}.json")))
        for k, m in run["conditions"]["corr"]["modes"].items():
            a = m["args"]
            starts += int(a[a.index("--starts") + 1])
            mlock_bad += sum(1 for v in m.get("mlock", []) if v != 1)
            for x in m.get("xrun_starts", []):
                xr_play += x["xruns_playback"]
                xr_cap += x["xruns_capture"]
                xruns.append(dict(cycle=c, mode=int(k), capture=x["capture"], playback=x["xruns_playback"],
                                  capture_xruns=x["xruns_capture"]))
        dec = json.load(open(os.path.join(SRC, f"h1_decode_{label}_c{c}.json")))
        for r in dec["rows"]:
            ok += r["cpp_ok"]
            n += r["n"]
            sinr += r["cpp_sinr"]
            if r["cpp_ok"] < r["n"]:
                lost.append(dict(cycle=c, mode=r["mode"], capture=r["capture"], lost=r["n"] - r["cpp_ok"]))
    q = statistics.quantiles(sinr, n=20)
    return dict(cycles=cycles, starts=starts, mlock_failed=mlock_bad, xruns_playback=xr_play, xruns_capture=xr_cap,
                xruns=xruns, bursts=n, decoded=ok, lost=lost, sinr_median_db=round(statistics.median(sinr), 2),
                sinr_p5_db=round(q[0], 2))


def late_hist(log):
    late = sorted((a1.case_row(d)["io_late_max_ms"] or 0.0) for d in a1.rows(log))
    return dict(cases=len(late), median_ms=late[len(late) // 2], over_10_ms=sum(x > 10 for x in late),
                over_20_ms=sum(x > 20 for x in late), max_ms=late[-1])


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--hour", action="append", required=True, help="LABEL=LOAD_LOG")
    args = p.parse_args()
    out = {}
    for h in args.hour:
        label, log = h.split("=", 1)
        s = a1.summary(log, label)
        s.pop("log", None)
        out[label] = dict(chain=hour(label), load=s, io_late=late_hist(log))
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "summary.json"), "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps({k: dict(v["chain"], xruns=len(v["chain"]["xruns"])) for k, v in out.items()}, indent=1))


if __name__ == "__main__":
    main()
