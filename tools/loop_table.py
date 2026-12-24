#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Goodput table of the two-modem IQ loop test (task 0086 items D.6 / F.2): measured end-to-end goodput of a file transfer through the unchanged link
layer and two C++ modems (sim/iqloop), against the link layer's exchange model (tnc.radiolink ChannelEnv, model=True) of the same case.

Writes analysis/results/loop_0086/table.md and table.json. A later run prints and records the difference to the previous table.json (same row keys).
Table 1: scenario x Es/N0 x rate policy x file size at the present receiver (scan 100 ms, 4096-sample blocks). Table 2: the same transfers at
scan 100 / 4096 against scan 10 / 1024 (option A of analysis/results/scan_wait_0081; its model: +0.4 to +8.7 kbit/s per cell).

Run the harness checks first (`python3 -m pytest tests/test_iqloop_0086.py`, `-m slow` for the 100 kB ladder); a table is only valid with them passing.
Default: about 50 transfers + their model runs, a few minutes with --jobs 2. A larger run (more seeds per row, the 1 MB size, the 192 kS/s chip,
the host reading of the time-out): `--seeds 8 --sizes 10000,100000,1000000 --extra` on sim-box (`--jobs 54`), the owner's / parent's decision.
"""
import argparse
import json
import os
import subprocess
import sys
import time

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from modem import fec, parallel                     # noqa: E402
from sim.iqloop import timing                      # noqa: E402
from sim.iqloop.chip import ChipParams             # noqa: E402
from sim.iqloop.run import DEFAULTS, case_hw, run_transfer  # noqa: E402
from tnc import hwprofile                          # noqa: E402
from analysis import loop_decomp_0088 as decomp    # noqa: E402

OUT = os.path.join(REPO, "analysis", "results", "loop_0086")
POINTS = (("AWGN", 15.0), ("AWGN", 30.0), ("ALPINE", 20.0), ("ALPINE", 30.0), ("STRESS", 25.0), ("STRESS", 35.0))
SIZES = (10_000, 100_000)


def fixed_mode(esn0):
    """The 'fixed' policy's (mode, rate): one mode per Es/N0 band, chosen by hand (not tuned): QPSK 3/4 below 20 dB, 16-QAM 3/4 below 28 dB, else
    64-QAM 3/4, all at 28.3 ksym/s."""
    return (2, 0) if esn0 < 20 else (6, 0) if esn0 < 28 else (9, 0)


def cases(seeds, sizes, scan_variants=False, scenarios=None, policies=("auto", "fixed"), channel="attempt", fd_hz=0.0, scan1=None):
    out = []
    for scen, es in POINTS:
        if scenarios and scen not in scenarios:
            continue
        for pol in policies:
            for size in sizes:
                for seed in seeds:
                    c = dict(scenario=scen, esn0_db=es, policy=pol, size=size, seed=seed)
                    if channel != "attempt":
                        c.update(channel=channel, fd_hz=fd_hz)
                    if pol == "fixed":
                        c["mode"], c["rate"] = fixed_mode(es)
                    out.append(c)
    if scan_variants:
        out = [dict(c, scan_ms=10.0, block=1024) for c in out if c["policy"] == "auto"]
    elif scan1 is not None:         # task 0091 H.4: table 1 at another scan / block (the product's 10 / 4096); the row keys carry it
        out = [dict(c, scan_ms=scan1[0], block=scan1[1]) for c in out]
    return out


def key(c):
    k = f"{c['scenario']}|{c['esn0_db']:g}|{c['policy']}|{c['size']}|{c.get('scan_ms', 100.0):g}/{c.get('block', 4096)}|{c['seed']}"
    if c.get("channel", "attempt") != "attempt":          # task 0088 B.3: the time-varying channel rows (the 0086 / 0087 keys unchanged)
        k += f"|{c['channel']}@{c['fd_hz']:g}Hz"
    return k


def one(c):
    """One case: the IQ transfer and the model transfer; the summary row (no per-attempt log)."""
    t = time.time()
    iq = run_transfer(c)
    mo = run_transfer(dict(c, model=True))
    log = iq["iq"]["log"]
    cnt = iq["iq"]["counts"]
    data = [r for r in log if not r["probe"] and r.get("t_end_rx") is not None]
    probes = [r for r in log if r["probe"]]

    def mean_ms(vals):
        vals = [v for v in vals if v is not None]
        return round(1e3 * float(np.mean(vals)), 1) if vals else None
    hw = case_hw(dict(DEFAULTS, **c))
    atts = None
    if c.get("attempt_log"):            # task 0097 D.5: [direction, seq, mode, rate, codewords, header ok, ACK ok, late, codewords lost, tries, air time of the first sample, probe, burst duration, ACK time-out], by air time
        atts = [[r["dir"], r["seq"], r["mode"], r["rate"], r["ncw"], int(bool(r["hdr"])), int(bool(r["ack"])), int(bool(r["late"])), r["cw_lost"], r["tries"], round(r["t_air"], 6),
                 int(bool(r["probe"])), round(r["d"], 6), round(r["t_out"], 6),
                 None if r.get("late_margin_s") is None else round(r["late_margin_s"], 6), int(bool(r.get("late_py")))] for r in sorted(log, key=lambda r: r["t_air"])]
    return dict(
        attempts=atts, key=key(c), case={k: v for k, v in c.items() if k != "attempt_log"}, ok=iq["ok"], goodput=round(iq["goodput_kbps"], 2), seconds=round(iq["seconds"], 3),
        confirmed_bytes=iq.get("confirmed_bytes"),       # task 0088 B.3: progress of a transfer that hit max_s
        delivered_kbps=round((c["size"] if iq["ok"] else (iq.get("confirmed_bytes") or 0)) * 8 / iq["seconds"] / 1e3, 3) if iq["seconds"] > 0 else 0.0,
        model_ok=mo["ok"], model_goodput=round(mo["goodput_kbps"], 2), model_retries=mo["model_bursts"]["retries"],
        diff=round(iq["goodput_kbps"] - mo["goodput_kbps"], 2),
        bursts=sum(1 for r in log if not r["probe"]), probes=len(probes), cw_lost=cnt.get("cw_lost", 0),
        retries=iq["link_a"]["retries"] + iq["link_b"]["retries"], gave_up=iq["link_a"]["gave_up"] + iq["link_b"]["gave_up"],
        timeouts=cnt.get("not_decoded_before_timeout", 0) + cnt.get("ack_not_found", 0) + cnt.get("ack_not_detected_by_timeout", 0) + cnt.get("ack_late", 0),
        ack_late=cnt.get("ack_late", 0), probe_late=sum(1 for r in probes if r["late"]), rx_not_in_time=cnt.get("not_decoded_before_timeout", 0),
        wait_ms=mean_ms([r["t_done"] - r["t_end_rx"] for r in data]),                       # burst end in the RX stream -> chain result
        dec_ms=mean_ms([r["t_decoded"] - r["t_done"] for r in data]),                       # decode time model
        ack_end_ms=mean_ms([(r["r_ret"] + hw.ack_s) if r.get("r_ret") is not None else None for r in data]),   # burst end -> ACK end at the sender
        post_ms=mean_ms([r.get("post") for r in data if r.get("ack")]),                    # sender's ACK detection beyond run_exchange's slot
        conflicts=iq["iq"]["conflicts"], xcounts={k: v for k, v in cnt.items() if k.startswith(("late_verdict", "cpp_"))}, findings={k: v for k, v in cnt.items() if k.startswith("finding")},
        modes=iq["iq"]["modes"], wall_s=round(time.time() - t, 1),
        fade_db=[r["fade_db"] for r in log if r.get("fade_db") is not None and not r["probe"]] or None,
        decomp=decomp.decompose(log, hw, iq["t_create"], iq["t_create"] + iq["seconds"]) if iq["ok"] else None)


def git_commit():
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "sim/iqloop", "cpp/tools", "tnc", "tools/loop_table.py"], cwd=REPO,
                               capture_output=True, text=True).stdout.strip()
        return h + ("+dirty" if dirty else "")
    except OSError:
        return "unknown"


def fmt(v, nd=1):
    return "-" if v is None else f"{v:.{nd}f}" if isinstance(v, float) else str(v)


def table1_md(rows, prev):
    hdr = ("| scenario | Es/N0 dB | policy | size B | seed | ok | goodput kbit/s | model kbit/s | diff kbit/s | prev diff | data bursts / probes | cw lost | "
           "retries (model) | time-outs: RX late / ACK late (probe) | wait ms | decode ms | ACK end ms | ACK detect ms | conflicts |")
    out = [hdr, "|" + "---|" * (hdr.count("|") - 1)]
    for r in rows:
        c = r["case"]
        p = prev.get(r["key"])
        pd = "-" if p is None else f"{r['goodput'] - p['goodput']:+.2f}"
        out.append(f"| {c['scenario']} | {c['esn0_db']:g} | {c['policy'] if c['policy'] == 'auto' else 'fixed ' + fec.MODES[c['mode']]['name']} | "
                   f"{c['size']} | {c['seed']} | {'yes' if r['ok'] else '**no**'} | {r['goodput']:.2f} | {r['model_goodput']:.2f} | {r['diff']:+.2f} | {pd} | "
                   f"{r['bursts']} / {r['probes']} | {r['cw_lost']} | {r['retries']} ({r['model_retries']}) | {r['rx_not_in_time']} / {r['ack_late']} ({r['probe_late']}) | "
                   f"{fmt(r['wait_ms'])} | {fmt(r['dec_ms'])} | {fmt(r['ack_end_ms'])} | {fmt(r['post_ms'])} | {r['conflicts'] or ''} |")
    return out


def table2_md(base, fast, base_label="100 / 4096"):
    by = {k.rsplit("|", 2)[0] + "|" + k.rsplit("|", 1)[1]: r for k, r in ((r["key"], r) for r in base)}
    b = base_label
    out = [f"| scenario | Es/N0 dB | size B | seed | {b} kbit/s | 10 / 1024 kbit/s | gain kbit/s | retries {b} -> 10 / 1024 | time-outs {b} -> 10 / 1024 | "
           f"wait ms {b} -> 10 / 1024 |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    gains = []
    for f in fast:
        k = f["key"].rsplit("|", 2)[0] + "|" + f["key"].rsplit("|", 1)[1]
        b = by.get(k)
        if b is None:
            continue
        c = f["case"]
        g = f["goodput"] - b["goodput"]
        gains.append(g)
        out.append(f"| {c['scenario']} | {c['esn0_db']:g} | {c['size']} | {c['seed']} | {b['goodput']:.2f} | {f['goodput']:.2f} | {g:+.2f} | "
                   f"{b['retries']} -> {f['retries']} | {b['timeouts']} -> {f['timeouts']} | {fmt(b['wait_ms'])} -> {fmt(f['wait_ms'])} |")
    return out, gains


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parallel.add_jobs_argument(ap)
    ap.add_argument("--seeds", type=int, default=1, help="seeds per row (default 1)")
    ap.add_argument("--sizes", default=",".join(str(s) for s in SIZES))
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--no-scan-table", action="store_true", help="skip table 2 (scan 10 / 1024)")
    ap.add_argument("--scenarios", default="", help="comma list of scenarios to run (default: all of POINTS)")
    ap.add_argument("--policies", default="auto,fixed", help="rate policies of table 1 (default auto,fixed)")
    ap.add_argument("--channel", default="attempt", choices=("attempt", "varying", "varying_norm"),
                    help="attempt: one draw per attempt (default, tasks 0086 / 0087); varying(_norm): one channel_emu realisation per transfer (task 0088 B.3)")
    ap.add_argument("--fd-hz", type=float, default=1.0, help="Doppler of the time-varying channel (default 1 Hz)")
    ap.add_argument("--max-s", type=float, default=None, help="virtual seconds before a transfer gives up (default: run.DEFAULTS max_s, 900)")
    ap.add_argument("--rx-filter-delay-ms", type=float, default=None,
                    help="task 0089 C.1: the chip's RX filter delay of both stations in ms (sim.iqloop ChipParams.rx_filter_delay_s; default: the "
                         "ChipParams default, the H3-era 7 ms; not given = the cases are unchanged, bit-identical)")
    ap.add_argument("--tx-filter-delay-ms", type=float, default=None, help="the same for the TX filter delay (ChipParams default 0)")
    ap.add_argument("--hw", default=None, help="task 0091 H.2: hardware profile preset of both stations (default: run.DEFAULTS hw = hwprofile.PRODUCT_PRESET, the product `pi4_hat150` since task 0094; runs before task 0094 that gave no --hw used pi4_batch_neon: pass `--hw pi4_batch_neon` to reproduce them, docs/hardware/hw-profiles.md; the row keys stay the same)")
    ap.add_argument("--ack-margin-ms", type=float, default=None,
                    help="task 0094 B: the absolute margin m of the sender's time-out (`ack_ready_margin_s`) of both stations, in ms (default: the profile's); "
                         "the row keys stay the same")
    ap.add_argument("--decode", default=None, choices=timing.NAMES,
                    help="task 0091 H.4: decode-time model of the loop (default: run.DEFAULTS decode, pi; pi_v3b = the Pi fit of the receiver with V3b on)")
    ap.add_argument("--table1-scan", default="100/4096",
                    help="task 0091 H.4: scan ms / block samples of table 1 (default 100/4096; the product since update 78: 10/4096)")
    ap.add_argument("--phantom-acks", action="store_true", help="task 0096: reproduce the harness of 0086-0095 (an ACK on the air even where the layer's decision is not to answer; counted as finding_layer_no_ack)")
    ap.add_argument("--exchange", default="python", choices=("python", "cpp"),
                    help="task 0097 D.5: python = tnc.radio_ack.run_exchange (the default, the published tables); cpp = the sender's side of the exchange runs in the sender's BurstTransceiver")
    ap.add_argument("--noise", default="feed", choices=("feed", "per_sample"),
                    help="task 0098 F.2: feed = the receiver noise drawn per feed segment (the published tables); per_sample = drawn per absolute device-sample block from the seed (independent of the feed cuts)")
    ap.add_argument("--feed-split", action="store_true", help="task 0098 F.1: the feeds of a stream end at the next sample at which the station's TX path has something to do (C++ exchange)")
    ap.add_argument("--attempt-log", action="store_true", help="task 0097 D.5: also write OUT/attempts.json.gz, one compact record per transmission of every transfer (not in table.json)")
    ap.add_argument("--prev", default=None, help="the table.json to compare with (default: OUT/table.json), e.g. the published table when --out is new")
    a = ap.parse_args(argv)
    seeds = list(range(1, a.seeds + 1))
    sizes = [int(s) for s in a.sizes.split(",")]
    kw = dict(scenarios=[x for x in a.scenarios.split(",") if x], policies=tuple(x for x in a.policies.split(",") if x), channel=a.channel, fd_hz=a.fd_hz)
    sc, bl = a.table1_scan.split("/")
    scan1 = (float(sc), int(bl))
    c1 = cases(seeds, sizes, scan1=None if scan1 == (100.0, 4096) else scan1, **kw)
    c2 = [] if a.no_scan_table else cases(seeds, sizes, scan_variants=True, **kw)
    if a.max_s:
        for c in c1 + c2:
            c["max_s"] = a.max_s
    chip_kw = {}
    if a.rx_filter_delay_ms is not None:
        chip_kw["rx_filter_delay_s"] = a.rx_filter_delay_ms * 1e-3
    if a.tx_filter_delay_ms is not None:
        chip_kw["tx_filter_delay_s"] = a.tx_filter_delay_ms * 1e-3
    if chip_kw:                     # the row keys stay those of the default table: the comparison with --prev is per row
        for c in c1 + c2:
            c["chip"] = dict(chip_kw)
    if a.hw:
        hwprofile.load(a.hw)
        for c in c1 + c2:
            c["hw"] = a.hw
    if a.ack_margin_ms is not None:
        for c in c1 + c2:
            c["ack_margin_ms"] = a.ack_margin_ms
    if a.decode:
        for c in c1 + c2:
            c["decode"] = a.decode
    if a.phantom_acks:
        for c in c1 + c2:
            c["phantom_acks"] = True
    if a.exchange != "python":          # the row keys stay the same: the comparison is per row; a python table keeps its cases unchanged (bit-identical)
        for c in c1 + c2:
            c["exchange"] = a.exchange
    if a.noise != "feed":
        for c in c1 + c2:
            c["noise"] = a.noise
    if a.feed_split:
        for c in c1 + c2:
            c["feed_split"] = True
    if a.attempt_log:
        for c in c1 + c2:
            c["attempt_log"] = True
    t0 = time.time()
    res = parallel.pmap(one, c1 + c2, jobs=a.jobs)
    r1, r2 = res[:len(c1)], res[len(c1):]
    os.makedirs(a.out, exist_ok=True)
    if a.attempt_log:
        import gzip
        with gzip.open(os.path.join(a.out, "attempts.json.gz"), "wt") as f:
            json.dump({r["key"]: r["attempts"] for r in r1 + r2}, f)
    for r in r1 + r2:
        r.pop("attempts", None)
    pj = os.path.join(a.out, "table.json")
    pp = a.prev or pj
    prev = {}
    if os.path.exists(pp):
        with open(pp) as f:
            prev = {r["key"]: r for r in json.load(f).get("rows", [])}
    chip = ChipParams(**chip_kw)
    dec = timing.load(a.decode or DEFAULTS["decode"])
    hw = case_hw(dict(DEFAULTS, hw=a.hw or DEFAULTS["hw"], ack_margin_ms=a.ack_margin_ms))
    head = dict(commit=git_commit(), date=time.strftime("%Y-%m-%d %H:%M"), seeds=seeds, sizes=sizes, jobs=a.jobs, wall_s=round(time.time() - t0, 1),
                hw=hw.name, ack_margin_ms=hw.ack_margin_total_s * 1e3, chip=chip.notes(), decode=dec.describe() if hasattr(dec, "describe") else f"{dec.name} (decode_model_pi_0079 / pi_checks_0091 fit + pi_profile_0080 parts)",
                ack_rule="stream (the time-out in stream time: an ACK whose end reaches the sender's stream before the time-out counts)",
                channel=a.channel, fd_hz=a.fd_hz if a.channel != "attempt" else None,
                fixed_modes={f"{es:g}": fec.MODES[fixed_mode(es)[0]]["name"] for _, es in POINTS})
    lines = ["<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->",
             "# Two-modem IQ loop: goodput table (task 0086 D.6 / F.2)", "",
             f"Made by `tools/loop_table.py` (commit {head['commit']}, {head['date']}, {len(res)} transfers + their model runs, {head['wall_s']} s wall with "
             f"--jobs {a.jobs}). Seeds {seeds} (one transfer per row and seed; the run is deterministic per seed). Nothing transmitted.", "",
             "**Assumptions** (defaults; none tuned):",
             f"- Hardware profile of both stations `{hw.name}` (time-outs, ACK slot, decode model of the link layer); decode time of the loop `{dec.name}`: the Pi "
             "NEON fit of task 0079 (`pi_v3b`: the V3b-on fit of task 0091) plus the I/O parts of pi_profile_0080; header-only bursts (ACK, probe) decode in c0 (assumption).",
             *[f"- Chip: {n}." for n in chip.notes()],
             "- TX rate adapter: the tools' resampler proxy (the library has none); RX: the library adapter of the chain.",
             "- Sender time-out in stream time (`ack_rule` stream): an ACK whose end lies in the sender's stream before the time-out counts; the sender's "
             "next step waits for its detection (column ACK detect). One exchange at a time, no third station, the channel idle for listen-before-talk.",
             ("- Channel per attempt (`sim/cmp.py` draw_channel / apply_channel, the same draw for the data and its ACK)" if a.channel == "attempt" else
              f"- Channel `{a.channel}` (task 0088 B.3): one `sounder/channel_emu.py` realisation per transfer, Doppler {a.fd_hz:g} Hz, read at the air "
              "time of every sample (data and ACK)" + (", total tap power normalised to 1 at every instant" if a.channel == "varying_norm" else
                                                       ", Rayleigh power fades (unit mean)")) + ", AWGN at the stated Es/N0 of a "
             "28.3 ksym/s payload at constant TX power. The model column runs the same transfer on ChannelEnv (AWGN PER tables at the same SNR, no "
             "multipath): for ALPINE / STRESS the model has no fading, so its goodput is an upper reference there.",
             f"- 'fixed' policy modes by Es/N0: {head['fixed_modes']}. 'auto' = the link's rate controller (the native profile's default).",
             "- Late decodes (after the sender's time-out) are not handed to the link layer (the receiver would hold a duplicate).", "",
             "Columns: wait = burst end in the receive stream -> chain result (scan wait, look-ahead, hand-over, block); decode = decode-time model; ACK "
             "end = data burst end -> ACK end in the sender's stream; ACK detect = the sender's ACK detection beyond run_exchange's slot (stream reading). "
             "Time-outs: data not decoded before the sender's time-out / ACK ended after the time-out (of them probes).", "",
             f"## Table 1: receiver at scan {scan1[0]:g} ms, {scan1[1]}-sample blocks", ""]
    lines += table1_md(r1, prev)
    if r2:
        t2, gains = table2_md(r1, r2, f"{scan1[0]:g} / {scan1[1]}")
        lines += ["", f"## Table 2: scan {scan1[0]:g} / {scan1[1]} against scan 10 / 1024 (policy auto)", "",
                  "Model of analysis/results/scan_wait_0081 (option A): +0.4 to +8.7 kbit/s per cell (conservative, stream reading). Option C (no hand-over "
                  "margin) is not run.", ""] + t2
        if gains:
            lines += ["", f"Measured gain: min {min(gains):+.2f}, median {float(np.median(gains)):+.2f}, max {max(gains):+.2f} kbit/s."]
    if prev:
        d = [r["goodput"] - prev[r["key"]]["goodput"] for r in r1 + r2 if r["key"] in prev]
        if d:
            lines += ["", f"Against the previous table ({len(d)} common rows{'' if pp == pj else ', ' + os.path.relpath(pp, REPO)}): goodput difference "
                      f"min {min(d):+.2f}, max {max(d):+.2f} kbit/s."]
            if a.prev:              # per row (task 0089 C.1: the measured filter delay against the 7 ms table)
                lines += ["", "| row | previous kbit/s | this run kbit/s | difference |", "|---|---|---|---|"]
                lines += [f"| {r['key']} | {prev[r['key']]['goodput']:.2f} | {r['goodput']:.2f} | {r['goodput'] - prev[r['key']]['goodput']:+.2f} |"
                          for r in r1 + r2 if r["key"] in prev]
            print(f"against the previous table: {len(d)} rows, goodput difference min {min(d):+.2f} max {max(d):+.2f} kbit/s")
    with open(os.path.join(a.out, "table.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    with open(pj, "w") as f:
        json.dump(dict(head=head, rows=r1 + r2), f, indent=1, default=str)
        f.write("\n")
    print("\n".join(lines[-len(r1) - 12:]))
    print(f"wrote {a.out}/table.md, table.json ({head['wall_s']} s)")


if __name__ == "__main__":
    main()
