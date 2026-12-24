#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""The published goodput table and its time decomposition (task 0088 B.1 / B.2), from a loop run of tools/loop_table.py:

    python3 tools/loop_table.py --seeds 8 --sizes 1,1000,10000,100000,1000000 --no-scan-table --jobs 54 --out analysis/results/loop_0088   (sim-box)
    python3 analysis/loop_published_0088.py [--table analysis/results/loop_0088/table.json] [--out analysis/results/accounting_fix_0088]

Writes published.md / published.json (one row per scenario, Es/N0, policy, size: median goodput over the seeds, the 2.5-97.5 % range of the seeds
(linear interpolation between order statistics; with 8 seeds close to min-max), the mean with its 95 % confidence interval (Student t), the
exchange model's value of the same case, the number of transfers that arrived) and decomposition.md / .json / decomposition.png (the time budget
of analysis/loop_decomp_0088.py: each part's share of the transfer time, mean over the seeds; the shares add up to 1, the residual against the
measured transfer time is reported). Nothing here runs a transfer.
"""
import argparse
import json
import math
import statistics as st
from collections import defaultdict
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
TABLE = REPO / "analysis" / "results" / "loop_0088" / "table.json"
OUT = REPO / "analysis" / "results" / "accounting_fix_0088"
T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228, 15: 2.131, 20: 2.086, 30: 2.042}
GROUPS = (("burst: preamble + header", ("preamble", "header")), ("burst: training + payload + tails", ("training", "payload", "tails")),
          ("TA", ("ta",)), ("ACK burst", ("ack",)), ("scan wait", ("scan_wait",)), ("decode wait", ("decode_wait",)),
          ("ACK slot other", ("ack_other",)), ("sender's ACK detection", ("ack_detect",)), ("retries (bursts)", ("retry_burst",)),
          ("time-outs (waits)", ("timeout",)), ("probes", ("probe",)), ("idle / start delay", ("idle",)))


def _t(df):
    return T975.get(df) or T975[min((k for k in T975 if k >= df), default=30)]


def _row_key(c):
    return (c["scenario"], c["esn0_db"], c["policy"] if c["policy"] == "auto" else f"fixed {c.get('mode')}/{c.get('rate', 0)}", c["size"])


def summarise(rows):
    g = defaultdict(list)
    for r in rows:
        c = r["case"]
        if c.get("scan_ms", 100.0) != 100.0 or c.get("channel", "attempt") != "attempt":
            continue
        g[_row_key(c)].append(r)
    out = []
    for k in sorted(g, key=lambda k: (k[0], k[1], k[2], k[3])):
        rs = g[k]
        gp = [r["goodput"] for r in rs]
        n = len(gp)
        mean = st.fmean(gp)
        sd = st.stdev(gp) if n > 1 else 0.0
        half = _t(n - 1) * sd / math.sqrt(n) if n > 1 else float("nan")
        parts = defaultdict(float)
        nd = 0
        resid = []
        for r in rs:
            d = r.get("decomp")
            if not d:
                continue
            nd += 1
            tot = sum(d["parts"].values())
            for p, v in d["parts"].items():
                parts[p] += v / tot / 1.0
            resid.append(d["residual_s"])
        shares = {p: v / nd for p, v in parts.items()} if nd else {}
        out.append(dict(scenario=k[0], esn0_db=k[1], policy=k[2], size=k[3], n=n, arrived=sum(1 for r in rs if r["ok"]),
                        median=st.median(gp), p2_5=float(np.percentile(gp, 2.5)), p97_5=float(np.percentile(gp, 97.5)), mean=mean,
                        ci95=(mean - half, mean + half), model=st.median([r["model_goodput"] for r in rs]),
                        seconds_median=st.median([r["seconds"] for r in rs]), timeouts_mean=st.fmean([r["timeouts"] for r in rs]),
                        retries_mean=st.fmean([r["retries"] for r in rs]), shares=shares, residual_max_s=max((abs(x) for x in resid), default=None)))
    return out


def grouped(shares):
    return {name: sum(shares.get(p, 0.0) for p in ps) for name, ps in GROUPS}


def f1(x):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "-"
    return f"{x:.3f}" if abs(x) < 0.1 and x != 0 else f"{x:.1f}"


STALE_DELAY = "(H3-era assumption of tnc/hwprofile.py, until HAT group 5 measures it)"
MEASURED_DELAY = "(measured on the HAT in group 5 as the total TX stream -> RX stream delay, put on the RX side; the label in loop_table.py is stale)"


def published_md(head, rows, title="Published goodput: the two-modem IQ loop (task 0088 B.1)", note=None):
    out = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
           f"# {title}", "", *([note, ""] if note else []),
           f"Source: `{head.get('source')}` (tools/loop_table.py, commit {head.get('commit')}, {head.get('date')}, seeds {head.get('seeds')}); "
           "made by `analysis/loop_published_0088.py`. **Measured end-to-end goodput** of a file transfer (apps/filexfer over the unchanged link "
           "layer, two C++ modems, the present receiver: scan 100 ms, 4096-sample blocks, no default changed). "
           "Assumptions of every number: " + "; ".join(head.get("assumptions", [])) + ".", "",
           "Columns: median over the seeds (kbit/s), the 2.5-97.5 % range of the seeds, the mean with its 95 % confidence interval (t), the "
           "exchange model of the same case (link layer on PER tables, AWGN, no fading: an upper bound for an ideal receiver; with the one "
           "exchange definition of task 0088), arrived / transfers, mean time-outs and retries per transfer.", "",
           "| scenario | Es/N0 dB | policy | size B | median | 2.5-97.5 % | mean [95 % CI] | model | transfer s (median) | arrived | time-outs | retries |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['scenario']} | {r['esn0_db']:g} | {r['policy']} | {r['size']} | **{f1(r['median'])}** | {f1(r['p2_5'])} .. {f1(r['p97_5'])} | "
                   f"{f1(r['mean'])} [{f1(r['ci95'][0])}, {f1(r['ci95'][1])}] | {f1(r['model'])} | {r['seconds_median']:.2f} | {r['arrived']} / {r['n']} | "
                   f"{r['timeouts_mean']:.1f} | {r['retries_mean']:.1f} |")
    return out


def delta_md(new_rows, prev_rows, prev_name):
    """Per row: medians now and before and the paired median of the per-seed differences (same seeds, same channel draws), in kbit/s."""
    def sel(rows):
        return {_row_key(r["case"]) + (r["case"]["seed"],): r["goodput"] for r in rows
                if r["case"].get("scan_ms", 100.0) == 100.0 and r["case"].get("channel", "attempt") == "attempt"}
    now, old = sel(new_rows), sel(prev_rows)
    keys = sorted({k[:4] for k in now if k in old}, key=lambda k: (k[0], k[1], k[2], k[3]))
    out = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
           f"# Change per row against {prev_name} (kbit/s)", "",
           "Median over the seeds before and now, the paired median of the per-seed differences (new minus old; same seeds and channel draws) and the "
           "number of seeds with a lower value.", "",
           "| scenario | Es/N0 dB | policy | size B | before | now | paired diff | seeds lower |", "|---|---|---|---|---|---|---|---|"]
    paired = {"auto": [], "fixed": []}
    for k in keys:
        seeds = sorted(x[4] for x in now if x[:4] == k and x in old)
        dif = [now[k + (sd,)] - old[k + (sd,)] for sd in seeds]
        pd = st.median(dif)
        paired["auto" if k[2] == "auto" else "fixed"].append(pd)
        out.append(f"| {k[0]} | {k[1]:g} | {k[2]} | {k[3]} | {st.median([old[k + (sd,)] for sd in seeds]):.2f} | "
                   f"{st.median([now[k + (sd,)] for sd in seeds]):.2f} | {pd:+.2f} | {sum(1 for x in dif if x < 0)} / {len(dif)} |")
    for pol, v in paired.items():
        if v:
            out += ["", f"{pol} rows: median of the paired differences {st.median(v):+.2f} kbit/s, range {min(v):+.2f} .. {max(v):+.2f} ({len(v)} rows)."]
    return out


def decomposition_md(rows):
    names = [n for n, _ in GROUPS]
    out = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
           "# Where the time of a transfer goes (task 0088 B.2)", "",
           "Shares (%) of the measured transfer time, mean over the seeds, from `analysis/loop_decomp_0088.py` (the one exchange definition: exact "
           "burst + TA + ACK; the excess of the ACK slot over TA/2 split into the receiver's scan wait, its decode time and the rest; the sender's "
           "own ACK detection; time-out waits; repeated bursts; probes; idle = start delays and the engine's pauses). The parts add up to the "
           "measured time; max residual per row in the last column. No verdict on a change (the owner's, next update).", "",
           "| scenario | Es/N0 | policy | size B | " + " | ".join(names) + " | residual s |", "|" + "---|" * (len(names) + 5)]
    for r in rows:
        gsh = grouped(r["shares"])
        out.append(f"| {r['scenario']} | {r['esn0_db']:g} | {r['policy']} | {r['size']} | " + " | ".join(f"{100 * gsh[n]:.1f}" for n in names) +
                   f" | {r['residual_max_s']:.1e} |" if r["residual_max_s"] is not None else " | - |")
    return out


def figure(rows, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    sel = [r for r in rows if r["policy"] == "auto"]
    if not sel:
        return
    names = [n for n, _ in GROUPS]
    labels = [f"{r['scenario']} {r['esn0_db']:g} dB, {r['size']} B" for r in sel]
    fig, ax = plt.subplots(figsize=(11, max(4, 0.32 * len(sel) + 1.5)))
    left = np.zeros(len(sel))
    cmap = plt.get_cmap("tab20")
    for i, n in enumerate(names):
        v = np.array([100 * grouped(r["shares"])[n] for r in sel])
        ax.barh(labels, v, left=left, color=cmap(i), label=n)
        left += v
    ax.set_xlabel("share of the transfer time (%)")
    ax.set_title("Time budget per transfer, policy auto (task 0088 B.2)")
    ax.invert_yaxis()
    ax.legend(fontsize=7, loc="lower right", ncol=2)
    fig.tight_layout()
    fig.savefig(path, dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--table", default=str(TABLE))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--title", default=None, help="heading of published.md (task 0090 P: names the profile and the measured delay)")
    ap.add_argument("--note", default=None, help="a paragraph under the heading of published.md")
    ap.add_argument("--prev-table", default=None, help="a previous table.json: also write delta.md (per-row change in kbit/s)")
    ap.add_argument("--commit", default=None, help="the code commit of the run (the sim-box copy has no .git)")
    a = ap.parse_args(argv)
    d = json.load(open(a.table))
    head = dict(d.get("head", {}))
    if a.commit:
        head["commit"] = a.commit
    head = dict(head, source=str(Path(a.table).relative_to(REPO)) if Path(a.table).is_absolute() else a.table)
    head["assumptions"] = [f"hardware profile {head.get('hw')} on both stations", *[c.replace(STALE_DELAY, MEASURED_DELAY) for c in head.get("chip", [])],
                           "no third station, one exchange at a time", "channel per attempt (sim/cmp.py; ALPINE / STRESS) or AWGN; static during a burst: optimistic for fading paths (task 0088 B.3: with a channel that evolves at 1-5 Hz the fading rows fall to 5.6-14.8 kbit/s at 1 MB)",
                           "sender time-out in stream time", "decode time: Pi NEON model"]
    rows = summarise(d["rows"])
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    kw = {k: v for k, v in (("title", a.title), ("note", a.note)) if v}
    (out / "published.md").write_text("\n".join(published_md(head, rows, **kw)) + "\n")
    if a.prev_table:
        pt = json.load(open(a.prev_table))
        (out / "delta.md").write_text("\n".join(delta_md(d["rows"], pt["rows"], str(Path(a.prev_table).relative_to(REPO)) if Path(a.prev_table).is_absolute() else a.prev_table)) + "\n")
    (out / "decomposition.md").write_text("\n".join(decomposition_md(rows)) + "\n")
    with open(out / "published.json", "w") as f:
        json.dump(dict(head=head, rows=rows), f, indent=1, default=str)
        f.write("\n")
    figure(rows, out / "decomposition.png")
    print(f"wrote {out}/published.md, decomposition.md, published.json, decomposition.png ({len(rows)} rows)")


if __name__ == "__main__":
    main()
