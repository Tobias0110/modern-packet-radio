# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""fading_abstraction.py : calibrate an EESM link abstraction against the detailed fading simulation (fading_*.json).
PER_pred(avg) = E over fading frames of  PERawgn( EESM_beta(gamma_i) - delta ),  PERawgn = logistic fitted to the PER10/PER1 points of fec_K2000_thresholds.json."""
import sys, json, glob, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap
from fading_coded import jakes
THR_FILE = "fec_K2000_thresholds.json"
thr = json.load(open(THR_FILE))
def awgn_par(key):
    t10, t1 = thr[key]["EsN0_dB_PER10"], thr[key]["EsN0_dB_PER1"]
    s = (t1 - t10) / 2.3979; t50 = t10 - 2.1972 * s
    return t50, s
def per_awgn(g_db, t50, s): return 1.0 / (1.0 + np.exp((g_db - t50) / s))
def eesm(gamma_lin, beta): return -beta * np.log(np.mean(np.exp(-gamma_lin / beta), axis=-1))
def predict(rng, key, fd, Rs, n_tot, avg_db_list, beta, delta, N=3000):
    t50, s = awgn_par(key)
    n_p = n_tot // 17 + 1
    t = np.arange(n_p) * 17 / Rs
    h = jakes(rng, fd, t, N)
    g = np.abs(h) ** 2
    out = []
    for a in avg_db_list:
        ge = eesm(g * 10 ** (a / 10), beta)
        out.append(per_awgn(10 * np.log10(np.maximum(ge, 1e-9)) - delta, t50, s).mean())
    return np.array(out)
def row(arg):
    """One (modulation, beta) cell (work function for modem.parallel.pmap): the error of every delta. The fading draw is the fixed
    default_rng(1) of the former serial loop, so the result is the same as before and does not depend on --jobs."""
    mod, beta, cs, thr_file = arg
    global thr
    if thr_file != THR_FILE: thr = json.load(open(thr_file))
    out = []
    for delta in DELTAS:
        err = 0; n = 0
        for (_, rate, fd, pts, nt) in cs:
            key = f"{mod} {rate}"; key = key if key in thr else f"{mod} r{rate}"
            a = [p[0] for p in pts if 0.004 < p[1] < 0.8]; pd = np.array([p[1] for p in pts if 0.004 < p[1] < 0.8])
            if not a: continue
            pr = predict(np.random.default_rng(1), key, fd, 28300.0, nt, a, beta, delta, 1500)
            err += np.sum((np.log10(pr + 2e-3) - np.log10(pd + 2e-3)) ** 2); n += len(a)
        out.append((err / max(n, 1), beta, delta))
    return out
BETAS = [0.5, 1, 2, 3, 5, 8, 12, 20, 40, 1e3]; DELTAS = np.arange(-1.0, 3.01, 0.5)
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-glob", default="fading_*_K2000_Rs28300.json", help="fading_run results to calibrate on")
    ap.add_argument("--thr", default=THR_FILE, help="AWGN thresholds json (fec_sweep output)")
    ap.add_argument("--out", default="abstraction_params_par.json"); add_jobs_argument(ap); a = ap.parse_args()
    thr = json.load(open(a.thr))
    cases = []
    for f in sorted(glob.glob(a.in_glob)):
        mod, rate = Path(f).name.split("_")[1], Path(f).name.split("_")[2].replace("-", "/")
        d = json.load(open(f))
        for fd, v in d.items():
            cases.append((mod, rate, float(fd), v["points"], v["frame_symbols"]))
    mods = [m for m in ("QPSK", "16QAM", "64QAM") if any(c[0] == m for c in cases)]
    cells = [(mod, beta, [c for c in cases if c[0] == mod], a.thr) for mod in mods for beta in BETAS]
    rows = pmap(row, cells, jobs=a.jobs)
    best = {}
    for mod in mods:
        res = [x for (m, *_), r in zip(cells, rows) if m == mod for x in r]
        res.sort(); best[mod] = {"beta": res[0][1], "delta_db": float(res[0][2]), "rms_log10_err": float(np.sqrt(res[0][0]))}
        print(mod, "best beta", res[0][1], "delta", res[0][2], "rms log10 PER error", round(float(np.sqrt(res[0][0])), 3), "| runner-up", res[1][1:], round(float(np.sqrt(res[1][0])), 3))
    json.dump(best, open(a.out, "w"), indent=1)
