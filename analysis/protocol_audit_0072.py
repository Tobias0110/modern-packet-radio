# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 item 4c: airtime and goodput effect of removing bytes from the on-air protocol layers (findings only, nothing is changed).

    python3 -m analysis.protocol_audit_0072

Two kinds of saving, both computed by calling the project code (`tnc.airtime`, `tnc.hwprofile.PROTOCOL`, `sounder.frame_v1`, `modem.fec`):
  * header bytes (frame v1 header block): the header is ONE block coded at QPSK 1/2 at the base rate, K = 8 x bytes, 8 coded symbols per byte
    (+ the 6 tail bits and a pilot every 16 symbols), sent in every data burst AND in every header-only ACK burst. The block is not padded to a
    fixed size: `fec.n_symbols(K)` + pilots, so a byte removed from the header really shortens both bursts (this is the "frame v2" case; frame v1 is frozen).
  * payload-layer bytes (item headers, codeword offsets, session ids): bytes at the payload mode and rate; the same user bytes then need a shorter burst.
Columns: conservative = burst + 90 ms (the ACK shrinks too but the 90 ms is a fixed convention, so only the data burst counts),
protocol = burst + TA + ACK (the ACK burst shrinks with the header as well).
"""
import json
import sys
from dataclasses import replace

import numpy as np

from modem import fec
from sounder import frame_v1 as F
from tnc import airtime, hwprofile

CASES = (("64-QAM 5/6 28.3k 7936 B", 10, 0, 7936), ("64-QAM 5/6 28.3k 250 B", 10, 0, 250),
         ("16-QAM 3/4 28.3k 250 B", 6, 0, 250), ("QPSK 1/2 7.08k 250 B", 0, 2, 250))


def header_symbols(n_bytes):
    """Symbols of a header block of `n_bytes` bytes (QPSK 1/2, tail, pilots every 16 symbols as the 22-byte block)."""
    n = fec.n_symbols(8 * n_bytes, F.HEADER_MODE)
    return len(F.insert_pilots(np.zeros(n), 2))


def with_header(n_bytes):
    """Patch tnc.airtime to a header block of `n_bytes` bytes; returns the restore function."""
    old = (airtime.HDR_SYMS, airtime.HEADER_S, airtime.ACK_S)
    airtime.HDR_SYMS = header_symbols(n_bytes)
    airtime.HEADER_S = (F.PREAMBLE_LEN + airtime.HDR_SYMS) / F.BASE_RATE
    airtime.ACK_S = airtime.HEADER_S + airtime.RAMP_S
    airtime.burst_s.cache_clear()

    def restore():
        airtime.HDR_SYMS, airtime.HEADER_S, airtime.ACK_S = old
        airtime.burst_s.cache_clear()
    return restore


def goodput(user, mode, rate, n_air=None, header_bytes=22, ack_header_bytes=None):
    """(conservative, protocol, burst s) in kbit/s for `user` user bytes carried in a burst whose n_user is `n_air` (default = user), data header of
    `header_bytes`; the header-only ACK has `ack_header_bytes` (default = the same). Conservative = burst + 90 ms; protocol = burst + TA + ACK."""
    restore = with_header(header_bytes)
    try:
        b = airtime.burst_s(n_air if n_air is not None else user, mode, rate)
        cons = hwprofile.PROTOCOL.goodput_kbps(user, b)
        ack_s = airtime.ACK_S
        if ack_header_bytes is not None and ack_header_bytes != header_bytes:
            ack_s = (F.PREAMBLE_LEN + header_symbols(ack_header_bytes)) / F.BASE_RATE + airtime.RAMP_S
        prot_hw = replace(hwprofile.PROTOCOL, exchange_overhead_s=hwprofile.PROTOCOL.ta_s + ack_s)
        prot = prot_hw.goodput_kbps(user, b)
        return cons, prot, b
    finally:
        restore()


# (name, data header bytes, ACK header bytes): the header layouts discussed in docs/protocol-audit-0072.md (frame v2 ideas, frame v1 is frozen)
LAYOUTS = (("L0 frame v1 now", 22, 22), ("L1 no flags byte", 21, 21), ("L2 L1 + ack/length share one field", 19, 19),
           ("L3 L2 + source 7 characters", 18, 18), ("L4 type-dependent layout (data 18, ACK 17: no mode byte)", 18, 17),
           ("L5 L4 + 9 spare bits repacked (data 17, ACK 16)", 17, 16))


def main():
    out = {"header": [], "payload": []}
    print("## Header bytes removed from the frame v1 header (22 bytes), header block shrinks in data AND ACK bursts\n")
    print("| bytes removed | header symbols | header ms | case | cons. kbit/s | delta | prot. kbit/s | delta |\n|---|---|---|---|---|---|---|---|")
    for case, mode, rate, user in CASES:
        c0, p0, _ = goodput(user, mode, rate)
        for n in (0, 1, 2, 3, 4, 7):
            c, p, _ = goodput(user, mode, rate, header_bytes=22 - n)
            sy = header_symbols(22 - n)
            row = dict(removed=n, symbols=sy, ms=round(sy / F.BASE_RATE * 1e3, 3), case=case, cons=round(c, 3), d_cons=round(c - c0, 3),
                       prot=round(p, 3), d_prot=round(p - p0, 3))
            out["header"].append(row)
            print(f"| {n} | {sy} | {row['ms']} | {case} | {c:.2f} | {c - c0:+.2f} | {p:.2f} | {p - p0:+.2f} |")
    print("\n## Header layouts (data header bytes / ACK header bytes)\n")
    print("| layout | data / ACK bytes | case | cons. kbit/s | delta | prot. kbit/s | delta |\n|---|---|---|---|---|---|---|")
    for case, mode, rate, user in CASES:
        c0, p0, _ = goodput(user, mode, rate)
        for name, hd, ak in LAYOUTS[1:]:
            c, p, _ = goodput(user, mode, rate, header_bytes=hd, ack_header_bytes=ak)
            out["header"].append(dict(layout=name, case=case, cons=round(c, 3), d_cons=round(c - c0, 3), prot=round(p, 3), d_prot=round(p - p0, 3)))
            print(f"| {name} | {hd} / {ak} | {case} | {c:.2f} | {c - c0:+.2f} | {p:.2f} | {p - p0:+.2f} |")
    print("\n## Payload-layer bytes saved per burst (same user bytes, shorter burst; n_user = bytes in the burst incl. the saved ones)\n")
    print("| bytes saved | case | cons. kbit/s | delta | prot. kbit/s | delta |\n|---|---|---|---|---|---|")
    for case, mode, rate, user in CASES:
        c0, p0, _ = goodput(user, mode, rate, n_air=user)
        for s in (1, 2, 12, 16, 32):
            if s >= user // 4:
                continue
            cc, pp, _ = goodput(user, mode, rate, n_air=user - s)
            row = dict(saved=s, case=case, cons=round(cc, 3), d_cons=round(cc - c0, 3), prot=round(pp, 3), d_prot=round(pp - p0, 3))
            out["payload"].append(row)
            print(f"| {s} | {case} | {cc:.2f} | {cc - c0:+.3f} | {pp:.2f} | {pp - p0:+.3f} |")
    if "--json" in sys.argv:
        print(json.dumps(out))


if __name__ == "__main__":
    main()
