# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Adjacent-channel selectivity of rx_v1 (task 0027 items 1-3): PER of a wanted v1 burst against an interferer level and offset.
    python3 sim/acs_sim.py --part 1|2|3|loss [--bursts 24] [--jobs N] [--out analysis/results/acs_20261027/part<P>.json]
Signal model at 226.4 kS/s, channel at 0 Hz, complex white noise of unit variance; wanted burst at SNR34 = AWGN threshold + 3 dB
(sim/impulse_sim.threshold_db); interferer (sim/interferers.py: cw, fm = FM voice with 3 kHz deviation, afsk = AFSK 1200 on FM,
v1 = a v1 neighbour with random ladder bursts) at `level` dB relative to the wanted signal's power, at `offset` Hz. Options per
variant:
  adc8     8-bit ADC as the RTL-SDR: noise at -44 dBFS RMS (noise-only recordings at TUNER 49.6), I and Q quantised to 256 levels
           and clipped at full scale. TOO PESSIMISTIC, not used for the results: at -44 dBFS the noise is 0.57 LSB per axis, the
           mid-rise quantiser acts almost like one bit and loses even 16/64-QAM at 7.08 k without any interferer, while the real
           dongle decodes them (Site A 2026-10-25/26; its small-signal behaviour is part of the measured noise figure)
  clip     the headroom of the ADC only: noise at -44 dBFS RMS, I and Q clipped at full scale, no quantisation
  pre      prefilter in front of the whole receiver: "ideal" (FFT brick wall at +-18 kHz) or "fir" (analysis.channel_filter)
  stage    only one stage sees the prefiltered signal: "edges" (S.energy_steps), "sync" (energy_steps, coherent_search, refine)
           or "demod" (header_stage, payload_stage); the others see the unfiltered signal
Result per cell: PER (header failures count as failures). Per curve (variant, interferer, offset, mode): the selectivity = the
interferer level at which the PER passes 10 %, log-linear between the grid levels (LEVELS); ">max" when it never does.
Parts: 1 = rx_v1 as it is (adc8 off; and on), 4 interferers x 16 offsets x 6 modes; 2 = where the limit comes from (cw and v1,
+20..+60 kHz, the variants above); 3 = the FIR prefilter on the part-1 matrix; loss = AWGN PER at the threshold with and without
the FIR (many bursts) for the cost on the wanted signal; loss2 the same 1-4 dB below the abstraction's threshold, where the real
receiver's PER curve is (the abstraction is about 1 dB pessimistic); clip = parts 1 and 3 with the ADC headroom model;
real (task 0029 item 3) = rx_v1 and fir at 25, 30, 40, 60 kHz with the wanted signal at the receiver's real AWGN threshold + 3 dB
(sim/real_threshold.py results) instead of the abstraction's.
Task 0031 item 3 / 4 (TX shaping, frame_v1.Shaping name syntax 'ramp=16,shape=hann2,span=24,beta=6'):
  tol      neighbour-channel tolerance: a v1 neighbour at +-40, +-60, +-80 kHz (--offsets, --sides), receiver rx_v1 with the channel filter
           ("fir"), wanted signal at its real threshold + 3 dB, levels --levels start:stop:step (default 20:110:10, then refined in 4
           steps inside the bracket of the 10 % crossing), --modes all (11 modes at 28.3 k and 7.08 k) or combos (the 6 of IS.COMBOS).
           Variants: "today" (no pedestal), "today+ped" (TX noise pedestal --ped-dbc, default 53: flat 53 dB below the in-band density
           to +-75 kHz around the neighbour, switched on with the bursts), "best" and "best+ped" with --shaping NAME for the neighbour (the
           wanted burst is as today). The neighbour is generated at 4 x 226.4 kS/s and decimated with a clean filter (no aliasing).
  ownloss  AWGN PER of the wanted burst built with each shaping variant (--variants 'today;span=16,beta=6;...' separated by ';'), rx_v1 as
           it is, at the real threshold + (-1, -0.5, 0, 0.5, 1) dB, same noise and payload in every variant (paired); the SNR at 10 % PER is
           the maximum-likelihood fit of a logistic curve to all points, its difference to "today" with a bootstrap standard error.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import channel_filter as CF, rx_v1, rx_v1_sync as S  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from modem import fec  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import impulse_sim as IS  # noqa: E402
import interferers as I  # noqa: E402

