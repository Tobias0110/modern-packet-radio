# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Drive-test analysis of frame v1 ladder recordings (task 0023): burst time line with losses, fading, AWGN check, spurs, link budget.
    python3 -m analysis.drive_test [STEM ...] [--out analysis/results/field_20261025] [--jobs N]
STEM is a recording stem in recordings/ (rec_rtlsdr_...Z) that has analysis/results/field_<stem>/bursts.csv (analysis.field_check).
Per recording (parallel windows through modem.parallel): power in +-17 kHz in 2 ms blocks (the same filter and calibration as
field_check, dBm = dBFS + sounder:calibration dbm_per_dbfs) and a median-Welch spectrum of +-25 kHz around the channel per second.
Per sent burst (TX counter): the ladder (10 bursts per mode, three rates, counter 0 at TX start) gives mode and rate; found bursts
anchor the time line, the others get their time from the median burst periods; status found / header failed (a detection without a
valid header near the expected time) / lost. Power and SNR per burst from the 2 ms blocks (noise: 10th percentile of the blocks in
+-5 s, i.e. the 20 ms gaps), GPS (speed, height above MSL, distance and bearing to the TX from bench/station.local.json; no
coordinates are written: positions are east/north offsets from the TX in km). Outputs: results.json, <run>_bursts.csv (gitignored,
one row per sent burst), PNG plots. AWGN check: per burst predicted PER from analysis.onair_report.predicted_per at the burst's power
SNR (flat channel), compared with the measured PER per mode and rate.
"""
import argparse
import csv
import json
import types
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy import signal

from modem import fec
from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F

from . import fading_stats, field_check as FC, gps, onair_report, overload as OV, rx_v1, sync

REPO = Path(__file__).resolve().parent.parent
REC = REPO / "recordings"
LAMBDA = gps.C_LIGHT / gps.FREQ_HZ
BPM, RATES = 10, F.PAYLOAD_RATES
BLOCK_N, NOISE_WIN_S, SPEC_HALF_HZ, SPEC_SEG = 452, 5.0, 25e3, 4096
BLOCK_S = BLOCK_N / F.FS   # about 2 ms
MOVING_MPS = 1.0
IMP_N, IMP_DB = 16, 12.0   # impulse detector: 16-sample (70 us) blocks, 12 dB over the median in BOTH side bands (broadband)
IMP_BANDS = ((-65e3, 35e3), (45e3, 15e3))   # (centre, half width) Hz: -100..-30 kHz and 30..60 kHz (the RTL DC is at +75 kHz)
ROBUST = (("QPSK 1/2", "7.08k"), ("QPSK 1/2", "14.15k"))
NOISE = ("rec_rtlsdr_20261025T123941Z", "rec_rtlsdr_20261025T132918Z", "rec_rtlsdr_20261025T134613Z", "rec_rtlsdr_20261025T143932Z")
RUNS = {"rec_rtlsdr_20261025T124458Z": "indoor home", "rec_rtlsdr_20261025T133127Z": "front of home",
        "rec_rtlsdr_20261025T134800Z": "Site A stationary", "rec_rtlsdr_20261025T140231Z": "hill moving",
        "rec_rtlsdr_20261025T144135Z": "Site B stationary", "rec_rtlsdr_20261025T145252Z": "Site B slow movement",
        "rec_rtlsdr_20261025T150221Z": "highway moving"}
TIMELINE = ("rec_rtlsdr_20261025T134800Z", "rec_rtlsdr_20261025T140231Z", "rec_rtlsdr_20261025T144135Z",
            "rec_rtlsdr_20261025T145252Z", "rec_rtlsdr_20261025T150221Z")


def mode_rate(seq):
    mid, rs = F.ladder_step(seq, BPM, RATES)
    return fec.MODES[mid]["name"], F.RATE_LABELS[F.rate_index(rs)], mid, F.rate_index(rs)


def burst_s(mid, ri, length=254):
    return rx_v1.burst_samples(types.SimpleNamespace(has_payload=True, length=length, mode=mid, rate=ri)) / F.FS


HDR_S = rx_v1.burst_samples(types.SimpleNamespace(has_payload=False)) / F.FS   # preamble + header


def power_window(task):
    """Worker: 2 ms block powers in +-17 kHz of the own range and the per-second median-Welch spectrum (+-25 kHz, dB per bin)."""
    info, i, k, w = task
    lo_in, hi_in, base0 = FC.window_bounds(info, k, w)
    x_in = FC.read_window(info, lo_in, hi_in)
    y, _ = sync.to_baseband(x_in, info["fs"], info["offset"], F.PAYLOAD_RATES[0], 8)
    h = signal.firwin(257, FC.BAND_HZ, fs=F.FS)
    pw = np.abs(signal.oaconvolve(y, h, mode="same")) ** 2
    own = y[max(k - base0, 0):max(k + w - base0, 0)]
    pown = pw[max(k - base0, 0):max(k + w - base0, 0)]
    n = BLOCK_N
    blocks = pown[:len(pown) // n * n].reshape(-1, n).mean(axis=1)
    # task 0030: fraction of ADC-limit samples (I or Q) in each block, on the input samples that belong to the block
    cum = np.r_[0, np.cumsum(OV.clip_mask(x_in, info.get("device")), dtype=np.int64)]
    ed = np.round((max(k - base0, 0) + np.arange(len(blocks) + 1) * n) * info["q"] / info["p"]).astype(int)
    clip_blocks = np.array([OV.clip_frac(cum, a, b) for a, b in zip(ed[:-1], ed[1:])])
    own_sl = slice(max(k - base0, 0), max(k + w - base0, 0))
    hits = []
    for fc, bw in IMP_BANDS:
        hb = signal.firwin(129, bw, fs=F.FS) * np.exp(2j * np.pi * fc * np.arange(129) / F.FS)
        ob = np.abs(signal.oaconvolve(y, hb, mode="same")[own_sl]) ** 2
        ob = ob[:len(ob) // IMP_N * IMP_N].reshape(-1, IMP_N).mean(axis=1)
        hits.append(ob / np.median(ob))
    lvl = np.minimum(*hits)
    hit = np.flatnonzero(lvl > 10 ** (IMP_DB / 10))
    cut = np.flatnonzero(np.diff(hit) > 2) + 1
    imp = [(k + hit[j0] * IMP_N, float(10 * np.log10(lvl[hit[j0:j1]].max()))) for j0, j1 in zip(np.r_[0, cut], np.r_[cut, len(hit)])] if len(hit) else []
    sec = int(F.FS)
    specs = []
    for s in range(0, len(own) - sec + 1, sec):
        f, p = signal.welch(own[s:s + sec], F.FS, window="hann", nperseg=SPEC_SEG, return_onesided=False, detrend=False, average="median")
        f, p = np.fft.fftshift(f), np.fft.fftshift(p)
        m = np.abs(f) <= SPEC_HALF_HZ
        specs.append(10 * np.log10(np.maximum(p[m] * F.FS / SPEC_SEG, 1e-30)))
        fk = f[m]
    return i, blocks, np.array(specs), (fk if specs else None), imp, clip_blocks


def scan_recording(stem, jobs):
    path = REC / f"{stem}.cf32"
    meta = FC.meta_global(path)
    g, cap = meta["global"], (meta.get("captures") or [{}])[0]
    info = FC.file_info(path, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
    w = BLOCK_N * round(10.0 * F.FS / BLOCK_N)   # whole blocks per window, so the block index stays aligned with time
    nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
    parts = sorted(pmap(power_window, [(info, i, k, w) for i, k in enumerate(range(0, nout, w))], jobs=jobs), key=lambda r: r[0])
    blocks = np.concatenate([p[1] for p in parts])
    specs = np.concatenate([p[2] for p in parts if len(p[2])])
    f = next(p[3] for p in parts if p[3] is not None)
    imp = np.array([(a / F.FS, d) for p in parts for a, d in p[4]]).reshape(-1, 2)
    clip_blocks = np.concatenate([p[5] for p in parts])
    rf_centre = g["sounder:frequency"] + info["offset"]
    return {"g": g, "cap": cap, "blocks": blocks, "impulses": imp, "spec": specs, "spec_f": f, "clip_blocks": clip_blocks, "rf_centre": rf_centre,
            "cal": (g.get("sounder:calibration") or {}).get("dbm_per_dbfs"), "duration_s": info["n"] / info["fs"],
            "t0_utc": datetime.fromisoformat(cap["core:datetime"].replace("Z", "+00:00")).timestamp()}


def read_bursts(stem):
    with open(REPO / "analysis" / "results" / f"field_{stem}" / "bursts.csv") as fh:
        return list(csv.DictReader(fh))


def read_gps(stem):
    """GPS fixes of the recording: t_utc, lat, lon, speed, hmsl (fix_ok only)."""
    rows = []
    p = REC / f"{stem}.gps.jsonl"
    if not p.exists():
        return None
    for line in p.open():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "pvt" and d.get("fix_ok") and d.get("lat") is not None:
            rows.append((datetime.fromisoformat(d["utc"]).timestamp(), d["lat"], d["lon"], d.get("gspeed_ms", np.nan),
                         d.get("hmsl_m", np.nan), d.get("heading_deg", np.nan)))
    a = np.array(rows, float)
    return {k: a[:, j] for j, k in enumerate(("t", "lat", "lon", "speed", "hmsl", "heading"))} if len(a) else None


def timeline(bursts, scan, period):
    """One row per sent burst between the first and last counter the recording can hold."""
    ok = [(int(b["seq"]), float(b["t_s"])) for b in bursts if b["hdr_ok"] == "True"]
    seqs, ts = np.array([s for s, _ in ok]), np.array([t for _, t in ok])
    def per(s):
        n, r, mid, ri = mode_rate(s)
        return period.get((n, r), burst_s(mid, ri) + 0.0214)
    # extend to the recording edges
    lo, t = seqs[0], ts[0]
    while t - per(lo - 1) > 0:
        lo -= 1
        t -= per(lo)
    hi, t = seqs[-1], ts[-1]
    while t + per(hi) + per(hi + 1) < scan["duration_s"]:
        hi += 1
        t += per(hi - 1)
    allseq = np.arange(lo, hi + 1)
    cum = np.r_[0.0, np.cumsum([per(s) for s in allseq[:-1]])]
    # piecewise: cumulative nominal time shifted to the nearest anchors (linear correction between anchors)
    ai = np.searchsorted(allseq, seqs)
    corr = ts - cum[ai]
    texp = cum + np.interp(np.arange(len(allseq)), ai, corr)
    by_seq = {int(b["seq"]): b for b in bursts if b["hdr_ok"] == "True"}
    failed = sorted(float(b["t_s"]) for b in bursts if b["hdr_ok"] != "True")
    clip_of = {id(b): _f(b.get("clip_frac")) for b in bursts}
    rows = []
    for s, te in zip(allseq, texp):
        n, r, mid, ri = mode_rate(int(s))
        b = by_seq.get(int(s))
        row = {"seq": int(s), "mode": n, "rate": r, "t_s": te, "dur_s": burst_s(mid, ri)}
        if b is not None:
            row |= {"status": "found", "t_s": float(b["t_s"]), "cfo_hz": float(b["cfo_hz"]), "hdr_ok": True,
                    "pay_ok": b["pay_ok"] == "True", "sinr_hdr_db": _f(b["sinr_hdr_db"]), "sinr_pay_db": _f(b["sinr_pay_db"]),
                    "sinr_pay_pilot_db": _f(b["sinr_pay_pilot_db"]), "truncated": b["status"] == "truncated",
                    "clip_frac": clip_of[id(b)]}
        else:
            j = np.searchsorted(failed, te)
            near = [x for x in failed[max(j - 1, 0):j + 1] if abs(x - te) < 0.04]
            row |= {"status": "header failed" if near else "lost", "hdr_ok": False, "pay_ok": False}
            if near:
                row["t_s"] = near[0]
        if not np.isfinite(row.get("clip_frac", np.nan)):   # no clip_frac in bursts.csv (older decode), lost burst: from the scan
            row["clip_frac"] = scan_clip_frac(scan, row["t_s"], row["dur_s"] if row["status"] == "found" else HDR_S)
        row["overload"] = OV.is_overloaded(row["clip_frac"])
        rows.append(row)
    return rows


def scan_clip_frac(scan, t, dur):
    """Mean ADC-limit fraction over the 2 ms blocks that cover [t, t + dur] (NaN without a clip scan)."""
    cb = scan.get("clip_blocks")
    if cb is None or not len(cb):
        return float("nan")
    seg = cb[max(int(t / BLOCK_S), 0):min(max(int(t / BLOCK_S) + 1, int(np.ceil((t + dur) / BLOCK_S))), len(cb))]
    return float(np.nanmean(seg)) if len(seg) else float("nan")


def overload_summary(rows, scan):
    """Task 0030: overloaded bursts of the time line (count, how many failed, times) and the recording's events (blocks of the
    scan with more than 1 % ADC-limit samples, gaps < 50 ms merged). Same definitions as analysis.field_check."""
    cb = np.nan_to_num(scan.get("clip_blocks", np.array([])))
    iv = OV.merge_intervals([[j * BLOCK_S, (j + 1) * BLOCK_S] for j in np.flatnonzero(cb > OV.BLOCK_FRAC)])
    ev, tot = OV.events_summary(iv)
    ov = [r for r in rows if r.get("overload")]
    return {"bursts": len(ov), "failed": sum(not (r["status"] == "found" and r["pay_ok"]) for r in ov),
            "times_s": [float(r["t_s"]) for r in ov], "events": ev, "event_s": tot}


def _f(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return float("nan")


def gap_mask(rows, n):
    """Blocks that lie fully inside the scheduled 20 ms gaps between bursts (one block margin on both sides)."""
    m = np.zeros(n, bool)
    for a, b in zip(rows, rows[1:]):
        lo, hi = int((a["t_s"] + a["dur_s"]) / BLOCK_S) + 2, int(b["t_s"] / BLOCK_S) - 1
        if 0 <= lo < hi <= n:
            m[lo:hi] = True
    return m


def burst_power(rows, scan):
    """Burst power: mean of the blocks over the burst; noise: median of the gap blocks within +-NOISE_WIN_S (dBm, 34 kHz)."""
    bl, cal = scan["blocks"], scan["cal"] or 0.0
    gm = gap_mask(rows, len(bl))
    gi = np.flatnonzero(gm)
    nb = int(NOISE_WIN_S / BLOCK_S)
    scan["noise_gap_median_dbm"] = float(10 * np.log10(np.median(bl[gi])) + cal) if len(gi) else float("nan")
    for r in rows:
        a = int(r["t_s"] / BLOCK_S)
        e = max(a + 1, int((r["t_s"] + r["dur_s"]) / BLOCK_S))
        seg = bl[max(a, 0):min(e, len(bl))]
        near = bl[gi[(gi >= a - nb) & (gi < a + nb)]]
        noise = np.median(near) if len(near) >= 20 else np.median(bl[gi])
        p = float(seg.mean()) if len(seg) else np.nan
        r["power_dbm"] = 10 * np.log10(p) + cal if p > 0 else np.nan
        r["noise_dbm"] = 10 * np.log10(noise) + cal
        r["snr_db"] = 10 * np.log10(max(p - noise, 1e-30) / noise) if p > 0 else np.nan
        hseg = bl[max(a, 0):min(max(a + 1, int((r["t_s"] + HDR_S) / BLOCK_S)), len(bl))]
        ph = float(hseg.mean()) if len(hseg) else np.nan
        r["snr_hdr_db"] = 10 * np.log10(max(ph - noise, 1e-30) / noise) if ph > 0 else np.nan


def add_gps(rows, gp, scan, station):
    if gp is None:
        return
    t = scan["t0_utc"] + np.array([r["t_s"] for r in rows])
    gt = gp["t"]
    inside = (t >= gt[0]) & (t <= gt[-1])
    vals = {k: np.interp(t, gt, gp[k]) for k in ("lat", "lon", "speed", "hmsl")}
    hd = np.interp(t, gt, np.unwrap(np.radians(np.nan_to_num(gp["heading"]))))
    for i, r in enumerate(rows):
        if not inside[i]:
            continue
        r |= {"speed_mps": vals["speed"][i], "hmsl_m": vals["hmsl"][i]}
        if station:
            d, brg = gps.distance_bearing(vals["lat"][i], vals["lon"][i], station["tx_lat"], station["tx_lon"])
            d, brg = float(d), float(brg)
            r |= {"dist_m": d, "bearing_to_tx_deg": brg, "east_km": -d * np.sin(np.radians(brg)) / 1e3,
                  "north_km": -d * np.cos(np.radians(brg)) / 1e3}
            r["doppler_exp_hz"] = vals["speed"][i] / LAMBDA * np.cos(hd[i] - np.radians(brg))


def gps_motion(gp, scan):
    if gp is None:
        return None
    t0, t1 = scan["t0_utc"], scan["t0_utc"] + scan["duration_s"]
    m = (gp["t"] >= t0) & (gp["t"] <= t1)
    s, h, tt = gp["speed"][m], gp["hmsl"][m], gp["t"][m]
    # speed against displacement over 1 s
    sel = np.searchsorted(tt, np.arange(tt[0], tt[-1], 1.0))
    la, lo = gp["lat"][m][sel], gp["lon"][m][sel]
    disp = np.array([float(gps.distance_bearing(la[i + 1], lo[i + 1], la[i], lo[i])[0]) for i in range(len(sel) - 1)])
    dt = np.diff(tt[sel])
    sm = (s[sel][:-1] + s[sel][1:]) / 2
    err = np.abs(sm - disp / np.maximum(dt, 1e-3))
    return {"gps_duration_s": float(tt[-1] - tt[0]), "fixes": int(m.sum()), "speed_median_mps": float(np.median(s)),
            "speed_p90_mps": float(np.percentile(s, 90)), "speed_max_mps": float(s.max()),
            "moving_fraction": float(np.mean(s > MOVING_MPS)), "hmsl_median_m": float(np.nanmedian(h)),
            "hmsl_min_m": float(np.nanmin(h)), "hmsl_max_m": float(np.nanmax(h)),
            "speed_vs_displacement_abs_err_mps": {"median": float(np.median(err)), "p90": float(np.percentile(err, 90))}}


def loss_stretches(rows, min_len=3):
    """Runs of >= min_len consecutive not-decoded bursts (lost or header failed) with time, distance, speed, power around them."""
    out, i = [], 0
    while i < len(rows):
        if rows[i]["status"] == "found":
            i += 1
            continue
        j = i
        while j < len(rows) and rows[j]["status"] != "found":
            j += 1
        if j - i >= min_len:
            seg = rows[i:j]
            ctx = [r for r in rows[max(i - 20, 0):i] + rows[j:j + 20] if r["status"] == "found"]
            out.append({"t_start_s": seg[0]["t_s"], "t_end_s": seg[-1]["t_s"] + seg[-1]["dur_s"], "bursts": j - i,
                        "header_failed": sum(r["status"] == "header failed" for r in seg),
                        "power_in_dbm": _nanmed([r["power_dbm"] for r in seg]), "power_around_dbm": _nanmed([r["power_dbm"] for r in ctx]),
                        "noise_dbm": _nanmed([r["noise_dbm"] for r in seg]), "dist_m": _nanmed([r.get("dist_m", np.nan) for r in seg]),
                        "speed_mps": _nanmed([r.get("speed_mps", np.nan) for r in seg]),
                        "hmsl_m": _nanmed([r.get("hmsl_m", np.nan) for r in seg])})
        i = j
    for s in out:
        drop = s["power_around_dbm"] - s["power_in_dbm"]
        s["power_drop_db"] = drop
        snr = 10 * np.log10(max(10 ** ((s["power_in_dbm"] - s["noise_dbm"]) / 10) - 1, 1e-30)) if np.isfinite(s["power_in_dbm"]) else np.nan
        s["snr_in_db"] = snr
        s["kind"] = ("signal below the noise (path loss / shadowing)" if snr < 0 else
                     "fade (power drop)" if drop > 3 else
                     "signal present, no power drop: interference or receiver" if np.isfinite(drop) else "unknown")
    return out


def _nanmed(v):
    v = np.array(v, float)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else float("nan")


def fading(rows, scan):
    """Burst-level and 2 ms block-level (inside bursts) power statistics, K factor, fade depths, LCR / AFD vs Rayleigh."""
    bl, cal = scan["blocks"], scan["cal"] or 0.0
    fb = [r for r in rows if r["status"] == "found" and np.isfinite(r["power_dbm"])]
    pb = np.array([10 ** ((r["power_dbm"] - r["noise_dbm"]) / 10) - 1 for r in fb]) * np.array([10 ** (r["noise_dbm"] / 10) for r in fb])
    pb = pb[pb > 0]
    idx, sig = [], []
    for r in rows:
        a, e = int(r["t_s"] / BLOCK_S) + 2, int((r["t_s"] + r["dur_s"]) / BLOCK_S) - 1
        if r["status"] != "found" or e <= a:
            continue
        n = 10 ** ((r["noise_dbm"] - cal) / 10)
        idx.append(np.arange(a, min(e, len(bl))))
        sig.append(np.full(len(idx[-1]), n))
    idx = np.concatenate(idx)
    pblk = bl[idx] - np.concatenate(sig)
    tb = idx * BLOCK_S
    good = pblk > 0
    pblk_db = 10 * np.log10(np.maximum(pblk, 1e-30))
    # large scale: 1 s mean, small scale: blocks relative to it
    sec = np.floor(tb).astype(int)
    lmean = np.zeros(sec.max() + 1)
    cnt = np.bincount(sec, minlength=len(lmean))
    lmean = np.bincount(sec, weights=np.maximum(pblk, 0), minlength=len(lmean)) / np.maximum(cnt, 1)
    rel = pblk / np.maximum(lmean[sec], 1e-30)
    ok = cnt[sec] > 20
    ls = 10 * np.log10(lmean[cnt > 20])
    snr_blk = pblk / np.concatenate(sig)
    hi_snr = ok & (snr_blk > 3)
    out = {"burst_power_std_db": float(np.std(10 * np.log10(pb))) if len(pb) else None,
           "burst_k_factor_db": fading_stats.k_factor_db(pb) if len(pb) > 10 else None,
           "large_scale_1s_std_db": float(np.std(ls)) if len(ls) > 2 else None,
           "large_scale_1s_range_db": [float(np.percentile(ls, 5)), float(np.percentile(ls, 95))] if len(ls) > 2 else None,
           "small_scale_std_db": float(np.std(10 * np.log10(rel[hi_snr & (rel > 0)]))) if hi_snr.sum() > 100 else None,
           "small_scale_k_factor_db": fading_stats.k_factor_db(rel[hi_snr]) if hi_snr.sum() > 100 else None,
           "small_scale_fade_depth_db": fading_stats.fade_depth_percentiles(rel[hi_snr]) if hi_snr.sum() > 100 else None,
           "rayleigh_fade_depth_db": {p: float(-10 * np.log10(-np.log(1 - p / 100) / np.log(2))) for p in (1, 5, 10)},
           "blocks": int(len(pblk)), "blocks_below_noise_fraction": float(np.mean(~good)),
           "note": ("block level: 2 ms blocks inside decoded bursts, noise subtracted; small scale = blocks / their 1 s mean (only "
                    "blocks with SNR > 3 dB, so deep fades are under-represented); large scale = 1 s means. Fade depth: percentiles "
                    "of power relative to the median, Rayleigh for comparison")}
    # LCR / AFD on the burst-level series (one value per burst, ~7 per second; resolves fades longer than ~0.3 s)
    if len(fb) > 50:
        t = np.array([r["t_s"] for r in fb])
        p = np.array([max(10 ** (r["power_dbm"] / 10) - 10 ** (r["noise_dbm"] / 10), 1e-30) for r in fb])
        out["burst_lcr_afd"] = fading_stats.empirical_lcr_afd(t, p, thresholds_db=(-3.0, -6.0, -10.0), ref="median")
    return out


def predict_awgn(rows, cache, real=False):
    """Per found / failed burst: predicted payload PER at its power SNR (flat channel, sim/ratecontrol abstraction)."""
    _, rc = onair_report._sim_modules()
    for r in rows:
        if not np.isfinite(r.get("snr_db", np.nan)):
            continue
        mod = next((m["mod"] for m in rc.LAD if onair_report._norm_mode(m["name"]) == onair_report._norm_mode(r["mode"])), None)
        if mod is None:
            continue
        sp = round((r["snr_db"] - 10 * np.log10(34e3 / 28300) + rc.PAPR[mod]) * 4) / 4   # model reference: 28.3 kHz, peak (onair_report.predict)
        key = (r["mode"], r["rate"], sp)
        if key not in cache:
            cache[key] = onair_report.predicted_per(r["mode"], r["rate"], 254, None, sp, 7075.0, real=real)
        r["per_awgn"] = cache[key]


def mode_compare(rows):
    out = []
    keys = sorted({(r["mode"], r["rate"]) for r in rows}, key=lambda k: (onair_report.RATE_RS[k[1]] * -1, [m["name"] for m in fec.MODES].index(k[0])))
    for k in keys:
        rs_all = [r for r in rows if (r["mode"], r["rate"]) == k]
        rs = [r for r in rs_all if not r.get("overload")]   # PER statistics without overloaded bursts (task 0030), both numbers given
        found = [r for r in rs if r["status"] == "found" and not r.get("truncated")]
        found_all = [r for r in rs_all if r["status"] == "found" and not r.get("truncated")]
        pred = [r["per_awgn"] for r in found if r.get("per_awgn") is not None]
        out.append({"mode": k[0], "rate": k[1], "sent": len(rs), "found": len(found),
                    "per_of_found": 1 - sum(r["pay_ok"] for r in found) / len(found) if found else None,
                    "per_of_sent": 1 - sum(r["pay_ok"] for r in rs) / len(rs) if rs else None,
                    "overloaded": len(rs_all) - len(rs), "sent_incl_overloaded": len(rs_all), "found_incl_overloaded": len(found_all),
                    "per_of_found_incl_overloaded": 1 - sum(r["pay_ok"] for r in found_all) / len(found_all) if found_all else None,
                    "per_of_sent_incl_overloaded": 1 - sum(r["pay_ok"] for r in rs_all) / len(rs_all),
                    "per_awgn_predicted": float(np.mean(pred)) if pred else None,
                    "snr_median_db": _nanmed([r["snr_db"] for r in found]),
                    "sinr_pay_median_db": _nanmed([r["sinr_pay_db"] for r in found]),
                    "sinr_pilot_median_db_failed": _nanmed([r["sinr_pay_pilot_db"] for r in found if not r["pay_ok"]])})
    return out


def header_limit(rows):
    """Header decode rate per rate label against the SNR over the preamble + header part of the burst (1 dB bins; lost bursts at
    their scheduled time). The header is sent at the base rate whatever the payload rate, so the rates differ only by chance."""
    out = {}
    for rl in F.RATE_LABELS + ("all",):
        rs = [r for r in rows if rl in ("all", r["rate"]) and np.isfinite(r.get("snr_hdr_db", np.nan))]
        bins = {}
        for r in rs:
            b = int(np.clip(np.floor(r["snr_hdr_db"]), -10, 30))
            c = bins.setdefault(b, [0, 0, 0])
            c[0] += 1
            c[1] += r["status"] == "found"
            c[2] += r["status"] == "lost"
        out[rl] = {str(b): {"sent": c[0], "header_ok": c[1], "lost_completely": c[2]} for b, c in sorted(bins.items())}
        okv = np.sort([r["snr_hdr_db"] for r in rs if r["status"] == "found"])
        out[rl + "_header_ok_snr_p1_p5_db"] = [float(np.percentile(okv, 1)), float(np.percentile(okv, 5))] if len(okv) > 20 else None
        z = [r for r in rs if 0 <= r["snr_hdr_db"] < 6]
        out[rl + "_snr_0_6_db"] = {"sent": len(z), "header_ok": sum(r["status"] == "found" for r in z),
                                   "lost_completely": sum(r["status"] == "lost" for r in z)}
    return out


def spurs(scan, rows, min_db=8.0):
    """Narrow lines in +-25 kHz around the channel: from the median over the gap-dominated seconds and the whole run; per line the
    level per second and the correlation with lost bursts."""
    S, f = scan["spec"], scan["spec_f"]
    med = np.median(S, axis=0)
    k = int(3e3 / (f[1] - f[0])) | 1
    floor = signal.medfilt(med, k)
    pk, pr = signal.find_peaks(med - floor, height=min_db)
    lost_s = np.zeros(len(S))
    for r in rows:
        si = int(r["t_s"])
        if si < len(S) and r["status"] != "found":
            lost_s[si] += 1
    lines = []
    for i in pk:
        if abs(f[i]) < 300:
            continue
        lvl = S[:, i] - floor[i]
        c = float(np.corrcoef(lvl, lost_s)[0, 1]) if lost_s.std() > 0 and lvl.std() > 0 else None
        lines.append({"rf_hz": float(scan["rf_centre"] + f[i]), "offset_from_channel_hz": float(f[i]),
                      "in_channel": bool(abs(f[i]) <= FC.BAND_HZ), "above_floor_db": float(med[i] - floor[i]),
                      "level_dbm_bin": float(med[i] + (scan["cal"] or 0.0)), "present_fraction_s": float(np.mean(lvl > min_db / 2)),
                      "corr_with_lost_per_s": c})
    lines.sort(key=lambda d: -d["above_floor_db"])
    return {"bin_hz": float(f[1] - f[0]), "lines": lines[:10],
            "note": "median-Welch spectrum per second, median over the run, lines >= 8 dB above a 3 kHz median floor; the wanted "
                    "signal is inside +-17 kHz, so in-channel lines must exceed the signal spectrum to show"}


def impulses(scan, rows=None):
    """Broadband impulses (IMP_BANDS on both sides of the channel at once): rate, strength (dB over the side-band median, the weaker
    side), and the payload failure rate of bursts with and without an impulse inside, for the modes whose AWGN-predicted PER at the
    burst's SNR is below 1 % (failures there are not explained by the SNR)."""
    imp = scan["impulses"]
    out = {"count": int(len(imp)), "per_s": float(len(imp) / scan["duration_s"]),
           "above_median_db_p50_p90": [float(np.percentile(imp[:, 1], 50)), float(np.percentile(imp[:, 1], 90))] if len(imp) else None,
           "interval_s_median": float(np.median(np.diff(imp[:, 0]))) if len(imp) > 2 else None}
    if len(imp) > 10:   # periodicity: phase coherence of the impulse times folded with periods of 50-200 ms
        P = np.linspace(0.05, 0.2, 3001)
        R = np.abs(np.exp(2j * np.pi * imp[:, 0][None, :] / P[:, None]).mean(axis=1))
        out["period"] = {"period_s": float(P[np.argmax(R)]), "freq_hz": float(1 / P[np.argmax(R)]), "coherence": float(R.max())}
    if rows:
        ti = imp[:, 0] if len(imp) else np.array([])
        fb = [r for r in rows if r["status"] == "found" and not r.get("truncated")]
        hit = [bool(np.any((ti >= r["t_s"]) & (ti <= r["t_s"] + r["dur_s"]))) for r in fb]
        for r, h in zip(fb, hit):
            r["impulse"] = h
        clean = [r for r in fb if r.get("per_awgn") is not None and r["per_awgn"] < 0.01]
        for rl in ("all",) + F.RATE_LABELS:
            for name, sel in (("with_impulse", True), ("without_impulse", False)):
                rs = [r for r in clean if r["impulse"] == sel and rl in ("all", r["rate"])]
                out.setdefault("awgn_clean_modes", {}).setdefault(rl, {})[name] = {
                    "bursts": len(rs), "payload_fail": sum(not r["pay_ok"] for r in rs),
                    "per": (sum(not r["pay_ok"] for r in rs) / len(rs)) if rs else None}
        lost = [r for r in rows if r["status"] != "found"]
        out["not_decoded_with_impulse"] = sum(bool(np.any((ti >= r["t_s"]) & (ti <= r["t_s"] + r["dur_s"]))) for r in lost)
        out["not_decoded"] = len(lost)
    return out


