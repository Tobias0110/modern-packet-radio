# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""AWGN packet error check of modem.fec with the xorshift interleaver of ADR 0018 (task 0012 part 1).

    python3 -m modem.interleaver_check [--packets 4000] [--out analysis/results/interleaver_check_modem]

250-byte codewords (K = 2000 info bits), AWGN, ideal receiver (modem.fec.encode_block / decode_blocks) at the PER 10 %
point of sim/fec_K2000_thresholds.json and at +-0.3 dB for QPSK 1/2, 16-QAM 3/4 and 64-QAM 5/6. The result is compared with
the earlier simulation results of ADR 0018 (sim/interleaver_check.py: numpy permutation / xorshift permutation) and
written to results.json (PER, binomial standard error, threshold re-estimated by log-linear interpolation).
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np

from modem import fec

REPO = Path(__file__).resolve().parent.parent
K = 2000
MODES = ("QPSK 1/2", "16-QAM 3/4", "64-QAM 5/6")
# ADR 0018 table, PER at the thresholds of fec_K2000_thresholds.json (QPSK 3.04 dB, 16-QAM 11.9, 64-QAM 18.75), 1500 packets:
# numpy permutation / xorshift permutation (16-QAM re-run with 4500 packets: 0.116 / 0.125)
EARLIER = {"QPSK 1/2": {"numpy": 0.109, "xorshift": 0.114}, "16-QAM 3/4": {"numpy": 0.116, "xorshift": 0.125},
           "64-QAM 5/6": {"numpy": 0.092, "xorshift": 0.103}}


def per(md, esn0_db, n_pk, batch=250, seed=11):
    """Packet error rate of K = 2000 bit codewords at Es/N0 esn0_db (dB), n_pk packets."""
    md = fec.mode(md)
    rng = np.random.default_rng(seed)
    nv = 10 ** (-esn0_db / 10)
    errs = 0
    for _ in range(max(1, n_pk // batch)):
        b = rng.integers(0, 2, (batch, K)).astype(np.uint8)
        s = np.array([fec.encode_block(x, md) for x in b])
        y = s + np.sqrt(nv / 2) * (rng.standard_normal(s.shape) + 1j * rng.standard_normal(s.shape))
        errs += int((fec.decode_blocks(y, nv, K, md) != b).any(1).sum())
    return errs / (max(1, n_pk // batch) * batch)


def run(packets=4000, out=None):
    thr = json.loads((REPO / "sim" / "fec_K2000_thresholds.json").read_text())
    res = {"packets_per_point": packets, "K_bits": K, "interleaver": "xorshift32 Fisher-Yates (ADR 0018)", "modes": {}}
    for name in MODES:
        t = thr[name.replace("-", "")]["EsN0_dB_PER10"]
        pts = []
        for d in (-0.3, 0.0, 0.3):
            p = per(name, t + d, packets, seed=11 + int(10 * d))
            se = math.sqrt(max(p * (1 - p), 1 / packets) / packets)
            pts.append({"esn0_db": round(t + d, 3), "offset_db": d, "per": p, "se": se})
            print(f"{name:11s} Es/N0 {t + d:6.2f} dB: PER {p:.4f} +- {se:.4f}", flush=True)
        x = np.array([q["esn0_db"] for q in pts])
        y = np.log10(np.clip([q["per"] for q in pts], 1e-4, None))
        slope, icpt = np.polyfit(x, y, 1)
        t_est = float((-1 - icpt) / slope)
        res["modes"][name] = {"threshold_sim_db": t, "points": pts, "threshold_modem_db": t_est,
                              "difference_db": t_est - t, "earlier_per_at_threshold": EARLIER[name],
                              "within_0.3_db": bool(pts[0]["per"] > 0.1 > pts[2]["per"])}
        print(f"{name}: PER 10 % at {t_est:.2f} dB (simulation {t:.2f} dB, difference {t_est - t:+.2f} dB)", flush=True)
    if out is not None:
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(json.dumps(res, indent=1))
        print("results in", out)
    return res


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--packets", type=int, default=4000)
    p.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "interleaver_check_modem")
    a = p.parse_args(argv)
    return run(a.packets, a.out)


if __name__ == "__main__":
    main()
