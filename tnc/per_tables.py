# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Measured packet-error-rate curves for the frame-level emulator (task 0040 item 3; replaces the logistic curve of tnc.links.EmulatedLink).

Payload: `analysis/results/real_threshold_20261028/results.json` (real receiver, 250-byte bursts = one codeword, 100 bursts per point,
33 cells = 11 modes x 3 symbol rates; its x axis is the SNR in 34 kHz, converted here to the Es/N0 of the payload symbols
with `esn0_payload`; until 2026-10-31 it was read as Es/N0 directly, which made the payload 0.8 / 3.8 / 6.8 dB too good at
28.3 / 14.15 / 7.08 ksym/s). A logistic PER = 1 / (1 + exp(k (EsN0 - c))) is fitted per cell
(least squares on the measured points, residual at most 0.09), because 100 bursts per point give 0 below 1-3 % and a table would
cut the tail off. `payload_per(..., exact=True)` interpolates the monotone table instead (no tail beyond the last point).
Header and ACK burst (header only, QPSK at the base rate): docs/frame-v1.md, header decode rate against Es/N0 of the header
(0 dB 5 %, 0.5 dB 16 %, 1 dB 35 %, 2 dB 74 %, 3 dB 94 %, 4 dB 99.4 %, 5 dB 99.8 %), log-linear beyond. Es/N0 of the header = SNR in
34 kHz + 10 log10(34 / 7.075) = SNR34 + 6.8 dB.

Assumptions: the curves are for static AWGN (fading is handled by the emulator link varying Es/N0 in time), for one 250-byte codeword
(a 496-byte codeword needs a little more, about 0.2-0.3 dB, not modelled), and the burst PER of the measurement (which includes
header losses; they are negligible at the thresholds) is used as the codeword PER.
"""
import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np

from modem import fec, olla

REPO = Path(__file__).resolve().parent.parent
TABLE = REPO / "analysis/results/real_threshold_20261028/results.json"
RATE_NAMES = ("28.3k", "14.15k", "7.08k")
HEADER_POINTS = ((0.0, 0.05), (0.5, 0.16), (1.0, 0.35), (2.0, 0.74), (3.0, 0.94), (4.0, 0.994), (5.0, 0.998))   # (Es/N0 dB, decode rate)
HEADER_OFFSET_DB = 10 * math.log10(olla.REF_BW / olla.RATES[2])


@lru_cache(maxsize=None)
def _cells():
    with open(TABLE) as fh:
        d = json.load(fh)
    return {(t["mode"], t["rate"]): t for t in d["thresholds"]}


@lru_cache(maxsize=None)
def _fit(name, rate):
    from scipy.optimize import least_squares
    t = _cells()[(name, rate)]
    off = _esn0_shift_db(name, rate)
    s, p = np.asarray(t["snr_db"], float) + off, np.asarray(t["per"], float)
    r = least_squares(lambda x: 1 / (1 + np.exp(np.clip(x[1] * (s - x[0]), -50, 50))) - p, [t["real_db"] + off - 0.7, 2.5],
                      bounds=([-20.0, 0.3], [40.0, 20.0]))
    return float(r.x[0]), float(r.x[1])


def table_offset_db(mode, rate):
    """x of the measured table (SNR in 34 kHz as the real_threshold run defined it) minus the olla snr34 of the same signal: its
    'abstraction' column is the design threshold minus 10 log10(34 kHz / Rs) plus this (0.35-1.07 dB). Found by task 0044 item 1."""
    n, r = _names(mode, rate)
    c = _cells()[(n, r)]
    return c["abstraction_db"] - (olla.DESIGN_DB[n] - 10 * math.log10(olla.REF_BW / olla.RATES[RATE_NAMES.index(r)]))


def _esn0_shift_db(name, rate_name):
    """Es/N0 of the payload = table x + this (table x -> olla snr34 -> Es/N0)."""
    return esn0_payload(0.0, olla.RATES[RATE_NAMES.index(rate_name)]) - table_offset_db(name, rate_name)


def _names(mode, rate):
    n = mode if isinstance(mode, str) else fec.MODES[mode]["name"]
    return n, RATE_NAMES[rate] if isinstance(rate, int) else rate


def fit_params(mode, rate):
    """(centre dB, slope per dB) of the fitted logistic of one cell (mode: ladder index or name; rate: index 0-2 or '28.3k')."""
    return _fit(*_names(mode, rate))


def payload_per(mode, rate, esn0_db, exact=False):
    """Codeword error probability at the given Es/N0 (dB) of the payload symbols."""
    n, r = _names(mode, rate)
    if exact:
        t = _cells()[(n, r)]
        s, p = np.asarray(t["snr_db"]) + _esn0_shift_db(n, r), np.minimum.accumulate(np.asarray(t["per"]))
        return float(np.interp(esn0_db, s, p))
    c, k = _fit(n, r)
    return float(1.0 / (1.0 + math.exp(max(-50.0, min(50.0, k * (esn0_db - c))))))


def header_per(esn0_header_db):
    """Probability that a header (or a header-only ACK burst) is not decoded at the given Es/N0 of the header."""
    xs = [x for x, _ in HEADER_POINTS]
    ys = [math.log10(1.0 - p) for _, p in HEADER_POINTS]
    e = esn0_header_db
    if e <= xs[0]:
        return min(1.0, 10 ** ys[0] + 0.05 * (xs[0] - e))
    if e >= xs[-1]:
        slope = (ys[-1] - ys[-2]) / (xs[-1] - xs[-2])
        return max(1e-6, 10 ** (ys[-1] + slope * (e - xs[-1])))
    return 10 ** float(np.interp(e, xs, ys))


def esn0_payload(snr34_db, symbol_rate):
    return snr34_db + 10 * math.log10(olla.REF_BW / symbol_rate)


def esn0_header(snr34_db):
    return snr34_db + HEADER_OFFSET_DB
