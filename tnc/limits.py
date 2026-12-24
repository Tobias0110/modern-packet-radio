# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst limits of the TNC: the two user settings of task 0044 item 2 (docs/tnc-design.md sections 2, 3 and 13).

* `max_burst_bytes`: user bytes of one burst, **2-byte offset fields of the codewords and 2-byte length prefixes of the frames included**
  (what `tnc.pack.n_user_for` counts). Range 16 .. 7936 = 16 codewords x 496 user bytes, the frame v1 maximum
  (`sounder.frame_v1.MAX_CODEWORDS` x (`MAX_CW_BYTES` - `CRC_BYTES`); checked by tests/test_tnc_limits.py).
* `max_burst_airtime_s`: air time of one burst, preamble and header included. Range 0.2 .. 10 s.
A burst is limited by whichever is reached first; a single frame always goes if it fits both limits (`Aggregator.max_frame`).

The defaults are ONE pair of constants, here. ACCEPTED by the owner 2026-10-31 (ADR 0026, planning update 37; study of task 0044 item 1,
analysis/results/burst_size_0044/report.md: 3 s + 7936 B is best or within 0.4 kbit/s of the best fixed policy in all four modes
and gains +31 kbit/s at 64-QAM 5/6 and +15 kbit/s at 16-QAM 3/4 against the former 2048 B + 0.5 s).

* `min_ack_delay_s`: minimum time from the END of a received data burst to the START of the ACK burst the station sends (the receiver holds
  its ACK until then, however fast it decoded). Range 0 .. 0.5 s, default 0 (no change, no goodput cost). Set it on BOTH stations of a link:
  the sender extends its ACK time-out by the same extra wait. Task 0047: a half-duplex HackRF sender only listens again some time after
  its burst, and a fast receiver (5-point clock grid, C receiver) would answer into that blind period (`HACKRF_MIN_ACK_DELAY_S`).

* Decode model fields (`decode_c0_s` ... `ack_ready_margin_s` of `tnc.hwprofile.HwProfile`): ranges below, `check_decode_model` validates them.

