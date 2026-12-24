# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0034 item 2 (and the receiver part of item 3): float32 and quantised-Viterbi study of the frame v1 receiver (modem.precision).

    python3 sim/precision_study.py [--bursts 200] [--jobs N] [--out analysis/results/precision_20261029/results.json]
    python3 sim/precision_study.py --part long [--out ...]      (long-input checks: power edges and CFO phase over a 60 s stream)

Signal model as sim/real_threshold.py (acs_sim.one without interferer: 226.4 kS/s, unit-variance white noise, one 250-byte v1 burst
in a 0.25 s context, SNR in 34 kHz), plus a carrier offset of +-1..5 kHz (random) so that the derotation is exercised. Grid per mode and
rate: the real 10 % point of analysis/results/real_threshold_20261028 + DELTAS. Every burst is decoded once per variant (VARIANTS:
float64 baseline, each stage in float32 alone, CFO phase variants, all stages together, quantised Viterbi of sim/viterbi_int), so the
variants are paired; acs_sim.own_loss gives the SNR at 10 % PER per variant and its difference to the baseline with a paired bootstrap.
Bit identity: per burst the decoded result (header fields and payload bits, or the failure) against the baseline; the fixed set of
the task is the cells at delta 0 and +1 dB (33 mode/rate combinations x 2 x bursts).
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import rx_v1  # noqa: E402
from analysis import rx_v1_sync as S  # noqa: E402
from modem import fec, precision as PR  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import acs_sim as A  # noqa: E402
import impulse_sim as IS  # noqa: E402
import viterbi_int as VI  # noqa: E402

DELTAS = (-1.0, -0.5, 0.0, 0.5, 1.0)
IDENT_DELTAS = (0.0, 1.0)
OFF = 10 ** 8                  # stream position of the derotation phase (7.4 min at 226.4 kS/s)
ALL = PR.STAGES
VARIANTS = {
    "float64": {},
    **{f"f32:{s}": {"f32": (s,)} for s in ALL},
    "cfo:f32@0": {"cfo": "float32"},
    "cfo:f32@1e6": {"cfo": "float32", "offset": 10 ** 6},
    "cfo:f32@1e8": {"cfo": "float32", "offset": OFF},
    "cfo:rotator@1e8": {"cfo": "rotator", "offset": OFF},
    "f32:all+rotator": {"f32": ALL, "cfo": "rotator", "offset": OFF},
    "q8": {"viterbi": ("q", 8, 0.5)},
    "q6": {"viterbi": ("q", 6, 0.75)},
    "f32:all+rotator+q8": {"f32": ALL, "cfo": "rotator", "offset": OFF, "viterbi": ("q", 8, 0.5)},
}
_DEC = {}


def configure(name):
    v = dict(VARIANTS[name])
    q = v.pop("viterbi", None)
    if q is not None:
        if q not in _DEC:
            _DEC[q] = VI.make_decoder(llr_bits=q[1], scale_mode="adaptive", target=q[2])
        v["viterbi"] = _DEC[q]
    PR.configure(**v)


def signal(cell, seed):
    rng = np.random.default_rng(seed)
    seq = int(rng.integers(0, 0x10000))
    s = IS.wanted(cell["mode"], cell["rate"], seq)
    cfo = rng.choice((-1, 1)) * rng.uniform(1e3, 5e3)
    pad = int(IS.PAD_S * F.FS)
    n = max(len(s) + 2 * pad, int(IS.CTX_S * F.FS))
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x[pad:pad + len(s)] += np.sqrt(10 ** (cell["snr_db"] / 10) * IS.NOISE34) * s * np.exp(2j * np.pi * cfo * np.arange(len(s)) / F.FS)
    return x, seq


def outcome(bursts, seq):
    """(ok, digest of what was decoded for this burst)."""
    for b in bursts:
        if b["hdr_ok"] and b["header"].seq == seq:
            pay = b.get("payload")
            bits = b"" if pay is None else bytes(pay)
            d = hashlib.sha1(repr(b["header"]).encode() + bits + repr(b.get("cw_ok")).encode()).hexdigest()[:12]
            return bool(b["pay_ok"]), d
    return False, "none"


def one(task):
    cell, seed, names = task
    x, seq = signal(cell, seed)
    res = {}
    try:
        for v in names:
            configure(v)
            res[v] = outcome(rx_v1.receive(x), seq)
    finally:
        PR.reset()
    return res


