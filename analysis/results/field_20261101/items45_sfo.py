# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Item 5 of task 0046: sfo_ppm per burst (with time in the recording) on the Site A ladder and long-burst recordings,
full grid against proposal grid. Reuses analysis.sclock_field.work.  python3 analysis/results/field_20261101/items45_sfo.py --jobs 54 --out DIR"""
import argparse, json, sys, time
from pathlib import Path
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
import numpy as np
from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F
from analysis import field_check as FC
from analysis import sclock_field as S

STEMS = "133839 134449 135037 135535 135851 140236 141021 141431 141826 142143".split()

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", type=Path, required=True); add_jobs_argument(ap)
    a = ap.parse_args(); t0 = time.time()
    recs = [REPO / "recordings" / f"rec_rtlsdr_20261101T{s}Z.cf32" for s in STEMS]
    w = int(10.0 * F.FS); tasks, owner = [], []
    for r in recs:
        g = FC.meta_global(r)["global"]
        info = FC.file_info(r, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
        nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
        for i, k in enumerate(range(0, nout, w)):
            tasks.append((info, i, k, w)); owner.append(r.stem)
    parts = pmap(S.work, tasks, jobs=a.jobs)
    rows, cpu = [], {g: {"window_s": 0.0, "payload_s": 0.0, "trains": 0} for g in S.GRIDS}
    for r in recs:
        ps = [p for p, o in zip(parts, owner) if o == r.stem]
        bs = {g: FC.merge_bursts([(p[g][0], p[g][1], None) for p in ps]) for g in S.GRIDS}
        for g in S.GRIDS:
            for p in ps:
                cpu[g]["window_s"] += p[g][3]; cpu[g]["payload_s"] += p[g][4]; cpu[g]["trains"] += p[g][5]
        j = S.pair(bs["full"], bs["proposal"])
        for x, jj in zip(bs["full"], j):
            if jj is None: continue
            y = bs["proposal"][jj]
            rows.append(dict(rec=r.stem, t_s=x["start"] / F.FS, mode=x["mode"], rate=x["rate"], n_sym=x["n_sym"], n_pil=x["n_pil"],
                             sfo_full=round(x["sfo_ppm"], 2), sfo_prop=round(y["sfo_ppm"], 2), ok_full=int(bool(x["pay_ok"])), ok_prop=int(bool(y["pay_ok"]))))
        print(r.stem, len(rows), flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "items45_sfo_bursts.json").write_text(json.dumps({"rows": rows, "cpu": cpu, "wall_s": time.time() - t0, "jobs": a.jobs, "windows": len(tasks)}))
    print("wall", time.time() - t0)
if __name__ == "__main__":
    main()
