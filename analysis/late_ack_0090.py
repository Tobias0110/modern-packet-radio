#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 R3: why more ACKs come late with 1024-sample RX blocks than with 4096 (analysis only, no receiver change).

Per-attempt records of the two-modem IQ loop (sim/iqloop, receiver and link unchanged) at the knob settings of task 0089 B.3 in the same seeds, and the
statistics that name the mechanism: burst end in the receiver's stream -> result known (done_dev, the end of the block whose processing produced it) split by
burst class (short control bursts of about 40 ms against long data bursts), the ACK time-out margin, and the block phase of the burst end.

    python3 analysis/late_ack_0090.py run   --out analysis/results/late_ack_0090 --jobs 4 [--size 1000000] [--seeds 1 2 3 4] [--knobs 10:1024 10:4096 100:1024]
    python3 analysis/late_ack_0090.py stats --out analysis/results/late_ack_0090           # table.md / stats.json from raw.json
    python3 analysis/late_ack_0090.py sweep --out ... --jobs 4                              # synthetic: decode-time inflation / burst phase (see the report)
"""
import argparse
import json
import os
import sys

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from modem import parallel                    # noqa: E402
from sim.iqloop.run import run_transfer       # noqa: E402

KEYS = ("dir", "probe", "n_send", "mode", "rate", "ncw", "d", "t", "t_end_rx", "t_done", "t_decoded", "t_req", "t_ack_air", "r_ret", "r_used", "t_out", "late",
        "ack", "post", "t_ack_det", "t_ack_end_obs", "tries", "hdr", "seq")
SHORT_S = 0.06      # burst air time below this: a short control burst (the 20-byte QPSK / mode-10 bursts of the file protocol)


def _patched_find(orig):
    """The harness' `_find` takes the first event of the burst whatever its status; a HEADER_FAILED of an early duplicate candidate then counts as the
    burst's verdict although the chain decodes the burst by its second candidate one block later. This variant ignores HEADER_FAILED (an 'unfinished'
    result, host.unfinished) when it looks for the burst's result: what a consumer that waits for a final result would see. Used only by the experiment."""
    def _find(self, stn, first, end, limit, want):
        return orig(self, stn, first, end, limit, lambda e: want(e) and e.status != "HEADER_FAILED")
    return _find


def one(c):
    from sim.iqloop import medium
    final_only = c.pop("final_only", False)
    orig = medium.IqEnv._find
    if final_only:
        medium.IqEnv._find = _patched_find(orig)
    try:
        return _one(c, final_only)
    finally:
        medium.IqEnv._find = orig


def _one(c, final_only):
    r = run_transfer(c)
    log = [{k: r_.get(k) for k in KEYS} for r_ in r["iq"]["log"]]
    for x in log:
        for k, v in list(x.items()):
            if isinstance(v, float):
                x[k] = round(v, 6)
    return dict(case={k: c[k] for k in ("scenario", "esn0_db", "size", "seed", "scan_ms", "block")} | dict(final_only=final_only), ok=r["ok"], seconds=round(r["seconds"], 3),
                counts=r["iq"]["counts"], retries=r["link_a"]["retries"] + r["link_b"]["retries"], log=log, device_rate=r["chip"]["device_rate"])


def cmd_run(a):
    cases = []
    for k in a.knobs:
        scan, block = k.split(":")
        for seed in a.seeds:
            cases.append(dict(scenario="AWGN", esn0_db=30.0, policy="auto", size=a.size, seed=seed, scan_ms=float(scan), block=int(block), final_only=a.final_only))
    rows = parallel.pmap(one, cases, jobs=a.jobs)
    os.makedirs(a.out, exist_ok=True)
    json.dump(rows, open(os.path.join(a.out, a.name), "w"))
    print(len(rows), "runs ->", os.path.join(a.out, a.name))


def pct(v, q):
    return float(np.percentile(v, q)) if len(v) else float("nan")


