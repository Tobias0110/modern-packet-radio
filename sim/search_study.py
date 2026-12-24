# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0036 item 3: burst search v2 (analysis.rx_v1_search, detect(method="fast")) against today's search, paired.

    python3 sim/search_study.py --part per    [--bursts 200] [--combos all|base4] [--variants fast,...] [--jobs N] [--out DIR]
    python3 sim/search_study.py --part lowsnr [--bursts 400]      (c: base mode QPSK 1/2 at 7.08k near and below its threshold)
    python3 sim/search_study.py --part false  [--seconds 30]      (d: false candidates on noise and the interference set)
    python3 sim/search_study.py --part stream                     (e: back-to-back ladder bursts with 20 ms gaps, overlapping bursts)

Signal model as sim/precision_study.py (226.4 kS/s, unit-variance white noise, one 250-byte v1 burst in 0.25 s, SNR in 34 kHz), with the
carrier offset drawn from -13..+13 kHz: half of the bursts uniform, half on the borders of the CFO cells of today's search (+-1.5, 4.5,
7.5, 10.5 kHz) and at +-13 kHz, +-30 Hz. Every burst is decoded by every variant (paired); acs_sim.own_loss gives the SNR at 10 % PER
and its difference to v1 with a paired bootstrap. Per burst and variant also the estimate errors: detect() (first cell: n0 - true
preamble start, cfo - true) and the receiver's refine output of the decoded burst (start_f, cfo_hz).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import channel_filter as CF, impulse_blanker as B, rx_v1, rx_v1_search as V, rx_v1_sync as S  # noqa: E402
from modem import fec  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import acs_sim as A  # noqa: E402
import impulse_sim as IS  # noqa: E402
import precision_study as P  # noqa: E402

DELTAS = (-1.0, -0.5, 0.0, 0.5, 1.0)
BORDERS = (1.5e3, 4.5e3, 7.5e3, 10.5e3, 13e3)
VARIANTS = {"v1": {"method": "v1"}, "fast": {"method": "fast"},
            "fast:k3": {"method": "fast", "top_k": 3}, "fast:nfft256": {"method": "fast", "nfft": 256},
            "fast:fine6": {"method": "fast", "n_fine": 6}, "fast:fine6+nfft256": {"method": "fast", "n_fine": 6, "nfft": 256},
            # task 0039 item 2: ranking window 18 ms after the edge; progressive ranking (9 ms first, accept at coarse rho 0.5)
            "fast:after18": {"method": "fast", "rank_after": 1024}, "fast:prog": {"method": "fast", "progressive": (512, 0.5)}}
TRUE_N0 = S.RRC_DELAY                      # preamble symbol 0 peaks RRC_DELAY samples after the burst start
_DETECT_V1 = S.detect


def candidates(y, v):
    kw = dict(VARIANTS[v])
    if kw.pop("method") == "v1":
        return _DETECT_V1(y, method="v1")
    return V.detect(y, **kw)


def receive(y, v):
    """rx_v1.receive with the candidates of variant v."""
    orig = S.detect
    S.detect = lambda yy, **k: candidates(yy, v)
    try:
        return rx_v1.receive(y)
    finally:
        S.detect = orig


def draw_cfo(rng):
    if rng.random() < 0.5:
        return float(rng.uniform(-13e3, 13e3))
    return float(rng.choice((-1, 1)) * rng.choice(BORDERS) + rng.uniform(-30, 30))


def signal(cell, seed):
    rng = np.random.default_rng(seed)
    seq = int(rng.integers(0, 0x10000))
    s = IS.wanted(cell["mode"], cell["rate"], seq)
    cfo = draw_cfo(rng) if "cfo" not in cell else cell["cfo"]
    pad = int(IS.PAD_S * F.FS)
    n = max(len(s) + 2 * pad, int(IS.CTX_S * F.FS))
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x[pad:pad + len(s)] += np.sqrt(10 ** (cell["snr_db"] / 10) * IS.NOISE34) * s * np.exp(2j * np.pi * cfo * np.arange(len(s)) / F.FS)
    return x, seq, pad + TRUE_N0, cfo


def one(task):
    cell, seed, names = task
    x, seq, n0, cfo = signal(cell, seed)
    res = {"cfo": cfo}
    for v in names:
        c = candidates(x, v)
        near = [g for g in c if any(abs(cc["n0"] - n0) <= 2 * F.BASE_SPS for cc in g["cells"])]
        det = None if not near else (near[0]["cells"][0]["n0"] - n0, near[0]["cells"][0]["cfo_hz"] - cfo, near[0]["cells"][0]["rho"])
        bs = receive(x, v)
        ok, dig = P.outcome(bs, seq)
        ref = next(((b["start_f"] - n0, b["cfo_hz"] - cfo) for b in bs if b["hdr_ok"] and b["header"].seq == seq), None)
        res[v] = {"ok": ok, "d": dig, "det": det, "ref": ref, "n_cand": len(c), "hdr": ref is not None}
    return res


