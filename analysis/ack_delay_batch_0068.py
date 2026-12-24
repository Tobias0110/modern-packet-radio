# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0068 item 5: ACK delay needed by a batch-mode receiver, and the cost of fixed delays (extends analysis/ack_delay_cost_0047.py).

    python3 -m analysis.ack_delay_batch_0068 [--out DIR]

Model of task 0047 (`tnc.hwprofile.PROTOCOL.goodput_kbps`): goodput = user bytes x 8 / (burst + 90 ms + max(0, delay - TA/2)), PER 0, one burst
per exchange, conservative column. Delay = the time the receiver needs after the end of the burst before its ACK can start:
  * "prop": the answers page (`docs/cpp-port/answers-to-open-questions-20261115.md` section 4): decode time proportional to the user bytes,
    83.3 ms (NEON) / 151.1 ms (scalar) for 7936 B (board-spike A3), + ACK build 1.14 ms; only 64-QAM 5/6 at 28.3 ksym/s was measured;
  * "model": the per-component decode model of task 0069 (`analysis.decode_model_0069.decode_ready_s`, matched filter, training, equaliser,
    demap and Viterbi counted per mode and rate, calibrated to the same two board numbers), which also covers the other modes.
The proportional assumption is checked against the model and against the per-codeword board numbers (tail codeword 500 B: 2.1 / 6.9 ms).
"""
import argparse
import json
from pathlib import Path

from analysis import decode_model_0069 as D
from tnc import airtime, hwprofile

HW = hwprofile.PROTOCOL
MEAS = {"neon": 0.0833, "scalar": 0.1511}       # s, 7936 B 64-QAM 5/6 28.3k, batch, after the end of the burst (BS A3)
ACK_BUILD = 0.00114                             # s, as used on the answers page
TAIL = {"neon": 0.0021, "scalar": 0.0069}       # s, tail codeword 500 B (BS A3 / C1)
SIZES = (250, 1024, 2048, 4096, 7936)
FIXED = (0.022, 0.045, 0.090)
LADDER = [(m, 0) for m in range(11)] + [(10, 1), (10, 2), (0, 2)]


def kbps(n, mode, rate, delay):
    return HW.goodput_kbps(n, airtime.burst_s(n, mode, rate), min_ack_delay_s=delay)


def prop_delay(n, variant):
    return MEAS[variant] * n / 7936 + ACK_BUILD


def answers_table():
    rows = []
    for n in SIZES:
        g0 = kbps(n, 10, 0, 0.0)
        r = {"bytes": n, "streaming": g0}
        for v in ("neon", "scalar"):
            g = kbps(n, 10, 0, prop_delay(n, v))
            r[f"batch_{v}"], r[f"diff_{v}"], r[f"pct_{v}"] = g, g - g0, 100 * (g - g0) / g0
        g = kbps(n, 10, 0, 0.090)
        r["fixed90"], r["diff_fixed90"], r["pct_fixed90"] = g, g - g0, 100 * (g - g0) / g0
        rows.append(r)
    return rows


def check_assumption():
    """Proportional-to-bytes against the decode model at 64-QAM 5/6 28.3k, and per codeword against the tail-codeword board numbers."""
    rows = []
    for n in (250, 496, 1024, 2048, 4096, 7936):
        r = {"bytes": n}
        for v in ("neon", "scalar"):
            r[f"prop_{v}_ms"] = (prop_delay(n, v) - ACK_BUILD) * 1e3
            r[f"model_{v}_ms"] = D.decode_s(10, 0, n, v, "batch") * 1e3
        rows.append(r)
    per_cw = {v: dict(prop_500B_ms=MEAS[v] * 500 / 7936 * 1e3, tail_codeword_ms=TAIL[v] * 1e3) for v in MEAS}
    return rows, per_cw


def ladder_table():
    rows = []
    for mode, rate in LADDER:
        for n in (2048, 7936):
            n_eff = min(n, D.cap_size(mode, rate))
            g0 = kbps(n_eff, mode, rate, 0.0)
            r = {"mode": D.F.fec.mode(mode)["name"], "mode_id": mode, "rate_ksym": (28.3, 14.15, 7.08)[rate],
                 "bytes": n_eff, "burst_s": airtime.burst_s(n_eff, mode, rate), "streaming": g0}
            for v in ("neon", "scalar"):
                need = D.decode_ready_s(mode, rate, n_eff, v, "batch")
                g = kbps(n_eff, mode, rate, need)
                r[f"need_{v}_ms"], r[f"ideal_hold_{v}"], r[f"ideal_hold_{v}_diff"] = need * 1e3, g, g - g0
            for d in FIXED:
                g = kbps(n_eff, mode, rate, d)
                r[f"fixed{d * 1e3:g}"], r[f"fixed{d * 1e3:g}_diff"] = g, g - g0
                r[f"fixed{d * 1e3:g}_covers_neon"] = d >= r["need_neon_ms"] / 1e3
            rows.append(r)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("analysis/results/ack_delay_batch_0068"))
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    chk, per_cw = check_assumption()
    res = {"answers_table": answers_table(), "assumption": chk, "per_codeword": per_cw, "ladder": ladder_table(),
           "ta2_ms": HW.ta_s / 2 * 1e3}
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    for r in res["answers_table"]:
        print(f"{r['bytes']:5d} B  streaming {r['streaming']:.2f}  NEON {r['batch_neon']:.2f} ({r['diff_neon']:+.2f})  "
              f"scalar {r['batch_scalar']:.2f} ({r['diff_scalar']:+.2f})  fixed 90 {r['fixed90']:.2f} ({r['diff_fixed90']:+.2f})")
    print("per codeword:", per_cw)


if __name__ == "__main__":
    main()