def stats_of(rows):
    out = {}
    for r in rows:
        k = f"{r['case']['scan_ms']:g}/{r['case']['block']}" + ("/final" if r["case"].get("final_only") else "")
        out.setdefault(k, []).append(r)
    res = {}
    for k, rs in out.items():
        recs = [dict(x, seed=r["case"]["seed"], fs=r["device_rate"], block=r["case"]["block"]) for r in rs for x in r["log"]]
        d = {}
        for cls, sel in (("short", lambda x: x["d"] < SHORT_S), ("long", lambda x: x["d"] >= SHORT_S)):
            xs = [x for x in recs if sel(x) and not x["probe"]]
            known = [x for x in xs if x["t_end_rx"] is not None]
            wait = [(x["t_done"] - x["t_end_rx"]) * 1e3 for x in known]
            late = [x for x in xs if x["late"]]
            ret = [x["r_ret"] * 1e3 for x in known if x["r_ret"] is not None]
            ph = [((x["t_end_rx"] * x["fs"]) % x["block"]) / x["block"] for x in known]
            d[cls] = dict(n=len(xs), n_late=len(late), late_frac=len(late) / max(1, len(xs)), n_unanswered=sum(1 for x in xs if not x["ack"] and not x["late"]),
                          wait_mean=float(np.mean(wait)) if wait else None, wait_p50=pct(wait, 50), wait_p90=pct(wait, 90), wait_max=max(wait) if wait else None,
                          wait_min=min(wait) if wait else None, ret_mean=float(np.mean(ret)) if ret else None, ret_p90=pct(ret, 90),
                          tout_mean=float(np.mean([x["t_out"] * 1e3 for x in xs])) if xs else None,
                          late_ret_mean=float(np.mean([x["r_ret"] * 1e3 for x in late if x["r_ret"] is not None])) if late else None,
                          phase_late_mean=float(np.mean([((x["t_end_rx"] * x["fs"]) % x["block"]) / x["block"] for x in late if x["t_end_rx"] is not None])) if late else None)
        d["runs"] = len(rs)
        d["seconds_mean"] = float(np.mean([r["seconds"] for r in rs]))
        d["retries_mean"] = float(np.mean([r["retries"] for r in rs]))
        d["late_total_mean"] = float(np.mean([sum(1 for x in r["log"] if x["late"]) for r in rs]))
        res[k] = d
    return res


def cmd_stats(a):
    rows = json.load(open(os.path.join(a.out, a.name)))
    res = stats_of(rows)
    json.dump(res, open(os.path.join(a.out, "stats_" + os.path.splitext(a.name)[0] + ".json"), "w"), indent=1)
    for k, d in res.items():
        print(k, "runs", d["runs"], "s", round(d["seconds_mean"], 1), "retries", d["retries_mean"], "late", d["late_total_mean"])
        for cls in ("short", "long"):
            print("   ", cls, {kk: (round(v, 3) if isinstance(v, float) else v) for kk, v in d[cls].items()})