def run(cells, nb, jobs, seed, names):
    tasks = [(c, s, names) for c in cells for s in spawn_seeds(seed + c["seed_idx"], nb)]
    out = pmap(one, tasks, jobs=jobs, chunksize=4)
    rows = []
    for k, c in enumerate(cells):
        rs = out[k * nb:(k + 1) * nb]
        for v in names:
            rows.append(c | {"variant": v, "bursts": nb, "per": 1 - sum(r[v]["ok"] for r in rs) / nb,
                             "ok": "".join("1" if r[v]["ok"] else "0" for r in rs),
                             "same": "".join("1" if r[v]["d"] == r["v1"]["d"] else "0" for r in rs),
                             "hdr": "".join("1" if r[v]["hdr"] else "0" for r in rs),
                             "det": "".join("1" if r[v]["det"] else "0" for r in rs),
                             "cfo": [round(r["cfo"]) for r in rs],
                             "det_err": [r[v]["det"] for r in rs], "ref_err": [r[v]["ref"] for r in rs]})
    return rows


def err_stats(rows, names):
    """Per variant: distributions of the detect and refine estimate errors (bursts found by every variant, paired)."""
    out = {}
    for v in names:
        dn, dc, rn, rc = [], [], [], []
        for r in (x for x in rows if x["variant"] == v):
            base = next(x for x in rows if x["variant"] == "v1" and x["mode"] == r["mode"] and x["rate"] == r["rate"] and x["snr_db"] == r["snr_db"])
            for a, b, ra, rb in zip(r["det_err"], base["det_err"], r["ref_err"], base["ref_err"]):
                if a and b:
                    dn.append(a[0]); dc.append(a[1])
                if ra and rb:
                    rn.append(ra[0]); rc.append(ra[1])
        q = lambda a: {"n": len(a), "mean": float(np.mean(a)), "std": float(np.std(a)), "p01": float(np.percentile(a, 1)),   # noqa: E731
                       "p99": float(np.percentile(a, 99)), "max_abs": float(np.max(np.abs(a)))} if a else None
        out[v] = {"detect_n0_samples": q(dn), "detect_cfo_hz": q(dc), "refine_start_samples": q(rn), "refine_cfo_hz": q(rc)}
    return out


def det_stats(rows, names):
    out = {}
    for v in names:
        rr = [r for r in rows if r["variant"] == v]
        n = sum(len(r["det"]) for r in rr)
        out[v] = {"bursts": n, "detected": sum(r["det"].count("1") for r in rr), "header_ok": sum(r["hdr"].count("1") for r in rr),
                  "payload_ok": sum(r["ok"].count("1") for r in rr)}
    return out


def main_per(a, names):
    thr = A.real_thresholds()
    combos = [(m, r) for r in F.RATE_LABELS for m in (md["name"] for md in fec.MODES)]
    if a.combos == "base4":
        keep = {"QPSK 1/2", "16-QAM 1/2", "16-QAM 3/4", "64-QAM 5/6"}
        combos = [(m, r) for m, r in combos if m in keep]
    cells = [{"mode": m, "rate": r, "delta_db": d, "snr_db": thr[(m, r)] + d, "seed_idx": ci * len(DELTAS) + di}
             for ci, (m, r) in enumerate(combos) for di, d in enumerate(DELTAS)]
    rows = run(cells, a.bursts, a.jobs, 3600, names)
    fits = A.own_loss(rows, a.bursts, base="v1")
    summ = {}
    for v in names:
        f = [x for x in fits if x["variant"] == v]
        d = np.array([x["d_vs_base"] for x in f])
        w = f[int(np.argmax(d))]
        summ[v] = {"mean_db": float(d.mean()), "max_db": float(d.max()), "min_db": float(d.min()), "worst": f"{w['mode']}@{w['rate']}",
                   "worst_se_db": w["d_se"], "combos_above_0.1db": int(sum(x["d_vs_base"] > 0.1 for x in f)),
                   "combos_above_2se": int(sum(x["d_vs_base"] > 2 * x["d_se"] for x in f))}
    return {"bursts": a.bursts, "deltas_db": DELTAS, "summary": summ, "errors": err_stats(rows, names), "detection": det_stats(rows, names),
            "fits": fits, "cells": [{k: v for k, v in r.items() if k not in ("det_err", "ref_err", "cfo")} for r in rows]}, rows


