# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Items 4/5: tables and plots from items45_sfo_bursts.json, items45_evm*.json."""
import json, sys
from pathlib import Path
import numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
D = Path(__file__).parent
S = json.load(open(D / "items45_remote/items45_sfo_bursts.json")); rows = S["rows"]
LONG = {"20261101T141021Z": 2048, "20261101T141431Z": 4096, "20261101T141826Z": 7936, "20261101T142143Z": 4096}
out = []
def st(v):
    v = np.asarray(v, float)
    if not len(v): return "-"
    return f"{len(v)} | {np.median(v):+.1f} | {np.percentile(v,5):+.1f} | {np.percentile(v,95):+.1f} | {v.min():+.1f} | {v.max():+.1f} | {1.4826*np.median(np.abs(v-np.median(v))):.1f}"
recs = sorted({r["rec"] for r in rows})
R = lambda r: np.array([[x[k] for k in ("t_s","n_sym","n_pil","sfo_full","sfo_prop","ok_full","ok_prop")] for x in rows if x["rec"] == r[0] and r[1](x)], float).reshape(-1, 7)
out.append("per run, sfo_ppm of the full grid; n | median | p5 | p95 | min | max | MAD-sigma. 'long' = >= 1000 symbols, 'short' = < 1000 with >= 30 pilots, payload-OK only")
tab = {}
for r in recs:
    long_ = [x for x in rows if x["rec"] == r and x["n_sym"] >= 1000 and x["n_pil"] >= 30 and x["ok_full"]]
    short = [x for x in rows if x["rec"] == r and x["n_sym"] < 1000 and x["n_pil"] >= 30 and x["ok_full"]]
    out.append(f"| {r[-7:-1]} | long {st([x['sfo_full'] for x in long_])} | short {st([x['sfo_full'] for x in short])} |")
    tab[r] = (long_, short)
# 7.08k bursts
out.append("\n7.08k ladder bursts (payload OK, >= 30 pilots) per run: " )
for r in recs:
    s7 = [x for x in rows if x["rec"] == r and x["rate"] == "7.08k" and x["n_pil"] >= 30 and x["ok_full"]]
    s28 = [x for x in rows if x["rec"] == r and x["rate"] == "28.3k" and x["n_pil"] >= 30 and x["ok_full"]]
    s14 = [x for x in rows if x["rec"] == r and x["rate"] == "14.15k" and x["n_pil"] >= 30 and x["ok_full"]]
    out.append(f"| {r[-7:-1]} | 7.08k {st([x['sfo_full'] for x in s7])} | 14.15k {st([x['sfo_full'] for x in s14])} | 28.3k {st([x['sfo_full'] for x in s28])} |")
# drift: linear fit sfo vs t for long OK bursts, per run; first/last quarter medians
out.append("\ndrift (long OK bursts or, for ladder runs, all 'long' >=1000-symbol OK bursts): slope ppm per minute, first-quarter vs last-quarter median")
for r in recs:
    l = tab[r][0]
    if len(l) < 20: out.append(f"| {r[-7:-1]} | too few ({len(l)})"); continue
    t = np.array([x["t_s"] for x in l]); v = np.array([x["sfo_full"] for x in l])
    sl = np.polyfit(t, v, 1)[0] * 60
    q = np.percentile(t, [25, 75]); a = v[t <= q[0]]; b = v[t >= q[1]]
    out.append(f"| {r[-7:-1]} | n {len(l)} | slope {sl:+.2f} ppm/min | Q1 {np.median(a):+.1f} | Q4 {np.median(b):+.1f} | t range {t.min():.0f}-{t.max():.0f} s")
