# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst fill and goodput of the ARDOP-profile ARQ stream (task 0052 item 3d): does `tnc.session.Session` fill the bursts it streams?

    python3 -m analysis.session_fill_0052 [--out DIR] [--size BYTES] [--jobs N]

One write of `size` bytes (default 1 MB) through `analysis.ardop_goodput_0049.Rig` (two stations, virtual clock, radio_pair), lossless, in fixed 64-QAM 5/6, fixed
16-QAM 3/4 and automatic mode at 28 dB (first contact, the rate controller climbs from the base mode). For every data burst the sender's aggregator built: user bytes,
items; fill = user bytes / (the largest burst the two limits allow in that burst's mode and rate, `tnc.fillplan.full_burst_bytes`). The last burst (the remainder of
the stream) and header-only bursts are left out of the fill statistics. Goodput as in analysis/ardop_goodput_0049.py (as emulated and table convention).
"""
import argparse
import json
import statistics
from pathlib import Path

from modem.parallel import add_jobs_argument, pmap
from tnc import airtime

from analysis.ardop_goodput_0049 import Rig

CASES = (("64-QAM 5/6 fixed", 10, False, None), ("16-QAM 3/4 fixed", 6, False, None), ("automatic 28 dB", None, True, 28.0))


def _full(max_bytes, max_air_s, mode, rate):
    """Largest burst (user bytes) the two limits allow in this mode (the same search as tnc.fillplan.full_burst_bytes where it exists)."""
    try:
        from tnc import fillplan
        return fillplan.full_burst_bytes(max_bytes, max_air_s, mode, rate)
    except ImportError:
        lo, hi = 0, max_bytes
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if airtime.burst_s(mid, mode, rate) <= max_air_s else (lo, mid - 1)
        return lo


def run(args):
    name, mode, auto, snr, size = args
    rig = Rig(mode, snr, 1, auto)
    rig.connect()
    rec, orig = [], rig.a.agg.build

    def build(now, until=None):
        b = orig(now, until)
        if b is not None and not b.probe:
            rec.append((b.n_user, len(b.frames), b.opt.mode, b.opt.rate))
        return b
    rig.a.agg.build = build
    ex0, t0 = rig.a.stats["exchanges"], rig.vc.t
    rig.sa.write(bytes((i * 7 + 3) % 251 for i in range(size)))
    rig.until(lambda: rig.sa.conn is None or (rig.sa.buffer_bytes() == 0 and rig.rx["b"] == size))
    span = rig.sa.last_ack_t - t0
    n_ex = rig.a.stats["exchanges"] - ex0
    body = rec[:-1]
    fills = [n / _full(rig.a.max_burst_bytes, rig.a.max_burst_airtime_s, m, r) for n, _, m, r in body]
    return {"case": name, "size": size, "bursts": len(rec), "items_per_burst_mean": statistics.mean(f for _, f, _, _ in body),
            "fill_mean": statistics.mean(fills), "fill_min": min(fills), "bursts_ge_99pct": sum(f >= 0.99 for f in fills) / len(fills),
            "kbps": size * 8 / span / 1e3, "kbps_table": size * 8 / (span + n_ex * airtime.HEADER_S) / 1e3, "exchanges": n_ex,
            "modes": sorted({(m, r) for _, _, m, r in rec})}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "session_fill_0052")
    p.add_argument("--size", type=int, default=1 << 20)
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    res = pmap(run, [(n, m, au, s, a.size) for n, m, au, s in CASES], a.jobs)
    (a.out / "results.json").write_text(json.dumps(res, indent=1))
    for r in res:
        print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})


if __name__ == "__main__":
    main()
