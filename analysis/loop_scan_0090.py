#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 R1: the loop rows of the published table with the new receiver defaults (scan 10 ms, 4096-sample blocks, no hand-over margin) against the old.

Variants (the same seeds, channel realisations and chip; policy auto; the chip delay of group 5: RX 0.031 ms, TX 0):
  old 100/4096   the tree before R1 (modem_server with HAND_OVER_MARGIN, scan 100 ms)       OLD_SERVER=/abs/path/modem_server
  new 100/4096   the tree after R1 with the old scan period (the margin removal alone)       NEW_SERVER=/abs/path/modem_server
  new 10/4096    the tree after R1 at its new defaults (scan 10 ms, 4096-sample blocks)
Rows: the per-attempt auto rows of the published table (AWGN 15 / 30, ALPINE 20 / 30, STRESS 25 / 35 x 1 B .. 1 MB) and the time-varying rows of
analysis/results/knobs_0089 (varying_norm 1 and 5 Hz, ALPINE 20 / STRESS 25, 1 kB .. 1 MB), 8 seeds. The loop harness is the current one, unchanged.

    OLD_SERVER=... NEW_SERVER=... python3 analysis/loop_scan_0090.py run --out analysis/results/scan_0090 --jobs 54       # sim-box
    python3 analysis/loop_scan_0090.py summary --out analysis/results/scan_0090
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

VARIANTS = (("old 100/4096", "OLD_SERVER", 100.0, 4096), ("new 100/4096", "NEW_SERVER", 100.0, 4096), ("new 10/4096", "NEW_SERVER", 10.0, 4096))
VARIANT_1024 = ("new 10/1024", "NEW_SERVER", 10.0, 1024)     # task 0091 H.2 (--with-1024)
CHIP = dict(rx_filter_delay_s=0.031e-3, tx_filter_delay_s=0.0)
PARTS = ("scan_wait", "decode_wait", "ack_detect", "retry_burst", "timeout", "payload")
HDR = "<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->"


def make_cases(seeds, max_s, with_1024=False):
    base = []
    for scen, es in loop_table.POINTS:
        for size in (1, 1000, 10000, 100000, 1000000):
            base.append(dict(scenario=scen, esn0_db=es, policy="auto", size=size))
    for fd in (1.0, 5.0):
        for scen, es in (("ALPINE", 20.0), ("STRESS", 25.0)):
            for size in (1000, 10000, 100000, 1000000):
                base.append(dict(scenario=scen, esn0_db=es, policy="auto", size=size, channel="varying_norm", fd_hz=fd))
    out = []
    for b in base:
        for seed in seeds:
            for label, env, scan, block in VARIANTS + ((VARIANT_1024,) if with_1024 else ()):
                out.append(dict(b, seed=seed, scan_ms=scan, block=block, chip=dict(CHIP), max_s=max_s, binary=os.environ[env], variant=label))
    return out


def one(c):
    r = loop_table.one(c)
    r["key"] = loop_table.key(c) + "|" + c["variant"]
    r["case"] = {k: v for k, v in c.items() if k != "binary"}
    return r


def chan(c):
    return "per attempt" if c.get("channel", "attempt") == "attempt" else f"{c['channel']} {c['fd_hz']:g} Hz"


def summarise(rows):
    g = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        c = r["case"]
        g[(chan(c), c["scenario"], c["esn0_db"], c["size"])][c["variant"]][c["seed"]] = r
    out = []
    for k, v in g.items():
        o = v["old 100/4096"]
        row = dict(channel=k[0], scenario=k[1], esn0_db=k[2], size=k[3], variants={})
        for label, _, _, _ in VARIANTS + (VARIANT_1024,):
            rs = v.get(label, {})
            if not rs:
                continue
            d = [rs[s]["delivered_kbps"] - o[s]["delivered_kbps"] for s in rs if s in o]
            ok = [r for r in rs.values() if r["decomp"]]
            row["variants"][label] = dict(
                n=len(rs), median=st.median(r["delivered_kbps"] for r in rs.values()), diff_median=st.median(d), diff_min=min(d), diff_max=max(d),
                negative=sum(x < -1e-9 for x in d), capped=sum(not r["ok"] for r in rs.values()), seconds=st.median(r["seconds"] for r in rs.values()),
                parts={p: st.fmean(r["decomp"]["parts"][p] for r in ok) for p in PARTS} if ok else None,
                same_ok=sum(rs[s]["ok"] == o[s]["ok"] for s in rs if s in o))
        out.append(row)
    order = ["per attempt", "varying_norm 1 Hz", "varying_norm 5 Hz"]
    return sorted(out, key=lambda r: (order.index(r["channel"]), r["scenario"], r["esn0_db"], r["size"]))