# grid comparison
tot = dict(n=len(rows), okf=sum(x["ok_full"] for x in rows), okp=sum(x["ok_prop"] for x in rows), onlyf=sum(1 for x in rows if x["ok_full"] and not x["ok_prop"]), onlyp=sum(1 for x in rows if x["ok_prop"] and not x["ok_full"]))
out.append(f"\ngrid comparison all payload bursts (10 recordings): {tot}")
byset = {}
for name, f in (("ladder", lambda r: r[-7:-1] < "141000"), ("long", lambda r: r[-7:-1] >= "141000")):
    rr = [x for x in rows if f(x["rec"])]
    byset[name] = dict(n=len(rr), okf=sum(x["ok_full"] for x in rr), okp=sum(x["ok_prop"] for x in rr), onlyf=sum(1 for x in rr if x["ok_full"] and not x["ok_prop"]), onlyp=sum(1 for x in rr if x["ok_prop"] and not x["ok_full"]))
    out.append(f"{name}: {byset[name]}")
c = S["cpu"]; out.append(f"CPU: {json.dumps(c)}; payload ratio {c['proposal']['payload_s']/c['full']['payload_s']:.2f}, trains ratio {c['proposal']['trains']/c['full']['trains']:.2f}, window ratio {c['proposal']['window_s']/c['full']['window_s']:.2f}; wall {S['wall_s']:.0f} s jobs {S['jobs']} windows {S['windows']}")
# sfo full vs prop on long
l = [x for x in rows if x["n_sym"] >= 1000 and x["ok_full"] and x["ok_prop"]]
d = np.abs(np.array([x["sfo_prop"] - x["sfo_full"] for x in l])); out.append(f"|sfo_prop - sfo_full| on long OK bursts: n {len(d)}, median {np.median(d):.2f}, p95 {np.percentile(d,95):.2f}, max {d.max():.1f}")
# all long ok sfo pooled long bursts of the 4 long-burst runs
for r in LONG:
    pass
# evm
ev = {}
for f in ("items45_evm.json", "items45_evm_4096.json"):
    ev.update(json.load(open(D / f)))
out.append("\nerror-vector power by position (16 equal segments of the payload, mean over bursts, dB relative to signal); seg1 / seg8 / seg16 / last-minus-first")
fig, ax = plt.subplots(1, 2, figsize=(10, 3.6))
for s, v in ev.items():
    e = 10 * np.log10(np.mean(np.array(v["evm"]), axis=0)); g = np.mean(np.array(v["g"]), axis=0)
    nb = len(v["evm"]); per_burst = 10*np.log10(np.array(v["evm"]))
    d_ = per_burst[:, -4:].mean(1) - per_burst[:, :4].mean(1)
    se = d_.std() / np.sqrt(len(d_))
    out.append(f"| {s[2:8]}{s[8:]} ({LONG.get(s)} B) | bursts {nb} | seg1 {e[0]:.2f} | seg8 {e[7]:.2f} | seg16 {e[-1]:.2f} dB | last 4 minus first 4 segments: {d_.mean():+.2f} dB (+- {1.96*se:.2f}) | mean |g| first/last {g[0]:.3f}/{g[-1]:.3f}")
    ax[0].plot(range(1, 17), e, marker="o", label=f"{LONG.get(s)} B {s[9:15]}")
ax[0].set_xlabel("payload segment (1/16 of the burst)"); ax[0].set_ylabel("error vector power (dB re signal)"); ax[0].legend(fontsize=7); ax[0].grid(alpha=.3); ax[0].set_title("EVM by position in the burst")
for r in recs:
    l = tab[r][0]
    if len(l) >= 20: ax[1].plot([x["t_s"] for x in l], [x["sfo_full"] for x in l], ".", ms=2, label=r[-7:-1])
ax[1].set_xlabel("time in recording (s)"); ax[1].set_ylabel("sfo_ppm (full grid)"); ax[1].set_ylim(-40, 70); ax[1].grid(alpha=.3); ax[1].legend(fontsize=6, ncol=2); ax[1].set_title("sfo of long OK bursts")
fig.tight_layout(); fig.savefig(D / "items45_evm_sfo.png", dpi=110)
(D / "items45_tables.txt").write_text("\n".join(out)); print("\n".join(out))
