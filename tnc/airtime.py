# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Air time of frame v1 bursts and the timing constants of one radio exchange (task 0040; same model as sim/tnc_aggregate.py).

Burst = preamble + header at the base rate (7.075 ksym/s) + training + payload at the payload rate, codewords of at most 496 user bytes
plus CRC-32, pilots every 16 symbols, and the two RRC tails: 8 symbols at the base rate (before the payload) and 8 symbols at the payload rate
after the last symbol (`tail_s`; equal to the C++ burst to the sample, task 0088 A.2). Header-only ACK burst: header + 16 / 7075 s = 39.01 ms.
One exchange (task 0088 A.1, the only definition; owner 2026-12-07): exact burst + TA_S + ACK_S (+ the ACK-slot extra and the start delay of the
profile). TA_S (14.20 ms, all turn-arounds of the exchange) is the value of ADR 0016; EXCHANGE_OVERHEAD_S = TA_S + ACK_S (53.2 ms) is derived.
The former 90 ms was the protocol time WITHOUT THE PAYLOAD SYMBOLS (it holds the data burst's own preamble and header); added to a burst time it
counted the header twice (36.75 ms per exchange, analysis/results/exchange_accounting_0087). It is never added to a burst.
"""
from functools import lru_cache

import numpy as np

from sounder import frame_v1 as F

# The constants below are the `protocol` preset of tnc.hwprofile (aliases; a test checks they agree). Code that must follow another radio chain
# takes a `hw` profile argument instead of reading them.
TAIL_SYMBOLS = 8                     # half the RRC span (16 symbols) after each segment: base-rate tail and payload-rate tail
CW_USER = F.MAX_CW_BYTES - F.CRC_BYTES      # 496 user bytes per codeword at most
HDR_SYMS = len(F.insert_pilots(np.zeros(F.HEADER_SYMBOLS), 2))      # 196 with pilots
HEADER_S = (F.PREAMBLE_LEN + HDR_SYMS) / F.BASE_RATE


def tail_s(rate):
    """The two tails of a data burst at payload rate index `rate`: 8 / 7075 + 8 / payload rate (s)."""
    return TAIL_SYMBOLS / F.BASE_RATE + TAIL_SYMBOLS / F.PAYLOAD_RATES[rate]


ACK_TAIL_S = 2 * TAIL_SYMBOLS / F.BASE_RATE                         # header-only burst: both tails at the base rate (2.2615 ms)
RAMP_S = ACK_TAIL_S                  # former name (2.3 ms rounded until task 0088): the tail of a HEADER-ONLY burst; data bursts use tail_s(rate)
ACK_S = HEADER_S + ACK_TAIL_S                                       # header-only burst, 39.011 ms (the C++ ACK to the sample)
TA_S = 0.014201766784452292          # all turn-arounds of one exchange (ADR 0016; the value of the former 90 ms - header - ACK, kept unchanged)
EXCHANGE_OVERHEAD_S = TA_S + ACK_S   # per exchange on top of the exact burst: turn-arounds + ACK (53.2 ms); never the former 90 ms
ACK_MARGIN_S = 0.005                 # the sender waits TA + ACK air time + this after the END of its burst before it calls the ACK lost
ACK_TIMEOUT_S = TA_S + ACK_S + ACK_MARGIN_S


def ack_delay_extra_s(min_ack_delay_s, hw=None):
    """Extra exchange time of a minimum ACK delay (end of the data burst -> start of the ACK). Assumption: half of the exchange's turn-around
    time TA_S (the data-to-ACK one of the two) is already inside the exchange overhead, so only the part above TA_S / 2 is added."""
    return max(0.0, float(min_ack_delay_s) - (TA_S if hw is None else hw.ta_s) / 2)         # hw: tnc.hwprofile.HwProfile (default: the protocol constants)


@lru_cache(maxsize=None)
def burst_s(n_user, mode, rate):
    """Air time of a data burst with n_user user bytes in ladder mode id `mode` at symbol-rate index `rate`."""
    md = F.fec.mode(mode)
    n_data = F.payload_layout(F.payload_length(n_user), md)["n_data"]
    n_pay = len(F.pilot_mask(n_data))
    return HEADER_S + (F.TRAIN_LEN + n_pay) / F.PAYLOAD_RATES[rate] + tail_s(rate)


def codeword_user_sizes(n_user):
    return [s - F.CRC_BYTES for s in F.codeword_sizes(F.payload_length(n_user))]