def main_lowsnr(a, names):
    thr = A.real_thresholds()[("QPSK 1/2", "7.08k")]
    cells = [{"mode": "QPSK 1/2", "rate": "7.08k", "delta_db": d, "snr_db": thr + d, "seed_idx": 500 + i}
             for i, d in enumerate((-8.0, -7.0, -6.0, -5.0, -4.0, -3.0, -2.0, -1.0, 0.0))]
    rows = run(cells, a.bursts, a.jobs, 3700, names)
    tab = []
    for c in cells:
        base = next(r for r in rows if r["variant"] == "v1" and r["delta_db"] == c["delta_db"])
        for v in names:
            r = next(r for r in rows if r["variant"] == v and r["delta_db"] == c["delta_db"])
            tab.append({"delta_db": c["delta_db"], "snr_db": c["snr_db"], "variant": v, "p_detect": r["det"].count("1") / a.bursts,
                        "p_header": r["hdr"].count("1") / a.bursts, "p_payload": r["ok"].count("1") / a.bursts,
                        "detect_lost_vs_v1": sum(x == "1" and y == "0" for x, y in zip(base["det"], r["det"])),
                        "detect_won_vs_v1": sum(x == "0" and y == "1" for x, y in zip(base["det"], r["det"]))})
    return {"bursts": a.bursts, "threshold_db": thr, "table": tab, "errors": err_stats(rows, names)}, rows


def false_one(task):
    spec, seed, names, seconds = task
    rng = np.random.default_rng(seed)
    n = int(seconds * F.FS)
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    p_ref = 10 ** (spec["ref_snr_db"] / 10) * IS.NOISE34
    x += IS.interferer(spec.get("interf", ()), n, rng, p_ref)
    if spec.get("imp_rate", 0) > 0:
        lib = IS.library()
        t = rng.uniform(0, F.FS / spec["imp_rate"])
        while t < n:
            c, snip = int(t), lib[int(rng.integers(len(lib)))]
            h = len(snip) // 2
            if h <= c < n - h:
                x[c - h:c + h] += snip
            t += F.FS / spec["imp_rate"] * (1 + rng.uniform(-0.05, 0.05))
    if spec.get("blanker"):
        ev, _ = B.detect(x, F.FS, 0.0)
        x, _ = B.apply(x, ev, "blank")
    x = CF.apply(x, CF.taps())
    res = {}
    for v in names:
        V.OPS.clear()
        res[v] = {"cands": len(candidates(x, v)), "edges": len(S.energy_steps(x)) if v == "v1" else V.OPS.get("edges", 0),
                  "fft_points": V.OPS.get("fft_points", 0)}
    return res


FALSE_SET = ([{"name": "noise"}]
             + [{"name": f"v1nb{int(o / 1e3):+d}k@{lv}", "interf": (("v1", o, lv),)} for o in (-40e3, 40e3, -60e3, 60e3) for lv in (20, 30)]
             + [{"name": f"{k}{o / 1e3:g}k@{lv}", "interf": ((k, o, lv),)} for k, o in (("fm", 12.5e3), ("fm", 25e3), ("afsk", 25e3)) for lv in (20, 30)]
             + [{"name": f"cw{o / 1e3:g}k@{lv}", "interf": (("cw", o, lv),)} for o in (2e3, 12.5e3, 30e3) for lv in (0, 30)]
             + [{"name": f"imp{r}" + ("+blank" if bl else ""), "imp_rate": r, "blanker": bl} for r in (22, 75) for bl in (False, True)])


def main_false(a, names):
    specs = [s | {"ref_snr_db": 5.0} for s in FALSE_SET]
    tasks = [(s, sd, names, a.seconds) for k, s in enumerate(specs) for sd in spawn_seeds(3800 + k, a.chunks)]
    out = pmap(false_one, tasks, jobs=a.jobs, chunksize=1)
    res = []
    for k, s in enumerate(specs):
        rs = out[k * a.chunks:(k + 1) * a.chunks]
        sec = a.seconds * a.chunks
        row = {"name": s["name"], "seconds": sec}
        for v in names:
            row[v] = {"false_cand_per_s": sum(r[v]["cands"] for r in rs) / sec, "edges_per_s": sum(r[v]["edges"] for r in rs) / sec,
                      "fft_points_per_s": sum(r[v]["fft_points"] for r in rs) / sec if v != "v1" else None}
        res.append(row)
    return {"seconds_per_case": a.seconds * a.chunks, "ref_snr_db": 5.0, "note": "interferer levels relative to a wanted signal at 5 dB SNR34; channel filter on; no wanted burst", "cases": res}, None


