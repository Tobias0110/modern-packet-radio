# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""rc_tune2.py [--seed S] [--jobs N] : OLLA step-size tuning, goodput/codeword PER for five (up, down, alpha) settings and the genie.
Cells: fd x SNR x setting (30) plus the genie per fd x SNR (6), one controller seed per cell (modem.parallel), so the result does not depend on --jobs."""
import sys, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from ratecontrol import run, FS
from fading_coded import jakes
cfgs = [("up1.0", dict(up=1.0, down=0.111, alpha=1.0)), ("up.5", dict(up=0.5, down=0.056, alpha=1.0)), ("up.3", dict(up=0.3, down=0.033, alpha=1.0)),
        ("up.2", dict(up=0.2, down=0.022, alpha=1.0)), ("up.3 a.5", dict(up=0.3, down=0.033, alpha=0.5))]
_G = {}
def trace(fd, T):
    if (fd, T) not in _G:
        rng = np.random.default_rng(100 + int(fd * 10)); t = np.arange(int(T * FS)) / FS
        _G[(fd, T)] = np.abs(jakes(rng, fd, t, 1, M=24)[0]) ** 2
    return _G[(fd, T)]

def cell(arg):
    fd, T, snr, kw, strat, seed = arg
    if strat == "olla": r = run(snr, fd, 2048, "olla", T, seed=seed, g=trace(fd, T), olla_mode="cw", **kw)
    else: r = run(snr, fd, 2048, "genie", T, seed=seed, g=trace(fd, T))
    return r["goodput_kbps"], r["cw_per"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--seed", type=int, default=5); add_jobs_argument(ap); a = ap.parse_args()
    cells = [(fd, T, snr, kw, "olla") for fd, T in ((0.5, 200.0), (5.0, 150.0), (13.4, 120.0)) for snr in (20.0, 30.0) for _, kw in cfgs + [("genie", None)]]
    cells = [c if c[3] is not None else (*c[:3], {}, "genie") for c in cells]
    out = pmap(cell, [c + (sd,) for c, sd in zip(cells, spawn_seeds(a.seed, len(cells)))], jobs=a.jobs)
    it = iter(out)
    for fd, T in ((0.5, 200.0), (5.0, 150.0), (13.4, 120.0)):
        for snr in (20.0, 30.0):
            row = [f"{name}: {g:.1f}/{c:.2f}" for name, _ in cfgs for g, c in [next(it)]]
            ge = next(it)[0]
            print(f"fd={fd} {snr:.0f} dB | " + " | ".join(row) + f" | genie {ge:.1f}", flush=True)
