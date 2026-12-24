# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0030 item 2: dynamic range of the front end (ADC bits, gain strategy) against one strong blocker.
    python3 sim/frontend_sim.py --part static|check|agc [--bursts N] [--jobs N] [--out analysis/results/frontend_20261028/<part>.json]
Model, all levels in dBm at the antenna port, complex baseband at the processing rate 226.4 kS/s (channel at 0 Hz):
  thermal noise of the RTL-SDR's measured noise figure (NF 12.2 dB, -116.5 dBm in 34 kHz, -108.3 dBm in 226.4 kHz),
  wanted v1 burst (sim/impulse_sim.wanted) at the receiver's real AWGN threshold + 3 dB (task 0029, real_threshold results) or at
  a fixed level, one blocker (sim/interferers: cw, fm voice, afsk 1200 on FM, v1 neighbour) at an offset and level;
  gain g in front of the ADC (full scale = +-1 per axis; a CW of FS_dBm just reaches it), ADC: clip at +-1 and a mid-rise
  quantiser of `bits` per axis; the "effective" variants add Gaussian noise so that the quantisation noise is that of bits - 1.5;
  then divided by g (the modem knows its gain), channel-select filter (ADR 0023) and rx_v1.
The ADC runs at 226.4 kS/s in this model. An ADC that samples faster and decimates ideally gains 0.5 * log2(fs_adc / 226.4 k) bits
in the channel (the RTL2832U: 8 bits at 28.8 MS/s, at most 11.5 bits at 226.4 k). Variant "dongle": the dongle's full scale at
TUNER 49.6 (FS_dBm -64.3: noise -52 dBFS in 34 kHz = -116.5 dBm) and 8.9 effective bits, fitted to the measured noise against
tuner gain (docs/onair-rtlsdr-plan.md: -116.5 dBm at 49.6, -106.0 dBm at 28, i.e. a noise after the gain stage 11.3 dB below the
thermal noise at 49.6). This is a hardware matter, see docs/hardware/frontend-dynamic-range.md.
Gain strategies:
  a fixed: thermal noise in the full band 10 dB above the quantisation noise of the effective bits (0.4 dB noise-figure loss)
  b best case of a fast AGC: the gain of a, lowered just as far as the peak of the received signal (blocker + noise) fits
    (peak at 0.95 of full scale); the reduction in dB is the gain-control range used
  c fast AGC in the time domain (part agc): control every 1 ms on the ADC output: peak above the threshold (-6 dBFS as in task
    0030, and -1 dBFS) lowers the gain (by the excess + 3 dB, by 12 dB when clipped) for the next 1 ms block (attack 1 ms); the
    blocker has 2 ms raised-cosine ramps; release after 100 ms below the threshold in 6 dB steps
    every 10 ms while the predicted peak stays below the threshold; every gain change has an error unknown to the receiver
    (GAIN_ERR_DB amplitude, GAIN_ERR_DEG phase, random sign). Timeline of TL_S with wanted bursts back to back (10 ms gaps) and the
    blocker on from BLK_ON_S for 0.7 s; PER of the bursts against the same timeline without the blocker.
Parts:
  static  no decoding: the in-channel noise + interference after the ADC and the channel filter (time-domain power), relative to
          the thermal noise alone (delta_n_db), for every blocker / offset / level / ADC / strategy a and b; the PER follows from the
          measured PER curve of the mode (logistic fit of the real_threshold cells) at SNR - delta_n_db
  check   decoding with the wanted burst for a subset of the static grid near the limits, to check the prediction
  agc     strategy c, decoded
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy import optimize

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import channel_filter as CF, rx_v1  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import impulse_sim as IS  # noqa: E402
import interferers as I  # noqa: E402

N34_DBM = -116.5
NBAND_DBM = N34_DBM + 10 * np.log10(F.FS / 34e3)
MARGIN_DB, PEAK_FIT, DONGLE_FS_DBM = 10.0, 0.95, -64.3
ADCS = {"8": (8, 8), "10": (10, 10), "12": (12, 12), "14": (14, 14), "8e": (8, 6.5), "10e": (10, 8.5), "12e": (12, 10.5),
        "14e": (14, 12.5), "dongle": (None, 8.9)}
