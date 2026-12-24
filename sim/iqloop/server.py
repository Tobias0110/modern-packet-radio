# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""The result type of the two-modem loop (task 0096 D): `Event` (one final result of the RX chain) and `STATUS_NAMES` (the DemodStatus order). The former
client of the process `modem_server` is gone; `sim/iqloop/layer.py::LayerServer` (the BurstTransceiver layer) produces the events."""
import os
from dataclasses import dataclass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# DemodStatus of cpp/src/rx/demodulator.h (the order of the enum; one value per cause since task 0089 A.3, checked by tests/test_iqloop_0086.py)
STATUS_NAMES = ("NO_HEADER", "HEADER_FAILED", "HEADER_ONLY", "PAYLOAD_TRUNCATED", "PAYLOAD_TOO_LONG", "PAYLOAD_BAD_FIELDS", "PAYLOAD_DECODED",
                "HEADER_EQ_NOT_TRAINABLE", "HEADER_POSITIONS_OUTSIDE", "PAYLOAD_EQ_NOT_TRAINABLE", "PAYLOAD_CLOCK_NOT_ESTIMABLE", "PAYLOAD_POSITIONS_OUTSIDE")


@dataclass
class Event:
    """One final result of the RX chain. Positions: core-rate stream indices (start, end) and the device samples consumed
    when the result was known (done_dev: the end of the block whose processing produced it)."""
    status: str
    header_ok: bool
    type: int
    mode: int
    rate: int
    sinr: int
    src_ssid: int           # header byte 19 (task 0093; the server protocol's former flags byte)
    n_codewords: int
    dest: int
    seq: int
    ack: int
    length: int
    source: str
    cw_bits: int
    start: int
    end: int
    done_dev: int
    done_core: int
    sinr_pay_db: float
    sinr_hdr_db: float
    sinr_pilot_db: float
    cfo_hz: float
    sfo_ppm: float
    n_erased: int
    user: bytes

    @property
    def cw_ok(self):
        return [bool(self.cw_bits >> i & 1) for i in range(self.n_codewords)]
