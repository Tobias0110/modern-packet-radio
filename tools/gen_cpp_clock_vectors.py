# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 3b: vectors for the C++ sample-clock grid search (cpp/src/rx/clock_grid.h, stage 17): kind "clock_grid"
(cpp/tests/vectors/clock_grid.json + clock_grid_mf.i16). Called by tools/gen_cpp_rx_vectors.py (build_clock_grid); nothing is written here.
Reference = analysis/rx_v1.py sample_clock with the default "full" grid (clock_grid_search wrapped to record the 13 costs), double precision, on the matched-filter
stream rounded to the stored int16 values (stream = float32(q x scale), the same float32 values in C++).

Cases (seeded, every number stored):
  real       the stored burst of sim/vectors/stages/bursts.json (16-QAM 5/6, 300 B, +35 ppm applied): the mf stream, p0 and the pilots captured from the call of
             rx_v1.receive; the stored payload_stage.sfo_ppm (tolerance 0.5 ppm of the stage vectors) is part of the case. The 40 B burst of the same file has too few pilots (skip).
  synthetic  raised-cosine pulses (roll-off 0.2) at p0 + sps (1 + eps 1e-6) k for training + data + pilots, a 2-path channel (0.2 at half a symbol), noise; applied
             clock offsets across the range (edges +-90 and beyond, between grid points, 0), bits per symbol 2 / 4 / 6, pilot spacings 8 / 16 / 32, payload sps 8 / 16,
             exactly 30 pilots (searched); near ties = an applied offset found by bisection where two neighbouring grid costs are equal to about 1e-6 relative.
  skip       fewer than 30 pilots (28, 29 at spacing 16, 28 at spacing 72): ppm 0, no evaluation, no samples stored.
