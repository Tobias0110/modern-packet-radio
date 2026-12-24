# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 U / V.4 / H.3 / H.4: summary of run_board_a1.sh logs (a1_bench RESULT lines): the load of every case (CPU per core, the highest real-time second
against the A1 limit 0.95, the decode fraction, the channel occupancy: a1_bench sends the exchanges back to back
(data burst, 14.2 ms turn-around, the 39.05 ms ACK slot, no further gap), i.e. 100 % occupancy by construction; the data burst's share of the exchange is
given as burst_frac), the hand-over term of the Pi CHAIN_S (the mean of
latency - worker wall over the cases found while on air, as analysis/pi_profile_0080.chain), and the comparison of two logs (V3b off / on, block 4096 / 1024).

    python3 -m analysis.a1_load_0091 summary LOG [--label L] [--out JSON]
    python3 -m analysis.a1_load_0091 compare LOG_A LOG_B --labels A,B [--out MD]
"""
import argparse
import json
from pathlib import Path

import numpy as np

A1_LIMIT = 0.95
ON_AIR_FACTOR = 2.0          # pi_profile_0080.SCAN_FOUND_ON_AIR_FACTOR: air time > 2 x scan -> found by a scan while on air


def rows(log):
    """RESULT lines with the pass number (run_board_a1.sh prints '#pass N' before each pass; a log of repeated passes counts on)."""
    out, p = [], 0
    for ln in Path(log).read_text(errors="replace").splitlines():
        if ln.startswith("#pass ") or ln.startswith("#uload pass "):
            p += 1 if ln.startswith("#pass ") else 0
        elif ln.startswith("RESULT "):
            d = json.loads(ln[7:])
            d["_pass"] = p
            out.append(d)
    return out


def options(log):
    for ln in Path(log).read_text(errors="replace").splitlines():
        if ln.startswith("#info a1_bench_options "):
            return ln[len("#info a1_bench_options "):].strip()
    return None


def case_row(d):
    air, exch = d.get("burst_air_ms", 0.0), d.get("exchange_ms", 0.0)
    w, la = d.get("worker", {}), d.get("latency_s", {})
    wall = (w.get("decode_wall_ms") or {}).get("mean", 0.0)
    return dict(case=d["case"], pass_=d["_pass"], block=d.get("block"), scan_ms=d.get("scan_ms"), air_ms=air, exchange_ms=exch,
                burst_frac=air / exch if exch else 0.0, exchanges=d.get("exchanges"), stream_s=d.get("stream_s"),
                load_core={k: float(v) for k, v in d.get("load_core", {}).items()}, rt_second_max=d.get("rt_second_max"),
                rt_second=d.get("rt_second", {}), decode_frac=d.get("decode_frac"), idle_frac=d.get("idle_frac"), verdict=d.get("a1_verdict"),
                data_ok=d.get("decoded", {}).get("data_ok"), data_sent=d.get("decoded", {}).get("data_sent"),
                hand_over_ms=(1e3 * la.get("data_mean", 0.0) - wall) if d["case"] != "idle" else None,
                on_air=d["case"] != "idle" and air > ON_AIR_FACTOR * (d.get("scan_ms") or 0.0),
                decode_cpu_ms=(w.get("decode_cpu_ms") or {}).get("mean"), io_late_max_ms=d.get("io", {}).get("max_late_ms"),
                lag_max_s=d.get("lag_s", {}).get("max"))


def summary(log, label=""):
    rs = [case_row(d) for d in rows(log)]
    if not rs:
        raise SystemExit(f"{log}: no RESULT lines")
    cores = sorted({c for r in rs for c in r["load_core"]})
    hand = [r["hand_over_ms"] for r in rs if r["on_air"]]
    out = dict(label=label, log=str(log), options=options(log), results=len(rs), passes=max(r["pass_"] for r in rs),
               rt_second_max=max(r["rt_second_max"] or 0.0 for r in rs), rt_second_max_case=max(rs, key=lambda r: r["rt_second_max"] or 0.0)["case"],
               a1_limit=A1_LIMIT, all_pass=all(r["verdict"] == "PASS" for r in rs),
               core_load_max={c: max(r["load_core"].get(c, 0.0) for r in rs) for c in cores},
               core_load_mean={c: float(np.mean([r["load_core"].get(c, 0.0) for r in rs])) for c in cores},
               decode_frac_max=max(r["decode_frac"] or 0.0 for r in rs), decode_frac_mean=float(np.mean([r["decode_frac"] or 0.0 for r in rs if r["case"] != "idle"] or [0.0])),
               idle_frac_max=max(r["idle_frac"] or 0.0 for r in rs),
               occupancy="100 % (exchanges back to back: burst + 14.2 ms turn-around + 39.05 ms ACK slot)",
               burst_frac_range=[min((r["burst_frac"] for r in rs if r["case"] != "idle"), default=0.0),
                                 max((r["burst_frac"] for r in rs if r["case"] != "idle"), default=0.0)],
               data_ok=sum(r["data_ok"] or 0 for r in rs), data_sent=sum(r["data_sent"] or 0 for r in rs),
               hand_over_ms_mean=float(np.mean(hand)) if hand else None, hand_over_ms_range=[float(min(hand)), float(max(hand))] if hand else None,
               hand_over_cases=len(hand), io_late_max_ms=max(r["io_late_max_ms"] or 0.0 for r in rs), lag_max_s=max(r["lag_max_s"] or 0.0 for r in rs),
               cases=rs)
    return out


def per_case(s):
    """case -> (max rt second, mean decode cpu ms, max core loads) over the passes."""
    m = {}
    for r in s["cases"]:
        e = m.setdefault(r["case"], dict(rt=0.0, cpu=[], c2=0.0, c3=0.0))
        e["rt"] = max(e["rt"], r["rt_second_max"] or 0.0)
        if r["decode_cpu_ms"]:
            e["cpu"].append(r["decode_cpu_ms"])
        e["c2"] = max(e["c2"], r["load_core"].get("2", 0.0))
        e["c3"] = max(e["c3"], r["load_core"].get("3", 0.0))
    return m


def compare_md(a, b, la, lb):
    pa, pb = per_case(a), per_case(b)
    L = [f"| case | rt-s max {la} | rt-s max {lb} | decode CPU ms {la} | decode CPU ms {lb} | diff ms | core 2 {la} / {lb} | core 3 {la} / {lb} |",
         "|---|---|---|---|---|---|---|---|"]
    for c in pa:
        if c not in pb:
            continue
        ca = float(np.mean(pa[c]["cpu"])) if pa[c]["cpu"] else 0.0
        cb = float(np.mean(pb[c]["cpu"])) if pb[c]["cpu"] else 0.0
        L.append(f"| {c} | {pa[c]['rt']:.3f} | {pb[c]['rt']:.3f} | {ca:.2f} | {cb:.2f} | {cb - ca:+.2f} | {pa[c]['c2']:.3f} / {pb[c]['c2']:.3f} | "
                 f"{pa[c]['c3']:.3f} / {pb[c]['c3']:.3f} |")
    L.append("")
    L.append(f"Highest second: {la} {a['rt_second_max']:.3f} ({a['rt_second_max_case']}), {lb} {b['rt_second_max']:.3f} ({b['rt_second_max_case']}); limit {A1_LIMIT}.")
    return "\n".join(L)


def brief(s):
    keep = {k: v for k, v in s.items() if k != "cases"}
    return keep


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("summary", "compare"))
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--label", default="")
    ap.add_argument("--labels", default="A,B")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "summary":
        s = brief(summary(a.logs[0], a.label))
        txt = json.dumps(s, indent=1)
    else:
        la, lb = a.labels.split(",")
        txt = compare_md(summary(a.logs[0], la), summary(a.logs[1], lb), la, lb)
    if a.out:
        Path(a.out).write_text(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
