# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""rc_base_compare.py [--out FILE] [--seed S] [--jobs N] : goodput of the OLLA controller with base rate 14.15 versus 7.08 ksym/s (header, preamble, ACK and base mode).
Cells: fd x base rate x burst size x SNR (84) plus the base-only run at 25 dB per fd x base rate (6), one controller seed per cell (modem.parallel),
so the result does not depend on --jobs. Output rc_base_compare_par.json (the committed rc_base_compare.json used one seed for all cells)."""
import sys, json, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
import ratecontrol as rc
from fading_coded import jakes

FDT = ((13.4, 200.0), (5.0, 300.0), (0.5, 400.0)); BASES = (14150.0, 7080.0); SNRS = (5, 10, 15, 20, 25, 30, 35)
_G = {}
def trace(fd, T):
    if (fd, T) not in _G:
        rng = np.random.default_rng(100 + int(fd * 10)); t = np.arange(int(T * rc.FS)) / rc.FS
        _G[(fd, T)] = np.abs(jakes(rng, fd, t, 1, M=24)[0]) ** 2
    return _G[(fd, T)]

def cell(arg):
    fd, T, base, B, snr, strat, seed = arg
    rc.set_base(base)
    r = rc.run(float(snr), fd, B, strat, T, seed=seed, g=trace(fd, T))
    return round(float(r["goodput_kbps"]), 1)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="rc_base_compare_par.json"); ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--duration", type=float, default=None, help="trace length in s for every fd (default 200/300/400 s)")
    add_jobs_argument(ap); a = ap.parse_args()
    cells = []
    for fd, T in FDT:
        T = a.duration or T
        for base in BASES:
            for B in (2048, 4096):
                cells += [(fd, T, base, B, snr, "olla") for snr in SNRS]
                if B == 2048: cells.append((fd, T, base, B, 25, "base"))
    out = pmap(cell, [c + (sd,) for c, sd in zip(cells, spawn_seeds(a.seed, len(cells)))], jobs=a.jobs)
    res = {}; rb = {}
    for c, v in zip(cells, out):
        fd, T, base, B, snr, strat = c
        if strat == "base": rb[(fd, base)] = v
        else: res.setdefault(f"{fd}_{int(base)}_{B}", []).append(v)
    for k, row in res.items():
        fd, base, B = k.split("_"); fd = float(fd); base = float(base); B = int(B)
        rc.set_base(base)
        print(f"fd={fd:5} base={base/1e3:5.2f}k B={B}: " + " ".join(f"{v:5.1f}" for v in row) + (f"   (base-only @25 dB {rb[(fd, base)]:.1f}, ack {rc.ACK_S*1e3:.1f} ms)" if B == 2048 else ""), flush=True)
    json.dump(res, open(a.out, "w"), indent=1)
