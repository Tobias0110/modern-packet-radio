# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""interleaver_check.py [--out FILE] [--seed S] [--scale F] [--jobs N] : PER with the NumPy permutation (original) versus the language-neutral xorshift permutation (interleaver.py).
Cells: permutation source x case (2 x 8: six AWGN points, two Rayleigh points), one seed per cell (modem.parallel), so the result does not depend on
--jobs. --scale N multiplies the number of batches (integer, default 1 = 1500 AWGN, 600 fading packets per cell). Output interleaver_check_par.json."""
import sys, json, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
import fec_bcc
from fec_bcc import run_packets
from fading_coded import per_fading
CASES = [("QPSK", "1/2", 3.04), ("QPSK", "1/2", 4.02), ("16QAM", "3/4", 11.9), ("16QAM", "3/4", 12.94), ("64QAM", "5/6", 18.75), ("64QAM", "5/6", 19.52)]
# fading cases: QPSK 1/2 (76 ms frame) at fd 13.4, 16-QAM 3/4 at fd 5
FADING = [("QPSK", "1/2", 10.4, 13.4), ("16QAM", "3/4", 20.9, 5.0)]

def cell(arg):
    src, case, nb, seed = arg
    fec_bcc.PERM_SOURCE = src
    rng = np.random.default_rng(seed); ne = 0; n = 0
    if len(case) == 3:
        mod, rate, e = case
        for _ in range(10 * nb):
            er, _, _ = run_packets(rng, 2000, mod, rate, e, 150); ne += er.sum(); n += 150
    else:
        mod, rate, e, fd = case
        for _ in range(4 * nb):
            er, *_ = per_fading(rng, 2000, mod, rate, e, fd, 28300.0, 150, W=3 if fd > 10 else 5); ne += er.sum(); n += 150
    return ne / n

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="interleaver_check_par.json"); ap.add_argument("--seed", type=int, default=21)
    ap.add_argument("--scale", type=float, default=1.0); add_jobs_argument(ap); a = ap.parse_args()
    nb = max(1, round(a.scale))
    srcs = ("numpy", "xorshift"); allc = CASES + FADING
    cells = [(s, c) for s in srcs for c in allc]
    out = pmap(cell, [(s, c, nb, sd) for (s, c), sd in zip(cells, spawn_seeds(a.seed, len(cells)))], jobs=a.jobs)
    res = {s: out[i * len(allc):(i + 1) * len(allc)] for i, s in enumerate(srcs)}
    labels = [f"AWGN {m} {r} @ {e} dB" for m, r, e in CASES] + ["Rayleigh QPSK 1/2 @10.4 dB fd 13.4", "Rayleigh 16QAM 3/4 @20.9 dB fd 5"]
    print(f"{'case':42s} {'numpy':>8s} {'xorshift':>9s}")
    for i, l in enumerate(labels): print(f"{l:42s} {res['numpy'][i]:8.3f} {res['xorshift'][i]:9.3f}")
    json.dump({"labels": labels, **res}, open(a.out, "w"), indent=1)
