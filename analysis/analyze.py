# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Channel analysis of a sounder recording (task 0002).

    python3 -m analysis.analyze recording.cf32 [--offset HZ] [--max-frames N] [--out DIR]

Reads <file>.sigmf-meta when present (sample rate, frame parameters, nominal signal offset). Steps: frame candidates
with coarse CFO (+-14 kHz), robust fit of the frame grid (gives the sample-clock offset) and of the CFO over time;
then per frame of the grid: timing (+-2 symbols) and fine CFO, header decode (15-tap equalizer trained on the
preamble; counters come from the majority offset between header counter and grid index), LS channel estimate on 31 T/2 taps over the
whole frame, delay spread at 34 kHz resolution, SINR single-tap and 15-tap equalizer (sim/cmp2.py definition).
Outputs in DIR (default analysis/results/<recording name>/): frames.csv, summary.json, fading_cdf.png,
delay_spread.png, sinr.png, doppler.png. Metric definitions: analysis/README.md.
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder.coding import prbs15_period
from sounder.frame import decode_header, frame_symbols
from sounder.qam import qam_demap

from . import chanest, gps, metrics, sync
from .sinr import NTAPS, NTRAIN, frame_sinr

REPO = Path(__file__).resolve().parent.parent
PAD_SYMBOLS = 40              # margin before and after each frame segment, symbols