LEVELS = (-20, -10, 0, 10, 20, 30, 40, 50, 60, 70, 80)
OFFSETS = (20e3, 22.5e3, 25e3, 30e3, 40e3, 50e3, 60e3, 80e3)
KINDS = ("cw", "fm", "afsk", "v1")
NOISE_DBFS, IDEAL_HZ = -44.0, 18e3
GEN = {"cw": I.cw, "fm": I.fm_voice, "afsk": I.afsk1200, "v1": I.v1_neighbour}


def adc8(x, scale):
    """RTL-SDR-like 8-bit ADC: (u8 - 127.5) / 127.5 per axis, codes 0..255."""
    q = lambda v: (np.clip(np.floor(v * scale * 127.5 + 127.5), 0, 255) - 127.5) / 127.5 / scale   # noqa: E731
    return q(x.real) + 1j * q(x.imag)


def ideal(y):
    Y = np.fft.fft(y)
    Y[np.abs(np.fft.fftfreq(len(y), 1 / F.FS)) > IDEAL_HZ] = 0
    return np.fft.ifft(Y)


def decode(y, yf, stage, seq):
    """rx_v1.receive with one stage fed from the prefiltered signal yf (monkeypatched for this call only)."""
    saved = {}
    if stage in ("edges", "sync"):
        names = ["energy_steps"] + (["coherent_search", "refine"] if stage == "sync" else [])
        for nm in names:
            saved[(S, nm)] = getattr(S, nm)
            orig = saved[(S, nm)]
            setattr(S, nm, (lambda o: lambda _y, *a, **k: o(yf, *a, **k))(orig))
    if stage == "demod":
        for nm in ("header_stage", "payload_stage"):
            saved[(rx_v1, nm)] = getattr(rx_v1, nm)
            setattr(rx_v1, nm, (lambda o: lambda _y, *a, **k: o(yf, *a, **k))(saved[(rx_v1, nm)]))
    try:
        bs = rx_v1.receive(yf if stage == "all" else y)
    finally:
        for (mod, nm), f in saved.items():
            setattr(mod, nm, f)
    return any(b["hdr_ok"] and b["header"].seq == seq and b["pay_ok"] for b in bs)


def wanted(mode, rate, seq, shaping=None):
    """IS.wanted with a TX shaping (variant name of frame_v1.Shaping.parse_variant; None = today, the plain RRC)."""
    h = F.Header(type=F.TYPE_DATA, source=F.CALLSIGN, dest=F.BROADCAST, seq=seq)
    x, _ = F.build_burst(h, F.test_payload(seq, 250), fec.mode(mode)["id"], F.PAYLOAD_RATES[F.RATE_LABELS.index(rate)], None, 4,
                         F.Shaping.parse_variant(shaping or "today"))
    return x / np.sqrt(np.mean(np.abs(x) ** 2))


def neighbour_kw(cell):
    """Extra arguments of the v1 neighbour generator of a cell: nb_shaping (name), ped_dbc, nb_os (oversampling)."""
    kw = {}
    if cell.get("nb_shaping"):
        kw["shaping"] = F.Shaping.parse_variant(cell["nb_shaping"])
    if cell.get("ped_dbc") is not None:
        kw["ped_dbc"] = cell["ped_dbc"]
    if cell.get("nb_os"):
        kw["oversample"] = cell["nb_os"]
    return kw


def one(task):
    cell, seed = task
    rng = np.random.default_rng(seed)
    seq = int(rng.integers(0, 0x10000))
    s = wanted(cell["mode"], cell["rate"], seq, cell.get("wanted_shaping"))
    pad = int(IS.PAD_S * F.FS)
    n = max(len(s) + 2 * pad, int(IS.CTX_S * F.FS), cell.get("n_min", 0))
    p_sig = 10 ** (cell["snr_db"] / 10) * IS.NOISE34
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x[pad:pad + len(s)] += np.sqrt(p_sig) * s
    if cell.get("kind"):
        x += np.sqrt(p_sig * 10 ** (cell["level"] / 10)) * GEN[cell["kind"]](n, F.FS, cell["offset"], rng, **neighbour_kw(cell))
    if cell.get("adc8"):
        x = adc8(x, 10 ** (NOISE_DBFS / 20))
    if cell.get("clip"):
        sc = 10 ** (NOISE_DBFS / 20)
        x = (np.clip(x.real * sc, -1, 1) + 1j * np.clip(x.imag * sc, -1, 1)) / sc
    pre = cell.get("pre")
    if not pre:
        return decode(x, x, "none", seq)
    xf = ideal(x) if pre == "ideal" else CF.apply(x)
    return decode(x, xf, cell.get("stage", "all"), seq)


