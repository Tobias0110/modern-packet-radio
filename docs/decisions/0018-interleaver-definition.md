# 0018 Language-neutral interleaver definition for frame v1
Status: accepted, implemented 2026-10-17 (task 0012)

## Context
The interleaver of `modem/fec.py` was `np.random.default_rng(12345).permutation(n)`: it depends on NumPy's generator and shuffle algorithm and cannot be reproduced in C++ (ADR 0017). An air interface needs a definition that is independent of a library.

## Decision
Codeword bit interleaver of n bits (n = bits after puncturing, before padding to whole symbols, n >= 2): seed state = (0x6D6F646D + n) mod 2^32 (1 if zero), discard 8 outputs of xorshift32 (x ^= x<<13; x ^= x>>17; x ^= x<<5, modulo 2^32), then Fisher-Yates from i = n-1 down to 1 with j = state mod (i+1) after one more xorshift32 step, swapping p[i] and p[j]; transmitted bit k = coded bit p[k]. Only integer operations (uint32_t). Reference: `sim/interleaver.py`; test vectors (first 16 entries and SHA-256 of the permutation as big-endian uint16) in `sim/interleaver_vectors.json`, for example perm(16) = [0, 8, 11, 5, 4, 7, 15, 3, 2, 1, 12, 13, 6, 14, 10, 9].
The modulo bias is below 2^-18 for n <= 8192 and is part of the definition.

## Verification (`sim/interleaver_check.py`, 1500 packets per case, 250-byte codewords; PER with the old NumPy permutation / the new one)
AWGN QPSK 1/2 at 3.04 dB 0.109 / 0.114; at 4.02 dB 0.007 / 0.005; 16-QAM 3/4 at 11.9 dB 0.151 / 0.111 (re-run with 4500 packets: 0.116 +- 0.005 / 0.125 +- 0.005, about 0.04 dB apart), at 12.94 dB 0.009 / 0.009; 64-QAM 5/6 at 18.75 dB 0.092 / 0.103; at 19.52 dB 0.020 / 0.014; Rayleigh QPSK 1/2 at 10.4 dB, 13.4 Hz 0.088 / 0.090; Rayleigh 16-QAM 3/4 at 20.9 dB, 5 Hz 0.103 / 0.098. No measurable difference; the thresholds of ADR 0014 stand.

## Consequences
`modem.fec.interleaver` is replaced (task 0012), tests use the vectors, `docs/frame-v1.md` and ADR 0014 are updated. Recordings and sweeps made with the old permutation stay valid as history but cannot be decoded with the new receiver code; the next sweeps use the new interleaver. A real interleaver of this kind needs the permutation tables only at initialisation (O(n), n up to about 8000).
