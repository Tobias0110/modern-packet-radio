# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0054 item 2: idle-load reduction study (Python, simulation). Compares the cheapest equivalent idle pipelines at 226.4 kS/s.

    python3 -m analysis.idle_load_0054 --part ops    [--seconds 20] [--out DIR]               operation counts and Python time per s of input (noise)
    python3 -m analysis.idle_load_0054 --part equal  [--seconds 5]                            exact variants against the baseline (rounding only)
    python3 -m analysis.idle_load_0054 --part pd     [--bursts 400] [--jobs N] [--variants ..]  detection curve, base mode QPSK 1/2 at 7.08k, thr -8..0 dB
    python3 -m analysis.idle_load_0054 --part ladder [--bursts 20] [--jobs N]                 all 33 mode/rate pairs at threshold SNR (detection, header)
    python3 -m analysis.idle_load_0054 --part noise  [--chunks 5000 --seconds 20] [--jobs N]  false candidates, gate pass rate, tail of the coarse peak on noise
    python3 -m analysis.idle_load_0054 --part tail                                            extreme-value extrapolation from the noise chunks
    python3 -m analysis.idle_load_0054 --part int16                                           fixed-point estimate of the channel filter
    (default --out analysis/results/idle_load_0054; --jobs through modem/parallel.py; the noise and pd parts write one small file per chunk /
    per cell and skip the files that exist, so an interrupted run resumes.)

Reference: burst search v2 (analysis.rx_v1_search, ADR 0025), the channel-select filter (analysis.channel_filter, ADR 0023). Neither is changed;
the variants live here. Field path of the idle receiver: x -> channel filter (125 taps, 226.4 kS/s) -> decimation by 4 (81 taps) -> power edges ->
per edge: ranking (periodograms), coherent coarse search per hypothesis (matched filter + 64-symbol preamble FFT), fine stage.

