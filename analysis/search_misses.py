# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0039 item 1: the header-OK bursts that only one search method finds in the field-day regression (task 0036), one by one.

    python3 -m analysis.search_misses [--regression analysis/results/search_v2_20261030/field_regression.json] [--jobs N]

For every burst listed under only_v1.hdr / only_fast.hdr of the regression, the 10 s window that contains it is decoded again on the
final field path with both methods (field_check.decode_window_m), and every call of the burst search inside the receiver is logged:
the v1 candidates and, on the same input, what search v2 does near the burst (power edges within +-60 ms, the hypothesis ranking with
its scores and the absolute-power band, the coarse rho of all nine hypotheses, the cells it returns and whether the 64-symbol merge
dropped it). Output: one record per burst (recording, time, header fields, SNR / power, CFO, the other method's nearest burst and
the search trace) in analysis/results/search_v2_misses_20261030/misses.json (committed gzipped) and a table misses.md.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F

from . import field_check as FC, filter_regression as FR, rx_v1_search as V, rx_v1_sync as S

REPO = Path(__file__).resolve().parent.parent
REG = REPO / "analysis" / "results" / "search_v2_20261030" / "field_regression.json"
OUT = REPO / "analysis" / "results" / "search_v2_misses_20261030"
NEAR = int(0.06 * F.FS)

_LOG = {"base0": 0, "targets": [], "calls": []}
_ORIG_DETECT = S.detect
_ORIG_BURSTS_OF = FC._bursts_of


def _bursts_of(y, base0, *a, **kw):
    _LOG["base0"] = base0
    return _ORIG_BURSTS_OF(y, base0, *a, **kw)


def fast_trace(y, local):
    """What search v2 does near input index `local` of y."""
    z = V.decimate(y)
    edges = [e for e in V.window_edges(z) if abs(e - local) < NEAR]
    tr = []
    for e in edges:
        c, ed = int(round((e + V.RRC_DELAY) / V.D)), int(round(e / V.D))
        rk = V.rank_hypotheses(z, 0, ed)
        rec = {"edge_ms": (e - local) / F.FS * 1e3}
        if rk is None:
            tr.append(rec | {"ranking": None})
            continue
        order, score, absband = rk
        searched = list(dict.fromkeys(order[:V.TOP_K] + [absband]))
        rho = {}
        for hi, h in enumerate(V.HYPOTHESES):
            r = V.coarse(z, 0, c, h)
            if r is not None:
                pos, m = r
                i = int(np.argmax(m.max(1)))
                rho[f"{h:+g}"] = {"rho": float(m.max()), "pos_ms": (pos[i] * V.D - local) / F.FS * 1e3}
        cells = V.search_edge(z, 0, e)
        rec |= {"ranking": [f"{V.HYPOTHESES[i]:+g}" for i in order], "scores": {f"{V.HYPOTHESES[i]:+g}": float(score[i]) for i in order},
                "abs_band": f"{V.HYPOTHESES[absband]:+g}", "searched": [f"{V.HYPOTHESES[i]:+g}" for i in searched], "coarse_rho": rho,
                "cells": [{"n0_ms": (c0 - local) / F.FS * 1e3, "cfo_hz": f, "rho": r} for c0, f, r in (cells or [])]}
        tr.append(rec)
    v1e = [e for e in S.energy_steps(y) if abs(e - local) < NEAR]
    P = np.abs(z) ** 2
    W = int(8e-3 * V.FSD)
    ratio = {}
    for e in v1e:
        t = int(round(e / V.D))
        if W <= t < len(P) - W:
            ratio[f"{(e - local) / F.FS * 1e3:.2f}"] = float(P[t:t + W].sum() / max(P[t - W:t].sum(), 1e-30))
    cands = V.detect(y)
    near = [{"n0_ms": (c["cells"][0]["n0"] - local) / F.FS * 1e3, "cfo_hz": c["cells"][0]["cfo_hz"], "rho": c["cells"][0]["rho"]}
            for c in cands if abs(c["cells"][0]["n0"] - local) < NEAR]
    return {"edges": tr, "candidates_near": near, "v1_edges_ms": [(e - local) / F.FS * 1e3 for e in v1e], "v1_edge_ratio": ratio}


