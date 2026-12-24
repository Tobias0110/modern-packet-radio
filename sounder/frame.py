# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Build sounder frame v0 symbols (definition in sounder.common) and parse headers."""
import struct

import numpy as np

from .coding import bytes_to_bits, bits_to_bytes, crc16_ccitt, crc32_bits, prbs9_period, prbs15
from .common import (CALLSIGN_LEN, HEADER, HEADER_BITS_PER_SYMBOL, PAYLOAD, PILOT, PREAMBLE,
                     PREAMBLE_SYMBOLS, FrameConfig, frame_layout)
from .qam import corner_amplitude, qam_map, qam_demap

_HEADER_FMT = f">{CALLSIGN_LEN}sIBH"


def header_bytes(cfg: FrameConfig, counter: int) -> bytes:
    call = cfg.callsign.upper().ljust(CALLSIGN_LEN).encode("ascii")
    body = struct.pack(_HEADER_FMT, call, counter & 0xFFFFFFFF, cfg.mode_id, cfg.payload_symbols)
    return body + struct.pack(">H", crc16_ccitt(body))


def parse_header(data: bytes) -> dict:
    """Decode header bytes; 'crc_ok' tells whether the CRC-16 matches."""
    body, (crc,) = data[:-2], struct.unpack(">H", data[-2:])
    call, counter, mode_id, length = struct.unpack(_HEADER_FMT, body)
    return {"callsign": call.decode("ascii", "replace").rstrip(), "counter": counter,
            "mode_id": mode_id, "payload_symbols": length, "crc_ok": crc == crc16_ccitt(body)}


def payload_bits(cfg: FrameConfig, counter: int) -> np.ndarray:
    bits = prbs15(counter * cfg.payload_prbs_bits, cfg.payload_prbs_bits)
    if cfg.crc32:
        bits = np.r_[bits, crc32_bits(bits)]
    return bits


def pilot_symbols(cfg: FrameConfig, n: int) -> np.ndarray:
    """BPSK on the diagonal at the payload constellation's corner amplitude."""
    signs = 1.0 - 2.0 * prbs9_period()[np.arange(n) % 511]
    return signs * corner_amplitude(cfg.bits_per_symbol) * np.exp(1j * np.pi / 4)


def frame_symbols(cfg: FrameConfig, counter: int) -> np.ndarray:
    layout = frame_layout(cfg)
    out = np.empty(layout.length, complex)
    out[layout.kind == PREAMBLE] = PREAMBLE_SYMBOLS
    out[layout.kind == HEADER] = qam_map(bytes_to_bits(header_bytes(cfg, counter)), HEADER_BITS_PER_SYMBOL)
    out[layout.kind == PAYLOAD] = qam_map(payload_bits(cfg, counter), cfg.bits_per_symbol)
    pil = layout.kind == PILOT
    out[pil] = pilot_symbols(cfg, pil.sum())
    return out


def decode_header(cfg: FrameConfig, symbols: np.ndarray) -> dict:
    """Hard-decide the header from frame-aligned, equalised symbols."""
    hdr = symbols[frame_layout(cfg).kind == HEADER]
    return parse_header(bits_to_bytes(qam_demap(hdr, HEADER_BITS_PER_SYMBOL)))
