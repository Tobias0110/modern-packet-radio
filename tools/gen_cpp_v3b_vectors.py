# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 R2: vectors for the C++ port of the equaliser option V3b (specification docs/cpp-port/v3b-specification.md), kind "v3b"
(cpp/tests/vectors/v3b.json). Standalone generator (own main, same --check convention as tools/gen_cpp_rx_vectors.py).

    python3 tools/gen_cpp_v3b_vectors.py            # writes cpp/tests/vectors/v3b.json
    python3 tools/gen_cpp_v3b_vectors.py --check    # exit 1 when the committed file differs from the generator output

Reference = analysis/rx_v1_eq.py v3b / v3b_solve / v3b_interp (the receiver option, `EQ_V3B`) on the float32-rounded inputs (the C++ regressors are
float32), double precision inside; cross-checked in tests/test_rx_v3b_0090.py against the study's own code path (analysis/tracking_0089.py window_ls /
interp_taps), which is a second implementation of the same recipe (cumulative sums instead of per-window sums).

A case is one burst: training (36 symbols) + payload with pilots (pilot_mask), regressors R of the T/2 equaliser (9 columns, float32 complex hex,
row = symbol: the first 36 rows the training), the burst-average taps wref (the retraining pass, float32 hex, 9 values), nv_train (training noise
variance estimate), the tap count `taps` of the retraining pass (the V3b columns), the candidate half windows (ms), kappa and the expected result:
  rho          residual carrier offset (rad / symbol, float32) of the pilots (rx_v1_eq._ramp_and_q on the retrained taps): the rows are divided by
               exp(j rho (i - 36)) (i = row index, training rows 0 .. 35) before the window solves
  mu           ridge weight kappa * nv_train / |wref_used|^2
  scores       error estimate of every candidate window, chosen index and half window (ms), nv (noise variance estimate of the chosen window)
  W_hex        taps at the update times of the chosen window (row 0: the training update at symbol 18, then one per pilot), complex64 hex, `taps` columns
  z_hex        equalised payload symbols (complex64 hex)
  solves       a few single window solves for the chosen window (update index k): the known rows lo .. hi-1 of the window, the normal-equation sums
               A = sum r^H r and b = sum r^H d (without ridge), the leverage h and the solved taps, numbers rounded to 9 significant digits
Groups: stress_fd5 (STRESS 25 dB, fd 5 Hz, 16-QAM, P = 16: short window wins), alpine_fd2 (ALPINE 30 dB, fd 2 Hz, 64-QAM, P = 16), static_p32 (ALPINE 30 dB,
fd 0, 4-QAM, P = 32: the long window / one tap), cfo10_fd2 (ALPINE 30 dB, fd 2 Hz, 16-QAM, residual carrier offset 10 Hz). Seeded; the channel is the study's (VaryingPaths).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
OUT = REPO / "cpp" / "tests" / "vectors" / "v3b.json"
N_DATA = 320
SOLVE_K = (0, 1, 9, -1)       # update indices of the stored single solves (0 = the training update, -1 = the last pilot)
CASES = [("stress_fd5", "STRESS", 25.0, 5.0, 4, 16, 1, 0.0), ("alpine_fd2", "ALPINE", 30.0, 2.0, 6, 16, 2, 0.0), ("static_p32", "ALPINE", 30.0, 0.0, 2, 32, 3, 0.0),
         ("cfo10_fd2", "ALPINE", 30.0, 2.0, 4, 16, 5, 10.0)]


def fl(x):
    return float("%.9g" % x)


def c32hex(x):
    return np.asarray(x, complex).astype(np.complex64).astype("<c8").tobytes().hex()


def c32(x):
    return np.asarray(x, complex).astype(np.complex64).astype(complex)


def flat(v):
    return [fl(q) for z in np.asarray(v, complex).ravel() for q in (z.real, z.imag)]


