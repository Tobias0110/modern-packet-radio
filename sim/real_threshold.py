# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0029 item 3: AWGN threshold of the full receiver (rx_v1) per mode and rate, against the abstraction.
    python3 sim/real_threshold.py [--make-json] [--bursts 100] [--jobs N] [--out analysis/results/real_threshold_20261028/results.json]
Signal model as sim/acs_sim.py without interferer (226.4 kS/s, channel at 0 Hz, unit-variance white noise, one wanted v1 burst with
250 user bytes in a 0.25 s context, SNR in 34 kHz). Grid: the abstraction's 10 % point (sim/impulse_sim.threshold_db, i.e.
analysis.onair_report.predicted_per of sim/ratecontrol) + DELTAS. Per mode and rate the real 10 % point (log-linear between grid
points, sim/acs_sim.selectivity on -SNR) and its difference to the abstraction. Header failures count as failures.
"""
import argparse
import json
import sys
from pathlib import Path


REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from modem import fec  # noqa: E402
from modem.parallel import add_jobs_argument  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import acs_sim as A  # noqa: E402
import impulse_sim as IS  # noqa: E402

DELTAS = (-4.5, -4.0, -3.5, -3.0, -2.5, -2.0, -1.5, -1.0, -0.5, 0.0, 0.5)
MODES = tuple(m["name"] for m in fec.MODES)


def point(snr_db, per, target=0.1):
    """SNR where the PER falls below `target` going up the grid (log-linear in PER); None when never, 'below' when at the first."""
    r = A.selectivity([-s for s in snr_db[::-1]], per[::-1], target)
    return r if r in (None, "below") else -r


def make_json(results=REPO / "analysis" / "results" / "real_threshold_20261028" / "results.json", out=REPO / "sim" / "real_thresholds.json"):
    """sim/real_thresholds.json (read by analysis.onair_report.real_threshold_db) from a results.json of this script."""
    d = json.loads(Path(results).read_text())
    rows = [{k: (round(t[k], 3) if isinstance(t[k], float) else t[k]) for k in ("mode", "rate", "abstraction_db", "real_db")} for t in d["thresholds"]]
    src = (f"{Path(results).relative_to(REPO) if Path(results).is_absolute() else results}: sim/real_threshold.py, full receiver rx_v1, AWGN, {d['bursts']} bursts per point; "
           "SNR in 34 kHz at 10 % PER; abstraction_db = grid value of sim/impulse_sim.threshold_db (0.25 dB grid)")
    Path(out).write_text(json.dumps({"source": src, "thresholds": rows}, indent=1) + "\n")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bursts", type=int, default=100)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "real_threshold_20261028" / "results.json")
    ap.add_argument("--make-json", action="store_true", help="only regenerate sim/real_thresholds.json from --out (no simulation)")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    if a.make_json:
        print("wrote", make_json(a.out))
        return
    combos = [(m, r) for r in F.RATE_LABELS for m in MODES]
    thr = {c: IS.threshold_db(*c) for c in combos}
    cells = [{"mode": m, "rate": r, "delta_db": d, "snr_db": thr[(m, r)] + d} for m, r in combos for d in DELTAS]
    rows = A.run(cells, a.bursts, a.jobs, seed=29)
    out = []
    for m, r in combos:
        cs = sorted((c for c in rows if c["mode"] == m and c["rate"] == r), key=lambda c: c["snr_db"])
        snr, per = [c["snr_db"] for c in cs], [c["per"] for c in cs]
        p10 = point(snr, per)
        out.append({"mode": m, "rate": r, "abstraction_db": thr[(m, r)], "real_db": p10, "snr_db": snr, "per": per,
                    "real_minus_abstraction_db": p10 - thr[(m, r)] if isinstance(p10, float) else None})
        print(f"{m:<11}{r:<7} abstraction {thr[(m, r)]:6.2f} dB, real {p10 if not isinstance(p10, float) else round(p10, 2)}")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps({"bursts": a.bursts, "deltas_db": DELTAS, "thresholds": out, "cells": rows}, indent=1))
    print("wrote", a.out)


if __name__ == "__main__":
    main()
