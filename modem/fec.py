# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""K=7 (133,171) convolutional code, puncturing, bit interleaver, Gray QAM, max-log soft demapper, soft Viterbi.

Reproduces sim/fec_bcc.py bit-exactly (ADR 0014). Conventions: LLR > 0 means bit 0; unit average symbol energy;
noise_var = E|n|^2 per complex symbol (Es/N0 = 1/noise_var).
Mapping: identical to the simulation and to sounder.qam (first half of the symbol bits -> I, MSB first, Gray per axis,
levels -(L-1)..(L-1) normalised to unit energy); the mapper reuses sounder.qam.qam_map (checked in tests).
Interleaver (ADR 0018, language-neutral, integers only): xorshift32 Fisher-Yates permutation of the punctured codeword of
n bits, see interleaver(); tx[i] = coded[perm[i]]. Identical to sim/interleaver.py (test vectors in
sim/interleaver_vectors.json). The last symbol is padded with zero bits (ignored on decode).
Bit order of the code: A (G=133) first, then B (G=171); puncture patterns run over A1 B1 A2 B2 ...
"""
import math
import numpy as np
from sounder.qam import qam_map as _sq_map

from modem import precision as PR

G = (0o133, 0o171)
TAIL = 6
INTERLEAVER_SEED = 0x6D6F646D                         # ASCII "modm" (ADR 0018)
_M32 = 0xFFFFFFFF
PUNCT = {"1/2": (1, 1), "2/3": (1, 1, 1, 0), "3/4": (1, 1, 1, 0, 0, 1), "5/6": (1, 1, 1, 0, 0, 1, 1, 0, 0, 1)}
_BPS = {"qpsk": 2, "16qam": 4, "64qam": 6}
_NAME = {"qpsk": "QPSK", "16qam": "16-QAM", "64qam": "64-QAM"}
_LADDER = [("qpsk", r) for r in ("1/2", "2/3", "3/4", "5/6")] + [("16qam", r) for r in ("1/2", "2/3", "3/4", "5/6")] \
    + [("64qam", r) for r in ("2/3", "3/4", "5/6")]
MODES = [{"id": i, "name": f"{_NAME[m]} {r}", "modulation": m, "rate": r, "bits_per_symbol": _BPS[m]}
         for i, (m, r) in enumerate(_LADDER)]


def mode(x):
    """Mode dict from id (int) or name ('QPSK 1/2'; case/space/dash insensitive); a mode dict is returned unchanged."""
    if isinstance(x, dict):
        return x
    if isinstance(x, (int, np.integer)):
        return MODES[int(x)]
    key = str(x).lower().replace("-", "").replace(" ", "")
    for md in MODES:
        if md["name"].lower().replace("-", "").replace(" ", "") == key:
            return md
    raise KeyError(x)


# ---------------------------------------------------------------- code
def conv_encode(bits):
    """bits (K,) -> (2*(K+6),) coded bits A1 B1 A2 B2 ..., 6 zero tail bits appended."""
    b = np.concatenate([np.asarray(bits, np.int64).ravel(), np.zeros(TAIL, np.int64)])
    n = len(b)
    out = np.empty(2 * n, np.uint8)
    for j, g in enumerate(G):   # MSB of g acts on u[t], LSB on u[t-6]
        taps = [(g >> (6 - d)) & 1 for d in range(7)]
        out[j::2] = np.convolve(b, taps)[:n] & 1
    return out


def puncture_mask(n, rate):
    return np.resize(np.array(PUNCT[rate], bool), n)


def puncture(coded, rate):
    return np.asarray(coded)[puncture_mask(len(coded), rate)]


def depuncture(values, rate, n_full):
    """values (..., n_kept) -> (..., n_full) with zeros at punctured positions."""
    values = np.asarray(values, float)
    out = np.zeros(values.shape[:-1] + (n_full,))
    out[..., puncture_mask(n_full, rate)] = values
    return out


def coded_bits(k_info, rate):
    """Bits after encoding (2*(K+6)) and puncturing."""
    return int(puncture_mask(2 * (k_info + TAIL), mode_rate(rate)).sum())


def mode_rate(rate):
    return rate["rate"] if isinstance(rate, dict) else rate


def n_symbols(k_info, md):
    """ceil(coded_bits / bits_per_symbol); the last symbol is padded with zero bits."""
    md = mode(md)
    return -(-coded_bits(k_info, md["rate"]) // md["bits_per_symbol"])


def _xorshift32(x):
    x ^= (x << 13) & _M32
    x ^= x >> 17
    x ^= (x << 5) & _M32
    return x


_PERMS = {}


def interleaver(n):
    """Codeword bit interleaver of n bits (ADR 0018): tx[k] = coded[p[k]] with p from a Fisher-Yates shuffle driven by xorshift32.

    state = (SEED + n) mod 2^32 (1 if zero); 8 xorshift32 outputs are discarded; p = 0 .. n-1; for i = n-1 down to 1:
    state = xorshift32(state), j = state mod (i + 1), swap p[i], p[j]. xorshift32: x ^= x << 13; x ^= x >> 17; x ^= x << 5
    (modulo 2^32). Pure integer arithmetic, no NumPy generator; the result is cached per n (read-only int64 array)."""
    n = int(n)
    p = _PERMS.get(n)
    if p is None:
        state = (INTERLEAVER_SEED + n) & _M32 or 1
        for _ in range(8):
            state = _xorshift32(state)
        q = list(range(n))
        for i in range(n - 1, 0, -1):
            state = _xorshift32(state)
            j = state % (i + 1)
            q[i], q[j] = q[j], q[i]
        p = np.array(q, np.int64)
        p.setflags(write=False)
        _PERMS[n] = p
    return p


def interleave(bits, perm=None):
    perm = interleaver(len(bits)) if perm is None else perm
    return np.asarray(bits)[perm]


def deinterleave(values, perm=None):
    """Inverse of interleave along the last axis."""
    values = np.asarray(values)
    perm = interleaver(values.shape[-1]) if perm is None else perm
    out = np.empty_like(values)
    out[..., perm] = values
    return out


# ---------------------------------------------------------------- QAM
def qam_map(bits, bits_per_symbol):
    """bits (n*bps,) -> complex symbols (n,); pads the tail with zero bits to a whole symbol."""
    bits = np.asarray(bits, np.int64).ravel()
    pad = (-len(bits)) % bits_per_symbol
    return _sq_map(np.concatenate([bits, np.zeros(pad, np.int64)]), bits_per_symbol)


_AX = {}


def _axis(m):
    """Per-axis levels (unit-energy symbol scaling) and bit labels (L, m), Gray, MSB first."""
    if m not in _AX:
        L = 1 << m
        norm = math.sqrt(2 * (L * L - 1) / 3)
        idx = np.arange(L)
        gray = idx ^ (idx >> 1)
        lab = (gray[:, None] >> np.arange(m - 1, -1, -1)) & 1
        _AX[m] = ((2 * idx - (L - 1)) / norm, lab)
    return _AX[m]


def soft_demap(y, noise_var, bits_per_symbol):
    """Exact max-log LLRs, (..., n) complex -> (..., n*bps); LLR = (d1^2 - d0^2)/noise_var, > 0 => bit 0."""
    y = PR.c(np.asarray(y), "demap")
    m = bits_per_symbol // 2
    lv, lab = _axis(m)
    lv = PR.r(lv, "demap")
    nv = np.broadcast_to(np.asarray(noise_var, lv.dtype), y.shape)
    out = np.empty(y.shape + (2, m), lv.dtype)
    for ax, comp in enumerate((y.real, y.imag)):
        d2 = (comp[..., None] - lv) ** 2
        for i in range(m):
            out[..., ax, i] = d2[..., lab[:, i] == 1].min(-1) - d2[..., lab[:, i] == 0].min(-1)
    out /= nv[..., None, None]
    return PR.out(out.reshape(y.shape[:-1] + (y.shape[-1] * bits_per_symbol,)), "demap")


# ---------------------------------------------------------------- Viterbi
def _parity(x):
    return bin(x).count("1") & 1


# trellis: new state ns (6 bits, newest bit at bit 5) comes from previous states p0, p1 with input u = ns >> 5
_NS = np.arange(64)
_U = _NS >> 5
_P0 = (_NS & 31) << 1
_P1 = _P0 | 1
_OUTT = np.array([[2 * _parity(((u << 6) | s) & G[0]) + _parity(((u << 6) | s) & G[1]) for u in (0, 1)]
                  for s in range(64)])
_O0 = _OUTT[_P0, _U]
_O1 = _OUTT[_P1, _U]


def viterbi(llr, K):
    """Vectorised soft Viterbi. llr (B, 2*(K+6)) or (2*(K+6),) (>0 => bit 0, 0 for punctured), terminated in state 0.
    Returns uint8 info bits (B, K) (or (K,))."""
    llr = np.asarray(llr, np.float32 if PR.on("viterbi") else float)
    single = llr.ndim == 1
    llr = np.atleast_2d(llr)
    B, N = llr.shape
    T = N // 2
    a, b = llr[:, 0::2].T, llr[:, 1::2].T                      # (T, B)
    bm = np.stack([a + b, a - b, b - a, -a - b], axis=-1) * 0.5  # (T, B, 4) by output index 2A+B
    pm = np.full((B, 64), -1e9, llr.dtype)
    pm[:, 0] = 0.0
    dec = np.empty((T, B, 64), bool)
    for t in range(T):
        c0 = pm[:, _P0] + bm[t][:, _O0]
        c1 = pm[:, _P1] + bm[t][:, _O1]
        sel = c1 > c0
        dec[t] = sel
        pm = np.where(sel, c1, c0)
        pm -= pm.max(axis=1, keepdims=True)
    state = np.zeros(B, np.int64)
    bits = np.empty((B, T), np.uint8)
    idx = np.arange(B)
    for t in range(T - 1, -1, -1):
        bits[:, t] = state >> 5
        state = ((state & 31) << 1) | dec[t][idx, state]
    bits = bits[:, :K]
    return bits[0] if single else bits


def viterbi_reference(llr, K):
    """Plain readable soft Viterbi for one frame, llr (2*(K+6),); same conventions and tie-breaking as viterbi()."""
    T = len(llr) // 2
    NEG = -1e18
    pm = [NEG] * 64
    pm[0] = 0.0
    back = []
    for t in range(T):
        la, lb = llr[2 * t], llr[2 * t + 1]
        new, sel = [0.0] * 64, [0] * 64
        for ns in range(64):
            u = ns >> 5
            best, bsel = None, 0
            for d in (0, 1):
                ps = ((ns & 31) << 1) | d
                o = int(_OUTT[ps, u])
                m = pm[ps] + 0.5 * ((la if not o >> 1 else -la) + (lb if not o & 1 else -lb))
                if best is None or m > best:
                    best, bsel = m, d
            new[ns], sel[ns] = best, bsel
        mx = max(new)
        pm = [v - mx for v in new]
        back.append(sel)
    state, bits = 0, [0] * T
    for t in range(T - 1, -1, -1):
        bits[t] = state >> 5
        state = ((state & 31) << 1) | back[t][state]
    return np.array(bits[:K], np.uint8)


# ---------------------------------------------------------------- block level
def encode_block(info_bits, md):
    """info bits (K,) -> complex symbols (n_symbols,) for the mode: encode, puncture, interleave, Gray map."""
    md = mode(md)
    tx = puncture(conv_encode(info_bits), md["rate"])
    return qam_map(interleave(tx), md["bits_per_symbol"])


def decode_blocks(symbols, noise_var, K, md):
    """symbols (B, n) -> info bits (B, K). noise_var: scalar or array broadcastable to (B, n)."""
    md = mode(md)
    symbols = np.atleast_2d(symbols)
    n_tx = coded_bits(K, md["rate"])
    llr = soft_demap(symbols, noise_var, md["bits_per_symbol"])[:, :n_tx]
    full = depuncture(deinterleave(llr), md["rate"], 2 * (K + TAIL))
    return (viterbi if PR.VITERBI is None else PR.VITERBI)(full, K)


def decode_block(symbols, noise_var, K, md):
    """symbols (n,) -> info bits (K,) uint8."""
    return decode_blocks(np.asarray(symbols)[None], noise_var, K, md)[0]
