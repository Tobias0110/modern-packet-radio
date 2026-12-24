# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0036 item 3(f): field-day regression of the burst search v2 (rx_v1_search) against today's search (v1).
    python3 -m analysis.search_regression [recordings ...] [--jobs N] [--window 10] [--out analysis/results/search_v2_20261030/field_regression.json]
Same recordings as analysis.filter_regression (default_recordings: 2026-10-23 to 26, longer than 30 s). Every 10 s window of every recording
is decoded on the final field path (blanker + channel-select filter + in-channel retry = field_check's default, final path only) once with
search method v1 and once with fast; both methods of a window run in the same worker task, one after the other, with the CPU time
(time.process_time) of each decode_window call (it includes the shared work of the window: read, resampling, blanker detector, burst power).
Per run and method: bursts (all candidates kept by the receiver), header OK, payload bursts, payload OK; and the bursts found by only
one method (same burst = start within DEDUP_SAMPLES; "hdr" = header-OK bursts without a header-OK partner, "pay" = payload-OK bursts without
a payload-OK partner, "any" = bursts, valid or not, without a partner of any kind). Totals and the CPU seconds of each method are summed.
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np

from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F

from . import field_check as FC, filter_regression as FR

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "search_v2_20261030"
METHODS = ("v1", "fast")


def work(task):
    """Worker: (info, i, k, w) -> {method: (window index, final bursts, cpu seconds)}; both methods in this process."""
    info, i, k, w = task
    out = {}
    for m in METHODS:
        t = time.process_time()
        r = FC.decode_window_m((m, (info, i, k, w, True, True, False)))
        out[m] = (r[0], r[4], r[2], time.process_time() - t)
    return out


def only_in(a, b, key=lambda x: True):
    """Bursts of a (with key true) that have no burst of b with key true within DEDUP_SAMPLES (their start times in s)."""
    sb = np.array(sorted(x["start"] for x in b if key(x)))
    res = []
    for x in a:
        if not key(x):
            continue
        j = np.searchsorted(sb, x["start"])
        if not any(0 <= n < len(sb) and abs(sb[n] - x["start"]) < FC.DEDUP_SAMPLES for n in (j - 1, j)):
            res.append(round(x["start"] / F.FS, 3))
    return res


def count(bs):
    return {"bursts": len(bs), "header_ok": sum(bool(x["hdr_ok"]) for x in bs), "payload_ok": sum(bool(x["pay_ok"]) for x in bs)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recordings", nargs="*", type=Path)
    ap.add_argument("--window", type=float, default=10.0)
    ap.add_argument("--out", type=Path, default=OUT / "field_regression.json")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    recs = a.recordings or FR.default_recordings()
    t0 = time.time()
    w = int(a.window * F.FS)
    tasks, owner = [], []
    for r in recs:
        g = FC.meta_global(r)["global"]
        info = FC.file_info(r, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
        nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
        for i, k in enumerate(range(0, nout, w)):
            tasks.append((info, i, k, w))
            owner.append(r.stem)
    parts = pmap(work, tasks, jobs=a.jobs)
    runs, tot = [], {m: {"bursts": 0, "header_ok": 0, "payload_ok": 0, "cpu_s": 0.0} for m in METHODS}
    tot_only = {m: {"any": 0, "hdr": 0, "pay": 0} for m in METHODS}
    for r in recs:
        ps = [p for p, o in zip(parts, owner) if o == r.stem]
        bs = {m: FC.merge_bursts([(p[m][0], p[m][1], p[m][2]) for p in ps]) for m in METHODS}
        cpu = {m: sum(p[m][3] for p in ps) for m in METHODS}
        run = {"recording": r.stem}
        for m in METHODS:
            run[m] = count(bs[m]) | {"cpu_s": cpu[m]}
            for k in tot[m]:
                tot[m][k] += run[m][k]
        o = {}
        for m, n in (("v1", "fast"), ("fast", "v1")):
            o[f"only_{m}"] = {"any": only_in(bs[m], bs[n]), "hdr": only_in(bs[m], bs[n], lambda x: bool(x["hdr_ok"])),
                              "pay": only_in(bs[m], bs[n], lambda x: bool(x["pay_ok"]))}
            for k in ("any", "hdr", "pay"):
                tot_only[m][k] += len(o[f"only_{m}"][k])
        run |= o
        run["pay_delta"] = run["fast"]["payload_ok"] - run["v1"]["payload_ok"]
        run["hdr_delta"] = run["fast"]["header_ok"] - run["v1"]["header_ok"]
        runs.append(run)
        print(f"{r.stem}: header OK {run['v1']['header_ok']} -> {run['fast']['header_ok']}, payload OK {run['v1']['payload_ok']} -> "
              f"{run['fast']['payload_ok']}, bursts {run['v1']['bursts']} -> {run['fast']['bursts']}, only v1 / only fast (hdr) "
              f"{len(o['only_v1']['hdr'])} / {len(o['only_fast']['hdr'])}, (pay) {len(o['only_v1']['pay'])} / {len(o['only_fast']['pay'])}, "
              f"cpu {cpu['v1']:.0f} / {cpu['fast']:.0f} s", flush=True)
    res = {"recordings": len(recs), "windows": len(tasks), "window_s": a.window, "wall_s": time.time() - t0, "jobs": a.jobs,
           "totals": tot, "only_totals": tot_only, "runs": runs}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(res, indent=1, default=float))
    md = a.out.with_suffix(".md")
    L = ["# Field-day regression, search v1 against fast (task 0036 item 3f)", "",
         f"{len(recs)} recordings, {len(tasks)} windows of {a.window:g} s, final path (blanker + channel filter + in-channel retry). "
         "Only-in columns: bursts found by one method only (same burst = start within 64 samples).", "",
         "| run | hdr OK v1 | hdr OK fast | payload v1 | payload fast | bursts v1 | bursts fast | hdr only v1 / fast | pay only v1 / fast | any only v1 / fast | CPU s v1 | CPU s fast |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in runs:
        L.append(f"| {x['recording']} | {x['v1']['header_ok']} | {x['fast']['header_ok']} | {x['v1']['payload_ok']} | {x['fast']['payload_ok']} | "
                 f"{x['v1']['bursts']} | {x['fast']['bursts']} | {len(x['only_v1']['hdr'])} / {len(x['only_fast']['hdr'])} | "
                 f"{len(x['only_v1']['pay'])} / {len(x['only_fast']['pay'])} | {len(x['only_v1']['any'])} / {len(x['only_fast']['any'])} | "
                 f"{x['v1']['cpu_s']:.0f} | {x['fast']['cpu_s']:.0f} |")
    t1, t2 = tot["v1"], tot["fast"]
    L.append(f"| **total** | {t1['header_ok']} | {t2['header_ok']} | {t1['payload_ok']} | {t2['payload_ok']} | {t1['bursts']} | {t2['bursts']} | "
             f"{tot_only['v1']['hdr']} / {tot_only['fast']['hdr']} | {tot_only['v1']['pay']} / {tot_only['fast']['pay']} | "
             f"{tot_only['v1']['any']} / {tot_only['fast']['any']} | {t1['cpu_s']:.0f} | {t2['cpu_s']:.0f} |")
    L += ["", f"CPU time includes the shared work of each window (read, resampling, blanker detector); wall time of the run {res['wall_s']:.0f} s "
          f"with {a.jobs} jobs. Run-level lists of start times are in field_regression.json."]
    md.write_text("\n".join(L) + "\n")
    print("wrote", a.out, md)


if __name__ == "__main__":
    main()