def link_budget(rows, run, tx_dbm):
    fb = [r for r in rows if r["status"] == "found" and np.isfinite(r["power_dbm"])]
    p = _nanmed([r["power_dbm"] for r in fb])
    d = _nanmed([r.get("dist_m", np.nan) for r in fb])
    fs = onair_report.fspl_db(d, gps.FREQ_HZ) if np.isfinite(d) else np.nan
    out = {"distance_m": d, "tx_port_dbm": tx_dbm, "burst_power_dbm_median": p, "loss_db": tx_dbm - p, "free_space_db": fs,
           "excess_db": tx_dbm - p - fs, "field_check_burst_power_dbm": run.get("burst_power_dbm")}
    if np.isfinite(d) and len(fb) > 50 and any(r.get("speed_mps", 0) > MOVING_MPS for r in fb):
        dd = np.array([r.get("dist_m", np.nan) for r in fb])
        ex = np.array([tx_dbm - r["power_dbm"] - onair_report.fspl_db(x, gps.FREQ_HZ) for r, x in zip(fb, dd)])
        sp = np.array([r.get("speed_mps", np.nan) for r in fb])
        m = np.isfinite(ex) & np.isfinite(sp)
        bins = {}
        for lo, hi, name in ((0, 1, "standing"), (1, 8.3, "<=30 km/h"), (8.3, 16.7, "30-60 km/h"), (16.7, 99, ">60 km/h")):
            s = m & (sp >= lo) & (sp < hi)
            if s.sum() >= 10:
                bins[name] = {"bursts_found": int(s.sum()), "excess_median_db": float(np.median(ex[s])), "excess_p10_p90_db":
                              [float(np.percentile(ex[s], 10)), float(np.percentile(ex[s], 90))],
                              "distance_median_m": float(np.median(dd[s]))}
        out["excess_by_speed"] = bins
        db_ = np.floor(dd[m] / 250) * 250
        out["excess_by_distance_250m"] = {str(int(b)): {"n": int((db_ == b).sum()), "excess_median_db": float(np.median(ex[m][db_ == b]))}
                                          for b in np.unique(db_) if (db_ == b).sum() >= 10}
    return out


