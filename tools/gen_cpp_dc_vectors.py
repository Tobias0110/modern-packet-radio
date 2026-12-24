# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0092 A: vectors for the C++ port of the receiver DC removal, kind "dc_removal" (cpp/tests/vectors/dc_removal.json). Standalone generator (same --check
convention as tools/gen_cpp_v3b_vectors.py).

    python3 tools/gen_cpp_dc_vectors.py            # writes cpp/tests/vectors/dc_removal.json
    python3 tools/gen_cpp_dc_vectors.py --check    # exit 1 when the committed file differs from the generator output

Two parts.
1. "stage": analysis/rx_dc.py DcRemover (the reference of cpp/src/rx/dc_remover.h) driven by a recorded call script on a long synthetic stream that both sides
   compute exactly (no samples in the file): sample n = A ((g >> 16) - 32768, (g & 0xFFFF) - 32768) / 32768 + line(n), g = (n x 2654435761) mod 2^32, in float32
   (every operation exact or one float32 rounding, the same in C++), A = AMP, x BURST_GAIN inside the "burst" ranges; line(n) = the float32 constant of the
   piece of n (a step at the given sample). The script: subtract blocks of seeded random sizes; accumulate the subtracted samples with a lag (the blanker's
   delay) and with zeroed ranges (blanker events); exclude the burst ranges when the stream passes their start; commit with the frontier `lag` behind.
   Expected: the estimate after every commit that changed it (complex, 17 significant digits), the final stats (a held frontier: hold = [from, until) keeps it at `from`), and the subtracted output at every 9973rd
   sample plus its sum (complex double).
2. "column": rx_v1_eq.train_select(R, b, None, const=column) (the DC regressor of the payload retraining, rx_v1.payload_stage with DC_FIT) on seeded rows with
   and without a DC term: chosen taps, constant flag, nv and the weights (stride + 1), the inputs as float32 / float64 complex hex.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
OUT = REPO / "cpp" / "tests" / "vectors" / "dc_removal.json"
AMP = 0.01
BURST_GAIN = 8.0
SAMPLE_STEP = 9973


def f17(x):
    return float("%.17g" % x)


def stream(n0, n, pieces, bursts):
    """Samples n0 .. n0 + n - 1 of the synthetic stream (complex64), as the C++ checker computes them."""
    k = np.arange(n0, n0 + n, dtype=np.uint64)
    g = (k * np.uint64(2654435761)) & np.uint64(0xFFFFFFFF)
    re = ((g >> np.uint64(16)).astype(np.int64) - 32768).astype(np.float32) / np.float32(32768.0)
    im = ((g & np.uint64(0xFFFF)).astype(np.int64) - 32768).astype(np.float32) / np.float32(32768.0)
    amp = np.full(n, np.float32(AMP), np.float32)
    for lo, hi in bursts:
        sel = (k >= lo) & (k < hi)
        amp[sel] = np.float32(AMP) * np.float32(BURST_GAIN)
    re = re * amp
    im = im * amp
    lr = np.zeros(n, np.float32)
    li = np.zeros(n, np.float32)
    for start, (a, b) in pieces:
        sel = k >= start
        lr[sel] = np.float32(a)
        li[sel] = np.float32(b)
    return (re + lr) + 1j * (im + li)


