# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0039 item 2: latency of the burst search (ranking window of search v2) for ACK and data bursts, paired against v1.

    python3 sim/search_latency.py [--bursts 100] [--variants fast,fast:after18,fast:prog] [--jobs N] [--out DIR]

A streaming receiver can decide only when the samples it needs have arrived. Per burst (noise before it, CFO uniform in +-13 kHz) and
variant, the input is cut at burst start + L and L is searched (bisection, 0.1 ms resolution) for the shortest cut at which
(a) the search returns a candidate within 2 base symbols of the true preamble start ("search") and (b) the receiver decodes the header
of that burst ("header"). Windows that a streaming implementation has to wait for are strict here: search v2 ranks only with its full
window after the edge (rank_hypotheses is not allowed to shorten it at the cut). Latencies are given from the burst start and from the
end of the header (preamble + header block, 36.75 ms: the end of an ACK burst). Processing time is not included (bench timings:
docs/test-plan.md, task 0034). Bursts: header-only ACK at Es/N0 3 / 6 / 15 dB (base rate), QPSK 1/2 at 7.08k and 64-QAM 5/6 at 28.3k
at their real threshold + 1 and + 10 dB (sim/impulse_sim.threshold_db(real=True)).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import rx_v1, rx_v1_search as V, rx_v1_sync as S  # noqa: E402
from modem import fec  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import impulse_sim as IS  # noqa: E402
import search_study as SS  # noqa: E402

PAD_S = 0.06
HEADER_END_S = S.HEADER_TOTAL * F.BASE_SPS / F.FS     # preamble + header block (36.75 ms)
RES = int(1e-4 * F.FS)
_DETECT_V1 = SS._DETECT_V1
_RANK = V.rank_hypotheses


def strict_rank(z, z0, e, after=None, before=None):
    after = V.RANK_AFTER if after is None else after
    if e - z0 + after > len(z):
        return None
    return _RANK(z, z0, e, after, before)


def cells():
    es2snr = lambda es: es - 10 * np.log10(34e3 / F.BASE_RATE)  # noqa: E731  (Es/N0 at the base rate -> SNR in 34 kHz)
    out = [{"kind": "ack", "label": f"ACK Es/N0 {es:g} dB", "snr_db": es2snr(es)} for es in (3.0, 6.0, 15.0)]
    for mode, rate in (("QPSK 1/2", "7.08k"), ("64-QAM 5/6", "28.3k")):
        th = IS.threshold_db(mode, rate, real=True)
        out += [{"kind": "data", "mode": mode, "rate": rate, "label": f"{mode} {rate} thr+{d:g}", "snr_db": th + d} for d in (1.0, 10.0)]
    return out


def burst(cell, rng):
    seq = int(rng.integers(0, 0x10000))
    if cell["kind"] == "ack":
        h = F.Header(type=F.TYPE_ACK, source=F.CALLSIGN, dest=F.BROADCAST, seq=seq)
        x, _ = F.build_burst(h, None, None, F.BASE_RATE, None, 4)
        x = x / np.sqrt(np.mean(np.abs(x) ** 2))
    else:
        x = IS.wanted(cell["mode"], cell["rate"], seq)
    return x


def run_variant(v, y, start, n0_true):
    """(search latency, header latency) in samples after the burst start; None if never within the input."""
    kw = dict(SS.VARIANTS[v])
    method = kw.pop("method")

    def det(yy, *a, **k):
        return _DETECT_V1(yy, method="v1") if method == "v1" else V.detect(yy, **kw)

    def found(L):
        c = det(y[:start + L])
        return any(abs(g["cells"][0]["n0"] - n0_true) <= 2 * F.BASE_SPS for g in c)

    def decoded(L):
        S.detect = det
        try:
            bs = rx_v1.receive(y[:start + L])
        finally:
            S.detect = _DETECT_V1
        return any(b["hdr_ok"] and abs(b["start"] - n0_true) <= 2 * F.BASE_SPS for b in bs)

    out = []
    for pred in (found, decoded):
        hi = len(y) - start
        if not pred(hi):
            out.append(None)
            continue
        lo = 0
        while hi - lo > RES:
            mid = (lo + hi) // 2
            if pred(mid):
                hi = mid
            else:
                lo = mid
        out.append(hi)
    return out


def one(task):
    cell, seed, variants = task
    V.rank_hypotheses = strict_rank
    rng = np.random.default_rng(seed)
    s = burst(cell, rng)
    cfo = rng.uniform(-13e3, 13e3)
    pad = int(PAD_S * F.FS)
    n = len(s) + 2 * pad
    y = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    y[pad:pad + len(s)] += np.sqrt(10 ** (cell["snr_db"] / 10) * IS.NOISE34) * s * np.exp(2j * np.pi * cfo * np.arange(len(s)) / F.FS)
    res = {"cfo": cfo}
    for v in variants:
        res[v] = run_variant(v, y, pad, pad + S.RRC_DELAY)
    return res


def summary(rows, v, k):
    vals = np.array([r[v][k] for r in rows if r[v][k] is not None], float) / F.FS * 1e3
    if not len(vals):
        return {"n": 0}
    return {"n": int(len(vals)), "found_frac": len(vals) / len(rows), "median_ms": float(np.median(vals)),
            "p90_ms": float(np.percentile(vals, 90)), "max_ms": float(vals.max()),
            "median_after_header_end_ms": float(np.median(vals) - HEADER_END_S * 1e3),
            "p90_after_header_end_ms": float(np.percentile(vals, 90) - HEADER_END_S * 1e3)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bursts", type=int, default=100)
    ap.add_argument("--variants", default="fast,fast:after18,fast:prog")
    ap.add_argument("--seed", type=int, default=39)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "search_v2_latency_20261030")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    variants = ["v1"] + [v for v in a.variants.split(",") if v != "v1"]
    cs = cells()
    seeds = spawn_seeds(a.seed, len(cs) * a.bursts)
    tasks = [(c, seeds[i * a.bursts + j], variants) for i, c in enumerate(cs) for j in range(a.bursts)]
    rows = pmap(one, tasks, jobs=a.jobs)
    res = {"bursts": a.bursts, "variants": {v: SS.VARIANTS[v] for v in variants}, "header_end_ms": HEADER_END_S * 1e3, "cells": []}
    for i, c in enumerate(cs):
        rr = rows[i * a.bursts:(i + 1) * a.bursts]
        res["cells"].append({"cell": c, **{v: {"search": summary(rr, v, 0), "header": summary(rr, v, 1)} for v in variants}})
        print(c["label"], {v: (round(res["cells"][-1][v]["header"].get("median_ms", float("nan")), 2),
                               round(res["cells"][-1][v]["header"].get("p90_ms", float("nan")), 2)) for v in variants}, flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "latency.json").write_text(json.dumps(res, indent=1))
    print("wrote", a.out / "latency.json")


if __name__ == "__main__":
    main()