def doppler(rows):
    fb = [r for r in rows if r["status"] == "found" and np.isfinite(r.get("doppler_exp_hz", np.nan))]
    if len(fb) < 30:
        return None
    t = np.array([r["t_s"] for r in fb])
    cfo = np.array([r["cfo_hz"] for r in fb])
    de = np.array([r["doppler_exp_hz"] for r in fb])
    A = np.c_[np.ones_like(t), t, de]
    coef, *_ = np.linalg.lstsq(A, cfo, rcond=None)
    res = cfo - A @ coef
    A0 = A[:, :2]
    c0, *_ = np.linalg.lstsq(A0, cfo, rcond=None)
    return {"bursts": len(fb), "expected_doppler_range_hz": [float(de.min()), float(de.max())],
            "fit_slope_cfo_per_expected_doppler": float(coef[2]), "cfo_offset_hz": float(coef[0]), "cfo_drift_hz_per_s": float(coef[1]),
            "residual_rms_hz": float(np.std(res)), "residual_rms_without_doppler_hz": float(np.std(cfo - A0 @ c0)),
            "note": "CFO of every decoded header = RTL-SDR offset + slow drift + radial Doppler (v/lambda cos(heading - bearing to TX)); "
                    "slope 1 means the CFO follows the GPS Doppler. analysis.doppler_check needs sounder v0 main taps and does not "
                    "apply to frame v1 bursts"}


