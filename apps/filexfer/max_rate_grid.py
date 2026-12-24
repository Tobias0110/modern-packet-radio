# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft end-to-end goodput of the two block-size profiles on the radio emulator (task 0044 item 3; nothing is transmitted).

    python -m apps.filexfer.max_rate_grid [--jobs N] [--seeds 3] [--out apps/filexfer/results/max_rate_0044]

Per cell (mode, symbol rate, SNR above the measured 10 % codeword-PER point, static or 5 Hz Rayleigh fading) and per profile: a seeded
file goes from A to B through `measure.simulate(backend="radio")`: tnc.radiolink with aggregation, radio ACK and retries, measured PER
tables, the TNC's default burst limits (tnc.limits), virtual clock. Profiles: `ax25` = 256-byte blocks (AX.25 default N1), `max-rate`
= the largest frame the TNC accepts (link.max_frame, as SETHARDWARE QUERY_LIMITS reports) minus 27 bytes of headers;
`ax25-plain` = 256-byte blocks through a TNC without aggregation (one frame per burst, each acknowledged: the unaggregated reference of the study).
Goodput = file bits / time from offer to the final report (the engine's own clock), mean over seeds.
"""
import argparse
import json
import os
import statistics

from modem.parallel import add_jobs_argument, pmap

CELLS = [(0, 2, "QPSK 1/2 7.08k", 100_000), (0, 0, "QPSK 1/2 28.3k", 300_000), (6, 0, "16-QAM 3/4 28.3k", 500_000), (10, 0, "64-QAM 5/6 28.3k", 1_000_000)]
CONDITIONS = [("AWGN +14 dB", 14.0, 0.0), ("fading 5 Hz +4 dB", 4.0, 5.0), ("fading 5 Hz +14 dB", 14.0, 5.0)]
PROFILES = ("ax25", "max-rate", "ax25-plain")


def work(task):
    from apps.filexfer import measure
    from analysis.burst_size_study import threshold_snr34
    from modem import fec
    (mode, rate, _name, size), (_cn, above, fd), profile, seed = task
    r = measure.simulate(size, seed, "radio", mode, rate, snr_db=threshold_snr34(fec.MODES[mode]["name"], rate) + above, fading_hz=fd, max_rate=profile == "max-rate",
                         block=256, max_s=20000.0, aggregate=profile != "ax25-plain")
    return dict(state=r["state"], seconds=r["seconds"], goodput_bps=r["goodput_bps"], block=r["block"], max_frame=r["max_frame"], frames=r["frames"],
                retx=r["retx"], rounds=r["rounds"], radio=r["radio"], snr34_db=r["snr34_db"], received=bool(r["received"]))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_jobs_argument(p)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--out", default=os.path.join("apps", "filexfer", "results", "max_rate_0044"))
    a = p.parse_args(argv)
    tasks = [(c, cond, pr, s) for c in CELLS for cond in CONDITIONS for pr in PROFILES for s in range(1, a.seeds + 1)]
    res = pmap(work, tasks, jobs=a.jobs)
    rows, lines = [], ["| mode | condition | file | 256 B, one frame per burst (no aggregation) kbit/s | 256 B (AX.25 default N1), aggregating TNC kbit/s | max-rate kbit/s (block) | max-rate / 256 B |", "|---|---|---|---|---|---|---|"]
    by = {}
    for t, r in zip(tasks, res):
        by.setdefault((t[0][2], t[1][0], t[2]), []).append(r)
    for c in CELLS:
        for cond in CONDITIONS:
            g = {}
            for pr in PROFILES:
                rs = by[(c[2], cond[0], pr)]
                ok = [r for r in rs if r["state"] == "done" and r["received"]]
                g[pr] = (statistics.mean(r["goodput_bps"] for r in ok) / 1000 if ok else None, len(ok), len(rs), rs[0]["block"])
                rows.append(dict(mode=c[2], condition=cond[0], profile=pr, size=c[3], block=rs[0]["block"], goodput_kbps=g[pr][0], completed=g[pr][1], runs=g[pr][2],
                                 retx_mean=statistics.mean(r["retx"] for r in rs), snr34_db=rs[0]["snr34_db"], runs_detail=rs))
            a_, m_ = g["ax25"][0], g["max-rate"][0]
            f = lambda x: "n/a" if x is None else f"{x:.1f}"       # noqa: E731
            lines.append(f"| {c[2]} | {cond[0]} | {c[3] // 1000} kB | {f(g['ax25-plain'][0])} | {f(a_)} ({g['ax25'][1]}/{g['ax25'][2]} ok) | {f(m_)} (block {g['max-rate'][3]}, {g['max-rate'][1]}/{g['max-rate'][2]} ok) | "
                         f"{'n/a' if not a_ or not m_ else f'{m_ / a_:.2f}'} |")
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "results.json"), "w") as fh:
        json.dump(rows, fh, indent=1)
    with open(os.path.join(a.out, "table.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