Front ends (all give z[m] at input index 4m, as rx_v1_search.decimate):
  base      oaconvolve with the 125 taps, then the 81-tap decimator (what the receiver does).
  sym       the same two filters in folded form (symmetric taps: x[n+k] + x[n-k] added first). Same output up to rounding.
  comp      one polyphase filter with the 205 taps of channel filter * decimator, only every 4th output. Same output up to rounding
            (and at the very ends of the stream).
  fused     the 125 channel-filter taps used as the decimating filter directly (the channel filter already stops everything above 25 kHz
            at 70 dB, so the decimator's anti-alias job is done). Not bit-equal: the decimator's own slope in 17..25 kHz is missing.
Idle receiver: only z is needed while no burst is being decoded; the full-rate filtered stream is computed for a burst on demand (ring buffer).

Searches: variant = (front end, gate). A gate is a cheaper first detector: coherent coarse search on a thinned grid (half-symbol positions,
fewer bins, optionally only the best-ranked hypothesis); the full search of rx_v1_search runs only if the gate's peak rho reaches the gate
threshold. So the candidates of a gated variant are a subset of the baseline's (same edges, same full search where it runs): its false-alarm
rate cannot be higher; only detections can be lost, and that is what the pd / ladder parts measure.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import scipy.fft
from scipy import signal as sps

from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from sounder import frame_v1 as F

from . import channel_filter as CF, rx_v1_search as RS

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "idle_load_0054"
FS = F.FS
D = RS.D
L = F.PREAMBLE_LEN
H_C = CF.taps()                         # 125 taps, centre 62
H_D = RS.decimator_taps()               # 81 taps, centre 40
H_COMP = np.convolve(H_C, H_D)          # 205 taps, centre 102
H_MF = RS._H_MF                         # 129 taps (RRC at 8 sps)

# ---------------------------------------------------------------- front ends


def fir_sym(x, h):
    """Centred 'same' FIR with an odd symmetric h, folded form: y[n] = h[c] x[n] + sum_k h[c+k] (x[n+k] + x[n-k]); zeros outside x."""
    c = len(h) // 2
    xp = np.r_[np.zeros(c, x.dtype), x, np.zeros(c, x.dtype)]
    n = len(x)
    y = h[c] * xp[c:c + n]
    for k in range(1, c + 1):
        y = y + h[c + k] * (xp[c + k:c + k + n] + xp[c - k:c - k + n])
    return y


def dec_sym(x, h, d=D):
    """z[m] = h[c] x[4m] + sum_k h[c+k] (x[4m+k] + x[4m-k]) (zeros outside x), m < ceil(len/4): a polyphase decimating FIR, folded."""
    c = len(h) // 2
    n = len(x)
    m = (n + d - 1) // d
    xp = np.r_[np.zeros(c, x.dtype), x, np.zeros(c + d, x.dtype)]
    z = h[c] * xp[c:c + d * m:d]
    for k in range(1, c + 1):
        z = z + h[c + k] * (xp[c + k:c + k + d * m:d] + xp[c - k:c - k + d * m:d])
    return z


def dec_poly(x, h, d=D):
    """The same decimating FIR as dec_sym, as scipy's C polyphase upfirdn (plain taps, no folding): the form to time in Python."""
    c = len(h) // 2
    pad = (-c) % d                                   # makes the centre a multiple of d, so output j = m + (c + pad) / d
    m = (len(x) + d - 1) // d
    j0 = (c + pad) // d
    return sps.upfirdn(h, np.r_[np.zeros(pad, x.dtype), x], 1, d)[j0:j0 + m]


FRONT_ENDS = {
    "base": lambda y: RS.decimate(CF.apply(y, H_C)),                       # the receiver's path
    "sym": lambda y: dec_sym(fir_sym(y, H_C), H_D),                        # the same two filters, folded form
    "comp": lambda y: dec_poly(y, H_COMP),                                 # composite 205 taps, polyphase 4:1
    "comp_sym": lambda y: dec_sym(y, H_COMP),                              # the same, folded
    "fused": lambda y: dec_poly(y, H_C),                                   # 125 taps as the decimating filter, polyphase 4:1
    "fused_sym": lambda y: dec_sym(y, H_C),                                # the same, folded
}
# the decimator of rx_v1_search is causal with delay 40 and decimates the filtered stream: z[m] = sum_k h[k] f[4m + 40 - k] = centred form
# sum_u h[40+u] f[4m - u] only if f is shifted: RS.decimate puts sample m at input index 4m + 0 after the 40-sample delay, so the centred
# folded form is exactly what dec_sym computes; no extra alignment (checked by the 'equal' part).


# ---------------------------------------------------------------- gated search (copy of rx_v1_search.search_edge / detect with a gate)
_PRE_C = np.conj(F.PREAMBLE)
_K = np.arange(L)


class Counters(dict):
    def add(self, k, v=1):
        self[k] = self.get(k, 0) + v


def gate_stat(z, c, f_h, g, cnt):
    """Peak rho of the thinned coarse map for hypothesis f_h: positions every g['step'] decimated samples (4 = half symbol), +-SEARCH
    symbols, g['nfft'] bins. None near the stream ends (the gate then lets the edge through)."""
    st = g["step"]
    per = RS.SPSD // st                                  # preamble symbol spacing in grid steps
    npos = 2 * RS.SEARCH * per + 1
    start = c - RS.SEARCH * RS.SPSD
    before = RS.OPS.get("mf_macs", 0)
    m = RS.mf_grid(z, 0, f_h, start, npos + per * (L - 1), st)
    cnt.add("gate_mf_macs", RS.OPS.get("mf_macs", 0) - before)
    if m is None:
        return None
    M = m[np.arange(npos)[:, None] + per * _K[None, :]]
    Z = np.abs(scipy.fft.fft(M * _PRE_C[None, :], g["nfft"], axis=1)) ** 2
    cnt.add("gate_fft_points", npos * g["nfft"])
    cnt.add("gate_fft_flop", npos * 5 * g["nfft"] * np.log2(g["nfft"]))
    rho = Z / (L * np.maximum(np.sum(np.abs(M) ** 2, 1), 1e-30)[:, None])
    return float(rho.max())


def search_edge(z, edge, gate, cnt, info):
    """rx_v1_search.search_edge (defaults, no progressive ranking) with an optional gate after the ranking."""
    c = int(round((edge + RS.RRC_DELAY) / D))
    e = int(round(edge / D))
    before = RS.OPS.get("fft_points", 0)
    rk = RS.rank_hypotheses(z, 0, e)
    cnt.add("rank_fft_points", RS.OPS.get("fft_points", 0) - before)
    if rk is None:
        return None
    hyps = list(dict.fromkeys(rk[0][:RS.TOP_K] + [rk[2]]))
    info["rank_score"] = float(max(rk[1][h] for h in hyps))
    if gate is not None and gate.get("rank_thr") is not None and info["rank_score"] < gate["rank_thr"]:
        info["gated"] = True
        cnt.add("rank_gated")
        return None
    if gate is not None and gate.get("coherent", True):
        gh = hyps[:1] if gate["hyp"] == "top1" else hyps
        stats = [gate_stat(z, c, RS.HYPOTHESES[h], gate, cnt) for h in gh]
        if all(s is not None for s in stats):
            info["gate_stat"] = max(stats)
            cnt.add("gate_calls")
            if info["gate_stat"] < gate["thr"]:
                info["gated"] = True
                return None
            cnt.add("gate_pass")
    best, maps = None, []
    f0, m0 = RS.OPS.get("fft_points", 0), RS.OPS.get("mf_macs", 0)
    for hi in hyps:
        r = RS.coarse(z, 0, c, RS.HYPOTHESES[hi])
        if r is not None:
            maps.append((RS.HYPOTHESES[hi],) + r)
            if best is None or r[1].max() > best[2].max():
                best = maps[-1]
    cnt.add("coarse_calls", len(hyps))
    if best is None:
        return None
    info["coarse_peak"] = float(best[2].max())
    out = None
    for f_h, pos, rho in maps:
        if rho.max() < RS.FINE_RATIO * best[2].max():
            continue
        cells = RS._cells(z, 0, f_h, pos, rho, RS.AMBIGUITY_CELLS)
        if cells and (out is None or cells[0][2] > out[0][2]):
            out = cells
    if out:
        info["fine_rho"] = float(out[0][2])
    return out if out is not None else []


def detect(z, gate=None, ratio=1.15, cnt=None, stats=None):
    """Same output as rx_v1_search.detect(None, z=z, ratio=ratio) when gate is None. stats (list) receives the per-edge info dicts."""
    cnt = Counters() if cnt is None else cnt
    out = []
    edges = RS.window_edges(z, 8.0, ratio)
    cnt.add("edges", len(edges))
    for edge in edges:
        info = {}
        best = search_edge(z, edge, gate, cnt, info)
        if stats is not None:
            stats.append(info)
        if best and best[0][2] >= 0.3:
            if out and abs(out[-1]["cells"][0]["n0"] - best[0][0]) < 64 * F.BASE_SPS:
                if out[-1]["cells"][0]["rho"] >= best[0][2]:
                    continue
                out.pop()
            out.append({"cells": [{"n0": c[0], "cfo_hz": c[1], "rho": c[2]} for c in best], "edge": edge})
    cnt.add("candidates", len(out))
    return out


GATES = {
    "A": {"step": 4, "nfft": 128, "hyp": "all", "thr": 0.20},     # half-symbol grid, same hypotheses as the full search, same bins
    "B": {"step": 4, "nfft": 64, "hyp": "all", "thr": 0.20},      # 64 bins (no zero padding of the 64-symbol preamble)
    "C": {"step": 4, "nfft": 64, "hyp": "top1", "thr": 0.20},     # only the best-ranked CFO hypothesis
    "D": {"step": 4, "nfft": 64, "hyp": "all", "thr": 0.17},
    "E": {"step": 4, "nfft": 128, "hyp": "all", "thr": 0.17},
}
# variant name -> (front end, gate key or None, edge ratio)
VARIANTS = {
    "base": ("base", None, 1.15),
    "comp": ("comp", None, 1.15),
    "fused": ("fused", None, 1.15),
    "gateA": ("base", "A", 1.15), "gateB": ("base", "B", 1.15), "gateC": ("base", "C", 1.15), "gateD": ("base", "D", 1.15),
    "gateE": ("base", "E", 1.15),
    "edge1.20": ("base", None, 1.20), "edge1.25": ("base", None, 1.25),
    "fused+gateB": ("fused", "B", 1.15), "fused+gateD": ("fused", "D", 1.15),
}
PD_DEFAULT = ("base", "fused", "gateA", "gateB", "gateC", "gateD", "edge1.20", "fused+gateB")     # the PC run of 2026-11-05; the sim-box run adds fused+gateD


def run_variant(name, zs, cnt=None, stats=None):
    fe, gk, ratio = VARIANTS[name]
    return detect(zs[fe], GATES.get(gk), ratio, cnt, stats)


def front_ends_needed(names):
    return sorted({VARIANTS[n][0] for n in names})


# ---------------------------------------------------------------- operation model
def fir_flop(taps, outputs, sym=False):
    """Real taps on complex data: plain 4 flop per tap and output; folded 3 per tap (1 add + 1 MAC per pair, both components)."""
    return (3 * taps + 1 if sym else 4 * taps) * outputs


def fir_mult(taps, outputs, sym=False):
    return 2 * ((taps + 1) // 2 if sym else taps) * outputs


def frontend_ops(fe, fs=FS):
    """(mult/s, flop/s, mult/s plain-form, flop/s plain-form) of the front end per second of input, by stage."""
    n_in, n_out = fs, fs / D
    plain = {"base": [("channel filter 125 taps, 226.4 kS/s", 125, n_in), ("decimator 81 taps, 4:1", 81, n_out)],
             "comp": [("composite 205 taps, 4:1", 205, n_out)],
             "fused": [("decimating channel filter 125 taps, 4:1", 125, n_out)]}[{"sym": "base", "comp_sym": "comp", "fused_sym": "fused"}.get(fe, fe)]
    rows = []
    for name, t, n in plain:
        rows.append({"stage": name, "mult_plain": fir_mult(t, n), "flop_plain": fir_flop(t, n),
                     "mult_sym": fir_mult(t, n, True), "flop_sym": fir_flop(t, n, True)})
    return rows


BLANKER_FLOP = 5e6          # budget: 679 kS x about 8 flop (unchanged; the blanker precedes the filter and is not part of this study)
EDGES_FLOP = 1e6            # budget: window sums / power edges


def idle_budget(fe, cnt_per_s, gate_key=None, sym=False, mf_sym=None):
    """Mflop per second of input by stage for the idle receiver (budget conventions: 1 MAC = 2 flop, FFT 5 N log2 N). cnt_per_s: measured counters per s."""
    mf_sym = sym if mf_sym is None else mf_sym
    rows = {}
    fo = frontend_ops("base" if fe == "base" else fe)
    for r in fo:
        rows[r["stage"]] = r["flop_sym" if sym else "flop_plain"] / 1e6
    rows["blanker detector and band power (unchanged, budget estimate)"] = BLANKER_FLOP / 1e6
    rows["power edges, window sums (budget estimate)"] = EDGES_FLOP / 1e6
    rows["ranking periodograms (2 x 2048-point FFT per edge)"] = cnt_per_s.get("rank_fft_points", 0) * 5 * np.log2(2048) / 1e6
    # coarse + fine FFT points: RS.OPS fft_points minus ranking; coarse maps are 128-point, fine 1024-point (small): use 7 log2 for 128 (35 flop/pt)
    other = cnt_per_s.get("fft_points", 0) - cnt_per_s.get("rank_fft_points", 0)     # gate FFTs are counted separately (not in RS.OPS)
    rows["coarse + fine search FFTs (128-point class)"] = max(other, 0) * 5 * np.log2(128) / 1e6
    mf = cnt_per_s.get("mf_macs", 0) - cnt_per_s.get("gate_mf_macs", 0)
    rows["matched filter in the search (129 taps)"] = mf * 2 * (0.75 if mf_sym else 1.0) / 1e6
    if gate_key:
        rows["gate: matched filter"] = cnt_per_s.get("gate_mf_macs", 0) * 2 * (0.75 if mf_sym else 1.0) / 1e6
        rows["gate: preamble FFTs"] = cnt_per_s.get("gate_fft_flop", 0) / 1e6
    return rows


def a7_load(mflop, neon=1000.0, scalar=250.0):
    return {"neon_pct": 100 * mflop / neon, "scalar_pct": 100 * mflop / scalar}


# ---------------------------------------------------------------- parts
def noise(seconds, seed):
    rng = np.random.default_rng(seed)
    n = int(seconds * FS)
    return (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)


def part_ops(a):
    """Counters and Python time per second of input on noise, per variant. Time is process_time of one job (single thread)."""
    x = noise(a.seconds, 11)
    sec = len(x) / FS
    res = {}
    zs, t_fe = {}, {}
    for fe in FRONT_ENDS:
        t = time.process_time()
        zs[fe] = FRONT_ENDS[fe](x)
        t_fe[fe] = (time.process_time() - t) / sec
    names = list(VARIANTS)
    for v in names:
        RS.OPS.clear()
        cnt, stats = Counters(), []
        t = time.process_time()
        c = run_variant(v, zs, cnt, stats)
        t_s = (time.process_time() - t) / sec
        per = {k: val / sec for k, val in cnt.items()}
        per.update({k: val / sec for k, val in RS.OPS.items()})
        # RS.OPS fft_points includes rank + coarse + fine of RS functions; gate fft are counted separately in cnt
        res[v] = {"frontend": VARIANTS[v][0], "gate": VARIANTS[v][1], "edge_ratio": VARIANTS[v][2], "per_s": per,
                  "py_ms_frontend_per_s": 1e3 * t_fe[VARIANTS[v][0]], "py_ms_search_per_s": 1e3 * t_s,
                  "candidates": len(c)}
        for sym in (False, True):
            b = idle_budget(VARIANTS[v][0], per, VARIANTS[v][1], sym)
            res[v]["mflop_sym" if sym else "mflop_plain"] = {"stages": b, "total": sum(b.values()), **a7_load(sum(b.values()))}
    res["python_ms_front_ends_per_s"] = {k: 1e3 * v for k, v in t_fe.items()}
    res["seconds"] = sec
    return res


def part_equal(a):
    x = noise(a.seconds, 5)
    n_in = len(x)
    out = {}
    zb = FRONT_ENDS["base"](x)
    guard = 400                                                  # filter edge effects at the stream ends (62 + 40 + margin)
    for fe in ("sym", "comp", "comp_sym", "fused", "fused_sym"):
        z = FRONT_ENDS[fe](x)
        d = np.abs(z - zb)[guard:-guard]
        out[fe] = {"max_abs_diff_rel_rms": float(d.max() / np.sqrt(np.mean(np.abs(zb) ** 2))),
                   "rms_diff_db": float(10 * np.log10(np.mean(d ** 2) / np.mean(np.abs(zb) ** 2) + 1e-300))}
    # a burst plus noise: do the exact variants give identical candidates?
    sys.path.insert(0, str(REPO / "sim"))
    import search_study as SS
    cell = {"mode": "QPSK 1/2", "rate": "7.08k", "snr_db": 0.0}
    xb, seq, n0, cfo = SS.signal(cell, 77)
    xf = CF.apply(xb, H_C)
    z0 = RS.decimate(xf)
    out["burst"] = {}
    for fe in ("sym", "comp", "comp_sym", "fused", "fused_sym"):
        z = FRONT_ENDS[fe](xb)
        a1, b1 = RS.detect(None, z=z0), RS.detect(None, z=z)
        out["burst"][fe] = {"same_candidates": [g["cells"][0]["n0"] for g in a1] == [g["cells"][0]["n0"] for g in b1],
                            "max_rho_diff": max([abs(p["cells"][0]["rho"] - q["cells"][0]["rho"]) for p, q in zip(a1, b1)] or [0]),
                            "max_cfo_diff_hz": max([abs(p["cells"][0]["cfo_hz"] - q["cells"][0]["cfo_hz"]) for p, q in zip(a1, b1)] or [0])}
    # gate none == baseline detect()
    b0 = RS.detect(None, z=z0)
    mine = detect(z0)
    out["own_detect_equals_rx_v1_search"] = [(g["cells"][0]["n0"], g["cells"][0]["cfo_hz"], g["cells"][0]["rho"]) for g in b0] == \
        [(g["cells"][0]["n0"], g["cells"][0]["cfo_hz"], g["cells"][0]["rho"]) for g in mine]
    out["samples"] = n_in
    return out


def pd_task(task):
    """One burst: the front ends and variants of `names`; returns per variant (detected, n0 error, cfo error, rho, n_cand)."""
    snr, seed, names, mode, rate = task
    sys.path.insert(0, str(REPO / "sim"))
    import search_study as SS
    x, seq, n0, cfo = SS.signal({"mode": mode, "rate": rate, "snr_db": snr}, seed)
    zs = {fe: FRONT_ENDS[fe](x) for fe in front_ends_needed(names)}
    res = {}
    for v in names:
        c = run_variant(v, zs)
        near = [g for g in c if any(abs(cc["n0"] - n0) <= 2 * F.BASE_SPS for cc in g["cells"])]
        if near:
            cc = near[0]["cells"][0]
            res[v] = (1, cc["n0"] - n0, cc["cfo_hz"] - cfo, cc["rho"], len(c))
        else:
            res[v] = (0, None, None, None, len(c))
    return res


def paired_loss_db(snrs, det_base, det_var):
    """Detection loss in dB from the paired curves: sum over the transition points of (Pd_base - Pd_var) divided by the mean slope of
    the baseline curve (Pd per dB) over the same points; standard error from the paired differences (binomial of the discordant pairs)."""
    snrs = np.asarray(snrs, float)
    pb = np.array([np.mean(d) for d in det_base])
    pv = np.array([np.mean(d) for d in det_var])
    n = len(det_base[0])
    sel = (pb > 0.05) & (pb < 0.995)
    if sel.sum() < 2:
        return {"loss_db": None, "se_db": None}
    slope = np.polyfit(snrs[sel], pb[sel], 1)[0]
    diff = [np.array(b, float) - np.array(v, float) for b, v in zip(det_base, det_var)]
    dm = np.mean([diff[i].mean() for i in np.flatnonzero(sel)])
    se = np.sqrt(np.sum([diff[i].var(ddof=1) / n for i in np.flatnonzero(sel)])) / sel.sum()
    return {"loss_db": float(dm / slope), "se_db": float(se / slope), "slope_per_db": float(slope), "points": int(sel.sum())}


def part_pd(a):
    out = a.out
    out.mkdir(parents=True, exist_ok=True)
    names = [v for v in a.variants.split(",") if v]
    sys.path.insert(0, str(REPO / "sim"))
    import acs_sim as A
    thr = A.real_thresholds()[("QPSK 1/2", "7.08k")]
    deltas = [float(d) for d in a.deltas.split(",")]
    rows = {}
    for di, d in enumerate(deltas):
        f = out / f"pd_{d:+.1f}_{a.bursts}_{'-'.join(names)}.json"
        if f.exists():
            rows[d] = json.loads(f.read_text())
            continue
        seeds = spawn_seeds(8100 + di, a.bursts)
        rs = pmap(pd_task, [(thr + d, s, names, "QPSK 1/2", "7.08k") for s in seeds], jobs=a.jobs, chunksize=4)
        rows[d] = {v: [r[v] for r in rs] for v in names}
        f.write_text(json.dumps(rows[d]))
        print("done", d, flush=True)
    res = {"threshold_db": thr, "bursts": a.bursts, "deltas": deltas, "table": [], "loss": {}}
    for d in deltas:
        for v in names:
            r = rows[d][v]
            res["table"].append({"delta_db": d, "variant": v, "p_detect": float(np.mean([x[0] for x in r])),
                                 "lost_vs_base": int(sum(b[0] == 1 and x[0] == 0 for b, x in zip(rows[d]["base"], r))),
                                 "won_vs_base": int(sum(b[0] == 0 and x[0] == 1 for b, x in zip(rows[d]["base"], r))),
                                 "false_cand_extra": int(sum(max(x[4] - x[0], 0) for x in r))})
    for v in names:
        res["loss"][v] = paired_loss_db([thr + d for d in deltas], [[x[0] for x in rows[d]["base"]] for d in deltas],
                                        [[x[0] for x in rows[d][v]] for d in deltas])
    (out / f"pd_{a.bursts}.json").write_text(json.dumps(res, indent=1))
    return res


def ladder_task(task):
    cell, seed, names = task
    sys.path.insert(0, str(REPO / "sim"))
    import search_study as SS
    x, seq, n0, cfo = SS.signal(cell, seed)
    zs = {fe: FRONT_ENDS[fe](x) for fe in front_ends_needed(names)}
    res = {}
    for v in names:
        c = run_variant(v, zs)
        near = [g for g in c if any(abs(cc["n0"] - n0) <= 2 * F.BASE_SPS for cc in g["cells"])]
        res[v] = (1 if near else 0, near[0]["cells"][0]["rho"] if near else None, len(c) - (1 if near else 0),
                  near[0]["cells"][0]["n0"] if near else None, near[0]["cells"][0]["cfo_hz"] if near else None)
    return res


def part_ladder(a):
    sys.path.insert(0, str(REPO / "sim"))
    import acs_sim as A
    from modem import fec
    thr = A.real_thresholds()
    names = [v for v in a.variants.split(",") if v]
    cells = [{"mode": m["name"], "rate": r, "snr_db": thr[(m["name"], r)] + a.delta} for r in F.RATE_LABELS for m in fec.MODES]
    out = {"delta_db": a.delta, "bursts_per_pair": a.bursts, "pairs": len(cells), "variants": {}}
    tasks = [(c, s, names) for ci, c in enumerate(cells) for s in spawn_seeds(8300 + ci, a.bursts)]
    rs = pmap(ladder_task, tasks, jobs=a.jobs, chunksize=2)
    for v in names:
        det = [r[v][0] for r in rs]
        out["variants"][v] = {"detected": int(sum(det)), "bursts": len(det), "extra_candidates": int(sum(r[v][2] for r in rs)),
                              "lost_vs_base": int(sum(r["base"][0] == 1 and r[v][0] == 0 for r in rs)),
                              "won_vs_base": int(sum(r["base"][0] == 0 and r[v][0] == 1 for r in rs)),
                              "mean_rho": float(np.mean([r[v][1] for r in rs if r[v][1] is not None])),
                              "max_n0_diff_vs_base_samples": int(max([abs(r[v][3] - r["base"][3]) for r in rs if r[v][3] is not None and r["base"][3] is not None] or [0])),
                              "max_cfo_diff_vs_base_hz": float(max([abs(r[v][4] - r["base"][4]) for r in rs if r[v][4] is not None and r["base"][4] is not None] or [0]))}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"ladder_{a.delta:+.1f}_{a.bursts}.json").write_text(json.dumps(out, indent=1))
    return out


def noise_task(task):
    seed, seconds, names = task
    x = CF_noise(seed, seconds)
    zs = {fe: FRONT_ENDS[fe](x) for fe in front_ends_needed(names)}
    res = {}
    for v in names:
        cnt, stats = Counters(), []
        c = run_variant(v, zs, cnt, stats)
        res[v] = {"cands": len(c), "edges": cnt.get("edges", 0), "gate_calls": cnt.get("gate_calls", 0), "gate_pass": cnt.get("gate_pass", 0),
                  "coarse_calls": cnt.get("coarse_calls", 0),
                  "fine_rhos": [round(s["fine_rho"], 4) for s in stats if s.get("fine_rho", 0) >= 0.12] if v in ("base", "fused") else []}
    return res


def CF_noise(seed, seconds):
    return noise(seconds, seed)


def part_noise(a):
    a.out.mkdir(parents=True, exist_ok=True)
    names = [v for v in a.variants.split(",") if v]
    tag = "-".join(names)
    d = a.out / f"noise2_{tag}_{a.seconds:g}s"
    d.mkdir(exist_ok=True)
    seeds = spawn_seeds(8500, a.chunks)
    todo = [(i, s) for i, s in enumerate(seeds) if not (d / f"{i:05d}.json").exists()]
    B = max(a.jobs * 4, 1)
    for k in range(0, len(todo), B):               # batches, results written after each batch: resumable, partial results usable
        batch = todo[k:k + B]
        rs = pmap(noise_task, [(s, a.seconds, names) for _, s in batch], jobs=a.jobs, chunksize=1)
        for (i, _), r in zip(batch, rs):
            (d / f"{i:05d}.json").write_text(json.dumps(r))
        print(f"chunks done {len(list(d.glob('*.json')))} / {a.chunks}", flush=True)
    return summarise_noise(d, a.seconds, names)


def summarise_noise(d, seconds, names):
    files = sorted(d.glob("*.json"))
    data = [json.loads(f.read_text()) for f in files]
    sec = len(data) * seconds
    out = {"chunks": len(data), "seconds": sec, "variants": {}}
    for v in names:
        out["variants"][v] = {"false_candidates": sum(x[v]["cands"] for x in data), "edges_per_s": sum(x[v]["edges"] for x in data) / sec,
                              "coarse_calls_per_s": sum(x[v]["coarse_calls"] for x in data) / sec,
                              "gate_calls_per_s": sum(x[v]["gate_calls"] for x in data) / sec,
                              "gate_pass_per_s": sum(x[v]["gate_pass"] for x in data) / sec}
    return out


def tail_fit(peaks, thr=0.3, min_events=12, max_frac=0.4, n_total=None, lo=0.12):
    """Extrapolate P(edge statistic >= thr) on noise from the measured tail. For independent cells the tail is
    P(t) = N (1-t)^(L-1) = N exp(-u), u = -(L-1) ln(1-t); here ln P is fitted linearly in u (slope b, intercept a, b = -1 for independent cells) over the
    thresholds where between `min_events` and max_frac * n edges exceed, then evaluated at thr. Returns the fit, the points and the extrapolated rate."""
    p = np.sort(np.asarray(peaks, float))
    n = len(p) if n_total is None else int(n_total)                 # all edges, also those whose peak was not stored (below lo)
    ts = np.linspace(lo, min(p.max(), 0.29), 60)
    cnt = np.array([(p >= t).sum() for t in ts])
    ok = (cnt >= min_events) & (cnt <= max_frac * n)
    u = -(L - 1) * np.log1p(-ts)
    b, a = np.polyfit(u[ok], np.log(cnt[ok] / n), 1)
    return {"n_edges": n, "fit_slope_b": float(b), "fit_points": int(ok.sum()), "fit_range": [float(ts[ok].min()), float(ts[ok].max())],
            "p_edge_at_thr": float(np.exp(a + b * -(L - 1) * np.log1p(-thr))),
            "measured_vs_fit": [[float(t), float(c / n), float(np.exp(a + b * x))] for t, c, x in zip(ts[ok][::6], cnt[ok][::6], u[ok][::6])]}


def part_tail(a):
    out = {}
    for d in sorted(a.out.glob("noise2_*")):
        files = sorted(d.glob("*.json"))
        data = [json.loads(f.read_text()) for f in files]
        for v in ("base", "fused"):
            pk = [p for x in data if v in x for p in x[v]["fine_rhos"]]
            n_edges = sum(x[v]["edges"] for x in data if v in x)
            if len(pk) > 1000:
                t = tail_fit(pk, n_total=n_edges)
                sec = len(data) * float(d.name.rsplit("_", 1)[1].rstrip("s"))
                t["edges_per_s"] = n_edges / sec
                t["peaks_per_edge"] = len(pk) / n_edges
                t["false_per_s_model"] = t["p_edge_at_thr"] * len(pk) / sec
                t["seconds_equivalent_per_false_candidate"] = 1 / t["false_per_s_model"] if t["false_per_s_model"] > 0 else None
                t["seconds"] = sec
                t["max_peak_seen"] = float(max(pk))
                t["observed_false_per_s"] = sum(x[v]["cands"] for x in data if v in x) / sec
                out[f"{d.name}:{v}"] = t
    (a.out / "tail.json").write_text(json.dumps(out, indent=1))
    return out


def part_int16(a):
    """Fixed-point estimate of the channel filter: Q-format taps (float64 stands in for an exact int32 accumulator) and integer input.
    Reports the quantised taps' stopband / ripple, and the output SNR against the float filter for 8-bit input scaled into int16 (RTL-SDR),
    12-bit input, with the output rounded to int16. White-noise input at -26 dBFS (16 bit), complex."""
    out = {}
    for bits in (12, 14, 15):
        q = np.round(H_C * 2 ** bits) / 2 ** bits
        w, h = sps.freqz(q, worN=8192, fs=FS)
        a_db = 20 * np.log10(np.abs(h) + 1e-15)
        out[f"taps_q{bits}"] = {"stopband_from_25k_db": float(a_db[w >= 25e3].max()), "passband_ripple_db": float(np.ptp(a_db[w <= 17e3]))}
    rng = np.random.default_rng(3)
    n = 40000
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * (0.05 * 32768 / np.sqrt(2))      # about -26 dBFS rms in 16 bit
    for in_bits in (8, 12, 16):
        step = 2.0 ** (16 - in_bits)
        xi = np.round(x / step) * step                                    # the device's resolution, kept at the 16-bit scale
        for bits in (14, 15):
            q = np.round(H_C * 2 ** bits)
            acc = sps.oaconvolve(xi, q, mode="same")
            y = np.round(acc / 2 ** bits)                                 # output rounded to the int16 scale
            ref = CF.apply(xi, H_C)
            e = (y - ref)[200:-200]
            out[f"in{in_bits}_taps_q{bits}"] = {"snr_vs_float_filter_db": float(10 * np.log10(np.mean(np.abs(ref[200:-200]) ** 2) / np.mean(np.abs(e) ** 2)))}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", required=True, choices=("ops", "equal", "pd", "ladder", "noise", "tail", "int16"))
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--bursts", type=int, default=400)
    ap.add_argument("--chunks", type=int, default=5000)
    ap.add_argument("--delta", type=float, default=0.0, help="ladder: dB relative to each pair's 10 %% PER threshold")
    ap.add_argument("--deltas", default="-7,-6,-5,-4,-3,-2,-1,0")
    ap.add_argument("--variants", default=",".join(PD_DEFAULT))
    ap.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    res = {"ops": part_ops, "equal": part_equal, "pd": part_pd, "ladder": part_ladder, "noise": part_noise, "tail": part_tail,
           "int16": part_int16}[a.part](a)
    if a.part in ("ops", "equal", "int16", "noise"):
        (a.out / f"{a.part}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1)[:8000])


if __name__ == "__main__":
    main()
