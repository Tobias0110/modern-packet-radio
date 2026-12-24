# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft end-to-end goodput: KISS (UI frames, 7875 B blocks, report rounds) against the native profile, on the radio emulator (task 0050; nothing is transmitted).

    python -m apps.filexfer.native_grid [--jobs N] [--seeds 3] [--sizes 100000,1000000,5000000] [--quick] [--out apps/filexfer/results/native_0050]

Per cell (fixed 64-QAM 5/6 or 16-QAM 3/4 at 28.3 ksym/s, or automatic mode; static AWGN or 5 Hz Rayleigh fading; SNR) and file size, the same seeded file goes
from A to B twice on `tnc.radiolink.radio_pair` (aggregation, radio ACK and retries, measured PER tables, the default burst limits and, in automatic mode, the
default rate start b2 + cost + auto, task 0051), virtual clock, jumping from event to event (`nativesim.run_events`):
  kiss    `engine.Node` with UI frames, block = max_frame - 27 (7875 B; 2387 in automatic mode), rounds with POLL and REPORT
  native  `native.NativeNode`, block = max_frame - 11 (7891 B; 2403 in automatic mode), no rounds, the modem's `delivered` result per block
Fixed modes: SNR = the mode's measured 10 % codeword-PER point + the offset of the condition (as the 0044 grid). Automatic mode: SNR in 34 kHz as given.
Goodput = file bits / (time of the verified file at the sender - time the OFFER was queued) on the emulator's clock ("first byte to verified file"; the
program's own clock for the sender starts at ACCEPT: `goodput_from_accept` is that one). `goodput_table_conv` adds the data burst's header time (36.75 ms,
`tnc.airtime.HEADER_S`) per data burst, i.e. what the same run costs in the convention of the docs/tnc-design.md section 3 tables (burst + 90 ms, task 0051).
Burst sizes: the user bytes of every burst the sender's aggregator built (probe bursts excluded).
"""
import argparse
import json
import os
import statistics
import time

from modem.parallel import add_jobs_argument, pmap

MODES = (("64-QAM 5/6", 10), ("16-QAM 3/4", 6))
FIXED_CONDS = (("AWGN +0 dB (10 % PER)", 0.0, 0.0), ("AWGN +1 dB", 1.0, 0.0), ("AWGN +14 dB", 14.0, 0.0), ("fading 5 Hz +4 dB", 4.0, 5.0), ("fading 5 Hz +14 dB", 14.0, 5.0))
AUTO_CONDS = (("AWGN 16 dB", 16.0, 0.0), ("AWGN 22 dB", 22.0, 0.0), ("AWGN 30 dB", 30.0, 0.0), ("fading 5 Hz 22 dB", 22.0, 5.0), ("fading 5 Hz 30 dB", 30.0, 5.0))
SIZES = (100_000, 1_000_000, 5_000_000)
BINS = (0, 1000, 2000, 3000, 4000, 6000, 7937)          # user bytes of a burst


def burst_stats(rec):
    ns = [r[0] for r in rec if not r[4]]
    if not ns:
        return {}
    ns.sort()
    hist = [sum(1 for n in ns if lo <= n < hi) for lo, hi in zip(BINS, BINS[1:])]
    return dict(n=len(ns), mean=statistics.mean(ns), median=ns[len(ns) // 2], p10=ns[len(ns) // 10], p90=ns[(9 * len(ns)) // 10], max=ns[-1],
                frames_mean=statistics.mean(r[1] for r in rec if not r[4]), hist=hist, hist_bins=list(BINS))


def run_one(task):
    """task = (interface, mode or None, snr34, fading_hz, size, seed) -> dict (module level: runs in pool workers)."""
    import tempfile
    import shutil
    from apps.filexfer import measure, nativesim
    from apps.filexfer.engine import Config
    from apps.filexfer.simchannel import virtual_radio_pair
    from tnc import airtime
    iface, mode, snr, fd, size, seed = task
    work = tempfile.mkdtemp(prefix="pmft_grid_")
    try:
        data = measure.test_file(size, seed)
        cfg_a = Config(max_rate=True, limit_s=1e9, auto_accept={"OE3AAA"}, assumed_bps=None)
        cfg_b = Config(auto_accept={"OE3AAA"}, limit_s=1e9)
        if iface == "native":
            clk, a, b = nativesim.native_pair(work, cfg_a, cfg_b, snr_db=snr, fd_hz=fd, mode=mode, rate=0 if mode is not None else None, seed=seed)
            st = [a, b]
        else:
            clk, _med, ka, kb = virtual_radio_pair(work, cfg_a, cfg_b, snr_db=snr, fd_hz=fd, mode=mode, rate=0 if mode is not None else None, seed=seed)
            a, b = nativesim.KissStation(link=ka.link, node=ka.node), nativesim.KissStation(link=kb.link, node=kb.node)
            st = [a, b]
        rec, orig = [], a.link.agg.build

        def build(now, until=None):
            bu = orig(now, until)
            if bu is not None:
                rec.append((bu.n_user, len(bu.frames), bu.opt.mode, bu.air_s, bu.probe))
            return bu
        a.link.agg.build = build
        t_wall = time.time()
        job = a.node.send_bytes(data, "f.bin", "OE3BBB", False)
        used = nativesim.run_events(st, clk, lambda: not job.active, max_s=max(7200.0, size * 8 / 2000.0))
        ok = job.state == "done"
        rx = os.path.join(work, "b")
        got = ok and any(open(os.path.join(rx, n), "rb").read() == data for n in os.listdir(rx) if not n.startswith("."))
        t_total = (job.t_end if job.t_end is not None else used) - job.t_create
        sa, sb = a.link.stats, b.link.stats
        data_bursts = sa["data_bursts"] + sb["data_bursts"]
        return dict(iface=iface, mode=mode, snr34=snr, fd=fd, size=size, seed=seed, state=job.state, verified=bool(got), block=job.block,
                    seconds=t_total, seconds_from_accept=job.elapsed(used), goodput_kbps=size * 8 / t_total / 1e3 if ok else None,
                    goodput_from_accept_kbps=size * 8 / job.elapsed(used) / 1e3 if ok and job.elapsed(used) > 0 else None,
                    goodput_table_conv_kbps=size * 8 / (t_total + data_bursts * airtime.HEADER_S) / 1e3 if ok else None,
                    rounds=job.rounds, retx=job.retx, frames_sent=job.frames_sent, exchanges_a=sa["exchanges"], exchanges_b=sb["exchanges"], data_bursts=data_bursts,
                    ack_bursts=sa["ack_bursts"] + sb["ack_bursts"], radio_retries=sa["retries"], gave_up=sa["gave_up"] + sb["gave_up"],
                    air_s=sa["air_s"] + sb["air_s"], busy=min(1.0, (sa["air_s"] + sb["air_s"]) / t_total), bursts=burst_stats(rec), wall_s=time.time() - t_wall)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return statistics.mean(xs) if xs else None


def build_tasks(sizes, seeds, quick, auto_only=False):
    from analysis.burst_size_study import threshold_snr34
    from modem import fec
    tasks = []
    for name, mode in () if auto_only else MODES:
        thr = threshold_snr34(fec.MODES[mode]["name"], 0)
        for cname, off, fd in FIXED_CONDS[:2] if quick else FIXED_CONDS:
            tasks.append(dict(mode_name=name, mode=mode, cond=cname, snr=thr + off, fd=fd))
    for cname, snr, fd in AUTO_CONDS[:2] if quick else AUTO_CONDS:
        tasks.append(dict(mode_name="automatic", mode=None, cond=cname, snr=snr, fd=fd))
    return [(c, size, seed) for c in tasks for size in sizes for seed in range(1, seeds + 1)]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_jobs_argument(p)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--sizes", default=",".join(str(s) for s in SIZES))
    p.add_argument("--quick", action="store_true", help="two conditions per mode (a smoke test)")
    p.add_argument("--auto-only", action="store_true", help="only the automatic-mode rows (task 0052: the burst-filling block size)")
    p.add_argument("--out", default=os.path.join("apps", "filexfer", "results", "native_0050"))
    a = p.parse_args(argv)
    sizes = [int(x) for x in a.sizes.split(",")]
    cells = build_tasks(sizes, a.seeds, a.quick, a.auto_only)
    jobs = [(i, c, size, seed) for c, size, seed in cells for i in ("kiss", "native")]
    jobs.sort(key=lambda j: -j[2])                      # long runs first: the pool finishes evenly
    t0 = time.time()
    res = pmap(run_one, [(i, c["mode"], c["snr"], c["fd"], size, seed) for i, c, size, seed in jobs], jobs=a.jobs)
    rows = {}
    for (i, c, size, seed), r in zip(jobs, res):
        rows.setdefault((c["mode_name"], c["cond"], size), dict(mode=c["mode_name"], cond=c["cond"], snr34=round(c["snr"], 2), fd=c["fd"], size=size, kiss=[], native=[]))[i].append(r)
    out = []
    for key in sorted(rows, key=lambda k: (k[0] == "automatic", k[0], k[1], k[2])):
        row = rows[key]
        e = dict(mode=row["mode"], cond=row["cond"], snr34=row["snr34"], fading_hz=row["fd"], size=row["size"])
        for i in ("kiss", "native"):
            rs = row[i]
            ok = [r for r in rs if r["state"] == "done" and r["verified"]]
            e[i] = dict(completed=len(ok), runs=len(rs), block=rs[0]["block"], goodput_kbps=mean(r["goodput_kbps"] for r in ok),
                        goodput_from_accept_kbps=mean(r["goodput_from_accept_kbps"] for r in ok), goodput_table_conv_kbps=mean(r["goodput_table_conv_kbps"] for r in ok),
                        seconds=mean(r["seconds"] for r in ok), rounds=mean(r["rounds"] for r in ok), exchanges_a=mean(r["exchanges_a"] for r in ok),
                        exchanges_b=mean(r["exchanges_b"] for r in ok), retx_blocks=mean(r["retx"] for r in ok), radio_retries=mean(r["radio_retries"] for r in ok),
                        busy=mean(r["busy"] for r in ok), bursts={k: mean(r["bursts"].get(k) for r in ok) for k in ("n", "mean", "median", "p10", "p90", "max", "frames_mean")} if ok else {},
                        burst_hist=[mean(r["bursts"]["hist"][j] for r in ok) for j in range(len(BINS) - 1)] if ok else [], runs_detail=[{k: r[k] for k in ("seed", "state", "seconds", "goodput_kbps", "rounds", "retx", "exchanges_a", "exchanges_b")} for r in rs])
        out.append(e)
    os.makedirs(a.out, exist_ok=True)
    meta = dict(seconds=time.time() - t0, seeds=a.seeds, sizes=sizes, bins=list(BINS), runs=len(res))
    with open(os.path.join(a.out, "results.json"), "w") as fh:
        json.dump(dict(meta=meta, cells=out), fh, indent=1)
    lines = ["| mode | condition (SNR34 dB) | file | KISS kbit/s | native kbit/s | native / KISS | KISS rounds | KISS report exchanges | native table-conv. kbit/s | KISS / native burst user bytes (mean) |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    f = lambda x, d=1: "n/a" if x is None else f"{x:.{d}f}"       # noqa: E731
    for e in out:
        k, n = e["kiss"], e["native"]
        lines.append(f"| {e['mode']} | {e['cond']} ({e['snr34']}) | {e['size'] // 1000} kB | {f(k['goodput_kbps'])} ({k['completed']}/{k['runs']}) | {f(n['goodput_kbps'])} ({n['completed']}/{n['runs']}) | "
                     f"{'n/a' if not k['goodput_kbps'] or not n['goodput_kbps'] else f'{n['goodput_kbps'] / k['goodput_kbps']:.3f}'} | {f(k['rounds'], 0)} | {f(k['exchanges_b'], 0)} | "
                     f"{f(n['goodput_table_conv_kbps'])} | {f(k['bursts'].get('mean'), 0)} / {f(n['bursts'].get('mean'), 0)} |")
    with open(os.path.join(a.out, "table.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"{time.time() - t0:.0f} s, {len(res)} runs")
    _plot(out, a.out)


def _plot(out, path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    big = [e for e in out if e["size"] == max(x["size"] for x in out) and e["kiss"]["goodput_kbps"] and e["native"]["goodput_kbps"]]
    fig, ax = plt.subplots(figsize=(10, 4.5))
    x = range(len(big))
    ax.bar([i - 0.2 for i in x], [e["kiss"]["goodput_kbps"] for e in big], 0.4, label="KISS (UI, 7875 B, rounds)")
    ax.bar([i + 0.2 for i in x], [e["native"]["goodput_kbps"] for e in big], 0.4, label="native (delivered per block)")
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{e['mode']}\n{e['cond']}" for e in big], rotation=60, ha="right", fontsize=7)
    ax.set_ylabel(f"goodput, first byte to verified file (kbit/s), {max(e['size'] for e in out) // 1000} kB")
    ax.legend()
    ax.grid(alpha=.3, axis="y")
    fig.tight_layout()
    fig.savefig(os.path.join(path, "goodput.png"), dpi=110)
    plt.close(fig)


if __name__ == "__main__":
    main()
