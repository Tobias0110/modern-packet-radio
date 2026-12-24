# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst-filling message size (task 0052 item 3; guide for application authors: docs/native-client-guide.md).

An application that streams data as native messages (or the ARDOP session layer cutting a stream into DATA items) keeps the modem at its
best goodput when every burst is FULL. The aggregator (`tnc.aggregator.Aggregator.build`) takes queued items in arrival order until the next
one would exceed the burst byte limit or the burst air-time limit, so a message size that does not divide the burst leaves the rest of
the burst empty (example: 3 messages of 2414 B, the largest a frame may have in automatic mode, fill 7248 + 6 + 48 = 7302 of 7936 B = 92 %).
`plan()` picks the message length instead:

    U      user bytes of a full burst: the largest n_user (2-byte offset field per codeword and 2-byte prefix per item included, see
           `tnc.pack.n_user_for`) with n_user <= max_burst_bytes and air time `airtime.burst_s(n_user, mode, rate)` <= max_burst_airtime_s
    I(n)   the longest item such that n items of that length fit both limits:  max I with pack.n_user_for([I] * n) <= U  (bisection;
           about (U - 2 * codewords) / n - 2)
    n      the smallest n with I(n) <= max_frame (fewer, longer messages are better: less per-message overhead)
    length the message length handed to the TNC: I(n) - overhead (task 0051 subtracted 2 bytes for the kind-3 SSID item; removed in task 0093)

With overhead = 0 and no SSIDs a 7936 B burst (16 codewords, 32 offset bytes) with max_frame 2414 gives n = 4 and 4 * (2 + L) = 7904,
L = 1974 B, burst 7936 B = 100 %.

The result holds for the mode and rate of the NEXT burst to that station and for the burst limits at the time of the query. Ask again
after a STATUS SETTING_CHANGED (mode or burst limits changed) and after the peer's mode or rate changed (QUERY_PEER, or the rate of
a received TX_RESULT). Messages already queued keep their size; the new size applies to the next ones.

No sockets here (the client method is `tnc.native_client.NativeClient.fill_plan`); needs numpy through `tnc.airtime` like the TNC itself.
"""
from functools import lru_cache

from . import airtime, pack

BASE_MODE, BASE_RATE = 0, 2          # QPSK 1/2 at 7.075 ksym/s: what a burst to a station without an estimate uses (tnc.aggregator.BASE)
MAX_ITEMS = 256


def _fits(n_items, item, max_bytes, max_air_s, mode, rate):
    try:
        n_user = pack.n_user_for([item] * n_items)
    except ValueError:
        return False
    return n_user <= max_bytes and airtime.burst_s(n_user, mode, rate) <= max_air_s


def full_burst_bytes(max_burst_bytes, max_burst_airtime_s, mode, rate):
    """U: the largest number of user bytes of a burst (offset fields and prefixes included) that fits both limits in `mode` / `rate`."""
    lo, hi = 0, int(max_burst_bytes)
    while lo < hi:                                       # air time is monotone in the user bytes
        mid = (lo + hi + 1) // 2
        if airtime.burst_s(mid, mode, rate) <= max_burst_airtime_s:
            lo = mid
        else:
            hi = mid - 1
    return lo


@lru_cache(maxsize=512)
def plan(max_frame, max_burst_bytes, max_burst_airtime_s, mode=BASE_MODE, rate=BASE_RATE, overhead=0):
    """-> (message_length, n_per_burst, burst_user_bytes). `message_length`: the application's payload bytes per message; the message
    handed to the TNC is `message_length + overhead` long (`overhead` = the application's own header in every message, not counted in
    `message_length`).
    An SSID costs no item bytes (task 0093: it is in the burst's address). `burst_user_bytes`: user bytes of the burst of n such messages (<= U, `full_burst_bytes`). Raises ValueError when not even one byte
    fits (limits too small for `overhead`)."""
    extra = overhead
    for n in range(1, MAX_ITEMS + 1):
        lo, hi = 0, int(max_burst_bytes)                 # longest item (message + extra) of which n fit
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if _fits(n, mid, max_burst_bytes, max_burst_airtime_s, mode, rate):
                lo = mid
            else:
                hi = mid - 1
        if lo <= max_frame:                              # item length = what the TNC checks against max_frame
            length = lo - extra
            if length < 1:
                break
            return length, n, pack.n_user_for([lo] * n)
    raise ValueError("burst limits too small for even one message with this overhead")