def _detect(y, *a, method=None, **kw):
    res = _ORIG_DETECT(y, *a, method=method, **kw)
    m = method or S.METHOD
    for t in _LOG["targets"]:
        local = t - _LOG["base0"]
        if not 0 <= local < len(y):
            continue
        rec = {"method": m, "base0": _LOG["base0"], "len": len(y),
               "candidates_near": [{"n0_ms": (c["cells"][0]["n0"] - local) / F.FS * 1e3, "cfo_hz": c["cells"][0]["cfo_hz"],
                                    "rho": c["cells"][0]["rho"], "cells": len(c["cells"])}
                                   for c in res if abs(c["cells"][0]["n0"] - local) < NEAR]}
        if m == "v1":
            rec["v1_all_cells"] = [c["cells"] for c in res if abs(c["cells"][0]["n0"] - local) < NEAR]
            rec["fast"] = fast_trace(y, local)
        _LOG["calls"].append((t, rec))
    return res


def work(task):
    info, i, k, w, targets = task
    S.detect = _detect
    FC._bursts_of = _bursts_of
    out = {}
    for m in ("v1", "fast"):
        _LOG.update(targets=targets, calls=[])
        r = FC.decode_window_m((m, (info, i, k, w, True, True, False)))
        out[m] = {"bursts": r[4], "calls": list(_LOG["calls"])}
    return targets, out


def _brief(b):
    if b is None:
        return None
    h = b.get("header")
    keep = ("start", "t_s", "hdr_ok", "pay_ok", "status", "sinr_hdr_db", "sinr_hdr_train_db", "sinr_pay_pilot_db", "cfo_hz", "power",
            "rho", "metric", "clip_frac")
    hd = {}
    if h is not None:
        for k in ("type", "source", "dest", "seq", "mode", "rate", "rate_index", "length"):
            v = h.get(k) if isinstance(h, dict) else getattr(h, k, None)
            if v is not None:
                hd[k] = v if isinstance(v, (int, float, str)) else str(v)
    return {k: b[k] for k in keep if k in b} | {"header": hd}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--regression", type=Path, default=REG)
    ap.add_argument("--window", type=float, default=10.0)
    ap.add_argument("--out", type=Path, default=OUT)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    reg = json.loads(a.regression.read_text())
    recs = {r.stem: r for r in FR.default_recordings()}
    w = int(a.window * F.FS)
    tasks, events = [], []
    for run in reg["runs"]:
        for who in ("v1", "fast"):
            for t in run[f"only_{who}"]["hdr"]:
                events.append((run["recording"], who, t))
    by_win = {}
    for rec, who, t in events:
        s = int(round(t * F.FS))
        by_win.setdefault((rec, s // w), []).append(s)
    infos = {}
    for (rec, wi), targets in sorted(by_win.items()):
        if rec not in infos:
            g = FC.meta_global(recs[rec])["global"]
            infos[rec] = FC.file_info(recs[rec], g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
        tasks.append((infos[rec], wi, wi * w, w, targets))
    owners = [rec for (rec, _wi) in sorted(by_win)]
    parts = pmap(work, tasks, jobs=a.jobs)
    rows = []
    for rec, (targets, out) in zip(owners, parts):
        for s in targets:
            who = next(x for r, x, t in events if r == rec and int(round(t * F.FS)) == s)
            other = "fast" if who == "v1" else "v1"
            near = lambda m: min((b for b in out[m]["bursts"] if abs(b["start"] - s) < NEAR), key=lambda b: abs(b["start"] - s),  # noqa: E731
                                 default=None)
            mine, theirs = near(who), near(other)
            calls = {m: [c for t, c in out[m]["calls"] if t == s] for m in ("v1", "fast")}
            rows.append({"recording": rec, "t_s": s / F.FS, "only_in": who, "burst": _brief(mine), "other_nearest": _brief(theirs),
                         "other_dt_ms": None if theirs is None else (theirs["start"] - s) / F.FS * 1e3, "search_calls": calls})
            print(rec, round(s / F.FS, 3), who, "other:", None if theirs is None else (round((theirs["start"] - s) / F.FS * 1e3, 2),
                                                                                         theirs["hdr_ok"]), flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "misses.json").write_text(json.dumps(rows, indent=1, default=float))
    print("wrote", a.out / "misses.json")


if __name__ == "__main__":
    main()