def plots(stem, label, rows, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t = np.array([r["t_s"] for r in rows])
    st = np.array([r["status"] for r in rows])
    pw = np.array([r["power_dbm"] for r in rows])
    nz = np.array([r["noise_dbm"] for r in rows])
    snr = np.array([r["snr_db"] for r in rows])
    sp = np.array([r.get("speed_mps", np.nan) for r in rows]) * 3.6
    dist = np.array([r.get("dist_m", np.nan) for r in rows])
    fig, ax = plt.subplots(3, 1, figsize=(11, 8), sharex=True)
    for s, c in (("found", "tab:blue"), ("header failed", "tab:orange"), ("lost", "tab:red")):
        m = st == s
        ax[0].plot(t[m], pw[m], ".", ms=3, color=c, label=f"{s} ({m.sum()})")
    ax[0].plot(t, nz, "-", color="gray", lw=0.8, label="noise (34 kHz)")
    ax[0].set_ylabel("burst power, dBm")
    ax[0].legend(fontsize=8, loc="lower left")
    ax[1].plot(t[st == "found"], snr[st == "found"], ".", ms=3)
    ax[1].plot(t[st != "found"], np.maximum(snr[st != "found"], -20), "x", ms=3, color="tab:red")
    ax[1].set_ylabel("SNR in 34 kHz, dB (clipped at -20)")
    ax[1].set_ylim(-21, max(25, np.nanmax(snr) + 2) if np.isfinite(snr).any() else 25)
    ax[1].grid(alpha=0.3)
    ax[2].plot(t, sp, color="tab:green", label="speed km/h")
    ax[2].set_ylabel("speed, km/h")
    a2 = ax[2].twinx()
    a2.plot(t, dist / 1e3, color="tab:purple", label="distance km")
    a2.set_ylabel("distance to TX, km")
    ax[2].set_xlabel("time in recording, s")
    fig.suptitle(f"{label} ({stem})")
    fig.tight_layout()
    fig.savefig(out / f"{stem}_timeline.png", dpi=110)
    plt.close(fig)
    # robust modes PER against distance and position
    fig, ax = plt.subplots(1, 2, figsize=(12, 5))
    for k, c in zip(ROBUST, ("tab:blue", "tab:orange")):
        rs = [r for r in rows if (r["mode"], r["rate"]) == k and np.isfinite(r.get("dist_m", np.nan))]
        if not rs:
            continue
        d = np.array([r["dist_m"] for r in rs])
        okv = np.array([r["pay_ok"] for r in rs], float)
        edges = np.linspace(d.min(), d.max() + 1, 8)
        cen, per = [], []
        for a, b in zip(edges[:-1], edges[1:]):
            m = (d >= a) & (d < b)
            if m.sum() >= 3:
                cen.append((a + b) / 2e3)
                per.append(1 - okv[m].mean())
        ax[0].plot(cen, per, "o-", color=c, label=f"{k[0]} @ {k[1]} (of sent)")
    ax[0].set_xlabel("distance to TX, km")
    ax[0].set_ylabel("PER")
    ax[0].set_ylim(-0.02, 1.02)
    ax[0].legend()
    ax[0].grid(alpha=0.3)
    e = np.array([r.get("east_km", np.nan) for r in rows])
    n = np.array([r.get("north_km", np.nan) for r in rows])
    sc = ax[1].scatter(e[st == "found"], n[st == "found"], c=snr[st == "found"], s=6, cmap="viridis")
    ax[1].scatter(e[st != "found"], n[st != "found"], marker="x", s=10, color="tab:red", label="not decoded")
    ax[1].plot(0, 0, "k^", label="TX")
    plt.colorbar(sc, ax=ax[1], label="SNR, dB")
    ax[1].set_xlabel("east of TX, km")
    ax[1].set_ylabel("north of TX, km")
    ax[1].axis("equal")
    ax[1].legend(fontsize=8)
    fig.suptitle(f"{label}: robust modes and route (positions relative to the TX)")
    fig.tight_layout()
    fig.savefig(out / f"{stem}_route.png", dpi=110)
    plt.close(fig)


def write_rows(rows, path):
    keys = ["seq", "mode", "rate", "status", "t_s", "dur_s", "power_dbm", "noise_dbm", "snr_db", "snr_hdr_db", "hdr_ok", "pay_ok", "per_awgn", "cfo_hz",
            "sinr_hdr_db", "sinr_pay_db", "sinr_pay_pilot_db", "truncated", "speed_mps", "hmsl_m", "dist_m", "bearing_to_tx_deg",
            "east_km", "north_km", "doppler_exp_hz", "impulse", "clip_frac", "overload"]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, keys, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.4f}" if isinstance(v, float) else v) for k, v in r.items()})


