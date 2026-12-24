# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0078 item 2e: tables of the Raspberry Pi 4 board run (`board_pi0078.log`) against the NanoPi NEO Core (H3) of tasks 0076 / 0077.

    python3 -m analysis.raspi_0078 [--out analysis/results/raspi_0078] [--jobs N] [--quick]

Writes `tables.md` (named blocks `<!-- name -->`) and `results.json` into --out; no preset is refitted, `tnc/hwprofile.py` is not changed.

Inputs: Pi `raspi_0078/board_pi0078.log` (sections demod_neon, demod_none, demod_neon_core2, stages, a1, idle, jitter); H3 `pinned_0076/board_runB0076.log`
(demod_neon, demod_none, idle, stages_after) and `a1_worker_0077/board_w0077b.log` (section A, worker variant A on core 2).
Factor = H3 time / Pi time (> 1: the Pi is faster).
Goodput as in `analysis/a1_worker_0077.py`: the cell's decode-ready time (measured ms + the 4.04 ms chain) scales the decode model of the preset `H3_BATCH_NEON`
(c0 - chain, c1, c2 by one factor per cell) and the exchange model runs with it (`run_exchange`).
"""
import argparse
import json
import re
import statistics as st
from pathlib import Path

from analysis import a1_worker_0077 as W
from analysis import decode_model_0076 as M
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "raspi_0078"
PI = OUT / "board_pi0078.log"
H3 = ROOT / "results" / "pinned_0076" / "board_runB0076.log"
H3A1 = ROOT / "results" / "a1_worker_0077" / "board_w0077b.log"
KEYS = [(b, r, m) for b in (7936, 2048, 512) for r in (0, 1, 2) for m in (0, 10)]
GROUPS = [
    ("clock grid in all", ["grid regressors", "grid PRESS+training", "grid tracking", "grid ramp FFT", "grid ramp magnitude", "grid rest"]),
    ("  of which ramp FFT", ["grid ramp FFT"]),
    ("  of which ramp magnitude loop", ["grid ramp magnitude"]),
    ("payload equaliser rows", ["payload equaliser rows"]),
    ("payload training", ["payload training"]),
    ("payload tracking (with its ramp FFT)", ["payload tracking", "tracking ramp FFT", "tracking ramp magnitude"]),
    ("payload matched filter", ["payload matched filter"]),
    ("payload decode + SINR", ["payload decode", "SINR"]),
    ("header, refine, other", ["other", "refine", "header front", "header equaliser", "header tracking", "header decode"]),
]
H3_JITTER = [("step 2, core 3, isolcpus=3, cores 0-2 busy + memcpy, 10 min", 114, 224, 237, 263), ("step 3a, core 3 alone, isolcpus=2-3, cores 0-1 memcpy, 10 min", 87, 157, 175, 192),
             ("step 3b, RX proxy core 3 with TX proxy on core 2", 54, 145, 196, 339), ("step 3b, TX proxy core 2 (restarted bench_tx loop on the core)", 133, 234, 783, 1600)]


# ------------------------------------------------------------------ parsing
def demod(log, section):
    """{pass: {(bytes, rate, mode, header_only): row}} of a demod_bench section (first half of the RESULT lines = pass 1)."""
    rows = [r for r in W.sections(log)[section] if "median_ms" in r and "stages" not in r]
    n = len(rows) // 2
    out = {}
    for p, part in ((1, rows[:n]), (2, rows[n:])):
        d = {}
        for r in part:
            k = (r["bytes"], r["rate"], r["mode"], r["header_only"])
            assert k not in d, k
            d[k] = r
        out[p] = d
    return out


def stages(log, section):
    rows = [r for r in W.sections(log)[section] if "stages_ms" in r]
    n = len(rows) // 2
    return {1: {(r["bytes"], r["rate"], r["mode"]): r for r in rows[:n]}, 2: {(r["bytes"], r["rate"], r["mode"]): r for r in rows[n:]}}


def idle_rows(log):
    """{(pass, adapter, input, gate): row} of the idle bench (order in the log: pass, adapter 0 / 192000 / 150000, input, gate off / B / D)."""
    rows = [r for r in W.sections(log)["idle"] if r.get("op") == "idle"]
    assert len(rows) == 72, len(rows)
    out = {}
    for i, r in enumerate(rows):
        out[(i // 36 + 1, (0, 192000, 150000)[(i % 36) // 12], r["input"], r["gate"])] = r
    return out


def adapter_rows(log):
    rows = [r for r in W.sections(log)["idle"] if r.get("op") == "rate_adapter"]
    return {(i // 3 + 1, r["io_rate_hz"]): r for i, r in enumerate(rows)}


def info_lines(log):
    """{section: [#info lines]}"""
    parts = re.split(r"^##### (\w+)\n", Path(log).read_text(), flags=re.M)
    return {parts[i]: [x for x in parts[i + 1].splitlines() if x.startswith("#info") or x.startswith("#warning") or "REFUSED" in x or "warning" in x.lower()] for i in range(1, len(parts) - 1, 2)}


def jitter(log):
    txt = Path(log).read_text().split("##### jitter")[1].split("##### done")[0]
    out, name = [], None
    for line in txt.splitlines():
        if line.startswith("#jitter"):
            name = line[8:]
        elif line.startswith('{"bench":"jitter","variant":"sched_fifo_80"'):
            out.append((name, json.loads(line)))
        elif line.startswith('{"bench":"jitter","variant":"memload"'):
            out[-1][1].setdefault("memload", []).append(json.loads(line)["value"])
    return out


def med(x):
    return st.median(x)


def f3(x):
    return f"{x:.3f}"


# ------------------------------------------------------------------ decode time tables
def demod_tables(D):
    """D: dict of name -> {pass: cells}; names h3n, pin, h3s, pis, pic2."""
    L = {}
    # key cells
    rows = ["| size, rate | mode | H3 ms | Pi 4 ms | factor | Pi pass 2 ms | Pi / air | H3 / air | Pi scalar ms | H3 scalar ms | factor scalar |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for b, r, m in KEYS:
        k = (b, r, m, 0)
        h, p, p2, hs, ps = D["h3n"][1][k], D["pin"][1][k], D["pin"][2][k], D["h3s"][1][k], D["pis"][1][k]
        rows.append(f"| {b} B, rate {r} | {m} | {h['median_ms']:.1f} | {p['median_ms']:.1f} | {h['median_ms'] / p['median_ms']:.2f} | {p2['median_ms']:.1f} | {p['median_ms'] / p['air_ms']:.3f} | {h['median_ms'] / h['air_ms']:.3f} | "
                    f"{ps['median_ms']:.1f} | {hs['median_ms']:.1f} | {hs['median_ms'] / ps['median_ms']:.2f} |")
    k = (7936, 0, 0, 1)
    h, p, p2, hs, ps = D["h3n"][1][k], D["pin"][1][k], D["pin"][2][k], D["h3s"][1][k], D["pis"][1][k]
    rows.append(f"| **header-only** | - | {h['median_ms']:.2f} | {p['median_ms']:.2f} | {h['median_ms'] / p['median_ms']:.2f} | {p2['median_ms']:.2f} | - | - | {ps['median_ms']:.2f} | {hs['median_ms']:.2f} | {hs['median_ms'] / ps['median_ms']:.2f} |")
    L["key"] = "\n".join(rows)
    # factor statistics
    stats = ["| build, pass | cells | min factor (cell) | median | max factor (cell) | mean | header-only factor |", "|---|---:|---|---:|---|---:|---:|"]
    fac = {}
    for build, hn, pn in (("NEON", "h3n", "pin"), ("scalar", "h3s", "pis")):
        for p in (1, 2):
            f = {k: D[hn][p][k]["median_ms"] / D[pn][p][k]["median_ms"] for k in D[pn][p] if not k[3]}
            fac[(build, p)] = f
            lo, hi = min(f, key=f.get), max(f, key=f.get)
            ho = D[hn][p][(7936, 0, 0, 1)]["median_ms"] / D[pn][p][(7936, 0, 0, 1)]["median_ms"]
            stats.append(f"| {build}, pass {p} | {len(f)} | {f[lo]:.2f} ({lo[0]} B r{lo[1]} m{lo[2]}) | {med(f.values()):.2f} | {f[hi]:.2f} ({hi[0]} B r{hi[1]} m{hi[2]}) | {st.mean(f.values()):.2f} | {ho:.2f} |")
    L["stats"] = "\n".join(stats)
    f = fac[("NEON", 1)]
    g = ["| group | cells | median factor | min | max |", "|---|---:|---:|---:|---:|"]
    for name, sel in (("size 7936 B", lambda k: k[0] == 7936), ("size 2048 B", lambda k: k[0] == 2048), ("size 512 B", lambda k: k[0] == 512),
                      ("rate 0 (8 samples/symbol)", lambda k: k[1] == 0), ("rate 1 (16)", lambda k: k[1] == 1), ("rate 2 (32)", lambda k: k[1] == 2)) + tuple(
            (f"mode {m}", (lambda m: lambda k: k[2] == m)(m)) for m in range(11)):
        v = [x for k, x in f.items() if sel(k)]
        g.append(f"| {name} | {len(v)} | {med(v):.2f} | {min(v):.2f} | {max(v):.2f} |")
    L["groups"] = "\n".join(g)
    # core 2 against core 3
    c2 = ["| cell (rate 0) | core 3 pass 1 ms | core 3 pass 2 ms | core 2 pass 1 ms | core 2 pass 2 ms | core 2 / core 3 (pass 1) | pass 2 |", "|---|---:|---:|---:|---:|---:|---:|"]
    ratios = {1: [], 2: []}
    for k in D["pic2"][1]:
        a, b = D["pin"][1][k]["median_ms"], D["pin"][2][k]["median_ms"]
        x, y = D["pic2"][1][k]["median_ms"], D["pic2"][2][k]["median_ms"]
        ratios[1].append(x / a)
        ratios[2].append(y / b)
        if (k[0], k[2]) in ((7936, 0), (7936, 10), (2048, 0), (2048, 10), (512, 0), (512, 10)) or k[3]:
            c2.append(f"| {'header-only' if k[3] else f'{k[0]} B m{k[2]}'} | {a:.2f} | {b:.2f} | {x:.2f} | {y:.2f} | {x / a:.3f} | {y / b:.3f} |")
    c2.append(f"| **all {len(ratios[1])} cells: min / median / max** | | | | | {min(ratios[1]):.3f} / {med(ratios[1]):.3f} / {max(ratios[1]):.3f} | {min(ratios[2]):.3f} / {med(ratios[2]):.3f} / {max(ratios[2]):.3f} |")
    L["core2"] = "\n".join(c2)
    # full per-cell
    full = ["| size | rate | mode | symbols | H3 NEON ms | Pi NEON ms | factor | H3 scalar ms | Pi scalar ms | factor | Pi scalar / NEON | H3 scalar / NEON |", "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for k in sorted(D["pin"][1], key=lambda k: (-k[0], k[1], k[2])):
        h, p, hs, ps = D["h3n"][1][k], D["pin"][1][k], D["h3s"][1][k], D["pis"][1][k]
        full.append(f"| {k[0]}{' (header only)' if k[3] else ''} | {k[1]} | {k[2]} | {p['symbols']} | {h['median_ms']:.1f} | {p['median_ms']:.1f} | {h['median_ms'] / p['median_ms']:.2f} | {hs['median_ms']:.1f} | {ps['median_ms']:.1f} | "
                    f"{hs['median_ms'] / ps['median_ms']:.2f} | {ps['median_ms'] / p['median_ms']:.3f} | {hs['median_ms'] / h['median_ms']:.3f} |")
    L["full"] = "\n".join(full)
    # suspicious: pass differences, scalar vs NEON
    sus = {}
    for name in ("pin", "pis", "pic2"):
        sus[name] = [(k, D[name][1][k]["median_ms"], D[name][2][k]["median_ms"]) for k in D[name][1] if abs(D[name][1][k]["median_ms"] - D[name][2][k]["median_ms"]) / max(D[name][1][k]["median_ms"], D[name][2][k]["median_ms"]) > 0.10]
        sus[name + "_max"] = max(abs(D[name][1][k]["median_ms"] - D[name][2][k]["median_ms"]) / max(D[name][1][k]["median_ms"], D[name][2][k]["median_ms"]) for k in D[name][1])
    sc = {"pi": {}, "h3": {}}
    for tag, n, s in (("pi", "pin", "pis"), ("h3", "h3n", "h3s")):
        for p in (1, 2):
            sc[tag][p] = {k: D[s][p][k]["median_ms"] / D[n][p][k]["median_ms"] for k in D[n][p]}
    sus["scalar_over_neon"] = {t: {p: (min(v.values()), med(v.values()), max(v.values()), [k for k, x in v.items() if x < 1.0]) for p, v in d.items()} for t, d in sc.items()}
    return L, fac, sus


def stage_tables(SP, SH):
    L = {}
    names = list(next(iter(SP[1].values()))["stages_ms"])
    for cell in ((7936, 0, 0), (7936, 0, 10)):
        p, h = SP[1][cell], SH[1][cell]
        rows = [f"| stage | H3 ms | H3 share | Pi ms | Pi share | factor |", "|---|---:|---:|---:|---:|---:|"]
        for n in names:
            rows.append(f"| {n} | {h['stages_ms'][n]:.2f} | {100 * h['stages_ms'][n] / h['call_ms']:.1f} % | {p['stages_ms'][n]:.2f} | {100 * p['stages_ms'][n] / p['call_ms']:.1f} % | {h['stages_ms'][n] / max(p['stages_ms'][n], 1e-9):.2f} |")
        rows.append(f"| **call (timers)** | {h['call_ms']:.1f} | | {p['call_ms']:.1f} | | {h['call_ms'] / p['call_ms']:.2f} |")
        L[f"stages_{cell[0]}_r{cell[1]}_m{cell[2]}"] = "\n".join(rows)
    cells = [(7936, 0, 0), (7936, 0, 10), (7936, 2, 0), (7936, 2, 10), (2048, 0, 0), (2048, 0, 10), (2048, 2, 0), (2048, 2, 10)]
    head = ["| group | " + " | ".join(f"{b} B r{r} m{m}" for b, r, m in cells) + " |", "|---|" + "---|" * len(cells)]
    g = list(head)
    for gname, members in GROUPS:
        cs = []
        for c in cells:
            p, h = SP[1][c], SH[1][c]
            sp, sh = sum(p["stages_ms"][m] for m in members), sum(h["stages_ms"][m] for m in members)
            cs.append(f"{sh:.1f} / {sp:.1f} ms ({100 * sh / h['call_ms']:.0f} / {100 * sp / p['call_ms']:.0f} %), x{sh / sp:.1f}")
        g.append(f"| {gname} | " + " | ".join(cs) + " |")
    g.append("| call | " + " | ".join(f"{SH[1][c]['call_ms']:.1f} / {SP[1][c]['call_ms']:.1f} ms, x{SH[1][c]['call_ms'] / SP[1][c]['call_ms']:.2f}" for c in cells) + " |")
    L["groups"] = "\n".join(g)
    # aggregated over all 44 cells and both passes: sum H3 / sum Pi per stage
    agg = ["| stage | sum H3 ms (44 cells) | sum Pi ms | factor | H3 share | Pi share |", "|---|---:|---:|---:|---:|---:|"]
    tot_h = sum(SH[1][c]["call_ms"] for c in SH[1])
    tot_p = sum(SP[1][c]["call_ms"] for c in SP[1])
    res = []
    for n in names:
        sh = sum(SH[1][c]["stages_ms"][n] for c in SH[1])
        sp = sum(SP[1][c]["stages_ms"][n] for c in SP[1])
        res.append((sh / sp, n, sh, sp))
    for fct, n, sh, sp in sorted(res, reverse=True):
        agg.append(f"| {n} | {sh:.0f} | {sp:.0f} | {fct:.2f} | {100 * sh / tot_h:.1f} % | {100 * sp / tot_p:.1f} % |")
    agg.append(f"| **all stages** | {tot_h:.0f} | {tot_p:.0f} | {tot_h / tot_p:.2f} | | |")
    L["agg"] = "\n".join(agg)
    return L, sorted(res, reverse=True)


# ------------------------------------------------------------------ A1
def a1_tables(P, H):
    L = {}
    L["pi_variant"] = W.table_variant("A", P, True)
    L["pi_headroom"] = W.table_headroom({"A": P}, "A")
    p1, p2 = W.split_passes(P)
    h1, h2 = W.split_passes(H)
    # comparison with H3
    c = ["| case | core 3 Pi / H3 | core 2 Pi / H3 | RT s core 3 Pi / H3 | RT s core 2 Pi / H3 | I/O late max ms Pi / H3 | backlog max s Pi / H3 | worker decode CPU ms Pi / H3 | factor | a1_sum_old Pi / H3 | idle chain Pi / H3 |",
         "|---|---|---|---|---|---|---|---|---:|---|---|"]
    for a, b, x, y in zip(p1, p2, h1, h2):
        assert a["case"] == x["case"]
        m = lambda f, r1, r2: W.mean(f(r1), f(r2))
        pc3, hc3 = m(W.core3, a, b), m(W.core3, x, y)
        pc2, hc2 = m(lambda r: r["load_core"]["2"], a, b), m(lambda r: r["load_core"]["2"], x, y)
        dec = (m(lambda r: r["decode_ms"]["data_mean"], a, b), m(lambda r: r["decode_ms"]["data_mean"], x, y))
        c.append(f"| {a['case']} | {pc3:.3f} / {hc3:.3f} | {pc2:.3f} / {hc2:.3f} | {max(a['rt_second']['core3'], b['rt_second']['core3']):.2f} / {max(x['rt_second']['core3'], y['rt_second']['core3']):.2f} | "
                 f"{max(a['rt_second']['core2'], b['rt_second']['core2']):.2f} / {max(x['rt_second']['core2'], y['rt_second']['core2']):.2f} | {max(a['io']['max_late_ms'], b['io']['max_late_ms']):.2f} / {max(x['io']['max_late_ms'], y['io']['max_late_ms']):.2f} | "
                 f"{max(a['lag_s']['max'], b['lag_s']['max']):.3f} / {max(x['lag_s']['max'], y['lag_s']['max']):.3f} | {dec[0]:.1f} / {dec[1]:.1f} | {(dec[1] / dec[0]) if dec[0] else 0:.2f} | "
                 f"{m(lambda r: r['a1_sum_old'], a, b):.3f} / {m(lambda r: r['a1_sum_old'], x, y):.3f} | {m(lambda r: r['idle_frac'], a, b):.3f} / {m(lambda r: r['idle_frac'], x, y):.3f} |")
    L["compare"] = "\n".join(c)
    # drops and queue wait
    d = ["| case | burst_dropped_busy pass 1 / 2 | burst_too_big | queue_max_waiting | queue wait ms mean / max (pass 1 ; pass 2) | pushed | a1_sum_old (pass 1 / 2) |", "|---|---|---|---|---|---|---|"]
    tot = dict(dropped=0, big=0, qmax=0, wmean=0.0, wmax=0.0)
    for a, b in zip(p1, p2):
        wa, wb = a["worker"], b["worker"]
        tot["dropped"] += wa["burst_dropped_busy"] + wb["burst_dropped_busy"]
        tot["big"] += wa["burst_too_big"] + wb["burst_too_big"]
        tot["qmax"] = max(tot["qmax"], wa["queue_max_waiting"], wb["queue_max_waiting"])
        tot["wmax"] = max(tot["wmax"], wa["queue_wait_ms"]["max"], wb["queue_wait_ms"]["max"])
        tot["wmean"] = max(tot["wmean"], wa["queue_wait_ms"]["mean"], wb["queue_wait_ms"]["mean"])
        d.append(f"| {a['case']} | {wa['burst_dropped_busy']} / {wb['burst_dropped_busy']} | {wa['burst_too_big']} / {wb['burst_too_big']} | {wa['queue_max_waiting']} / {wb['queue_max_waiting']} | "
                 f"{wa['queue_wait_ms']['mean']:.1f} / {wa['queue_wait_ms']['max']:.1f} ; {wb['queue_wait_ms']['mean']:.1f} / {wb['queue_wait_ms']['max']:.1f} | {wa['pushed']} / {wb['pushed']} | {a['a1_sum_old']:.3f} / {b['a1_sum_old']:.3f} |")
    # H3 for the same
    th = dict(dropped=0, wmax=0.0, wmean=0.0)
    for a in H:
        th["dropped"] += a["worker"]["burst_dropped_busy"]
        th["wmax"] = max(th["wmax"], a["worker"]["queue_wait_ms"]["max"])
        th["wmean"] = max(th["wmean"], a["worker"]["queue_wait_ms"]["mean"])
    L["drops"] = "\n".join(d)
    # decode time stand-alone vs worker
    return L, tot, th


def decode_vs_standalone(P, H, pin):
    p1, p2 = W.split_passes(P)
    h1, h2 = W.split_passes(H)
    sa_h = W.standalone()
    t = ["| case | Pi stand-alone ms (core 3) | Pi worker CPU ms | CPU / stand-alone | Pi worker wall ms | wall / stand-alone | H3 stand-alone ms | H3 worker CPU / stand-alone | H3 wall / stand-alone |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for a, b, x, y in zip(p1, p2, h1, h2):
        if a["case"] not in W.CELL:
            continue
        mode, n, rate = W.CELL[a["case"]]
        ref = pin[1][(n, rate, mode, 0)]["median_ms"]
        cpu, wall = W.mean(a["worker"]["decode_cpu_ms"]["mean"], b["worker"]["decode_cpu_ms"]["mean"]), W.mean(a["worker"]["decode_wall_ms"]["mean"], b["worker"]["decode_wall_ms"]["mean"])
        hc, hw = W.mean(x["worker"]["decode_cpu_ms"]["mean"], y["worker"]["decode_cpu_ms"]["mean"]), W.mean(x["worker"]["decode_wall_ms"]["mean"], y["worker"]["decode_wall_ms"]["mean"])
        hr = sa_h[(mode, n, rate)]
        t.append(f"| {a['case']} | {ref:.1f} | {cpu:.1f} | {cpu / ref:.3f} | {wall:.1f} | {wall / ref:.3f} | {hr:.1f} | {hc / hr:.3f} | {hw / hr:.3f} |")
    return "\n".join(t)


# ------------------------------------------------------------------ idle chain
def idle_tables(IP, IH, AP, AH):
    L = {}
    inputs = ["synthetic_noise_12_edges_per_s", "synthetic_noise_27_edges_per_s", "synthetic_noise_31_edges_per_s", "recorded_rtlsdr_noise"]
    t = ["| input | adapter | Pi core fraction (gate B) | H3 | factor | Pi gate D | H3 gate D | Pi gate off | H3 gate off |", "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    pi_vals = {}
    for inp in inputs:
        for ad in (0, 192000, 150000):
            v = lambda I, g: W.mean(I[(1, ad, inp, g)]["core_fraction"], I[(2, ad, inp, g)]["core_fraction"])
            vp, vh = v(IP, "B"), v(IH, "B")
            pi_vals[(inp, ad)] = vp
            t.append(f"| {inp.replace('synthetic_noise_', '').replace('_edges_per_s', ' edges/s')} | {'none' if ad == 0 else ad} | {vp:.4f} | {vh:.4f} | {vh / vp:.2f} | {v(IP, 'D'):.4f} | {v(IH, 'D'):.4f} | {v(IP, 'off'):.4f} | {v(IH, 'off'):.4f} |")
    L["totals"] = "\n".join(t)
    mods = ["blanker", "fused_filter", "power_edges", "ranking", "gate", "search_on_passing_edges", "merge", "rate_adapter"]
    m = ["| input, adapter | module | Pi ms per s of input (core x 1000) | H3 | factor | Pi share of total | H3 share |", "|---|---|---:|---:|---:|---:|---:|"]
    for inp, ad in (("recorded_rtlsdr_noise", 0), ("recorded_rtlsdr_noise", 192000), ("synthetic_noise_27_edges_per_s", 192000)):
        rp = [IP[(p, ad, inp, "B")] for p in (1, 2)]
        rh = [IH[(p, ad, inp, "B")] for p in (1, 2)]
        for mod in mods:
            a = W.mean(rp[0]["modules"][mod], rp[1]["modules"][mod])
            b = W.mean(rh[0]["modules"][mod], rh[1]["modules"][mod])
            if a == 0 and b == 0:
                continue
            m.append(f"| {inp.replace('synthetic_noise_', '').replace('_edges_per_s', ' edges/s')}, {'none' if ad == 0 else ad} | {mod} | {a:.2f} | {b:.2f} | {(b / a if a > 0.01 else float('nan')):.2f} | "
                     f"{100 * a / W.mean(rp[0]['total_ms'], rp[1]['total_ms']):.1f} % | {100 * b / W.mean(rh[0]['total_ms'], rh[1]['total_ms']):.1f} % |")
    L["modules"] = "\n".join(m)
    a = ["| device rate Hz | L / M | Pi advance() ms per s (core fraction x 1000) | H3 | factor | Pi neon kernel ms/s | H3 neon kernel | Pi scalar kernel | H3 scalar kernel |", "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for hz in (192000, 150000, 200000):
        p = [AP[(q, hz)] for q in (1, 2)]
        h = [AH[(q, hz)] for q in (1, 2)]
        f = lambda rs, k: W.mean(rs[0][k], rs[1][k])
        a.append(f"| {hz} | {p[0]['l']} / {p[0]['m']} | {f(p, 'advance_ms_per_s_input'):.3f} | {f(h, 'advance_ms_per_s_input'):.3f} | {f(h, 'advance_ms_per_s_input') / f(p, 'advance_ms_per_s_input'):.2f} | "
                 f"{f(p, 'kernel_production_ms_per_s_output'):.3f} | {f(h, 'kernel_production_ms_per_s_output'):.3f} | {f(p, 'kernel_scalar_ms_per_s_output'):.3f} | {f(h, 'kernel_scalar_ms_per_s_output'):.3f} |")
    L["adapter"] = "\n".join(a)
    return L, pi_vals


# ------------------------------------------------------------------ jitter
def jitter_table(J):
    t = ["| Pi 4 scenario (60 s, 59 999 wake-ups, SCHED_FIFO 80, 1 ms grid) | core | median us | p99.9 us | p99.99 us | max us | >= 1 ms | memload copies of 16 MB (cores 0, 1) |", "|---|---:|---:|---:|---:|---:|---:|---|"]
    for name, r in J:
        t.append(f"| {name} | {r['core']} | {r['median_us']} | {r['p999_us']} | {r['p9999_us']} | {r['max_us']} | {r['late_ge_1ms']} | {' / '.join(str(x) for x in r.get('memload', [])) or '-'} |")
    h = ["| H3 (NanoPi NEO Core, same `jitter` tool, 600 000 wake-ups; `image/nanopi/jitter-matrix.md`) | median us | p99.9 us | p99.99 us | max us |", "|---|---:|---:|---:|---:|"]
    for n, a, b, c, d in H3_JITTER:
        h.append(f"| {n} | {a} | {b} | {c} | {d} |")
    return "\n".join(t), "\n".join(h)


# ------------------------------------------------------------------ goodput
def goodput(pin, A_P, A_H, jobs, quick):
    base = hwprofile.H3_BATCH_NEON
    sa_h = W.standalone()
    n_ex = 300 if quick else 4000
    p1, p2 = W.split_passes(A_P)
    h1, h2 = W.split_passes(A_H)
    jobs_in, meta = [], []
    for case, (mode, n, rate) in W.CELL.items():
        pa = [r for r in p1 + p2 if r["case"] == case]
        ha = [r for r in h1 + h2 if r["case"] == case]
        targets = {"preset": base.decode_ready_s(mode, rate, n), "h3_standalone": sa_h[(mode, n, rate)] / 1e3 + W.CHAIN_S,
                   "pi_standalone": pin[1][(n, rate, mode, 0)]["median_ms"] / 1e3 + W.CHAIN_S,
                   "pi_A_cpu": W.mean(*(x["worker"]["decode_cpu_ms"]["mean"] for x in pa)) / 1e3 + W.CHAIN_S,
                   "pi_A_wall": W.mean(*(x["worker"]["decode_wall_ms"]["mean"] for x in pa)) / 1e3 + W.CHAIN_S,
                   "h3_A_cpu": W.mean(*(x["worker"]["decode_cpu_ms"]["mean"] for x in ha)) / 1e3 + W.CHAIN_S,
                   "h3_A_wall": W.mean(*(x["worker"]["decode_wall_ms"]["mean"] for x in ha)) / 1e3 + W.CHAIN_S}
        for k, t in targets.items():
            hw, f = W.scaled_profile(base, mode, rate, n, t)
            jobs_in.append((hw, mode, rate, n, n_ex))
            meta.append((case, k, t, f))
    res = pmap(W.goodput_job, jobs_in, jobs=jobs)
    out = {}
    for (case, k, t, f), r in zip(meta, res):
        out.setdefault(case, {})[k] = dict(ready_ms=1e3 * t, factor=f, **r)
    return out


def goodput_table(G):
    c = ["| cell | decode-ready ms: H3 stand-alone / Pi stand-alone / Pi worker A (CPU) / Pi worker A (wall) | conservative kbit/s: H3 stand-alone | Pi stand-alone | Pi worker A CPU | Pi worker A wall | H3 worker A wall (0077) |", "|---|---|---:|---:|---:|---:|---:|"]
    p = ["| cell | protocol kbit/s: H3 stand-alone | Pi stand-alone | Pi worker A CPU | Pi worker A wall | H3 worker A wall (0077) | Pi stand-alone minus H3 stand-alone | relative |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for case, g in G.items():
        h = g["h3_standalone"]
        c.append(f"| {case} | " + " / ".join(f"{g[k]['ready_ms']:.1f}" for k in ("h3_standalone", "pi_standalone", "pi_A_cpu", "pi_A_wall")) + f" | {h['kbps_cons']:.2f} | " +
                 " | ".join(f"{g[k]['kbps_cons']:.2f} ({g[k]['kbps_cons'] - h['kbps_cons']:+.2f})" for k in ("pi_standalone", "pi_A_cpu", "pi_A_wall")) + f" | {g['h3_A_wall']['kbps_cons']:.2f} |")
        q = g["pi_standalone"]
        p.append(f"| {case} | {h['kbps_prot']:.2f} | {q['kbps_prot']:.2f} | {g['pi_A_cpu']['kbps_prot']:.2f} | {g['pi_A_wall']['kbps_prot']:.2f} | {g['h3_A_wall']['kbps_prot']:.2f} | {q['kbps_prot'] - h['kbps_prot']:+.2f} | {100 * (q['kbps_prot'] / h['kbps_prot'] - 1):+.1f} % |")
    return "\n".join(c), "\n".join(p)


# ------------------------------------------------------------------ 70 cm arithmetic
RS0 = 28.3  # ksym/s, rate index 0


def fit_cost(cells, mode):
    """Least squares ms = c0 + s * symbols over the three sizes (rate 0, NEON, pass 1 and 2 averaged)."""
    pts = [(cells[1][(b, 0, mode, 0)]["symbols"], W.mean(cells[1][(b, 0, mode, 0)]["median_ms"], cells[2][(b, 0, mode, 0)]["median_ms"])) for b in (512, 2048, 7936)]
    n = len(pts)
    sx, sy = sum(x for x, _ in pts), sum(y for _, y in pts)
    sxx, sxy = sum(x * x for x, _ in pts), sum(x * y for x, y in pts)
    s = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    return (sy - s * sx) / n, s


def arithmetic70(pin, h3n):
    """Cost model decode(N symbols) = H + t * N with H = the header-only call (measured) and t from the longest burst (7936 B, rate 0): t = (decode - H) / N.
    The 2048 B bursts give a lower t (the ramp FFT grows with the burst), so t of the 7936 B burst is the high end for shorter bursts and an extrapolation beyond 68 407 symbols (mode 0)."""
    t = ["| mode | name | symbols (7936 B) | us per symbol 7936 B: Pi / H3 | us per symbol 2048 B: Pi / H3 | decode / air at 28.3 ksym/s, 7936 B: Pi / H3 | "
         "max ksym/s for decode <= 1.0 x air, burst 1 s: Pi / H3 | 3 s: Pi / H3 | for decode <= 0.7 x air, 1 s: Pi / H3 | 3 s: Pi / H3 |", "|---:|---|---:|---|---|---|---|---|---|---|"]
    names = ["QPSK 1/2", "QPSK 2/3", "QPSK 3/4", "QPSK 5/6", "16-QAM 1/2", "16-QAM 2/3", "16-QAM 3/4", "16-QAM 5/6", "64-QAM 2/3", "64-QAM 3/4", "64-QAM 5/6"]
    avg = lambda cells, k: W.mean(cells[1][k]["median_ms"], cells[2][k]["median_ms"])
    Hp, Hh = avg(pin, (7936, 0, 0, 1)), avg(h3n, (7936, 0, 0, 1))
    res = {}
    for mode in range(11):
        k = (7936, 0, mode, 0)
        n = pin[1][k]["symbols"]
        k2 = (2048, 0, mode, 0)
        n2 = pin[1][k2]["symbols"]
        tp, th = (avg(pin, k) - Hp) / n, (avg(h3n, k) - Hh) / n
        tp2, th2 = (avg(pin, k2) - Hp) / n2, (avg(h3n, k2) - Hh) / n2
        r = {}
        for T in (1.0, 3.0):
            for x in (1.0, 0.7):
                r[(T, x)] = tuple((x * T * 1e3 - H) / (tt * T * 1e3) for H, tt in ((Hp, tp), (Hh, th)))      # ksym/s: tt is ms per symbol
        air = n / RS0
        res[mode] = dict(t_us=(tp * 1e3, th * 1e3), t2_us=(tp2 * 1e3, th2 * 1e3), ratio=(avg(pin, k) / air, avg(h3n, k) / air), rmax=r, symbols=n)
        t.append(f"| {mode} | {names[mode]} | {n} | {tp * 1e3:.2f} / {th * 1e3:.2f} | {tp2 * 1e3:.2f} / {th2 * 1e3:.2f} | {avg(pin, k) / air:.3f} / {avg(h3n, k) / air:.3f} | " + " | ".join(f"{r[q][0]:.0f} / {r[q][1]:.0f}" for q in ((1.0, 1.0), (3.0, 1.0), (1.0, 0.7), (3.0, 0.7))) + " |")
    return "\n".join(t), res


def scale_table(pin, h3n, res, pi_vals, IP, IH):
    t = ["| factor k | sample rate kS/s | symbol rate ksym/s (8 samples/symbol) | idle chain Pi core fraction (recorded noise, gate B, no adapter) | H3 | decode / air of a 7936 B burst, mode 0: Pi / H3 | mode 6 | mode 10 |", "|---:|---:|---:|---:|---:|---|---|---|"]
    ip = W.mean(IP[(1, 0, "recorded_rtlsdr_noise", "B")]["core_fraction"], IP[(2, 0, "recorded_rtlsdr_noise", "B")]["core_fraction"])
    ih = W.mean(IH[(1, 0, "recorded_rtlsdr_noise", "B")]["core_fraction"], IH[(2, 0, "recorded_rtlsdr_noise", "B")]["core_fraction"])
    for k in (1, 2, 3, 4, 6, 8):
        t.append(f"| {k} | {226.4 * k:.1f} | {RS0 * k:.1f} | {ip * k:.3f} | {ih * k:.3f} | " + " | ".join(f"{res[m]['ratio'][0] * k:.2f} / {res[m]['ratio'][1] * k:.2f}" for m in (0, 6, 10)) + " |")
    return "\n".join(t), ip, ih


# ------------------------------------------------------------------ placement / validity
def validity(log):
    I = info_lines(log)
    t = ["| section | cpu_pin | policy | isolcpus / irqaffinity | board | throttled (start / after pass 1 / after pass 2 / end) | temp start .. end | freq kHz (start / pass 1 / pass 2 / end) | governor | load average at start | other #info flags |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    bad = []
    for sec, lines in I.items():
        if sec == "done":
            continue
        d = {}
        for ln in lines:
            m = re.match(r"#info (\S+) (.*)", ln)
            if m:
                d.setdefault(m.group(1), []).append(m.group(2))
        thr = [d.get(k, ["-"])[0] for k in ("vcgencmd_throttled_start", "vcgencmd_throttled_after_pass1", "vcgencmd_throttled_after_pass2", "vcgencmd_throttled_end")]
        fr = [d.get(k, ["-"])[0] for k in ("freq_start_kHz", "freq_after_pass1_kHz", "freq_after_pass2_kHz", "freq_end_kHz")]
        temps = [int(x[0]) / 1000 for k, x in d.items() if k.startswith("temp_") and k.endswith("_mC")]
        for x in thr:
            if x not in ("-", "0x0"):
                bad.append((sec, "throttled", x))
        for x in fr:
            if x not in ("-", "1500000"):
                bad.append((sec, "freq", x))
        pol = d.get("sched", ["-"])[0]
        pol = "SCHED_FIFO 70" if "SCHED_FIFO" in pol and "70" in pol else pol
        t.append(f"| {sec} | {d.get('cpu_pin', ['-'])[0]} | {pol} | {d.get('cmdline_isolcpus', ['-'])[0]} / {d.get('cmdline_irqaffinity', ['-'])[0]} | {d.get('board', ['-'])[0]} | {' / '.join(thr)} | "
                 f"{(f'{min(temps):.1f} .. {max(temps):.1f} degC' if temps else '-')} | {' / '.join(fr)} | {d.get('governor', ['-'])[0]} | {d.get('load_start', ['-'])[0]} | product_configuration: {d.get('product_configuration', ['-'])[0]} |")
    return "\n".join(t), bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    D = dict(h3n=demod(H3, "demod_neon"), h3s=demod(H3, "demod_none"), pin=demod(PI, "demod_neon"), pis=demod(PI, "demod_none"), pic2=demod(PI, "demod_neon_core2"))
    T = {}
    L, fac, sus = demod_tables(D)
    T.update({"demod_" + k: v for k, v in L.items()})
    SP, SH = stages(PI, "stages"), stages(H3, "stages_after")
    L, stage_rank = stage_tables(SP, SH)
    T.update({"stage_" + k: v for k, v in L.items()})
    AP = W.sections(PI)["a1"]
    AH = W.sections(H3A1)["A"]
    L, dropsum, drops_h3 = a1_tables(AP, AH)
    T.update({"a1_" + k: v for k, v in L.items()})
    T["a1_decode"] = decode_vs_standalone(AP, AH, D["pin"])
    IP, IH, APa, AHa = idle_rows(PI), idle_rows(H3), adapter_rows(PI), adapter_rows(H3)
    L, pi_vals = idle_tables(IP, IH, APa, AHa)
    T.update({"idle_" + k: v for k, v in L.items()})
    J = jitter(PI)
    T["jitter_pi"], T["jitter_h3"] = jitter_table(J)
    G = goodput(D["pin"], AP, AH, a.jobs, a.quick)
    T["goodput_cons"], T["goodput_prot"] = goodput_table(G)
    T["arith"], res70 = arithmetic70(D["pin"], D["h3n"])
    T["scale"], ip, ih = scale_table(D["pin"], D["h3n"], res70, pi_vals, IP, IH)
    T["validity"], bad = validity(PI)
    md = []
    for k, v in T.items():
        md += [f"<!-- {k} -->", v, ""]
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "tables.md").write_text("\n".join(md))
    summ = dict(factor_stats={f"{b}_p{p}": dict(min=min(f.values()), median=med(f.values()), max=max(f.values())) for (b, p), f in fac.items()}, pass_diffs={k: v for k, v in sus.items() if not k.endswith("_max") and k != "scalar_over_neon"},
                pass_diff_max={k: v for k, v in sus.items() if k.endswith("_max")}, scalar_over_neon={t: {str(p): list(v[:3]) + [[list(k) for k in v[3]]] for p, v in d.items()} for t, d in sus["scalar_over_neon"].items()},
                a1_drops=dropsum, a1_drops_h3=drops_h3, stage_rank=[(n, f) for f, n, _, _ in stage_rank], goodput=G, validity_bad=bad,
                arith={str(m): dict(t_us=r["t_us"], t2_us=r["t2_us"], ratio=r["ratio"], rmax={f"{T_}_{x}": v for (T_, x), v in r["rmax"].items()}) for m, r in res70.items()}, idle_noise=dict(pi=ip, h3=ih))
    (a.out / "results.json").write_text(json.dumps(summ, indent=1, default=list))
    print("\n".join(md[:0]) or "written", a.out / "tables.md")


if __name__ == "__main__":
    main()