def run(cells, nb, jobs, seed, names):
    tasks = [(c, s, names) for c in cells for s in spawn_seeds(seed + c["seed_idx"], nb)]
    out = pmap(one, tasks, jobs=jobs, chunksize=4)
    rows = []
    for k, c in enumerate(cells):
        rs = out[k * nb:(k + 1) * nb]
        for v in names:
            rows.append(c | {"variant": v, "bursts": nb, "per": 1 - sum(r[v][0] for r in rs) / nb,
                             "ok": "".join("1" if r[v][0] else "0" for r in rs),
                             "same": "".join("1" if r[v][1] == r["float64"][1] else "0" for r in rs)})
    return rows


def identity(rows):
    """Per variant: bursts of the identity set (IDENT_DELTAS) with the same decoded result as float64, and the outcome flips."""
    out = {}
    for v in dict.fromkeys(r["variant"] for r in rows):
        base = {(r["mode"], r["rate"], r["delta_db"]): r["ok"] for r in rows if r["variant"] == "float64"}
        sel = [r for r in rows if r["variant"] == v and r["delta_db"] in IDENT_DELTAS]
        n = sum(len(r["same"]) for r in sel)
        same = sum(r["same"].count("1") for r in sel)
        lost = sum(sum(a == "1" and b == "0" for a, b in zip(base[(r["mode"], r["rate"], r["delta_db"])], r["ok"])) for r in sel)
        won = sum(sum(a == "0" and b == "1" for a, b in zip(base[(r["mode"], r["rate"], r["delta_db"])], r["ok"])) for r in sel)
        out[v] = {"bursts": n, "identical": same, "identical_frac": same / n if n else None, "lost_vs_float64": lost, "won_vs_float64": won}
    return out


def summary(fits, names):
    """Per variant: mean / max of the SNR difference at 10 % PER to float64 over the mode/rate combinations, and the worst one with its se."""
    out = {}
    for v in names:
        f = [x for x in fits if x["variant"] == v]
        d = np.array([x["d_vs_base"] for x in f])
        w = f[int(np.argmax(d))]
        out[v] = {"mean_db": float(d.mean()), "max_db": float(d.max()), "min_db": float(d.min()), "worst": f"{w['mode']}@{w['rate']}",
                  "worst_se_db": w["d_se"], "combos_above_2se": int(sum(x["d_vs_base"] > 2 * x["d_se"] for x in f))}
    return out


def edges_windowed(y, win_ms=8.0, ratio=1.15):
    """S.energy_steps with the window sums computed directly in float32 (a running sum re-started every window, no growing
    accumulator: what a streaming C++ detector would do) instead of differences of the cumulative sum."""
    from scipy.signal import find_peaks, oaconvolve, resample_poly
    z = resample_poly(y.astype(np.complex64), 1, 4)
    P = (np.abs(z) ** 2).astype(np.float32)
    W = int(win_ms * 1e-3 * F.FS / 4)
    ws = oaconvolve(P, np.ones(W, np.float32))[W - 1:]          # ws[i] = sum P[i:i + W]
    t = np.arange(W, len(P) - W)
    after, before = ws[t] / W, ws[t - W] / W
    r = after / np.maximum(before, 1e-12 * max(after.max(), 1e-30))
    pk, _ = find_peaks(r.astype(np.float64), height=ratio, distance=W)
    return [int(4 * t[i]) for i in pk]


def _cmp_edges(e64, e, starts):
    a, b = set(e64), set(e)
    near = lambda v: any(abs(v - t * F.FS) < 0.05 * F.FS for t in starts)   # noqa: E731
    return {"n": len(e), "identical": e64 == e, "only_float64": len(a - b), "only_float32": len(b - a),
            "differing_near_bursts": sum(near(v) for v in a ^ b), "bursts_with_edge": int(sum(any(abs(v - t * F.FS) < 0.01 * F.FS for v in e) for t in starts))}