def equalize_frame(mf, start, cfg, sps=C.SPS, ntaps=NTAPS):
    """All symbols of the frame through a T/2 equalizer trained on the preamble (for header decoding)."""
    lay = C.frame_layout(cfg)
    step = sps // 2
    idx = start + np.arange(lay.length) * sps
    F = mf[idx[:, None] + (np.arange(ntaps)[None, :] - ntaps // 2) * step]
    A, b = F[:NTRAIN], C.PREAMBLE_SYMBOLS[:NTRAIN]
    lam = 1e-2 * np.real(np.trace(A.conj().T @ A)) / ntaps
    w = np.linalg.solve(A.conj().T @ A + lam * np.eye(ntaps), A.conj().T @ b)
    return F @ w


def counter_from_payload(eq_symbols, cfg, min_corr=0.3):
    """Frame counter from hard-decided payload bits: their offset in the PRBS-15 period (circular correlation)
    divided by the payload bits per frame (invertible mod 32767 for 800 / 1600 / 2400 bits). Counter modulo 32767;
    None if the correlation peak is weak or the payload carries a CRC-32."""
    if cfg.crc32:
        return None
    period = prbs15_period()
    n = len(period)
    bits = qam_demap(eq_symbols[C.frame_layout(cfg).kind == C.PAYLOAD], cfg.bits_per_symbol)
    a = np.zeros(n)
    a[:len(bits)] = 1.0 - 2.0 * bits
    c = np.fft.ifft(np.fft.fft(1.0 - 2.0 * period) * np.conj(np.fft.fft(a))).real
    off = int(np.argmax(c))
    if c[off] < min_corr * len(bits):
        return None
    return off * pow(cfg.payload_prbs_bits, -1, n) % n


def analyze(x, fs, offset, cfg, sps=C.SPS, max_frames=None, stats=None, on_frame=None):
    """Two passes: (1) detect candidates, refine them, fit the frame grid and the CFO over time; (2) visit every
    frame of the grid with that CFO and a +-2 symbol timing search, then estimate the channel.
    stats (dict, optional) receives the candidate count of pass 1; on_frame(frame, mf, start, symbols, est) is
    called for every analysed frame (task 0007 counts symbol errors there)."""
    y, fs8 = sync.to_baseband(x, fs, offset, cfg.symbol_rate, sps)
    mf = sync.matched_filter(y, sps)
    flen = C.frame_layout(cfg).length * sps
    pad = PAD_SYMBOLS * sps
    cands = [(s, r) for s, cfo_c, _ in sync.detect(mf, cfg, sps) if (r := sync.refine(y, s, cfo_c, fs8, cfg, sps))]
    if stats is not None:
        stats["candidates"] = len(cands)
    if len(cands) < 3:
        return [], [], fs8
    a, b, _, cfo_at = sync.frame_grid([r[2] for _, r in cands], [r[1] for _, r in cands], sps)
    k_first = int(np.ceil((pad + 3 * sps - a) / b))
    k_last = int(np.floor((len(y) - flen - pad - 3 * sps - a) / b))
    visits = []
    for k in range(k_first, k_last + 1):
        if max_frames and len(visits) >= max_frames:
            break
        pred = int(round(a + b * k))
        r = sync.refine(y, pred, cfo_at(pred), fs8, cfg, sps, search=2)
        if r is None:
            continue
        start, cfo, start_frac = r
        seg = sync.derotate(y[start - pad:start + flen + pad], cfo, fs8, start - pad)
        mfs = sync.matched_filter(seg - seg.mean(), sps)  # rough offset removal for the header decode
        eqs = equalize_frame(mfs, pad, cfg, sps)
        visits.append((k, start, cfo, start_frac, seg, mfs, decode_header(cfg, eqs), eqs))
    good = [v[6]["counter"] - v[0] for v in visits if v[6]["crc_ok"]]
    if not good:  # no header passed (very low SNR): counters from the position of the payload in the PRBS-15
        good = [c - v[0] for v in visits if (c := counter_from_payload(v[7], cfg)) is not None]
    if not good:
        return [], [], fs8
    c0 = int(np.bincount(np.array(good) - min(good)).argmax() + min(good))  # majority counter offset
    frames, estimates = [], []
    for k, start, cfo, start_frac, seg, mfs, hdr, _ in visits:
        counter = k + c0
        est = chanest.estimate(seg, pad, cfg, counter, sps)
        if est is None:
            continue
        est["grid_offset_s"] = (start - (a + b * k)) / fs8  # common time reference for the run-level statistics
        mfs = sync.matched_filter(seg - est["dc"], sps)  # SINR without the constant offset (reported as dc_db)
        syms = frame_symbols(cfg, counter)
        i = int(np.argmax(np.abs(est["h"])))
        frames.append({"t_s": start / fs8, "start": start, "start_frac": start_frac, "counter": counter,
                       "crc_ok": hdr["crc_ok"] and hdr["counter"] == counter,
                       "callsign": hdr["callsign"] if hdr["crc_ok"] else "", "cfo_hz": cfo,
                       "snr_db": est["snr_db"], "power_db": est["power_db"], "dc_db": est["dc_db"],
                       **chanest.delay_figures(est, cfg),
                       "sinr_1tap_db": frame_sinr(mfs, pad, syms, est["noise_per_sample"], sps, eq=False),
                       "sinr_eq15_db": frame_sinr(mfs, pad, syms, est["noise_per_sample"], sps, eq=True),
                       "main_tap_delay_s": float(est["delay_s"][i]), "main_tap_re": float(est["h"][i].real),
                       "main_tap_im": float(est["h"][i].imag)})
        estimates.append(est)
        if on_frame:
            on_frame(frames[-1], mfs, pad, syms, est)
    return frames, estimates, fs8


def summarize(frames, estimates, fs8, cfg, sps=C.SPS):
    t = np.array([f["t_s"] for f in frames])
    col = lambda k: np.array([f[k] for f in frames], float)  # noqa: E731
    pct = lambda v: {p: float(np.nanpercentile(v, p)) for p in (5, 50, 95)}  # noqa: E731
    avg = chanest.average_profile(estimates, cfg)
    main = metrics.coherent_main_tap(col("start"), col("cfo_hz"), [complex(f["main_tap_re"], f["main_tap_im"]) for f in frames],
                                     fs8, C.frame_layout(cfg).length * sps / 2)
    return {
        "frames": len(frames), "crc_ok": int(sum(f["crc_ok"] for f in frames)),
        "callsigns": sorted({f["callsign"] for f in frames if f["callsign"]}),
        "duration_s": float(t[-1] - t[0]) if len(t) > 1 else 0.0,
        "snr_db": pct(col("snr_db")), "sinr_1tap_db": pct(col("sinr_1tap_db")), "sinr_eq15_db": pct(col("sinr_eq15_db")),
        "frame_rms_delay_us": {k: v * 1e6 for k, v in pct(col("rms_delay_s")).items()},
        "frame_mean_excess_us": {k: v * 1e6 for k, v in pct(col("mean_excess_s")).items()},
        "average_profile": {"rms_delay_us": avg["rms_delay_s"] * 1e6, "rms_delay_raw_us": avg["rms_delay_raw_s"] * 1e6,
                            "delay_us": (avg["delay_s"] * 1e6).tolist(),
                            "pdp_db": (10 * np.log10(avg["pdp"] / avg["pdp"].max() + 1e-12)).tolist()},
        "kernel_rms_us": float(np.sqrt(chanest.kernel_moment(cfg)) * 1e6),
        "run_delay": (coh := chanest.coherence_rms_delay(estimates)) | {"rms_delay_us": coh["rms_delay_s"] * 1e6,
                                                                         "mean_excess_us": coh["mean_excess_s"] * 1e6},
        "fading": metrics.fading(t, col("power_db")),
        "doppler": metrics.doppler(t, main),
        "offsets": metrics.offsets(t, col("cfo_hz"), col("start_frac"), col("counter"), C.frame_layout(cfg).length * sps),
        "thresholds": {"noise_factor": chanest.NOISE_FACTOR, "dyn_range_db": chanest.DYN_RANGE_DB},
    }


def plots(frames, summary, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import SERIES, style
    t = [f["t_s"] for f in frames]

    def save(fig, name):
        fig.tight_layout()
        fig.savefig(out / name, dpi=130)
        plt.close(fig)

    fd = summary["fading"]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.semilogy(fd["cdf_db"], fd["cdf_p"], color=SERIES[0], lw=2)
    style(ax, "Channel power relative to the median, CDF", "Relative power (dB)", "P(power < x)")
    save(fig, "fading_cdf.png")
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.hist([f["rms_delay_s"] * 1e6 for f in frames if np.isfinite(f["rms_delay_s"])] or [0.0], bins=30, color=SERIES[0],
            rwidth=0.9)
    style(ax, "RMS delay spread per frame (34 kHz resolution, estimator width removed)", "RMS delay spread (us)", "Frames")
    save(fig, "delay_spread.png")
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(t, [f["sinr_eq15_db"] for f in frames], color=SERIES[0], lw=1.5, label="15-tap equalizer")
    ax.plot(t, [f["sinr_1tap_db"] for f in frames], color=SERIES[1], lw=1.5, label="single tap")
    ax.legend(frameon=False)
    style(ax, "SINR per frame", "Time (s)", "SINR (dB)")
    save(fig, "sinr.png")
    if summary["doppler"]:
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.plot(summary["doppler"]["freq_hz"], summary["doppler"]["psd_db"], color=SERIES[0], lw=1.5)
        style(ax, "Doppler spectrum of the main tap", "Frequency (Hz)", "Relative power (dB)")
        save(fig, "doppler.png")


def recording_start_utc(meta_path):
    """POSIX time of the first sample (captures[0]["core:datetime"] of the SigMF metadata), None if missing."""
    from datetime import datetime
    try:
        s = json.loads(Path(meta_path).read_text())["captures"][0]["core:datetime"]
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (OSError, KeyError, IndexError, ValueError):
        return None


def gps_file_from_meta(g, recording):
    """GPS log named in the metadata (sounder:gps.file from --gps-udp, next to the recording) if it exists; the plain
    --gps path (sounder:gps_file) only when it is a .jsonl file."""
    names = [(g.get("sounder:gps") or {}).get("file"), g.get("sounder:gps_file")]
    for n in names:
        if n and str(n).endswith(".jsonl"):
            for cand in (Path(n), recording.parent / n):
                if cand.is_file():
                    return cand
    return None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--offset", type=float, help="signal offset from the recording centre, Hz (default: metadata)")
    p.add_argument("--max-frames", type=int)
    p.add_argument("--out", type=Path)
    p.add_argument("--no-plots", action="store_true")
    p.add_argument("--gps", type=Path, help="GPS log (.gps.jsonl of tools/gps/gps_log.py; default: the file named in the "
                   "recording metadata, if it exists): adds position, speed and heading per frame")
    p.add_argument("--tx-lat", type=float, help="transmitter latitude, deg (distance and bearing per frame)")
    p.add_argument("--tx-lon", type=float, help="transmitter longitude, deg")
    a = p.parse_args(argv)
    meta = a.file.with_suffix(".sigmf-meta")
    g = json.loads(meta.read_text())["global"] if meta.exists() else {}
    fr = g.get("sounder:frame") or g.get("sounder:tx", {}).get("frame", {})
    cfg = C.FrameConfig(modulation=fr.get("modulation", "qpsk"), pilot_spacing=fr.get("pilot_spacing", C.PILOT_SPACING),
                        payload_symbols=fr.get("payload_symbols", C.PAYLOAD_SYMBOLS),
                        symbol_rate=fr.get("symbol_rate", C.SYMBOL_RATE), crc32=fr.get("crc32", False),
                        callsign=fr.get("callsign", C.CALLSIGN))
    offset = a.offset if a.offset is not None else g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0))
    fs = g.get("core:sample_rate", C.SYMBOL_RATE * C.SPS)
    dtype = np.complex64 if g.get("core:datatype", "cf32_le") == "cf32_le" else None
    if dtype is None:
        raw = np.fromfile(a.file, np.uint8).astype(np.float32) - 127.5
        x = (raw[0::2] + 1j * raw[1::2]) / 127.5
    else:
        x = np.fromfile(a.file, dtype)
    frames, estimates, fs8 = analyze(x, fs, offset, cfg, max_frames=a.max_frames)
    if not frames:
        raise SystemExit("no frames found")
    summary = summarize(frames, estimates, fs8, cfg) | {"recording": a.file.name, "frame": cfg.as_dict(),
                                                        "offset_hz": offset, "sample_rate_in": fs}
    gps_section = None
    gpath = a.gps or gps_file_from_meta(g, a.file)
    if gpath is not None:
        tx = (a.tx_lat, a.tx_lon) if a.tx_lat is not None and a.tx_lon is not None else None
        t0 = recording_start_utc(meta) if meta.exists() else None
        if t0 is None:
            print("WARNING: no capture start time in the metadata: GPS columns skipped")
        else:
            log = gps.load_log(gpath)
            gps.annotate_frames(frames, t0, log, tx)
            gps_section = gps.summary_section(frames, log, tx) | {"file": Path(gpath).name, "recording_start_utc": t0}
            summary["gps"] = gps_section
    out = a.out or REPO / "analysis" / "results" / a.file.stem
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "frames.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(frames[0]))
        w.writeheader()
        w.writerows(frames)
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    if not a.no_plots:
        plots(frames, summary, out)
    keys = ("frames", "crc_ok", "snr_db", "sinr_1tap_db", "sinr_eq15_db", "frame_rms_delay_us", "offsets")
    print(json.dumps({k: summary[k] for k in keys} | {"run_rms_delay_us": summary["run_delay"]["rms_delay_us"],
                                                      "run_mean_excess_us": summary["run_delay"]["mean_excess_us"]},
                     indent=1))
    print("results in", out)
    return summary


if __name__ == "__main__":
    main()
