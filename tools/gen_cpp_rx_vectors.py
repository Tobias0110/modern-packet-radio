# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0073 item 5b: test vectors for the C++ FFT (cpp/src/dsp/fft.h), generated ONCE from NumPy (porting guide 9) into
cpp/tests/vectors/fft.json (kind "fft"). Later items of task 0073 add their kinds to this generator (search, fine timing).

    python3 tools/gen_cpp_rx_vectors.py            # writes the vector files
    python3 tools/gen_cpp_rx_vectors.py --check    # exit 1 when a committed file differs from the generator output

Kinds: "fft" (fft.json, item 5b) and "rx_search" (rx_search.json + refine_*.cf32, item 5c: decimator, power edges, ranking, rotator, matched filter,
coarse map, fine cell, cells, refine; the end-to-end search vectors of sim/vectors/ are read by the C++ test directly) and "rx_idle" (rx_idle.json,
task 0074 item 4b: fused decimating filter, gate B / D statistics and decisions on amp_noise streams: noise only, statistics just below / above 0.20 and
0.17, edges near the stream ends; the stored sim/vectors/stages/idle_stages.json and idle_*_fused.cf32 are read by the C++ test as they are)
and "equalizer" (equalizer.json, task 0075 item 3b: Lagrange regressors, ridge LS equaliser, tap-count selection; the stored rx_stages.json keys `lagrange` and `equalizer` are read as they are).
Reference: np.fft.fft / np.fft.ifft in double precision on the float32-rounded input (the C++ transform gets the same float32 input).
Scaling as NumPy: fft unscaled, ifft divided by N. Cases:
  full       N = 2 .. 256: input and the whole expected output stored (random, impulse at a non-zero index, DC)
  sampled    N = 512 .. 4096: the input is made by the xorshift32 generator below (C++ and Python build the same float32 values; nothing
             is stored but the seed), the expected output is stored at 64 bins plus the RMS of the whole output
  padded     np.fft.fft(x, n) with 64 stored input values (the preamble correlation) into n = 128 (full output) and 1024 (sampled)
  inverse    np.fft.ifft at N = 64 .. 4096 on xorshift input (sampled) and at N = 8, 128 (full)
Input generator: state = seed (uint32), xorshift32 (13, 17, 5); two draws per complex value, value = int32(state) / 2^31 (exact in
double, rounded once to float32). Compare: |error| <= 1e-5 x RMS of the whole expected output.
Floats in the JSON are rounded to 9 significant digits (below the float32 resolution).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
OUT_DIR = REPO / "cpp" / "tests" / "vectors"
SEED = 73052
N_SAMPLED = 64


def fl(x):
    return float("%.9g" % x)


def flat(c):
    c = np.asarray(c, complex)
    return [fl(v) for z in c for v in (z.real, z.imag)]


def xorshift_values(seed, count):
    """count float32 values from xorshift32 (same sequence as the C++ test)."""
    s = seed & 0xFFFFFFFF
    out = np.empty(count, np.float32)
    for i in range(count):
        s ^= (s << 13) & 0xFFFFFFFF
        s ^= s >> 17
        s ^= (s << 5) & 0xFFFFFFFF
        v = s - (1 << 32) if s >= (1 << 31) else s
        out[i] = np.float32(v / 2147483648.0)
    return out


def xorshift_complex(seed, n):
    v = xorshift_values(seed, 2 * n)
    return (v[0::2].astype(np.float64) + 1j * v[1::2].astype(np.float64))


def f32c(x):
    return np.asarray(x, np.complex64).astype(complex)


def sampled_indices(n):
    return [int((i * 61 + 3) % n) for i in range(N_SAMPLED)]


def case_sampled(name, op, n, seed):
    x = xorshift_complex(seed, n)
    y = np.fft.fft(x) if op == "forward" else np.fft.ifft(x)
    idx = sampled_indices(n)
    return {"name": name, "op": op, "n": n, "x_seed": seed, "y_rms": fl(np.sqrt(np.mean(np.abs(y) ** 2))),
            "y_idx": idx, "y": flat(y[idx])}


def case_full(name, op, n, x, n_in=None):
    x = f32c(x)
    if op == "forward":
        y = np.fft.fft(x)
    elif op == "inverse":
        y = np.fft.ifft(x)
    else:
        y = np.fft.fft(x, n)
    return {"name": name, "op": op, "n": n, "n_in": len(x), "x": flat(x), "y_rms": fl(np.sqrt(np.mean(np.abs(y) ** 2))), "y": flat(y)}