def tx_power(scan, log):
    """TX port power of the run that contains the recording (logs/onair.jsonl), dBm."""
    t0, t1 = scan["t0_utc"], scan["t0_utc"] + scan["duration_s"]
    for d in log:
        if "stop_utc" not in d:
            continue
        a = datetime.fromisoformat(d.get("tx_start_utc", d["start_utc"]).replace("Z", "+00:00")).timestamp()
        b = datetime.fromisoformat(d["stop_utc"].replace("Z", "+00:00")).timestamp()
        if a <= t0 and t1 <= b:
            return d["power_target_dbm"], d["gain"], "inside"
        if a < t1 and t0 < b:
            return d["power_target_dbm"], d["gain"], "partial"
    return None, None, "no TX run"


def blanker_summary(fcj):
    """Task 0026: impulse blanker figures of field_check.json (ADR 0022), or None for runs decoded before it existed. The burst
    time line of this module is built from bursts.csv, i.e. from the blanker's decode when it was on."""
    b = fcj.get("blanker")
    if not b:
        return None
    if not b.get("enabled"):
        return {"enabled": False}
    best = lambda m: m and {k: m[k] for k in ("mode", "rate", "per", "goodput_kbps")}   # noqa: E731
    cf = fcj.get("channel_filter") or {}
    return {"enabled": True, "impulses_per_s": b["impulses_per_s"], "blanked_fraction": b["blanked_fraction"],
            "payload_ok_with": b.get("payload_ok_with"), "payload_ok_without": b.get("payload_ok_without"),
            "best_with": best(fcj.get("best")), "best_without": best(b.get("best_without")),
            "channel_filter": cf.get("enabled", False),   # task 0029: the time line includes the filter when it was on (ADR 0023)
            "best_without_filter": best(cf.get("best_without"))}


