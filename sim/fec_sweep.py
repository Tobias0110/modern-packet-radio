# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""fec_sweep.py K [outfile_prefix] [--jobs N] : PER versus Es/N0 for the 12 coded modes (QPSK/16QAM/64QAM x rates 1/2,2/3,3/4,5/6), AWGN.
K = information bits per packet (2000 = 250 bytes, 160 = 20 bytes). Writes <prefix>_K<K>.csv and thresholds json.
The 12 mode/rate cells run in parallel (all cores by default, modem.parallel); every cell has its own seed, so the result does not
depend on --jobs (it differs slightly from files made before 2026-10-22, which used one random stream for all cells)."""
import sys, json, csv, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from fec_bcc import run_packets, RATE, MODS

START = {("QPSK","1/2"):0.0, ("QPSK","2/3"):2.5, ("QPSK","3/4"):3.5, ("QPSK","5/6"):5.0,
         ("16QAM","1/2"):3.5, ("16QAM","2/3"):6.0, ("16QAM","3/4"):7.5, ("16QAM","5/6"):9.5,
         ("64QAM","1/2"):8.0, ("64QAM","2/3"):11.0, ("64QAM","3/4"):13.0, ("64QAM","5/6"):15.5}


def cell(arg):
    """One mode/rate: sweep Es/N0 upwards in 0.5 dB steps until two error-free points. Returns (rows, thresholds)."""
    K, (mod, rate), s0, seed = arg
    rng = np.random.default_rng(seed)
    e = s0; pts = []; rows = []; zeros = 0; n = 0
    while e < s0 + 14 and zeros < 2:
        npk = 0; ne = 0
        for _ in range(4 if K >= 1000 else 8):
            er, ber, n = run_packets(rng, K, mod, rate, e, 150); npk += 150; ne += er.sum()
        per = ne / npk; pts.append((e, per)); rows.append((mod, rate, e, per, npk, n))
        zeros = zeros + 1 if per == 0 else 0
        e += 0.5
    def cross(target):  # log-linear interpolation
        for (e1, p1), (e2, p2) in zip(pts[:-1], pts[1:]):
            if p1 >= target > p2 and p2 >= 0:
                if p2 == 0: p2 = 0.3 / 600
                return e1 + (e2 - e1) * (np.log(p1) - np.log(target)) / (np.log(p1) - np.log(p2))
        return None
    return rows, {"EsN0_dB_PER10": cross(0.1), "EsN0_dB_PER1": cross(0.01), "symbols": int(n)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("K", type=int); ap.add_argument("prefix", nargs="?", default="fec")
    ap.add_argument("--seed", type=int, default=7); add_jobs_argument(ap); a = ap.parse_args()
    cells = list(START.items())
    out = pmap(cell, [(a.K, key, s0, sd) for (key, s0), sd in zip(cells, spawn_seeds(a.seed, len(cells)))], jobs=a.jobs)
    rows = []; thr = {}
    for ((mod, rate), _), (r, t) in zip(cells, out):
        rows += r; thr[f"{mod} {rate}"] = t
        f = lambda v: v if v is None else round(v, 2)
        print(f"K={a.K} {mod:6s} r{rate}: PER10% at {f(t['EsN0_dB_PER10'])} dB, PER1% at {f(t['EsN0_dB_PER1'])} dB  (symbols {t['symbols']})", flush=True)
    with open(f"{a.prefix}_K{a.K}.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["mod", "rate", "esn0_db", "per", "packets", "symbols"]); w.writerows(rows)
    json.dump(thr, open(f"{a.prefix}_K{a.K}_thresholds.json", "w"), indent=1)
