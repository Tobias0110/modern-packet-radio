# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0031 items 1 and 4: digital spectrum of the v1 burst stream and of the TX shaping variants (no hardware).
    python3 sim/tx_spectrum.py [--bursts-per-mode 2] [--jobs N] [--variants today,ramp=16,... | all] [--out analysis/results/tx_spectrum_20261028]
Stream exactly as sounder.tx --ladder builds it: sounder.frame_v1.ladder_blocks_v1 (random-looking test payloads, all 11 modes, ramp 4,
gap 20 ms) once per payload rate (28.3 / 14.15 / 7.08 k) and once with all three rates ("all"); the optional Shaping (frame_v1.Shaping,
name syntax 'ramp=16,shape=hann2,span=32,beta=6,pre=8') replaces today's shaping.
Analysis at the device rate 226.4 kS/s, Kaiser (beta 14) window, floor below -100 dBc (checked: self_check()).
  * Welch mean (all segments, gaps included; dBc is a ratio, so duty cycle cancels) and max-hold (over 2048-sample segments with an
    in-channel power of at least 10 % of the largest segment; every segment against its own in-channel power) of the power in
    20 kHz windows (20-40, 40-60, ... 100-120 kHz) and in 34 kHz windows centred at 40, 60, 80, 120 kHz, both sides, dBc of the
    in-channel power (+-17 kHz).
  * Above Nyquist (113.2 kHz, a 34 kHz window at 120 kHz reaches 137 kHz) no upsampler is needed: zero-stuffing by 4 (images kept)
    is the periodic extension of the spectrum of x[n], an ideal interpolator is the same spectrum cut at +-113.2 kHz. Both views are
    computed directly from the 226.4 kS/s PSD (indexing modulo the FFT size): view "images" = what a DAC fed with x[n] sees before
    its interpolation filters (the Lime's own filters attenuate the images by an unknown amount: upper bound at 120 kHz);
    view "ideal" = ideal reconstruction, empty above 113.2 kHz (the 120 kHz window then only holds 103-113 kHz).
  * Burst edges: 1024-sample Kaiser-windowed spectrum centred on the first and last sample above 5 % of the burst RMS (-26 dB, EDGE_THR) of every burst, and the same
    window in the middle of the burst, mean power over the bursts; same bands and dBc.
Output: summary.json, spectra.png in the output folder.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy import signal

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from modem.parallel import add_jobs_argument, pmap  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

FS = F.FS
INCH = 17e3
WIN20 = [(lo * 1e3, lo * 1e3 + 20e3) for lo in range(20, 120, 20)]
CENTRES34 = (40e3, 60e3, 80e3, 120e3)
BANDS = {f"{int(lo / 1e3)}-{int(hi / 1e3)}k": (lo, hi) for lo, hi in WIN20} | {f"c{int(c / 1e3)}k": (c - 17e3, c + 17e3) for c in CENTRES34}
BETA = 14
NSEG = 2048
EDGE_N = 1024
EDGE_THR = 0.05      # burst start / end for the edge windows: first / last sample above 5 % of the burst RMS (-26 dB)
RATES = {"28.3k": F.PAYLOAD_RATES[0], "14.15k": F.PAYLOAD_RATES[1], "7.08k": F.PAYLOAD_RATES[2]}
PLOTTED = ("today", "ramp=16,shape=hann2", "span=16,beta=6", "span=24,beta=6", "span=32,beta=6,ramp=16,shape=hann2")
VARIANTS = ["today"] + [f"ramp={n},shape={s}" for n in (8, 16, 32) for s in ("rc", "hann2", "blackman")] \
    + [f"span={sp},beta={b}" for sp in (16, 24, 32) for b in (4, 6, 8)] + ["pre=8", "pre=16", "ramp=16,shape=hann2,pre=8",
                                                                          "span=16,beta=6,ramp=8,shape=hann2", "span=24,beta=6,ramp=8,shape=hann2",
                                                                          "span=24,beta=6,ramp=16,shape=hann2", "span=32,beta=6,ramp=8,shape=hann2",
                                                                          "span=32,beta=6,ramp=16,shape=hann2", "span=32,beta=6,ramp=16,shape=blackman"]


def stream(shaping, rate_labels, bursts_per_mode=2, seed=1):
    """(samples with gaps, list of (start, end) sample indices of the bursts at EDGE_THR, in order); stream of sounder.tx --ladder."""
    rates = tuple(RATES[r] for r in rate_labels)
    gen = F.ladder_blocks_v1(-20.0, 0.02, rates=rates, bursts_per_mode=bursts_per_mode, start_seq=seed * 1000, ramp_symbols=4, shaping=shaping)
    n = bursts_per_mode * 11 * len(rates)
    blocks, spans, pos = [], [], 0
    for _ in range(n):
        _, x = next(gen)
        nz = np.nonzero(np.abs(x) > EDGE_THR * np.sqrt(np.mean(np.abs(x[np.abs(x) > 0]) ** 2)))[0]
        spans.append((pos + int(nz[0]), pos + int(nz[-1]) + 1))
        blocks.append(x)
        pos += len(x)
    return np.concatenate(blocks), spans


def band_power(psd, df, lo, hi, view):
    """Power in [lo, hi] Hz of a two-sided PSD (FFT order, fftfreq bins) by summing the periodic extension on the bin grid;
    view 'ideal' drops frequencies above Nyquist."""
    n = len(psd)
    f = np.arange(np.ceil(lo / df), np.floor(hi / df) + 1) * df
    if view == "ideal":
        f = f[np.abs(f) < FS / 2]
    return float(psd[np.round(f / df).astype(int) % n].sum() * df)


def band_dbc(psd, df, view="images"):
    """{band: dBc} for both sides ('+' / '-') against the in-channel power (+-17 kHz) of the same PSD."""
    ref = band_power(psd, df, -INCH, INCH, "ideal")
    out = {}
    for name, (lo, hi) in BANDS.items():
        out["+" + name] = 10 * np.log10(max(band_power(psd, df, lo, hi, view), 1e-30) / ref)
        out["-" + name] = 10 * np.log10(max(band_power(psd, df, -hi, -lo, view), 1e-30) / ref)
    return out


def welch_mean(x, nperseg=8192):
    f, p = signal.welch(x, FS, window=("kaiser", BETA), nperseg=nperseg, noverlap=nperseg * 3 // 4, return_onesided=False, scaling="density")
    return p, FS / nperseg


def maxhold(x, view):
    """Max over segments of the band dBc, segments with in-channel power >= 10 % of the largest."""
    f, t, sg = signal.spectrogram(x, FS, window=("kaiser", BETA), nperseg=NSEG, noverlap=NSEG // 2, return_onesided=False, scaling="density", mode="psd")
    df = FS / NSEG
    ref = np.array([band_power(sg[:, k], df, -INCH, INCH, "ideal") for k in range(sg.shape[1])])
    keep = np.nonzero(ref >= 0.1 * ref.max())[0]
    res = [band_dbc(sg[:, k], df, view) for k in keep]
    return {b: float(max(r[b] for r in res)) for b in res[0]}


def edge_spectra(x, spans):
    """Mean power spectrum (two-sided, EDGE_N bins) of the windows centred on the burst start, end and middle."""
    w = signal.get_window(("kaiser", BETA), EDGE_N)
    acc = {"start": 0, "end": 0, "mid": 0}
    pad = np.r_[np.zeros(EDGE_N), x, np.zeros(EDGE_N)]
    for a, b in spans:
        for k, c in (("start", a), ("end", b), ("mid", (a + b) // 2)):
            seg = pad[EDGE_N + c - EDGE_N // 2:EDGE_N + c + EDGE_N // 2] * w
            acc[k] = acc[k] + np.abs(np.fft.fft(seg)) ** 2
    return {k: v / len(spans) / (FS * np.sum(w ** 2)) for k, v in acc.items()}


def analyse(task):
    name, bpm = task
    sh = F.Shaping.parse_variant(name)
    out = {"variant": name, "shaping": None if name == "today" else name, "streams": {}}
    sample = None
    for label, rl in (("28.3k", ["28.3k"]), ("14.15k", ["14.15k"]), ("7.08k", ["7.08k"]), ("all", ["28.3k", "14.15k", "7.08k"])):
        x, spans = stream(sh, rl, bpm)
        p, df = welch_mean(x)
        e = edge_spectra(x, spans)
        out["streams"][label] = {
            "seconds": len(x) / FS, "bursts": len(spans),
            "mean": {v: band_dbc(p, df, v) for v in ("images", "ideal")},
            "maxhold": {v: maxhold(x, v) for v in ("images", "ideal")},
            "edge": {k: {v: band_dbc(e[k], FS / EDGE_N, v) for v in ("images", "ideal")} for k in e}}
        if label == "all":
            f = np.fft.fftshift(np.fft.fftfreq(len(p), 1 / FS))
            ref = band_power(p, df, -INCH, INCH, "ideal") / (2 * INCH)           # mean in-channel density
            sample = {"f_hz": f[::4].tolist(), "psd_db": (10 * np.log10(np.fft.fftshift(p)[::4] / ref)).tolist()}
    out["psd_all"] = sample
    # airtime of the variant against today (burst length in samples, mean over modes at each rate)
    lens = {}
    for label, r in RATES.items():
        ls = [len(F.build_burst(F.Header(seq=1), F.test_payload(1, 250), m, r, None, 4, sh)[0]) for m in (0, 5, 10)]
        l0 = [len(F.build_burst(F.Header(seq=1), F.test_payload(1, 250), m, r, None, 4)[0]) for m in (0, 5, 10)]
        lens[label] = {"extra_samples": int(np.mean(np.array(ls) - np.array(l0))), "extra_ms": float(1e3 * np.mean(np.array(ls) - np.array(l0)) / FS),
                       "burst_ms_today": float(1e3 * np.mean(l0) / FS)}
    out["airtime"] = lens
    return out


def self_check():
    """Floor of the analysis: a pure in-channel tone at 10 kHz, band powers in the 34 kHz windows (images view), dBc."""
    t = np.arange(1 << 20)
    x = np.exp(2j * np.pi * 10e3 / FS * t)
    p, df = welch_mean(x)
    return {k: v for k, v in band_dbc(p, df, "images").items() if k.startswith("+c")}


def table(res, kind="mean", stream_="all", view="images"):
    rows = []
    for r in res:
        d = r["streams"][stream_][kind][view]
        rows.append((r["variant"], *[max(d["+c%dk" % c], d["-c%dk" % c]) for c in (40, 60, 80, 120)]))
    return rows


def plot(res, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(14, 5), sharey=True)
    pick = [r for r in res if r["variant"] in PLOTTED]
    for r in pick:
        s = r["psd_all"]
        ax[0].plot(np.array(s["f_hz"]) / 1e3, s["psd_db"], label=r["variant"], lw=0.8)
    ax[0].set_xlabel("offset kHz (device rate 226.4 kS/s, periodic spectrum)"); ax[0].set_ylabel("PSD dB re mean in-channel density")
    ax[0].set_title("Welch mean, all 11 modes x 3 rates"); ax[0].set_ylim(-140, 5); ax[0].grid(alpha=.3); ax[0].legend(fontsize=7)
    for r in pick:
        s = r["psd_all"]
        ax[1].plot(np.array(s["f_hz"]) / 1e3, s["psd_db"], lw=0.8)
    ax[1].set_xlim(15, 113); ax[1].set_ylim(-140, -40); ax[1].axhline(-53, color="k", ls="--", lw=0.6)
    ax[1].text(20, -51, "Lime pedestal -53 dB", fontsize=7)
    ax[1].set_xlabel("offset kHz"); ax[1].set_title("skirt"); ax[1].grid(alpha=.3)
    fig.tight_layout(); fig.savefig(path, dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bursts-per-mode", type=int, default=2)
    ap.add_argument("--variants", default="all", help="'all' or comma-free list separated by ';' (names contain commas), e.g. 'today;ramp=16,shape=hann2'")
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "tx_spectrum_20261028")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    names = VARIANTS if a.variants == "all" else a.variants.split(";")
    a.out.mkdir(parents=True, exist_ok=True)
    res = pmap(analyse, [(n, a.bursts_per_mode) for n in names], jobs=a.jobs)
    for r in res:   # keep the json small: the PSD curve only for the plotted variants
        if r["variant"] not in PLOTTED:
            r.pop("psd_all")
    summary = {"bursts_per_mode": a.bursts_per_mode, "fs": FS, "kaiser_beta": BETA, "self_check_tone_dbc": self_check(),
               "tables_dbc_c40_c60_c80_c120": {f"{k}_{v}_{s}": table(res, k, s, v) for k in ("mean", "maxhold") for v in ("images", "ideal") for s in ("all", "28.3k", "7.08k")},
               "variants": res}
    rnd = lambda o: ({k: rnd(v) for k, v in o.items()} if isinstance(o, dict) else [rnd(v) for v in o] if isinstance(o, (list, tuple))   # noqa: E731
                      else round(float(o), 2) if isinstance(o, (float, np.floating)) else o)
    (a.out / "summary.json").write_text(json.dumps(rnd(summary), separators=(",", ":")))
    plot(res, a.out / "spectra.png")
    for k in ("mean", "maxhold"):
        for v in ("images", "ideal"):
            print(f"\n{k} / {v} (all rates, worse side, 34 kHz windows at 40 60 80 120 kHz, dBc):")
            for row in table(res, k, "all", v):
                print(f"  {row[0]:<42}" + "".join(f"{x:9.1f}" for x in row[1:]))
    print("\nairtime extra per burst (ms) 28.3k / 14.15k / 7.08k:")
    for r in res:
        print(f"  {r['variant']:<42}" + "".join(f"{r['airtime'][k]['extra_ms']:8.2f}" for k in RATES))
    print("self check (tone at 10 kHz, dBc in windows):", summary["self_check_tone_dbc"])


if __name__ == "__main__":
    main()