Compare (cpp/tests/clock_grid_vectors.cpp): costs within 1e-5 relative, the argmin identical except ties (cpp/tools/tie_rule.h kind clock_grid_argmin),
ppm within the stated bound, clock_grid_pick on the Python costs equal to the Python ppm.
"""
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

SEED = 75170
SPACINGS_IN_USE = (8, 16, 32, 72)
GRID = np.arange(-90.0, 91.0, 15.0)
STAGE_DIR = REPO / "sim" / "vectors" / "stages"
BURST = "d16qam56_300B_cfo-4k2_sfo35"


def fl(x):
    return float("%.9g" % x)


def quantise(mf):
    """int16 interleaved (scale chosen from the peak) and the float32 stream both sides use: float32(q) x float32(scale)."""
    peak = float(max(np.max(np.abs(mf.real)), np.max(np.abs(mf.imag))))
    scale = np.float32(peak / 32767.0)
    qr = np.rint(mf.real / float(scale)).astype(np.int16)
    qi = np.rint(mf.imag / float(scale)).astype(np.int16)
    stream = (qr.astype(np.float32) * scale + 1j * (qi.astype(np.float32) * scale)).astype(np.complex64)
    inter = np.empty(2 * len(mf), "<i2")
    inter[0::2], inter[1::2] = qr, qi
    return inter, float(scale), stream


def reference(stream, p0, sp, pil, bps, half):
    """sample_clock of rx_v1 on the stream; returns (ppm, the 13 costs)."""
    from analysis import rx_v1 as RX
    from sounder import frame_v1 as F
    n_sym = F.TRAIN_LEN + int(pil[-1]) + 1
    ref = F.pilot_values(len(pil), bps)
    seen = []
    orig = RX.clock_grid_search

    def wrapped(grid, cost, n):
        assert grid == "full"
        return orig(grid, lambda e: (seen.append(float(cost(e))), seen[-1])[1], n)

    RX.clock_grid_search = wrapped
    try:
        ppm = RX.sample_clock(stream.astype(complex), p0, sp, np.asarray(pil), ref, half, n_sym=n_sym)
    finally:
        RX.clock_grid_search = orig
    return float(ppm), seen


def levels(bps):
    if bps == 2:
        return np.array([-1.0, 1.0]) / np.sqrt(2.0) / 1.0, 1
    m = {4: (np.array([-3.0, -1.0, 1.0, 3.0]), 10.0), 6: (np.array([-7.0, -5.0, -3.0, -1.0, 1.0, 3.0, 5.0, 7.0]), 42.0)}[bps]
    return m[0] / np.sqrt(m[1]), 1


def rc(x, a=0.2):
    x = np.asarray(x, float)
    d = 1.0 - (2 * a * x) ** 2
    s = np.sinc(x)
    out = np.where(np.abs(d) < 1e-9, np.pi / 4 * s, s * np.cos(np.pi * a * x) / np.where(np.abs(d) < 1e-9, 1.0, d))
    return np.where(np.abs(x) > 10.0, 0.0, out)


def synth(seed, sp, spacing, n_data, bps, eps, snr_db=50.0):
    """(mf, p0, pil): the matched-filter stream of training + data + pilots with a receiver clock error eps ppm; the draws do not depend on eps."""
    from sounder import frame_v1 as F
    rng = np.random.default_rng(seed)
    mask = F.pilot_mask(n_data, spacing)
    pil = np.flatnonzero(mask)
    lev, _ = levels(bps)
    block = np.zeros(len(mask), complex)
    nd = int((~mask).sum())
    if bps == 2:
        block[~mask] = (rng.choice(lev, nd) + 1j * rng.choice(lev, nd)) * 1.0
    else:
        block[~mask] = rng.choice(lev, nd) + 1j * rng.choice(lev, nd)
    block[mask] = F.pilot_values(len(pil), bps)
    sym = np.r_[F.TRAINING, block]
    margin = 12
    n = (margin + len(sym) + margin) * sp
    p0 = float(margin * sp)
    pos = p0 + sp * (1 + eps * 1e-6) * np.arange(len(sym))
    mf = np.zeros(n, complex)
    off = np.arange(-10 * sp, 10 * sp + 1)
    for k, a in enumerate(sym):
        t = np.floor(pos[k]).astype(int) + off
        ok = (t >= 0) & (t < n)
        mf[t[ok]] += a * rc((t[ok] - pos[k]) / sp)
    echo = np.zeros(n, complex)
    echo[sp // 2:] = mf[:n - sp // 2]
    mf = mf + 0.2 * np.exp(1j) * echo
    sig = np.sqrt(np.mean(np.abs(mf) ** 2))
    sd = sig * 10 ** (-snr_db / 20) / np.sqrt(2)
    mf = mf + sd * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    return mf, p0, pil


def tie_search(seed, sp, spacing, n_data, bps, lo, hi):
    """Applied offset in [lo, hi] where the two best neighbouring grid costs are (nearly) equal: scan, bisect, then a fine scan for the smallest relative difference."""
    from analysis import rx_v1 as RX
    half = RX.half_window(sp)

    def costs(e):
        mf, p0, pil = synth(seed, sp, spacing, n_data, bps, e)
        _, _, stream = quantise(mf)
        return reference(stream, p0, sp, pil, bps, half)[1]

    scan = np.arange(lo, hi + 1e-9, 1.0)
    best = [int(np.argmin(costs(e))) for e in scan]
    for k in range(len(scan) - 1):
        if best[k] != best[k + 1] and abs(best[k] - best[k + 1]) == 1:
            i, j = sorted((best[k], best[k + 1]))
            a, b = scan[k], scan[k + 1]

            def diff(e):
                c = costs(e)
                return (c[i] - c[j]) / max(c[i], c[j])

            da = diff(a)
            for _ in range(40):
                m = 0.5 * (a + b)
                dm = diff(m)
                if (dm > 0) == (da > 0):
                    a, da = m, dm
                else:
                    b = m
            cand = [(abs(diff(e)), e) for e in np.linspace(a - 0.02, b + 0.02, 300)]
            return min(cand)[1], min(cand)[0]
    raise RuntimeError("no argmin change found")


def capture_real():
    """The mf stream and the arguments of sample_clock of the stored burst, from the call inside receive()."""
    from analysis import rx_v1 as RX
    y = np.fromfile(STAGE_DIR / f"burst_rx_{BURST}.cf32", np.float32).view(np.complex64).astype(complex)
    seen = []
    orig = RX.sample_clock

    def spy(mf, p0, sp, pil, ref, half, n_sym=None):
        seen.append((np.array(mf), p0, sp, np.array(pil), np.array(ref), half, n_sym))
        return orig(mf, p0, sp, pil, ref, half, n_sym)

    RX.sample_clock = spy
    try:
        res = RX.receive(y)
    finally:
        RX.sample_clock = orig
    assert len(seen) == 1
    return seen[0], res


def build_clock_grid():
    from analysis import rx_v1 as RX
    from sounder import frame_v1 as F
    assert RX.SFO_GRID == "full" and RX.SFO_MIN_PILOTS == 30
    files = []   # int16 blocks
    state = {"n": 0}
    cases = []

    def add(name, group, mf, p0, sp, pil, bps, half, extra=None):
        c = {"name": name, "group": group, "sps": sp, "bits_per_symbol": bps, "half": half, "p0": fl(p0), "pilots": [int(v) for v in pil]}
        if len(pil) < RX.SFO_MIN_PILOTS:
            c.update({"offset": 0, "count": 0, "scale": 0.0, "ppm": 0.0, "evaluations": 0, "best": -1, "costs": []})
        else:
            inter, scale, stream = quantise(mf)
            ppm, costs = reference(stream, p0, sp, pil, bps, half)
            assert len(costs) == 13
            c.update({"offset": state["n"], "count": len(mf), "scale": scale, "ppm": fl(ppm), "evaluations": 13, "best": int(np.argmin(costs)),
                      "costs": [fl(v) for v in costs]})
            files.append(inter)
            state["n"] += len(mf)
        if extra:
            c.update(extra)
        cases.append(c)

    (mf, p0, sp, pil, ref, half, n_sym), res = capture_real()
    stored = float(RX.receive.__globals__["np"].float64(0))   # placeholder replaced below
    import json
    stored = json.load(open(STAGE_DIR / "bursts.json"))["rx"][BURST]["payload_stage"]["sfo_ppm"]
    bps = 4
    assert np.allclose(ref, F.pilot_values(len(pil), bps))
    add("real_" + BURST, "real", mf, p0, sp, pil, bps, half, {"stored_ppm": fl(stored), "stored_bound": 0.5, "applied_ppm": 35.0})

    # skip cases: pilots below 30
    for name, sp_, spacing, n_data in (("skip_28_spacing16", 8, 16, 420), ("skip_29_spacing16", 8, 16, 435 - 15), ("skip_28_spacing72", 8, 72, 1900)):
        mask = F.pilot_mask(n_data, spacing)
        pil_ = np.flatnonzero(mask)
        assert len(pil_) < 30, (name, len(pil_))
        add(name, "skip", None, 0.0, sp_, pil_, 2, RX.half_window(sp_))

    def syn(name, group, seed, sp_, spacing, n_data, bps, eps, extra=None):
        mf_, p0_, pil_ = synth(SEED + seed, sp_, spacing, n_data, bps, eps)
        add(name, group, mf_, p0_, sp_, pil_, bps, RX.half_window(sp_), dict({"applied_ppm": fl(eps)}, **(extra or {})))

    syn("edge_plus", "edge", 1, 8, 8, 210, 2, 100.0)
    syn("edge_minus", "edge", 2, 8, 8, 210, 2, -100.0)
    syn("between_37_5", "between", 3, 8, 8, 210, 4, 37.5)
    syn("centre_zero", "centre", 4, 8, 8, 210, 2, 0.0)
    syn("exactly_30_pilots", "length", 5, 8, 16, 435, 2, -20.0)
    syn("spacing16_64qam", "mode", 6, 8, 16, 450, 6, 52.0)
    syn("spacing32_16qam", "mode", 7, 8, 32, 930, 4, -67.0)
    syn("sps16_spacing8", "rate", 8, 16, 8, 210, 6, 23.0)
    for k, (lo, hi, spacing, n_data, bps) in enumerate(((5.0, 30.0, 8, 210, 2), (-40.0, -10.0, 8, 210, 4))):
        eps, rel = tie_search(SEED + 20 + k, 8, spacing, n_data, bps, lo, hi)
        syn(f"near_tie_{k}", "tie", 20 + k, 8, spacing, n_data, bps, eps, {"tie_rel_python": fl(rel)})

    blob = np.concatenate(files).astype("<i2").tobytes()
    j = {"kind": "clock_grid", "generator": "tools/gen_cpp_clock_vectors.py", "seed": SEED, "reference": "analysis/rx_v1.py sample_clock, SFO_GRID full",
         "file": "clock_grid_mf.i16", "format": "int16 little-endian, interleaved re / im; stream sample = float32(q) x float32(scale)",
         "tolerances": {"costs": "1e-5 relative", "argmin": "identical except ties (neighbouring costs within 1e-6 relative, cpp/tools/tie_rule.h kind clock_grid_argmin)",
                        "ppm": "see the checker", "pick": "clock_grid_pick on the Python costs = the Python ppm to 1e-9"},
         "cases": cases}
    return j, {"clock_grid_mf.i16": blob}


if __name__ == "__main__":
    j, f = build_clock_grid()
    for c in j["cases"]:
        print(c["name"], c["group"], c.get("applied_ppm"), c["ppm"], c["best"], c["count"], c.get("tie_rel_python"))
    print({k: len(v) for k, v in f.items()})
