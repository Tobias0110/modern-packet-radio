# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Decode time of the IQ loop (task 0086 item D.2): the time the receiver needs AFTER the stream holds what the decode reads (the C++ chain of
the layer reports that stream position; scan wait, look-ahead, hand-over margin and block granularity are in it). Nothing here is measured on
the PC: the numbers are the Pi's.

  'pi'   demodulate() = the Pi NEON fit of task 0079 (analysis/results/decode_model_pi_0079/results.json: c0 4.608 ms, c1 per info bit, c2 per symbol and
         rate; the counts of tnc.hwprofile._work), plus the parts of the Pi CHAIN_S (analysis/results/pi_profile_0080) that the loop does not produce
         itself: the I/O wake-up lateness p99.99 0.311 ms and the I2S FIFO / DMA round trip (53 frames at 192 kS/s) 0.276 ms. The ACK build and TX
         adapter after the decode: 0.80 ms (a1_bench on the Pi, same table). A header-only burst (ACK, probe) is decoded in c0 (the fit has no
         header-only rows: an assumption, listed in the table header).
         Not added (the loop has them): the hand-over (burst end + RX_PAD + 2048 samples, block granularity), the I2S periods, the adapter delays.
         Not modelled: the copy and the queue of the decode worker (the server decodes on its RX path, a1_bench's --fast mode).
  'pi_v3b' as 'pi' with the decode fit of the receiver with V3b ON (task 0091 H.4: analysis/results/pi_checks_0091/results.json `fit.v3b_on`, c0 4.054 ms,
         c2 +17 .. +24 % against 'pi'); the I/O and ACK-build parts are those of 'pi'.
  'zero' every term 0 (what the stream alone gives).
"""
import json
import os
from dataclasses import dataclass

from tnc import hwprofile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
PI_FIT = os.path.join(REPO, "analysis", "results", "decode_model_pi_0079", "results.json")
PI_CHECKS = os.path.join(REPO, "analysis", "results", "pi_checks_0091", "results.json")
PI_CHAIN = os.path.join(REPO, "analysis", "results", "pi_profile_0080", "results.json")


@dataclass(frozen=True)
class DecodeTime:
    name: str
    c0_s: float
    c1_s_per_bit: float
    c2_s_per_symbol: tuple
    io_s: float             # I/O lateness + FIFO / DMA (each received burst)
    ack_build_s: float      # ACK build + TX adapter after the decode (the receiver of a data burst)

    def decode_s(self, mode, rate, n_user, has_payload=True):
        """demodulate() + the I/O terms for a burst of n_user user bytes in (mode, rate); header-only: c0 + I/O."""
        if not has_payload:
            return self.c0_s + self.io_s
        w = hwprofile._work(int(mode), int(n_user))
        return self.c0_s + self.c1_s_per_bit * w[0] + self.c2_s_per_symbol[int(rate)] * w[1] + self.io_s


def _chain_part(parts, prefix):
    for p in parts:
        if p["term"].startswith(prefix):
            return float(p["s"])
    raise KeyError(prefix)


NAMES = ("pi", "pi_v3b", "zero")


def load(name):
    if name == "zero":
        return DecodeTime("zero", 0.0, 0.0, (0.0, 0.0, 0.0), 0.0, 0.0)
    if name not in NAMES:
        raise ValueError(f"decode time {name!r}: one of {', '.join(NAMES)}")
    fit = json.load(open(PI_FIT))["fit"]["neon"] if name == "pi" else json.load(open(PI_CHECKS))["fit"]["v3b_on"]
    parts = json.load(open(PI_CHAIN))["chain"]["parts"]
    io = _chain_part(parts, "I/O wake-up lateness") + _chain_part(parts, "I2S FIFO / DMA")
    return DecodeTime(name, float(fit["c0_fit"]), float(fit["c1"]), tuple(float(v) for v in fit["c2"]), io, _chain_part(parts, "ACK build + TX adapter"))
