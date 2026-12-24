# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Site noise check (task 0021 part 1): `python3 -m analysis.field_check --noise-only [FILE | --device rtlsdr|hackrf ...]`.

Noise power in 34 kHz at the signal offset (the modem's channel, nominal offset from the recording metadata) in 50 ms windows: median
and 90th percentile (a burst of interference does not move the median), in dBFS and, with the calibration of the recording, in dBm;
the receiver's own floor for that gain setting (`noise_dbm_34k` of the device's calibration file) and the excess over it; verdict
below 3 dB "receiver-limited", above 6 dB "site noise dominates", in between "marginal". Whiteness within +-125 kHz of the channel
(as far as the recording reaches): slope of the median-filtered Welch floor in dB per 100 kHz and the strongest narrow spurs with
their RF frequency. The receiver's DC spike (recording centre) is excluded and reported separately.
A recording that contains the wanted signal for more than half of the time measures the signal, not the noise: use it without TX.
"""
import json
import time
from pathlib import Path

import numpy as np
from scipy import signal

from . import field_check as FC
from . import rx_calibration

WINDOW_S, BAND_HZ, SPAN_HZ = 0.05, 34e3, 125e3
# noise between transmitter bursts (the field transmitter runs unattended; gaps 20 ms): 10th percentile of 2 ms windows, corrected for
# the percentile bias of white noise (rectangular window: the k bins in the band are independent, power ~ Gamma(k, 1/k))
GAP_S, GAP_PCT, BURSTS_DB = 0.002, 10, 6.0
# a signal without gaps (sounder v0, another station): the noise is taken from a 20 kHz band 25-45 kHz off the channel centre (outside
# the 28.3 ksym/s signal, away from the DC spike), scaled to 34 kHz, if the channel is more than CONT_DB above it
ADJ_FROM_HZ, ADJ_BAND_HZ, CONT_DB = 25e3, 20e3, 6.0
# signal more than this above the noise estimate: an 8-bit receiver's dynamic range (and the signal's own skirts) limit the estimate
DYN_RANGE_DB = 35.0
DC_EXCL_HZ = 2e3
EDGE = 0.45                 # usable part of the recording bandwidth (fraction of the sample rate each side of the centre)
EXCESS_OK_DB, EXCESS_BAD_DB = 3.0, 6.0
SPUR_DB, SPUR_MAX_BINS, MAX_SPURS = 10.0, 8, 8
FLOOR_KERNEL_HZ = 5e3
WELCH_MAX_S = 60.0
CHUNK = 200


def window_band_dbfs(info, offset, window_s=WINDOW_S, band=BAND_HZ, rect=False):
    """Power (dBFS, a complex tone of amplitude 1 = 0 dBFS) in +-band/2 around `offset` for each consecutive window_s window."""
    fs = info["fs"]
    n = int(round(window_s * fs))
    if abs(offset) + band / 2 > fs / 2:
        raise SystemExit(f"signal offset {offset:g} Hz with {band / 1e3:g} kHz band is outside the recording bandwidth ({fs:g} S/s)")
    nwin = info["n"] // n
    if nwin < 1:
        raise SystemExit("recording shorter than one 50 ms window")
    w = np.ones(n) if rect else np.hanning(n)
    sel = np.abs(np.fft.fftfreq(n, 1 / fs) - offset) <= band / 2
    out = []
    for k in range(0, nwin, CHUNK):
        m = min(CHUNK, nwin - k)
        x = FC.read_window(info, k * n, (k + m) * n).reshape(m, n)
        X = np.fft.fft(x * w, axis=1)
        out.append(np.sum(np.abs(X[:, sel]) ** 2, axis=1) / (n * np.sum(w ** 2)))
    return 10 * np.log10(np.maximum(np.concatenate(out), 1e-30))


def spectrum(info, offset):
    """Median-Welch spectrum of the first WELCH_MAX_S: (rel frequency Hz, per-bin power dBFS, bin width Hz), sorted by frequency."""
    fs = info["fs"]
    nperseg = int(2 ** np.ceil(np.log2(fs / 122.0)))
    x = FC.read_window(info, 0, min(info["n"], int(WELCH_MAX_S * fs)))
    f, p = signal.welch(x, fs, window="hann", nperseg=min(nperseg, len(x)), return_onesided=False, detrend=False, average="median")
    f, p = np.fft.fftshift(f), np.fft.fftshift(p)
    df = fs / min(nperseg, len(x))
    return f, 10 * np.log10(np.maximum(p * df, 1e-30)), df


def whiteness(info, offset, centre_hz, dbm_per_dbfs):
    """Slope of the noise floor and narrow spurs within +-SPAN_HZ of `offset` (limited to the usable recording bandwidth)."""
    fs = info["fs"]
    f, db, df = spectrum(info, offset)
    lo, hi = max(offset - SPAN_HZ, -EDGE * fs), min(offset + SPAN_HZ, EDGE * fs)
    rng = (f >= lo) & (f <= hi)
    f, db = f[rng], db[rng]
    k = int(FLOOR_KERNEL_HZ / df) | 1
    floor = signal.medfilt(np.pad(db, k // 2, mode="edge"), k)[k // 2:-(k // 2)] if k > 1 else db.copy()
    away = np.abs(f) > DC_EXCL_HZ
    res = {"range_rel_hz": [float(f[0]), float(f[-1])], "range_rf_hz": [float(centre_hz + f[0]), float(centre_hz + f[-1])], "bin_hz": float(df)}
    slope = np.polyfit(f[away] / 1e5, floor[away], 1)[0] if away.sum() > 10 else float("nan")
    res["slope_db_per_100khz"] = float(slope)
    res["floor_dbfs_per_bin_median"] = float(np.median(floor[away]))
    # DC spike
    dcm = ~away
    if dcm.any():
        i = np.flatnonzero(dcm)[np.argmax(db[dcm])]
        res["dc_spike"] = {"level_dbfs_bin": float(db[i]), "above_floor_db": float(db[i] - floor[i]), "note": "receiver DC spike, expected"}
    # spurs: local maxima more than SPUR_DB above the local floor and narrow
    cand = np.where(away, db - floor, -np.inf)
    pk, _ = signal.find_peaks(cand, height=SPUR_DB)
    spurs = []
    for i in pk:
        thr = db[i] - 3.0
        a = i
        while a > 0 and db[a - 1] >= thr and away[a - 1]:
            a -= 1
        b = i
        while b < len(db) - 1 and db[b + 1] >= thr and away[b + 1]:
            b += 1
        width = b - a + 1
        if width > SPUR_MAX_BINS:
            continue
        s, e = max(i - 3, 0), min(i + 4, len(db))
        excess = np.maximum(10 ** (db[s:e] / 10) - 10 ** (floor[s:e] / 10), 0).sum()
        lvl = float(10 * np.log10(max(excess, 1e-30)))
        spurs.append({"rel_hz": float(f[i]), "rf_hz": float(centre_hz + f[i]), "level_dbfs": lvl,
                      "level_dbm": lvl + dbm_per_dbfs if dbm_per_dbfs is not None else None,
                      "above_floor_db": float(cand[i]), "width_bins": int(width),
                      "in_channel": bool(abs(f[i] - offset) <= BAND_HZ / 2)})
    spurs.sort(key=lambda s: -s["above_floor_db"])
    res["spurs"] = spurs[:MAX_SPURS]
    res["spurs_total"] = len(spurs)
    return res


def calibration_of(meta_g, g_elements, device, cap):
    """(dbm_per_dbfs or None, note)"""
    cal = meta_g.get("sounder:calibration") or {}
    if cal.get("dbm_per_dbfs") is not None:
        return float(cal["dbm_per_dbfs"]), "calibration of the recording"
    note = ""
    if cal.get("offset_db") is not None:
        note = "metadata has offset_db only, dbm_per_dbfs is missing; "
    if device and g_elements:
        c = rx_calibration.lookup(device, g_elements, cap.get("core:frequency"), meta_g.get("core:sample_rate"))
        if c and c.get("dbm_per_dbfs") is not None:
            return float(c["dbm_per_dbfs"]), note + f"dbm_per_dbfs from {c['file']} ({c['key']})"
    return None, note + "not calibrated"


def receiver_floor(device, g_elements):
    """(noise_dbm_34k of the setting in the device's calibration file or None, note)"""
    if not device or not g_elements:
        return None, "device or gain elements not in the recording metadata"
    path = Path(rx_calibration.calibration_path(device))
    if not path.exists():
        return None, f"no calibration file {path.name}"
    key = rx_calibration.setting_key(g_elements)
    s = (json.loads(path.read_text()).get("settings") or {}).get(key)
    if not s or s.get("noise_dbm_34k") is None:
        return None, f"setting {key} has no noise floor in {path.name}"
    return float(s["noise_dbm_34k"]), f"{path.name} {key}"


def verdict(excess):
    if excess is None:
        return "no verdict (receiver floor or calibration missing)"
    if excess < EXCESS_OK_DB:
        return "receiver-limited"
    if excess > EXCESS_BAD_DB:
        return f"site noise dominates (+{excess:.1f} dB): reduce it before range tests"
    return f"marginal (+{excess:.1f} dB)"


def gap_noise_dbfs(info, offset):
    """(noise in the gaps, dBFS; 90th percentile of the 2 ms windows, dBFS): bias-corrected 10th percentile of 2 ms windows."""
    from scipy.stats import gamma
    win = window_band_dbfs(info, offset, GAP_S, rect=True)
    n = int(round(GAP_S * info["fs"]))
    k = int(np.sum(np.abs(np.fft.fftfreq(n, 1 / info["fs"]) - offset) <= BAND_HZ / 2))
    corr = -10 * np.log10(gamma.ppf(GAP_PCT / 100, k) / k)
    return float(np.percentile(win, GAP_PCT)) + corr, float(np.percentile(win, 90))


def adjacent_noise_dbfs(info, offset):
    """Noise in 34 kHz from the band 25-45 kHz beside the channel (the side towards the recording centre, else the other side)."""
    for side in ((1 if offset < 0 else -1), (-1 if offset < 0 else 1)):
        f = offset + side * (ADJ_FROM_HZ + ADJ_BAND_HZ / 2)
        if abs(f) - ADJ_BAND_HZ / 2 > DC_EXCL_HZ and abs(f) + ADJ_BAND_HZ / 2 < EDGE * info["fs"]:
            return float(np.median(window_band_dbfs(info, f, band=ADJ_BAND_HZ, rect=True))) + 10 * np.log10(BAND_HZ / ADJ_BAND_HZ), f
    return None, None


def analyse(path, offset=None):
    meta = FC.meta_global(path)
    g, cap = meta["global"], (meta.get("captures") or [{}])[0]
    if offset is None:
        offset = g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0))
    info = FC.file_info(path, g, offset)
    device = g.get("sounder:device")
    ge = g.get("sounder:gain_elements") or (g.get("sounder:rx") or {}).get("gain_elements")
    centre = cap.get("core:frequency", 0.0) or 0.0
    dbm, cal_note = calibration_of(g, ge, device, cap)
    fl, fl_note = receiver_floor(device, ge)
    win = window_band_dbfs(info, offset)
    med, p90, p10 = (float(np.percentile(win, q)) for q in (50, 90, 10))
    conv = (lambda v: v + dbm) if dbm is not None else (lambda v: None)
    r = {"recording": Path(path).name, "device": device, "gain_elements": ge, "centre_hz": centre, "offset_hz": offset,
         "channel_rf_hz": centre + offset, "sample_rate": info["fs"], "duration_s": info["n"] / info["fs"], "windows": int(len(win)),
         "window_s": WINDOW_S, "band_hz": BAND_HZ,
         "noise_dbfs": {"p10": p10, "median": med, "p90": p90},
         "noise_dbm": {"p10": conv(p10), "median": conv(med), "p90": conv(p90)}, "dbm_per_dbfs": dbm, "calibration_note": cal_note,
         "receiver_floor_dbm": fl, "receiver_floor_note": fl_note}
    gap, gap90 = gap_noise_dbfs(info, offset)
    r["noise_gaps_dbfs"], r["noise_gaps_dbm"] = gap, conv(gap)
    r["bursts_detected"] = bool(gap90 - gap > BURSTS_DB)
    adj, adj_f = adjacent_noise_dbfs(info, offset)
    r["noise_adjacent_dbfs"], r["noise_adjacent_dbm"], r["adjacent_offset_hz"] = adj, conv(adj) if adj is not None else None, adj_f
    r["continuous_signal"] = bool(adj is not None and gap - adj > CONT_DB)
    used = adj if r["continuous_signal"] else gap
    r["noise_used"] = "adjacent band (signal without gaps in the channel)" if r["continuous_signal"] else "gaps (2 ms windows)"
    r["noise_used_dbm"] = conv(used)
    excess = used + dbm - fl if dbm is not None and fl is not None else None
    r["dynamic_range_limited"] = bool((r["bursts_detected"] or r["continuous_signal"]) and med - used > DYN_RANGE_DB)
    r["excess_db"], r["verdict"] = excess, verdict(excess)
    if r["dynamic_range_limited"]:
        r["verdict"] = (f"no verdict: the signal is {med - used:.0f} dB above the noise estimate, which is then limited by the receiver's "
                        "dynamic range (upper bound); repeat with the transmitter off or farther away")
    if p90 - med > 6:
        r["bursty"] = f"p90 is {p90 - med:.1f} dB above the median: intermittent interference or signal in the channel"
    r["whiteness"] = whiteness(info, offset, centre, dbm)
    return r


