# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""rc_sweep.py FD [--out FILE] [--seed S] [--jobs N] : goodput of OLLA controller, genie and base-mode-only versions versus peak-power SNR and burst size for one Doppler frequency.
Cells: SNR x burst size x strategy (54), one controller seed per cell (modem.parallel), so the result does not depend on --jobs. The fading
trace g is the fixed one of the former script (seed 100 + 10 fd), generated once per process. Output rc_fd<FD>_par.json (the committed
rc_fd<FD>.json used one controller seed for all cells).
--lower-db X (default 0): the OLLA thresholds are lowered by X dB (task 0032 candidate; the channel model and the genie are not); with X != 0 the
output is rc_fd<FD>_par_lower<X>.json. Besides the [goodput, codeword PER] lists the json has "_metrics" {snr_B: {strategy: {mode_changes_per_min,
rung_low_frac (olla only: fraction of bursts where a higher-rate option had expected codeword PER < 10 %, see ratecontrol.too_low)}}} and "_meta".
--snrs / --bursts restrict the cell list (quick runs)."""
import sys, json, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from ratecontrol import run, FS
from fading_coded import jakes

SNRS = (10, 15, 20, 25, 30, 35); BS = (512, 1024, 2048, 4096)
_G = {}
def trace(fd, T):
    if (fd, T) not in _G:
        rng = np.random.default_rng(100 + int(fd * 10)); t = np.arange(int(T * FS)) / FS
        _G[(fd, T)] = np.abs(jakes(rng, fd, t, 1, M=24)[0]) ** 2
    return _G[(fd, T)]

def cell(arg):
    fd, T, snr, B, strat, seed, lower_db = arg
    r = run(float(snr), fd, B, strat, T, seed=seed, g=trace(fd, T), lower_db=lower_db, rung_metric=(strat == "olla"))
    return (round(float(r["goodput_kbps"]), 1), round(float(r["cw_per"]), 3), round(float(r["mode_changes_per_min"]), 2),
            None if r["rung_low_frac"] is None else round(float(r["rung_low_frac"]), 3))

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("fd", type=float); ap.add_argument("--out"); ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--duration", type=float, default=None, help="trace length in s (default 400/300/200 s for fd 0.5/5/13.4)")
    ap.add_argument("--lower-db", type=float, default=0.0, help="lower the OLLA thresholds by this many dB (default 0 = present controller)")
    ap.add_argument("--snrs", default=None, help="comma separated peak SNRs (default 10,15,...,35)")
    ap.add_argument("--bursts", default=None, help="comma separated burst sizes (default 512,1024,2048,4096)")
    add_jobs_argument(ap); a = ap.parse_args()
    fd = a.fd; T = a.duration or {0.5: 400.0, 5.0: 300.0, 13.4: 200.0}.get(fd, 300.0)
    snrs = tuple(float(x) if "." in x else int(x) for x in a.snrs.split(",")) if a.snrs else SNRS
    bs = tuple(int(x) for x in a.bursts.split(",")) if a.bursts else BS
    cells = [(snr, B, strat) for snr in snrs for B in bs for strat in (("olla", "genie") if B != 2048 else ("olla", "genie", "base"))]
    out = pmap(cell, [(fd, T, *c, sd, a.lower_db) for c, sd in zip(cells, spawn_seeds(a.seed, len(cells)))], jobs=a.jobs)
    res = {}; met = {}
    for (snr, B, strat), v in zip(cells, out):
        res.setdefault(f"{snr}_{B}", {})[strat] = v[:2]
        met.setdefault(f"{snr}_{B}", {})[strat] = {"mode_changes_per_min": v[2], "rung_low_frac": v[3]}
    for k, row in res.items():
        snr, B = k.split("_")
        print(f"fd={fd} snr={snr} B={B} lower_db={a.lower_db}: " + "  ".join(f"{s} {v[0]} kbps (cwPER {v[1]})" for s, v in row.items())
              + f"  | olla changes/min {met[k]['olla']['mode_changes_per_min']}, rung too low {met[k]['olla']['rung_low_frac']}", flush=True)
    res["_metrics"] = met; res["_meta"] = {"fd": fd, "duration_s": T, "seed": a.seed, "lower_db": a.lower_db, "metrics": "see module docstring"}
    json.dump(res, open(a.out or (f"rc_fd{fd}_par.json" if not a.lower_db else f"rc_fd{fd}_par_lower{a.lower_db:g}.json"), "w"), indent=1)
