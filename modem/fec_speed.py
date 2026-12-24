# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""python3 -m modem.fec_speed : encode / decode speed per mode for 250-byte frames, single core."""
import time
import numpy as np
from modem.fec import MODES, encode_block, decode_block, decode_blocks

K = 2000


def timeit(f, n_min=3, t_min=1.0):
    n, t0 = 0, time.perf_counter()
    while n < n_min or time.perf_counter() - t0 < t_min:
        f(); n += 1
    return n / (time.perf_counter() - t0)


def main():
    rng = np.random.default_rng(1)
    bits = rng.integers(0, 2, K).astype(np.uint8)
    print(f"{'mode':12s} {'enc fr/s':>9s} {'dec fr/s':>9s} {'dec kbit/s':>10s} {'batch32 fr/s':>12s} {'batch kbit/s':>12s}")
    for md in MODES:
        sym = encode_block(bits, md)
        nv = 10 ** (-(md["id"] + 5) / 10)
        enc = timeit(lambda: encode_block(bits, md))
        dec = timeit(lambda: decode_block(sym, nv, K, md))
        batch = np.tile(sym, (32, 1))
        bat = timeit(lambda: decode_blocks(batch, nv, K, md), 1, 1.0) * 32
        print(f"{md['name']:12s} {enc:9.0f} {dec:9.1f} {dec * K / 1e3:10.1f} {bat:12.1f} {bat * K / 1e3:12.1f}")


if __name__ == "__main__":
    main()
