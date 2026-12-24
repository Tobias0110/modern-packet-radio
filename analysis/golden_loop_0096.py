# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0096: golden records of a few small loop transfers (published settings of the 0095 table: pi4_hat150, margin 12.5 ms, decode pi_v3b, scan 10 / 1024,
rx filter delay 0.031 ms). Run once with the old modem_server (baseline) and again with the BurstTransceiver layer; `compare` lists every differing field.

    MODEM_V3B=1 MODEM_DC=1 MODEM_NATIVE_DIR=LIBDIR python3 analysis/golden_loop_0096.py run OUTDIR
    python3 analysis/golden_loop_0096.py compare DIR_A DIR_B
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CASES = [dict(scenario="AWGN", esn0_db=30.0, policy="fixed", mode=9, rate=0, size=20000, seed=1),
         dict(scenario="ALPINE", esn0_db=20.0, policy="auto", size=10000, seed=2),
         dict(scenario="STRESS", esn0_db=25.0, policy="auto", size=10000, seed=3),
         dict(scenario="ALPINE", esn0_db=30.0, policy="auto", size=1000, seed=4)]
COMMON = dict(hw="pi4_hat150", ack_margin_ms=12.5, decode="pi_v3b", scan_ms=10.0, block=1024, chip=dict(rx_filter_delay_s=0.031e-3, tx_filter_delay_s=0.0))


def run(out, binary=None):
    from sim.iqloop.run import run_transfer
    os.makedirs(out, exist_ok=True)
    for i, c in enumerate(CASES):
        res = run_transfer(dict(COMMON, **c, binary=binary))
        res.pop("wall_s", None)
        json.dump(res, open(os.path.join(out, f"case{i}.json"), "w"), sort_keys=True, default=str)
        print(i, c["scenario"], res["ok"], round(res["seconds"], 3), res["goodput_kbps"], flush=True)


def flat(x, p=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from flat(v, f"{p}/{k}")
    elif isinstance(x, (list, tuple)):
        for i, v in enumerate(x):
            yield from flat(v, f"{p}[{i}]")
    else:
        yield p, x


def compare(a, b):
    n = bad = 0
    for i in range(len(CASES)):
        fa = dict(flat(json.load(open(os.path.join(a, f"case{i}.json")))))
        fb = dict(flat(json.load(open(os.path.join(b, f"case{i}.json")))))
        for k in sorted(set(fa) | set(fb)):
            n += 1
            if fa.get(k) != fb.get(k):
                bad += 1
                if bad <= 40:
                    print(f"case{i} {k}: {fa.get(k)!r} != {fb.get(k)!r}")
    print(f"{n} values, {bad} differ")
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run(sys.argv[2], sys.argv[sys.argv.index("--binary") + 1] if "--binary" in sys.argv else None)
    else:
        sys.exit(compare(sys.argv[2], sys.argv[3]))
