# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0029 item 2: regression check of the channel-select filter (ADR 0023) on all field recordings.
    python3 -m analysis.filter_regression [recordings ...] [--jobs N] [--out analysis/results/filter_regression_20261028/results.json]
Default recordings: every recordings/rec_*.cf32 of 2026-10-23 to 26 longer than 30 s (the 20 s noise-only runs are skipped). All
windows of all recordings go into one process pool; each window is decoded as analysis.field_check does with the blanker on
(analysis.field_check.decode_window with blanker, filter and compare), so per run there are three burst lists: the baseline (no
blanker, no filter), "nofilter" (blanker + in-channel retry, today's field_check default) and "filter" (the same with the 125-tap
filter after the blanker's detector). Per run and path: bursts, header OK, payload OK, best mode (field_check.best_mode) and its
goodput; between nofilter and filter: payload bursts newly failed / recovered (same burst = start within DEDUP_SAMPLES).
Acceptance (task 0029): no run loses more than 2 payload bursts, no best mode gets worse (lower goodput).
"""
import argparse
import json
import re
import time
from pathlib import Path

import numpy as np

from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F

from . import field_check as FC

REPO = Path(__file__).resolve().parent.parent
DAYS = ("20261023", "20261024", "20261025", "20261026")


def default_recordings():
    out = []
    for p in sorted((REPO / "recordings").glob("rec_*.cf32")):
        m = re.search(r"_(\d{8})T", p.name)
        g = FC.meta_global(p)["global"]
        if m and m.group(1) in DAYS and (g.get("sounder:duration_s") or 0) > 30:
            out.append(p)
    return out


def summary(bursts):
    t = FC.mode_table(bursts)
    b = FC.best_mode(t)
    return {"bursts": len(bursts), "header_ok": sum(bool(x["hdr_ok"]) for x in bursts),
            "payload_bursts": sum(bool(x["hdr_ok"]) and x["header"].has_payload for x in bursts),
            "payload_ok": sum(bool(x["pay_ok"]) for x in bursts),
            "best": b and {k: b[k] for k in ("mode", "rate", "per", "goodput_kbps")}, "modes": t}


def changes(a, b):
    """Payload bursts OK in a and not in b (lost) and the reverse (recovered); a burst missing in one list counts as not OK."""
    ka = {x["start"]: bool(x["pay_ok"]) for x in a}
    kb = {x["start"]: bool(x["pay_ok"]) for x in b}
    sb = np.array(sorted(kb))

    def ok_in(s, k, keys):
        if not len(keys):
            return False
        j = np.searchsorted(keys, s)
        near = [keys[i] for i in (j - 1, j) if 0 <= i < len(keys) and abs(keys[i] - s) < FC.DEDUP_SAMPLES]
        return any(k[n] for n in near)

    sa = np.array(sorted(ka))
    lost = [s for s, v in ka.items() if v and not ok_in(s, kb, sb)]
    rec = [s for s, v in kb.items() if v and not ok_in(s, ka, sa)]
    return [round(s / F.FS, 3) for s in sorted(lost)], [round(s / F.FS, 3) for s in sorted(rec)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recordings", nargs="*", type=Path)
    ap.add_argument("--window", type=float, default=10.0)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "filter_regression_20261028" / "results.json")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    recs = a.recordings or default_recordings()
    t0 = time.time()
    w = int(a.window * F.FS)
    tasks, owner = [], []
    for r in recs:
        g = FC.meta_global(r)["global"]
        info = FC.file_info(r, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
        nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
        for i, k in enumerate(range(0, nout, w)):
            tasks.append((info, i, k, w, True, True, True))
            owner.append(r.stem)
    parts = pmap(FC.decode_window, tasks, jobs=a.jobs)
    runs = []
    for r in recs:
        ps = [p for p, o in zip(parts, owner) if o == r.stem]
        base = FC.merge_bursts(ps)
        nof = FC.merge_bursts([(p[0], p[3][0], p[2]) for p in ps])
        fil = FC.merge_bursts([(p[0], p[4], p[2]) for p in ps])
        lost, rec = changes(nof, fil)
        s_nof, s_fil = summary(nof), summary(fil)
        gw = lambda s: s["best"]["goodput_kbps"] if s["best"] else 0.0   # noqa: E731
        runs.append({"recording": r.stem, "baseline": summary(base), "nofilter": s_nof, "filter": s_fil,
                     "lost_t_s": lost, "recovered_t_s": rec, "payload_ok_delta": s_fil["payload_ok"] - s_nof["payload_ok"],
                     "header_ok_delta": s_fil["header_ok"] - s_nof["header_ok"], "best_goodput_delta_kbps": gw(s_fil) - gw(s_nof),
                     "pass": len(lost) <= 2 and gw(s_fil) >= gw(s_nof) - 1e-9})
        print(f"{r.stem}: payload OK {s_nof['payload_ok']} -> {s_fil['payload_ok']} (lost {len(lost)}, recovered {len(rec)}), header OK "
              f"{s_nof['header_ok']} -> {s_fil['header_ok']}, best {gw(s_nof):.1f} -> {gw(s_fil):.1f} kbps {'ok' if runs[-1]['pass'] else 'FAIL'}")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    res = {"recordings": len(recs), "windows": len(tasks), "window_s": a.window, "decode_s": time.time() - t0,
           "all_pass": all(r["pass"] for r in runs), "runs": runs}
    a.out.write_text(json.dumps(res, indent=1, default=float))
    print("all pass" if res["all_pass"] else "SOME RUNS FAIL", "- wrote", a.out)


if __name__ == "__main__":
    main()
