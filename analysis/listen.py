# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""RX-only spectrum statistics of the test channel and its surroundings (task 0008); no TX is ever configured.

    python3 -m analysis.listen --duration 900 --gain 25                  RTL-SDR, 144.925 MHz, 1.024 MS/s
    python3 -m analysis.listen --duration 20 --cal-freq 144.800e6 --ppm 0

Streams the receiver in chunks and never stores the full I/Q. Every second: Welch PSD (Hann, 50 % overlap, 1 kHz bins,
dB re full-scale^2/Hz, centre bins flattened) and a max-hold over 32-segment sub-blocks (about 32 ms). From the series:
per-bin mean / max / percentiles, noise floor, occupancy of 12.5 and 25 kHz channels, persistent carriers, verdict on the
planned channel 144.908-144.942 MHz. Raw I/Q (cs8, 10 s) is kept at the start, at the end and on a few triggers under
recordings/ (git-ignored). Results go to analysis/results/listen_<UTC>/.

Definitions (the same ones are written to summary.json):
 * Clipping: fraction of complex samples with |I| or |Q| >= 0.99 after scaling the 8-bit values as (v - 127.4) / 128
   (the scaling of SoapyRTLSDR), i.e. raw codes 0 or 255 (255 -> 0.9961, 0 -> -0.9953, 254 -> 0.9883). CU8 is read natively.
 * Floor per bin: 10th percentile over time of the 1 s PSD (dB), then a 101-bin (101 kHz) running median over frequency, which
   removes persistent narrow carriers and follows the receiver's band-edge roll-off. Floor of a channel: the same bins summed.
 * Occupancy (power rule): fraction of seconds where the channel power (sum of the 1 s PSD over the bins whose centre lies in
   the channel) is more than --threshold-db above the channel floor. Occupancy (peak rule): fraction of seconds where the
   max-hold of any bin of the channel exceeds that bin's floor by more than the threshold (catches bursts shorter than 1 s).
 * planned_channel_free: both occupancies of 144.908-144.942 MHz are <= 1 % of the seconds.