def analyse(stem, jobs, out, cache, station, log, real=False):
    scan = scan_recording(stem, jobs)
    bursts = read_bursts(stem)
    fcj = json.loads((REPO / "analysis" / "results" / f"field_{stem}" / "field_check.json").read_text())
    ok = sorted(((int(b["seq"]), float(b["t_s"]), b["mode_name"], b["rate"]) for b in bursts if b["hdr_ok"] == "True"))
    period = {}
    for a, b in zip(ok, ok[1:]):
        if b[0] == a[0] + 1 and a[2]:
            period.setdefault((a[2], a[3]), []).append(b[1] - a[1])
    period = {k: float(np.median(v)) for k, v in period.items()}
    rows = timeline(bursts, scan, period)
    burst_power(rows, scan)
    gp = read_gps(stem)
    add_gps(rows, gp, scan, station)
    predict_awgn(rows, cache, real)
    tx_dbm, tx_gain, tx_cover = tx_power(scan, log)
    st = [r["status"] for r in rows]
    res = {"threshold_set": onair_report.THRESHOLD_SET[bool(real)], "label": RUNS.get(stem, stem), "recording_duration_s": scan["duration_s"], "tx_port_dbm": tx_dbm, "tx_gain": tx_gain,
           "tx_run_cover": tx_cover, "motion": gps_motion(gp, scan),
           "bursts": {"sent_in_recording": len(rows), "found": st.count("found"), "header_failed": st.count("header failed"),
                      "lost": st.count("lost"), "seq_range": [rows[0]["seq"], rows[-1]["seq"]],
                      "field_check_found": fcj["bursts_found"], "field_check_header_ok": fcj["header_ok"]},
           "snr_db_median_found": _nanmed([r["snr_db"] for r in rows if r["status"] == "found"]),
           "noise_dbm_median": _nanmed([r["noise_dbm"] for r in rows]), "noise_gap_median_dbm": scan["noise_gap_median_dbm"],
           "loss_stretches": loss_stretches(rows), "fading": fading(rows, scan), "modes": mode_compare(rows),
           "header_limit": header_limit(rows), "spurs": spurs(scan, rows), "impulses": impulses(scan, rows),
           "link_budget": link_budget(rows, fcj, tx_dbm) if tx_dbm is not None else None, "doppler": doppler(rows),
           "field_check": {k: fcj.get(k) for k in ("burst_power_dbm", "noise_power_dbm", "snr_db_34k_median", "header_crc_rate")},
           "blanker": blanker_summary(fcj), "overload": overload_summary(rows, scan)}
    write_rows(rows, out / f"{stem}_bursts.csv")
    if stem in TIMELINE:
        plots(stem, res["label"], rows, out)
    return res, rows