def build():
    rng = np.random.default_rng(SEED)
    cases = []
    for n in (2, 4, 8, 16, 32, 64, 128, 256):
        cases.append(case_full(f"forward_random_{n}", "forward", n, rng.standard_normal(n) + 1j * rng.standard_normal(n)))
    imp = np.zeros(64, complex)
    imp[5] = 1.0
    cases.append(case_full("forward_impulse_at_5_64", "forward", 64, imp))
    cases.append(case_full("forward_dc_32", "forward", 32, np.ones(32, complex) * (0.5 - 0.25j)))
    tone = np.exp(2j * np.pi * 7 * np.arange(256) / 256)
    cases.append(case_full("forward_tone_bin7_256", "forward", 256, tone))
    for n in (512, 1024, 2048, 4096):
        cases.append(case_sampled(f"forward_xorshift_{n}", "forward", n, 1000 + n))
    # preamble correlation shapes: 64 values zero-padded to 128 (coarse search) and 1024 (fine stage), also 64 -> 64 (idle gate)
    pre = rng.standard_normal(64) + 1j * rng.standard_normal(64)
    cases.append(case_full("padded_64_to_64", "forward_padded", 64, pre))
    cases.append(case_full("padded_64_to_128", "forward_padded", 128, pre))
    cases.append(case_full("padded_30_to_256", "forward_padded", 256, pre[:30]))
    x1024 = f32c(pre)
    y = np.fft.fft(x1024, 1024)
    idx = sampled_indices(1024)
    cases.append({"name": "padded_64_to_1024", "op": "forward_padded", "n": 1024, "n_in": 64, "x": flat(x1024), "y_rms": fl(np.sqrt(np.mean(np.abs(y) ** 2))),
                  "y_idx": idx, "y": flat(y[idx])})
    for n in (8, 128):
        cases.append(case_full(f"inverse_random_{n}", "inverse", n, rng.standard_normal(n) + 1j * rng.standard_normal(n)))
    for n in (64, 1024, 2048, 4096):
        cases.append(case_sampled(f"inverse_xorshift_{n}", "inverse", n, 2000 + n))
    return {"kind": "fft", "generator": "tools/gen_cpp_rx_vectors.py", "seed": SEED, "reference": "np.fft.fft / np.fft.ifft, double, float32-rounded input",
            "tolerance": "1e-5 of the RMS of the whole expected output", "cases": cases}


# ---------------------------------------------------------------- item 5c: search stages
def amp_noise(seed, profile, n):
    """xorshift complex noise times a piecewise-constant amplitude profile [(start, amp), ...] (the C++ test builds the same z)."""
    x = xorshift_complex(seed, n)
    a = np.zeros(n)
    for start, amp in profile:
        a[start:] = amp
    return (x * a).astype(np.complex64).astype(complex)   # float32 rounding of the double product, as the C++ test


def tone_noise(seed, n, e, f_hz, amp):
    """noise (amplitude 1) plus a tone of `amp` at f_hz from sample e on: double sum rounded once to float32."""
    x = xorshift_complex(seed, n)
    t = np.arange(n)
    tone = np.where(t >= e, amp * np.exp(2j * np.pi * f_hz * t / 56600.0), 0.0)
    return (x + tone).astype(np.complex64).astype(complex)