def stream_one(task):
    kind, seed, names, snr = task
    rng = np.random.default_rng(seed)
    bursts, gap = [], int(0.02 * F.FS)
    if kind == "ladder":
        seqs = list(range(30))
        sig = []
        for i, sq in enumerate(seqs):
            sig.append(IS.wanted(("QPSK 1/2", "16-QAM 3/4", "64-QAM 3/4")[i % 3], F.RATE_LABELS[(i // 3) % 3], sq))
            sig.append(np.zeros(gap))
        s = np.concatenate(sig)
        cfo = float(rng.uniform(-5e3, 5e3))
        pad = int(0.03 * F.FS)
        x = (rng.standard_normal(len(s) + 2 * pad) + 1j * rng.standard_normal(len(s) + 2 * pad)) / np.sqrt(2)
        x[pad:pad + len(s)] += np.sqrt(10 ** (snr / 10) * IS.NOISE34) * s * np.exp(2j * np.pi * cfo * np.arange(len(s)) / F.FS)
    else:   # overlap: burst B starts inside burst A (different CFO, B 6 dB stronger), plus a clean burst C after
        seqs = [1, 2, 3]
        a_ = IS.wanted("QPSK 1/2", "14.15k", 1)
        b_ = IS.wanted("QPSK 1/2", "14.15k", 2)
        c_ = IS.wanted("QPSK 1/2", "14.15k", 3)
        n = len(a_) + len(b_) + len(c_) + int(0.2 * F.FS)
        x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
        p = 10 ** (snr / 10) * IS.NOISE34
        ia, ib = int(0.03 * F.FS), int(0.03 * F.FS) + len(a_) // 2
        ic = ib + len(b_) + int(0.05 * F.FS)
        fa, fb = float(rng.uniform(-5e3, 5e3)), float(rng.uniform(-5e3, 5e3))
        x[ia:ia + len(a_)] += np.sqrt(p) * a_ * np.exp(2j * np.pi * fa * np.arange(len(a_)) / F.FS)
        x[ib:ib + len(b_)] += np.sqrt(4 * p) * b_ * np.exp(2j * np.pi * fb * np.arange(len(b_)) / F.FS)
        x[ic:ic + len(c_)] += np.sqrt(p) * c_ * np.exp(2j * np.pi * fa * np.arange(len(c_)) / F.FS)
    res = {}
    for v in names:
        bs = receive(x, v)
        got = {b["header"].seq: bool(b["pay_ok"]) for b in bs if b["hdr_ok"]}
        res[v] = {"hdr": [s_ in got for s_ in seqs], "pay": [got.get(s_, False) for s_ in seqs], "n_cand": len(candidates(x, v))}
    return res


def main_stream(a, names):
    out = {}
    for kind, snr in (("ladder", 15.0), ("ladder", 8.0), ("overlap", 10.0)):
        rs = pmap(stream_one, [(kind, s, names, snr) for s in spawn_seeds(3900 + int(snr), a.chunks)], jobs=a.jobs, chunksize=1)
        out[f"{kind}@{snr:g}"] = {v: {"bursts": sum(len(r[v]["hdr"]) for r in rs), "header_ok": sum(sum(r[v]["hdr"]) for r in rs),
                                      "payload_ok": sum(sum(r[v]["pay"]) for r in rs),
                                      "per_position_payload_ok": np.sum([r[v]["pay"] for r in rs], 0).tolist(),
                                      "same_as_v1": sum(r[v]["pay"] == r["v1"]["pay"] for r in rs), "runs": len(rs)} for v in names}
    return out, None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", default="per", choices=("per", "lowsnr", "false", "stream"))
    ap.add_argument("--bursts", type=int, default=200)
    ap.add_argument("--combos", default="all", choices=("all", "base4"))
    ap.add_argument("--variants", default="fast", help="comma-separated subset of VARIANTS besides v1")
    ap.add_argument("--seconds", type=float, default=10.0, help="false: seconds per chunk")
    ap.add_argument("--chunks", type=int, default=6, help="false / stream: chunks (runs) per case")
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "search_v2_20261030")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    names = ["v1"] + [v for v in a.variants.split(",") if v and v != "v1"]
    res, rows = {"per": main_per, "lowsnr": main_lowsnr, "false": main_false, "stream": main_stream}[a.part](a, names)
    res = {"variants": {v: VARIANTS[v] for v in names}, **res}
    (a.out / f"{a.part}.json").write_text(json.dumps(res, indent=1))
    if rows is not None:
        import gzip
        with gzip.open(a.out / f"{a.part}_rows.json.gz", "wt") as f:
            json.dump(rows, f)
    print(json.dumps({k: res[k] for k in res if k in ("summary", "detection", "errors", "table", "cases") or k.startswith(("ladder", "overlap"))}, indent=1)[:6000])
    print("wrote", a.out / f"{a.part}.json")


if __name__ == "__main__":
    main()
