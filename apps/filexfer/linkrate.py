# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Link rate of the modem for a (mode, rate) pair as reported by SETHARDWARE QUERY_RX, with a standard-library fallback.

mode = ladder index in modem.fec.MODES order (QPSK 1/2 ... 64-QAM 5/6), rate = symbol-rate index 0/1/2 = 28.3 / 14.15 / 7.075 ksym/s.
The numbers come from the repo's own frame v1 timing (tnc.links.burst_airtime_s = tnc.airtime.burst_s, which needs numpy); if that cannot be imported
the built-in table of the three QPSK 1/2 / 16-QAM 3/4 / 64-QAM 5/6 corner modes (docs/frame-v1.md timing table) is used.
"""
SYMBOL_RATES = (28300.0, 14150.0, 7075.0)
EXCHANGE_OVERHEAD_S = 0.014201766784452292 + 0.03901060070671378    # TA + ACK per exchange on top of the exact burst (task 0088; = tnc.airtime alias)
PILOT_FACTOR = 16.0 / 17.0           # one pilot symbol in 16 (default spacing)
# bits per symbol x code rate for the corner modes; used only without numpy
_FALLBACK = {0: 1.0, 5: 3.0, 10: 5.0}


def _mode_name(mode):
    try:
        from modem import fec
        return fec.MODES[int(mode)]["name"]
    except Exception:
        return None


def phy_rate_bps(mode, rate):
    """Raw information bit rate of the payload at (mode, rate), pilots included, no burst overhead; None if unknown."""
    try:
        if not isinstance(rate, int) or rate not in (0, 1, 2) or not isinstance(mode, int):
            return None
        from modem import fec
        md = fec.MODES[mode]
        r = md["rate"]
        if isinstance(r, str):
            a, b = r.split("/")
            r = int(a) / int(b)
        return float(md["bits_per_symbol"]) * float(r) * SYMBOL_RATES[rate] * PILOT_FACTOR
    except Exception:
        b = _FALLBACK.get(mode) if isinstance(mode, int) else None
        return None if b is None or not isinstance(rate, int) or rate not in (0, 1, 2) else b * SYMBOL_RATES[rate] * PILOT_FACTOR


def frame_airtime_s(frame_bytes, mode, rate):
    """Exchange time of one single-frame burst: the exact burst + TA + ACK (task 0088 A.1, the one definition); None if unknown."""
    try:
        from tnc import links
        name = _mode_name(mode)
        if name is None or rate not in (0, 1, 2):
            return None
        return links.burst_airtime_s(frame_bytes + 2, name, rate) + EXCHANGE_OVERHEAD_S
    except Exception:
        p = phy_rate_bps(mode, rate)
        if p is None:
            return None
        return (frame_bytes + 2) * 8 / p + 0.074 + EXCHANGE_OVERHEAD_S


def block_goodput_bps(mode, rate, block, frame_bytes):
    """Goodput of unaggregated single-frame transfer: block payload bits per frame time (frame_bytes = AX.25 frame length)."""
    t = frame_airtime_s(frame_bytes, mode, rate)
    return None if not t else block * 8 / t