def spur_text(sp, limit=3):
    if not sp["spurs"]:
        return "no narrow spurs"
    return "spurs " + ", ".join(f"{s['rf_hz'] / 1e6:.4f} MHz (+{s['above_floor_db']:.0f} dB)" for s in sp["spurs"][:limit])


def print_result(r):
    ch = r["channel_rf_hz"]
    print(f"\n=== NOISE CHECK {r['recording']} ===")
    print(f"channel {ch / 1e6:.4f} MHz (offset {r['offset_hz'] / 1e3:+.1f} kHz), {r['duration_s']:.1f} s, {r['windows']} windows of "
          f"{1e3 * r['window_s']:.0f} ms, band {r['band_hz'] / 1e3:.0f} kHz, device {r['device'] or '?'}, gain {r['gain_elements']}")
    d, m = r["noise_dbfs"], r["noise_dbm"]
    if r["dbm_per_dbfs"] is not None:
        print(f"noise in 34 kHz: median {m['median']:.1f} dBm, p90 {m['p90']:.1f} dBm, p10 {m['p10']:.1f} dBm "
              f"(dBFS {d['median']:.1f} / {d['p90']:.1f} / {d['p10']:.1f}; {r['calibration_note']})")
    else:
        print(f"noise in 34 kHz: median {d['median']:.1f} dBFS, p90 {d['p90']:.1f} dBFS, p10 {d['p10']:.1f} dBFS; {r['calibration_note']}")
    g = r["noise_gaps_dbm"] if r["noise_gaps_dbm"] is not None else r["noise_gaps_dbfs"]
    print(f"noise between bursts (2 ms windows, used for the verdict): {g:.1f} {'dBm' if r['noise_gaps_dbm'] is not None else 'dBFS'}"
          + ("; transmitter bursts detected in the channel (the 50 ms figures above include them)" if r["bursts_detected"] else ""))
    if r["noise_adjacent_dbfs"] is not None:
        a = r["noise_adjacent_dbm"] if r["noise_adjacent_dbm"] is not None else r["noise_adjacent_dbfs"]
        print(f"noise beside the channel (20 kHz at {r['adjacent_offset_hz'] / 1e3:+.1f} kHz, scaled to 34 kHz): {a:.1f} "
              f"{'dBm' if r['noise_adjacent_dbm'] is not None else 'dBFS'}"
              + ("; SIGNAL WITHOUT GAPS in the channel: the verdict uses this value" if r["continuous_signal"] else ""))
    if "bursty" in r:
        print("note:", r["bursty"])
    if r["receiver_floor_dbm"] is not None:
        print(f"receiver floor for this setting: {r['receiver_floor_dbm']:.1f} dBm ({r['receiver_floor_note']})")
    else:
        print(f"receiver floor for this setting: not available ({r['receiver_floor_note']})")
    if r["excess_db"] is not None:
        print(f"excess over the receiver floor: {r['excess_db']:+.1f} dB")
    print("VERDICT:", r["verdict"])
    w = r["whiteness"]
    print(f"spectrum {w['range_rf_hz'][0] / 1e6:.4f} to {w['range_rf_hz'][1] / 1e6:.4f} MHz: floor slope {w['slope_db_per_100khz']:+.2f} dB per 100 kHz")
    if "dc_spike" in w:
        print(f"DC spike (receiver), expected: {w['dc_spike']['above_floor_db']:+.0f} dB above the floor")
    if w["spurs"]:
        print(f"narrow spurs (>{SPUR_DB:.0f} dB above the floor, {w['spurs_total']} found):")
        for s in w["spurs"]:
            lv = f"{s['level_dbm']:.1f} dBm" if s["level_dbm"] is not None else f"{s['level_dbfs']:.1f} dBFS"
            print(f"  {s['rf_hz'] / 1e6:.4f} MHz ({s['rel_hz'] / 1e3:+.1f} kHz{', IN CHANNEL' if s['in_channel'] else ''}): {lv}, "
                  f"+{s['above_floor_db']:.0f} dB, {s['width_bins']} bins")
    else:
        print("no narrow spurs above", SPUR_DB, "dB")


