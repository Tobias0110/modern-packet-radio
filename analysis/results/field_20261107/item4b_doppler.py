# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0059 item 4b: Doppler / fading check of the moving runs 20261107T134912Z, 20261107T140214Z, 20261101T143335Z.
Run from the repository root: python3 analysis/results/field_20261107/item4b_doppler.py
Writes item4b_doppler.json / .md / .png next to this script. No GPS coordinates are written (the station file is read only for
the bearing in part 1 and nothing of it is stored). Single process (numpy only).

Part 1: analysis.doppler_check needs frames.csv with the main-tap series (sounder frames, v0); frame-v1 runs have none, and a
        tap series per burst would need a receiver change. Substitute: the per-burst CFO against the GPS radial Doppler.
Part 2: per-burst power (power_db; absent in the 11-01 csv, there the header SINR is used) and SINR, pairs of valid bursts
        (header ok, clip_frac < 1 %) with centre lag < 0.5 s: structure function D(tau) = E[(dX_dB)^2] and correlation
        rho = 1 - D / (2 var) of the dB residual (running median of +-1.5 s removed), per lag bin and speed bin (bins of 4a).
        Models are simulated PAIR BY PAIR with the actual burst times, durations (burst averaging) and the GPS fd = v / lambda of
        the pair: Rayleigh (sum of 32 sinusoids, random angles), Rician K = 6 / 10 dB, Rayleigh at fd x 0.5 / 0.25 / 0.1
        (a slower channel), and static (K = 30 dB). Closed form J0(2 pi fd tau)^2 is given for the Rayleigh power correlation of
        instantaneous power (no averaging). Marginal: dB residual CDF, 1 % fade depth, moment K, against the same simulation.
