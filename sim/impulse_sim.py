# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Synthetic tests of the impulse blanker (task 0024 items 5 and 5b): real impulse waveforms, synthetic v1 bursts and interferers.
    python3 sim/impulse_sim.py [--part 5|5b|all] [--bursts 40] [--jobs N] [--out analysis/results/blanker_20261026/sim.json]
Signal model at the receiver's baseband rate (226.4 kS/s, the wanted channel at 0 Hz, complex white noise of unit variance):
wanted v1 burst (ladder test payload) at SNR34 = threshold + 3 dB, where the threshold is the SNR in 34 kHz at which the flat-channel
PER of sim/ratecontrol (analysis.onair_report.predicted_per, the abstraction used in task 0023) is 10 %. Impulses: a library of
real waveforms cut (+-0.15 ms) from the noise-only recording of Site A with the engine idling (rec_rtlsdr_20261025T134613Z,
TX off), converted to this baseband by analysis.sync.to_baseband and divided by the recording's noise RMS, so the impulse-to-noise
ratio is the recorded one; inserted periodically at the given rate (random phase, +-5 % jitter), a random library entry each.
The detector (analysis.impulse_blanker.detect, default Params) runs on the same samples (side bands +-25..+-100 kHz); actions
none / blank / erase as in the real-data evaluation. Per cell: PER per action (header failures count as failures), fraction of
samples blanked, detection probability (inserted impulses whose centre lies in a detected window) and the number of bursts whose
result changed against none. Part 5: impulse rates 0, 10, 22, 50, 75, 150 /s. Part 5b: (a) a v1 neighbour at +-40/50/60 kHz,
-20..+30 dB against the wanted signal, (b) one on each side, (c) FM voice at 12.5 / 25 kHz and AFSK 1200 at 25 kHz, (d) a CW
carrier at 12.5 / 30 kHz, (e) the wanted signal at 29 and 39 dB SNR, (f) impulses at 22 and 75 /s with the neighbour of (a).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import field_check as FC, impulse_blanker as B, onair_report, rx_v1, sync  # noqa: E402
from modem import fec  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import interferers as I  # noqa: E402

LIB_STEM = "rec_rtlsdr_20261025T134613Z"
LIB_HALF_S, PAD_S, CTX_S = 0.15e-3, 0.03, 0.25
COMBOS = (("QPSK 1/2", "28.3k"), ("16-QAM 3/4", "28.3k"), ("64-QAM 3/4", "28.3k"),
          ("QPSK 1/2", "7.08k"), ("16-QAM 3/4", "7.08k"), ("64-QAM 3/4", "7.08k"))
NOISE34 = 34e3 / F.FS     # noise power in 34 kHz for unit-variance white noise at F.FS


def library():
    """Impulse snippets (complex, at F.FS around the channel, in units of the recording's noise RMS)."""
    path = B.REC / f"{LIB_STEM}.cf32"
    g = FC.meta_global(path)["global"]
    info = FC.file_info(path, g, g["sounder:nominal_offset_hz"])
    x = FC.read_window(info, 0, info["n"])
    ev, _ = B.detect(x, info["fs"], info["offset"])
    y, _ = sync.to_baseband(x, info["fs"], info["offset"], F.PAYLOAD_RATES[0], 8)
    sigma = np.sqrt(np.median(np.abs(y) ** 2) / np.log(2))   # |y|^2 of complex Gaussian noise: median = ln2 * variance
    h = int(LIB_HALF_S * F.FS)
    out = []
    for a, b in ev:
        c = int((a + b) / 2 * info["p"] / info["q"])
        if h <= c < len(y) - h:
            out.append(y[c - h:c + h] / sigma)
    return np.array(out)


def threshold_db(mode, rate, real=False):
    """SNR34 (dB) at which the flat-channel predicted PER is 10 %. real=True: the measured value of the full receiver
    (sim/real_thresholds.json, task 0029) instead of the abstraction."""
    if real:
        return onair_report.real_threshold_db(mode, rate)
    _, rc = onair_report._sim_modules()
    mod = next(m["mod"] for m in rc.LAD if onair_report._norm_mode(m["name"]) == onair_report._norm_mode(mode))
    grid = np.arange(-6.0, 30.0, 0.25)
    per = [onair_report.predicted_per(mode, rate, 254, None, s - 10 * np.log10(34e3 / 28300) + rc.PAPR[mod], 7075.0) for s in grid]
    return float(grid[np.argmax(np.array(per) <= 0.1)])


def wanted(mode, rate, seq):
    h = F.Header(type=F.TYPE_DATA, source=F.CALLSIGN, dest=F.BROADCAST, seq=seq)
    x, _ = F.build_burst(h, F.test_payload(seq, 250), fec.mode(mode)["id"], F.PAYLOAD_RATES[F.RATE_LABELS.index(rate)], None, 4)
    return x / np.sqrt(np.mean(np.abs(x) ** 2))


def interferer(spec, n, rng, ref_power):
    """Sum of the interferers of a scenario, each at level_db relative to the wanted signal's power."""
    y = np.zeros(n, complex)
    for kind, f_hz, level_db in spec:
        fn = {"v1": I.v1_neighbour, "fm": I.fm_voice, "afsk": I.afsk1200, "cw": I.cw}[kind]
        y += np.sqrt(ref_power * 10 ** (level_db / 10)) * fn(n, F.FS, f_hz, rng)
    return y


