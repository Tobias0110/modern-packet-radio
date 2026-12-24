# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""
interleaver.py : language-neutral definition of the codeword bit interleaver (proposal, ADR 0018).

For a codeword of n bits (n >= 2; n = number of bits after puncturing, before padding to whole symbols):
    state = (SEED + n) mod 2^32 ; if state == 0: state = 1
    discard 8 outputs of xorshift32
    p = [0, 1, ..., n-1]
    for i = n-1 down to 1:
        state = xorshift32(state);  j = state mod (i+1);  swap p[i], p[j]
    transmitted bit k = coded bit p[k]            (tx[k] = coded[p[k]]; the receiver inverts it)
xorshift32 (Marsaglia): x ^= x << 13; x ^= x >> 17; x ^= x << 5, all arithmetic modulo 2^32.
The modulo bias of j is below 2^-18 for n <= 8192 and is part of the definition.
Only integer operations: identical in Python, C and C++ (use uint32_t).
"""
M32 = 0xFFFFFFFF
SEED = 0x6D6F646D            # ASCII "modm"

def xorshift32(x):
    x ^= (x << 13) & M32
    x ^= x >> 17
    x ^= (x << 5) & M32
    return x & M32

def perm(n, seed=SEED):
    state = (seed + n) & M32
    if state == 0: state = 1
    for _ in range(8): state = xorshift32(state)
    p = list(range(n))
    for i in range(n - 1, 0, -1):
        state = xorshift32(state)
        j = state % (i + 1)
        p[i], p[j] = p[j], p[i]
    return p

if __name__ == "__main__":
    import hashlib, struct
    print("perm(16) =", perm(16))
    print("perm(2012)[:8] =", perm(2012)[:8])
    for n in (100, 1024, 4012, 8016):
        h = hashlib.sha256(b"".join(struct.pack(">H", v) for v in perm(n))).hexdigest()
        print(f"sha256(perm({n}) as uint16 big endian) = {h}")