"""
import json
from pathlib import Path

import numpy as np
from scipy.special import j0

from analysis import gps, onair_report as O

R = Path("analysis/results")
OUT = Path(__file__).parent
RUNS = ["20261107T134912Z", "20261107T140214Z", "20261101T143335Z"]
LAM = 299792458.0 / 144.85e6
LAG_BINS = [(0.05, 0.10), (0.10, 0.15), (0.15, 0.25), (0.25, 0.50)]
SPEED_BINS = [b for b in O.SPEED_BINS if b[1] >= 5]          # 5-30, 30-60, 60-90, >90
TREND_S = 1.5
NSIN, NREAL, NSUB = 32, 24, 6
MODELS = {"Rayleigh": (-99.0, 1.0), "Rician K=6 dB": (6.0, 1.0), "Rician K=10 dB": (10.0, 1.0), "Rayleigh fd x0.5": (-99.0, 0.5),
          "Rayleigh fd x0.25": (-99.0, 0.25), "Rayleigh fd x0.1": (-99.0, 0.1), "static (K=30 dB)": (30.0, 1.0)}
rng = np.random.default_rng(1)
_air = {}


def airtime(m, r, n):
    k = (m, r, int(n))
    if k not in _air:
        _air[k] = O._burst_airtime_s(m, r, int(n))[0]
    return _air[k]


def load(run):
    d = R / f"field_rec_rtlsdr_{run}"
    c = O.read_csv_cols(d / "bursts.csv")
    _, log, t0 = O._gps_of_run(d)
    t = O._arr(c, "t_s")
    at = gps.at_times(log, t0 + t)
    ok = np.array([str(x) == "True" for x in c["hdr_ok"]])
    clip = O._arr(c, "clip_frac")
    ok &= np.isfinite(clip) & (clip < 0.01) & np.isfinite(at["speed_mps"])
    dur = np.array([airtime(m, r, n) if o else 0.0 for m, r, n, o in zip(c["mode_name"], c["rate"], c["length"], ok)])
    pw = O._arr(c, "power_db") if "power_db" in c else np.full(len(t), np.nan)
    ok &= (np.isfinite(pw) | ("power_db" not in c)) & np.isfinite(O._arr(c, "sinr_hdr_db"))
    d = dict(t=t[ok] + dur[ok] / 2, dur=dur[ok], v=at["speed_mps"][ok] * 3.6, pw=pw[ok], sinr=O._arr(c, "sinr_hdr_db")[ok],
             cfo=O._arr(c, "cfo_hz")[ok], hd=at["heading_deg"][ok], lat=at["lat"][ok], lon=at["lon"][ok])
    return d


def detrend(t, x, win=TREND_S):
    out = np.empty_like(x)
    lo = np.searchsorted(t, t - win)
    hi = np.searchsorted(t, t + win)
    for i in range(len(t)):
        out[i] = x[i] - np.median(x[lo[i]:hi[i]])
    return out


def pairs(d):
    """all pairs (i, j>i) with centre lag < 0.5 s: index arrays, lag, mean speed km/h."""
    t = d["t"]
    ii, jj = [], []
    for i in range(len(t)):
        j = np.searchsorted(t, t[i] + 0.5)
        ii += [i] * (j - i - 1)
        jj += list(range(i + 1, j))
    ii, jj = np.array(ii, int), np.array(jj, int)
    return ii, jj, t[jj] - t[ii]


def sim_power(tc, dur, fd, k_db, R_=NREAL):
    """Burst-averaged power (linear, unit mean) of R_ realisations for bursts at centres tc (n,), durations dur (n,), max Doppler fd (n,).
    Shape (R_, n). All bursts of one call share the realisation (so pairs are correlated)."""
    n = len(tc)
    tt = tc[:, None] + (np.arange(NSUB) / (NSUB - 1) - 0.5)[None] * dur[:, None]          # (n, NSUB)
    a = rng.uniform(0, 2 * np.pi, (R_, NSIN)); ph = rng.uniform(0, 2 * np.pi, (R_, NSIN))
    # fd per burst: instantaneous phase 2 pi fd cos(a) t
    arg = 2 * np.pi * fd[None, :, None, None] * np.cos(a)[:, None, None, :] * tt[None, :, :, None] + ph[:, None, None, :]
    g = np.exp(1j * arg).sum(-1) / np.sqrt(NSIN)                                           # (R_, n, NSUB)
    kl = 10 ** (k_db / 10) if k_db > -90 else 0.0
    h = (np.sqrt(kl) + g) / np.sqrt(kl + 1)
    return (np.abs(h) ** 2).mean(-1)


def model_pairs(d, ii, jj, sel, k_db, scale):
    """simulated dB differences of the selected pairs (list of arrays)."""
    out = []
    for p in np.flatnonzero(sel):
        i, j = ii[p], jj[p]
        fd = np.full(2, 0.5 * (d["v"][i] + d["v"][j]) / 3.6 / LAM * scale)
        pw = sim_power(d["t"][[i, j]] - d["t"][i], d["dur"][[i, j]], fd, k_db, 8)
        db = 10 * np.log10(pw + 1e-12)
        out.append(db[:, 1] - db[:, 0])
    return np.concatenate(out)


def model_marginal(d, idx, k_db, scale, n=300):
    idx = rng.choice(idx, min(n, len(idx)), replace=False)
    res = []
    for i in idx:
        fd = np.array([d["v"][i] / 3.6 / LAM * scale])
        res.append(10 * np.log10(sim_power(np.array([0.0]), d["dur"][[i]], fd, k_db, 40)[:, 0] + 1e-12))
    return np.concatenate(res)


def moment_k(lin):
    cv = np.var(lin) / np.mean(lin) ** 2
    if cv >= 1:
        return 0.0
    # Var/mean^2 = (2K+1)/(K+1)^2 -> (cv) K^2 + (2 cv - 2) K + (cv - 1) = 0
    kk = np.roots([cv, 2 * cv - 2, cv - 1]); kk = kk[np.isreal(kk) & (kk.real >= 0)].real
    return float(kk.min()) if len(kk) else float("nan")


def stats_dist(x):
    q = np.percentile(x, [1, 5, 50, 95])
    return {"std_db": float(np.std(x)), "p01_db": float(q[0]), "p05_db": float(q[1]), "p95_db": float(q[3]),
            "fade_1pct_db": float(q[0] - q[2]), "cv_lin": float(np.var(10 ** (x / 10)) / np.mean(10 ** (x / 10)) ** 2)}


def summary(res):
    for r, v in res["part1_doppler"].items():
        print(r, v)
    for p, b in res["structure"].items():
        for lab, v in b.items():
            print(p, lab, "std", round(v["resid_std_db"], 2))
            for row in v["rows"]:
                print("  ", row["lag_ms"], row["pairs"], "D", round(row["D_emp_db2"], 1), "rho", round(row["rho_emp"], 2), "Dsinr", round(row["D_sinr_db2"], 1),
                      {k[2:]: round(x, 1) for k, x in row.items() if k.startswith("D_") and k not in ("D_emp_db2", "D_sinr_db2")})
    print(json.dumps(res["distribution"], indent=1))


def main():
    res = {"note": "see module docstring", "runs": {}}
    st, _ = gps.load_station()
    data = {r: load(r) for r in RUNS}
    # ---- part 1: CFO against GPS radial Doppler
    p1 = {}
    for r, d in data.items():
        dist, brg = gps.distance_bearing(d["lat"], d["lon"], st["tx_lat"], st["tx_lon"])
        rad = d["v"] / 3.6 * np.cos(np.deg2rad(d["hd"] - brg)) / LAM
        # high-pass by running median over +-20 s (removes the RTL drift and the slow part of the Doppler)
        cf = detrend(d["t"], d["cfo"], 20.0); rd = detrend(d["t"], rad, 20.0)
        m = np.abs(cf) < 100
        dc = np.diff(d["cfo"]); dt = np.diff(d["t"]); good = dt < 0.3
        p1[r] = {"bursts": int(len(cf)), "corr_cfo_vs_gps_radial_doppler_highpass": float(np.corrcoef(cf[m], rd[m])[0, 1]),
                 "cfo_highpass20s_std_hz": float(np.std(cf[m])), "gps_radial_doppler_highpass20s_std_hz": float(np.std(rd[m])),
                 "cfo_burst_to_burst_diff_robust_std_hz": float(1.4826 * np.median(np.abs(dc[good] - np.median(dc[good])))),
                 "gps_fd_max_hz_p10_p50_p90": [float(x) for x in np.percentile(d["v"] / 3.6 / LAM, [10, 50, 90])]}
    res["part1_doppler"] = p1
    # ---- part 2
    pool_runs = {"11-07 pooled (power_db)": ["20261107T134912Z", "20261107T140214Z"], "11-01 143335Z (header SINR only)": ["20261101T143335Z"]}
    res["structure"] = {}
    res["distribution"] = {}
    cdfs = {}
    for pname, runs in pool_runs.items():
        for blo in SPEED_BINS:
            label, vlo, vhi = blo
            rows, dmarg, dsin = {}, [], []
            Dall = {lb: [] for lb in LAG_BINS}
            emp = {lb: [] for lb in LAG_BINS}; sinr_d = {lb: [] for lb in LAG_BINS}
            mod = {m: {lb: [] for lb in LAG_BINS} for m in MODELS}
            mres, sres, margs = [], [], []
            npairs = {lb: 0 for lb in LAG_BINS}
            for r in runs:
                d = data[r]
                x = d["pw"] if "11-07" in pname else d["sinr"]
                res_x = detrend(d["t"], x)
                sres_ = detrend(d["t"], d["sinr"])
                ii, jj, lag = pairs(d)
                vm = 0.5 * (d["v"][ii] + d["v"][jj])
                inb = (vm >= vlo) & (vm < vhi)
                bi = (d["v"] >= vlo) & (d["v"] < vhi)
                mres.append(res_x[bi]); sres.append(sres_[bi]); margs.append((d, np.flatnonzero(bi)))
                for lb in LAG_BINS:
                    sel = inb & (lag >= lb[0]) & (lag < lb[1])
                    npairs[lb] += int(sel.sum())
                    emp[lb].append(x[jj[sel]] - x[ii[sel]]); sinr_d[lb].append(d["sinr"][jj[sel]] - d["sinr"][ii[sel]])
                    if "11-07" in pname and sel.sum():
                        # model on a random subset (<= 250 pairs per cell and run)
                        s2 = np.flatnonzero(sel); s2 = rng.choice(s2, min(250, len(s2)), replace=False)
                        sub = np.zeros(len(sel), bool); sub[s2] = True
                        for m, (k, sc) in MODELS.items():
                            mod[m][lb].append(model_pairs(d, ii, jj, sub, k, sc))
            xr = np.concatenate(mres)
            if len(xr) < 100:
                continue
            var = float(np.var(xr))
            tab = []
            for lb in LAG_BINS:
                e = np.concatenate(emp[lb]) if emp[lb] else np.array([])
                if len(e) < 30:
                    continue
                s_ = np.concatenate(sinr_d[lb])
                row = {"lag_ms": [int(lb[0] * 1000), int(lb[1] * 1000)], "pairs": int(len(e)), "D_emp_db2": float(np.mean(e ** 2)),
                       "rho_emp": float(1 - np.mean(e ** 2) / (2 * var)), "D_sinr_db2": float(np.mean(s_ ** 2))}
                if "11-07" in pname:
                    for m in MODELS:
                        dm = np.concatenate(mod[m][lb])
                        row["D_" + m] = float(np.mean(dm ** 2))
                tab.append(row)
            res["structure"].setdefault(pname, {})[label] = {"resid_std_db": float(np.sqrt(var)), "rows": tab}
            # marginal
            dist = {"bursts": int(len(xr)), "emp": stats_dist(xr), "moment_K_linear": moment_k(10 ** (xr / 10))}
            if "11-07" in pname:
                dist["median_speed_kmh"] = float(np.median(np.concatenate([d["v"][ix] for d, ix in margs])))
                for m in ("Rayleigh", "Rician K=6 dB", "Rician K=10 dB", "Rayleigh fd x0.25", "static (K=30 dB)"):
                    k, sc = MODELS[m]
                    ms = np.concatenate([model_marginal(d, ix, k, sc) for d, ix in margs])
                    dist[m] = stats_dist(ms)
                    if m == "Rayleigh":
                        cdfs[label] = (np.sort(xr - np.median(xr)), np.sort(ms - np.median(ms)))
                # fit of K (burst averaging included) to the observed std
                best = min([(abs(stats_dist(np.concatenate([model_marginal(d, ix, kd, 1.0, 150) for d, ix in margs]))["std_db"] - dist["emp"]["std_db"]), kd)
                            for kd in (-99.0, 0.0, 3.0, 6.0, 9.0, 12.0, 15.0)])
                dist["K_db_matching_std_with_averaging"] = best[1] if best[1] > -90 else "Rayleigh (K=-inf)"
                # inter-lag means for closed form
                fd = np.median(np.concatenate([d["v"][ix] for d, ix in margs])) / 3.6 / LAM
                dist["closed_form_J0sq_rho_P_at_75/125/200/375ms_fd_median"] = [float(j0(2 * np.pi * fd * t_) ** 2) for t_ in (.075, .125, .2, .375)]
                dist["fd_median_hz"] = float(fd)
            res["distribution"].setdefault(pname, {})[label] = dist
    (OUT / "item4b_doppler.json").write_text(json.dumps(res, indent=1))
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(5.5, 3.6))
        for lab, (e, m) in cdfs.items():
            ax.plot(e, np.linspace(0, 1, len(e)), label=f"{lab} measured")
            ax.plot(m, np.linspace(0, 1, len(m)), "--", label=f"{lab} Rayleigh model")
        ax.set_yscale("log"); ax.set_ylim(3e-3, 1); ax.set_xlabel("burst power relative to median (dB)"); ax.set_ylabel("CDF"); ax.grid(alpha=.3)
        ax.legend(fontsize=6); fig.tight_layout(); fig.savefig(OUT / "item4b_power_cdf.png", dpi=110)
    except Exception as exc:  # noqa: BLE001
        print("plot:", exc)
    summary(res)


if __name__ == "__main__":
    main()
