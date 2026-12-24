# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0039 item 4: what does the sample-clock search of the payload stage (analysis.rx_v1.sample_clock) buy, and what would cheaper rules cost?

    python3 sim/sclock_study.py [--bursts 100] [--sizes 250,1000,2000] [--modes ...] [--rates ...] [--ppm 0,10,25,50] [--snr-deltas 1,3]
                                [--direct-skip] [--jobs N] [--out analysis/results/sclock_20261030]

Signal model as sim/precision_study.py (226.4 kS/s, unit-variance white noise, SNR in 34 kHz, 0.03 s padding, one v1 burst) with
 - a payload of 250 / 1000 / 2000 user bytes (frame v1 allows up to 16 codewords = 7936 user bytes; 250 B is the 1-codeword case),
 - the receiver sample-clock offset applied to the noise-free burst by resampling: the burst s[k] is evaluated at the positions
   k / (1 + eps), eps = ppm * 1e-6, with a cubic spline (the burst is oversampled 6.7x, interpolation error << -60 dB), anchored at the
   first sample; eps > 0 = receiver clock fast, the symbol spacing seen by the receiver is sp * (1 + eps) samples (the convention of
   rx_v1.sample_clock); noise is added afterwards, the carrier offset is random uniform in +-5 kHz (a 50 ppm scaling of it is < 0.3 Hz),
 - SNR = real 10 % threshold of the mode/rate (sim/real_thresholds.json) + 1 dB and + 3 dB.
Every cell (size, rate, mode, snr, ppm) uses the same noise, carrier offset and payload for all offsets and all variants (paired).

Variants (monkeypatches of analysis.rx_v1 inside the worker, defaults untouched):
  full    today's grid: +-90 ppm, step 15 (13 equalizer-trained points), parabolic refinement; skipped below 30 pilots
  none    no search (SFO_TRACK False): eps = 0
  coarse5 5 points, +-60 ppm step 30, same refinement
  skip8   skip the search (eps = 0) when burst duration * 50 ppm < 1/8 symbol, i.e. N_symbols < 2500, else full
  skip4   the same with 1/4 symbol (N_symbols < 5000)
  skip20  (derived afterwards, add_rules) 1/20 symbol (N_symbols < 1000), else full;  skip20+coarse5: 1/20 symbol, else coarse5
