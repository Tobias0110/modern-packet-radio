# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Items 6/7 (task 0046): band survey and ADC-overload events of every recording of the site card (read-only, no TX).

Per recording: clip events (1 ms blocks with > 1 % clipped samples, merged < 50 ms, as analysis.overload), per event the spectrum
(peak, centroid, -10 / -20 dB width outside the own channel, power lower bound), background median / p99 PSD without the events,
narrow carriers in the median PSD. Output items678_survey.json (small). Usage: python3 items678_survey.py [--jobs N]"""
import argparse, csv, json, sys
from pathlib import Path
import numpy as np
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from modem import parallel
from analysis import overload as OV
K_DEFAULT = -63.31421
NF = 1024
CARD = REPO / "docs" / "onair-site-card.csv"


def psd_frames(x, nfft=NF):
    n = len(x) // nfft
    if n == 0:
        return np.zeros((0, nfft))
    w = np.hanning(nfft)
    X = np.fft.fftshift(np.fft.fft(x[:n * nfft].reshape(n, nfft) * w, axis=1), axes=1)
    return np.abs(X) ** 2 / (w @ w) / nfft          # mean-square power per bin (sum over bins = mean |x|^2)


def survey(rec):
    base = REPO / "recordings" / f"{rec}"
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())["global"] if base.with_suffix(".sigmf-meta").exists() else {}
    fs = meta.get("core:sample_rate", 250000.0)
    f0 = meta.get("sounder:frequency", 144.955e6)
    own = f0 + meta.get("sounder:signal_offset_hz", -75000.0)
    k = (meta.get("sounder:calibration") or {}).get("dbm_per_dbfs", K_DEFAULT)
    gain = (meta.get("sounder:gain_elements") or {}).get("TUNER")
    n = base.with_suffix(".cf32").stat().st_size // 8
    mm = np.memmap(base.with_suffix(".cf32"), np.complex64, "r", shape=(n,))
    chunk = int(fs * 10)
    mask_parts = []
    bg_sum = np.zeros(NF); bg_n = 0; bg_all = []
    # pass 1: clip mask
    blocks = []
    for lo in range(0, n, chunk):
        x = np.asarray(mm[lo:lo + chunk])
        m = OV.clip_mask(x, "rtlsdr")
        nb = int(round(OV.BLOCK_S * fs)); nbk = len(m) // nb
        blocks.append(m[:nbk * nb].reshape(nbk, nb).mean(1))
    fr_blk = np.concatenate(blocks)
    iv = OV.clip_intervals(np.repeat(fr_blk > 0.01, int(round(OV.BLOCK_S * fs))), fs)
    ev = []
    freqs = (np.fft.fftshift(np.fft.fftfreq(NF, 1 / fs)) + f0) / 1e6
    away = (np.abs(freqs * 1e6 - own) > 22e3) & (np.abs(freqs * 1e6 - f0) > 4e3)
    ev_mask = np.zeros(n // NF + 1, bool)
    for a, b in iv:
        i0, i1 = int(a * fs), min(int(b * fs), n)
        ev_mask[i0 // NF:i1 // NF + 1] = True
        e = {"start_s": a, "dur_s": b - a}
        seg = np.asarray(mm[i0:i1]); P = psd_frames(seg)
        if len(P) < 1:
            ev.append(e); continue
        pm = P.mean(0); pdb = 10 * np.log10(pm + 1e-20) + k
        sm = np.convolve(pm, np.ones(7) / 7, "same")
        j = np.argmax(np.where(away, sm, 0))
        pk = sm[j]
        e["peak_mhz"] = float(freqs[j])
        for d in (10, 20):
            ok = np.flatnonzero(sm >= pk * 10 ** (-d / 10))
            lo_i = j
            while lo_i > 0 and sm[lo_i - 1] >= pk * 10 ** (-d / 10): lo_i -= 1
            hi_i = j
            while hi_i < NF - 1 and sm[hi_i + 1] >= pk * 10 ** (-d / 10): hi_i += 1
            e[f"w{d}_khz"] = float((hi_i - lo_i + 1) * fs / NF / 1e3)
        e["total_dbm"] = float(10 * np.log10(np.mean(np.abs(seg) ** 2)) + k)
        e["clip_frac"] = float(np.mean(OV.clip_mask(seg, "rtlsdr")))
        ev.append(e)
    # pass 2: background PSD without events (every 4th frame)
    allP = []
    for lo in range(0, n, chunk):
        x = np.asarray(mm[lo:lo + chunk])
        P = psd_frames(x)
        idx = np.arange(lo // NF, lo // NF + len(P))
        P = P[~ev_mask[np.minimum(idx, len(ev_mask) - 1)]][::4]
        if len(P):
            allP.append(P.astype(np.float32))
    P = np.concatenate(allP) if allP else np.zeros((1, NF), np.float32)
    med = np.median(P, 0); p99 = np.percentile(P, 99, axis=0); mx = P.max(0)
    db = lambda v: 10 * np.log10(v + 1e-20) + k
    # narrow carriers: median PSD > local floor (median of +-40 bins) + 6 dB, outside own channel
    from scipy import ndimage
    fl = ndimage.median_filter(med, 81, mode="nearest")
    car = [(float(freqs[i]), float(10 * np.log10(med[i] / fl[i]))) for i in np.flatnonzero(away & (med > fl * 4) & (np.arange(NF) > 20) & (np.arange(NF) < NF - 20))]
    # strong out-of-channel excursions (max-hold) per 100 kHz band
    out_p99 = float(db(p99[away].max())); out_mx = float(db(mx[away].max()))
    return {"rec": rec, "fs": fs, "f0": f0, "own_hz": own, "tuner": gain, "k": k, "dur_s": n / fs, "clip_events": ev,
            "clip_event_s": float(sum(e["dur_s"] for e in ev)), "carriers": car,
            "out_of_channel_max_hold_dbm_per_bin": out_mx, "out_p99_dbm_per_bin": out_p99,
            "median_floor_dbm_per_bin": float(np.median(db(med[away])))}


def main():
    ap = argparse.ArgumentParser(); parallel.add_jobs_argument(ap); a = ap.parse_args()
    recs = []
    for r in csv.DictReader(open(CARD)):
        rd = "rec_" + r["run_dir"].split("field_rec_")[-1].split("noise_rec_")[-1]
        if (REPO / "recordings" / f"{rd}.cf32").exists() and r["run_id"].startswith(("FC_", "NC_")):
            recs.append(rd)
    recs = sorted(set(recs))
    out = parallel.pmap(survey, [f"{r}" for r in recs], jobs=a.jobs)
    (Path(__file__).parent / "items678_survey.json").write_text(json.dumps(out, indent=1))
    print(len(out), "recordings")


if __name__ == "__main__":
    main()
