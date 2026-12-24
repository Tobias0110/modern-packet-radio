# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0067 item 2: rate adapters for the I/O rates 144 / 192 / 250 kS/s against the core rate 226.4 kS/s.

Uses the generalised model `analysis/rate_adapter_0063.py` (`Rates(fs_io, fc_hz)`, `--io-rate`); its full runs are in
`analysis/results/rate_adapter_0067/io144`, `io250` (designs below) and `io144_fcrule`, `io250_fcrule` (cut-off by the 0063 rule,
middle of 20 kHz ... min(io, core)/2), 192 k in `analysis/results/rate_adapter_0063`. This script adds:
  * a grid taps x cut-off per rate and direction against the task 0063 requirements with >= 10 dB margin,
  * the cost on the H3, SCALED from the board measurements of task 0063 (no board run in task 0067): a polyphase FIR costs
    taps-per-phase multiply-adds per output sample, so cost = measured x (taps / 16) x (output rate / measured output rate),
  * the effect on A1, B and D1, and writes report.md + summary.json.
Run: python3 -m analysis.rate_adapter_0067 [--out DIR]
"""
import argparse
import json
import os

from analysis import rate_adapter_0063 as R

OUT = "analysis/results/rate_adapter_0067"
RATES = (144_000, 150_000, 192_000, 200_000, 250_000)      # 150 / 200: the HAT's rates (task 0068 item 2)
TAPS = (12, 16, 20)
FCS = (46e3, 52e3, 58e3, 66.6e3)
# requirements of task 0063 item 3b (radio-interface-requirements.md) and the >= 10 dB margin asked for in task 0067
REQ = dict(ripple_pp_db=0.05, stop_rx_db=91.0, stop_tx_db=86.0, evm_db=53.0)
MARGIN_DB = 10.0
RIPPLE_MARGIN = 0.05 * 10 ** (-MARGIN_DB / 20)       # error power ~ ripple^2: 10 dB margin = ripple / 3.16 = 0.0158 dB p-p
# board measurements (cpp-spike, task 0061 / 0063; board-spike-20261108.md table at line 166 and C5): 16 taps per phase
RX_MS_SCALAR, RX_MS_NEON = 39.4, 32.6                  # RX 192 -> 226.4, ms per s, output 226.4 kS/s
TX_MS_SCALAR = 35.8                                    # TX 226.4 -> 192, ms per s of output (192 kS/s)
TX_ACK_MS = 1.40                                       # TX adapter on the ACK (8832 core samples), D1 known parts
A1_RX_ADAPTER = 0.033                                  # share of the resampler inside A1 = 0.426 (board-spike line 211)
D1_KNOWN_MS, D1_LIMIT_MS, D1_L9999_MS = 6.55, 14.0, 0.73
DELAY_192_MS = 0.08                                    # adapter group delays RX + TX in D1 (192 k, 16 taps)
CHOSEN = {144_000: (16, 52e3), 150_000: (16, 52e3), 192_000: (16, 58e3), 200_000: (16, 52e3), 250_000: (16, 58e3)}   # one design for both directions per rate


def passes(direction, m, evm, margin=MARGIN_DB):
    stop_req = (REQ["stop_rx_db"] if direction == "rx" else REQ["stop_tx_db"]) + margin
    rip_req = RIPPLE_MARGIN if margin else REQ["ripple_pp_db"]
    return m["ripple_pp_db"] <= rip_req and m["stop_worst_db"] >= stop_req and evm >= REQ["evm_db"] + margin


def grid(fs_io, x):
    rows = []
    for d in ("rx", "tx"):
        for T in TAPS:
            for fc in FCS:
                rt = R.Rates(fs_io, fc)
                m = R.metrics(d, T, rt=rt)
                e = R.direct_evm(x, d, T, rt=rt)["inband_17k"]
                rows.append(dict(direction=d, taps=T, fc_hz=fc, ripple_pp_db=m["ripple_pp_db"], stop_worst_db=m["stop_worst_db"],
                                 stop_from_209k_db=m["stop_from_209k_db"], evm_db=e, pass_req=passes(d, m, e, 0),
                                 pass_margin=passes(d, m, e)))
    return rows


def minimum(rows, d):
    ok = [r for r in rows if r["direction"] == d and r["pass_margin"]]
    if not ok:
        return None
    t = min(r["taps"] for r in ok)
    return dict(taps=t, fc_hz=[r["fc_hz"] for r in ok if r["taps"] == t])


def cost(fs_io, taps):
    """Scaled H3 cost (ms per s and fraction of a core) of the RX and TX adapter, and the D1 parts."""
    rt = R.Rates(fs_io)
    k_rx = taps / 16.0                                   # RX output is always 226.4 kS/s
    k_tx = taps / 16.0 * fs_io / 192_000.0               # TX output is the I/O rate
    rx_s, rx_n, tx_s = RX_MS_SCALAR * k_rx, RX_MS_NEON * k_rx, TX_MS_SCALAR * k_tx
    delay_ms = (R.delay_s("rx", taps, rt) + R.delay_s("tx", taps, rt)) * 1e3
    tx_ack = TX_ACK_MS * k_tx
    d1 = D1_KNOWN_MS - TX_ACK_MS - DELAY_192_MS + tx_ack + delay_ms + D1_L9999_MS
    coef = dict(rx=rt.l_rx * taps, tx=rt.m_rx * taps)    # polyphase coefficient table (floats): L x taps per direction
    return dict(rx_ms_scalar=rx_s, rx_ms_neon=rx_n, tx_ms_scalar=tx_s, rx_core=rx_n / 1e3, tx_core=tx_s / 1e3,
                a1=0.426 - A1_RX_ADAPTER + rx_n / 1e3, tx_ack_ms=tx_ack, delay_rx_tx_ms=delay_ms, d1_9999_ms=d1,
                d1_left_ms=D1_LIMIT_MS - d1, coef_floats=coef, coef_kb=dict((k, v * 4 / 1024) for k, v in coef.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    x, _ = R.test_burst(250)
    res = {"requirements": REQ, "margin_db": MARGIN_DB, "ripple_with_margin_db": RIPPLE_MARGIN, "rates": {}}
    for fs in RATES:
        g = grid(fs, x)
        rt = R.Rates(fs)
        full = json.load(open("analysis/results/rate_adapter_0063/results.json" if fs == 192_000 else
                              os.path.join(OUT, f"io{fs // 1000}", "results.json")))
        T, fc = CHOSEN[fs]
        res["rates"][str(fs)] = dict(l_m_rx=[rt.l_rx, rt.m_rx], l_m_tx=[rt.m_rx, rt.l_rx], fs_up=rt.fs_up, fc_rule_hz=rt.fc_hz,
                                     min_rx=minimum(g, "rx"), min_tx=minimum(g, "tx"), chosen=dict(taps=T, fc_hz=fc),
                                     chosen_metrics=full["metrics"], chosen_evm=full["direct_evm"], receiver=full["receiver"],
                                     paired_mc=full["paired_mc_esn0_38"], tx_added=full["tx_spectrum"]["added"],
                                     cost=cost(fs, T), grid=g)
    json.dump(res, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    print(json.dumps({k: {kk: v[kk] for kk in ("min_rx", "min_tx", "chosen", "cost")} for k, v in res["rates"].items()}, indent=1))


if __name__ == "__main__":
    main()
