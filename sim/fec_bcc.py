# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""
fec_bcc.py : K=7 convolutional code (133,171 octal) with puncturing, soft-decision Viterbi (vectorised over packets),
Gray QPSK / 16-QAM / 64-QAM mapping with exact max-log soft demapping, AWGN link.
Used to derive the coded mode ladder (frame v1). Conventions: LLR > 0 means bit 0.
"""
import numpy as np

G = (0o133, 0o171)
PUNCT = {  # pattern over the interleaved stream A1 B1 A2 B2 ...  (802.11a/n patterns)
    "1/2": np.array([1, 1]),
    "2/3": np.array([1, 1, 1, 0]),
    "3/4": np.array([1, 1, 1, 0, 0, 1]),
    "5/6": np.array([1, 1, 1, 0, 0, 1, 1, 0, 0, 1]),
}
RATE = {"1/2": 1/2, "2/3": 2/3, "3/4": 3/4, "5/6": 5/6}

def _parity(x):
    x = np.asarray(x)
    p = np.zeros_like(x)
    while np.any(x):
        p ^= (x & 1); x = x >> 1
    return p

# trellis tables: state s (6 bits, newest input bit at bit 5)
_S = np.arange(64)
NEXT = np.zeros((64, 2), int); OUT = np.zeros((64, 2), int)
for u in (0, 1):
    reg = (u << 6) | _S
    NEXT[:, u] = (u << 5) | (_S >> 1)
    OUT[:, u] = 2 * _parity(reg & G[0]) + _parity(reg & G[1])
_NS = np.arange(64)
_U = _NS >> 5
_P0 = ((_NS & 31) << 1) | 0
_P1 = ((_NS & 31) << 1) | 1
_O0 = OUT[_P0, _U]; _O1 = OUT[_P1, _U]

def encode(bits):
    """bits (B,K) -> coded (B,2*(K+6)) with 6 zero tail bits."""
    B, K = bits.shape
    b = np.concatenate([bits, np.zeros((B, 6), int)], axis=1)
    state = np.zeros(B, int)
    out = np.zeros((B, 2 * (K + 6)), int)
    for t in range(K + 6):
        u = b[:, t]
        o = OUT[state, u]
        out[:, 2 * t] = o >> 1; out[:, 2 * t + 1] = o & 1
        state = NEXT[state, u]
    return out

def puncture_mask(n, rate):
    pat = PUNCT[rate]
    return np.resize(pat, n).astype(bool)

def viterbi(llr, K):
    """llr (B, 2*(K+6)) soft values (>0 => bit 0), zero for punctured. Returns decoded info bits (B,K)."""
    B, N = llr.shape
    T = N // 2
    sA = llr[:, 0::2]; sB = llr[:, 1::2]
    NEG = -1e9
    pm = np.full((B, 64), NEG); pm[:, 0] = 0.0
    dec = np.zeros((T, B, 64), dtype=np.uint8)
    for t in range(T):
        a = sA[:, t]; b = sB[:, t]
        # branch metric for output idx k = 2a'+b' ; bit 0 -> +llr/2, bit 1 -> -llr/2
        bm = np.stack([(a + b), (a - b), (-a + b), (-a - b)], axis=1) * 0.5
        c0 = pm[:, _P0] + bm[:, _O0]
        c1 = pm[:, _P1] + bm[:, _O1]
        sel = c1 > c0
        pm = np.where(sel, c1, c0)
        dec[t] = sel
        pm -= pm.max(axis=1, keepdims=True)
    # traceback from state 0 (terminated)
    state = np.zeros(B, int)
    bits = np.zeros((B, T), int)
    idx = np.arange(B)
    for t in range(T - 1, -1, -1):
        bits[:, t] = state >> 5
        d = dec[t][idx, state].astype(int)
        state = ((state & 31) << 1) | d
    return bits[:, :K]

# ---------------- constellations (Gray, 802.11 style per axis) ----------------
def _axis(m):
    if m == 1:   # QPSK axis
        lv = np.array([-1.0, 1.0]); lab = np.array([[0], [1]])
    elif m == 2: # 16-QAM axis: 00->-3, 01->-1, 11->+1, 10->+3
        lv = np.array([-3.0, -1.0, 1.0, 3.0]); lab = np.array([[0, 0], [0, 1], [1, 1], [1, 0]])
    else:        # 64-QAM axis: 000..100 -> -7 ... +7
        lv = np.array([-7.0, -5.0, -3.0, -1.0, 1.0, 3.0, 5.0, 7.0])
        lab = np.array([[0,0,0],[0,0,1],[0,1,1],[0,1,0],[1,1,0],[1,1,1],[1,0,1],[1,0,0]])
    scale = 1.0 / np.sqrt(2.0 * np.mean(lv ** 2))
    return lv * scale, lab

MODS = {"QPSK": 1, "16QAM": 2, "64QAM": 3}   # bits per axis

def map_bits(bits, mod):
    """bits (B, n*2m) -> complex symbols (B, n); bits per symbol 2m, first m bits I axis, next m bits Q axis."""
    m = MODS[mod]; lv, lab = _axis(m)
    B, N = bits.shape
    n = N // (2 * m)
    bb = bits[:, : n * 2 * m].reshape(B, n, 2, m)
    # label -> index
    w = 2 ** np.arange(m - 1, -1, -1)
    key = {int((l * w).sum()): lv[i] for i, l in enumerate(lab)}
    table = np.zeros(2 ** m); 
    for k, v in key.items(): table[k] = v
    I = table[(bb[:, :, 0, :] * w).sum(-1)]
    Q = table[(bb[:, :, 1, :] * w).sum(-1)]
    return I + 1j * Q

def demap_llr(y, mod, esn0_lin):
    """exact max-log LLR per bit (>0 => bit 0). y (B,n) complex. Es=1, N0=1/esn0."""
    m = MODS[mod]; lv, lab = _axis(m)
    B, n = y.shape
    out = np.zeros((B, n, 2, m))
    for ax, comp in enumerate((y.real, y.imag)):
        d2 = (comp[..., None] - lv[None, None, :]) ** 2          # (B,n,L)
        for i in range(m):
            m1 = np.where(lab[:, i] == 1)[0]; m0 = np.where(lab[:, i] == 0)[0]
            out[:, :, ax, i] = (d2[..., m1].min(-1) - d2[..., m0].min(-1)) * esn0_lin
    return out.reshape(B, n * 2 * m)

PERM_SOURCE = "xorshift"       # "xorshift" (language-neutral definition, interleaver.py, ADR 0018; default) or "numpy" (original simulation)
def get_perm(n, _cache={}):
    import numpy as _np
    key = (n, PERM_SOURCE)
    if key not in _cache:
        if PERM_SOURCE == "numpy": _cache[key] = _np.random.default_rng(12345).permutation(n)
        else:
            import interleaver as _il
            _cache[key] = _np.array(_il.perm(n))
    return _cache[key]

def run_packets(rng, K, mod, rate, esn0_db, B, perm_cache={}):
    esn0 = 10 ** (esn0_db / 10)
    bits = rng.integers(0, 2, (B, K))
    coded = encode(bits)
    N = coded.shape[1]
    mask = puncture_mask(N, rate)
    tx_bits = coded[:, mask]
    n_tx = tx_bits.shape[1]
    perm = get_perm(n_tx)
    inter = tx_bits[:, perm]
    m2 = 2 * MODS[mod]
    pad = (-n_tx) % m2
    padded = np.concatenate([inter, rng.integers(0, 2, (B, pad))], axis=1)
    sym = map_bits(padded, mod)
    sig = np.sqrt(1.0 / (2 * esn0))
    y = sym + sig * (rng.standard_normal(sym.shape) + 1j * rng.standard_normal(sym.shape))
    llr = demap_llr(y, mod, esn0)[:, :n_tx]
    deint = np.zeros_like(llr); deint[:, perm] = llr
    full = np.zeros((B, N)); full[:, mask] = deint
    dec = viterbi(full, K)
    errs = (dec != bits).any(axis=1)
    ber = (dec != bits).mean()
    return errs, ber, sym.shape[1]

if __name__ == "__main__":
    import time
    rng = np.random.default_rng(1)
    # sanity: QPSK r1/2, 2000 bits, Eb/N0 = Es/N0 (1 info bit per symbol): expect PER ~ 10% near 2.5-3 dB
    for e in (1.0, 2.0, 3.0, 4.0):
        t = time.time(); er, ber, n = run_packets(rng, 2000, "QPSK", "1/2", e, 200)
        print(f"QPSK 1/2 Es/N0={e:.1f} dB: PER={er.mean():.3f} BER={ber:.2e} symbols={n}  ({time.time()-t:.1f}s for 200 packets)")
