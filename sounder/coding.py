# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Bit sequences and checksums: PRBS-15 / PRBS-9, CRC-16/CCITT-FALSE, CRC-32. Bits are uint8 arrays, MSB first."""
import zlib
from functools import lru_cache

import numpy as np


def _lfsr(order, tap, n):
    """Fibonacci LFSR x^order + x^tap + 1, seed all ones; returns n output bits."""
    state = (1 << order) - 1
    out = np.empty(n, np.uint8)
    for i in range(n):
        b = ((state >> (order - 1)) ^ (state >> (tap - 1))) & 1
        out[i] = b
        state = ((state << 1) | b) & ((1 << order) - 1)
    return out


@lru_cache(maxsize=None)
def prbs15_period():
    """One period (32767 bits) of PRBS-15, x^15 + x^14 + 1 (ITU-T O.150)."""
    p = _lfsr(15, 14, (1 << 15) - 1)
    p.setflags(write=False)
    return p


@lru_cache(maxsize=None)
def prbs9_period():
    """One period (511 bits) of PRBS-9, x^9 + x^5 + 1."""
    p = _lfsr(9, 5, (1 << 9) - 1)
    p.setflags(write=False)
    return p


def prbs15(offset, n):
    """n bits of the periodic PRBS-15 sequence starting at bit offset."""
    period = prbs15_period()
    idx = (offset + np.arange(n)) % len(period)
    return period[idx]


def bytes_to_bits(data: bytes) -> np.ndarray:
    return np.unpackbits(np.frombuffer(data, np.uint8))


def bits_to_bytes(bits) -> bytes:
    return np.packbits(np.asarray(bits, np.uint8)).tobytes()


def crc16_ccitt(data: bytes) -> int:
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final xor."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


def crc32_bits(bits) -> np.ndarray:
    """CRC-32 (zlib) of the bits packed MSB first (zero padded to whole bytes), returned as 32 bits."""
    crc = zlib.crc32(bits_to_bytes(bits))
    return bytes_to_bits(crc.to_bytes(4, "big"))