KINDS = ("cw", "fm", "afsk", "v1")
GEN = {"cw": I.cw, "fm": I.fm_voice, "afsk": I.afsk1200, "v1": I.v1_neighbour}
OFFSETS = (25e3, 40e3, 80e3)
LEVELS = (-80, -70, -60, -55, -50, -45, -40, -35, -30, -25, -20)
MODES = (("QPSK 1/2", "7.08k"), ("16-QAM 3/4", "28.3k"), ("64-QAM 3/4", "28.3k"))
CTX_S, TL_S, BLK_ON_S, BLK_LEN_S = 0.25, 2.4, 0.8, 0.7
AGC_THR, AGC_BLOCK_S, RELEASE_S, RELEASE_STEP_S, STEP_DB, AGC_MARGIN_DB = 0.5, 1e-3, 0.1, 0.01, 6.0, 3.0
AGC_THRS = (0.5, 10 ** (-1 / 20))   # -6 dBFS (task 0030) and -1 dBFS
RAMP_S = 2e-3   # raised-cosine on/off ramp of the blocker (a hard step splatters into the channel and costs the burst at the edge)
GAIN_ERR_DB, GAIN_ERR_DEG = 0.5, 3.0
RT = REPO / "analysis" / "results" / "real_threshold_20261028" / "results.json"


def q_noise_db(bits):
    """Quantisation noise power of an ideal mid-rise quantiser on I and Q, relative to a full-scale axis amplitude of 1."""
    return 10 * np.log10(2 * (2 / 2 ** bits) ** 2 / 12)


def fs_dbm(adc):
    """Level of a CW that just fills the ADC with the fixed gain of strategy a (dBm)."""
    bits, eff = ADCS[adc]
    return DONGLE_FS_DBM if adc == "dongle" else NBAND_DBM - q_noise_db(eff) - MARGIN_DB


def adc_out(v, adc, rng):
    """ADC of `adc` on v (full scale +-1 per axis): clip, quantise, extra noise for the effective variants."""
    bits, eff = ADCS[adc]
    out = []
    for c in (v.real, v.imag):
        c = np.clip(c, -1, 1)
        if bits is not None:
            L = 2 ** (bits - 1)
            c = (np.clip(np.floor(c * L), -L, L - 1) + 0.5) / L
        if bits is None or eff < bits:
            extra = (2 / 2 ** eff) ** 2 / 12 - ((2 / 2 ** bits) ** 2 / 12 if bits else 0.0)
            c = c + np.sqrt(extra) * rng.standard_normal(len(c))
        out.append(c)
    return out[0] + 1j * out[1]


def dbm_amp(dbm):
    return np.sqrt(10 ** (dbm / 10))


def thermal(n, rng):
    return dbm_amp(NBAND_DBM) * (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)


def p34(y):
    """Mean power after the channel filter (time domain, without the filter's edges; an FFT band sum would let a strong blocker leak
    in through the rectangular window). Used as a ratio against the thermal noise through the same filter."""
    e = len(CF.taps())
    return float(np.mean(np.abs(CF.apply(y)[e:-e]) ** 2))


def gains(x, adc):
    """(g_a, g_b) for the received signal x in dBm units."""
    ga = 1 / dbm_amp(fs_dbm(adc))
    peak = max(np.max(np.abs(x.real)), np.max(np.abs(x.imag)))
    return ga, min(ga, PEAK_FIT / peak)


def static_one(task):
    cell, seed = task
    rng = np.random.default_rng(seed)
    n = int(CTX_S * F.FS)
    th = thermal(n, rng)
    b = dbm_amp(cell["level"]) * GEN[cell["kind"]](n, F.FS, cell["offset"], rng) if cell["kind"] else 0
    x = th + b
    pn = p34(th)
    res = {"no_adc": 10 * np.log10(p34(x) / pn)}
    for adc in ADCS:
        ga, gb = gains(x, adc)
        for s, g in (("a", ga), ("b", gb)):
            y = adc_out(x * g, adc, rng) / g
            res[f"{adc}_{s}"] = 10 * np.log10(p34(y) / pn)
        res[f"{adc}_range"] = 20 * np.log10(ga / gb)
        res[f"{adc}_clip_a"] = float(np.mean((np.abs((x * ga).real) >= 1) | (np.abs((x * ga).imag) >= 1)))
    return res


def per_curves():
    """Logistic fit PER(SNR) = 1 / (1 + exp(k (SNR - s50))) per mode from the real_threshold cells (binomial likelihood)."""
    d = json.loads(RT.read_text())
    out = {}
    for t in d["thresholds"]:
        snr, per = np.array(t["snr_db"]), np.array(t["per"])
        nb = d["bursts"]

        def nll(p):
            q = np.clip(1 / (1 + np.exp(p[0] * (snr - p[1]))), 1e-9, 1 - 1e-9)
            return -np.sum(nb * (per * np.log(q) + (1 - per) * np.log(1 - q)))
        r = optimize.minimize(nll, [3.0, t["abstraction_db"] - 2], method="Nelder-Mead")
        out[(t["mode"], t["rate"])] = {"k": float(r.x[0]), "s50": float(r.x[1]), "real_db": t["real_db"]}
    return out


def per_at(curve, snr):
    return float(1 / (1 + np.exp(curve["k"] * (snr - curve["s50"]))))


