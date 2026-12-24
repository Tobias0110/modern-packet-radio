# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Goodput cost of the minimum ACK delay (task 0047): end-to-end goodput with and without `min_ack_delay_s`.

    python3 -m analysis.ack_delay_cost_0047 [--out DIR]

Convention of the burst-size study (task 0044): goodput = user bytes x 8 / (exact burst air time + TA + ACK; task 0088 one definition), PER 0, one burst per exchange
(user bytes = burst bytes incl. offsets and prefixes, so about 1-2 % above the frame-byte goodput). Exchange = exact burst + ta_s + ack_s (53.2 ms, no longer burst + 90 ms: that counted the header twice) +
`airtime.ack_delay_extra_s(delay)` = max(0, delay - TA_S / 2). Check: one emulator run of a file transfer (tnc.radiolink, lossless)
with and without the delay against the same formula.
"""
import argparse
import json
from pathlib import Path

from tnc import airtime, ax25, hwprofile, limits, radiolink

SIZES = (250, 1024, 2048, 4096, 7936)
MODES = (("64-QAM 5/6 @28.3k", 10, 0), ("16-QAM 3/4 @28.3k", 6, 0), ("QPSK 1/2 @28.3k", 0, 0), ("QPSK 1/2 @7.08k", 0, 2))
DELAYS_S = (0.035, limits.HACKRF_MIN_ACK_DELAY_S, 0.0606)


HW = hwprofile.PROTOCOL            # --hw-profile (task 0053): exchange overhead and ACK-delay extra come from the profile


def goodput_kbps(n, mode, rate, delay_s):
    return n * 8 / HW.exchange_time_s(airtime.burst_s(n, mode, rate), delay_s) / 1e3


def table():
    rows = []
    for name, mode, rate in MODES:
        for n in SIZES:
            g0 = goodput_kbps(n, mode, rate, 0.0)
            r = {"mode": name, "bytes": n, "burst_s": airtime.burst_s(n, mode, rate), "kbps_no_delay": g0}
            for d in DELAYS_S:
                g = goodput_kbps(n, mode, rate, d)
                r[f"kbps_{d * 1e3:g}ms"], r[f"diff_{d * 1e3:g}ms"], r[f"pct_{d * 1e3:g}ms"] = g, g - g0, 100 * (g - g0) / g0
            rows.append(r)
    return rows


def emulator(delay_s, n_frames=280, mode=10):
    """File transfer of n_frames AX.25 frames of 272 B at a fixed mode over the lossless emulated link; frame-byte goodput, kbit/s."""
    t = [0.0]
    a, b = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=mode, rate=0, clock=lambda: t[0], lossless=True, min_ack_delay_s=delay_s, hw=HW)
    for i in range(n_frames):
        a.send(ax25.i_frame("OE3BBB-1", "OE3AAA-1", i % 8, 0, bytes([i % 251]) * 256), "OE3BBB")     # hop = b's full call (task 0093 A: same bursts as before)
    t[0] = 100.0
    b.poll()
    res = a.results
    span = res[-1].t_end - res[0].t_start
    nb = sum(len(f) for f in (x[0] for x in a.sent))
    return {"delay_ms": delay_s * 1e3, "exchanges": len(res), "span_s": span, "frame_bytes": nb, "kbps": nb * 8 / span / 1e3,
            "delivered": sum(r.delivered for r in res)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "ack_delay_0047")
    p.add_argument("--hw-profile", default="protocol", metavar="NAME|FILE", help="tnc.hwprofile preset or JSON file (default protocol = published numbers)")
    a = p.parse_args(argv)
    global HW
    HW = hwprofile.load(a.hw_profile)
    a.out.mkdir(parents=True, exist_ok=True)
    rows = table()
    em0, em1 = emulator(0.0), emulator(limits.HACKRF_MIN_ACK_DELAY_S)
    per_ex = (em1["span_s"] - em0["span_s"]) / em0["exchanges"]
    em = {"no_delay": em0, "delay_45ms": em1, "added_per_exchange_ms": per_ex * 1e3,
          "formula_ms": airtime.ack_delay_extra_s(limits.HACKRF_MIN_ACK_DELAY_S) * 1e3, "same_exchange_count": em0["exchanges"] == em1["exchanges"]}
    (a.out / "results.json").write_text(json.dumps({"ta_s": airtime.TA_S, "overhead_s": airtime.EXCHANGE_OVERHEAD_S,
                                                    "extra_ms": {f"{d * 1e3:g}": airtime.ack_delay_extra_s(d) * 1e3 for d in DELAYS_S},
                                                    "table": rows, "emulator": em}, indent=1))
    print(f"TA_S {airtime.TA_S * 1e3:.2f} ms; extra per exchange: " + ", ".join(f"{d * 1e3:g} ms -> {airtime.ack_delay_extra_s(d) * 1e3:.1f} ms" for d in DELAYS_S))
    hd = {d: f"{d * 1e3:g}" for d in DELAYS_S}
    print("mode | bytes | no delay | " + " | ".join(f"{h} ms (diff, %)" for h in hd.values()))
    for r in rows:
        print(f"{r['mode']} | {r['bytes']} | {r['kbps_no_delay']:.2f} | " + " | ".join(f"{r['kbps_' + h + 'ms']:.2f} ({r['diff_' + h + 'ms']:+.2f}, {r['pct_' + h + 'ms']:+.1f}%)" for h in hd.values()))
    print("emulator:", json.dumps(em))


if __name__ == "__main__":
    main()