def selectivity(levels, per, target=0.1):
    """Interferer level where the PER passes `target` (log-linear in PER), None if it never does, 'below' if already at the first."""
    if per[0] > target:
        return "below"
    for (l1, p1), (l2, p2) in zip(zip(levels, per), zip(levels[1:], per[1:])):
        if p2 > target:
            a, b = np.log10(max(p1, 1e-3)), np.log10(max(p2, 1e-3))
            return float(l1 + (l2 - l1) * (np.log10(target) - a) / (b - a)) if b > a else float(l2)
    return None


def run(cells, nb, jobs, seed, keep=False):
    """PER per cell; keep=True adds the per-burst outcomes as a 0/1 string ("ok", burst i of every cell has the same seed in cells with the same seed_idx)."""
    tasks = [(c, s) for k, c in enumerate(cells) for s in spawn_seeds(seed + c.get("seed_idx", k), nb)]   # seed_idx: shared noise (paired cells)
    ok = pmap(one, tasks, jobs=jobs)
    return [c | {"bursts": nb, "per": 1 - sum(ok[k * nb:(k + 1) * nb]) / nb}
            | ({"ok": "".join("1" if o else "0" for o in ok[k * nb:(k + 1) * nb])} if keep else {}) for k, c in enumerate(cells)]


def curves(rows):
    """Group cells over LEVELS into selectivity values."""
    g = {}
    for r in rows:
        key = tuple((k, r.get(k)) for k in ("variant", "kind", "offset", "mode", "rate"))
        g.setdefault(key, {})[r["level"]] = r["per"]
    out = []
    for key, d in g.items():
        lv = sorted(d)
        out.append(dict(key) | {"levels": lv, "per": [d[l] for l in lv], "acs_db": selectivity(lv, [d[l] for l in lv])})
    return out


REAL = REPO / "analysis" / "results" / "real_threshold_20261028" / "results.json"


def real_thresholds():
    return {(t["mode"], t["rate"]): t["real_db"] for t in json.loads(REAL.read_text())["thresholds"]}


def matrix(thr, variant, kinds, offsets, opts):
    return [{"variant": variant, "kind": k, "offset": sgn * o, "level": lv, "mode": m, "rate": r, "snr_db": thr[(m, r)] + 3, **opts}
            for k in kinds for o in offsets for sgn in (1, -1) for m, r in IS.COMBOS for lv in LEVELS]


# ---------------------------------------------------------------- task 0031 item 3 / 4
MODES = tuple(m["name"] for m in fec.MODES)
TOL_RATES = ("28.3k", "7.08k")
OWN_VARIANTS = ("today", "ramp=16,shape=hann2", "span=16,beta=4", "span=16,beta=6", "span=16,beta=8", "span=24,beta=6",
                "span=32,beta=6,ramp=16,shape=hann2", "pre=8")


def combos(which):
    return list(IS.COMBOS) if which == "combos" else [(m, r) for r in TOL_RATES for m in MODES]


def parse_levels(text):
    lo, hi, st = (float(v) for v in text.split(":"))
    return [float(v) for v in np.arange(lo, hi + st / 2, st)]


def tol_cells(thr, variants, offsets, sides, levels, cmb):
    """Neighbour tolerance cells: variants = [(label, neighbour shaping name or None, pedestal dBc or None)]."""
    return [{"variant": label, "kind": "v1", "offset": sgn * o, "level": lv, "mode": m, "rate": r, "snr_db": thr[(m, r)] + 3, "pre": "fir",
             "nb_shaping": shp, "ped_dbc": ped, "nb_os": 4}
            for label, shp, ped in variants for o in offsets for sgn in sides for m, r in cmb for lv in levels]


def refine_levels(rows, steps=4, target=0.1):
    """Per curve with a bracket [l1, l2] of the crossing: the (steps - 1) levels in between (None where no crossing in the grid)."""
    out = []
    for c in curves(rows):
        lv, per = c["levels"], c["per"]
        if per[0] > target or per[-1] <= target:
            continue
        i = next(k for k in range(1, len(per)) if per[k] > target)
        key = {k: c[k] for k in ("variant", "kind", "offset", "mode", "rate")}
        out += [(key, lv[i - 1] + (lv[i] - lv[i - 1]) * j / steps) for j in range(1, steps)]
    return out