def site_notes(r, note):
    if r["noise_gaps_dbm"] is not None:
        lvl = f"{r['noise_gaps_dbm']:.1f} dBm in 34 kHz between bursts (50 ms median {r['noise_dbm']['median']:.1f})"
    else:
        lvl = f"{r['noise_gaps_dbfs']:.1f} dBFS in 34 kHz between bursts (not calibrated)"
    lvl += ", TX bursts present" if r["bursts_detected"] else ""
    if r["continuous_signal"] and r["noise_used_dbm"] is not None:
        lvl = f"{r['noise_used_dbm']:.1f} dBm in 34 kHz from the adjacent band (continuous signal in the channel)"
    fl = f"floor {r['receiver_floor_dbm']:.1f} dBm" if r["receiver_floor_dbm"] is not None else "floor n/a"
    ex = f"excess {r['excess_db']:.1f} dB" if r["excess_db"] is not None else "excess n/a"
    return "; ".join(s for s in (note, f"noise-only: {lvl}, {fl}, {ex}, {r['verdict']}; {spur_text(r['whiteness'])}") if s)


def run(a, path, offset=None):
    """Called by field_check.main for --noise-only with the recording `path`; a has site, note, site_card, out."""
    t0 = time.time()
    r = analyse(path, offset)
    print_result(r)
    out = a.out or FC.REPO / "analysis" / "results" / f"noise_{Path(path).stem}"
    out.mkdir(parents=True, exist_ok=True)
    meta = FC.meta_global(path)
    g, cap = meta["global"], (meta.get("captures") or [{}])[0]
    pos = FC.position(path, g, cap)
    print(FC.gps.position_line(pos))
    FC.resolve_site(a, path, cap, pos)
    r |= {"site": a.site, "note": a.note, "position": pos, "analysis_s": time.time() - t0}
    (out / "noise_check.json").write_text(json.dumps(r, indent=1, default=float))
    if a.site:
        row = FC.site_row(a, path, g, cap, "noise", {"best": None, "header_crc_rate": None}, r["position"], out)
        row["run_id"] = f"NC_{Path(path).stem}"
        row["notes"] = "; ".join(x for x in (site_notes(r, a.note), FC.gps.gps_note(pos)) if x)
        FC.append_card(a.site_card, row)
    print("results in", out)
    return r
