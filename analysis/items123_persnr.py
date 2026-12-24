# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0046 items 2 and 3: re-decode field recordings with the same receiver path as analysis.field_check (blanker, channel filter,
search v2, window 10 s) and write bursts.csv with the per-burst SNR (snr_db, 34 kHz: (P - noise)/noise as field_check.burst_snr) and the
overload flag, which field_check does not store.  Analysis only; nothing is changed in field_check.
    python3 -m analysis.items123_persnr OUT_DIR REC.cf32 [REC.cf32 ...] [--jobs N]
Writes OUT_DIR/<rec stem>/bursts.csv and field_check.json (recording name, run median SNR, as threshold_check expects)."""
import argparse
import csv
import json
import time
from pathlib import Path

import numpy as np

from . import field_check as FC
from . import overload as OV
from . import rx_v1
from modem import parallel


def run(rec, out, jobs):
    meta = FC.meta_global(rec)
    g = meta["global"]
    off = g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0))
    info = FC.file_info(rec, g, off)
    t0 = time.time()
    ovl = {}
    base, pn, bl, fin = FC.decode_file(info, 10.0, jobs, t0, None, blanker=True, cfilter=True, compare=False, overload_out=ovl, search="v2")
    bursts = fin if fin is not None else (bl["bursts"] if bl else base)
    snr = {id(b): rx_v1.db((b["power"] - pn) / pn) for b in bursts if b["hdr_ok"] and b.get("power") is not None}
    d = out / rec.stem
    d.mkdir(parents=True, exist_ok=True)
    cols = rx_v1.COLUMNS + ["snr_db", "overload"]
    with open(d / "bursts.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        for b in bursts:
            r = rx_v1.row(b)
            r["snr_db"] = snr.get(id(b), "")
            r["overload"] = bool(OV.is_overloaded(b.get("clip_frac")))
            w.writerow(r)
    med = float(np.median(list(snr.values()))) if snr else None
    (d / "field_check.json").write_text(json.dumps({"recording": rec.name, "snr_db_34k_median": med, "bursts": len(bursts),
                                                    "decode_s": time.time() - t0, "jobs": jobs}, indent=1))
    print(f"{rec.name}: {len(bursts)} bursts, median SNR {med}, {time.time() - t0:.0f} s", flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("recs", type=Path, nargs="+")
    p.add_argument("--jobs", type=int, default=parallel.default_jobs())
    a = p.parse_args(argv)
    for r in a.recs:
        if (a.out / r.stem / "bursts.csv").exists():
            print("skip", r.name)
            continue
        run(r, a.out, a.jobs)


if __name__ == "__main__":
    main()
