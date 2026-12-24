# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
(History script: its 90 ms / 53.25 ms columns are reproduced only by the code before commit 804963a; the constants it reads from `tnc.airtime` changed with the one exchange definition.)
Task 0052 item 7: two-column goodput tables (conservative = burst + 90 ms, protocol = burst + 53.25 ms) for every table that is derived
from the 90 ms convention. Documents only: nothing in `tnc/` or the tables of the study is changed; every number of the two-column
documents comes from this script.

    python3 -m analysis.two_column_0052 [--out DIR]

Conventions (definition of `docs/tnc-design.md` section 3)
  conservative  T = tnc.links.burst_airtime_s + 90 ms                (today's tables; the headline under the goodput rule)
  protocol      T = burst + TA_S + ACK_S = burst + 53.25 ms          (tnc.airtime, the emulator's own exchange)
  measured      wall-clock exchange time of the closed-loop field day: not measured yet, column left empty in the documents
AX.25 cycles as in `analysis/burst_size_study.ax25_cycle` (clean channel, loss 0, T2 0.1 s, the client's RR as its own one-frame burst with its
own exchange). Unaggregated (w7): seven single-frame bursts without radio ACK, each followed by half a turn-around, then T2, then the RR exchange;
the half turn-around is the same real quantity in both columns. Modulo 128 (w127): one burst of the policy (7936 B, no air-time cap) + exchange.
"""
import argparse
import csv
import json
from pathlib import Path

from analysis import burst_size_study as B
from analysis import exchange_convention_0051 as E
from tnc import airtime

CONV = {"conservative": airtime.EXCHANGE_OVERHEAD_S, "protocol": airtime.EXCHANGE_OVERHEAD_S - airtime.HEADER_S}
MODES = (("QPSK 1/2", "QPSK 1/2", 0), ("16-QAM 3/4", "16-QAM 3/4", 0), ("64-QAM 5/6", "64-QAM 5/6", 0))   # (label, mode, rate index 0 = 28.3k)
SIZES = (256, 512, 1024, 2048, 4096, 7936)
T2 = 0.1
HALF_TA = max(0.005, airtime.EXCHANGE_OVERHEAD_S - airtime.HEADER_S - airtime.ACK_S) / 2     # no-ACK burst: channel free after half a turn-around


def kbps(n, t):
    return n * 8 / t / 1e3


def size_table():
    rows = []
    for name, mode, rate in MODES:
        for n in SIZES:
            b = E.links.burst_airtime_s(n, mode, rate)
            rows.append({"mode": name, "user_bytes": n, "burst_s": b,
                         **{f"{c}_kbps": kbps(n, b + o) for c, o in CONV.items()}, "measured_kbps": None})
    return rows


def ax25(mode, rate):
    out = {}
    rr_n = B.nu([17])
    f1 = B.nu([B.FRAME])
    for c, o in CONV.items():
        rr = B.air(rr_n, mode, rate) + o
        n7 = B.nu([B.FRAME] * 7)
        agg = 7 * 256 * 8 / (B.air(n7, mode, rate) + o + T2 + rr) / 1e3
        single = 7 * 256 * 8 / (7 * (B.air(f1, mode, rate) + HALF_TA) + T2 + rr) / 1e3
        lens = B.frames_for_policy(mode, rate, B.MAX_BYTES, 99.0)
        n127 = B.nu(lens)
        w127 = len(lens) * 256 * 8 / (B.air(n127, mode, rate) + o + T2 + rr) / 1e3
        out[c] = {"w7_unaggregated": single, "w7_aggregated": agg, "w127_aggregated": w127, "w127_frames": len(lens)}
    return out


def adr26_clean():
    """Clean-AWGN line of the ADR 0026 evidence (64-QAM 5/6, frames of 272 B aggregated up to the cap, goodput of the frame bytes)."""
    res = {}
    mode, rate = "64-QAM 5/6", 0
    for cap in (2048, 7936):
        lens = B.frames_for_policy(mode, rate, cap, 99.0)
        n = B.nu(lens)
        res[str(cap)] = {"frames": len(lens), "user_bytes": n,
                         **{c: sum(lens) * 8 / (B.air(n, mode, rate) + o) / 1e3 for c, o in CONV.items()}}
    return res


def turnaround(mode="64-QAM 5/6", rate=0, extra=(0.4, 0.2, 0.1)):
    """Goodput when the exchange costs `x` seconds of wall-clock overhead instead of the model's: T = burst + x
    (x = 0.4 s is the bench host's physical turn-around, docs/test-plan.md: 280-405 ms)."""
    rows = []
    for n in SIZES:
        b = E.links.burst_airtime_s(n, mode, rate)
        rows.append({"user_bytes": n, "burst_s": b, "conservative": kbps(n, b + CONV["conservative"]),
                     "protocol": kbps(n, b + CONV["protocol"]), **{f"overhead_{int(x * 1000)}ms": kbps(n, b + x) for x in extra},
                     "protocol_min_ack_delay_45ms": kbps(n, b + CONV["protocol"] + airtime.ack_delay_extra_s(0.045)),
                     "conservative_min_ack_delay_45ms": kbps(n, b + CONV["conservative"] + airtime.ack_delay_extra_s(0.045))})
    return rows


def ping(mode="64-QAM 5/6", rate=0):
    """docs/native-interface.md goodput warning: one probe exchange (header-only burst + header-only ACK) before a long burst.
    Conservative: the probe costs one 90 ms exchange (the 104.1 -> 90.7 and 65.2 -> 48.0 of the document). Protocol: a header-only burst has no
    payload, so its exchange is HEADER_S + TA_S + ACK_S = 90 ms by construction of TA_S: the probe is not cheaper in the protocol column, only the burst it precedes is."""
    out = {}
    probe = {"conservative": CONV["conservative"], "protocol": airtime.HEADER_S + airtime.TA_S + airtime.ACK_S}
    for n in (2048, 7936):
        b = E.links.burst_airtime_s(n, mode, rate)
        out[str(n)] = {c: {"without": kbps(n, b + o), "with_probe": kbps(n, b + o + probe[c]), "probe_s": probe[c]} for c, o in CONV.items()}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "two_column_0052")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    res = {"overheads_ms": {k: v * 1e3 for k, v in CONV.items()}, "half_ta_ms": HALF_TA * 1e3,
           "burst_airtime_s_header_inconsistency_ms": {"links_without_header_pilots": E.HDR_LINKS_S * 1e3, "airtime_with_pilots": airtime.HEADER_S * 1e3},
           "sizes": size_table(), "ax25": {m: ax25(mode, rate) for m, mode, rate in MODES[1:]},
           "adr26_clean_awgn_64qam56": adr26_clean(), "turnaround_64qam56": turnaround(), "turnaround_16qam34": turnaround(mode="16-QAM 3/4"),
           "probe": ping()}
    (a.out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    with open(a.out / "table.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res["sizes"][0]))
        w.writeheader()
        w.writerows(res["sizes"])
    for r in res["sizes"]:
        print(f"{r['mode']:11s} {r['user_bytes']:5d} B  conservative {r['conservative_kbps']:6.1f}  protocol {r['protocol_kbps']:6.1f}")
    for m, v in res["ax25"].items():
        print("AX.25", m, {c: {k: round(x, 1) for k, x in d.items()} for c, d in v.items()})
    print("ADR 0026 clean", {k: {c: round(x, 1) for c, x in v.items()} for k, v in res["adr26_clean_awgn_64qam56"].items()})
    for name in ("turnaround_64qam56", "turnaround_16qam34"):
        for r in res[name]:
            print(name, {k: round(x, 2) for k, x in r.items()})
    print("probe", json.dumps(res["probe"], default=float))


if __name__ == "__main__":
    main()