# ---------------------------------------------------------------------------------------------------------------- phase sweep (R3 experiment)
def phase_one(args):
    """One modem_server (scan, block): data bursts of one kind placed at block phases 0 .. 1 in AWGN (Es/N0 esn0, random CFO / SCO of the loop's chip model);
    for each: the events of the burst (status, start, done_dev) and the position of the burst end."""
    from sim.iqloop import chip as CH
    from sim.iqloop.server import ModemServer
    scan, block, kind, n_phase, reps, esn0, seed, decode_ms = args
    p = CH.ChipParams()
    rng = np.random.default_rng(seed)
    srv = ModemServer(None, p.device_rate, block, scan)
    st = CH.RxStream(srv, CH.noise_sigma2(esn0, p.device_rate), np.random.default_rng(seed + 1), chunk=block)
    ks = dict(long=dict(n=7936, mode=10, rate=0), short=dict(n=20, mode=10, rate=0))[kind]
    out = []
    try:
        for rep in range(reps):
            for i in range(n_phase):
                h = dict(type=0, source="OE3AAA", dest=0x1234, seq=(rep * n_phase + i) & 0xFFFF, sinr=255, src_ssid=0, mode=ks["mode"], rate=ks["rate"])
                iq, _, n_core = srv.tx_burst(h, bytes(rng.integers(0, 256, ks["n"], dtype=np.uint8)), True)
                clk_t, clk_r = CH.StationClock.draw(rng, p), CH.StationClock.draw(rng, p)
                first_nat, y = CH.apply_link(iq, None, clk_t, clk_r, 0.0, p, rng)
                base = ((st.fed + int(0.4 * p.device_rate)) // block + 1) * block
                first = st.add(base + int(round(i / n_phase * block)), y)
                end_dev = first + len(y)
                fs = clk_r.fs(p)
                if os.environ.get("LATE_ACK_TRACE"):
                    sys.stderr.write(f"TRIAL {scan} {block} {kind} {rep} {i} first {first} end {end_dev}\n")
                new = st.feed_until(end_dev + int(0.5 * fs))
                ev = [dict(status=e.status, hdr=e.header_ok, type=e.type, start=e.start * srv.down / srv.up - first, end=(e.end * srv.down / srv.up - first) if e.end >= 0 else None,
                           done=e.done_dev - end_dev, seq=e.seq) for e in new]
                out.append(dict(scan=scan, block=block, kind=kind, phase=i / n_phase, rep=rep, burst_len=len(y), ev=ev))
    finally:
        srv.close()
    return out


def cmd_phase(a):
    cases = [(scan, block, kind, a.n_phase, a.reps, a.esn0, 100 + 7 * j, 0) for j, (scan, block) in enumerate(((10.0, 1024), (10.0, 4096), (100.0, 1024), (100.0, 4096)))
             for kind in a.kinds]
    rows = [r for rs in parallel.pmap(phase_one, cases, jobs=a.jobs) for r in rs]
    os.makedirs(a.out, exist_ok=True)
    json.dump(rows, open(os.path.join(a.out, a.name), "w"))
    print(len(rows), "trials")


def cmd_phase_stats(a):
    """Per (scan, block, kind): trials, trials whose first event is HEADER_FAILED (a duplicate candidate decoded first), result delay (done_dev minus burst
    end in the stream, ms) of the final event for single-candidate trials and for the duplicate ones, and the failures by block phase (quarters)."""
    rows = json.load(open(os.path.join(a.out, a.phase_name)))
    out = {}
    for r in rows:
        k = f"{r['scan']:g}/{r['block']}/{r['kind']}"
        out.setdefault(k, []).append(r)
    res = {}
    for k, rs in out.items():
        fs = 150000.0
        bad = [r for r in rs if r["ev"] and r["ev"][0]["status"] == "HEADER_FAILED"]
        ok = [r for r in rs if r["ev"] and r["ev"][0]["status"] != "HEADER_FAILED"]
        dly = lambda L: [r["ev"][-1]["done"] / fs * 1e3 for r in L if r["ev"] and r["ev"][-1]["status"] == "PAYLOAD_DECODED"]    # noqa: E731
        quart = [sum(1 for r in bad if int(r["phase"] * 4) == q) for q in range(4)]
        res[k] = dict(trials=len(rs), first_failed=len(bad), frac=len(bad) / len(rs), no_decode=sum(1 for r in rs if not any(e["status"] == "PAYLOAD_DECODED" for e in r["ev"])),
                      delay_ok_mean=float(np.mean(dly(ok))) if ok else None, delay_ok_max=max(dly(ok)) if ok else None,
                      delay_dup_mean=float(np.mean(dly(bad))) if bad else None, delay_dup_max=max(dly(bad)) if bad else None,
                      hdrfail_done_ms_mean=float(np.mean([r["ev"][0]["done"] / fs * 1e3 for r in bad])) if bad else None,
                      start_err_dev_mean=float(np.mean([r["ev"][0]["start"] for r in bad])) if bad else None, quarters=quart)
    json.dump(res, open(os.path.join(a.out, "phase_stats.json"), "w"), indent=1)
    for k, v in sorted(res.items()):
        print(k, {kk: (round(x, 2) if isinstance(x, float) else x) for kk, x in v.items()})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("run", "stats", "phase", "phase-stats"))
    ap.add_argument("--out", default=os.path.join(REPO, "analysis", "results", "late_ack_0090"))
    ap.add_argument("--name", default="raw.json")
    ap.add_argument("--phase-name", default="phase_raw.json")
    ap.add_argument("--size", type=int, default=1_000_000)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    ap.add_argument("--final-only", action="store_true", help="the loop ignores HEADER_FAILED when it looks for a burst's result (experiment)")
    ap.add_argument("--n-phase", type=int, default=16)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--esn0", type=float, default=30.0)
    ap.add_argument("--kinds", nargs="+", default=["long", "short"])
    ap.add_argument("--knobs", nargs="+", default=["10:1024", "10:4096", "100:1024", "100:4096"])
    parallel.add_jobs_argument(ap)
    a = ap.parse_args()
    {"run": cmd_run, "stats": cmd_stats, "phase": cmd_phase, "phase-stats": cmd_phase_stats}[a.cmd](a)