N_symbols = training + payload symbols of the burst (a ppm drift of N * 50e-6 symbols over the burst). skip8 / skip4 are, per burst, bit
exactly `none` or `full` (the rule depends on the burst only), so by default they are derived from those two (outcome, CPU, trainings);
--direct-skip decodes them for real (check).
Per burst and variant: outcome digest (header fields + payload bits + codeword flags), CPU seconds of payload_stage (time.process_time) and
the number of EQ.train calls inside it.
"""
import argparse
import gzip
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicSpline

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import rx_v1, rx_v1_eq as EQ  # noqa: E402
from modem import fec  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import impulse_sim as IS  # noqa: E402

MODES = ("QPSK 1/2", "16-QAM 3/4", "64-QAM 5/6")
MAX_PPM = 50.0
SKIP = {"skip8": 1 / 8, "skip4": 1 / 4}
BASE_VARIANTS = ("full", "none", "coarse5")
DEFAULTS = {"SFO_TRACK": rx_v1.SFO_TRACK, "SFO_RANGE": rx_v1.SFO_RANGE, "SFO_STEP": rx_v1.SFO_STEP}


def n_symbols(size, mode):
    """Training + payload symbols (data + pilots) of a burst of `size` user bytes in `mode`."""
    md = fec.mode(mode)
    lay = F.payload_layout(F.payload_length(size), md)
    return F.TRAIN_LEN + len(F.pilot_mask(lay["n_data"]))


def skip_grid(size, mode, frac):
    return n_symbols(size, mode) * MAX_PPM * 1e-6 < frac


def burst(size, mode, rate, seq):
    h = F.Header(type=F.TYPE_DATA, source=F.CALLSIGN, dest=F.BROADCAST, seq=seq)
    x, _ = F.build_burst(h, F.test_payload(seq, size), fec.mode(mode)["id"], F.PAYLOAD_RATES[F.RATE_LABELS.index(rate)], None, 4)
    return x / np.sqrt(np.mean(np.abs(x) ** 2))


def warp(s, ppm):
    """s evaluated at k / (1 + ppm 1e-6): receiver clock fast by ppm."""
    if ppm == 0:
        return s
    k = np.arange(len(s))
    return CubicSpline(k, s)(np.minimum(k / (1 + ppm * 1e-6), len(s) - 1))


def signal(cell, seed):
    rng = np.random.default_rng(seed)
    seq = int(rng.integers(0, 0x10000))
    cfo = rng.uniform(-5e3, 5e3)
    s = warp(burst(cell["size"], cell["mode"], cell["rate"], seq), cell["ppm"])
    pad = int(IS.PAD_S * F.FS)
    n = max(len(s) + 2 * pad, int(IS.CTX_S * F.FS))
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x[pad:pad + len(s)] += np.sqrt(10 ** (cell["snr_db"] / 10) * IS.NOISE34) * s * np.exp(2j * np.pi * cfo * np.arange(len(s)) / F.FS)
    return x, seq


def outcome(bursts, seq):
    for b in bursts:
        if b["hdr_ok"] and b["header"].seq == seq:
            pay = b.get("payload")
            bits = b"" if pay is None else bytes(pay)
            return bool(b["pay_ok"]), hashlib.sha1(repr(b["header"]).encode() + bits + repr(b.get("cw_ok")).encode()).hexdigest()[:12]
    return False, "none"


class Meter:
    """Wraps rx_v1.payload_stage: CPU seconds and EQ.train calls inside it."""
    def __init__(self):
        self.cpu, self.trains = 0.0, 0
        self.ps, self.tr = rx_v1.payload_stage, EQ.train

    def __enter__(self):
        def train(*a, **k):
            self.trains += 1
            return self.tr(*a, **k)

        def stage(*a, **k):
            t = time.process_time()
            try:
                return self.ps(*a, **k)
            finally:
                self.cpu += time.process_time() - t
        EQ.train, rx_v1.payload_stage = train, stage
        return self

    def __exit__(self, *e):
        EQ.train, rx_v1.payload_stage = self.tr, self.ps


def configure(v, cell):
    rx_v1.SFO_TRACK, rx_v1.SFO_RANGE, rx_v1.SFO_STEP = DEFAULTS["SFO_TRACK"], DEFAULTS["SFO_RANGE"], DEFAULTS["SFO_STEP"]
    if v == "none" or (v in SKIP and skip_grid(cell["size"], cell["mode"], SKIP[v])):
        rx_v1.SFO_TRACK = False
    elif v == "coarse5":
        rx_v1.SFO_RANGE, rx_v1.SFO_STEP = 60.0, 30.0


def one(task):
    cell, seed, names = task
    x, seq = signal(cell, seed)
    res = {}
    try:
        for v in names:
            configure(v, cell)
            with Meter() as m:
                ok, dig = outcome(rx_v1.receive(x), seq)
            res[v] = (ok, dig, m.cpu, m.trains)
    finally:
        configure("full", cell)
    return res


def derive(res, cell):
    for v, f in SKIP.items():
        if v not in res:
            res[v] = res["none" if skip_grid(cell["size"], cell["mode"], f) else "full"]
    return res


RULES = {"skip20": (0.05, "full"), "skip20+coarse5": (0.05, "coarse5")}   # derived afterwards from the stored rows: skip below 1/20 symbol, else full / coarse5


def add_rules(rows):
    """Rows of the rule variants RULES, copied per cell from `none` (grid skipped) or the named variant (the rule depends on the burst only)."""
    by = {(x["size"], x["rate"], x["mode"], x["delta_db"], x["ppm"], x["variant"]): x for x in rows}
    new = []
    for x in rows:
        if x["variant"] != "full":
            continue
        for name, (frac, other) in RULES.items():
            src = by[(x["size"], x["rate"], x["mode"], x["delta_db"], x["ppm"], "none" if skip_grid(x["size"], x["mode"], frac) else other)]
            new.append(src | {"variant": name})
    return [x for x in rows if x["variant"] not in RULES] + new


def paired(a, b):
    """Paired PER difference b - a from two 0/1 strings of ok flags: (diff, se, b_only_fail, a_only_fail)."""
    n = len(a)
    fa, fb = np.array([c == "0" for c in a]), np.array([c == "0" for c in b])
    x, y = int(np.sum(fb & ~fa)), int(np.sum(fa & ~fb))     # variant fails only / baseline fails only
    d = (x - y) / n
    se = np.sqrt(max(x + y - (x - y) ** 2 / n, 0)) / n
    return d, se, x, y


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bursts", type=int, default=100)
    ap.add_argument("--sizes", default="250,1000,2000")
    ap.add_argument("--modes", default=",".join(MODES))
    ap.add_argument("--rates", default=",".join(F.RATE_LABELS))
    ap.add_argument("--ppm", default="0,10,25,50", help="magnitudes; every nonzero value is run with both signs")
    ap.add_argument("--snr-deltas", default="1,3")
    ap.add_argument("--resummarize", action="store_true", help="re-derive the rule variants and rewrite summary.md from an existing results.json in --out")
    ap.add_argument("--direct-skip", action="store_true")
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "sclock_20261030")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.resummarize:
        res = json.loads(gzip.open(a.out / "results.json.gz", "rt").read())
        res["cells"] = add_rules(res["cells"])
        res["variants"] = list(dict.fromkeys(x["variant"] for x in res["cells"]))
        gzip.open(a.out / "results.json.gz", "wt").write(json.dumps(res))
        summarize(res, a.out / "summary.md")
        return
    names = list(BASE_VARIANTS) + (list(SKIP) if a.direct_skip else [])
    thr = {(m, r): IS.threshold_db(m, r, real=True) for m in a.modes.split(",") for r in a.rates.split(",")}
    mags = [float(p) for p in a.ppm.split(",")]
    ppms = sorted({s * p for p in mags for s in ((1, -1) if p else (1,))})
    groups = []    # one group = same noise for all ppm
    for size in map(int, a.sizes.split(",")):
        for r in a.rates.split(","):
            for m in a.modes.split(","):
                for d in map(float, a.snr_deltas.split(",")):
                    groups.append((size, r, m, d))
    tasks, cells = [], []
    for gi, (size, r, m, d) in enumerate(groups):
        seeds = spawn_seeds(3900 + gi, a.bursts)
        for p in ppms:
            c = {"size": size, "rate": r, "mode": m, "delta_db": d, "snr_db": thr[(m, r)] + d, "ppm": p, "n_symbols": n_symbols(size, m)}
            cells.append(c)
            tasks += [(c, s, names) for s in seeds]
    t0 = time.time()
    out = pmap(one, tasks, jobs=a.jobs, chunksize=2)
    nb = a.bursts
    rows = []
    for k, c in enumerate(cells):
        rs = [derive(r, c) for r in out[k * nb:(k + 1) * nb]]
        allv = list(rs[0])
        base_ok = "".join("1" if r["full"][0] else "0" for r in rs)
        for v in allv:
            ok = "".join("1" if r[v][0] else "0" for r in rs)
            d, se, x, y = paired(base_ok, ok)
            rows.append(c | {"variant": v, "bursts": nb, "per": 1 - ok.count("1") / nb, "ok": ok, "d_vs_full": d, "d_se": se, "worse_than_full": x, "better_than_full": y,
                             "differs": sum(r[v][1] != r["full"][1] for r in rs) / nb, "cpu_s": sum(r[v][2] for r in rs) / nb,
                             "trains": sum(r[v][3] for r in rs) / nb})
    rows = add_rules(rows)
    res = {"bursts": nb, "sizes": a.sizes, "ppm": ppms, "elapsed_s": time.time() - t0, "variants": list(rows and dict.fromkeys(r["variant"] for r in rows)), "cells": rows}
    gzip.open(a.out / "results.json.gz", "wt").write(json.dumps(res))
    summarize(res, a.out / "summary.md")
    print("wrote", a.out)


def pooled(rows, v, sel):
    """Pool the cells of variant v selected by sel: (PER, PER full, diff, se, worse, better, differs, cpu, trains, cpu full, trains full)."""
    r = [x for x in rows if x["variant"] == v and sel(x)]
    f = {(x["size"], x["rate"], x["mode"], x["delta_db"], x["ppm"]): x for x in rows if x["variant"] == "full"}
    n = sum(x["bursts"] for x in r)
    if not n:
        return None
    base = [f[(x["size"], x["rate"], x["mode"], x["delta_db"], x["ppm"])] for x in r]
    worse, better = sum(x["worse_than_full"] for x in r), sum(x["better_than_full"] for x in r)
    d = (worse - better) / n
    se = np.sqrt(max(worse + better - (worse - better) ** 2 / n, 0)) / n
    return {"n": n, "per": sum(x["per"] * x["bursts"] for x in r) / n, "per_full": sum(x["per"] * x["bursts"] for x in base) / n, "d": d, "se": se,
            "worse": worse, "better": better, "differs": sum(x["differs"] * x["bursts"] for x in r) / n,
            "cpu": sum(x["cpu_s"] for x in r) / len(r), "trains": sum(x["trains"] for x in r) / len(r),
            "cpu_full": sum(x["cpu_s"] for x in base) / len(r), "trains_full": sum(x["trains"] for x in base) / len(r)}


def fmt(p):
    return (f"{100 * p['per']:.1f} | {100 * p['d']:+.2f} +- {196 * p['se']:.2f} | {p['worse']}/{p['better']} | {100 * p['differs']:.1f} | "
            f"{p['cpu']:.3f} | {p['trains']:.1f}")


def summarize(res, path):
    rows, names = res["cells"], [v for v in res["variants"] if v != "full"]
    L = ["# Sample-clock search study (task 0039 item 4)", "",
         f"{res['bursts']} bursts per cell; SNR = real 10 % threshold + 1 dB and + 3 dB pooled; ppm in {res['ppm']}; paired against `full` (today).",
         "PER in %, diff = PER(variant) - PER(full) in %-points with 95 % CI (paired, +-1.96 se), worse/better = bursts failing only in the variant / only in full, "
         "differs = fraction of bursts with a different decoded result (digest), cpu = payload-stage CPU seconds per burst, trains = equalizer trainings per burst.", ""]
    keys = [("size", "size [B]"), ("rate", "rate"), ("mode", "mode")]
    groupings = [("By offset |ppm|", lambda x, p: abs(x["ppm"]) == p, sorted({abs(p) for p in res["ppm"]})),
                 ("By payload size", lambda x, p: x["size"] == p, sorted({x["size"] for x in rows})),
                 ("By rate", lambda x, p: x["rate"] == p, list(dict.fromkeys(x["rate"] for x in rows))),
                 ("By mode", lambda x, p: x["mode"] == p, list(dict.fromkeys(x["mode"] for x in rows)))]
    for title, f, vals in groupings:
        L += [f"## {title}", "", "| group | variant | PER | diff (pp) | worse/better | differs % | cpu s | trains |", "|---|---|---|---|---|---|---|---|"]
        for g in vals:
            for v in ["full"] + names:
                p = pooled(rows, v, lambda x, g=g: f(x, g))
                if p:
                    L.append(f"| {g} | {v} | {fmt(p)} |")
        L.append("")
    L += ["## Per cell (size, rate, mode) at |ppm| = 50 and at 0, both SNRs pooled", "",
          "| size | rate | mode | N sym | ppm | variant | PER | diff (pp) | worse/better | differs % | cpu s | trains |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for size in sorted({x["size"] for x in rows}):
        for r in dict.fromkeys(x["rate"] for x in rows):
            for m in dict.fromkeys(x["mode"] for x in rows):
                for pp in (0, 50):
                    for v in ["full"] + names:
                        p = pooled(rows, v, lambda x: (x["size"], x["rate"], x["mode"]) == (size, r, m) and abs(x["ppm"]) == pp)
                        if p:
                            L.append(f"| {size} | {r} | {m} | {n_symbols(size, m)} | {'+-' if pp else ''}{pp} | {v} | {fmt(p)} |")
    path.write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