def burst(prof, esn0, fd, bps, P, sid, cfo_hz):
    """(R, s, mask, wref, nv_train, taps) of one study burst (analysis.tracking_0089 channel, timing by the training cost)."""
    from analysis import rx_v1_eq as EQ
    from analysis import tracking_0089 as T
    from sounder import frame_v1 as F
    rng = np.random.default_rng(np.random.SeedSequence([T.BASE_SEED + 90, sid, bps, N_DATA, P]))
    s, mask = T.make_burst(rng, bps, N_DATA, P)
    t0 = float(np.random.default_rng(np.random.SeedSequence([T.BASE_SEED + 90, sid, 7])).uniform(0, 60))
    r, base, sig2 = T.channel_rx(rng, s, prof, fd, 1000 + sid, esn0, True, t0)
    off = T.best_timing(r, base, s, sig2)
    R = T.regressors(r, base, len(s), off)
    R = R * np.exp(2j * np.pi * cfo_hz / T.RS * np.arange(len(s)))[:, None]      # residual carrier offset (the T/2 taps share the symbol phase)
    _, w2, _, _ = T.receiver(R, s, mask, bps, P)
    _, nvt, _ = EQ.train_select(R[:F.TRAIN_LEN], F.TRAINING, (1, 3))
    return R, s, mask, w2, float(nvt), int(np.count_nonzero(w2))


def build():
    from analysis import rx_v1
    from analysis import rx_v1_eq as EQ
    from sounder import frame_v1 as F
    n0 = F.TRAIN_LEN
    cases = []
    for name, prof, esn0, fd_, bps, P, sid, cfo in CASES:
        R, s, mask, w2, nvt, taps = burst(prof, esn0, fd_, bps, P, sid, cfo)
        R32, w32 = c32(R), c32(w2)
        pil = np.flatnonzero(mask)
        ref = c32(s[n0:][mask])
        train = F.TRAINING
        rho = float(np.float32(EQ._ramp_and_q((R32 @ w32)[n0:], pil, ref)[1]))      # float32 rho: the C++ input
        gain = np.exp(1j * rho * (np.arange(len(s)) - n0))
        z, nv, ms, scores, W = EQ.v3b(R32, n0, train, pil, ref, w32, nvt, rx_v1.V3B_WINDOWS_MS, 28300.0, EQ.V3B_KAPPA, taps, gain)
        o = R.shape[1] // 2 - taps // 2
        Ru, wr = R32[:, o:o + taps] / gain[:, None], w32[o:o + taps]
        mu = EQ.V3B_KAPPA * nvt / float(np.real(np.vdot(wr, wr)))
        known = np.r_[np.arange(n0), n0 + pil]
        d = np.r_[train, ref]
        tu = np.r_[n0 // 2, n0 + pil].astype(float)
        H = ms * 1e-3 * 28300.0
        solves = []
        for k in SOLVE_K:
            k = k % len(tu)
            sel = np.flatnonzero(np.abs(known - tu[k]) <= H)
            Rs = Ru[known[sel]]
            A = Rs.conj().T @ Rs
            b = Rs.conj().T @ d[sel]
            _, hh = EQ.v3b_solve(Ru[known], d, known.astype(float), tu[k:k + 1], H, mu, wr)
            solves.append({"k": int(k), "t": float(tu[k]), "lo": int(sel[0]), "hi": int(sel[-1] + 1), "A": flat(A), "b": flat(b), "h": fl(hh[0]), "w": flat(W[k])})
        cases.append({"name": name, "bps": bps, "spacing": P, "n_data": N_DATA, "n": len(s), "pilots": int(len(pil)), "taps": taps, "ntaps_regressors": int(R.shape[1]),
                      "kappa": EQ.V3B_KAPPA, "windows_ms": list(rx_v1.V3B_WINDOWS_MS), "rate_sym": 28300.0, "nv_train": fl(nvt), "rho": rho, "cfo_hz": cfo, "mu": fl(mu),
                      "R_hex": c32hex(R32), "wref_hex": c32hex(w32), "ref_hex": c32hex(ref), "chosen_ms": ms, "scores": [fl(q) for q in scores], "nv": fl(nv),
                      "W_hex": c32hex(W), "z_hex": c32hex(z), "solves": solves})
    return {"kind": "v3b", "train_len": n0, "cases": cases}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    data = json.dumps(build(), separators=(",", ":")).encode() + b"\n"
    if a.check:
        if not OUT.exists() or OUT.read_bytes() != data:
            print(f"{OUT}: differs from the generator output (run tools/gen_cpp_v3b_vectors.py)", file=sys.stderr)
            return 1
        return 0
    OUT.write_bytes(data)
    print(f"wrote {OUT} ({len(data) / 1024:.1f} kB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