"""
import argparse
import json
import math
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy import fft as sfft
from scipy.ndimage import median_filter

from analysis.record import MIN_DEVICE_RATE, REPO, pick_rate
from sounder import common as C
from sounder.sigmf import utc_now, write_meta
from sounder.soapy import open_device

PLANNED = (144.908e6, 144.942e6)  # Hz, 34 kHz occupied bandwidth (default channel)
CHANNEL_BW = 34e3        # Hz, occupied bandwidth of the planned channel for any centre frequency
LBT_MAX_OVER_FLOOR_DB = 10.0  # listen-before-talk: any second more than this above the channel floor = occupied
CLIP_LEVEL = 0.99
SUB = 32                 # Welch segments per max-hold sub-block
FLOOR_PCT = 10
PCTS = (5, 10, 50, 90, 99)
FLOOR_SPAN_BINS = 101
FREE_MAX_FRAC = 0.01
EDGE_HZ = 460e3          # receiver roll-off / aliasing beyond this offset from the tuned centre
KNOWN = [(144.775e6, 144.825e6, "APRS 144.800"), (144.400e6, 144.491e6, "beacon segment")]


def label(f):
    """Name of the known service at f (Hz) or ''."""
    return next((n for lo, hi, n in KNOWN if lo <= f <= hi), "")


class Listener:
    """Takes chunks of complex samples (full scale +-1) and accumulates one PSD and one max-hold per second."""

    def __init__(self, fs=1.024e6, center=C.CENTER_FREQ, threshold_db=10.0, raw_seconds=10, max_triggers=3,
                 min_trigger_gap=60, on_snippet=None, channel=PLANNED):
        self.fs, self.center, self.thr = fs, center, threshold_db
        self.nfft = 2 ** round(math.log2(fs / 1e3))   # about 1 kHz bins
        self.nsec = int(round(fs))
        self.win = np.hanning(self.nfft).astype(np.float32)
        self.scale = 1.0 / (fs * float(np.sum(self.win ** 2)))
        self.freqs = center + (np.arange(self.nfft) - self.nfft // 2) * fs / self.nfft
        self.pmask = (self.freqs >= channel[0]) & (self.freqs < channel[1])
        self.raw_seconds, self.max_triggers, self.gap = raw_seconds, max_triggers, min_trigger_gap
        self.on_snippet = on_snippet or (lambda *a: None)
        self.buf, self.nbuf = [], 0
        self.psd, self.mx, self.clip, self.planned_db = [], [], [], []
        self.start_blocks, self.ring = [], deque(maxlen=max(raw_seconds, 1))
        self.active, self.triggers, self.last_trigger = [], [], -10 ** 9

    def feed(self, x):
        self.buf.append(np.asarray(x, np.complex64))
        self.nbuf += len(x)
        while self.nbuf >= self.nsec:
            data = np.concatenate(self.buf)
            self.buf, self.nbuf = [data[self.nsec:]], len(data) - self.nsec
            self._second(data[:self.nsec])

    def _second(self, x):
        s = len(self.psd)
        self.clip.append(float(np.mean((np.abs(x.real) >= CLIP_LEVEL) | (np.abs(x.imag) >= CLIP_LEVEL))))
        n = self.nfft
        seg = np.lib.stride_tricks.sliding_window_view(x, n)[::n // 2] * self.win
        p = np.abs(sfft.fft(seg, axis=1, workers=-1)) ** 2 * self.scale
        k = len(p) // SUB
        mx = p[:k * SUB].reshape(k, SUB, n).mean(1).max(0)
        psd = sfft.fftshift(p.mean(0).astype(np.float32))
        mx = sfft.fftshift(mx.astype(np.float32))
        for a in (psd, mx):  # flatten the DC spike and its Hann leakage (3 centre bins)
            c = n // 2
            a[c - 1:c + 2] = 0.5 * (a[c - 2] + a[c + 2])
        self.psd.append(10 * np.log10(np.maximum(psd, 1e-20)))
        self.mx.append(10 * np.log10(np.maximum(mx, 1e-20)))
        self.planned_db.append(10 * np.log10(max(psd[self.pmask].sum() * self.fs / n, 1e-20)))
        self._raw(s, x)

    def _raw(self, s, x):
        blk = np.clip(np.round(x.view(np.float32) * 128), -128, 127).astype(np.int8)  # interleaved I/Q
        if len(self.start_blocks) < self.raw_seconds:
            self.start_blocks.append(blk)
            if len(self.start_blocks) == self.raw_seconds:
                self.on_snippet("start", np.concatenate(self.start_blocks), 0)
        self.ring.append(blk)
        for a in list(self.active):
            a[1].append(blk)
            if len(a[1]) == self.raw_seconds:
                self.on_snippet(f"trigger_{a[0]:05d}s", np.concatenate(a[1]), a[0])
                self.active.remove(a)
        ref = self.planned_db[:-1]
        if (self.raw_seconds and len(ref) >= 10 and len(self.triggers) < self.max_triggers
                and s - self.last_trigger >= self.gap and self.planned_db[-1] > np.median(ref) + self.thr):
            self.triggers.append(s)
            self.last_trigger = s
            self.active.append((s, [blk]))

    def finish(self):
        """Flush snippets and return the series (a partial last second is dropped)."""
        if self.raw_seconds and self.psd:
            if len(self.start_blocks) < self.raw_seconds:  # run shorter than the snippet
                self.on_snippet("start", np.concatenate(self.start_blocks), 0)
            self.on_snippet("end", np.concatenate(self.ring), len(self.psd) - len(self.ring))
            for a in self.active:
                self.on_snippet(f"trigger_{a[0]:05d}s", np.concatenate(a[1]), a[0])
        return {"freqs": self.freqs, "psd_db": np.array(self.psd), "max_db": np.array(self.mx),
                "clip": np.array(self.clip), "planned_db": np.array(self.planned_db)}


def local_floor(psd_db):
    """Per-bin floor: 10th percentile over time, running median over frequency."""
    return median_filter(np.percentile(psd_db, FLOOR_PCT, axis=0), size=FLOOR_SPAN_BINS, mode="nearest")


def channel_stats(freqs, psd_db, max_db, floor_db, lo, hi, thr):
    """Occupancy (power and peak rule), maximum excess over the floor and floor power of the channel [lo, hi) Hz."""
    m = (freqs >= lo) & (freqs < hi)
    df = freqs[1] - freqs[0]
    p = 10 * np.log10((10 ** (psd_db[:, m] / 10)).sum(1) * df)
    fl = 10 * np.log10((10 ** (floor_db[m] / 10)).sum() * df)
    pk = (max_db[:, m] - floor_db[m]).max(1)
    return {"lo_hz": lo, "hi_hz": hi, "n_bins": int(m.sum()), "occupancy_power": float(np.mean(p - fl > thr)),
            "occupancy_peak": float(np.mean(pk > thr)), "max_power_over_floor_db": float(np.max(p - fl)),
            "max_peak_over_floor_db": float(np.max(pk)), "mean_power_over_floor_db": float(np.mean(p - fl)),
            "floor_dbfs": float(fl), "edge": bool(np.abs(freqs[m] - freqs[len(freqs) // 2]).max() > EDGE_HZ)}


def channel_table(freqs, psd_db, max_db, floor_db, width, thr):
    """All channels of `width` Hz on the absolute raster n * width that lie inside the span."""
    n0, n1 = math.ceil((freqs[0] - 500 + width / 2) / width), math.floor((freqs[-1] + 500 - width / 2) / width)
    rows = []
    for n in range(n0, n1 + 1):
        c = n * width
        r = channel_stats(freqs, psd_db, max_db, floor_db, c - width / 2, c + width / 2, thr)
        if r["n_bins"]:
            rows.append({"centre_hz": c, **r})
    return rows


def find_carriers(freqs, psd_db, floor_db, thr, min_frac=0.05):
    """Groups of adjacent bins that are > thr above the floor in at least min_frac of the seconds."""
    ex = psd_db - floor_db
    frac = np.mean(ex > thr, axis=0)
    cand = np.flatnonzero(frac >= min_frac)
    groups, cur = [], []
    for i in cand:
        if cur and i - cur[-1] > 2:
            groups.append(cur)
            cur = []
        cur.append(i)
    if cur:
        groups.append(cur)
    lin = 10 ** (psd_db / 10)
    out = []
    for g in groups:
        w = lin[:, g].mean(0)
        f = float(np.sum(freqs[g] * w) / np.sum(w))
        pk = g[int(np.argmax(frac[g]))]
        out.append({"freq_hz": f, "bw_khz": float((len(g) * (freqs[1] - freqs[0])) / 1e3),
                    "fraction": float(frac[g].max()), "persistent": bool(frac[g].max() >= 0.5),
                    "mean_excess_db": float(10 * np.log10(lin[:, pk].mean()) - floor_db[pk]),
                    "max_excess_db": float(ex[:, g].max()), "label": label(f)})
    return sorted(out, key=lambda c: -c["fraction"])


def estimate_ppm(x, fs, tuned_hz, cal_hz, search_hz=20e3, nmax=1 << 22):
    """Frequency error (ppm) of a known carrier cal_hz in samples x tuned to tuned_hz: positive = appears too high.
    Hann window, zero-padded FFT of up to ~4 s, parabolic interpolation of the log magnitude."""
    x = np.asarray(x[:nmax], np.complex64)
    n = 1 << int(math.ceil(math.log2(len(x))))
    spec = np.abs(sfft.fft(x * np.hanning(len(x)).astype(np.float32), n))
    f = sfft.fftfreq(n, 1 / fs)
    exp = cal_hz - tuned_hz
    idx = np.flatnonzero(np.abs(f - exp) <= search_hz)
    k = idx[np.argmax(spec[idx])]
    a, b, c = np.log(spec[[k - 1, k, (k + 1) % n]] + 1e-30)
    peak = f[k] + (0.5 * (a - c) / (a - 2 * b + c)) * fs / n
    return {"measured_offset_hz": float(peak), "expected_offset_hz": float(exp),
            "error_hz": float(peak - exp), "ppm_error": float((peak - exp) / cal_hz * 1e6)}


def analyse(res, thr, center, channel=PLANNED):
    """Run-level statistics from Listener.finish(); `channel` = (lo, hi) in Hz is the planned channel."""
    f, psd, mx = res["freqs"], res["psd_db"], res["max_db"]
    floor = local_floor(psd)
    perc = {p: np.percentile(psd, p, axis=0) for p in PCTS}
    mean_db = 10 * np.log10((10 ** (psd / 10)).mean(0))
    planned = channel_stats(f, psd, mx, floor, *channel, thr)
    w = channel[1] - channel[0]
    nb = {"lower": channel_stats(f, psd, mx, floor, channel[0] - w, channel[0], thr),
          "upper": channel_stats(f, psd, mx, floor, channel[1], channel[1] + w, thr)}
    planned["free"] = bool(planned["occupancy_power"] <= FREE_MAX_FRAC and planned["occupancy_peak"] <= FREE_MAX_FRAC)
    return {"floor": floor, "mean_db": mean_db, "perc": perc, "planned": planned, "neighbours": nb,
            "ch12k5": channel_table(f, psd, mx, floor, 12.5e3, thr), "ch25k": channel_table(f, psd, mx, floor, 25e3, thr),
            "carriers": find_carriers(f, psd, floor, thr)}


# ---------------------------------------------------------------- outputs

def write_csv(path, rows):
    cols = ["centre_hz", "lo_hz", "hi_hz", "n_bins", "occupancy_power", "occupancy_peak", "max_power_over_floor_db",
            "max_peak_over_floor_db", "mean_power_over_floor_db", "floor_dbfs", "edge"]
    with open(path, "w") as fh:
        fh.write(",".join(cols) + "\n")
        for r in rows:
            fh.write(",".join(f"{r[c]:.6g}" if isinstance(r[c], float) else str(r[c]) for c in cols) + "\n")


def plots(out, res, st):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import INK, MUTED, SERIES, style
    f, psd = res["freqs"] / 1e6, res["psd_db"]
    pl = [x / 1e6 for x in PLANNED]

    fig, ax = plt.subplots(figsize=(9, 5))
    im = ax.imshow(psd, aspect="auto", origin="lower", extent=[f[0], f[-1], 0, len(psd)], cmap="viridis",
                   vmin=float(np.median(st["floor"])) - 3, vmax=float(np.percentile(psd, 99.9)))
    for x in pl:
        ax.axvline(x, color="#ffffff", lw=1, ls="--")
    style(ax, "Waterfall (1 s PSD, dB re FS^2/Hz); dashed: planned channel", "Frequency (MHz)", "Time (s)")
    ax.grid(False)
    fig.colorbar(im, ax=ax, label="dB")
    fig.tight_layout()
    fig.savefig(out / "waterfall.png", dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 4.5))
    ax.axvspan(*pl, color="#e4e3de", alpha=0.7)
    for i, p in enumerate((10, 50, 90, 99)):
        ax.plot(f, st["perc"][p], color=SERIES[i], lw=1.2, label=f"{p} %")
    ax.plot(f, res["max_db"].max(0), color=INK, lw=0.6, label="max-hold")
    ax.plot(f, st["floor"], color=MUTED, lw=1.2, ls="--", label="floor (local median of 10 %)")
    style(ax, "Noise floor and percentiles per 1 kHz bin", "Frequency (MHz)", "dB re FS^2/Hz")
    ax.legend(frameon=False, ncol=3, fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "noise_floor.png", dpi=130)
    plt.close(fig)

    fig, axs = plt.subplots(2, 1, figsize=(9, 5.5), sharex=True)
    for ax, key, w in zip(axs, ("ch12k5", "ch25k"), (12.5, 25)):
        rows = st[key]
        c = [r["centre_hz"] / 1e6 for r in rows]
        ax.axvspan(*pl, color="#e4e3de", alpha=0.7)
        ax.bar(c, [100 * r["occupancy_power"] for r in rows], width=w / 1e3 * 0.8, color=SERIES[0], label="power rule")
        ax.plot(c, [100 * r["occupancy_peak"] for r in rows], color=SERIES[1], marker="o", ms=3, lw=0, label="peak rule")
        style(ax, f"Occupancy of {w} kHz channels (> threshold above floor)", "", "% of seconds")
        ax.legend(frameon=False, fontsize=8)
    axs[1].set_xlabel("Frequency (MHz)", color=MUTED)
    fig.tight_layout()
    fig.savefig(out / "occupancy.png", dpi=130)
    plt.close(fig)


def write_outputs(out, res, st, meta):
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "psd_timeseries.npz", freqs_hz=res["freqs"], psd_db=res["psd_db"].astype(np.float16),
                        max_db=res["max_db"].astype(np.float16), clip_fraction=res["clip"],
                        planned_db=res["planned_db"].astype(np.float32), units="dB re full-scale^2/Hz, 1 s Welch")
    write_csv(out / "occupancy_12k5.csv", st["ch12k5"])
    write_csv(out / "occupancy_25k.csv", st["ch25k"])
    clip = res["clip"]
    pl = st["planned"]
    summary = {**meta, "seconds": len(clip),
               "clipping": {"mean_fraction": float(clip.mean()), "max_fraction": float(clip.max()),
                            "seconds_with_clipping": int((clip > 0).sum()), "level": CLIP_LEVEL},
               "floor": {"median_dbfs_per_hz": float(np.median(st["floor"])), "rule": f"p{FLOOR_PCT} over time, "
                         f"{FLOOR_SPAN_BINS}-bin running median over frequency"},
               "percentile_curves_dbfs_per_hz": {f"p{p}": {"median_over_span": float(np.median(v))}
                                                 for p, v in st["perc"].items()},
               "planned_channel": pl, "planned_channel_free": pl["free"],
               "planned_channel_free_rule": f"occupancy_power and occupancy_peak <= {FREE_MAX_FRAC} "
                                            f"(threshold {meta['threshold_db']} dB over floor)",
               "neighbours": st["neighbours"], "carriers": st["carriers"],
               "dc_flatten_bins": 3,
               "occupancy_12k5_top": sorted(st["ch12k5"], key=lambda r: -r["occupancy_power"])[:10],
               "occupancy_25k_top": sorted(st["ch25k"], key=lambda r: -r["occupancy_power"])[:10]}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    plots(out, res, st)
    return summary


# ---------------------------------------------------------------- device

def to_cf32(raw, fmt):
    """Native 8-bit pairs to complex full scale +-1: CU8 (v - 127.4) / 128 as SoapyRTLSDR does, CS8 v / 128."""
    off = 127.4 if fmt == "CU8" else 0.0
    return ((raw[0::2].astype(np.float32) - off) + 1j * (raw[1::2].astype(np.float32) - off)) / 128


def stream_chunks(dev, st, total, fmt, soapy, stats, chunk=1 << 17):
    """Continuous RX stream (activated once, no gaps): yields chunks of `chunk` samples (CU8 / CS8 pairs or complex64).
    stats['overflows'] counts driver overflows (dropped samples)."""
    per = 1 if fmt == "CF32" else 2
    mtu = dev.getStreamMTU(st)
    done, stalls = 0, 0
    dev.activateStream(st)
    try:
        while done < total:
            n = min(chunk, total - done)
            buf = np.empty(n, np.complex64) if fmt == "CF32" else np.empty(n * 2, np.uint8 if fmt == "CU8" else np.int8)
            i = 0
            while i < n:
                sr = dev.readStream(st, [buf[i * per:]], min(mtu, n - i), timeoutUs=1_000_000)
                if sr.ret == soapy.SOAPY_SDR_OVERFLOW:
                    stats["overflows"] += 1
                    continue
                if sr.ret == soapy.SOAPY_SDR_TIMEOUT or sr.ret == 0:
                    stalls += 1
                    if stalls > 5:
                        raise RuntimeError("readStream: repeated timeouts")
                    continue
                if sr.ret < 0:
                    raise RuntimeError(f"readStream: {soapy.errToStr(sr.ret)}")
                stalls = 0
                i += sr.ret
            done += n
            yield buf
    finally:
        dev.deactivateStream(st)


def channel_occupied(st):
    """Listen-before-talk rule on the planned-channel statistics of analyse(): occupied if the power or the peak
    occupancy exceeds FREE_MAX_FRAC (1 % of the seconds, both more than the threshold above the floor) or any second
    is more than LBT_MAX_OVER_FLOOR_DB above the channel floor."""
    return bool(st["occupancy_power"] > FREE_MAX_FRAC or st["occupancy_peak"] > FREE_MAX_FRAC
                or st["max_power_over_floor_db"] > LBT_MAX_OVER_FLOOR_DB)


def listen_channel(seconds, freq=C.CENTER_FREQ, gain=25.0, device="rtlsdr", rate=1.024e6, ppm=0.0, threshold_db=10.0,
                   offset_hz=200e3, gain_check=None):
    """Listen on the channel of CHANNEL_BW around `freq` for `seconds` (RX only) and return its statistics (the
    "planned" dict of analyse(), plus run data). The receiver is tuned `offset_hz` above `freq` so that the DC spike
    is not on the channel. No files are written. `gain_check(gain_elements)`, if given, is called with the read-back gain
    elements right after the gain is set and before streaming; it may raise to abort (device is closed)."""
    import SoapySDR  # imported here so tests can substitute a fake module
    RX = SoapySDR.SOAPY_SDR_RX
    stats = {"overflows": 0}
    dev = open_device(SoapySDR, {"driver": device})
    st = None
    try:
        fmts = dev.getStreamFormats(RX, 0)
        fmt = next(f for f in ("CU8", "CS8", "CF32") if f in fmts)
        dev_rate, decim = pick_rate(dev.getSampleRateRange(RX, 0), rate, MIN_DEVICE_RATE.get(device, 0.0))
        if decim > 1:
            raise RuntimeError(f"{device}: rate {rate:g} is not offered directly (needs decimation)")
        dev.setSampleRate(RX, 0, dev_rate)
        dev.setFrequency(RX, 0, freq + offset_hz)
        if ppm:
            dev.setFrequencyCorrection(RX, 0, ppm)
        dev.setGainMode(RX, 0, False)
        dev.setGain(RX, 0, gain)
        fs, center, g = dev.getSampleRate(RX, 0), dev.getFrequency(RX, 0), dev.getGain(RX, 0)
        elements = {n: dev.getGain(RX, 0, n) for n in dev.listGains(RX, 0)} if hasattr(dev, "listGains") else {}
        if gain_check is not None:
            gain_check(elements)
        st = dev.setupStream(RX, getattr(SoapySDR, "SOAPY_SDR_" + fmt), [0])
        channel = (freq - CHANNEL_BW / 2, freq + CHANNEL_BW / 2)
        lis = Listener(fs, center, threshold_db, raw_seconds=0, channel=channel)
        for chunk in stream_chunks(dev, st, int(round(seconds * fs)), fmt, SoapySDR, stats):
            lis.feed(chunk if fmt == "CF32" else to_cf32(chunk, fmt))
    finally:
        if st is not None:
            dev.closeStream(st)
        if hasattr(dev, "close"):
            dev.close()
        del dev
    res = lis.finish()
    if not len(res["psd_db"]):
        raise RuntimeError("listen shorter than one second: nothing to analyse")
    out = analyse(res, threshold_db, center, channel)["planned"]
    return out | {"channel_hz": list(channel), "seconds": len(res["psd_db"]), "device": device, "gain_db": g,
                  "gain_elements": elements, "threshold_db": threshold_db, "tuned_hz": center, "overflows": stats["overflows"],
                  "clip_max_fraction": float(res["clip"].max())}


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="python -m analysis.listen", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--duration", type=float, default=900.0, help="seconds")
    p.add_argument("--gain", type=float, default=25.0, help="overall gain, dB (manual, no AGC)")
    p.add_argument("--ppm", type=float, default=0.0, help="frequency correction passed to the driver, ppm")
    p.add_argument("--freq", type=float, default=C.CENTER_FREQ, help="centre frequency, Hz")
    p.add_argument("--rate", type=float, default=1.024e6, help="sample rate, S/s")
    p.add_argument("--device", choices=["rtlsdr", "hackrf"], default="rtlsdr")
    p.add_argument("--out", type=Path, help="result folder (default analysis/results/listen_<UTC>)")
    p.add_argument("--raw-dir", type=Path, default=REPO / "recordings", help="folder for raw I/Q snippets (git-ignored)")
    p.add_argument("--raw-seconds", type=int, default=10, help="length of the start / end / trigger snippets; 0 = none")
    p.add_argument("--threshold-db", type=float, default=10.0, help="occupancy threshold over the floor")
    p.add_argument("--cal-freq", type=float, help="known carrier (Hz) to measure the ppm error from the start snippet")
    return p.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    import SoapySDR  # imported here so tests can substitute a fake module
    RX = SoapySDR.SOAPY_SDR_RX
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = a.out or REPO / "analysis" / "results" / f"listen_{stamp}"
    raw_seconds = max(a.raw_seconds, 4) if a.cal_freq else a.raw_seconds
    stats = {"overflows": 0}
    snippets = {}

    def on_snippet(name, blk, s0):
        a.raw_dir.mkdir(parents=True, exist_ok=True)
        base = a.raw_dir / f"listen_{stamp}_{name}"
        blk.tofile(base.with_suffix(".cs8"))
        write_meta(base.with_suffix(".sigmf-meta"), sample_rate=fs, center_freq=center, start_time=start,
                   description=f"analysis.listen {name} (cs8, I/Q interleaved)", dataset=base.name + ".cs8",
                   sounder={"second_in_run": s0, "format": "cs8 (int8 = round(128 * x))"}, hw=a.device)
        m = json.loads(base.with_suffix(".sigmf-meta").read_text())
        m["global"]["core:datatype"] = "ci8"
        base.with_suffix(".sigmf-meta").write_text(json.dumps(m, indent=2) + "\n")
        snippets[name] = {"file": str(base.with_suffix(".cs8")), "start_second": s0}

    dev = open_device(SoapySDR, {"driver": a.device})
    st = None
    try:
        fmts = dev.getStreamFormats(RX, 0)
        fmt = next(f for f in ("CU8", "CS8", "CF32") if f in fmts)  # 8-bit natively where offered (exact clip counting)
        dev_rate, decim = pick_rate(dev.getSampleRateRange(RX, 0), a.rate, MIN_DEVICE_RATE.get(a.device, 0.0))
        if decim > 1:
            raise SystemExit(f"{a.device}: --rate {a.rate:g} is not offered directly (needs decimation)")
        dev.setSampleRate(RX, 0, dev_rate)
        dev.setFrequency(RX, 0, a.freq)
        if a.ppm:
            dev.setFrequencyCorrection(RX, 0, a.ppm)
        dev.setGainMode(RX, 0, False)  # manual gain, never AGC
        dev.setGain(RX, 0, a.gain)
        gains = {n: dev.getGain(RX, 0, n) for n in dev.listGains(RX, 0)}
        gain = dev.getGain(RX, 0)
        fs, center = dev.getSampleRate(RX, 0), dev.getFrequency(RX, 0)
        print(f"{a.device}: tuned {center / 1e6:.6f} MHz, rate {fs:g} S/s, stream {fmt}, gain {gain:.1f} dB {gains}, "
              f"ppm {a.ppm:g}, {a.duration:g} s")
        info = {"hardware_info": {str(k): str(v) for k, v in dict(dev.getHardwareInfo()).items()},
                "driver_key": dev.getDriverKey(), "hardware_key": dev.getHardwareKey()}
        st = dev.setupStream(RX, getattr(SoapySDR, "SOAPY_SDR_" + fmt), [0])
        lis = Listener(fs, center, a.threshold_db, raw_seconds, on_snippet=on_snippet)
        start, t0 = utc_now(), datetime.now(timezone.utc)
        for chunk in stream_chunks(dev, st, int(round(a.duration * fs)), fmt, SoapySDR, stats):
            lis.feed(chunk if fmt == "CF32" else to_cf32(chunk, fmt))
        end = utc_now()
    finally:
        if st is not None:
            dev.closeStream(st)
        if hasattr(dev, "close"):
            dev.close()
        del dev
    res = lis.finish()
    if not len(res["psd_db"]):
        raise SystemExit("run shorter than one second: nothing to analyse")
    stt = analyse(res, a.threshold_db, center)
    cal = None
    if a.cal_freq:
        blk = np.concatenate(lis.start_blocks)
        x = blk[0::2].astype(np.float32) / 128 + 1j * (blk[1::2].astype(np.float32) / 128)
        cal = {"cal_freq_hz": a.cal_freq, "applied_driver_ppm": a.ppm, **estimate_ppm(x, fs, center, a.cal_freq),
               "note": "ppm_error > 0: carrier appears above its true frequency, measured with the driver ppm "
                       "given in applied_driver_ppm (residual error); sign of the driver correction to be verified"}
        print(f"calibration: {cal['measured_offset_hz']:.1f} Hz vs {cal['expected_offset_hz']:.1f} Hz expected, "
              f"{cal['ppm_error']:+.2f} ppm (driver ppm {a.ppm:g})")
    local = t0.astimezone()
    meta = {"start_utc": start, "end_utc": end, "time_of_day": {"utc": t0.strftime("%H:%M:%S"),
            "local": local.isoformat(timespec="seconds"), "weekday": local.strftime("%A")},
            "device": a.device, **info, "stream_format": fmt, "sample_rate": fs, "center_hz": center, "gain_db": gain,
            "gain_elements": gains, "agc": False, "ppm_driver": a.ppm, "calibration": cal, "overflows": stats["overflows"],
            "threshold_db": a.threshold_db, "bin_hz": fs / lis.nfft, "span_hz": [float(res["freqs"][0]),
                                                                                  float(res["freqs"][-1])],
            "raw_snippets": snippets, "triggers_s": lis.triggers, "command": "python3 -m analysis.listen"}
    s = write_outputs(out, res, stt, meta)
    c = s["clipping"]
    print(f"{s['seconds']} s, clipping mean {c['mean_fraction']:.2e} (max {c['max_fraction']:.2e}), floor "
          f"{s['floor']['median_dbfs_per_hz']:.1f} dBFS^2/Hz, overflows {stats['overflows']}")
    p = s["planned_channel"]
    print(f"planned channel 144.908-144.942: occupancy power {p['occupancy_power']:.3f} peak {p['occupancy_peak']:.3f}, "
          f"max {p['max_power_over_floor_db']:.1f} dB over floor -> free: {s['planned_channel_free']}")
    for car in s["carriers"][:10]:
        print(f"  carrier {car['freq_hz'] / 1e6:.4f} MHz  {car['fraction']:.2f} of time  +{car['mean_excess_db']:.0f} dB  "
              f"{car['label']}")
    print(f"wrote {out}")
    return out


if __name__ == "__main__":
    main()