def wanted_dbm(curves, mode, rate, at=None):
    return at if at is not None else N34_DBM + curves[(mode, rate)]["real_db"] + 3


def decode_one(task):
    """Decode one wanted burst with blocker, ADC `adc` and strategy a or b; True when the payload is OK."""
    cell, seed = task
    rng = np.random.default_rng(seed)
    seq = int(rng.integers(0, 0x10000))
    s = IS.wanted(cell["mode"], cell["rate"], seq)
    pad = int(IS.PAD_S * F.FS)
    n = max(len(s) + 2 * pad, int(CTX_S * F.FS))
    x = thermal(n, rng)
    x[pad:pad + len(s)] += dbm_amp(cell["wanted_dbm"]) * s
    if cell.get("kind"):
        x += dbm_amp(cell["level"]) * GEN[cell["kind"]](n, F.FS, cell["offset"], rng)
    ga, gb = gains(x, cell["adc"])
    g = ga if cell["strategy"] == "a" else gb
    y = CF.apply(adc_out(x * g, cell["adc"], rng) / g)
    return any(b["hdr_ok"] and b["header"].seq == seq and b["pay_ok"] for b in rx_v1.receive(y))


def agc_one(task):
    """Strategy c on a timeline; returns (ok per burst, max gain reduction dB, clipped fraction, the burst starts in s)."""
    cell, seed = task
    rng = np.random.default_rng(seed)
    n = int(TL_S * F.FS)
    x = thermal(n, rng)
    k, seqs, starts = int(0.02 * F.FS), [], []
    amp = dbm_amp(cell["wanted_dbm"])
    while True:
        seq = int(rng.integers(0, 0x10000))
        s = IS.wanted(cell["mode"], cell["rate"], seq)
        if k + len(s) + int(0.02 * F.FS) > n:
            break
        x[k:k + len(s)] += amp * s
        seqs.append(seq)
        starts.append(k)
        k += len(s) + int(0.01 * F.FS)
    if cell.get("kind"):
        a, b = int(BLK_ON_S * F.FS), int((BLK_ON_S + BLK_LEN_S) * F.FS)
        r = int(RAMP_S * F.FS)
        env = np.ones(b - a)
        env[:r] = 0.5 - 0.5 * np.cos(np.pi * np.arange(r) / r)
        env[-r:] = env[:r][::-1]
        x[a:b] += dbm_amp(cell["level"]) * env * GEN[cell["kind"]](b - a, F.FS, cell["offset"], rng)
    ga = 1 / dbm_amp(fs_dbm(cell["adc"]))
    blk = int(AGC_BLOCK_S * F.FS)
    y = np.empty(n, complex)
    g, gerr, last_over, last_step, red, clipped = ga, 1.0 + 0j, -1.0, -1.0, 0.0, 0
    for j in range(0, n, blk):
        t = j / F.FS
        v = adc_out(x[j:j + blk] * g * gerr, cell["adc"], rng)
        y[j:j + blk] = v / g
        peak = max(np.max(np.abs(v.real)), np.max(np.abs(v.imag)))
        clipped += int(np.sum((np.abs(v.real) >= 0.999) | (np.abs(v.imag) >= 0.999)))
        ng = g
        thr = cell.get("thr", AGC_THR)
        if peak > thr:
            ng = g / (10 ** (12 / 20) if peak >= 0.999 else peak / thr * 10 ** (AGC_MARGIN_DB / 20))
            last_over = t
        elif g < ga and t - last_over >= RELEASE_S and t - last_step >= RELEASE_STEP_S and peak * 10 ** (STEP_DB / 20) < thr:
            ng = min(ga, g * 10 ** (STEP_DB / 20))
            last_step = t
        if ng != g:
            gerr = 10 ** (rng.choice((-1, 1)) * GAIN_ERR_DB / 20) * np.exp(1j * np.deg2rad(rng.choice((-1, 1)) * GAIN_ERR_DEG))
            g = ng
        red = max(red, 20 * np.log10(ga / g))
    bs = rx_v1.receive(CF.apply(y))
    ok = [any(b["hdr_ok"] and b["header"].seq == q and b["pay_ok"] for b in bs) for q in seqs]
    return ok, red, clipped / n, [s / F.FS for s in starts]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", required=True, choices=("static", "check", "agc"))
    ap.add_argument("--bursts", type=int, default=None, help="static: noise realisations per cell (4); check: bursts (60); agc: timelines (8)")
    ap.add_argument("--out", type=Path)
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    out = a.out or REPO / "analysis" / "results" / "frontend_20261028" / f"{a.part}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    curves = per_curves()
    head = {"part": a.part, "n34_dbm": N34_DBM, "fs_dbm": {k: fs_dbm(k) for k in ADCS}, "adcs": {k: list(v) for k, v in ADCS.items()},
            "curves": {f"{m}@{r}": c for (m, r), c in curves.items()}}
    if a.part == "static":
        nb = a.bursts or 4
        cells = [{"kind": None, "offset": None, "level": None}] + [
            {"kind": k, "offset": o, "level": lv} for k in KINDS for o in OFFSETS for lv in LEVELS]
        tasks = [(c, s) for i, c in enumerate(cells) for s in spawn_seeds(300 + i, nb)]
        rs = pmap(static_one, tasks, jobs=a.jobs)
        rows = []
        for i, c in enumerate(cells):
            r = rs[i * nb:(i + 1) * nb]
            row = dict(c)
            for key in r[0]:
                vals = [x[key] for x in r]
                row[key] = float(np.max(vals) if key.endswith("_range") or key.endswith("_clip_a") else 10 * np.log10(np.mean(10 ** (np.array(vals) / 10))))
            for m, rate in MODES:
                snr = wanted_dbm(curves, m, rate) - N34_DBM
                base = per_at(curves[(m, rate)], snr)
                for adc in ADCS:
                    for s in ("a", "b"):
                        row[f"per_{m}@{rate}_{adc}_{s}"] = per_at(curves[(m, rate)], snr - row[f"{adc}_{s}"])
                row[f"per_{m}@{rate}_none"] = base
            rows.append(row)
        res = head | {"realisations": nb, "modes": [f"{m}@{r}" for m, r in MODES],
                      "wanted_dbm": {f"{m}@{r}": wanted_dbm(curves, m, r) for m, r in MODES}, "rows": rows}
    elif a.part == "check":
        nb = a.bursts or 60
        cells = []
        for m, rate in MODES:
            w = wanted_dbm(curves, m, rate)
            cells.append({"mode": m, "rate": rate, "wanted_dbm": w, "kind": None, "adc": "12", "strategy": "a"})
            for adc in ("8", "10", "12", "14", "dongle"):
                for s in ("a", "b"):
                    for kind, off in (("afsk", 80e3), ("cw", 25e3)):
                        for lv in (-60, -50, -40, -30):
                            cells.append({"mode": m, "rate": rate, "wanted_dbm": w, "kind": kind, "offset": off, "level": lv,
                                          "adc": adc, "strategy": s})
        tasks = [(c, s) for i, c in enumerate(cells) for s in spawn_seeds(400 + i, nb)]
        ok = pmap(decode_one, tasks, jobs=a.jobs)
        rows = [c | {"bursts": nb, "per": 1 - sum(ok[i * nb:(i + 1) * nb]) / nb} for i, c in enumerate(cells)]
        res = head | {"rows": rows}
    else:
        nb = a.bursts or 8
        cells = []
        for m, rate in MODES[:2]:
            w = wanted_dbm(curves, m, rate)
            for adc in ("8", "10", "12", "14", "12e", "dongle"):
                cells.append({"mode": m, "rate": rate, "wanted_dbm": w, "adc": adc, "kind": None})
                for thr in AGC_THRS:
                    for kind in ("afsk", "v1"):
                        for off in (40e3, 80e3):
                            for lv in (-62, -50, -40):
                                cells.append({"mode": m, "rate": rate, "wanted_dbm": w, "adc": adc, "kind": kind, "offset": off,
                                              "level": lv, "thr": thr})
        tasks = [(c, s) for i, c in enumerate(cells) for s in spawn_seeds(500 + i, nb)]
        rs = pmap(agc_one, tasks, jobs=a.jobs)
        rows = []
        for i, c in enumerate(cells):
            r = rs[i * nb:(i + 1) * nb]
            oks = [o for x in r for o in x[0]]
            hit = [o for x in r for o, t in zip(x[0], x[3]) if c.get("kind") and BLK_ON_S - 0.7 <= t <= BLK_ON_S + BLK_LEN_S + RELEASE_S]
            rows.append(c | {"timelines": nb, "bursts": len(oks), "per": 1 - sum(oks) / len(oks),
                             "bursts_near_blocker": len(hit), "per_near_blocker": (1 - sum(hit) / len(hit)) if hit else None,
                             "max_reduction_db": float(max(x[1] for x in r)), "clipped_fraction": float(np.mean([x[2] for x in r]))})
        res = head | {"agc": {"thr": list(AGC_THRS), "margin_db": AGC_MARGIN_DB, "ramp_s": RAMP_S, "block_s": AGC_BLOCK_S, "release_s": RELEASE_S, "gain_err_db": GAIN_ERR_DB,
                              "gain_err_deg": GAIN_ERR_DEG, "timeline_s": TL_S, "blocker_on_s": BLK_ON_S, "blocker_len_s": BLK_LEN_S},
                      "rows": rows}
    out.write_text(json.dumps(res, indent=1, default=float))
    print("wrote", out)


if __name__ == "__main__":
    main()
