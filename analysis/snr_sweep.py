# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Loopback SNR sweep: measured symbol and bit error rates versus SINR (task 0007).

    python3 -m analysis.snr_sweep                                    all three constellations, cabled loopback
    python3 -m analysis.snr_sweep --modulations qpsk --gains 40:0    one sweep, TX gain 40 down to 0
    python3 -m analysis.snr_sweep --inject recording.cf32            software noise on an existing recording only

Hardware sweep: per constellation the TX gain steps down from --gains (default 40, about 41 dB SINR) in the 2 dB
steps of the Lime's PAD, with the digital TX level at -12 and -13 dBFS at each gain (1 dB steps), fixed RX gain; at
the lowest TX gain the digital level continues in 1 dB steps. Each point is
a conducted loopback recording (sounder.loopback, switch path `loopback`) analysed with analysis.analyze; the sweep
stops after two points without frames or below 0 dB Es/N0. Then a few points with a TX carrier offset of +-3 kHz (--cfo-points), and a
software-noise sweep on the strongest recording (white noise added at fs, Es/N0 from the recording's signal power).

Per point: equalized (15-tap) and single-tap SINR (sim/cmp2.py definitions), SER and BER of the payload for both
receivers (hard decisions against the regenerated PRBS), header CRC pass rate, detected candidates, frames lost.
Reference Es/N0 per point (`esn0_ref_db`): the 15-tap equalizer trained on all symbols of each frame (genie; no
training loss, sampling-phase ISI removed; the in-band SNR of the channel estimate is not used because the Lime RX
noise is not white over the sample band). Implementation loss = extra Es/N0 the measured SER needs at 1e-2 and 1e-3
against the theoretical uncoded square-QAM curve, for both receivers.
Outputs in analysis/results/snr_sweep_<UTC>/: points.csv, summary.json, ser_<modulation>.png. Raw recordings go
to recordings/snr_sweep_<UTC>/ and are deleted after analysis unless --keep-raw.
"""
import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.special import erfc

from modem.parallel import WorkerPool, add_jobs_argument
from sounder import common as C
from sounder.frame import payload_bits
from sounder.qam import qam_demap

from . import analyze as A
from .sinr import NTRAIN, frame_symbols_out, genie_sinr

REPO = Path(__file__).resolve().parent.parent
TARGETS = (1e-2, 1e-3)
SIM_THRESHOLDS_DB = {"qpsk": "3.5-8.8", "16qam": "11-13.3", "64qam": "21.2"}  # CMX7364 coded modes (task 0007)


# ---------------------------------------------------------------- theory
def _q(x):
    return 0.5 * erfc(x / np.sqrt(2))


def theory(modulation, esn0_db):
    """Exact SER and BER of Gray square M-QAM in AWGN at Es/N0 (dB): per-axis PAM with all decision regions."""
    m = C.MODULATIONS[modulation] // 2
    L = 1 << m
    lv = 2 * np.arange(L) - (L - 1)
    esn0 = 10 ** (np.atleast_1d(np.asarray(esn0_db, float)) / 10)
    sigma = np.sqrt(2 * (L * L - 1) / 3 / (2 * esn0))  # per-axis noise std with unit level spacing 2
    edges = np.r_[-np.inf, (lv[:-1] + lv[1:]) / 2, np.inf]
    gray = np.arange(L) ^ (np.arange(L) >> 1)
    ham = np.array([[bin(a ^ b).count("1") for b in gray] for a in gray])
    pe_axis, ber = 0.0, 0.0
    for i, a in enumerate(lv):
        p = _q((edges[:-1, None] - a) / sigma) - _q((edges[1:, None] - a) / sigma)  # P(decide j | i), j x snr
        pe_axis = pe_axis + (1 - p[i]) / L
        ber = ber + (ham[i][:, None] * p).sum(0) / (L * m)
    ser = 1 - (1 - pe_axis) ** 2
    return (float(ser[0]), float(ber[0])) if np.ndim(esn0_db) == 0 else (ser, ber)


def theory_threshold(modulation, target):
    from scipy.optimize import brentq
    return brentq(lambda s: np.log10(max(theory(modulation, s)[0], 1e-300)) - np.log10(target), -10, 50)


def measured_threshold(x_db, ser, target):
    """Interpolated x where log10(SER) crosses target, from points sorted by x (None if not crossed)."""
    x, s = np.asarray(x_db, float), np.asarray(ser, float)
    o = np.argsort(x)
    x, s = x[o], np.log10(np.clip(s[o], 1e-9, None))
    t = np.log10(target)
    for i in range(len(x) - 1, 0, -1):  # from high SINR down: the first crossing
        if s[i] <= t < s[i - 1]:
            return float(x[i - 1] + (t - s[i - 1]) * (x[i] - x[i - 1]) / (s[i] - s[i - 1]))
    return None


# ---------------------------------------------------------------- one recording
def evaluate(x, fs, offset, cfg):
    """Analyse one recording; returns the per-point figures (hard decisions on the payload for both receivers)."""
    lay = C.frame_layout(cfg)
    pay = lay.positions(C.PAYLOAD) - NTRAIN  # payload positions within the receiver output (symbols NTRAIN..)
    acc = {k: 0 for k in ("sym", "bits", "se_eq", "be_eq", "se_1", "be_1")}
    err_pow, sig_pow, genie = {"eq": 0.0, "1": 0.0}, 0.0, [0.0, 0.0]

    def on_frame(fr, mf, start, syms, est):
        nonlocal sig_pow
        g = genie_sinr(mf, start, syms)
        if g is None:
            return
        genie[0] += g[0]
        genie[1] += g[1]
        ref = syms[NTRAIN:][pay]
        bits = payload_bits(cfg, fr["counter"])
        for key, eq in (("eq", True), ("1", False)):
            r = frame_symbols_out(mf, start, syms, est["noise_per_sample"], eq=eq)
            if r is None:
                return
            z = r[1][pay]
            acc[f"se_{key}"] += int(np.sum(np.abs(_decide(z, cfg) - ref) > 1e-6))
            acc[f"be_{key}"] += int(np.sum(qam_demap(z, cfg.bits_per_symbol) != bits))
            err_pow[key] += float(np.sum(np.abs(z - ref) ** 2))
        sig_pow += float(np.sum(np.abs(ref) ** 2))
        acc["sym"] += len(ref)
        acc["bits"] += len(bits)

    stats = {}
    frames, _, fs8 = A.analyze(x, fs, offset, cfg, stats=stats, on_frame=on_frame)
    expected = int(len(x) / fs / C.frame_duration(cfg)) - 1  # the analysis skips the partial frames at the ends
    med = lambda k: float(np.median([f[k] for f in frames if f[k] is not None])) if frames else None  # noqa: E731
    n = max(acc["sym"], 1)
    return {"expected_frames": expected, "candidates": stats.get("candidates", 0), "frames": len(frames),
            "frames_lost": max(expected - len(frames), 0), "detection_rate": stats.get("candidates", 0) / expected,
            "crc_ok": int(sum(f["crc_ok"] for f in frames)),
            "header_crc_rate": sum(f["crc_ok"] for f in frames) / expected,
            "sinr_eq15_db": med("sinr_eq15_db"), "sinr_1tap_db": med("sinr_1tap_db"), "snr_db": med("snr_db"),
            "cfo_hz": med("cfo_hz"),
            "esn0_ref_db": 10 * np.log10(genie[0] / genie[1]) if genie[1] else None,
            "sinr_eq15_pooled_db": 10 * np.log10(sig_pow / err_pow["eq"]) if err_pow["eq"] else None,
            "sinr_1tap_pooled_db": 10 * np.log10(sig_pow / err_pow["1"]) if err_pow["1"] else None,
            "symbols": acc["sym"], "bits": acc["bits"],
            "ser_eq": acc["se_eq"] / n, "ber_eq": acc["be_eq"] / max(acc["bits"], 1),
            "ser_1tap": acc["se_1"] / n, "ber_1tap": acc["be_1"] / max(acc["bits"], 1),
            "symbol_errors_eq": acc["se_eq"], "symbol_errors_1tap": acc["se_1"]}


def _decide(z, cfg):
    from sounder.qam import qam_map
    return qam_map(qam_demap(z, cfg.bits_per_symbol), cfg.bits_per_symbol)


def load(path):
    meta = json.loads(path.with_suffix(".sigmf-meta").read_text())["global"]
    fr = meta.get("sounder:frame") or meta["sounder:tx"]["frame"]
    cfg = C.FrameConfig(modulation=fr["modulation"], pilot_spacing=fr["pilot_spacing"],
                        payload_symbols=fr["payload_symbols"], callsign=fr["callsign"])
    return np.fromfile(path, np.complex64), meta, cfg


def add_noise(x, fs, symbol_rate, esn0_db, rng):
    """White noise at fs so that Es/N0 = esn0_db for the signal power of x (signal-dominated recording)."""
    p = np.mean(np.abs(x) ** 2)
    var = p * fs / symbol_rate / 10 ** (esn0_db / 10)
    return (x + np.sqrt(var / 2) * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))).astype(np.complex64)


def _point(path, keep_raw, extra):
    """Worker: analyse one recording, return the CSV row."""
    x, meta, cfg = load(path)
    tx = meta["sounder:tx"]
    row = {"modulation": cfg.modulation, **extra, "tx_gain": tx["radio"].get("gain"), "rms_dbfs": tx["rms_dbfs"],
           "rx_gain": meta["sounder:rx"]["gain"], "cfo_set_hz": meta["sounder:cfo_hz"],
           "rx_peak_dbfs": meta["sounder:rx_level"]["peak_dbfs"],
           "rx_channel_dbfs": meta["sounder:rx_summary"].get("channel_power_dbfs_median"),
           "rx_noise_34k_dbfs": meta["sounder:rx_summary"].get("noise_in_34k_dbfs"), "recording": path.name}
    row |= evaluate(x, meta["core:sample_rate"], meta["sounder:nominal_offset_hz"], cfg)
    if not keep_raw:
        path.unlink()
    return row


def _inject_rows(path, esn0_list, seed=1):
    x, meta, cfg = load(path)
    fs = meta["core:sample_rate"]
    rng = np.random.default_rng(seed)
    rows = []
    for s in esn0_list:
        r = evaluate(add_noise(x, fs, cfg.symbol_rate, s, rng), fs, meta["sounder:nominal_offset_hz"], cfg)
        rows.append({"modulation": cfg.modulation, "method": "inject", "injected_esn0_db": s, "recording": path.name} | r)
        if r["frames"] == 0:
            break
    return rows


# ---------------------------------------------------------------- hardware sweep
def record_point(mod, gain, rms, a, raw_dir, cfo=0.0):
    from sounder import loopback
    tag = f"{mod}_g{gain:g}_l{-rms:g}" + (f"_cfo{cfo:+g}" if cfo else "")
    return loopback.main(["--conducted", "--modulation", mod, "--tx-gain", str(gain), "--rx-gain", str(a.rx_gain),
                          "--rms-dbfs", str(rms), "--cfo", str(cfo), "--duration", str(a.duration),
                          "--out", str(raw_dir / tag)]).with_suffix(".cf32")


def sweep(mod, a, raw_dir, pool, log):
    """The hardware recording is serial; the analysis of the finished points runs in the pool (lags the recording by up to
    pool.jobs points; with one worker by one point, as before)."""
    g_hi, g_lo = a.gains
    # the PAD moves in 2 dB steps below gain 42 (odd values read back one higher): 1 dB steps come from the
    # digital level, -12 / -13 dBFS at every even gain
    plan = [(g, C.RMS_DBFS - k) for g in np.arange(g_hi, g_lo - 0.5, -2.0) for k in (0, 1)]
    plan += [(g_lo, C.RMS_DBFS - k) for k in range(2, a.max_level_steps + 2)]
    futures, rows, empty = [], [], 0
    for g, rms in plan:
        futures.append(pool.submit(_point, record_point(mod, g, rms, a, raw_dir), a.keep_raw, {"method": "hardware"}))
        while futures and (futures[0].done() or len(futures) > pool.jobs):  # analysis lags the recording by up to pool.jobs points
            rows.append(futures.pop(0).result())
            log(rows[-1])
            low = rows[-1]["frames"] == 0 or (rows[-1]["esn0_ref_db"] or 0) < 0  # nothing left to measure below 0 dB
            empty = empty + 1 if low else 0
        if empty >= 2:
            break
    rows += [f.result() for f in futures]
    for r in rows[len(rows) - len(futures):]:
        log(r)
    return rows


def cfo_points(mod, rows, a, raw_dir, pool, log):
    """+-3 kHz at the strongest point and at the points nearest SER 1e-2 and 1e-3."""
    hw = [r for r in rows if r["frames"]]
    if not hw:
        return []
    pick = {(hw[0]["tx_gain"], hw[0]["rms_dbfs"])}
    for t in TARGETS:
        r = min(hw, key=lambda r: abs(np.log10(max(r["ser_eq"], 1e-7)) - np.log10(t)))
        pick.add((r["tx_gain"], r["rms_dbfs"]))
    out = []
    for g, rms in sorted(pick, reverse=True):
        for cfo in (a.cfo, -a.cfo):
            p = record_point(mod, g, rms, a, raw_dir, cfo)
            out.append(pool.submit(_point, p, a.keep_raw, {"method": f"cfo{cfo:+g}"}).result())
            log(out[-1])
    return out


# ---------------------------------------------------------------- report
def summarize(rows):
    out = {}
    for mod in dict.fromkeys(r["modulation"] for r in rows):
        s = {"theory_esn0_db": {}, "sim_thresholds_db": SIM_THRESHOLDS_DB[mod]}
        for method in dict.fromkeys(r["method"] for r in rows if r["modulation"] == mod):
            rr = [r for r in rows if r["modulation"] == mod and r["method"] == method and r["frames"]]
            if not rr:
                continue
            m = {}
            for t in TARGETS:
                th = theory_threshold(mod, t)
                s["theory_esn0_db"][f"{t:g}"] = th
                for rx, xkey in (("eq", "esn0_ref_db"), ("1tap", "esn0_ref_db")):
                    x = measured_threshold([r[xkey] for r in rr], [r[f"ser_{rx}"] for r in rr], t)
                    m[f"ser{t:g}_{rx}_ref_esn0_db"] = x
                    m[f"ser{t:g}_{rx}_loss_db"] = None if x is None else x - th
                x = measured_threshold([r["sinr_eq15_pooled_db"] for r in rr], [r["ser_eq"] for r in rr], t)
                m[f"ser{t:g}_eq_at_eq_sinr_db"] = x
                m[f"ser{t:g}_eq_vs_own_sinr_db"] = None if x is None else x - th
            m["points"] = len(rr)
            m["max_sinr_eq15_db"] = max(r["sinr_eq15_db"] for r in rr)
            m["lowest_esn0_with_frames_db"] = min(r["esn0_ref_db"] for r in rr)
            s[method] = m
        out[mod] = s
    return out


def plot(rows, mod, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import SERIES, style
    rr = [r for r in rows if r["modulation"] == mod and r["frames"]]
    if not rr:
        return
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(12, 4.5))
    x = np.linspace(min(r["esn0_ref_db"] for r in rr) - 1, max(r["esn0_ref_db"] for r in rr) + 1, 300)
    ser_t, ber_t = theory(mod, x)
    ax.semilogy(x, ser_t, color="#6b6b6b", lw=1.5, ls="--", label="SER theory (AWGN)")
    ax.semilogy(x, ber_t, color="#6b6b6b", lw=1.0, ls=":", label="BER theory (AWGN)")
    for i, (method, label) in enumerate((("hardware", "hardware sweep"), ("inject", "software noise"))):
        h = sorted([r for r in rr if r["method"] == method], key=lambda r: r["esn0_ref_db"])
        if h:
            ax.semilogy([r["esn0_ref_db"] for r in h], [max(r["ser_eq"], 1e-7) for r in h], color=SERIES[i],
                        lw=2, marker="o", ms=4, label=f"SER 15-tap, {label}")
            ax.semilogy([r["esn0_ref_db"] for r in h], [max(r["ser_1tap"], 1e-7) for r in h], color=SERIES[i],
                        lw=1, marker="s", ms=4, ls="-.", label=f"SER single tap, {label}")
    c = [r for r in rr if r["method"].startswith("cfo")]
    if c:
        ax.semilogy([r["esn0_ref_db"] for r in c], [max(r["ser_eq"], 1e-7) for r in c], ls="none",
                    marker="D", ms=8, color=SERIES[2], label="SER 15-tap, TX offset +-3 kHz")
    for t in TARGETS:
        ax.axhline(t, color="#bdbdbd", lw=0.8)
    ax.set_ylim(1e-6, 1)
    ax.legend(frameon=False, fontsize=7)
    style(ax, f"{mod}: payload SER versus Es/N0 (cabled loopback)", "Reference Es/N0 (dB)", "Error rate")
    h = sorted([r for r in rr if r["method"] == "hardware"], key=lambda r: r["esn0_ref_db"])
    if h:
        xs = [r["esn0_ref_db"] for r in h]
        ax2.plot(xs, [r["header_crc_rate"] for r in h], color=SERIES[0], lw=2, marker="o", ms=4, label="header CRC pass")
        ax2.plot(xs, [min(r["detection_rate"], 1.0) for r in h], color=SERIES[1], lw=2, marker="s", ms=4,
                 label="preamble detected")
        ax2.legend(frameon=False)
    style(ax2, f"{mod}: header and detection (hardware sweep)", "Reference Es/N0 (dB)", "Fraction of frames")
    fig.tight_layout()
    fig.savefig(out / f"ser_{mod}.png", dpi=130)
    plt.close(fig)


def write(rows, out):
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(out / "points.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, keys)
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m analysis.snr_sweep", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--modulations", default="qpsk,16qam,64qam")
    p.add_argument("--gains", default="40:0", help="TX gain from:to (even values, 2 dB PAD steps)")
    p.add_argument("--max-level-steps", type=int, default=30, help="1 dB digital level steps below the lowest gain")
    p.add_argument("--rx-gain", type=float, default=20.0)
    p.add_argument("--duration", type=float, default=11.0, help="s per point (about 50 frames/s)")
    p.add_argument("--cfo", type=float, default=3000.0, help="TX offset for the CFO points; 0 skips them")
    p.add_argument("--inject", type=Path, nargs="*", help="only the software-noise sweep on these recordings")
    p.add_argument("--inject-range", default="30:-2", help="Es/N0 from:to in dB, 1 dB steps")
    p.add_argument("--keep-raw", action="store_true")
    add_jobs_argument(p, "analysis worker processes while recording (default: all cores; the recording itself stays serial and one core is left to it)")
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    a.gains = tuple(float(v) for v in a.gains.split(":"))
    hi, lo = (float(v) for v in a.inject_range.split(":"))
    esn0 = np.arange(hi, lo - 0.5, -1.0)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = a.out or REPO / "analysis" / "results" / f"snr_sweep_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    raw_dir = REPO / "recordings" / f"snr_sweep_{stamp}"
    raw_dir.mkdir(parents=True, exist_ok=True)

    def log(r):
        print(f"{r['modulation']:6s} {r['method']:9s} gain {r.get('tx_gain')} level {r.get('rms_dbfs')} "
              f"frames {r['frames']}/{r['expected_frames']} crc {r['crc_ok']} SINR eq {r['sinr_eq15_db']} "
              f"EsN0 {r['esn0_ref_db']} SER eq {r['ser_eq']:.2e} 1tap {r['ser_1tap']:.2e}", flush=True)

    rows = []
    if a.inject:
        for f in a.inject:
            rows += _inject_rows(f, esn0)
    else:
        with WorkerPool(max(1, a.jobs - 1)) as pool:
            for mod in a.modulations.split(","):
                hw = sweep(mod, a, raw_dir, pool, log)
                rows += hw
                write(rows, out)
                if a.cfo:
                    rows += cfo_points(mod, hw, a, raw_dir, pool, log)
                # software noise on the strongest point: needs its raw recording, so it is made again
                strongest = record_point(mod, a.gains[0], C.RMS_DBFS, a, raw_dir)
                inj = _inject_rows(strongest, esn0)
                for r in inj:
                    log(r)
                rows += inj
                if not a.keep_raw:
                    strongest.unlink()
                write(rows, out)
    write(rows, out)
    summary = {"rows": len(rows), "rx_gain": a.rx_gain, "duration_s": a.duration, "results": summarize(rows),
               "receivers": "eq = 15-tap T/2 LS equalizer trained on the 64-symbol preamble, 1tap = single complex "
                            "gain (sim/cmp2.py); reference Es/N0 = 15-tap equalizer trained on every whole frame (genie)"}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    for mod in dict.fromkeys(r["modulation"] for r in rows):
        plot(rows, mod, out)
    print(json.dumps(summary["results"], indent=1))
    print("results in", out)
    return rows


if __name__ == "__main__":
    main()