def logistic_fit(snr, fails, n, iters=60):
    """Maximum-likelihood fit P(fail) = 1 / (1 + exp((snr - s0) / w)) to binomial counts; returns (s10, w). s10 = SNR at 10 % PER."""
    from scipy.optimize import minimize
    snr, fails = np.asarray(snr, float), np.asarray(fails, float)

    def nll(p):
        pr = np.clip(1 / (1 + np.exp((snr - p[0]) / abs(p[1]))), 1e-9, 1 - 1e-9)
        return -np.sum(fails * np.log(pr) + (n - fails) * np.log(1 - pr))
    best = min((minimize(nll, [s0, w0], method="Nelder-Mead", options={"maxiter": 400, "xatol": 1e-4, "fatol": 1e-6})
                for s0, w0 in ((snr.mean() - 1, 0.4), (snr.mean(), 0.8))), key=lambda r: r.fun)
    s0, w = best.x[0], abs(best.x[1])
    return float(s0 + w * np.log(9)), float(w)       # P = 0.1: (snr - s0) / w = ln 9


def own_loss(rows, n, base="today", boots=200, seed=5):
    """Per (mode, rate): s10 of every variant, its difference to `base`, and the standard errors from a paired bootstrap (the same
    bursts, i.e. noise and payload, are resampled in every variant and SNR point: cells with the same seed_idx share their bursts)."""
    rng = np.random.default_rng(seed)
    out = []
    for m, r in dict.fromkeys((c["mode"], c["rate"]) for c in rows):
        names = list(dict.fromkeys(c["variant"] for c in rows))
        cs = {v: sorted((c for c in rows if c["variant"] == v and c["mode"] == m and c["rate"] == r), key=lambda c: c["snr_db"]) for v in names}
        snr = [c["snr_db"] for c in cs[base]]
        fails = {v: np.array([[ch == "0" for ch in c["ok"]] for c in cs[v]], float) for v in names}   # (points, bursts)
        fit = {v: logistic_fit([c["snr_db"] for c in cs[v]], fails[v].sum(1), n) for v in names}
        bs = {v: [] for v in names}
        for _ in range(boots):
            idx = rng.integers(0, n, n)
            for v in names:
                bs[v].append(logistic_fit(snr, fails[v][:, idx].sum(1), n)[0])
        for v in names:
            d = np.array(bs[v]) - np.array(bs[base])
            out.append({"mode": m, "rate": r, "variant": v, "snr_db": snr, "per": fails[v].mean(1).tolist(), "s10": fit[v][0], "w": fit[v][1],
                        "se": float(np.std(bs[v])), "d_vs_base": fit[v][0] - fit[base][0], "d_se": float(np.std(d))})
    return out


def main_tol(a, thr_real):
    cmb = combos(a.modes)
    variants = [("today", None, None), ("today+ped", None, a.ped_dbc), ("best", a.shaping, None), ("best+ped", a.shaping, a.ped_dbc)]
    cells = tol_cells(thr_real, variants, [o * 1e3 for o in a.offsets], (1, -1) if a.sides == "both" else (1,), parse_levels(a.levels), cmb)
    rows = run(cells, a.bursts, a.jobs, seed=31)
    extra = [{**cells_key, "level": lv} for cells_key, lv in refine_levels(rows)]
    if extra:
        vd = {v[0]: v for v in variants}
        cells2 = [{**c, "snr_db": thr_real[(c["mode"], c["rate"])] + 3, "pre": "fir", "nb_os": 4,
                   "nb_shaping": vd[c["variant"]][1], "ped_dbc": vd[c["variant"]][2]}
                  for c in extra]
        rows += run(cells2, a.bursts, a.jobs, seed=100000)
    res = {"part": "tol", "bursts": a.bursts, "shaping": a.shaping, "ped_dbc": a.ped_dbc, "levels": a.levels, "modes": a.modes,
           "thresholds_db": {f"{m}@{r}": thr_real[(m, r)] for m, r in cmb}, "cells": rows, "curves": curves(rows)}
    return res


