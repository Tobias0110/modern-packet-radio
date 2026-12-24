# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""fading_run.py MOD RATE START_DB [Rs] [K] [--out FILE] [--seed S] [--jobs N] : PER curves and 10 %/1 % thresholds (average Es/N0) in Rayleigh fading
for fd = 0.5, 5, 13.4 Hz. Output: fading_<MOD>_<RATE>_K<K>_Rs<Rs>_par.json (points per fd, thresholds; --out overrides; the committed files without
_par were made before the parallel version and used one random stream).
Cells: fd x Es/N0 point (22 dB range in 1 dB steps, 3 batches of 150 packets each), one seed per cell (modem.parallel), so the result does not
depend on --jobs; the points after two error-free ones are computed but discarded."""
import sys, json, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from fading_coded import fading_point, point_grid, threshold_from_points

FDS = ((0.5, 9), (5.0, 5), (13.4, 3))
BATCHES = 3

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("mod"); ap.add_argument("rate"); ap.add_argument("start", type=float)
    ap.add_argument("Rs", type=float, nargs="?", default=28300.0); ap.add_argument("K", type=int, nargs="?", default=2000)
    ap.add_argument("--out"); ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--batches", type=int, default=BATCHES, help="batches of 150 packets per point (default 3)")
    add_jobs_argument(ap); a = ap.parse_args()
    mod, rate, start, Rs, K = a.mod, a.rate, a.start, a.Rs, a.K
    grid = point_grid(start, 1.0, 22)
    cells = [(fd, W, e) for fd, W in FDS for e in grid]
    seeds = spawn_seeds(a.seed, len(cells))
    out = pmap(fading_point, [(K, mod, rate, e, fd, Rs, W, a.batches, sd) for (fd, W, e), sd in zip(cells, seeds)], jobs=a.jobs)
    res = {}
    for i, (fd, W) in enumerate(FDS):
        (t10, t1), pts, n_tot = threshold_from_points(out[i * len(grid):(i + 1) * len(grid)], batches=a.batches)
        res[str(fd)] = {"W": W, "t10": t10, "t1": t1, "points": pts, "frame_symbols": int(n_tot), "frame_ms": n_tot / Rs * 1e3}
        print(f"{mod} {rate} K={K} Rs={Rs/1e3:.2f}k fd={fd}: PER10% at avg Es/N0 {t10 if t10 is None else round(t10,1)} dB, PER1% at {t1 if t1 is None else round(t1,1)} dB; frame {n_tot/Rs*1e3:.1f} ms", flush=True)
    json.dump(res, open(a.out or f"fading_{mod}_{rate.replace('/','-')}_K{K}_Rs{int(Rs)}_par.json", "w"), indent=1)