def search_stage_cases():
    from analysis import rx_v1_search as RS
    from analysis import rx_v1_sync as S
    out = {"decimator": {}, "edges": [], "ranking": [], "rotator": [], "stage_cases": [], "refine": []}
    # decimator: taps and the output of 301 xorshift samples
    y = xorshift_complex(4141, 301).astype(np.complex64).astype(complex)
    out["decimator"] = {"taps": [fl(v) for v in RS._H_DEC], "x_seed": 4141, "n": 301, "z": flat(RS.decimate(y))}
    # power edges on constructed streams
    cases = {
        "one_step": (6000, [(0, 1.0), (2000, 4.0)]),
        "two_steps_closer_than_w": (6000, [(0, 1.0), (1500, 3.0), (1900, 9.0)]),
        "step_up_down_up": (7000, [(0, 1.0), (1500, 5.0), (2300, 1.0), (3200, 6.0), (3300, 20.0)]),
        "noise_only": (8000, [(0, 1.0)]),
        "step_near_end": (3000, [(0, 1.0), (2400, 8.0)]),
        "step_near_start": (3000, [(0, 1.0), (500, 8.0)]),
        "too_short": (1000, [(0, 1.0), (500, 8.0)]),
        "zero_lead_in": (5000, [(0, 0.0), (1800, 2.0)]),
    }
    for name, (n, profile) in cases.items():
        z = amp_noise(900 + n, profile, n)
        out["edges"].append({"name": name, "n": n, "x_seed": 900 + n, "profile": [[a, b] for a, b in profile], "edges": [int(v) for v in RS.window_edges(z)]})
    # ranking: noise, a tone from e on at a hypothesis frequency
    for f_hz, e in ((3000, 1500), (-6000, 1200), (0, 1100), (12000, 2000)):
        n = 4200
        z = tone_noise(500 + e, n, e, f_hz, 3.0)
        order, score, band = RS.rank_hypotheses(z, 0, e)
        out["ranking"].append({"n": n, "x_seed": 500 + e, "e": e, "tone_hz": f_hz, "tone_amp": 3.0, "order": [int(v) for v in order],
                               "score": [fl(v) for v in score], "band": int(band)})
    out["ranking_none"] = [{"n": 4200, "x_seed": 700, "e": e} for e in (100, 4000)]
    # rotator samples (f, m0, n, sampled indices)
    for f, m0, n in ((3000, 0, 3000), (-9000, 3_000_000_000, 2500), (12000, 1023, 1500), (0, 7, 100), (-3000, 123456789012, 2049)):
        r = RS.rotator(n, float(f), m0)
        idx = sorted({0, 1, 2, 1023, 1024, 1025, n - 1, n // 2} & set(range(n)))
        out["rotator"].append({"f": f, "m0": m0, "n": n, "idx": idx, "values": flat(r[idx])})
    # stage cases on stored search recordings: coarse peaks, mf_grid samples, fine, cells for the top hypotheses of the edge
    for sub, name in (("", "clean"), ("kaiser/", "low_snr"), ("", "two_bursts"), ("", "cfo_pos13k")):
        yy = np.fromfile(REPO / f"sim/vectors/search/{sub}{name}.cf32", np.float32)
        y = (yy[0::2] + 1j * yy[1::2]).astype(complex)
        z = RS.decimate(y)
        for edge in RS.window_edges(z):
            e = edge // 4
            c = int(round((edge + 256) / 4))
            rk = RS.rank_hypotheses(z, 0, e)
            if rk is None:
                continue
            for hi in list(dict.fromkeys(rk[0][:2] + [rk[2]]))[:2]:
                f_h = RS.HYPOTHESES[hi]
                r = RS.coarse(z, 0, c, f_h)
                if r is None:
                    continue
                pos, rho = r
                peaks = rho.max(1)
                cells = RS._cells(z, 0, f_h, pos, rho, 3)
                m = RS.mf_grid(z, 0, f_h, c - 480, 733, 2)
                idx = [0, 1, 100, 366, 600, 732]
                fi = RS.fine(z, 0, int(pos[int(np.argmax(peaks))]), f_h)
                out["stage_cases"].append({"file": f"sim/vectors/search/{sub}{name}.cf32", "edge": int(edge), "hyp": int(hi), "f_hz": int(f_h), "c": c,
                                           "mf_idx": idx, "mf": flat(m[idx]), "peaks": [fl(v) for v in peaks],
                                           "fine": {"n": int(pos[int(np.argmax(peaks))]), "index": fi[0], "cfo": fl(fi[1]), "rho": fl(fi[2])},
                                           "cells": [{"n0": int(k[0]), "cfo": fl(k[1]), "rho": fl(k[2])} for k in cells]})
    # refine windows: low SNR and a CFO input error above the 150 Hz clip; files refine_<name>.cf32 hold y[n0 - 416, n0 + 8736)
    from analysis import synth_v1
    from sounder import frame_v1 as F
    files = {}
    for name, esn0, cfo, err, seed in (("lowsnr", 3.0, 4300.0, 60.0, 31), ("clip", 9.0, -3100.0, 280.0, 32), ("neg", 6.0, 800.0, -110.0, 33)):
        h = F.Header(type=F.TYPE_ACK, source="OE3TEC", dest="OE3AAA", seq=9, ack=3, sinr=F.sinr_code(14.5))
        b = F.build_burst(h, None, None, F.BASE_RATE, None, 4)
        rec, _ = synth_v1.recording([b], esn0, gap_s=0.0, lead=3000, cfo_hz=cfo, sfo_ppm=0.0, seed=seed)
        rec = rec.astype(np.complex64)
        yc = rec.astype(complex)
        groups = S.detect(yc)
        if not groups:
            raise RuntimeError(f"refine case {name}: no candidate")
        cell = groups[0]["cells"][0]
        n0, cfo_in = cell["n0"], cell["cfo_hz"] + err
        r = S.refine(yc, n0, cfo_in)
        lo = n0 - 416
        win = rec[lo:lo + 9152]
        files[f"refine_{name}.cf32"] = win.astype("<c8").tobytes()
        out["refine"].append({"name": name, "file": f"cpp/tests/vectors/refine_{name}.cf32", "y0": int(lo), "n0": int(n0), "cfo_in": fl(cfo_in),
                              "start": int(r[0]), "start_f": fl(r[1]), "cfo": fl(r[2]), "candidate_cell": {"cfo": fl(cell["cfo_hz"]), "rho": fl(cell["rho"])}})
    return out, files


def build_search():
    cases, files = search_stage_cases()
    j = {"kind": "rx_search", "generator": "tools/gen_cpp_rx_vectors.py", "seed": SEED,
         "search_cases": [{"file": f"sim/vectors/search/{sub}{name}", "shaping": sub or "plain/"} for sub in ("", "kaiser/")
                          for name in ("clean", "noise_only", "low_snr", "cfo_pos13k", "two_bursts")],
         "stage_bursts": "sim/vectors/stages/bursts.json",
         "tolerances": {"cfo_hz": "6.9 Hz (one 1024-bin step) float32, search; 0.5 Hz refine", "rho": 1e-3, "start_f": 0.01, "scores": "1e-4 relative"}}
    j.update(cases)
    return j, files


# ---------------------------------------------------------------- task 0074 item 4b: idle stage (fused filter, gates B and D)
# amp_noise streams (xorshift complex noise times a piecewise-constant amplitude; the C++ test builds the same z) with one amplitude step, so that
# the power-edge detector finds one edge. Seeds were searched once (scratch script) for statistics just below / above the gate thresholds.
IDLE_N = 4200
IDLE_STEP_PROFILE = [(0, 1.0), (2000, 1.8)]
IDLE_CASES = [                       # name, n, profile, seed, what
    ("noise_a", IDLE_N, IDLE_STEP_PROFILE, 1001, "noise only, one amplitude step: interior edge"),
    ("noise_b", IDLE_N, IDLE_STEP_PROFILE, 1002, "noise only"),
    ("noise_c", IDLE_N, IDLE_STEP_PROFILE, 1003, "noise only"),
    ("noise_d", IDLE_N, IDLE_STEP_PROFILE, 1004, "noise only"),
    ("noise_e", IDLE_N, IDLE_STEP_PROFILE, 1005, "noise only"),
    ("gate_B_below", IDLE_N, IDLE_STEP_PROFILE, 928, "statistic 0.3 .. 1.5 % below 0.20: gated by B, passes D"),
    ("gate_B_above", IDLE_N, IDLE_STEP_PROFILE, 516, "statistic 0.3 .. 1.5 % above 0.20: passes B and D"),
    ("gate_D_below", IDLE_N, IDLE_STEP_PROFILE, 11, "statistic 0.3 .. 1.5 % below 0.17: gated by B and D"),
    ("gate_D_above", IDLE_N, IDLE_STEP_PROFILE, 28, "statistic 0.3 .. 1.5 % above 0.17: gated by B, passes D"),
    ("near_start", IDLE_N, [(0, 1.0), (460, 1.8)], 7, "edge at decimated index 460: ranking exists, the gate map does not (c - 544 < 0): the gate lets the edge through"),
    ("near_end", IDLE_N, [(0, 1.0), (3500, 1.8)], 8, "edge at 3500: ranking exists (700 samples behind), the gate map does not (c + 1049 > n): let through"),
    ("end_no_ranking", IDLE_N, [(0, 1.0), (3740, 1.8)], 9, "edge at 3740: fewer than 512 samples behind it: no ranking, the edge is dropped before the gate"),
]
IDLE_MARGIN = 0.003      # |statistic - threshold| / threshold of every ranked edge in these vectors (decisions exact)


def idle_stage_cases():
    from analysis import idle_load_0054 as IL
    from analysis import rx_v1_search as RS
    from analysis import channel_filter as CF
    out = {"fused": {}, "gate_cases": []}
    taps = np.fromfile(REPO / "sim" / "vectors" / "channel_filter" / "taps.f64", "<f8")
    assert np.array_equal(taps, CF.taps())
    y = xorshift_complex(4242, 301).astype(np.complex64).astype(complex)
    out["fused"] = {"taps": [fl(v) for v in taps], "x_seed": 4242, "n": 301, "z": flat(IL.FRONT_ENDS["fused"](y)),
                    "form": "z[m] = sum_k h[k] x[4 m + 62 - k], zeros outside, m < ceil(n / 4) (IL.FRONT_ENDS['fused'] = dec_poly)"}

    def cell(best):
        return None if not best else {"n0": int(best[0][0]), "cfo": fl(best[0][1]), "rho": fl(best[0][2])}

    for name, n, profile, seed, what in IDLE_CASES:
        z = amp_noise(seed, profile, n)
        edges = [int(e) for e in RS.window_edges(z)]
        per_edge = []
        for e in edges:
            rk = RS.rank_hypotheses(z, 0, e // 4)
            row = {"edge": e, "ranked": rk is not None, "stat": None, "off": None, "B": None, "D": None}
            if rk is not None:
                info = {}
                row["off"] = cell(IL.search_edge(z, e, None, IL.Counters(), {}))
                for key in ("B", "D"):
                    info, cnt = {}, IL.Counters()
                    best = IL.search_edge(z, e, IL.GATES[key], cnt, info)
                    st = info.get("gate_stat")
                    row["stat"] = None if st is None else fl(st)
                    row[key] = {"pass": not info.get("gated", False), "cell": cell(best)}
                    if st is not None:
                        assert abs(st - IL.GATES[key]["thr"]) / IL.GATES[key]["thr"] >= IDLE_MARGIN, (name, key, st)
            per_edge.append(row)
        cands = {}
        for key, gate in (("off", None), ("B", IL.GATES["B"]), ("D", IL.GATES["D"])):
            cands[key] = [{"edge": int(c["edge"]), "n0": int(c["cells"][0]["n0"]), "cfo": fl(c["cells"][0]["cfo_hz"]), "rho": fl(c["cells"][0]["rho"])}
                          for c in IL.detect(z, gate, 1.15)]
        out["gate_cases"].append({"name": name, "what": what, "n": n, "x_seed": seed, "profile": [[a, b] for a, b in profile], "edges": per_edge, "candidates": cands})
    return out


def build_idle():
    j = {"kind": "rx_idle", "generator": "tools/gen_cpp_rx_vectors.py", "seed": SEED, "stored": "sim/vectors/stages/idle_stages.json",
         "tolerances": {"fused_z": "1e-4 of the RMS (float32 port; the stored stream and the xorshift case)", "gate_stat": "1e-3 relative",
                        "decisions": "exact (statistic >= 0.3 % away from the threshold in every vector)", "rho": 1e-3, "cfo_hz": "6.9 (one 1024-bin step)"},
         "thresholds": {"B": 0.20, "D": 0.17}}
    j.update(idle_stage_cases())
    return j, {}


# ---------------------------------------------------------------- rate adapters (task 0075 item 2b)
RA_BLOCKS = {192_000: 10, 150_000: 8, 200_000: 10}     # input length = blocks x M (adapter() returns exactly n L / M outputs then)
RA_TAP_SAMPLES = 80


def build_rate_adapter():
    """kind "rate_adapter" (rate_adapter.json): RX adapter 192 / 150 / 200 kS/s -> 226.4 kS/s, analysis/rate_adapter_0063.py adapter(x, "rx", 16, rt =
    Rates(io, fc_hz of analysis/rate_adapter_0067.py CHOSEN)) on xorshift input (seed per rate, the C++ test builds the same float32 input). Stored: the
    design (L, M, cut-off, delay), 80 prototype taps in double (exact repr), the output length and RMS, and 200 output samples (the first 24, the last 8 and
    a spread in between). Compare: |error| <= 1e-5 x RMS of the whole output; taps 1e-12 relative to the peak tap."""
    from analysis import rate_adapter_0063 as RA, rate_adapter_0067 as RA67
    j = {"kind": "rate_adapter", "generator": "tools/gen_cpp_rx_vectors.py", "tolerances": {"output": "1e-5 of the RMS of the whole output", "taps": "1e-12 of the peak tap"},
         "cases": []}
    for k, (io, blocks) in enumerate(RA_BLOCKS.items()):
        rt = RA.Rates(io, RA67.CHOSEN[io][1])
        n_in = blocks * rt.m_rx
        seed = 7500 + k
        x = xorshift_complex(seed, n_in)
        y = RA.adapter(x, "rx", 16, rt=rt)
        assert len(y) == n_in * rt.l_rx // rt.m_rx
        h = RA.prototype(16, rt.l_rx, rt.beta, rt.fc_hz, rt.fs_up)
        tap_idx = [int((i * 97 + 5) % len(h)) for i in range(RA_TAP_SAMPLES)]
        n_out = len(y)
        idx = sorted(set(list(range(24)) + [int(i * 61 + 7) % n_out for i in range(168)] + list(range(n_out - 8, n_out))))
        j["cases"].append({"io_rate_hz": io, "l": rt.l_rx, "m": rt.m_rx, "fc_hz": rt.fc_hz, "beta": rt.beta, "seed": seed, "n_in": n_in, "n_out": n_out,
                           "delay_s": RA.delay_s("rx", 16, rt), "out_rms": fl(float(np.sqrt(np.mean(np.abs(y) ** 2)))),
                           "tap_index": tap_idx, "tap_value": [float(h[i]) for i in tap_idx],
                           "out_index": idx, "out": [fl(v) for i in idx for v in (y[i].real, y[i].imag)]})
    return j, {}


# ---------------------------------------------------------------- equaliser (task 0075 item 3b, stage 13 + 14)
EQ_SEED = 75032
EQ_TOL = {"weights": "1e-5 of the largest weight", "nv": "1e-5 relative", "press": "1e-5 relative",
          "taps": "identical except float32 ties (PRESS of the two candidates within 1e-6 relative): counted"}


def eq_hex(x):
    """float32 little-endian bytes of the interleaved re / im values as hex: the exact float32 inputs of the C++ test."""
    x = np.asarray(x, complex).ravel()
    return np.stack([x.real, x.imag], -1).astype("<f4").tobytes().hex()


def eq_pulse(x, alpha=0.2):
    """Raised-cosine pulse (the T/2 samples of an RRC-RRC chain), x in symbols."""
    x = np.asarray(x, float)
    d = 1 - (2 * alpha * x) ** 2
    near = np.abs(d) < 1e-9
    return np.sinc(x) * np.cos(np.pi * alpha * x) / np.where(near, 1.0, d) + np.where(near, np.pi / 4 * np.sinc(1 / (2 * alpha)), 0.0)


def eq_problem(rng_seed, n, snr_db, tau=0.0, echo=0.0, echo_delay=1.3, offset=0.0, qam=4, gain=0.9 - 0.4j, groups=None):
    """(R, b): n rows, 9 T/2 columns (centre 4), b = the symbols (unit energy), everything rounded to float32 (the values the C++ test reads).
    groups None: a raised-cosine channel with timing offset tau (symbols), an echo (amplitude echo, delay echo_delay symbols) and noise;
    groups = (a, b2, c, d): column j = gain_j x symbol + noise with the gain 1 at the centre column, a at columns 3 and 5, b2 at 2 and 6, c at 1 and 7,
    d at 0 and 8 (fixed phases): a channel whose useful length is set by these amplitudes. offset: added to every element."""
    rng = np.random.default_rng(rng_seed)
    if qam == 4:
        pts = np.array([1 + 1j, -1 + 1j, -1 - 1j, 1 - 1j]) / np.sqrt(2)
    else:
        lev = np.array([-3, -1, 1, 3])
        pts = (lev[:, None] + 1j * lev[None, :]).ravel() / np.sqrt(10)
    sym = pts[rng.integers(0, len(pts), n + 12)]
    noise = (rng.standard_normal((n, 9)) + 1j * rng.standard_normal((n, 9))) * np.sqrt(0.5 * 10 ** (-snr_db / 10))
    R = np.zeros((n, 9), complex)
    if groups is None:
        ks = np.arange(-6, 7)
        for j in range(9):
            x = (j - 4) / 2 - ks - tau
            h = gain * eq_pulse(x) + echo * np.exp(0.7j) * eq_pulse(x - echo_delay)
            R[:, j] = sum(h[q] * sym[6 + ks[q]: 6 + ks[q] + n] for q in range(len(ks)))
    else:
        amp = np.array([groups[3], groups[2], groups[1], groups[0], 1.0, groups[0], groups[1], groups[2], groups[3]])
        ph = np.exp(1j * np.array([0.3, -1.1, 2.0, 0.6, -0.4, 1.2, -2.2, 0.9, 1.7]))
        R = (gain * amp * ph)[None, :] * sym[6:6 + n, None]
    R = R + noise + offset
    b = sym[6:6 + n]
    return R.astype(np.complex64).astype(complex), b.astype(np.complex64).astype(complex)


def eq_candidates(R, b, counts, const):
    """The candidates of rx_v1_eq.train_select in its loop order: [taps, with constant, press as compared, nv] and the winner index (first strict minimum)."""
    from analysis import rx_v1_eq as EQ
    p = R.shape[1]
    one = np.ones(len(b)) if const else None
    out = []
    for c in counts or EQ.TAP_COUNTS:
        if c > p:
            continue
        o = p // 2 - c // 2
        for k in ((False,) if one is None else (False, True)):
            w, nv, press = EQ.train(np.c_[R[:, o:o + c], one] if k else R[:, o:o + c], b, const=k)
            out.append([int(c), bool(k), float(press) * ((1 + EQ.CONST_TOL) if k else 1.0), float(nv)])
    best = 0
    for i, cand in enumerate(out):
        if cand[2] < out[best][2]:
            best = i
    return out, best


def eq_case(name, R, b, counts=(), const=False, note=""):
    from analysis import rx_v1_eq as EQ
    cands, best = eq_candidates(R, b, list(counts), const)
    w, nv, taps = EQ.train_select(R, b, tuple(counts) or None, const=np.ones(len(b)) if const else None)
    assert taps == cands[best][0] and abs(nv - cands[best][3]) < 1e-12 * max(1.0, nv)
    ranked = sorted(c[2] for c in cands)
    gap = (ranked[1] - ranked[0]) / ranked[0] if len(ranked) > 1 else 1.0
    return {"name": name, "note": note, "rows": len(b), "counts": list(counts), "const": bool(const), "best_gap": float("%.3g" % gap),
            "R_hex": eq_hex(R), "b_hex": eq_hex(b),
            "candidates": [{"taps": c[0], "const": c[1], "press": float("%.15g" % c[2]), "nv": float("%.15g" % c[3])} for c in cands],
            "taps": int(taps), "constant": bool(cands[best][1]), "nv": float("%.15g" % nv), "press": float("%.15g" % cands[best][2]), "w": flat(w)}


def eq_bisect(make, lo, hi, pair):
    """Parameter value in [lo, hi] where candidates pair = (i, j) of eq_candidates have (nearly) equal PRESS (bisection on the sign of the difference);
    make(value) -> (R, b, counts, const). None when the interval has no sign change."""
    def gap(v):
        R, b, counts, const = make(v)
        cands, _ = eq_candidates(R, b, counts, const)
        return (cands[pair[0]][2] - cands[pair[1]][2]) / cands[pair[0]][2]
    glo, ghi = gap(lo), gap(hi)
    if glo * ghi > 0:
        return None
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        gm = gap(mid)
        if gm * glo > 0:
            lo, glo = mid, gm
        else:
            hi = mid
    return 0.5 * (lo + hi)


def eq_cases():
    cases = []
    sid = [EQ_SEED]

    def seed():
        sid[0] += 1
        return sid[0]

    # header-size training (64 preamble rows, 4 candidate lengths): raised-cosine channels with timing offset and echo, and a short channel
    for snr, tau, echo in ((14, 0.3, 0.2), (26, 0.4, 0.35)):
        R, b = eq_problem(seed(), 64, snr, tau, echo)
        cases.append(eq_case(f"header 64 rows snr {snr} dB tau {tau} echo {echo}", R, b))
    R, b = eq_problem(seed(), 64, 24, groups=(0.3, 0.08, 0.0, 0.0))
    cases.append(eq_case("header 64 rows short channel snr 24 dB", R, b))
    # header pass 2: preamble plus the 14 pilot rows, with the constant regressor tried
    for snr, off, groups in ((15, 0.0, (0.35, 0.1, 0.03, 0.0)), (22, 0.12, (0.25, 0.0, 0.0, 0.0))):
        R, b = eq_problem(seed(), 78, snr, offset=off, groups=groups)
        cases.append(eq_case(f"header 78 rows snr {snr} dB offset {off}", R, b, const=True))
    # payload training (36 rows, counts (1, 3)), with and without the constant regressor
    for snr, const, groups in ((8, False, (0.2, 0, 0, 0)), (14, False, (0.5, 0, 0, 0)), (22, True, (0.15, 0, 0, 0)), (30, False, (0.05, 0, 0, 0))):
        R, b = eq_problem(seed(), 36, snr, groups=groups)
        cases.append(eq_case(f"payload 36 rows (1, 3) snr {snr} dB const {const}", R, b, (1, 3), const))
    R, b = eq_problem(seed(), 64, 20, 0.35, 0.25, qam=16)
    cases.append(eq_case("header-size 64 rows 16-QAM snr 20 dB", R, b, (1, 3, 5, 9)))
    # near ties of the selection: one group amplitude (tap counts) or the offset amplitude (constant regressor) tuned by bisection until two PRESS
    # values nearly coincide
    for gi, pair in ((0, (0, 1)), (1, (1, 2)), (2, (2, 3))):
        base = seed()

        def make(v, gi=gi, base=base):
            g = [0.0, 0.0, 0.0, 0.0]
            g[gi] = v
            for i in range(gi):
                g[i] = 0.5
            R, b = eq_problem(base, 40, 22, groups=tuple(g))
            return R, b, [], False
        v = eq_bisect(make, 0.0, 0.3 if gi < 2 else 0.6, pair)
        if v is not None:
            R, b, _, _ = make(v)
            cases.append(eq_case(f"near tie of candidates {pair}, group {gi} amplitude {v:.6f}", R, b, note="bisected"))
    for pair in ((0, 1), (2, 3)):
        base = seed()

        def make(v, base=base):
            R, b = eq_problem(base, 40, 20, offset=v, groups=(0.3, 0.0, 0.0, 0.0))
            return R, b, (1, 3), True
        v = eq_bisect(make, 0.0, 0.5, pair)
        if v is not None:
            R, b, counts, const = make(v)
            cases.append(eq_case(f"near tie with / without constant, candidates {pair}, offset {v:.6f}", R, b, counts, const, "bisected"))
    return cases


EQ_REG_CASES = ((5, 3000, 100.3, 32.0, 260, 16, 9), (6, 3000, 70.55, 32.0 * (1 + 40e-6), 260, 16, 9), (7, 1500, 40.2, 16.0 * (1 - 50e-6), 80, 8, 9),
                (8, 800, 20.9, 8.0, 60, 4, 3), (9, 800, 12.0, 8.0, 40, 4, 1))


def eq_regressor_cases():
    """rx_v1_eq.regressors on xorshift streams (the C++ test builds the same float32 stream): positions p0 + spacing i, taps `step` apart."""
    from analysis import rx_v1_eq as EQ
    out = []
    for seed, n_m, p0, spacing, count, step, ntaps in EQ_REG_CASES:
        n_m = int(p0 + spacing * (count - 1)) + (ntaps // 2) * step + 8   # the last tap position + 8 samples
        m = xorshift_complex(EQ_SEED + seed, n_m)
        pos = p0 + spacing * np.arange(count)
        R = EQ.regressors(m, pos, step, ntaps)
        rows = sorted(set([0, 1, 2, count // 2, count - 2, count - 1] + [int((i * 37 + 5) % count) for i in range(14)]))
        out.append({"seed": EQ_SEED + seed, "n_m": n_m, "p0": p0, "spacing": spacing, "count": count, "step": step, "ntaps": ntaps,
                    "rows": rows, "values": [fl(v) for r in rows for z in R[r] for v in (z.real, z.imag)]})
    return out


def build_equalizer():
    """kind "equalizer" (equalizer.json): rx_v1_eq.regressors on xorshift streams and train_select / train / press on stored float32 problems (hex) of
    header (64 and 78 rows) and payload sizes with several SNRs, tap counts, with / without the constant regressor, and bisected near ties; the
    stored sim/vectors/stages/rx_stages.json keys `lagrange` and `equalizer` are checked by the C++ test as they are. Compare: weights 1e-5 of the
    largest weight, nv and press 1e-5 relative, tap count identical except float32 ties."""
    j = {"kind": "equalizer", "generator": "tools/gen_cpp_rx_vectors.py", "seed": EQ_SEED, "stored": "sim/vectors/stages/rx_stages.json",
         "tolerances": EQ_TOL, "regressors": eq_regressor_cases(), "cases": eq_cases()}
    return j, {}


def build_rx_decode():
    """kind "rx_decode" (rx_decode.json + rx_decode_*.cf32 / .f32, task 0075 item 3b): soft demapper and batch decode chain; see tools/gen_cpp_rx_decode_vectors.py."""
    sys.path.insert(0, str(REPO / "tools"))
    import gen_cpp_rx_decode_vectors as G
    return G.build_rx_decode()


def build_clock_grid():
    """kind "clock_grid" (clock_grid.json + clock_grid_mf.i16, task 0075 item 3b): sample-clock grid search; see tools/gen_cpp_clock_vectors.py."""
    sys.path.insert(0, str(REPO / "tools"))
    import gen_cpp_clock_vectors as G
    return G.build_clock_grid()


def build_tracking():
    """kind "tracking" (tracking.json, task 0075 item 3b stage 15): gain / phase tracking and pilot noise; see tools/gen_cpp_tracking_vectors.py."""
    sys.path.insert(0, str(REPO / "tools"))
    import gen_cpp_tracking_vectors as G
    return G.build_tracking()


FILES = {"fft.json": build}
BIN_BUILDERS = {"clock_grid.json": build_clock_grid, "rx_decode.json": build_rx_decode, "rx_search.json": build_search, "rx_idle.json": build_idle, "rate_adapter.json": build_rate_adapter, "equalizer.json": build_equalizer, "tracking.json": build_tracking}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when a committed vector file differs from the generator output")
    a = ap.parse_args(argv)
    bad = 0
    outputs = {name: json.dumps(fn(), separators=(",", ":")).encode() + b"\n" for name, fn in FILES.items()}
    for name, fn in BIN_BUILDERS.items():
        j, files = fn()
        outputs[name] = json.dumps(j, separators=(",", ":")).encode() + b"\n"
        outputs.update(files)
    for name, data in outputs.items():
        path = OUT_DIR / name
        if a.check:
            if not path.exists() or path.read_bytes() != data:
                print(f"{path}: differs from the generator output (run tools/gen_cpp_rx_vectors.py)", file=sys.stderr)
                bad += 1
        else:
            path.write_bytes(data)
            print(f"wrote {path} ({len(data) / 1024:.1f} kB)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
