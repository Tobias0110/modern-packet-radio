# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
(History script: its 90 ms / 53.25 ms columns are reproduced only by the code before commit 804963a; the constants it reads from `tnc.airtime` changed with the one exchange definition.)
Task 0051 item 3: is the data burst's header counted twice in the goodput tables? Recomputes the affected numbers under two conventions.

    python3 -m analysis.exchange_convention_0051 [--out DIR]

Finding (see report.md): the 90-92 ms of ADR 0016 / task 0011 are `overhead_proto_s` of `analysis/link_test.py` = (data burst + turn-around + ACK burst
+ turn-around + gap) minus the PAYLOAD symbol time: they contain the data burst's preamble + header (36.7 ms), its training, the ACK (36.7 ms) and
3 x 5 ms. The tables use `tnc.links.burst_airtime_s` (preamble + header + training + payload) + 90 ms, so preamble + header (+ training) are counted twice.

Conventions
  table     T = tnc.links.burst_airtime_s + 90 ms                  (docs/tnc-design.md section 3, competition-vara-fm.md, field day 2026-11-01)
  self      T = burst + TA_S + ACK_S = burst + 90 ms - HEADER_S    (tnc.airtime model of the emulator, `tnc.radio_ack`)
  measured  T = payload symbol time + 90 ms                        (what link_test measured: 88.4 ms + training = 90-92 ms; 90 ms taken. Differs from
                                                                    `self` by under 0.7 ms: the header as `links` counts it lacks its pilots, 1.8 ms, minus training)
All goodput = user bytes x 8 / T. Nothing is written to the tables or to `tnc/`.
"""
import argparse
import csv
import json
from pathlib import Path

from sounder import frame_v1 as F
from tnc import airtime, links, pack

OVH = airtime.EXCHANGE_OVERHEAD_S
SIZES = (256, 512, 1024, 2048, 4096, 7902, 7936)
MODES = (("QPSK 1/2", 0), ("16-QAM 3/4", 0), ("64-QAM 5/6", 0))
FIELD = {2048: 65.2, 4096: 87.2, 7936: 104.1}               # docs/field-results-20261101.md, items45_report.md
DOC = {"64-QAM 5/6": {256: 14.4, 512: 26.0, 1024: 43.4, 2048: 65.2, 4096: 87.2, 7936: 104.1},
       "16-QAM 3/4": {256: 13.4, 512: 22.9, 1024: 35.5, 2048: 49.0, 4096: 60.4, 7936: 68.1},
       "QPSK 1/2": {256: 10.0, 512: 14.4, 1024: 18.6, 2048: 21.8, 4096: 23.8, 7936: 25.0}}     # docs/competition-vara-fm.md
HDR_LINKS_S = (F.PREAMBLE_LEN + F.HEADER_SYMBOLS + 1) / F.BASE_RATE      # header time as links.burst_airtime_s counts it (no header pilots)
AX25_FRAME, AX25_WINDOW, T2_S = 272, 7, 0.1                              # docs/tnc-design.md section 13, burst_size_study.ax25_cycle


def kbps(n, t):
    return n * 8 / t / 1e3


def conventions(n, mode, rate):
    """Exchange time (s) of a burst of n user bytes under the three conventions."""
    b = links.burst_airtime_s(n, mode, rate)
    payload = b - HDR_LINKS_S - F.TRAIN_LEN / F.PAYLOAD_RATES[rate]      # payload symbol time (what link_test subtracts)
    return {"table": b + OVH, "self": b + OVH - airtime.HEADER_S,
            "measured": payload + OVH}


def ax25_window7(mode, rate):
    """Connected-mode client, N1 256, k 7: one data exchange of 7 frames (272 B), then the RR one-frame exchange after T2 (burst_size_study)."""
    n_data = pack.n_user_for([AX25_FRAME] * AX25_WINDOW)
    n_rr = pack.n_user_for([17])
    out = {}
    for name in ("table", "self", "measured"):
        t = conventions(n_data, mode, rate)[name] + T2_S + conventions(n_rr, mode, rate)[name]
        out[name] = kbps(AX25_WINDOW * 256, t)
    return out | {"n_user_data": n_data, "n_user_rr": n_rr}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "exchange_convention_0051")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    ms = 1e3
    res = {"constants_ms": {"exchange_overhead": ms * OVH, "header_airtime_with_pilots": ms * airtime.HEADER_S, "ack": ms * airtime.ACK_S,
                            "ta": ms * airtime.TA_S, "ack_timeout": ms * airtime.ACK_TIMEOUT_S, "ramp": ms * airtime.RAMP_S,
                            "header_as_in_links_burst_airtime": ms * HDR_LINKS_S,
                            "training_28k3": ms * F.TRAIN_LEN / F.PAYLOAD_RATES[0], "training_7k08": ms * F.TRAIN_LEN / F.PAYLOAD_RATES[2],
                            "overhead_without_double_count": ms * (OVH - airtime.HEADER_S),
                            "double_count_per_exchange": ms * airtime.HEADER_S,
                            "link_test_preamble": ms * F.PREAMBLE_LEN / F.BASE_RATE, "link_test_header_with_pilots": ms * airtime.HDR_SYMS / F.BASE_RATE,
                            "link_test_three_turns": 15.0}}
    rows = []
    for mode, rate in MODES:
        for n in SIZES:
            g = {k: kbps(n, t) for k, t in conventions(n, mode, rate).items()}
            rows.append({"mode": mode, "rate": "28.3k", "user_bytes": n, "table_kbps": g["table"], "self_kbps": g["self"], "measured_kbps": g["measured"],
                         "gain_self_pct": 100 * (g["self"] / g["table"] - 1), "doc_table_kbps": DOC[mode].get(n, "")})
    res["table"] = rows
    res["ax25_window7"] = {m: ax25_window7(m, 0) for m, _ in MODES if m != "QPSK 1/2"}
    res["field_day"] = {str(n): {"doc": v} | {k: kbps(n, t) for k, t in conventions(n, "64-QAM 5/6", 0).items()} for n, v in FIELD.items()}
    with open(a.out / "table.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (a.out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print("constants (ms):", {k: round(v, 2) for k, v in res["constants_ms"].items()})
    for r in rows:
        print(f"{r['mode']:11s} {r['user_bytes']:5d} B  table {r['table_kbps']:6.1f}  self {r['self_kbps']:6.1f}  measured {r['measured_kbps']:6.1f}  "
              f"(+{r['gain_self_pct']:.0f} %)  doc {r['doc_table_kbps']}")
    for m, v in res["ax25_window7"].items():
        print("AX.25 window 7", m, {k: round(x, 2) for k, x in v.items()})
    for n, v in res["field_day"].items():
        print("field day", n, {k: round(x, 1) for k, x in v.items()})


if __name__ == "__main__":
    main()