def main_ownloss(a, thr_real):
    cmb = combos(a.modes)
    variants = a.variants.split(";") if a.variants else list(OWN_VARIANTS)
    pad = int(IS.PAD_S * F.FS)
    nmin = {(m, r): max(len(F.build_burst(F.Header(seq=1), F.test_payload(1, 250), fec.mode(m)["id"], F.PAYLOAD_RATES[F.RATE_LABELS.index(r)], None, 4,
                                          F.Shaping.parse_variant(v))[0]) for v in variants) + 2 * pad for m, r in cmb}
    deltas = (-1.0, -0.5, 0.0, 0.5, 1.0)
    cells = [{"variant": v, "kind": None, "offset": None, "level": None, "mode": m, "rate": r, "snr_db": thr_real[(m, r)] + d, "delta_db": d,
              "wanted_shaping": None if v == "today" else v, "n_min": nmin[(m, r)], "seed_idx": ci * len(deltas) + di}
             for v in variants for ci, (m, r) in enumerate(cmb) for di, d in enumerate(deltas)]
    rows = run(cells, a.bursts, a.jobs, seed=33, keep=True)
    return {"part": "ownloss", "bursts": a.bursts, "variants": variants, "thresholds_db": {f"{m}@{r}": thr_real[(m, r)] for m, r in cmb},
            "deltas_db": deltas, "cells": rows, "fits": own_loss(rows, a.bursts), "criterion": "d_vs_base <= 0.1 dB"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", required=True, choices=("1", "2", "3", "loss", "loss2", "clip", "real", "tol", "ownloss"))
    ap.add_argument("--shaping", default="span=16,beta=6", help="tol: shaping of the 'best' neighbour variants (frame_v1.Shaping name)")
    ap.add_argument("--ped-dbc", type=float, default=53.0, help="tol: TX noise pedestal, dB below the in-band density (measured Lime: 53)")
    ap.add_argument("--modes", choices=("all", "combos"), default="all", help="tol / ownloss: 11 modes x {28.3k, 7.08k} or IS.COMBOS")
    ap.add_argument("--levels", default="20:110:10", help="tol: neighbour level grid dB start:stop:step (refined afterwards)")
    ap.add_argument("--offsets", type=float, nargs="+", default=[40, 60, 80], help="tol: neighbour offsets in kHz")
    ap.add_argument("--sides", choices=("both", "plus"), default="both", help="tol: neighbour above and below, or only above")
    ap.add_argument("--variants", help="ownloss: ';'-separated shaping names (default OWN_VARIANTS)")
    ap.add_argument("--bursts", type=int, default=24)
    ap.add_argument("--out", type=Path)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    out = a.out or REPO / "analysis" / "results" / ("tx_neighbour_20261028" if a.part in ("tol", "ownloss") else "acs_20261027") / f"part{a.part}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if a.part in ("tol", "ownloss"):
        rt = real_thresholds()
        res = main_tol(a, rt) if a.part == "tol" else main_ownloss(a, rt)
        out.write_text(json.dumps(res, indent=1))
        print("wrote", out)
        return
    thr = {c: IS.threshold_db(*c) for c in IS.COMBOS}
    if a.part == "1":
        cells = matrix(thr, "rx_v1", KINDS, OFFSETS, {}) + matrix(thr, "rx_v1+adc8", KINDS, OFFSETS, {"adc8": True})
    elif a.part == "2":
        off = (20e3, 25e3, 30e3, 40e3, 60e3)
        cells = []
        for name, opts in (("ideal_all", {"pre": "ideal"}), ("ideal_edges", {"pre": "ideal", "stage": "edges"}),
                           ("ideal_sync", {"pre": "ideal", "stage": "sync"}), ("ideal_demod", {"pre": "ideal", "stage": "demod"}),
                           ("ideal_all+adc8", {"pre": "ideal", "adc8": True})):
            cells += [c for c in matrix(thr, name, ("cw", "v1"), off, opts) if c["offset"] > 0]
    elif a.part == "3":
        cells = matrix(thr, "fir", KINDS, OFFSETS, {"pre": "fir"}) + matrix(thr, "fir+adc8", KINDS, OFFSETS, {"pre": "fir", "adc8": True})
    elif a.part == "real":
        rt = real_thresholds()
        thr = {c: rt[c] for c in IS.COMBOS}
        off = (25e3, 30e3, 40e3, 60e3)
        cells = matrix(thr, "rx_v1", KINDS, off, {}) + matrix(thr, "fir", KINDS, off, {"pre": "fir"})
    elif a.part == "clip":
        cells = (matrix(thr, "rx_v1+clip", KINDS, OFFSETS, {"clip": True}) + matrix(thr, "fir+clip", KINDS, OFFSETS, {"pre": "fir", "clip": True}))
    else:
        cells = [{"variant": v, "kind": None, "offset": None, "level": None, "mode": m, "rate": r, "snr_db": thr[(m, r)] + d,
                  **({"pre": "fir"} if v == "fir" else {})} for v in ("rx_v1", "fir") for m, r in IS.COMBOS
                 for d in ((0.0, 1.0) if a.part == "loss" else (-4.0, -3.0, -2.5, -2.0, -1.5, -1.0))]
    rows = run(cells, a.bursts, a.jobs, seed=27)
    res = {"part": a.part, "bursts": a.bursts, "thresholds_db": {f"{m}@{r}": v for (m, r), v in thr.items()}, "cells": rows}
    if a.part != "loss":
        res["curves"] = curves(rows)
    out.write_text(json.dumps(res, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    main()
