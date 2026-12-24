#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0089 B.3 / B.4a: grids of the two-modem IQ loop (sim/iqloop through tools/loop_table.one, receiver and link unchanged, policy auto).

  knobs: scan interval {10, 100 ms} x block size {1024, 4096} (the hand-over margin is a constant of cpp/tools/rx_chain.h, HAND_OVER_MARGIN, and is
         not settable in modem_server without a C++ change: not run), sizes 1 kB .. 1 MB, AWGN 30 / ALPINE 20 / STRESS 25 dB, channel per attempt and
         varying_norm at fd 1 and 5 Hz (fading points only), 8 seeds.
  caps:  the burst cap of ADR 0016 (max_burst_bytes 7936 = default, 2048, 512) at the present receiver (scan 100 / 4096), ALPINE 20 / STRESS 25 dB,
         varying_norm at fd 1, 2 and 5 Hz, 100 kB and 1 MB, 8 seeds. Pilot spacing is fixed at 16 by frame v1 (no header field): not a loop knob.

Writes <out>/table.json (rows of loop_table.one with the grid fields; bulky, not in git). Summary: analysis/loop_grid_0089_summary.py.

    python3 analysis/loop_grid_0089.py knobs --out analysis/results/knobs_0089 --jobs 54        # sim-box
    python3 analysis/loop_grid_0089.py caps --out analysis/results/tracking_0089/loop_caps --jobs 54
"""
import argparse
import json
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from modem import parallel                    # noqa: E402
from tools import loop_table                  # noqa: E402

KNOBS = ((100.0, 4096), (10.0, 1024), (10.0, 4096), (100.0, 1024))
FADING = (("ALPINE", 20.0), ("STRESS", 25.0))


def knob_cases(seeds, sizes):
    out = []
    for channel, fd in (("attempt", 0.0), ("varying_norm", 1.0), ("varying_norm", 5.0)):
        points = (("AWGN", 30.0),) + FADING if channel == "attempt" else FADING
        for scen, es in points:
            for size in sizes:
                for scan, block in KNOBS:
                    for seed in seeds:
                        c = dict(scenario=scen, esn0_db=es, policy="auto", size=size, seed=seed, scan_ms=scan, block=block)
                        if channel != "attempt":
                            c.update(channel=channel, fd_hz=fd)
                        out.append(c)
    return out


def cap_cases(seeds, sizes):
    out = []
    for fd in (1.0, 2.0, 5.0):
        for scen, es in FADING:
            for size in sizes:
                for cap in (7936, 2048, 512):
                    for seed in seeds:
                        out.append(dict(scenario=scen, esn0_db=es, policy="auto", size=size, seed=seed, channel="varying_norm", fd_hz=fd,
                                        max_burst_bytes=cap))
    return out


def key(c):
    k = loop_table.key(c)
    if c.get("max_burst_bytes"):
        k += f"|cap{c['max_burst_bytes']}"
    return k


def one(c):
    r = loop_table.one(c)
    r["key"] = key(c)
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("grid", choices=("knobs", "caps"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=None)
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--sizes", default=None, help="default: knobs 1000,10000,100000,1000000; caps 100000,1000000")
    ap.add_argument("--max-s", type=float, default=900.0)
    a = ap.parse_args(argv)
    seeds = list(range(1, a.seeds + 1))
    sizes = [int(s) for s in (a.sizes or ("1000,10000,100000,1000000" if a.grid == "knobs" else "100000,1000000")).split(",")]
    cs = (knob_cases if a.grid == "knobs" else cap_cases)(seeds, sizes)
    for c in cs:
        c["max_s"] = a.max_s
    print(f"{a.grid}: {len(cs)} transfers")
    t0 = time.time()
    rows = parallel.pmap(one, cs, jobs=a.jobs)
    os.makedirs(a.out, exist_ok=True)
    head = dict(grid=a.grid, commit=loop_table.git_commit(), date=time.strftime("%Y-%m-%d %H:%M"), seeds=seeds, sizes=sizes, max_s=a.max_s,
                wall_s=round(time.time() - t0, 1), hw=loop_table.DEFAULTS["hw"],
                note="channel seeds: SeedSequence([seed, 0x0088]) per transfer (sim/iqloop/medium.py); both knob variants of a seed see the same realisation")
    with open(os.path.join(a.out, "table.json"), "w") as f:
        json.dump(dict(head=head, rows=rows), f, indent=1, default=str)
        f.write("\n")
    print(f"wrote {a.out}/table.json ({head['wall_s']} s)")


if __name__ == "__main__":
    main()
