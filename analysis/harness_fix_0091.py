#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 H.2: old against new rows of the loop tables after the fix of `IqEnv._find` (H.1), and 1024 against 4096 blocks.

    python3 analysis/harness_fix_0091.py            # reads analysis/results/harness_fix_0091/{table_batch_neon,table_hat150,knobs,scan}/table.json and the
                                                    # old tables (loop_0089_g5, knobs_0089, scan_0090_fix); writes rows.md, summary_small.json there
Metric: goodput (published table, a) or delivered_kbps (knobs, scan: a transfer that hit max_s counts its confirmed bytes), kbit/s. A row = the same case over the
8 seeds; 'diff' = paired median over the seeds of (new - old) with the range; 'changed' = seeds whose value differs by more than 0.005 kbit/s.
"""
import json
import os
import statistics as st
import sys
from collections import defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = os.path.join(REPO, "analysis", "results")
OUT = os.path.join(R, "harness_fix_0091")
EPS = 0.005


def load(*p):
    d = json.load(open(os.path.join(R, *p, "table.json")))
    return d["head"], {r["key"]: r for r in d["rows"]}


def chan(c):
    return "per attempt" if c.get("channel", "attempt") == "attempt" else f"{c['channel']} {c['fd_hz']:g} Hz"


def rid(c, with_variant=True):
    """Row identity without the seed."""
    return (chan(c), c["scenario"], c["esn0_db"], c["policy"], c["size"], c.get("scan_ms", 100.0), c.get("block", 4096), c.get("variant", "") if with_variant else "")


def rname(i):
    ch, sc, es, pol, size, scan, blk, var = i
    return f"{ch} | {sc} {es:g} | {pol} | {size} | {var or f'{scan:g}/{blk}'}"


def by_row(rows, metric, with_variant=True):
    g = defaultdict(dict)
    for r in rows.values():
        c = r["case"]
        g[rid(c, with_variant)][c["seed"]] = r
    return g


def kind(i):
    ch, _, _, pol, size, scan, blk, var = i
    tag = f", {var}" if var else (f", {scan:g}/{blk}" if (scan, blk) != (100.0, 4096) else "")
    return f"{'per attempt' if ch == 'per attempt' else 'time-varying'}, {pol}{tag}, {'short (<= 10 kB)' if size <= 10000 else 'long (100 kB, 1 MB)'}"


def compare(old, new, metric):
    """Per row: old / new median, paired diff median / range, changed seeds, mean retries."""
    go, gn = by_row(old, metric), by_row(new, metric)
    out = []
    for i in sorted(gn, key=str):
        if i not in go:
            continue
        s = sorted(set(go[i]) & set(gn[i]))
        d = [gn[i][k][metric] - go[i][k][metric] for k in s]
        out.append(dict(id=i, name=rname(i), kind=kind(i), n=len(s), old=st.median(go[i][k][metric] for k in s), new=st.median(gn[i][k][metric] for k in s),
                        diff=st.median(d), dmin=min(d), dmax=max(d), changed=sum(abs(x) > EPS for x in d), neg=sum(x < -EPS for x in d),
                        ret_old=st.fmean(go[i][k]["retries"] for k in s), ret_new=st.fmean(gn[i][k]["retries"] for k in s)))
    return out


def groups(rows):
    g = defaultdict(list)
    for r in rows:
        g[r["kind"]].append(r)
    return {k: dict(rows=len(v), changed_rows=sum(x["changed"] > 0 for x in v), min=min(x["diff"] for x in v), median=st.median(x["diff"] for x in v),
                    max=max(x["diff"] for x in v), down=sum(x["diff"] < -EPS for x in v)) for k, v in sorted(g.items())}


def row_md(rows, only_changed=True):
    L = ["| row | old | new | diff (range) | seeds changed / down | retries old -> new |", "|---|---|---|---|---|---|"]
    for r in rows:
        if only_changed and r["changed"] == 0:
            continue
        L.append(f"| {r['name']} | {r['old']:.2f} | {r['new']:.2f} | {r['diff']:+.2f} ({r['dmin']:+.1f} .. {r['dmax']:+.1f}) | {r['changed']} / {r['neg']} of {r['n']} | "
                 f"{r['ret_old']:.1f} -> {r['ret_new']:.1f} |")
    return L


def group_md(g):
    L = ["| group | rows | rows changed | rows down | min | median | max |", "|---|---|---|---|---|---|---|"]
    for k, v in g.items():
        L.append(f"| {k} | {v['rows']} | {v['changed_rows']} | {v['down']} | {v['min']:+.2f} | {v['median']:+.2f} | {v['max']:+.2f} |")
    return L


def blocks(rows, metric, labels, vfun):
    """1024 against 4096 in one table: rows that carry the variants in `labels` (vfun(case) -> label); per row the median of each and the paired diffs."""
    g = defaultdict(lambda: defaultdict(dict))
    for r in rows.values():
        c = r["case"]
        v = vfun(c)
        if v in labels:
            g[rid(c, False)[:5]][v][c["seed"]] = r
    out = []
    for i in sorted(g, key=str):
        v = g[i]
        if not all(l in v for l in labels):
            continue
        s = sorted(set.intersection(*[set(v[l]) for l in labels]))
        row = dict(id=i, name=f"{i[0]} | {i[1]} {i[2]:g} | {i[3]} | {i[4]}", kind=kind(i + (100.0, 4096, "")), med={l: st.median(v[l][k][metric] for k in s) for l in labels})
        for a, b in ((labels[0], labels[1]), (labels[0], labels[2]), (labels[1], labels[2])) if len(labels) > 2 else ((labels[0], labels[1]),):
            d = [v[a][k][metric] - v[b][k][metric] for k in s]
            row[f"{a} - {b}"] = dict(median=st.median(d), min=min(d), max=max(d), neg=sum(x < -EPS for x in d))
        out.append(row)
    return out


def blocks_md(rows, labels):
    pairs = [k for k in rows[0] if " - " in k]
    L = ["| row | " + " | ".join(labels) + " | " + " | ".join(pairs) + " |", "|---|" + "---|" * (len(labels) + len(pairs))]
    for r in rows:
        L.append(f"| {r['name']} | " + " | ".join(f"{r['med'][l]:.2f}" for l in labels) + " | " +
                 " | ".join(f"{r[p]['median']:+.2f} ({r[p]['min']:+.1f} .. {r[p]['max']:+.1f})" for p in pairs) + " |")
    return L


def block_groups(rows, pair):
    g = defaultdict(list)
    for r in rows:
        g[r["kind"]].append(r[pair]["median"])
    return {k: dict(rows=len(v), down=sum(x < -EPS for x in v), min=min(v), median=st.median(v), max=max(v)) for k, v in sorted(g.items())}


def bgroup_md(g, pair):
    L = [f"`{pair}` per row (paired median over seeds); min / median / max over the rows of the group", "", "| group | rows | rows down | min | median | max |", "|---|---|---|---|---|---|"]
    for k, v in g.items():
        L.append(f"| {k} | {v['rows']} | {v['down']} | {v['min']:+.2f} | {v['median']:+.2f} | {v['max']:+.2f} |")
    return L


def main():
    summ, md = {}, []
    # a: the published table
    _, g5 = load("loop_0089_g5")
    for name in ("table_batch_neon", "table_hat150"):
        _, new = load("harness_fix_0091", name)
        cmpr = compare(g5, new, "goodput")
        summ[f"a_{name}"] = dict(groups=groups(cmpr), rows=[{k: v for k, v in r.items() if k != "id"} for r in cmpr])
        md += [f"## a: published table, `{name}` against loop_0089_g5 (goodput, kbit/s; {len(cmpr)} rows, changed rows only)", "", *group_md(groups(cmpr)), "", *row_md(cmpr), ""]
        if name == "table_hat150":     # the hat150 profile against the batch_neon re-run: the profile difference alone
            _, bn = load("harness_fix_0091", "table_batch_neon")
            pc = compare(bn, new, "goodput")
            summ["a_profile_only"] = dict(groups=groups(pc), rows=[{k: v for k, v in r.items() if k != "id"} for r in pc])
            md += [f"## a: the profile difference alone, `pi4_hat150` against `pi4_batch_neon` (both with the fixed harness, goodput kbit/s)", "", *group_md(groups(pc)), "",
                   *row_md(pc), ""]
            lab = ("10.0/1024", "100.0/4096")
            br = blocks(new, "goodput", ("10/1024", "100/4096"), lambda c: f"{c.get('scan_ms', 100.0):g}/{c.get('block', 4096)}")
            br = [r for r in br if r["id"][3] == "auto"]
            if br:
                summ["a_table2"] = br
                md += ["## a: Table 2 of the published run (old receiver server): scan 10 / 1024 against 100 / 4096, auto rows (goodput kbit/s)", "",
                       *bgroup_md(block_groups(br, "10/1024 - 100/4096"), "10/1024 - 100/4096"), "", *blocks_md(br, ("10/1024", "100/4096")), ""]
    # b: knobs
    _, ko = load("knobs_0089")
    _, kn = load("harness_fix_0091", "knobs")
    cmpr = compare(ko, kn, "delivered_kbps")
    summ["b_knobs"] = dict(groups=groups(cmpr), rows=[{k: v for k, v in r.items() if k != "id"} for r in cmpr])
    md += [f"## b: B.3 knob factorial (old server, delivered kbit/s; {len(cmpr)} rows, changed rows only)", "", *group_md(groups(cmpr)), "", *row_md(cmpr), ""]
    labs = ("10/1024", "10/4096", "100/4096")
    br = blocks(kn, "delivered_kbps", labs, lambda c: f"{c['scan_ms']:g}/{c['block']}")
    summ["b_blocks"] = {p: block_groups(br, p) for p in [k for k in br[0] if " - " in k]}
    md += ["## b: knobs after the fix, 1024 against 4096 blocks (delivered kbit/s)", ""]
    for p in summ["b_blocks"]:
        md += [*bgroup_md(block_groups(br, p), p), ""]
    md += [*blocks_md(br, labs), ""]
    # c: R1 scan rows
    _, so = load("scan_0090_fix")
    _, sn = load("harness_fix_0091", "scan")
    cmpr = compare(so, sn, "delivered_kbps")
    summ["c_scan"] = dict(groups=groups(cmpr), rows=[{k: v for k, v in r.items() if k != "id"} for r in cmpr])
    md += [f"## c: R1 scan rows, per variant, scan_0090_fix against the re-run (delivered kbit/s; {len(cmpr)} rows, changed rows only)", "", *group_md(groups(cmpr)), "", *row_md(cmpr), ""]
    labs = ("new 10/1024", "new 10/4096", "new 100/4096")
    br = blocks(sn, "delivered_kbps", labs, lambda c: c.get("variant"))
    summ["c_blocks"] = {p: block_groups(br, p) for p in [k for k in br[0] if " - " in k]}
    md += ["## c: R1 rows after the fix, 1024 against 4096 blocks (delivered kbit/s; `new 100/4096` = new server at scan 100 ms)", ""]
    for p in summ["c_blocks"]:
        md += [*bgroup_md(block_groups(br, p), p), ""]
    md += [*blocks_md(br, labs), ""]
    os.makedirs(OUT, exist_ok=True)
    open(os.path.join(OUT, "rows.md"), "w").write("\n".join(md) + "\n")
    json.dump(summ, open(os.path.join(OUT, "summary_small.json"), "w"), indent=0)
    for k, v in summ.items():
        if isinstance(v, dict) and "groups" in v:
            print(k, json.dumps(v["groups"], indent=0)[:1500])
        elif isinstance(v, dict):
            print(k, json.dumps(v)[:1500])
    print("wrote", OUT)


if __name__ == "__main__":
    main()
