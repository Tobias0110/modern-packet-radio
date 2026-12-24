#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 H.4: compare the re-run tables with the old ones (paired median per row over the seeds, then min / median / max per group, rows that went down)
and write analysis/results/h4_rerun_0091/{tables.md,summary_small.json}. The report text is written by hand around these tables.

    python3 analysis/h4_rerun_0091.py [--dir analysis/results/h4_rerun_0091]
"""
import argparse
import json
import os
import statistics as st
from collections import defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD = os.path.join(REPO, "analysis", "results", "harness_fix_0091", "table_hat150", "table.json")
V5 = os.path.join(REPO, "analysis", "results", "v3b_loop_0091", "summary_small.json")


def rowkey(k):
    p = k.split("|")
    return "|".join(p[:5]), p[5]            # (scenario|esn0|policy|size|scan/block, seed)


def load(path):
    d = json.load(open(path))
    g = defaultdict(dict)
    for r in d["rows"]:
        k, seed = rowkey(r["key"])
        g[k][seed] = r["delivered_kbps"]
    return g, d["head"]


def paired(new, old):
    out = {}
    for k in new:
        if k in old:
            s = sorted(set(new[k]) & set(old[k]))
            d = [new[k][x] - old[k][x] for x in s]
            out[k] = dict(old=st.median(old[k][x] for x in s), new=st.median(new[k][x] for x in s), diff=st.median(d), lo=min(d), hi=max(d), n=len(d))
    return out


def group(k):
    scen, es, pol, size, sb = k.split("|")
    return f"{pol}, scan/block {sb}, {'long (100 kB, 1 MB)' if int(size) >= 100000 else 'short (1 B .. 10 kB)'}"


def table(title, res):
    gs = defaultdict(list)
    for k, v in res.items():
        gs[group(k)].append(v["diff"])
    L = [f"## {title}", "", "| group | rows | changed | min | median | max |", "|---|---|---|---|---|---|"]
    for g, v in sorted(gs.items()):
        L.append(f"| {g} | {len(v)} | {sum(abs(x) > 0.005 for x in v)} | {min(v):+.2f} | {st.median(v):+.2f} | {max(v):+.2f} |")
    down = sorted(((k, v) for k, v in res.items() if v["diff"] < -0.005), key=lambda kv: kv[1]["diff"])
    L += ["", f"Rows whose median went down: {len(down)} of {len(res)} (below -0.005 kbit/s)", ""]
    L += [f"- {k.replace('|', ' / ')}: {v['diff']:+.2f} kbit/s ({v['old']:.2f} -> {v['new']:.2f}; seeds {v['lo']:+.1f} .. {v['hi']:+.1f})" for k, v in down] or ["- none"]
    up = sorted(res.items(), key=lambda kv: -kv[1]["diff"])[:5]
    L += ["", "Largest gains: " + "; ".join(f"{k.replace('|', ' / ')} {v['diff']:+.2f} ({v['old']:.1f} -> {v['new']:.1f})" for k, v in up), ""]
    return L, {g: dict(rows=len(v), min=min(v), median=st.median(v), max=max(v)) for g, v in gs.items()}, [(k, v) for k, v in down]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(REPO, "analysis", "results", "h4_rerun_0091"))
    a = ap.parse_args()
    old, _ = load(OLD)
    on, hon = load(os.path.join(a.dir, "table_hat150_v3b", "table.json"))
    off, hoff = load(os.path.join(a.dir, "table_hat150_v3boff", "table.json"))
    L = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
         "# Task 0091 H.4: published table, new minus old (delivered kbit/s, paired median per row over 8 seeds)", "",
         "old = `harness_fix_0091/table_hat150` (old preset, old server, V3b off, decode `pi`); new = updated pi4_hat150, V3b ON, decode `pi_v3b`; "
         "preset only = updated pi4_hat150, V3b OFF, decode `pi` (same server binary as new).", ""]
    summ = {}
    for title, a_, b_ in (("A. total: new (V3b on, pi_v3b) minus old", on, old), ("B. preset + server only: V3b off, pi, minus old", off, old),
                          ("C. V3b effect: new (V3b on, pi_v3b) minus V3b off", on, off)):
        t, g, d = table(title, paired(a_, b_))
        L += t
        summ[title] = dict(groups=g, down=[(k, v["diff"]) for k, v in d])
    L += ["## Published rows (auto, 100/4096)", "", "| scenario | Es/N0 | size B | old | new (V3b on) | diff | preset only |", "|---|---|---|---|---|---|---|"]
    pn, po = paired(on, old), paired(off, old)
    for k in sorted(pn, key=lambda k: (k.split("|")[0], float(k.split("|")[1]), int(k.split("|")[3]))):
        if k.split("|")[2] == "auto" and k.endswith("100/4096"):
            v = pn[k]
            L.append(f"| {k.split('|')[0]} | {k.split('|')[1]} | {k.split('|')[3]} | {v['old']:.2f} | {v['new']:.2f} | {v['diff']:+.2f} | {po[k]['diff']:+.2f} |")
    # V.5 correction
    sm = os.path.join(a.dir, "v3b", "summary_small.json")
    if os.path.exists(sm):
        new5, old5 = json.load(open(sm)), json.load(open(V5))
        L += ["", "## V.5 acceptance rows: V3b ON (pi_v3b) minus OFF (pi), against the V.5 numbers (both pi)", "",
              "| group | rows | min | median | max | V.5 min | V.5 median | V.5 max |", "|---|---|---|---|---|---|---|---|"]
        for g, v in sorted(new5["groups"].items()):
            o = old5["groups"][g]
            L.append(f"| {g} | {v['rows']} | {v['min']:+.2f} | {v['median']:+.2f} | {v['max']:+.2f} | {o['min']:+.2f} | {o['median']:+.2f} | {o['max']:+.2f} |")
        def rows(res):
            return {(r["channel"], r["scenario"], r["esn0_db"], r["size"]): r for r in res["rows"]}
        rn, ro = rows(new5), rows(old5)
        def sel(f):
            return [k for k in rn if f(k)]
        tv1m = sel(lambda k: k[0] != "per attempt" and k[3] == 1000000)
        acc = sel(lambda k: k[0] != "per attempt" and k[3] == 1000000 and (k[1], k[2]) in (("ALPINE", 20.0), ("STRESS", 25.0)))
        L += ["", "| set | rows | median new | range new | median V.5 | range V.5 |", "|---|---|---|---|---|---|"]
        for name, ks in (("time-varying 1 MB, all (ALPINE 20/30, STRESS 25/35)", tv1m), ("time-varying 1 MB, acceptance rows (ALPINE 20, STRESS 25)", acc)):
            dn, do = [rn[k]["diff_median"] for k in ks], [ro[k]["diff_median"] for k in ks]
            L.append(f"| {name} | {len(ks)} | {st.median(dn):+.2f} | {min(dn):+.2f} .. {max(dn):+.2f} | {st.median(do):+.2f} | {min(do):+.2f} .. {max(do):+.2f} |")
        L += ["", "| row (time-varying 1 MB acceptance) | OFF new | ON new | diff new | diff V.5 |", "|---|---|---|---|---|"]
        for k in sorted(acc):
            L.append(f"| {k[0]} {k[1]} {k[2]:g} | {rn[k]['off']:.2f} | {rn[k]['on']:.2f} | {rn[k]['diff_median']:+.2f} | {ro[k]['diff_median']:+.2f} |")
        L += ["", "Rows whose V3b ON-minus-OFF median went down (new run): " + str(len(new5["lower"])) + " of " + str(len(new5["rows"])), ""]
        L += [f"- {r['channel']}, {r['scenario']} {r['esn0_db']:g}, {r['size']} B: {r['diff_median']:+.3f} kbit/s ({r['off']:.2f} -> {r['on']:.2f})" for r in new5["lower"]]
        # ON rows against the V.5 ON rows (decode time effect on ON)
        L += ["", "ON rows, new (decode pi_v3b) minus V.5 (decode pi), paired by row median (the same seeds; OFF rows are the same decode as V.5):", ""]
        dd = [rn[k]["on"] - ro[k]["on"] for k in rn if k in ro]
        L.append(f"- {len(dd)} rows: median {st.median(dd):+.2f}, min {min(dd):+.2f}, max {max(dd):+.2f} kbit/s; rows with a lower ON: {sum(x < -0.005 for x in dd)}")
        dof = [rn[k]["off"] - ro[k]["off"] for k in rn if k in ro]
        L.append(f"- OFF rows, new (updated preset) minus V.5: median {st.median(dof):+.2f}, min {min(dof):+.2f}, max {max(dof):+.2f}")
        summ["v3b"] = dict(groups=new5["groups"], lower=new5["lower"])
    open(os.path.join(a.dir, "tables.md"), "w").write("\n".join(L) + "\n")
    json.dump(summ, open(os.path.join(a.dir, "summary_small.json"), "w"), indent=0)
    print("wrote", os.path.join(a.dir, "tables.md"))


if __name__ == "__main__":
    main()
