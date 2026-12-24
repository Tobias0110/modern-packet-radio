# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0057 item 5(d): pass rate near the threshold for 16-QAM 3/4 and for the lower symbol rates (extends analysis.group_delay_0057).

  python3 -m analysis.group_delay_0057_extra --mode "16-QAM 3/4" --esn0 12.0 --rate 14150 --out result.json
For one mode / rate: the baseline at esn0 -0.5 / 0 / +0.5 dB (local slope, pass-rate points per dB) and par / tilt / rip at D/T 0.25 and 0.5,
n bursts per seed. Loss in dB = (baseline - case) / slope, per seed. Two processes at most on the PC (one per seed)."""
import argparse
import json

from sounder import frame_v1 as F

from .group_delay_0057 import run


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", default="16-QAM 3/4")
    ap.add_argument("--esn0", type=float, default=12.0)
    ap.add_argument("--rate", type=int, default=14150)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=31)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    T = 1.0 / a.rate
    out = {"mode": a.mode, "esn0": a.esn0, "rate": a.rate, "n": a.n, "seed": a.seed}
    for de in (-0.5, 0.0, 0.5):
        out["base@%+.1f" % de] = run("par", 1e-9, a.mode, a.rate, a.esn0 + de, n=a.n, seed=a.seed)[1]
        print(out["mode"], a.rate, "base", de, out["base@%+.1f" % de], flush=True)
    for p in ("par", "tilt", "rip"):
        for dt in (0.25, 0.5):
            out["%s|%s" % (p, dt)] = run(p, dt * T, a.mode, a.rate, a.esn0, n=a.n, seed=a.seed)[1]
            print(a.mode, a.rate, p, dt, out["%s|%s" % (p, dt)], flush=True)
    if a.out:
        json.dump(out, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
