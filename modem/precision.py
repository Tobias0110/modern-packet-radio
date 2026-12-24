# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Precision switch of the frame v1 receiver for the float32 study of the C++ port (task 0034 item 2). Study only.

Default: every stage in float64 and the helpers return their argument unchanged, so the receiver stays bit-exact.
    from modem import precision as PR
    PR.configure(f32=("eq", "track"), cfo="rotator", offset=10**8)   ...   PR.reset()
Stages (F32): mf (matched filters), pos (fractional sample positions), edges (energy_steps: decimation and cumulative power sums),
sync (coherent search and refine after the matched filter), eq (Lagrange interpolation, regressors, ridge LS training, PRESS,
apply), track (pilot gain tracking: ramp, local regression, interpolation, static gain grid), demap (soft demapper), viterbi (path
metrics). Every float32 stage converts its result back to float64 at its boundary, so one stage can be tested on its own.
CFO (derotation phase): "float64" (default), "float32" (phase computed per sample in float32 from the stream index), "rotator"
(phase anchored in double every ROT_BLOCK samples, float32 recursive rotation inside the block). STREAM_OFFSET is added to the
sample index of the phase: a real-time receiver counts from the start of the stream, not from the start of a 0.25 s test signal.
VITERBI: an alternative decoder callable(llr, K) -> bits for modem.fec.decode_blocks (quantised Viterbi, item 3); None = fec.viterbi.
LEAKS counts float32 stages whose result came back in double precision (an operand promoted the computation).
"""
import numpy as np

STAGES = ("mf", "pos", "edges", "sync", "eq", "track", "demap", "viterbi")
CFO_MODES = ("float64", "float32", "rotator")
F32 = set()
CFO = "float64"
ROT_BLOCK = 1024
STREAM_OFFSET = 0
VITERBI = None
LEAKS = {}


def configure(f32=(), cfo="float64", offset=0, viterbi=None, rot_block=1024):
    global CFO, STREAM_OFFSET, VITERBI, ROT_BLOCK
    bad = set(f32) - set(STAGES)
    if bad or cfo not in CFO_MODES:
        raise ValueError(f"unknown stage {sorted(bad)} or cfo mode {cfo!r}")
    F32.clear()
    F32.update(f32)
    CFO, STREAM_OFFSET, VITERBI, ROT_BLOCK = cfo, int(offset), viterbi, int(rot_block)
    LEAKS.clear()


def reset():
    configure()


def on(stage):
    return stage in F32


def c(x, stage):
    """Complex input of a stage: complex64 when the stage runs in float32, else unchanged."""
    return np.asarray(x).astype(np.complex64) if stage in F32 else x


def r(x, stage):
    """Real input of a stage: float32 when the stage runs in float32, else unchanged."""
    return np.asarray(x).astype(np.float32) if stage in F32 else x


def out(x, stage):
    """Result of a stage back in double precision (stage boundary); counts results that were not single precision."""
    if stage not in F32:
        return x
    x = np.asarray(x)
    if x.dtype in (np.float64, np.complex128):
        LEAKS[stage] = LEAKS.get(stage, 0) + 1
    return x.astype(np.complex128 if np.iscomplexobj(x) else np.float64)


def positions(a, step, k):
    """a + step * k (fractional sample positions); in float32 with the pos stage."""
    if "pos" in F32:
        return np.float32(a) + np.float32(step) * np.asarray(k, np.float32)
    return a + step * k


def rotator(n, cfo, n0, fs):
    """exp(-2j pi cfo (k + n0 + STREAM_OFFSET) / fs), k < n, in complex64 by the CFO mode (not used for "float64")."""
    n0 = int(n0) + STREAM_OFFSET
    if CFO == "float32":
        k = (np.arange(n, dtype=np.int64) + n0).astype(np.float32)
        return np.exp(np.complex64(1j) * (np.float32(-2 * np.pi * cfo / fs) * k))
    w = -2 * np.pi * cfo / fs
    m = np.arange(0, n, ROT_BLOCK, dtype=np.int64) + n0
    anchor = np.exp(1j * np.mod(w * m.astype(np.float64), 2 * np.pi)).astype(np.complex64)
    steps = np.full(ROT_BLOCK, np.exp(1j * w), np.complex64)
    steps[0] = 1
    return (anchor[:, None] * np.cumprod(steps)[None, :]).ravel()[:n]
