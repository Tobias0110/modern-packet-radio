# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Sounder frame v0: every parameter shared by the transmitter (sounder.tx) and the analysis (task 0002).

Frame (symbol level, all symbols at unit average energy except pilots):

    preamble (64 sym, Frank 8x8) | data section with pilots

Data section = header (QPSK, 68 data symbols) followed by payload (N data symbols, default 400).
A pilot is inserted before data-section data symbol 0, (P-1), 2(P-1), ..., i.e. at data-section
positions 0, P, 2P, ...; one closing pilot follows the last data symbol. Pilots are BPSK at the payload
constellation's corner amplitude (sign sequence from PRBS-9, identical in every frame).

Header (17 bytes, MSB first, never scrambled, ADR 0008):
    callsign  8 bytes ASCII, upper case, space padded
    counter   uint32 big endian, frame counter
    mode id   uint8  (see FrameConfig.mode_id)
    length    uint16 payload data symbols
    CRC-16    CRC-16/CCITT-FALSE over the 15 bytes above

Payload: PRBS-15 (x^15 + x^14 + 1, seed all ones) bits, frame n starts at bit offset
(n * payload_prbs_bits) mod 32767, Gray mapped. In packet mode the last 32 payload bits are the CRC-32
(zlib / IEEE 802.3) of the preceding payload bits packed MSB first.
"""
from dataclasses import dataclass, asdict

import numpy as np

# rates and pulse shaping
SYMBOL_RATES = (28_300.0, 14_150.0, 7_080.0)  # default first, then fallbacks
SYMBOL_RATE = SYMBOL_RATES[0]
RRC_ALPHA = 0.2
RRC_SPAN = 16  # symbols
SPS = 8  # samples per symbol at the device

# frame
PREAMBLE_LEN = 64
PILOT_SPACINGS = (8, 16, 32, 72)
PILOT_SPACING = 16
PAYLOAD_SYMBOLS = 400
CALLSIGN = "OE3TEC"
CALLSIGN_LEN = 8
HEADER_BYTES = CALLSIGN_LEN + 4 + 1 + 2 + 2
HEADER_BITS_PER_SYMBOL = 2
HEADER_SYMBOLS = HEADER_BYTES * 8 // HEADER_BITS_PER_SYMBOL
CRC32_BITS = 32

MODULATIONS = {"qpsk": 2, "16qam": 4, "64qam": 6}  # bits per symbol
# peak-to-mean with PRBS payload at alpha 0.2 (CMX7364 datasheet, CLAUDE.md)
PAPR_DB = {"qpsk": 5.2, "16qam": 6.8, "64qam": 7.3}

# symbol kinds in FrameLayout.kind
PREAMBLE, PILOT, HEADER, PAYLOAD = 0, 1, 2, 3

# radio defaults
CENTER_FREQ = 144.925e6
RMS_DBFS = -12.0
DATA_SEGMENT_2M = (144.491e6, 144.975e6)  # Austrian 2 m band plan, data segment
MAX_OCCUPIED_BW = 40e3


def frank_preamble(n=PREAMBLE_LEN):
    """Frank polyphase code of length n = M^2: constant amplitude, aperiodic sidelobes -27.8 dB for n = 64."""
    m = int(round(np.sqrt(n)))
    assert m * m == n
    k = np.arange(n)
    return np.exp(2j * np.pi * (k // m) * (k % m) / m)


PREAMBLE_SYMBOLS = frank_preamble()


@dataclass(frozen=True)
class FrameConfig:
    modulation: str = "qpsk"
    pilot_spacing: int = PILOT_SPACING
    payload_symbols: int = PAYLOAD_SYMBOLS
    symbol_rate: float = SYMBOL_RATE
    crc32: bool = False
    callsign: str = CALLSIGN

    def __post_init__(self):
        if self.modulation not in MODULATIONS:
            raise ValueError(f"modulation must be one of {list(MODULATIONS)}")
        if self.pilot_spacing not in PILOT_SPACINGS:
            raise ValueError(f"pilot spacing must be one of {PILOT_SPACINGS}")
        if self.symbol_rate not in SYMBOL_RATES:
            raise ValueError(f"symbol rate must be one of {SYMBOL_RATES}")
        if not 1 <= self.payload_symbols < 1 << 16:
            raise ValueError("payload_symbols out of range")
        if self.crc32 and self.payload_bits <= CRC32_BITS:
            raise ValueError("payload too short for CRC-32")
        if len(self.callsign) > CALLSIGN_LEN or not self.callsign.isascii():
            raise ValueError(f"callsign must be ASCII, at most {CALLSIGN_LEN} characters")

    @property
    def bits_per_symbol(self):
        return MODULATIONS[self.modulation]

    @property
    def payload_bits(self):
        return self.payload_symbols * self.bits_per_symbol

    @property
    def payload_prbs_bits(self):
        return self.payload_bits - (CRC32_BITS if self.crc32 else 0)

    @property
    def mode_id(self):
        """bits 0-1 modulation, 2-3 pilot spacing index, 4-5 symbol rate index, 6 CRC-32 present, 7 reserved."""
        return (list(MODULATIONS).index(self.modulation)
                | PILOT_SPACINGS.index(self.pilot_spacing) << 2
                | SYMBOL_RATES.index(self.symbol_rate) << 4
                | int(self.crc32) << 6)

    @classmethod
    def from_mode_id(cls, mode_id, payload_symbols=PAYLOAD_SYMBOLS, callsign=CALLSIGN):
        return cls(modulation=list(MODULATIONS)[mode_id & 3],
                   pilot_spacing=PILOT_SPACINGS[mode_id >> 2 & 3],
                   symbol_rate=SYMBOL_RATES[mode_id >> 4 & 3],
                   crc32=bool(mode_id >> 6 & 1),
                   payload_symbols=payload_symbols, callsign=callsign)

    def as_dict(self):
        return asdict(self) | {"mode_id": self.mode_id}


@dataclass(frozen=True)
class FrameLayout:
    kind: np.ndarray  # PREAMBLE / PILOT / HEADER / PAYLOAD per frame symbol

    @property
    def length(self):
        return len(self.kind)

    def positions(self, kind):
        return np.flatnonzero(self.kind == kind)


def frame_layout(cfg: FrameConfig) -> FrameLayout:
    p = cfg.pilot_spacing
    data = np.r_[np.full(HEADER_SYMBOLS, HEADER), np.full(cfg.payload_symbols, PAYLOAD)]
    blocks = [np.r_[PILOT, data[i:i + p - 1]] for i in range(0, len(data), p - 1)]
    kind = np.concatenate([np.full(PREAMBLE_LEN, PREAMBLE), *blocks, [PILOT]])
    return FrameLayout(kind.astype(np.int8))


def frame_duration(cfg: FrameConfig) -> float:
    return frame_layout(cfg).length / cfg.symbol_rate