def md(res, head):
    f2 = lambda x: "-" if x is None else f"{x:.2f}"      # noqa: E731
    L = [HDR, "# Task 0090 R1: the loop rows with scan 10 ms / 4096 and no hand-over margin", "",
         f"Made by `analysis/loop_scan_0090.py` (sim-box, {head['date']}, {head['wall_s']} s, {head['n']} transfers, seeds {head['seeds']}, policy auto, max_s "
         f"{head['max_s']:g} s, chip RX delay 0.031 ms / TX 0 (group 5), `hw` {head['hw']}; commit {head['commit']}). Harness unchanged: the 10 / 4096 rows still carry the "
         "`IqEnv._find` attribution artefact of `analysis/results/late_ack_0090/report.md` (about 0.6 s per MB in AWGN). Delivered rate in kbit/s, median of 8 seeds; "
         "'diff' = paired median against `old 100/4096`, in brackets the range over the seeds, 'neg' = seeds below it, 'capped' = transfers that hit max_s.", "",
         "| channel | point | size B | old 100/4096 | new 100/4096 diff | new 10/4096 | diff (range) | neg | capped (old / new100 / new10) | transfer s old -> new10 |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        v = r["variants"]
        o, m, n = v["old 100/4096"], v["new 100/4096"], v["new 10/4096"]
        L.append(f"| {r['channel']} | {r['scenario']} {r['esn0_db']:g} | {r['size']} | {o['median']:.2f} | {m['diff_median']:+.2f} | {n['median']:.2f} | "
                 f"{n['diff_median']:+.2f} ({n['diff_min']:+.1f} .. {n['diff_max']:+.1f}) | {n['negative']} | {o['capped']} / {m['capped']} / {n['capped']} | "
                 f"{o['seconds']:.1f} -> {n['seconds']:.1f} |")
    L += ["", "## Time per transfer (s, mean over the transfers that arrived)", "",
          "| channel | point | size B | variant | " + " | ".join(PARTS) + " |", "|---|---|---|---|" + "---|" * len(PARTS)]
    for r in res:
        for label in ("old 100/4096", "new 10/4096"):
            p = r["variants"][label]["parts"] or {}
            L.append(f"| {r['channel']} | {r['scenario']} {r['esn0_db']:g} | {r['size']} | {label} | " + " | ".join(f2(p.get(x)) for x in PARTS) + " |")
    L += ["", "## Groups (paired median per row, then min / median / max over the rows of the group)", ""]
    groups = defaultdict(list)
    for r in res:
        att = r["channel"] == "per attempt"
        grp = f"{'per attempt' if att else 'time-varying'}, {'short (1 B .. 10 kB)' if r['size'] <= 10000 else 'long (100 kB, 1 MB)'}"
        groups[grp].append(r)
    L += ["| group | rows | new 10/4096: min | median | max | new 100/4096 (margin alone): min | median | max |", "|---|---|---|---|---|---|---|---|"]
    for grp in sorted(groups):
        a = [r["variants"]["new 10/4096"]["diff_median"] for r in groups[grp]]
        b = [r["variants"]["new 100/4096"]["diff_median"] for r in groups[grp]]
        L.append(f"| {grp} | {len(a)} | {min(a):+.2f} | {st.median(a):+.2f} | {max(a):+.2f} | {min(b):+.2f} | {st.median(b):+.2f} | {max(b):+.2f} |")
    return L


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=("run", "summary"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=None)
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--max-s", type=float, default=900.0)
    ap.add_argument("--with-1024", action="store_true", help="task 0091 H.2: also the variant 'new 10/1024' (the new server, scan 10 ms, 1024-sample blocks)")
    a = ap.parse_args(argv)
    tj = os.path.join(a.out, "table.json")
    if a.what == "run":
        seeds = list(range(1, a.seeds + 1))
        cs = make_cases(seeds, a.max_s, a.with_1024)
        print(f"{len(cs)} transfers")
        t0 = time.time()
        rows = parallel.pmap(one, cs, jobs=a.jobs)
        os.makedirs(a.out, exist_ok=True)
        head = dict(commit=loop_table.git_commit(), date=time.strftime("%Y-%m-%d %H:%M"), seeds=seeds, max_s=a.max_s, n=len(cs), wall_s=round(time.time() - t0, 1),
                    hw=loop_table.DEFAULTS["hw"], chip=CHIP)
        with open(tj, "w") as f:
            json.dump(dict(head=head, rows=rows), f, indent=1, default=str)
            f.write("\n")
        print(f"wrote {tj} ({head['wall_s']} s)")
    else:
        d = json.load(open(tj))
        res = summarise(d["rows"])
        with open(os.path.join(a.out, "summary.md"), "w") as f:
            f.write("\n".join(md(res, d["head"])) + "\n")
        with open(os.path.join(a.out, "summary_small.json"), "w") as f:
            json.dump(res, f, indent=0)
            f.write("\n")
        print(f"wrote {a.out}/summary.md")


if __name__ == "__main__":
    main()