def failed_detail(stem, rows, out, n=6):
    """Site A-style look at failed payloads of the found bursts: constellation and spectrogram of the n failed bursts with the
    highest SNR (a failure at high SNR is not AWGN)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fails = sorted([r for r in rows if r["status"] == "found" and not r["pay_ok"] and not r.get("truncated")],
                   key=lambda r: -r["snr_db"])[:n]
    if not fails:
        return []
    path = REC / f"{stem}.cf32"
    meta = FC.meta_global(path)
    g = meta["global"]
    info = FC.file_info(path, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
    fig, ax = plt.subplots(2, len(fails), figsize=(3.2 * len(fails), 6.4))
    ax = np.atleast_2d(ax).reshape(2, -1)
    det = []
    for j, r in enumerate(fails):
        k = int((r["t_s"] - 0.05) * F.FS)
        w = int((r["dur_s"] + 0.1) * F.FS)
        lo, hi, base0 = FC.window_bounds(info, k, w)
        y, _ = sync.to_baseband(FC.read_window(info, lo, hi), info["fs"], info["offset"], F.PAYLOAD_RATES[0], 8)
        bs = [b for b in rx_v1.receive(y) if b["hdr_ok"] and b["header"].seq == r["seq"]]
        a = max(k - base0, 0)
        f_, t_, Sx = signal.spectrogram(y[a:a + w], F.FS, nperseg=256, noverlap=192, return_onesided=False)
        ax[1, j].pcolormesh(t_, np.fft.fftshift(f_) / 1e3, 10 * np.log10(np.fft.fftshift(Sx, axes=0) + 1e-20), shading="auto")
        ax[1, j].set_ylim(-40, 40)
        ax[1, j].set_xlabel("s")
        if j == 0:
            ax[1, j].set_ylabel("kHz")
        d = {"seq": r["seq"], "mode": r["mode"], "rate": r["rate"], "t_s": r["t_s"], "snr_db": r["snr_db"], "sinr_pay_pilot_db": r["sinr_pay_pilot_db"],
             "per_awgn": r.get("per_awgn")}
        if bs and "pay" in bs[0]:
            z = bs[0]["pay"]["z"][~bs[0]["pay"]["mask"]]
            ax[0, j].plot(z.real, z.imag, ".", ms=1)
            ax[0, j].set_aspect("equal")
            d |= {"bit_errors": bs[0].get("bit_errors"), "n_bits": bs[0].get("n_bits"), "cw_bitmap": bs[0].get("cw_bitmap"),
                  "redecoded_pay_ok": bool(bs[0].get("pay_ok"))}
        ax[0, j].set_title(f"seq {r['seq']} {r['mode']}@{r['rate']}\nSNR {r['snr_db']:.1f} pilot SINR {r['sinr_pay_pilot_db']:.1f}", fontsize=8)
        det.append(d)
    fig.tight_layout()
    fig.savefig(out / f"{stem}_failed_bursts.png", dpi=100)
    plt.close(fig)
    return det


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("stems", nargs="*", default=list(RUNS) + list(NOISE))
    p.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "field_20261025")
    p.add_argument("--real-thresholds", action="store_true", help="AWGN prediction with the measured thresholds of the full receiver "
                   "(sim/real_thresholds.json, task 0029) instead of the abstraction")
    add_jobs_argument(p)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    station, _ = gps.load_station()
    log = [json.loads(x) for x in (REPO / "logs" / "onair.jsonl").read_text().splitlines() if x.strip()]
    cache, results = {}, {}
    tset = onair_report.THRESHOLD_SET[a.real_thresholds]
    print(f"AWGN prediction thresholds: {tset}", flush=True)
    for stem in a.stems:
        print(f"{stem} ...", flush=True)
        if not (REPO / "analysis" / "results" / f"field_{stem}" / "bursts.csv").exists():
            scan = scan_recording(stem, a.jobs)   # noise-only recording (TX off): impulses only
            results[stem] = {"label": "noise check (TX off)", "recording_duration_s": scan["duration_s"], "impulses": impulses(scan),
                             "spurs": spurs(scan, []), "tx": tx_power(scan, log)[2]}
            print(f"  impulses {results[stem]['impulses']['per_s']:.2f}/s", flush=True)
            continue
        res, rows = analyse(stem, a.jobs, a.out, cache, station, log, a.real_thresholds)
        if stem in ("rec_rtlsdr_20261025T134800Z", "rec_rtlsdr_20261025T144135Z"):
            res["failed_bursts"] = failed_detail(stem, rows, a.out)
        results[stem] = res
        b = res["bursts"]
        print(f"  sent {b['sent_in_recording']} found {b['found']} hdr-fail {b['header_failed']} lost {b['lost']}  "
              f"SNR {res['snr_db_median_found']:.1f} dB  noise {res['noise_dbm_median']:.1f} dBm", flush=True)
        o = res["overload"]
        print("  overload: " + (f"{len(o['events'])} events, {o['event_s']:.1f} s; {o['bursts']} bursts overloaded ({o['failed']} failed), excluded "
                                "from the PER table" if o["events"] or o["bursts"] else "none"), flush=True)
        if (bk := res.get("blanker")) and bk.get("enabled"):
            bm = lambda m: f"{m['mode']} @{m['rate']} {m['goodput_kbps']:.1f} kbps" if m else "none"   # noqa: E731
            print(f"  blanker: {bk['impulses_per_s']:.1f} impulses/s, payload OK with {bk['payload_ok_with']} / without "
                  f"{bk['payload_ok_without']}; best with {bm(bk['best_with'])}, without {bm(bk['best_without'])}", flush=True)
    results["_threshold_set"] = tset
    (a.out / "results.json").write_text(json.dumps(_clean(results), indent=1))
    print(f"wrote {a.out / 'results.json'}")


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else round(float(o), 4)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


if __name__ == "__main__":
    main()
