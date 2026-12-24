# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0046 item 2: default against Kaiser (kaiser6) shaping, pooled over all (mode, rate) groups of a run set.
Per burst the expected PER at the real threshold curve (threshold_check.pred_real at the measured per-burst SNR) is known; bursts with an
expected PER in [LO, HI] are the informative ones (outside, nothing can be seen). For each shaping: n, failures, expected failures, the
pooled ML threshold shift delta (dB, relative to the real thresholds; 95 % profile interval) and the difference Kaiser - default.
    python3 -m analysis.items123_kaiser OUT.json LABEL=DIR [LABEL=DIR ...]   (DIR = items123_persnr/<rec> with bursts.csv + field_check.json)"""
import json, sys, math
import numpy as np
from pathlib import Path
from . import threshold_check as T

ONAIR = T.REPO / "logs/onair.jsonl"
LO, HI = 0.03, 0.97
D = np.arange(-8.0, 8.0001, 0.05)


def load(label, path, cycles):
    bursts, skip = T.load_run(path)
    t0, _ = T.recording_start_utc(path)
    out = []
    for b in bursts:
        if b["imp"]:
            continue
        sh = T.assign_shaping(b["seq"], t0 + b["t_s"], cycles, 10.0) if b["seq"] is not None else None
        if sh is None:
            continue
        cyc = [c for c in cycles if (b["seq"] - c["first"]) & 0xFFFF < c["n"] and c["t0"] - 10 <= t0 + b["t_s"] <= c["t1"] + 10 and c["shaping"] == sh]
        b = dict(b, shaping="default" if sh in T.PLAIN_LABELS else "kaiser", run=label, cyc=(cyc[0]["run"], cyc[0]["cycle"]) if cyc else None)
        b["p0"] = float(T.pred_real(b["mode"], b["rate"], b["snr"]))
        out.append(b)
    return out


def ll_curve(bs):
    ll = np.zeros(len(D))
    for i, d in enumerate(D):
        p = np.array([np.clip(float(T.pred(b["mode"], b["rate"], b["snr"], d + T.shift_real(b["mode"], b["rate"]))), 1e-3, 1 - 1e-3) for b in bs])
        ok = np.array([b["ok"] for b in bs])
        ll[i] = np.sum(np.where(ok, np.log(1 - p), np.log(p)))
    return ll


def fit(bs):
    if len(bs) < 5:
        return None
    ll = ll_curve(bs)
    i = int(np.argmax(ll)); ins = np.nonzero(ll >= ll[i] - T.CHI95)[0]
    return {"delta": float(D[i]), "lo": float(D[ins[0]]), "hi": float(D[ins[-1]]), "open_lo": bool(ins[0] == 0), "open_hi": bool(ins[-1] == len(D) - 1)}, ll


def summarize(bs):
    r = {}
    ll = {}
    for sh in ("default", "kaiser"):
        g = [b for b in bs if b["shaping"] == sh and LO <= b["p0"] <= HI]
        nf = sum(not b["ok"] for b in g)
        lo, hi = T.wilson(nf, len(g)) if g else (None, None)
        f = fit(g)
        r[sh] = {"n": len(g), "fail": nf, "per": nf / len(g) if g else None, "per_lo": lo, "per_hi": hi, "expected_fail": float(sum(b["p0"] for b in g)),
                 "shift": f[0] if f else None}
        if f:
            ll[sh] = f[1]
    if "default" in ll and "kaiser" in ll:
        # difference of shifts: profile over a common shift would be a test of equality; give the likelihood-ratio of "same delta" vs "separate"
        both = ll["default"] + ll["kaiser"]
        sep = ll["default"].max() + ll["kaiser"].max()
        r["lr_same_shift_chi2"] = float(2 * (sep - both.max()))
        r["diff_db"] = r["kaiser"]["shift"]["delta"] - r["default"]["shift"]["delta"]
        r["diff_lo"] = r["diff_db"] - math.hypot(r["kaiser"]["shift"]["delta"] - r["kaiser"]["shift"]["lo"], r["default"]["shift"]["hi"] - r["default"]["shift"]["delta"])
        r["diff_hi"] = r["diff_db"] + math.hypot(r["kaiser"]["shift"]["hi"] - r["kaiser"]["shift"]["delta"], r["default"]["shift"]["delta"] - r["default"]["shift"]["lo"])
        a, b = r["default"], r["kaiser"]
        if a["n"] and b["n"]:
            d, lo, hi = T.newcombe_diff(a["fail"], a["n"], b["fail"], b["n"])
            r["per_diff"], r["per_diff_lo"], r["per_diff_hi"] = d, lo, hi
    return r


G = np.round(np.arange(-12.0, 12.0001, 0.1), 2)
K = np.round(np.arange(-4.0, 4.0001, 0.1), 2)


def stratified(runs, nboot=300, seed=1):
    """Kaiser - default offset k (dB) with one nuisance shift per run (cancels the run-to-run error of the SNR estimate): bursts with
    p0 in [0.003, 0.997]; ll(k) = sum over runs of max over the run shift d of the binomial log-likelihood. Returns k, the 95 % profile
    interval (bursts independent) and the 95 % percentile interval of a bootstrap over ladder cycles (blocks of 330 bursts, 48 s)."""
    mats = []
    for lab, bs in runs.items():
        bs = [b for b in bs if 0.003 <= b["p0"] <= 0.997]
        if not bs:
            continue
        P = np.array([[float(T.pred(b["mode"], b["rate"], b["snr"], g + T.shift_real(b["mode"], b["rate"]))) for g in G] for b in bs])
        P = np.clip(P, 1e-3, 1 - 1e-3)
        ok = np.array([b["ok"] for b in bs]); isk = np.array([b["shaping"] == "kaiser" for b in bs])
        L = np.where(ok[:, None], np.log(1 - P), np.log(P))
        cyc = np.array([hash(b["cyc"]) for b in bs]); ucyc = np.unique(cyc)
        gi = np.arange(len(G))
        idxs = []
        for k in K:
            off = int(round(k / 0.1))
            idxs.append(np.where(isk[:, None], np.clip(gi[None, :] + off, 0, len(G) - 1), gi[None, :]))      # burst x shift
        mats.append((L, idxs, cyc, ucyc))

    def total(w=None):
        tot = np.zeros(len(K))
        for j, (L, idxs, cyc, ucyc) in enumerate(mats):
            for ik in range(len(K)):
                v = np.take_along_axis(L, idxs[ik], axis=1)               # burst x shift
                tot[ik] += (v if w is None else v * w[j][:, None]).sum(0).max()
        return tot
    tot = total()
    i = int(np.argmax(tot)); ins = np.nonzero(tot >= tot[i] - T.CHI95)[0]
    rng = np.random.default_rng(seed)
    bs_k = []
    for _ in range(nboot):
        w = []
        for L, idxs, cyc, ucyc in mats:
            pick = rng.choice(ucyc, len(ucyc), replace=True)
            cnt = {c: 0 for c in ucyc}
            for c in pick:
                cnt[c] += 1
            w.append(np.array([cnt[c] for c in cyc], float))
        t = total(w)
        bs_k.append(K[int(np.argmax(t))])
    return {"k_db": float(K[i]), "lo": float(K[ins[0]]), "hi": float(K[ins[-1]]), "boot_lo": float(np.percentile(bs_k, 2.5)),
            "boot_hi": float(np.percentile(bs_k, 97.5)), "bursts": int(sum(len(m[2]) for m in mats)), "cycles": int(sum(len(m[3]) for m in mats))}


def main(argv):
    out = Path(argv[0])
    cycles = T.load_cycles(ONAIR)
    runs = {}
    for a in argv[1:]:
        lab, _, p = a.partition("=")
        runs[lab] = load(lab, p, cycles)
    res = {"informative_window": [LO, HI], "per_run": {}, "per_rate": {}, "pooled": summarize([b for v in runs.values() for b in v])}
    for lab, bs in runs.items():
        res["per_run"][lab] = summarize(bs) | {"snr_median": float(np.median([b["snr"] for b in bs])), "n_all": len(bs)}
    allb = [b for v in runs.values() for b in v]
    for rate in ("28.3k", "14.15k", "7.08k"):
        res["per_rate"][rate] = summarize([b for b in allb if b["rate"] == rate])
    for fam in ("QPSK", "16-QAM", "64-QAM"):
        res["per_rate"][fam] = summarize([b for b in allb if b["mode"].startswith(fam)])
    res["stratified"] = stratified(runs, 200)
    for fam in ("28.3k", "14.15k", "7.08k", "QPSK", "16-QAM", "64-QAM"):
        sel = (lambda b: b["rate"] == fam) if fam.endswith("k") else (lambda b: b["mode"].startswith(fam))
        res["stratified_" + fam] = stratified({k: [b for b in v if sel(b)] for k, v in runs.items()}, 200)
    out.write_text(json.dumps(res, indent=1))
    print("stratified (run shift as nuisance), Kaiser - default:", {k: v for k, v in res.items() if k.startswith("stratified")})
    def line(k, r):
        a, b = r["default"], r["kaiser"]
        f = lambda s: "-" if not s["shift"] else f"{s['shift']['delta']:+.2f} [{s['shift']['lo']:+.2f},{s['shift']['hi']:+.2f}]"
        d = "-" if "diff_db" not in r else f"{r['diff_db']:+.2f} [{r['diff_lo']:+.2f},{r['diff_hi']:+.2f}]"
        pd = "-" if "per_diff" not in r else f"{100*r['per_diff']:+.1f} [{100*r['per_diff_lo']:+.1f},{100*r['per_diff_hi']:+.1f}]"
        print(f"{k:22} def n={a['n']:4d} fail={a['fail']:4d} (exp {a['expected_fail']:6.1f}) | kai n={b['n']:4d} fail={b['fail']:4d} (exp {b['expected_fail']:6.1f}) | dPER pp {pd} | shift def {f(a)} kai {f(b)} diff {d}")
    for k, r in res["per_run"].items(): line(k + f" ({r['snr_median']:.1f} dB)", r)
    line("POOLED", res["pooled"])
    for k, r in res["per_rate"].items(): line(k, r)


if __name__ == "__main__":
    main(sys.argv[1:])
