# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0054 item 1 (c): "rec" against "full" on real samples: the test excerpts and the field recordings.

    python3 -m analysis.clock_grid_field_0054 [--recordings recordings] [--only STEM,...] [--no-excerpts] [--out analysis/results/clock_grid_0054] [--jobs N]

Excerpts (tests/data/excerpts/*.sigmf-meta with the sample file present): tools.make_excerpts.decode_samples (the plain receiver of the
excerpt test) with rx_v1.SFO_GRID = "full" and "rec". Field recordings (every rec_*.cf32 / .cu8 in --recordings with metadata): the field
path of analysis.field_check (blanker and channel filter on, decode_file with compare=False, same windows) with sfo_grid "full" and "rec".
Per item: detected bursts, header CRC passes, payload CRC passes, payload hashes (excerpts), the estimated clock offsets (median, range) of
both grids and the largest difference between them. Acceptance (c): identical counts for every item.
Outputs: field.json (all numbers), field.md (table).
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np

from modem.parallel import add_jobs_argument, default_jobs

from . import field_check as FC
from . import rx_v1

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "clock_grid_0054"
EXCERPTS = REPO / "tests" / "data" / "excerpts"


def _sfo(b):
    p = b.get("pay") or {}
    v = p.get("sfo_ppm") if isinstance(p, dict) else None
    return None if v is None else float(v)


def summarise(bursts, sfos):
    s = [v for v in sfos if v is not None]
    return {"bursts": len(bursts), "header_ok": sum(bool(b.get("hdr_ok")) for b in bursts),
            "payload_ok": sum(bool(b.get("pay_ok")) for b in bursts),
            "sfo_median": float(np.median(s)) if s else None, "sfo_min": min(s) if s else None, "sfo_max": max(s) if s else None, "n_sfo": len(s)}


def excerpt_item(meta_path):
    import sys
    sys.path.insert(0, str(REPO / "tools"))
    import make_excerpts as M
    g = json.loads(meta_path.read_text())["global"]
    data = meta_path.parent / g["core:dataset"]
    if not data.exists():
        return None
    x = M.read_samples(data, g)
    res, sfo_runs = {}, {}
    old = rx_v1.SFO_GRID
    orig = rx_v1.sample_clock
    try:
        for grid in ("full", "rec"):
            rx_v1.SFO_GRID = grid
            seen = []
            rx_v1.sample_clock = lambda *a, _o=orig, _s=seen, **k: _s.append(_o(*a, **k)) or _s[-1]
            got = M.decode_samples(x, g["core:sample_rate"], g["excerpt:signal_offset_hz"], g.get("excerpt:noise_power_run"))
            res[grid] = got
            sfo_runs[grid] = list(seen)
    finally:
        rx_v1.SFO_GRID, rx_v1.sample_clock = old, orig
    out = {"item": data.name, "kind": "excerpt"}
    for grid in ("full", "rec"):
        out[grid] = summarise(res[grid], sfo_runs[grid]) | {"hashes": sorted(b.get("payload_sha256") or "" for b in res[grid] if b.get("pay_ok"))}
    out["same_counts"] = all(out["full"][k] == out["rec"][k] for k in ("bursts", "header_ok", "payload_ok")) and out["full"]["hashes"] == out["rec"]["hashes"]
    probs, _ = M.compare(g["excerpt:expected"], res["rec"], g.get("excerpt:tolerance_db", M.SNR_TOL_DB))
    out["rec_vs_stored_expected"] = probs
    d = [abs(a - b) for a, b in zip(sfo_runs["full"], sfo_runs["rec"])]
    out["sfo_max_diff"] = max(d) if d else None
    for grid in ("full", "rec"):
        out[grid].pop("hashes")
    return out


def recording_item(path, jobs, window_s=10.0):
    meta = FC.meta_global(path)
    g = meta["global"]
    info = FC.file_info(path, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
    out = {"item": path.name, "kind": "recording", "duration_s": info["n"] / g.get("core:sample_rate", 226400.0)}
    for grid in ("full", "rec"):
        t0 = time.time()
        base, pn, bl, fin = FC.decode_file(info, window_s, jobs, t0, None, blanker=True,
                                           cfilter=True, compare=False, sfo_grid=grid)
        bursts = fin if fin is not None else (bl["bursts"] if bl else base)
        out[grid] = summarise(bursts, [_sfo(b) for b in bursts]) | {"wall_s": time.time() - t0}
        out[grid + "_sfo"] = {int(b["start"]): _sfo(b) for b in bursts if _sfo(b) is not None}
    common = set(out["full_sfo"]) & set(out["rec_sfo"])
    d = [abs(out["full_sfo"][k] - out["rec_sfo"][k]) for k in common]
    out["sfo_max_diff"] = max(d) if d else None
    out["same_counts"] = all(out["full"][k] == out["rec"][k] for k in ("bursts", "header_ok", "payload_ok"))
    out.pop("full_sfo"), out.pop("rec_sfo")
    return out


def recordings(root, only=None):
    out = []
    for p in sorted(Path(root).glob("rec_*")):
        if p.suffix in (".cf32", ".cu8") and p.with_suffix(".sigmf-meta").exists() and (not only or p.stem in only):
            out.append(p)
    return out


def write_md(items, out):
    L = ["# Clock grid rec against full on real samples (task 0054 item 1 c)", "",
         "Counts: detected bursts / header CRC passes / payload CRC passes. Offsets: median (min .. max) of the estimates in ppm.", "",
         f"Items: {len(items)}; identical counts: {sum(i['same_counts'] for i in items)}; different: {sum(not i['same_counts'] for i in items)}.", "",
         "| item | kind | full | rec | same | sfo full ppm | sfo rec ppm | max diff ppm |", "|---|---|---|---|---|---|---|---|"]

    def c(s):
        return f"{s['bursts']} / {s['header_ok']} / {s['payload_ok']}"

    def o(s):
        return "-" if s["sfo_median"] is None else f"{s['sfo_median']:+.1f} ({s['sfo_min']:+.1f} .. {s['sfo_max']:+.1f})"
    for i in items:
        L.append(f"| {i['item']} | {i['kind']} | {c(i['full'])} | {c(i['rec'])} | {'yes' if i['same_counts'] else '**no**'} | {o(i['full'])} | {o(i['rec'])} | "
                 f"{'-' if i['sfo_max_diff'] is None else format(i['sfo_max_diff'], '.2f')} |")
    (out / "field.md").write_text("\n".join(L) + "\n")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--recordings", type=Path, default=REPO / "recordings")
    p.add_argument("--only", default=None, help="comma list of recording stems")
    p.add_argument("--no-excerpts", action="store_true")
    p.add_argument("--no-recordings", action="store_true")
    p.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    jobs = a.jobs or default_jobs()
    items = []
    if not a.no_excerpts:
        from modem.parallel import pmap
        metas = sorted(EXCERPTS.glob("*.sigmf-meta"))
        items += [r for r in pmap(excerpt_item, metas, jobs) if r is not None]
        print(f"excerpts: {len(items)}, identical {sum(i['same_counts'] for i in items)}", flush=True)
    if not a.no_recordings:
        for path in recordings(a.recordings, set(a.only.split(",")) if a.only else None):
            r = recording_item(path, jobs)
            items.append(r)
            print(f"{path.name}: full {r['full']['bursts']}/{r['full']['header_ok']}/{r['full']['payload_ok']} rec {r['rec']['bursts']}/"
                  f"{r['rec']['header_ok']}/{r['rec']['payload_ok']} same {r['same_counts']}", flush=True)
            (a.out / "field.json").write_text(json.dumps(items, indent=1, default=float))
    (a.out / "field.json").write_text(json.dumps(items, indent=1, default=float))
    write_md(items, a.out)
    print(f"items {len(items)}, identical counts {sum(i['same_counts'] for i in items)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