def main_long(a):
    """Power edges (cumulative sums) and the CFO phase over a 60 s stream: float32 against float64."""
    rng = np.random.default_rng(34)
    n = int(60 * F.FS)
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    starts = np.arange(1.0, 59.0, 2.0)
    for k, t in enumerate(starts):
        s = IS.wanted("QPSK 1/2", F.RATE_LABELS[k % 3], k)
        i = int(t * F.FS)
        x[i:i + len(s)] += np.sqrt(10 ** (5.0 / 10) * IS.NOISE34) * s
    res = {"stream_s": 60, "bursts": len(starts), "snr_db": 5.0}
    e64 = S.energy_steps(x)
    PR.configure(f32=("edges",))
    e32 = S.energy_steps(x)
    PR.reset()
    res["edges"] = {"float64": _cmp_edges(e64, e64, starts), "float32_cumsum": _cmp_edges(e64, e32, starts),
                    "float32_window_sums": _cmp_edges(e64, edges_windowed(x), starts), "edges_per_s_noise": len(e64) / 60}
    ph = {}
    for mode, offs in (("float32", (0, 10 ** 6, 10 ** 7, 10 ** 8)), ("rotator", (10 ** 8, 10 ** 9))):
        for off in offs:
            PR.configure(cfo=mode, offset=off)
            k = np.arange(4096)
            z = PR.rotator(len(k), 5e3, 0, F.FS)
            e = np.angle(z * np.exp(2j * np.pi * 5e3 * (k + off) / F.FS))
            e -= np.angle(np.mean(np.exp(1j * e)))
            ph[f"{mode}@{off:.0e}"] = {"rms_rad": float(np.sqrt(np.mean(e ** 2))), "max_rad": float(np.abs(e).max())}
    PR.reset()
    res["cfo_phase_error_5khz"] = ph
    from analysis import channel_filter as CF, impulse_blanker as IB
    from scipy.signal import oaconvolve
    seg = x[:int(10 * F.FS)]
    h = CF.taps()
    y64, y32 = CF.apply(seg, h), oaconvolve(seg.astype(np.complex64), h.astype(np.float32), mode="same")
    bh = IB.side_bands(F.FS, 0.0, IB.Params())[0]
    from scipy import signal as sg
    hb = sg.firwin(IB.NTAPS, (bh[1] - bh[0]) / 2, fs=F.FS) * np.exp(2j * np.pi * (bh[0] + bh[1]) / 2 * np.arange(IB.NTAPS) / F.FS)
    b64, b32 = oaconvolve(seg, hb, mode="same"), oaconvolve(seg.astype(np.complex64), hb.astype(np.complex64), mode="same")
    rel = lambda u, v: float(10 * np.log10(np.mean(np.abs(u - v) ** 2) / np.mean(np.abs(u) ** 2)))   # noqa: E731
    res["filters_float32_error_db"] = {"channel_filter_125": rel(y64, y32), "blanker_side_band_fir": rel(b64, b32), "dtype": str(y32.dtype)}
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", default="grid", choices=("grid", "long"))
    ap.add_argument("--bursts", type=int, default=200)
    ap.add_argument("--variants", default=None, help="comma-separated subset of VARIANTS (float64 is always included)")
    ap.add_argument("--combos", type=int, default=None, help="only the first N mode/rate combinations (quick check)")
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "precision_20261029" / "results.json")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    if a.part == "long":
        res = main_long(a)
        a.out.with_name("long.json").write_text(json.dumps(res, indent=1))
        print(json.dumps(res, indent=1))
        return
    names = ["float64"] + [v for v in (a.variants.split(",") if a.variants else VARIANTS) if v != "float64"]
    thr = A.real_thresholds()
    combos = [(m, r) for r in F.RATE_LABELS for m in (md["name"] for md in fec.MODES)][:a.combos]
    cells = [{"mode": m, "rate": r, "delta_db": d, "snr_db": thr[(m, r)] + d, "seed_idx": ci * len(DELTAS) + di}
             for ci, (m, r) in enumerate(combos) for di, d in enumerate(DELTAS)]
    rows = run(cells, a.bursts, a.jobs, 3400, names)
    fits = A.own_loss([r | {"snr_db": r["snr_db"]} for r in rows], a.bursts, base="float64")
    res = {"bursts": a.bursts, "deltas_db": DELTAS, "variants": {v: {k: (list(x) if isinstance(x, tuple) else x) for k, x in VARIANTS[v].items()} for v in names},
           "summary": summary(fits, names), "identity": identity(rows), "fits": fits, "cells": rows}
    a.out.write_text(json.dumps(res, indent=1))
    for v in names:
        s, i = res["summary"][v], res["identity"][v]
        print(f"{v:<22} dSNR10 mean {s['mean_db']:+.3f} max {s['max_db']:+.3f} dB ({s['worst']}, se {s['worst_se_db']:.3f}), "
              f">2se {s['combos_above_2se']}, identical {i['identical_frac']:.4f}, lost {i['lost_vs_float64']} won {i['won_vs_float64']}")
    print("wrote", a.out)


if __name__ == "__main__":
    main()