def one(task):
    """Worker: one burst of one cell. Returns (results per action, blanked fraction, inserted, detected)."""
    cell, seed, lib = task
    rng = np.random.default_rng(seed)
    seq = int(rng.integers(0, 0x10000))
    s = wanted(cell["mode"], cell["rate"], seq)
    pad = int(PAD_S * F.FS)
    n = max(len(s) + 2 * pad, int(CTX_S * F.FS))
    p_sig = 10 ** (cell["snr_db"] / 10) * NOISE34
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x[pad:pad + len(s)] += np.sqrt(p_sig) * s
    x += interferer(cell.get("interf", ()), n, rng, p_sig)
    centres = []
    if cell.get("imp_rate", 0) > 0:
        per = F.FS / cell["imp_rate"]
        t = rng.uniform(0, per)
        while t < n:
            c = int(t)
            snip = lib[int(rng.integers(len(lib)))]
            h = len(snip) // 2
            if h <= c < n - h:
                x[c - h:c + h] += snip
                centres.append(c)
            t += per * (1 + rng.uniform(-0.05, 0.05))
    ev, _ = B.detect(x, F.FS, 0.0)
    m = B.mask_of(ev, n)
    res = {}
    for a in B.ACTIONS:
        xa, em = B.apply(x, ev, a)
        bs = [b for b in rx_v1.receive(xa, erase=em) if b["hdr_ok"] and b["header"].seq == seq]
        res[a] = bool(bs and bs[0]["pay_ok"])
    return res, float(m.mean()), len(centres), int(sum(m[c] for c in centres))


def run_cells(cells, nb, jobs, lib, seed=24):
    tasks = [(c, s, lib) for k, c in enumerate(cells) for s in spawn_seeds(seed + k, nb)]
    out = pmap(one, tasks, jobs=jobs)
    rows = []
    for k, c in enumerate(cells):
        rs = out[k * nb:(k + 1) * nb]
        row = {kk: v for kk, v in c.items() if kk != "interf"} | {"interf": [list(i) for i in c.get("interf", ())], "bursts": nb}
        for a in B.ACTIONS:
            row[f"per_{a}"] = 1 - sum(r[0][a] for r in rs) / nb
        for a in ("blank", "erase"):
            row[f"changed_{a}"] = sum(r[0][a] != r[0]["none"] for r in rs)
            row[f"worse_{a}"] = sum(r[0]["none"] and not r[0][a] for r in rs)
        row["blanked_fraction"] = float(np.mean([r[1] for r in rs]))
        ins = sum(r[2] for r in rs)
        row["impulses"] = ins
        row["p_detect"] = sum(r[3] for r in rs) / ins if ins else None
        rows.append(row)
        print(json.dumps(row), flush=True)
    return rows


def cells_5(thr):
    return [{"part": "5", "mode": m, "rate": r, "snr_db": thr[(m, r)] + 3, "imp_rate": ir}
            for m, r in COMBOS for ir in (0, 10, 22, 50, 75, 150)]


def cells_5b(thr):
    base = [(m, r, thr[(m, r)] + 3) for m, r in COMBOS]
    sc = []
    for off in (-60e3, -50e3, -40e3, 40e3, 50e3, 60e3):
        for lv in (-20, -10, 0, 10, 20, 30):
            sc.append(("a", ((("v1", off, lv),)), 0))
    for lv in (0, 20, 30):
        sc.append(("b", (("v1", -50e3, lv), ("v1", 50e3, lv)), 0))
    for kind, off in (("fm", 12.5e3), ("fm", 25e3), ("afsk", 25e3)):
        for lv in (0, 20, 30):
            sc.append(("c", ((kind, off, lv),), 0))
    for off in (12.5e3, 30e3):
        for lv in (0, 30):
            sc.append(("d", (("cw", off, lv),), 0))
    for ir in (22, 75):
        for lv in (0, 20):
            sc.append(("f", (("v1", 50e3, lv),), ir))
            sc.append(("f", (("v1", -50e3, lv), ("v1", 50e3, lv)), ir))
    cells = [{"part": "5b" + p, "mode": m, "rate": r, "snr_db": s, "interf": i, "imp_rate": ir} for p, i, ir in sc for m, r, s in base]
    cells += [{"part": "5be", "mode": m, "rate": r, "snr_db": snr, "imp_rate": 0} for m, r in COMBOS for snr in (29.0, 39.0)]
    return cells


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", default="all", choices=("5", "5b", "all"))
    ap.add_argument("--bursts", type=int, default=40)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "blanker_20261026" / "sim.json")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    lib = library()
    thr = {c: threshold_db(*c) for c in COMBOS}
    print("library", len(lib), "snippets; thresholds", {f"{m}@{r}": v for (m, r), v in thr.items()}, flush=True)
    res = json.loads(a.out.read_text()) if a.out.exists() else {}
    res["library_snippets"] = len(lib)
    res["thresholds_db"] = {f"{m}@{r}": v for (m, r), v in thr.items()}
    if a.part in ("5", "all"):
        res["part5"] = run_cells(cells_5(thr), a.bursts, a.jobs, lib)
        a.out.write_text(json.dumps(res, indent=1))
    if a.part in ("5b", "all"):
        res["part5b"] = run_cells(cells_5b(thr), a.bursts, a.jobs, lib)
        a.out.write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
