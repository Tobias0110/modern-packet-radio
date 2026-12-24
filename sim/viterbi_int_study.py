# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Codeword-level study of the quantised Viterbi (task 0034 item 3): 8/6-bit LLRs, fixed vs adaptive scale, against fec.viterbi.

AWGN, 250-byte codewords (K=2000 info bits), all 11 modes. Per mode: bisect Es/N0 for 10 % codeword error rate with the float
decoder, then run paired noise at 4 points around it for all variants: CER, SNR at 10 % CER (logit-linear fit) and the fraction of
decoded words identical to the float decoder's output. Saturation statistics are collected from the variants.
    python3 sim/viterbi_int_study.py [--jobs N] [--n 300] [--quick]
"""
import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from modem import fec  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
import viterbi_int as vi  # noqa: E402

K = 2000
OFFS = (-0.6, -0.2, 0.2, 0.6)
VARIANTS = ([("float", "float", 0)]
            + [(f"{b}b adaptive {t}", "adaptive", t, b) for b in (8, 6) for t in (0.25, 0.5, 0.75)]
            + [(f"{b}b fixed {c}", "fixed", c, b) for b in (8, 6) for c in (8, 16, 32)])


def vname(v):
    return v[0]


def make(v):
    return vi.make_decoder(v[3], v[1], v[2]) if v[1] != "float" else fec.viterbi


def llrs(md, snr_db, n, seed):
    rng = np.random.default_rng(seed)
    info = rng.integers(0, 2, (n, K))
    syms = np.stack([fec.encode_block(i, md) for i in info])
    nv = 10 ** (-snr_db / 10)
    y = syms + np.sqrt(nv / 2) * (rng.standard_normal(syms.shape) + 1j * rng.standard_normal(syms.shape))
    n_tx = fec.coded_bits(K, md["rate"])
    llr = fec.soft_demap(y, nv, md["bits_per_symbol"])[:, :n_tx]
    return info, fec.depuncture(fec.deinterleave(llr), md["rate"], 2 * (K + 6))


def calib(arg):
    mi, seed, n = arg
    md = fec.MODES[mi]
    lo, hi = -2.0, 30.0
    for it in range(7):
        mid = 0.5 * (lo + hi)
        info, full = llrs(md, mid, n, seed + it)
        cer = np.mean(np.any(fec.viterbi(full, K) != info, axis=1))
        lo, hi = (mid, hi) if cer > 0.1 else (lo, mid)
    return mi, 0.5 * (lo + hi)


def cell(arg):
    mi, snr, seed, n = arg
    md = fec.MODES[mi]
    info, full = llrs(md, snr, n, seed)
    ref = fec.viterbi(full, K)
    res = {"err": {}, "ident": {}, "stats": {}}
    for v in VARIANTS:
        st = {}
        dec = make(v) if v[1] == "float" else vi.make_decoder(v[3], v[1], v[2], stats=st)
        out = dec(full, K)
        res["err"][vname(v)] = int(np.any(out != info, axis=1).sum())
        res["ident"][vname(v)] = int(np.all(out == ref, axis=1).sum())
        res["stats"][vname(v)] = st
    return res


def snr_at(snrs, cers, n):
    """SNR at 10 % CER by a least-squares line through logit(CER) (counts clipped to 0.5..n-0.5)."""
    p = np.clip(np.asarray(cers) * n, 0.5, n - 0.5) / n
    z = np.log(p / (1 - p))
    s, c = np.polyfit(snrs, z, 1)
    return float((np.log(0.1 / 0.9) - c) / s)


def main():
    ap = argparse.ArgumentParser()
    add_jobs_argument(ap)
    ap.add_argument("--n", type=int, default=300, help="codewords per cell")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "analysis", "results", "viterbi_int_20261029"))
    a = ap.parse_args()
    n = 40 if a.quick else a.n
    t0 = time.time()
    seeds = spawn_seeds(20261029, 100)
    thr = dict(pmap(calib, [(i, seeds[i], max(40, n // 3)) for i in range(len(fec.MODES))], jobs=a.jobs))
    print("calibrated", {fec.MODES[i]["name"]: round(v, 2) for i, v in thr.items()}, f"{time.time()-t0:.0f}s", flush=True)
    cells = [(i, thr[i] + o, seeds[20 + 4 * i + j], n) for i in range(len(fec.MODES)) for j, o in enumerate(OFFS)]
    res = pmap(cell, cells, jobs=a.jobs)
    out = {"K": K, "n_per_point": n, "offsets_db": OFFS, "modes": {}}
    for i, md in enumerate(fec.MODES):
        rs = res[4 * i:4 * i + 4]
        snrs = [thr[i] + o for o in OFFS]
        m = {"snr_10pct_float_calib": thr[i], "variants": {}}
        base = None
        for v in VARIANTS:
            nm = vname(v)
            cer = [r["err"][nm] / n for r in rs]
            s10 = snr_at(snrs, cer, n)
            if base is None:
                base = s10
            sat = max(r["stats"][nm].get("sat_events", 0) for r in rs)
            spr = max(r["stats"][nm].get("max_spread", 0) for r in rs)
            m["variants"][nm] = {"cer": cer, "snr10": s10, "loss_db": s10 - base,
                                 "ident": float(np.mean([r["ident"][nm] / n for r in rs])), "sat_events": sat, "max_spread": spr}
        out["modes"][md["name"]] = m
    os.makedirs(a.out, exist_ok=True)
    if not a.quick:
        with open(os.path.join(a.out, "results.json"), "w") as f:
            json.dump(out, f, indent=1)
    names = [vname(v) for v in VARIANTS[1:]]
    print(f"{'variant':20s} {'mean loss dB':>12s} {'max loss':>9s} {'min ident':>10s} {'sat':>5s} {'spread':>7s}")
    for nm in names:
        vs = [out["modes"][k]["variants"][nm] for k in out["modes"]]
        print(f"{nm:20s} {np.mean([x['loss_db'] for x in vs]):12.3f} {max(x['loss_db'] for x in vs):9.3f} "
              f"{min(x['ident'] for x in vs):10.4f} {max(x['sat_events'] for x in vs):5d} {max(x['max_spread'] for x in vs):7d}")
    print(f"{time.time()-t0:.0f} s")


if __name__ == "__main__":
    main()