def stage_case(name, seed, total, pieces, bursts, blanks, lag, acc_delay, hold=None):
    from analysis import rx_dc as DC
    rng = np.random.default_rng(seed)
    r = DC.DcRemover()
    ops, estimates = [], []
    pending_acc = []          # (first, samples) subtracted but not yet accumulated
    exc = sorted(bursts)
    k = 0
    pos = 0
    out_samples, out_sum = [], 0j
    acc_pos = 0
    last_est = None
    while pos < total:
        n = int(min(total - pos, rng.integers(300, 20000)))
        while k < len(exc) and exc[k][0] < pos + n:
            lo, hi = exc[k][0] - DC.DC_GUARD, exc[k][1] + DC.DC_GUARD
            r.exclude(lo, hi)
            ops.append(["exc", lo, hi])
            k += 1
        x = stream(pos, n, pieces, bursts)
        y = r.subtract(x, pos)
        ops.append(["sub", pos, n])
        for i in range(-(-pos // SAMPLE_STEP) * SAMPLE_STEP, pos + n, SAMPLE_STEP):
            v = complex(y[i - pos])
            out_samples.append([i, f17(v.real), f17(v.imag)])
        out_sum += complex(np.sum(y.astype(complex)))
        yb = y.copy()
        for lo, hi in blanks:                       # the blanker zeroes its events
            a, b = max(lo, pos), min(hi, pos + n)
            if a < b:
                yb[a - pos:b - pos] = 0
        pending_acc.append(yb)
        pos += n
        while pending_acc and acc_pos + len(pending_acc[0]) <= pos - acc_delay:
            blk = pending_acc.pop(0)
            r.accumulate(blk, acc_pos)
            ops.append(["acc", acc_pos, len(blk)])
            acc_pos += len(blk)
        fr = pos - lag
        if hold is not None and hold[0] <= pos < hold[1]:   # a pending candidate holds the frontier at its earliest sample
            fr = min(fr, hold[0])
        r.commit(fr)
        ops.append(["com", fr])
        e = r.estimate()
        if e != last_est:
            estimates.append([len(ops) - 1, f17(e.real), f17(e.imag)])
            last_est = e
    return dict(name=name, total=total, hold=list(hold) if hold else None, amp=AMP, burst_gain=BURST_GAIN, pieces=[[s, f17(a), f17(b)] for s, (a, b) in pieces], bursts=[list(b) for b in bursts],
                blanks=[list(b) for b in blanks], ops=ops, estimates=estimates, stats=r.stats, sample_step=SAMPLE_STEP, samples=out_samples,
                out_sum=[f17(out_sum.real), f17(out_sum.imag)])


def c32hex(x):
    return np.asarray(x, complex).astype(np.complex64).astype("<c8").tobytes().hex()


def c64hex(x):
    return np.asarray(x, complex).astype("<c16").tobytes().hex()


def column_case(name, seed, rows, dc, cfo_hz, tol):
    from analysis import rx_v1_eq as EQ
    from sounder import frame_v1 as F
    rng = np.random.default_rng(seed)
    p = 9
    b = np.exp(1j * (np.pi / 4 + np.pi / 2 * rng.integers(4, size=rows)))            # QPSK targets
    h = np.array([0.05, -0.1, 0.2, 0.6, 1.0, 0.3, -0.1, 0.05, 0.02]) * 0.02 * np.exp(0.4j)
    R = np.outer(b, h) + (rng.standard_normal((rows, p)) + 1j * rng.standard_normal((rows, p))) * 0.004   # rows of a 9-column regressor
    w = 2 * np.pi * cfo_hz / F.FS
    pos = 40.0 + 16 * np.arange(rows)
    u = np.exp(-1j * w * pos)
    if dc:
        R = R + 0.01 * np.exp(0.7j) * u[:, None]
    R = R.astype(np.complex64).astype(complex)
    b = b.astype(np.complex64).astype(complex)
    wt, nv, taps = EQ.train_select(R, b, None, const=u, const_tol=tol)
    return dict(name=name, rows=rows, stride=p, const_tol=tol, R_hex=c32hex(R), b_hex=c32hex(b), column_hex=c64hex(u), taps=int(taps), constant=bool(wt[p] != 0), nv=f17(nv),
                weights=[[f17(z.real), f17(z.imag)] for z in wt])


def build():
    stage = [
        stage_case("idle_static", 1, 1_300_000, [(0, (3e-3, -2e-3))], [], [], 26 * 1024, 4864),
        stage_case("bursts_step_blanks", 2, 1_600_000, [(0, (2e-3, 1e-3)), (900_000, (-1e-3, 2.5e-3))],
                   [(200_000, 260_000), (500_000, 1_100_000), (1_300_000, 1_310_000)], [(100_000, 100_040), (700_123, 700_200), (1_450_000, 1_451_000)],
                   26 * 1024, 3000),
        stage_case("held_frontier_drops", 3, 2_900_000, [(0, (1e-3, 1e-3)), (1_000_000, (2e-3, 0.0))], [(100_000, 400_000)], [], 26 * 1024, 4864,
                   hold=(100_000, 2_600_000)),
        stage_case("startup_burst", 4, 700_000, [(0, (1.5e-3, -1e-3))], [(0, 6000)], [], 26 * 1024, 4864),   # a burst at the stream start: the quietest chunk
    ]
    from analysis import rx_v1 as RX
    column = [column_case("dc_present", 11, 120, True, 1800.0, RX.DC_FIT_TOL), column_case("dc_free", 12, 120, False, -2300.0, RX.DC_FIT_TOL),
              column_case("dc_present_cfo0", 13, 60, True, 0.0, RX.DC_FIT_TOL), column_case("dc_free_tol0", 14, 120, False, 700.0, 0.0),
              column_case("dc_present_tol_eq", 15, 120, True, -900.0, 0.1)]
    from analysis import rx_dc as DC
    consts = dict(chunk=DC.DC_CHUNK, ring=DC.DC_RING, tau_chunks=DC.DC_TAU_CHUNKS, guard=DC.DC_GUARD, edge_hold=DC.DC_EDGE_HOLD)
    return dict(kind="dc_removal", generator="tools/gen_cpp_dc_vectors.py", reference="analysis/rx_dc.py DcRemover; analysis/rx_v1_eq.py train_select(const=column)",
                constants=consts, stage=stage, column=column)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text = json.dumps(build(), separators=(",", ":")) + "\n"
    if a.check:
        ok = OUT.exists() and OUT.read_text() == text
        print("dc_removal.json " + ("up to date" if ok else "DIFFERS from the generator"))
        return 0 if ok else 1
    OUT.write_text(text)
    print(f"wrote {OUT} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
