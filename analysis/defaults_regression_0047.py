# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0047 item 1: regression of the new defaults (Kaiser TX pulse, ADR 0024; 5-point sample-clock grid, ADR 0025) in simulation.

    python3 -m analysis.defaults_regression_0047 [--frames 200] [--out analysis/results/defaults_regression_0047] [--jobs N]

Paired comparison through the full receiver (analysis.rx_v1.receive, burst search v2): variant "old" = plain RRC (frame_v1.PLAIN) and
SFO_GRID "full", variant "new" = Kaiser beta 6 (frame_v1.Shaping()) and SFO_GRID "proposal". Both variants see the same seeds, payloads and
noise realisations per chunk. Cells: mode / payload rate / user bytes x sample-clock offset (ppm) x Es/N0 of the payload data symbols
(analysis.synth_v1, AWGN, CFO 0). Per cell: sent, header ok, payload ok, PER (a missed burst counts as lost). Output: points.csv,
summary.json (Es/N0 at PER 10 % per configuration and offset, both variants, the difference) and summary.md with the goodput change in
kbit/s (burst-only user rate x PER difference, worst cell with PER <= 50 % in either variant, and at the old variant's 10 % threshold).
"""
import argparse
import csv
import json
import zlib
from pathlib import Path

import numpy as np

from modem import fec
from modem.parallel import WorkerPool, add_jobs_argument
from sounder import frame_v1 as F

from . import rx_v1, synth_v1
from .v1_sweep_sim import crossing

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "defaults_regression_0047"
VARIANTS = {"old": (F.PLAIN, "full"), "new": (F.Shaping(), "proposal")}
CONFIGS = {  # name: mode, payload rate, Es/N0 grid start (dB, 1 dB steps, 6 points)
    "qpsk12_28k": ("QPSK 1/2", 28300, 3.0),
    "qam16_34_28k": ("16-QAM 3/4", 28300, 11.0),
    "qam64_56_28k": ("64-QAM 5/6", 28300, 18.0),
    "qpsk12_7k": ("QPSK 1/2", 7080, 3.0),
}
SIZES = (250, 1024, 4096)
SFO_PPM = (0.0, 18.0, 50.0, -50.0)    # 18: the RTL-SDR against the Lime (task 0039 item 4); +-50: CLAUDE.md receive-chain limit
CHUNK = 20
CHUNK_AIR_S = 3.0      # at most about this much air time per chunk (memory: 54 workers on the sim box)


def run_chunk(task):
    name, nbytes, sfo, esn0, n, seed0, variant = task
    mode, rate, _ = CONFIGS[name]
    shaping, grid = VARIANTS[variant]
    rx_v1.SFO_GRID = grid
    bursts = []
    for i in range(n):
        seq = (seed0 + i) & 0xFFFF
        bursts.append(F.build_burst(F.Header(source="OE3TEC", seq=seq), F.test_payload(seq, nbytes), mode, rate, shaping=shaping))
    y, _ = synth_v1.recording(bursts, esn0, sfo_ppm=sfo, seed=seed0)
    sent = {(seed0 + i) & 0xFFFF for i in range(n)}
    ok = [b for b in rx_v1.receive(y) if b["hdr_ok"] and b["header"].seq in sent]
    return n, len(ok), sum(bool(b["pay_ok"]) and bool(b.get("is_test")) for b in ok)


def cells(frames):
    out = []
    for name, (_, _, e0) in CONFIGS.items():
        for nb in SIZES:
            for sfo in SFO_PPM:
                for esn0 in e0 + np.arange(6.0):
                    out.append((name, nb, sfo, float(esn0)))
    res = []
    for c in out:
        m = max(1, min(CHUNK, int(CHUNK_AIR_S / burst_s(c[0], c[1]))))
        res.append((c, [(*c, min(m, frames - i), (zlib.crc32(repr(c).encode()) + 7919 * i) & 0xFFFF) for i in range(0, frames, m)]))
    return res


def burst_s(name, nbytes):
    mode, rate, _ = CONFIGS[name]
    x, _ = F.build_burst(F.Header(source="OE3TEC"), F.test_payload(0, nbytes), mode, rate)
    return len(x) / F.FS


def user_kbps(name, nbytes):
    """Burst-only user bit rate of one burst (user bytes / burst duration), kbit/s."""
    return 8 * nbytes / burst_s(name, nbytes) / 1e3


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--frames", type=int, default=200, help="bursts per cell and variant")
    p.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    cl = cells(a.frames)
    tasks = [t + (v,) for _, ts in cl for t in ts for v in VARIANTS]
    with WorkerPool(a.jobs) as pool:
        res = list(pool.map(run_chunk, tasks))
    acc = {}
    for t, r in zip(tasks, res):
        k = (t[0], t[1], t[2], t[3], t[6])
        acc[k] = tuple(x + y for x, y in zip(acc.get(k, (0, 0, 0)), r))
    pts = [{"config": k[0], "bytes": k[1], "sfo_ppm": k[2], "esn0_db": k[3], "variant": k[4], "sent": s, "header_ok": h, "payload_ok": q,
            "per": 1 - q / s} for k, (s, h, q) in sorted(acc.items())]
    with open(a.out / "points.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(pts[0]))
        w.writeheader()
        w.writerows(pts)
    summary, md = {"frames": a.frames, "variants": {k: {"shaping": v[0].label, "sfo_grid": v[1]} for k, v in VARIANTS.items()}, "rows": []}, []
    md += ["# Task 0047: old defaults (plain RRC, full grid) against new (Kaiser 6, 5-point grid), AWGN, paired seeds", "",
           f"{a.frames} bursts per cell and variant. Threshold = Es/N0 at PER 10 % (log interpolation). Goodput change = burst-only user "
           "rate x (PER old - PER new): positive = the new defaults deliver more.", "",
           "| config | bytes | sfo ppm | thr old dB | thr new dB | diff dB | payload ok old/new | worst goodput change kbit/s | at old 10 % point kbit/s |",
           "|---|---|---|---|---|---|---|---|---|"]
    for name in CONFIGS:
        for nb in SIZES:
            rk = user_kbps(name, nb)
            for sfo in SFO_PPM:
                g = {v: sorted((q for q in pts if (q["config"], q["bytes"], q["sfo_ppm"], q["variant"]) == (name, nb, sfo, v)),
                               key=lambda q: q["esn0_db"]) for v in VARIANTS}
                x = [q["esn0_db"] for q in g["old"]]
                thr = {v: crossing(x, [q["per"] for q in g[v]], 0.1) for v in VARIANTS}
                dgp = [rk * (o["per"] - n["per"]) for o, n in zip(g["old"], g["new"]) if min(o["per"], n["per"]) <= 0.5]
                at = None
                if thr["old"] is not None:
                    po, pn = (np.interp(thr["old"], x, [q["per"] for q in g[v]]) for v in ("old", "new"))
                    at = float(rk * (po - pn))
                row = {"config": name, "bytes": nb, "sfo_ppm": sfo, "user_kbps": rk, "thr_old_db": thr["old"], "thr_new_db": thr["new"],
                       "thr_diff_db": None if None in thr.values() else thr["new"] - thr["old"],
                       "payload_ok_old": sum(q["payload_ok"] for q in g["old"]), "payload_ok_new": sum(q["payload_ok"] for q in g["new"]),
                       "worst_goodput_change_kbps": min(dgp) if dgp else None, "goodput_change_at_old_thr_kbps": at}
                summary["rows"].append(row)
                f = lambda v, s="{:.2f}": "-" if v is None else s.format(v)   # noqa: E731
                md.append(f"| {name} | {nb} | {sfo:+g} | {f(thr['old'])} | {f(thr['new'])} | {f(row['thr_diff_db'], '{:+.2f}')} | "
                          f"{row['payload_ok_old']}/{row['payload_ok_new']} | {f(row['worst_goodput_change_kbps'], '{:+.2f}')} | {f(at, '{:+.2f}')} |")
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1))
    (a.out / "summary.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
