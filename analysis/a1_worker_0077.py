# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0077 items 3c / 3d: tables of the board run of the decode worker (a1_bench, sections A / C / S of `board_w0077b.log`, K of `board_w0077.log`) and the goodput effect of the measured worker decode times.

    python3 -m analysis.a1_worker_0077 [--log analysis/results/a1_worker_0077/board_w0077b.log] [--log-first analysis/results/a1_worker_0077/board_w0077.log] [--out analysis/results/a1_worker_0077] [--jobs N] [--quick]

Writes `tables.md` and `results.json` into --out; nothing else is changed (no preset is refitted).

Logs: `board_w0077b.log` (sections A, C, S; rerun after the booking fix of commit d72e1b8, load_core["3"] and rt_second.core3 filled) and `board_w0077.log` (section K only, and the run-to-run table).
In the first run the RX thread was booked as "unpinned" and core 3 read 0.000; K comes from that run, so for K the core-3 load is the RX thread's own load (`load_threads.rx`).

Goodput: for every cell with a stand-alone pinned decode time (`pinned_0076/board_runB0076.log`, section demod_neon, pass 1 as in the tables of that report) the exchange model of `analysis.decode_model_0076`
(`run_exchange`, preset_ready, the receiver's and the sender's profile = the preset with its decode model scaled) is run three times: the decode-ready time of the cell = measured time + the
4.04 ms chain (CHAIN_S) with (a) the stand-alone call, (b) the worker's CPU time per decode (variant A / C), (c) the worker's wall time per decode (includes preemption by the FIFO threads of core 2).
The preset's c0 - CHAIN_S, c1 and c2 are scaled by one factor per cell so that decode_ready_s(cell) hits the target; the preset itself (tnc/hwprofile.py) is not changed.
"""
import argparse
import json
import random
import re
from dataclasses import replace
from pathlib import Path

from analysis import ack_ready_check_0071 as C
from analysis import decode_model_0076 as M
from modem.parallel import add_jobs_argument, pmap
from tnc import hwprofile
from tnc.radio_ack import run_exchange

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "a1_worker_0077"
PINNED_LOG = ROOT / "results" / "pinned_0076" / "board_runB0076.log"
CHAIN_S = M.CHAIN_S
CASES = ["idle", "10:7936:0", "10:2048:0", "10:512:0", "10:1:0", "6:7936:0", "6:2048:0", "6:512:0", "0:7936:0", "0:2048:0", "0:512:0", "0:1:0", "10:max:1", "10:max:2",
         "10:7936:0r", "10:512:0r", "6:2048:0r", "0:7936:0r"]
# (mode, bytes, rate) of the cases that have a stand-alone pinned decode time in pinned_0076 (the 1-byte cases have none)
CELL = {"10:7936:0": (10, 7936, 0), "10:2048:0": (10, 2048, 0), "10:512:0": (10, 512, 0), "6:7936:0": (6, 7936, 0), "6:2048:0": (6, 2048, 0), "6:512:0": (6, 512, 0),
        "0:7936:0": (0, 7936, 0), "0:2048:0": (0, 2048, 0), "0:512:0": (0, 512, 0), "10:max:1": (10, 7936, 1), "10:max:2": (10, 7936, 2)}


def sections(log):
    parts = re.split(r"^##### (\w+)\n", Path(log).read_text(), flags=re.M)
    out = {}
    for i in range(1, len(parts) - 1, 2):
        rows = [json.loads(x) for x in re.findall(r"^RESULT (\{.*\})$", parts[i + 1], re.M)]
        out[parts[i]] = rows
    return out


def split_passes(rows):
    n = len(rows) // 2
    return rows[:n], rows[n:]


def verdict(x):
    return "PASS" if x <= 0.70 else ("tight" if x <= 0.90 else "FAIL")


def core3(r):
    return r["load_core"]["3"] or r["load_threads"]["rx"]       # board_w0077b.log: load_core["3"] is filled; K (first log): the RX thread's own load


def both(a, b, f="{:.3f}"):
    sa, sb = f.format(a), f.format(b)
    return sa if sa == sb else sa + " / " + sb


def pair(a1, a2, b1, b2, f="{:.1f}"):
    """'x / y' of one pass, 'x / y ; x / y' when the passes differ at the printed precision."""
    sa, sb = f.format(a1) + " / " + f.format(a2), f.format(b1) + " / " + f.format(b2)
    return sa if sa == sb else sa + " ; " + sb


def mean(a, b):
    return 0.5 * (a + b)


# ------------------------------------------------------------------ stand-alone pinned decode times
def standalone():
    rows = M.board_rows(PINNED_LOG, "demod_neon")
    d = {}
    for r in rows:
        if r["pass"] != 1:      # pass 1 as in the tables of pinned_0076 (pass 2 has one outlier: 10:2048:0 96.4 ms against 86.6 ms)
            continue
        d.setdefault((r["mode"], r["bytes"], r["rate"]), []).append(r["median_ms"])
    return {k: sum(v) / len(v) for k, v in d.items()}


# ------------------------------------------------------------------ goodput
def scaled_profile(base, mode, rate, n, target_ready_s):
    """base with (c0 - CHAIN_S, c1, c2) scaled by one factor so that decode_ready_s(mode, rate, n) = target_ready_s (the chain stays 4.04 ms)."""
    f = (target_ready_s - CHAIN_S) / (base.decode_ready_s(mode, rate, n) - CHAIN_S)
    return replace(base, decode_c0_s=CHAIN_S + (base.decode_c0_s - CHAIN_S) * f, decode_c1_s_per_bit=base.decode_c1_s_per_bit * f,
                   decode_c2_s_per_symbol=tuple(v * f for v in base.decode_c2_s_per_symbol)), f


def goodput_job(a):
    hw, mode, rate, n, n_ex = a
    rng = random.Random(11)
    ready = M.preset_ready(rng, hw)
    b = C.fake_burst(mode, rate, n)
    d = hw.start_delay_s(mode, rate, n)
    tp = tc = nb = 0.0
    for _ in range(n_ex):
        o = run_exchange(b, 0.0, C.Lossless, None, flag_rule=False, hw=hw, ready_fn=ready)
        tp += o.t_end + d
        tc += o.t_end + d + o.bursts * C.OVH_EXTRA
        nb += n
    return dict(kbps_prot=8 * nb / tp / 1e3, kbps_cons=8 * nb / tc / 1e3)


def goodput(S, jobs, quick):
    base = hwprofile.H3_BATCH_NEON
    sa = standalone()
    n_ex = 300 if quick else 4000
    jobs_in, meta = [], []
    for case, (mode, n, rate) in CELL.items():
        ref = sa[(mode, n, rate)]
        targets = {"preset": base.decode_ready_s(mode, rate, n), "standalone": ref / 1e3 + CHAIN_S}
        for v in ("A", "C"):
            rows = [r for r in S[v] if r["case"] == case]
            targets[v + "_cpu"] = mean(*(x["worker"]["decode_cpu_ms"]["mean"] for x in rows)) / 1e3 + CHAIN_S
            targets[v + "_wall"] = mean(*(x["worker"]["decode_wall_ms"]["mean"] for x in rows)) / 1e3 + CHAIN_S
        for k, t in targets.items():
            hw, f = scaled_profile(base, mode, rate, n, t)
            jobs_in.append((hw, mode, rate, n, n_ex))
            meta.append((case, k, t, f))
    res = pmap(goodput_job, jobs_in, jobs=jobs)
    out = {}
    for (case, k, t, f), r in zip(meta, res):
        out.setdefault(case, {})[k] = dict(ready_ms=1e3 * t, factor=f, **r)
    return out


# ------------------------------------------------------------------ tables
def table_variant(name, rows, worker):
    p1, p2 = split_passes(rows)
    L = ["| case | core 3 (RX) | core 2 | core 1 | core 0 | verdict core 2 / core 3 | idle chain (row 1 <= 0.25) | RT s core 2 / core 3 | I/O late max / p99.99 ms | backlog max s | dropped | data / ACK decoded of sent |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for a, b in zip(p1, p2):
        assert a["case"] == b["case"]
        la, lb = a["load_core"], b["load_core"]
        d = a["decoded"], b["decoded"]
        L.append(f"| {a['case']} | {both(core3(a), core3(b))} | {both(la['2'], lb['2'])} | {both(la['1'], lb['1'], '{:.2f}')} | {both(la['0'], lb['0'], '{:.2f}')} | "
                 f"{verdict(max(la['2'], lb['2']))} / {verdict(max(core3(a), core3(b)))} | {both(a['idle_frac'], b['idle_frac'])}{'' if max(a['idle_frac'], b['idle_frac']) <= 0.25 else ' (>)'} | "
                 f"{both(a['rt_second']['core2'], b['rt_second']['core2'], '{:.2f}')} / {both(a['rt_second']['core3'], b['rt_second']['core3'], '{:.2f}')} | {pair(a['io']['max_late_ms'], a['io']['late_p9999_ms'], b['io']['max_late_ms'], b['io']['late_p9999_ms'], '{:.2f}')} | "
                 f"{both(a['lag_s']['max'], b['lag_s']['max'], '{:.3f}')} | {a['worker']['burst_dropped_busy']} / {b['worker']['burst_dropped_busy']} | "
                 f"{d[0]['data_ok']}/{d[0]['data_sent']}, {d[0]['ack_ok']}/{d[0]['ack_sent']} ; {d[1]['data_ok']}/{d[1]['data_sent']}, {d[1]['ack_ok']}/{d[1]['ack_sent']} |")
    L += ["", "| case | decode on the worker CPU ms (data) | worker wall ms (data) | ACK decode ms | queue wait ms mean / max | copy ms | data build ms mean / max | ACK build ms mean / max | ack_after_decode ms mean / max | data latency s (burst end to decoded) |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for a, b in zip(p1, p2):
        if a["case"] == "idle":
            continue
        w, v = a["worker"], b["worker"]
        t, u = a["tx"], b["tx"]
        L.append(f"| {a['case']} | {both(a['decode_ms']['data_mean'], b['decode_ms']['data_mean'], '{:.1f}')} | "
                 f"{('-' if not worker or w['decode_wall_ms']['mean'] == 0 else both(w['decode_wall_ms']['mean'], v['decode_wall_ms']['mean'], '{:.1f}'))} | "
                 f"{both(a['decode_ms']['ack_mean'], b['decode_ms']['ack_mean'], '{:.1f}')} | "
                 f"{pair(w['queue_wait_ms']['mean'], w['queue_wait_ms']['max'], v['queue_wait_ms']['mean'], v['queue_wait_ms']['max'])} | {both(w['copy_ms_mean'], v['copy_ms_mean'], '{:.1f}')} | "
                 f"{pair(t['data_build_cpu_ms']['mean'], t['data_build_cpu_ms']['max'], u['data_build_cpu_ms']['mean'], u['data_build_cpu_ms']['max'])} | "
                 f"{pair(t['ack_build_cpu_ms']['mean'], t['ack_build_cpu_ms']['max'], u['ack_build_cpu_ms']['mean'], u['ack_build_cpu_ms']['max'])} | "
                 f"{pair(t['ack_after_decode_ms']['mean'], t['ack_after_decode_ms']['max'], u['ack_after_decode_ms']['mean'], u['ack_after_decode_ms']['max'])} | "
                 f"{both(a['latency_s']['data_mean'], b['latency_s']['data_mean'], '{:.3f}')} |")
    return "\n".join(L)


def table_headroom(S, v):
    p1, p2 = split_passes(S[v])
    L = ["| case | core 0 | core 1 | core 2 | core 3 (RX) | sum | left of 4 | left core 0 / 1 / 2 / 3 | highest RT second core 2 | highest RT second core 3 | highest 1 s of all threads core 2 |", "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|"]
    for a, b in zip(p1, p2):
        x = [mean(a["load_core"][c], b["load_core"][c]) for c in "012"] + [mean(core3(a), core3(b))]
        s = sum(x)
        L.append(f"| {a['case']} | {x[0]:.3f} | {x[1]:.3f} | {x[2]:.3f} | {x[3]:.3f} | {s:.3f} | {4 - s:.3f} | " + " / ".join(f"{1 - c:.2f}" for c in x) + f" | {max(a['rt_second']['core2'], b['rt_second']['core2']):.3f} | {max(a['rt_second']['core3'], b['rt_second']['core3']):.3f} | {max(a['cpu_second_max']['core2'], b['cpu_second_max']['core2']):.3f} |")
    return "\n".join(L)


def table_decode(S):
    """Decode time per cell: stand-alone pinned call (pinned_0076 run B, NEON, pass 1) against the worker's CPU time and wall time per decode (variants A and C, mean of both passes)."""
    sa = standalone()
    L = ["| case | stand-alone pinned ms | worker A CPU ms | A CPU / stand-alone | worker A wall ms | A wall / stand-alone | worker C CPU ms | worker C wall ms | C wall / stand-alone | single thread S ms (RX thread) |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for case, key in CELL.items():
        g = {v: [r for r in S[v] if r["case"] == case] for v in ("A", "C", "S")}
        m = {v: (mean(*(x["worker"]["decode_cpu_ms"]["mean"] for x in g[v])), mean(*(x["worker"]["decode_wall_ms"]["mean"] for x in g[v]))) for v in ("A", "C")}
        ss = mean(*(x["decode_ms"]["data_mean"] for x in g["S"]))
        ref = sa[key]
        L.append(f"| {case} | {ref:.1f} | {m['A'][0]:.1f} | {m['A'][0] / ref:.3f} | {m['A'][1]:.1f} | {m['A'][1] / ref:.3f} | {m['C'][0]:.1f} | {m['C'][1]:.1f} | {m['C'][1] / ref:.3f} | {ss:.1f} |")
    return "\n".join(L)


def table_k(S):
    """0:7936:0, worker on core 2 (variant A) against worker on core 1 (variant K), pass 1 / pass 2."""
    L = ["| variant, pass | core 0 | core 1 | core 2 | core 3 (RX) | worker CPU ms | worker wall ms | data latency s | queue wait ms mean / max | ack_after_decode ms mean / max | RT s core 2 | highest 1 s of all threads, core 1 / core 2 | I/O late max ms | backlog max s | decoded |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for v in ("A", "K"):
        rows = [r for r in S[v] if r["case"] == "0:7936:0"]
        if v == "A":
            rows = split_passes([r for r in S[v]])[0][8:9] + split_passes([r for r in S[v]])[1][8:9]
        for k, r in enumerate(rows):
            c, w = r["load_core"], r["worker"]
            L.append(f"| {v}, pass {k + 1} | {c['0']:.3f} | {c['1']:.3f} | {c['2']:.3f} | {core3(r):.3f} | {w['decode_cpu_ms']['mean']:.0f} | {w['decode_wall_ms']['mean']:.0f} | {r['latency_s']['data_mean']:.3f} | "
                     f"{w['queue_wait_ms']['mean']:.1f} / {w['queue_wait_ms']['max']:.1f} | {r['tx']['ack_after_decode_ms']['mean']:.1f} / {r['tx']['ack_after_decode_ms']['max']:.1f} | {r['rt_second']['core2']:.3f} | "
                     f"{r['cpu_second_max']['core1']:.3f} / {r['cpu_second_max']['core2']:.3f} | {r['io']['max_late_ms']:.2f} | {r['lag_s']['max']:.3f} | {r['decoded']['data_ok']}/{r['decoded']['data_sent']}, {r['decoded']['ack_ok']}/{r['decoded']['ack_sent']} |")
    return "\n".join(L)


def table_runs(S, S1):
    """Variant A, first run (board_w0077.log) against the rerun (board_w0077b.log): RX thread load and worker decode CPU time, mean of both passes."""
    L = ["| case | RX thread load first run | rerun | worker decode CPU ms first run | rerun | change |", "|---|---:|---:|---:|---:|---:|"]
    n = len(S["A"]) // 2
    for i in range(n):
        a0, b0, a1, b1 = S1["A"][i], S1["A"][i + n], S["A"][i], S["A"][i + n]
        d0 = mean(a0["decode_ms"]["data_mean"], b0["decode_ms"]["data_mean"])
        d1 = mean(a1["decode_ms"]["data_mean"], b1["decode_ms"]["data_mean"])
        L.append(f"| {a1['case']} | {mean(a0['load_threads']['rx'], b0['load_threads']['rx']):.3f} | {mean(core3(a1), core3(b1)):.3f} | {d0:.1f} | {d1:.1f} | {100 * (d1 / d0 - 1) if d0 else 0:+.1f} % |")
    return "\n".join(L)


def table_onebyte(S):
    """Where the RX thread's CPU goes in the 1-byte cases (variant A, mean of both passes): category CPU over the window wall (load_wall_s)."""
    cats = ["adapter", "blanker", "fused_filter", "power_edges", "rank_gate", "search", "probe", "demod_data", "demod_ack", "demod_failed", "burst_copy"]
    L = ["| case | " + " | ".join(cats) + " | sum of categories | RX thread load | searches per pass (ms each) | data decode ms | ACK decode ms |", "|---|" + "---:|" * (len(cats) + 5)]
    for case in ("idle", "10:1:0", "0:1:0"):
        rs = [r for r in S["A"] if r["case"] == case]
        cs = {c: mean(*(r["cpu_s"][c] / r["load_wall_s"] for r in rs)) for c in cats}
        sr = sum(r["cpu_s"]["search"] for r in rs) / max(1, sum(r["calls"]["search"] for r in rs))
        L.append(f"| {case} | " + " | ".join(f"{cs[c]:.3f}" for c in cats) + f" | {sum(cs.values()):.3f} | {mean(*(core3(r) for r in rs)):.3f} | {mean(*(r['calls']['search'] for r in rs)):.0f} ({1e3 * sr:.1f}) | "
                 f"{mean(*(r['decode_ms']['data_mean'] for r in rs)):.1f} | {mean(*(r['decode_ms']['ack_mean'] for r in rs)):.1f} |")
    return "\n".join(L)


def table_scaling(S):
    L = ["| cell | variant | decode CPU ms now | x1.5 | x2 | x3 | busiest real core now (core, load) | x1.5 | x2 | x3 |", "|---|---|---:|---:|---:|---:|---|---:|---:|---:|"]
    for case in ("0:7936:0", "10:7936:0"):
        for v in ("A", "S"):
            rows = [r for r in S[v] if r["case"] == case]
            dec = mean(*(r["decode_ms"]["data_mean"] for r in rows))
            l2 = mean(*(r["load_core"]["2"] for r in rows))
            l3 = mean(*(core3(r) for r in rows))
            core, load = ("2", l2) if l2 >= l3 else ("3", l3)
            L.append(f"| {case} | {v} | {dec:.0f} | " + " | ".join(f"{dec / f:.0f}" for f in (1.5, 2, 3)) + f" | {core}, {load:.3f} | " + " | ".join(f"{load / f:.3f}" for f in (1.5, 2, 3)) + " |")
    return "\n".join(L)


def table_goodput(G):
    L = ["| cell | decode-ready ms: preset model / stand-alone / worker A cpu / A wall / C wall (incl. 4.04 ms chain) | conservative kbit/s: stand-alone | A cpu | A wall | C wall | protocol kbit/s: stand-alone | A cpu | A wall | C wall |", "|---|---|---|---|---|---|---|---|---|---|"]
    for case, g in G.items():
        sa = g["standalone"]
        def ch(k, key):
            return f"{g[k][key]:.2f} ({g[k][key] - sa[key]:+.2f})"
        L.append(f"| {case} | " + " / ".join(f"{g[k]['ready_ms']:.0f}" for k in ("preset", "standalone", "A_cpu", "A_wall", "C_wall")) + f" | {sa['kbps_cons']:.2f} | " + " | ".join(ch(k, "kbps_cons") for k in ("A_cpu", "A_wall", "C_wall"))
                 + f" | {sa['kbps_prot']:.2f} | " + " | ".join(ch(k, "kbps_prot") for k in ("A_cpu", "A_wall", "C_wall")) + " |")
    return "\n".join(L)


def passdiff(S):
    out = []
    for v in ("A", "C", "S"):
        p1, p2 = split_passes(S[v])
        for a, b in zip(p1, p2):
            for key, x, y in (("rx", a["load_threads"]["rx"], b["load_threads"]["rx"]), ("worker", a["load_threads"]["worker"], b["load_threads"]["worker"]), ("core2", a["load_core"]["2"], b["load_core"]["2"]),
                              ("rt2", a["rt_second"]["core2"], b["rt_second"]["core2"]), ("io_max", a["io"]["max_late_ms"], b["io"]["max_late_ms"]),
                              ("dec_cpu", a["decode_ms"]["data_mean"], b["decode_ms"]["data_mean"]), ("dec_wall", a["worker"]["decode_wall_ms"]["mean"], b["worker"]["decode_wall_ms"]["mean"])):
                if max(x, y) > 0 and abs(x - y) / max(x, y) > 0.10 and (key != "io_max" or max(x, y) > 1.0):
                    out.append(dict(variant=v, case=a["case"], what=key, pass1=x, pass2=y))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", type=Path, default=OUT / "board_w0077b.log", help="sections A, C, S (rerun after the booking fix)")
    ap.add_argument("--log-first", type=Path, default=OUT / "board_w0077.log", help="first run: section K, and the run-to-run table")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--quick", action="store_true")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    S1 = sections(a.log_first)
    S = sections(a.log)
    S["K"] = S1["K"]        # the worker-on-core-1 comparison is only in the first run
    G = goodput(S, a.jobs, a.quick)
    md = []
    for v, w in (("A", True), ("C", True), ("S", False)):
        md += [f"### Variant {v}", "", table_variant(v, S[v], w), ""]
    md += ["### Headroom (mean of both passes)", ""]
    for v in ("A", "C", "S"):
        md += [f"#### Variant {v}", "", table_headroom(S, v), ""]
    md += ["### Decode time per cell", "", table_decode(S), "", "### K: worker on core 1 against core 2", "", table_k(S), "", "### Arithmetic scaling", "", table_scaling(S), "", "### Goodput", "", table_goodput(G), "", "### Pass differences above 10 %", "", json.dumps(passdiff(S), indent=1), ""]
    md += ["### Run to run", "", table_runs(S, S1), "", "### Where the time goes in the 1-byte cases", "", table_onebyte(S), ""]
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "tables.md").write_text("\n".join(md))
    (a.out / "results.json").write_text(json.dumps(dict(goodput=G, pass_diffs=passdiff(S)), indent=1))
    print("\n".join(md))


if __name__ == "__main__":
    main()