No modem imports here: the KISS server and the simple links use it without numpy.
"""
DEFAULT_MAX_BURST_BYTES = 7936
DEFAULT_MAX_BURST_AIRTIME_S = 3.0           # ADR 0026, accepted 2026-10-31

DEFAULT_MIN_ACK_DELAY_S = 0.0
# Partner = HackRF as data sender (half-duplex): its RX stream is back 49.5 ms (median; max 52.3 ms) after the end of its burst (bench run of
# task 0053 item 2, 2026-11-04; the 35 ms of task 0038 item 3 was too low: the ACK would fall into the blind time).
# 59.5 ms = median + 10 ms margin (the Lime's own ACK start is a further 12-50 ms after the decision, so the real margin is larger). Cost
# against the former 45 ms, 2 kB: -2.6 kbit/s at 64-QAM 5/6 (55.1 -> 52.5), -0.4 at QPSK 1/2 (20.6 -> 20.2); no delay: 63.4 (task 0054 item 8; older figures for 45 ms:
# analysis/results/ack_delay_0047/report.md).
HACKRF_MIN_ACK_DELAY_S = 0.0595

BYTES_RANGE = (16, 7936)
AIRTIME_RANGE_S = (0.2, 10.0)
ACK_DELAY_RANGE_S = (0.0, 0.5)
# Decode model of the peer and the ACK-ready rule (task 0071, policy A of task 0069, analysis/results/ack_ready_0069/report.md section 5).
DECODE_C0_RANGE_S = (0.0, 0.050)            # constant part of the decode-ready time (fitted 17.77 ms NEON, 17.39 ms scalar incl. the 4.04 ms chain, task 0076; 5.76 / 6.03 ms before)
DECODE_C1_RANGE_S = (0.0, 10e-6)            # per information bit (0.244 us NEON, 1.322 us scalar; 0.374 / 1.426 us before)
DECODE_C2_RANGE_S = (0.0, 100e-6)           # per symbol (21.07 / 24.05 / 29.37 us at 28.3 / 14.15 / 7.08 ksym/s; 4.30 / 7.10 / 12.69 us before)
# TX build model of the sender (task 0075): build_s = t0 + t1 x info bits + t2 x symbols
BUILD_T0_RANGE_S = (0.0, 0.050)             # constant part (1.52 ms fitted)
BUILD_T1_RANGE_S = (0.0, 10e-6)             # per information bit (0.085 us fitted)
BUILD_T2_RANGE_S = (0.0, 100e-6)            # per symbol (1.79 / 3.41 / 6.66 us at 28.3 / 14.15 / 7.08 ksym/s)
ACK_READY_K_RANGE = (0.0, 4.0)              # relative margin k of the sender's expectation (1.0 chosen)
ACK_READY_MARGIN_RANGE_S = (0.0, 0.050)     # absolute margin m (10 ms chosen; the Pi presets 12.5 ms since 2026-12-16: hwprofile.PI4_ACK_READY_MARGIN_S)
DEFAULT_ACK_READY_K = 1.0
DEFAULT_ACK_READY_MARGIN_S = 0.010

MIN_ACCEPT_FRAME = 330                      # a frame of this size (AX.25 with paclen 256 and 8 digipeaters) is never refused for air time alone

CW_USER = 496                               # user bytes per codeword at most (frame v1: 500 - CRC-32)
OFFSET_BYTES = 2                            # per codeword, tnc.pack
PREFIX_BYTES = 2                            # per frame, tnc.pack


def check_bytes(v):
    """Validated max_burst_bytes (int) or ValueError."""
    if isinstance(v, bool) or int(v) != v or not BYTES_RANGE[0] <= v <= BYTES_RANGE[1]:
        raise ValueError(f"max_burst_bytes must be an integer in {BYTES_RANGE[0]}..{BYTES_RANGE[1]}, got {v!r}")
    return int(v)


def check_airtime(v):
    """Validated max_burst_airtime_s (float) or ValueError."""
    if isinstance(v, bool) or not AIRTIME_RANGE_S[0] <= float(v) <= AIRTIME_RANGE_S[1]:
        raise ValueError(f"max_burst_airtime_s must be in {AIRTIME_RANGE_S[0]}..{AIRTIME_RANGE_S[1]} s, got {v!r}")
    return float(v)


def check_ack_delay(v):
    """Validated min_ack_delay_s (float) or ValueError."""
    if isinstance(v, bool) or not ACK_DELAY_RANGE_S[0] <= float(v) <= ACK_DELAY_RANGE_S[1]:
        raise ValueError(f"min_ack_delay_s must be in {ACK_DELAY_RANGE_S[0]}..{ACK_DELAY_RANGE_S[1]} s, got {v!r}")
    return float(v)


def n_user_single(frame_len):
    """User bytes of a burst that carries one frame (same fixed point as tnc.pack.n_user_for([frame_len]), without modem imports)."""
    body = frame_len + PREFIX_BYTES
    n = body
    while True:
        nxt = body + OFFSET_BYTES * max(1, -(-n // CW_USER))
        if nxt == n:
            return n
        n = nxt


def frame_limit_bytes(max_burst_bytes):
    """Largest single frame (bytes of the KISS payload without the command byte) whose burst fits `max_burst_bytes` (0 if none)."""
    lo, hi = 0, int(max_burst_bytes)
    while lo < hi:                                          # n_user_single is monotone in the frame length
        mid = (lo + hi + 1) // 2
        if n_user_single(mid) <= max_burst_bytes:
            lo = mid
        else:
            hi = mid - 1
    return lo


ABSOLUTE_MAX_FRAME = frame_limit_bytes(BYTES_RANGE[1])      # 7902: one frame in a full 16-codeword burst


def _in(v, rng, name):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not rng[0] <= v <= rng[1]:
        raise ValueError(f"{name} must be in {rng[0]}..{rng[1]}, got {v!r}")
    return float(v)


def check_decode_model(c0, c1, c2, k, m):
    """Validated (c0 s, c1 s/bit, (c2 x 3 s/symbol), k, m s) or ValueError. Ranges: c0 0-50 ms, c1 0-10 us, c2 0-100 us, k 0-4, m 0-50 ms."""
    c2 = tuple(c2)
    if len(c2) != 3:
        raise ValueError("c2 needs three values (28.3 / 14.15 / 7.08 ksym/s)")
    return (_in(c0, DECODE_C0_RANGE_S, "decode_c0_s"), _in(c1, DECODE_C1_RANGE_S, "decode_c1_s_per_bit"),
            tuple(_in(v, DECODE_C2_RANGE_S, "decode_c2_s_per_symbol") for v in c2), _in(k, ACK_READY_K_RANGE, "ack_ready_k"),
            _in(m, ACK_READY_MARGIN_RANGE_S, "ack_ready_margin_s"))
