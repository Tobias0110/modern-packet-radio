# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Doppler check of a moving run against the GPS speed (task 0015, part 3).

    python3 -m analysis.doppler_check RUN_DIR [--window 8] [--step 2] [--min-speed 2] [--freq 144.88e6]

RUN_DIR holds frames.csv of analysis.analyze with GPS columns (utc_s, speed_mps, heading_deg, bearing_tx_deg optional).
In a sliding window of the main-tap series (main_tap_re / main_tap_im; frames resampled linearly onto a uniform grid at
the median frame spacing) the Doppler spectrum of analysis.metrics.doppler gives the RMS Doppler spread; the noise floor
(mean PSD above 0.7 of the Nyquist frequency, where a Jakes spectrum has no power as long as fd_max < 0.7 Nyquist) is
subtracted and the spread is computed from the remaining spectrum below that limit. For the Jakes spectrum
fd_rms = fd_max / sqrt(2), so the measured maximum Doppler is fd_meas = sqrt(2) * fd_rms. Expected: fd_gps = v / lambda
with v the mean GPS speed in the window (lambda = c / 144.88 MHz = 2.07 m; 13.4 Hz at 100 km/h); with the bearing to the
transmitter also the direct-path value |v / lambda cos(angle)| is reported (not used for the agreement).
Limit: the frame rate (about 50 per second) resolves Doppler up to about 25 Hz; above 0.7 of Nyquist the estimate is
biased low (windows with fd_gps above that limit are flagged and excluded from the agreement).
Phase coherence: analysis.analyze derotates every frame with its own fitted CFO (absolute sample time as reference), so the
phase of main_tap_re / main_tap_im jumps from frame to frame by 2 pi dCFO t (dCFO: estimate scatter, a few Hz) and its
spectrum is flat. coherent_tap() undoes that (metrics.coherent_main_tap: exp(j 2 pi (cfo_k - median cfo) t_k) with t_k the
frame centre, where the channel estimate's phase belongs); the remaining mean frequency is removed with the lag-1 autocorrelation of each window.
Outputs: doppler_check.json and doppler_check.png in RUN_DIR (or --out). The emulator setting (fd 5 or 13.4 Hz) is the
one closest (in log ratio) to the median measured maximum Doppler of the moving windows; the GPS-based choice is given too.
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

from sounder import common as C

from . import gps, metrics

EMU_SETTINGS_HZ = (5.0, 13.4)
BAND = 0.7          # fraction of the Nyquist frequency used for the spread; the rest estimates the noise floor
MIN_FILL = 0.7      # fraction of the expected frames that must be present in a window


def coherent_tap(fr, sps=C.SPS, symbol_rate=C.SYMBOL_RATE, cfg=None):
    """Main tap with the per-frame CFO derotation of analysis.analyze undone (columns start, cfo_hz). Without those
    columns the raw tap is returned (phase not coherent at low Doppler)."""
    tap = np.asarray(fr["main_tap_re"], float) + 1j * np.asarray(fr["main_tap_im"], float)
    if "start" not in fr or "cfo_hz" not in fr:
        return tap
    return metrics.coherent_main_tap(fr["start"], fr["cfo_hz"], tap, symbol_rate * sps,
                                     C.frame_layout(cfg or C.FrameConfig()).length * sps / 2)


def spread_rms_hz(t, tap, band=BAND):
    """RMS Doppler spread (Hz) of the complex tap series t, tap; noise floor removed. None if too few frames."""
    t, tap = np.asarray(t, float), np.asarray(tap, complex)
    if len(t) < 16:
        return None
    dt = float(np.median(np.diff(t)))
    grid = np.arange(t[0], t[-1], dt)
    u = np.interp(grid, t, tap.real) + 1j * np.interp(grid, t, tap.imag)
    if len(u) > 2:  # mean Doppler (carrier residue, drift) from the lag-1 autocorrelation: centre the spectrum
        u = u * np.exp(-2j * np.pi * (np.angle(np.sum(u[1:] * np.conj(u[:-1]))) / (2 * np.pi * dt)) * grid)
    d = metrics.doppler(grid, u)
    if d is None:
        return None
    f, p = np.array(d["freq_hz"]), 10 ** (np.array(d["psd_db"]) / 10)
    lim = band * d["frame_rate_hz"] / 2
    floor = p[np.abs(f) > lim].mean() if np.any(np.abs(f) > lim) else 0.0
    q = np.clip(p - floor, 0, None)[np.abs(f) <= lim]
    f = f[np.abs(f) <= lim]
    if q.sum() <= 0:
        return 0.0
    q = q / q.sum()
    m1 = np.sum(q * f)
    return float(np.sqrt(np.sum(q * (f - m1) ** 2)))


def windows(utc, tap, speed, heading, bearing, window=8.0, step=2.0, min_speed=2.0, freq=gps.FREQ_HZ):
    """List of per-window dicts (centre time, mean speed, fd_gps, fd_meas, ...) for windows with a valid GPS speed."""
    rows = []
    ok = np.isfinite(speed)
    if not ok.any():
        return rows
    dt = float(np.median(np.diff(utc)))
    for t0 in np.arange(utc[0], utc[-1] - window + 1e-9, step):
        s = (utc >= t0) & (utc < t0 + window)
        if s.sum() < MIN_FILL * window / dt or not np.isfinite(speed[s]).all():
            continue
        v = float(np.mean(speed[s]))
        rms = spread_rms_hz(utc[s], tap[s])
        if rms is None:
            continue
        row = {"t_utc": float(t0 + window / 2), "speed_mps": v, "fd_gps_hz": float(gps.expected_doppler_hz(v, freq_hz=freq)),
               "fd_rms_hz": rms, "fd_meas_hz": float(np.sqrt(2) * rms), "moving": v >= min_speed}
        if heading is not None and bearing is not None and np.isfinite(heading[s]).all() and np.isfinite(bearing[s]).all():
            hr = np.deg2rad(heading[s])
            h = np.rad2deg(np.arctan2(np.mean(np.sin(hr)), np.mean(np.cos(hr))))  # circular mean
            row["fd_direct_hz"] = float(abs(gps.expected_doppler_hz(v, h, float(np.mean(bearing[s])), freq)))
        row["resolvable"] = row["fd_gps_hz"] <= BAND * (1 / dt) / 2
        rows.append(row)
    return rows


def check(frames, window=8.0, step=2.0, min_speed=2.0, freq=gps.FREQ_HZ, symbol_rate=C.SYMBOL_RATE):
    """frames: dict of numpy columns (t_s, utc_s, main_tap_re, main_tap_im, speed_mps, heading_deg, bearing_tx_deg)."""
    utc = np.asarray(frames["utc_s"], float)
    good = np.isfinite(utc)
    tap = coherent_tap(frames, symbol_rate=symbol_rate)
    col = lambda k: np.asarray(frames[k], float)[good] if k in frames else None  # noqa: E731
    rows = windows(utc[good], tap[good], col("speed_mps"), col("heading_deg"), col("bearing_tx_deg"), window, step,
                   min_speed, freq)
    use = [r for r in rows if r["moving"] and r["resolvable"]]
    out = {"window_s": window, "step_s": step, "min_speed_mps": min_speed, "freq_hz": freq,
           "lambda_m": gps.C_LIGHT / freq, "jakes_relation": "fd_rms = fd_max / sqrt(2); fd_meas = sqrt(2) * fd_rms",
           "windows": len(rows), "windows_used": len(use), "emulator_settings_hz": list(EMU_SETTINGS_HZ)}
    if not use:
        out["note"] = "no moving, resolvable windows (speed from GPS needed; fd_gps above 0.7 Nyquist is excluded)"
        return out, rows
    g = np.array([r["fd_gps_hz"] for r in use])
    m = np.array([r["fd_meas_hz"] for r in use])
    ratio = m / g
    out["agreement"] = {"ratio_median": float(np.median(ratio)), "ratio_mean": float(ratio.mean()),
                        "ratio_p10": float(np.percentile(ratio, 10)), "ratio_p90": float(np.percentile(ratio, 90)),
                        "rms_deviation_hz": float(np.sqrt(np.mean((m - g) ** 2))),
                        "ratio_of_medians": float(np.median(m) / np.median(g)),
                        "corr_gps_meas": float(np.corrcoef(g, m)[0, 1]) if len(use) > 2 and g.std() > 0 and m.std() > 0 else None}
    pick = lambda x: min(EMU_SETTINGS_HZ, key=lambda e: abs(np.log(e / max(x, 1e-3))))  # noqa: E731
    out["fd_gps_median_hz"], out["fd_meas_median_hz"] = float(np.median(g)), float(np.median(m))
    out["emulator_fd_hz"] = pick(np.median(m))
    out["emulator_fd_hz_from_gps"] = pick(np.median(g))
    out["emulator_fd_share_meas"] = {str(e): float(np.mean([pick(x) == e for x in m])) for e in EMU_SETTINGS_HZ}
    if any("fd_direct_hz" in r for r in use):
        out["fd_direct_median_hz"] = float(np.median([r["fd_direct_hz"] for r in use if "fd_direct_hz" in r]))
    return out, rows


def load_frames(path):
    with open(path) as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise SystemExit(f"{path}: no frames")

    def num(k):
        return np.array([float(r[k]) if r.get(k) not in (None, "") else np.nan for r in rows])
    keys = [k for k in rows[0] if k not in ("callsign", "speed_bin", "crc_ok")]
    return {k: num(k) for k in keys}


def plot(rows, out, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import SERIES, style
    fig, ax = plt.subplots(figsize=(7.5, 4))
    t0 = rows[0]["t_utc"]
    t = [r["t_utc"] - t0 for r in rows]
    ax.plot(t, [r["fd_gps_hz"] for r in rows], color=SERIES[0], lw=2, label="GPS: v / lambda")
    ax.plot(t, [r["fd_meas_hz"] for r in rows], color=SERIES[1], lw=2, label="measured: sqrt(2) x RMS spread")
    for e in EMU_SETTINGS_HZ:
        ax.axhline(e, color="0.6", lw=0.8, ls=":")
    ax.legend(frameon=False)
    style(ax, "Maximum Doppler shift over time", "Time in run (s)", "Doppler (Hz)")
    fig.tight_layout()
    fig.savefig(png, dpi=130)
    plt.close(fig)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dir", type=Path)
    p.add_argument("--window", type=float, default=8.0, help="window length, s")
    p.add_argument("--step", type=float, default=2.0)
    p.add_argument("--min-speed", type=float, default=2.0, help="m/s; slower windows are listed but not scored")
    p.add_argument("--freq", type=float, default=gps.FREQ_HZ)
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    fr = load_frames(a.run_dir / "frames.csv")
    if "utc_s" not in fr or "speed_mps" not in fr:
        raise SystemExit("frames.csv has no GPS columns: run analysis.analyze with a GPS log")
    sr = C.SYMBOL_RATE
    if (a.run_dir / "summary.json").exists():
        sr = json.loads((a.run_dir / "summary.json").read_text()).get("frame", {}).get("symbol_rate", sr)
    res, rows = check(fr, a.window, a.step, a.min_speed, a.freq, sr)
    res["windows_detail"] = rows
    out = a.out or a.run_dir
    out.mkdir(parents=True, exist_ok=True)
    (out / "doppler_check.json").write_text(json.dumps(res, indent=1))
    if rows:
        plot(rows, out, out / "doppler_check.png")
    print(json.dumps({k: v for k, v in res.items() if k != "windows_detail"}, indent=1))
    return res


if __name__ == "__main__":
    main()
