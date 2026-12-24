#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 V.5: acceptance run of the V3b equaliser in the two-modem IQ loop: the SAME modem_server, V3b off (MODEM_V3B=0) against on (MODEM_V3B=1).

Paired seeds, the fixed harness (IqEnv._find), profile pi4_hat150, chip delay of group 5 (RX 0.031 ms / TX 0), scan 10 ms / 4096-sample blocks, policy auto.
Rows: static = the per-attempt rows of the published table (AWGN 15 / 30, ALPINE 20 / 30, STRESS 25 / 35 x 1 B .. 1 MB); time-varying = varying_norm at
fd 1, 2, 3, 5 Hz, ALPINE 20 / 30 and STRESS 25 / 35, 1 kB .. 1 MB.

    MODEM_SERVER=/abs/path/modem_server python3 analysis/v3b_loop_0091.py run --out analysis/results/v3b_loop_0091 --jobs 54       # sim-box
    python3 analysis/v3b_loop_0091.py summary --out analysis/results/v3b_loop_0091
"""
import argparse
import json
import os
import statistics as st
import sys
import time
from collections import defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from modem import parallel                    # noqa: E402
from tools import loop_table                  # noqa: E402

CHIP = dict(rx_filter_delay_s=0.031e-3, tx_filter_delay_s=0.0)
VARIANTS = (("v3b off", "0"), ("v3b on", "1"))
DECODE = {"v3b off": "pi", "v3b on": "pi"}          # task 0091 H.4: --decode-on pi_v3b (the V.5 run used pi for both)
SIZES = (1, 1000, 10000, 100000, 1000000)
FDS = (1.0, 2.0, 3.0, 5.0)
VARYING_POINTS = (("ALPINE", 20.0), ("STRESS", 25.0), ("ALPINE", 30.0), ("STRESS", 35.0))
HDR = "<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->"


def make_cases(seeds, max_s, binary, decode=DECODE):
    base = [dict(scenario=s, esn0_db=e, policy="auto", size=z) for s, e in loop_table.POINTS for z in SIZES]
    for fd in FDS:
        for s, e in VARYING_POINTS:
            for z in SIZES[1:]:
                base.append(dict(scenario=s, esn0_db=e, policy="auto", size=z, channel="varying_norm", fd_hz=fd))
    return [dict(b, seed=seed, scan_ms=10.0, block=4096, chip=dict(CHIP), max_s=max_s, binary=binary, variant=label, v3b=flag, hw="pi4_hat150", decode=decode[label])
            for b in base for seed in seeds for label, flag in VARIANTS]


def one(c):
    os.environ["MODEM_V3B"] = c["v3b"]          # inherited by the modem_server child of this worker
    r = loop_table.one(c)
    r["key"] = loop_table.key(c) + "|" + c["variant"]
    r["case"] = {k: v for k, v in c.items() if k != "binary"}
    return {k: v for k, v in r.items() if k not in ("log",)}


def chan(c):
    return "per attempt" if c.get("channel", "attempt") == "attempt" else f"{c['channel']} {c['fd_hz']:g} Hz"


def summarise(rows):
    """One row per (channel, scenario, Es/N0, size): paired ON minus OFF in kbit/s (median, min, max over the seeds)."""
    g = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        c = r["case"]
        g[(chan(c), c["scenario"], c["esn0_db"], c["size"])][c["variant"]][c["seed"]] = r["delivered_kbps"]
    out = []
    for k, v in g.items():
        off, on = v["v3b off"], v["v3b on"]
        seeds = sorted(set(off) & set(on))
        d = [on[s] - off[s] for s in seeds]
        out.append(dict(channel=k[0], scenario=k[1], esn0_db=k[2], size=k[3], n=len(d), off=st.median(off[s] for s in seeds), on=st.median(on[s] for s in seeds),
                        diff_median=st.median(d), diff_min=min(d), diff_max=max(d), negative=sum(x < -1e-9 for x in d)))
    order = {}
    for r in out:
        order.setdefault(r["channel"], len(order))
    return sorted(out, key=lambda r: (r["channel"] != "per attempt", r["channel"], r["scenario"], r["esn0_db"], r["size"]))


def group_name(r):
    return f"{'static' if r['channel'] == 'per attempt' else 'time-varying'}, {'short (1 B .. 10 kB)' if r['size'] <= 10000 else 'long (100 kB, 1 MB)'}"


def groups(res):
    gs = defaultdict(list)
    for r in res:
        gs[group_name(r)].append(r["diff_median"])
    return {k: dict(rows=len(v), min=min(v), median=st.median(v), max=max(v)) for k, v in sorted(gs.items())}


def lower(res):
    return [r for r in res if r["diff_median"] < -1e-9]


def md(res, head=None):
    L = [HDR, "# Task 0091 V.5: V3b off against on in the two-modem loop", ""]
    if head:
        L += [f"`analysis/v3b_loop_0091.py`, sim-box {head['date']}, {head['wall_s']} s, {head['n']} transfers, commit {head['commit']}, seeds {head['seeds']}, policy auto, "
              "scan 10 ms / 4096, profile pi4_hat150, chip RX 0.031 ms / TX 0. Delivered kbit/s, median of the seeds; diff = paired ON minus OFF (median, range over the seeds); "
              "neg = seeds where ON < OFF.", ""]
    L += ["| channel | point | size B | off | on | diff median | range | neg |", "|---|---|---|---|---|---|---|---|"]
    for r in res:
        L.append(f"| {r['channel']} | {r['scenario']} {r['esn0_db']:g} | {r['size']} | {r['off']:.2f} | {r['on']:.2f} | {r['diff_median']:+.2f} | "
                 f"{r['diff_min']:+.1f} .. {r['diff_max']:+.1f} | {r['negative']}/{r['n']} |")
    L += ["", "## Groups (paired median per row, then over the rows, kbit/s)", "", "| group | rows | min | median | max |", "|---|---|---|---|---|"]
    for k, v in groups(res).items():
        L.append(f"| {k} | {v['rows']} | {v['min']:+.2f} | {v['median']:+.2f} | {v['max']:+.2f} |")
    lo = lower(res)
    L += ["", f"## Rows whose median went down ({len(lo)})", ""]
    L += [f"- {r['channel']}, {r['scenario']} {r['esn0_db']:g}, {r['size']} B: {r['diff_median']:+.3f} kbit/s ({r['off']:.2f} -> {r['on']:.2f}; range {r['diff_min']:+.2f} .. {r['diff_max']:+.2f})"
          for r in lo] or ["- none"]
    return L


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=("run", "summary"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=None)
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--decode-on", default="pi", help="decode-time model of the V3b-on side (task 0091 H.4: pi_v3b)")
    ap.add_argument("--decode-off", default="pi")
    ap.add_argument("--max-s", type=float, default=900.0)
    a = ap.parse_args(argv)
    tj = os.path.join(a.out, "table.json")
    if a.what == "run":
        binary = os.environ["MODEM_SERVER"]
        seeds = list(range(1, a.seeds + 1))
        cs = make_cases(seeds, a.max_s, binary, {"v3b off": a.decode_off, "v3b on": a.decode_on})
        print(f"{len(cs)} transfers")
        t0 = time.time()
        rows = parallel.pmap(one, cs, jobs=a.jobs)
        os.makedirs(a.out, exist_ok=True)
        head = dict(commit=loop_table.git_commit(), date=time.strftime("%Y-%m-%d %H:%M"), seeds=seeds, max_s=a.max_s, n=len(cs), wall_s=round(time.time() - t0, 1), chip=CHIP, decode=dict(on=a.decode_on, off=a.decode_off))
        with open(tj, "w") as f:
            json.dump(dict(head=head, rows=rows), f, default=str)
        print(f"wrote {tj} ({head['wall_s']} s)")
    else:
        d = json.load(open(tj))
        res = summarise(d["rows"])
        with open(os.path.join(a.out, "summary.md"), "w") as f:
            f.write("\n".join(md(res, d["head"])) + "\n")
        with open(os.path.join(a.out, "summary_small.json"), "w") as f:
            json.dump(dict(head=d["head"], groups=groups(res), lower=lower(res), rows=res), f, indent=0)
            f.write("\n")
        print(f"wrote {a.out}/summary.md")


if __name__ == "__main__":
    main()
