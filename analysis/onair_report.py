# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Campaign report for the on-air runs (task 0014 part 3, docs/onair-evaluation.md).

    python3 -m analysis.onair_report RUN_DIR [RUN_DIR ...] --site-card docs/onair-site-card.csv
        [--calibration analysis/rx_calibration.json] [--out analysis/results/onair_<date>/] [--tx-lat LAT --tx-lon LON]
        [--burst 2048] [--base 7075] [--no-predict] [--freq 144.88e6]

Inputs are analysis output directories: sounder v0 (frames.csv + summary.json of analysis.analyze) and frame v1 (bursts.csv +
summary.json of analysis.rx_v1). A recording (.cf32 / .cu8 with .sigmf-meta) is analysed first into <out>/analysis/<stem>/ (v1 if
the metadata has sounder:frame_v1, else sounder v0). The site card (docs/onair-site-card.csv) links each run directory (column
run_dir) to a site; runs without a row are listed under "unknown site". Without a calibration file, or without TX power and distance
on the card, absolute power and path loss are omitted with a note.

Output: report.md, results.json, PNG plots. Calibration file schema (written by analysis/rx_calibration.py, task 0014 part 1):
{"offset_db": x, "uncertainty_db": u, "settings": {"AMP=0,LNA=16,VGA=20": {"offset_db": x, "uncertainty_db": u}}} with
P_dBm = power_db (dBFS of the frames) + offset_db. The setting of a run is looked up by rx_calibration.setting_key from the
recording's sounder:gain_elements (the .sigmf-meta found by the summary's recording name, or the card's recorder_gain written as
"LNA=16,VGA=20"); when no setting can be determined there is no absolute power (a file without per-setting entries applies its
single offset to every run). A determined but
uncalibrated setting gives no absolute power. "dbm_per_dbfs" / "dbm_at_0dbfs" are accepted as synonyms of "offset_db".

Optional GPS columns of frames.csv (utc_s, lat, lon, speed_mps, heading_deg, gps_fix, speed_bin, dist_tx_m, bearing_tx_deg) are used
when present (per-speed-bin table, speed statistics, distance); this module does not import analysis.gps.
Frame v1 run directories (bursts.csv has no GPS columns): v1_speed_table() maps t_s (seconds from the recording start) to the
GPS log of the recording (recordings/<stem>.gps.jsonl) and tabulates by speed bin (task 0059 item 4a); see its docstring.
"""
import argparse
import contextlib
import csv
import datetime as dt
import io
import json
import math
import os
import re
import sys
from pathlib import Path

import numpy as np

from sounder import common as C

from . import fading_stats as FS
from . import metrics

REPO = Path(__file__).resolve().parent.parent
ALPINE_US, STRESS_US = 5.7, 14.2
LAMBDA_C = 299792458.0
PAPR_SOUNDER = 5.41
_SIM = None


# ------------------------------------------------------------------ loading
def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return s


STRING_COLS = {"cw_bitmap", "callsign", "speed_bin", "mode_name", "rate", "status", "source"}


def read_csv_cols(path):
    """CSV -> {column: list} with numbers converted where possible."""
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh))
    cols = {k: [] for k in (rows[0] if rows else [])}
    for r in rows:
        for k in cols:
            cols[k].append(_num(r[k]) if r[k] != "" and k not in STRING_COLS else r[k])
    return cols


def _arr(cols, k):
    return np.array([v if isinstance(v, float) else np.nan for v in cols[k]], float)


_META = {}  # analysis output directory -> metadata of the recording it was made from


def analyse_recording(path, workdir):
    """Run analysis.analyze (sounder v0) or analysis.rx_v1 (frame v1) on a recording; returns the output directory."""
    path = Path(path)
    meta = path.with_suffix(".sigmf-meta")
    g = json.loads(meta.read_text())["global"] if meta.exists() else {}
    out = Path(workdir) / "analysis" / path.stem
    _META[str(out)] = {"global": g} if g else None
    with contextlib.redirect_stdout(io.StringIO()):
        if g.get("sounder:frame_v1"):
            from . import rx_v1
            rx_v1.main([str(path), "--out", str(out)])
        else:
            from . import analyze
            analyze.main([str(path), "--out", str(out), "--no-plots"])
    return out


def load_run(path, workdir):
    p = Path(path)
    if p.is_file():
        p = analyse_recording(p, workdir)
    run = {"dir": p, "name": p.name, "summary": {}, "kind": None, "meta": _META.get(str(p))}
    if (p / "summary.json").exists():
        run["summary"] = json.loads((p / "summary.json").read_text())
    if (p / "frames.csv").exists():
        run["kind"] = "sounder"
        run["frames"] = read_csv_cols(p / "frames.csv")
    elif (p / "bursts.csv").exists():
        run["kind"] = "v1"
        run["bursts"] = read_csv_cols(p / "bursts.csv")
        if (p / "field_check.json").exists():   # task 0026: impulse blanker figures of analysis.field_check (ADR 0022)
            fcj = json.loads((p / "field_check.json").read_text())
            run["blanker"], run["channel_filter"] = fcj.get("blanker"), fcj.get("channel_filter")   # task 0029: ADR 0023
            run["overload"] = fcj.get("overload")   # task 0030: ADC overload (absent in older results)
    else:
        raise SystemExit(f"{p}: neither frames.csv nor bursts.csv")
    return run


def load_card(path):
    if not path or not Path(path).exists():
        return []
    with open(path, newline="") as fh:
        return [r for r in csv.DictReader(fh) if any((v or "").strip() for v in r.values())]


def _same_dir(a, b):
    a, b = Path(a), Path(b)
    try:
        if a.resolve() == (b if b.is_absolute() else REPO / b).resolve() or a.resolve() == b.resolve():
            return True
    except OSError:
        pass
    return a.name == b.name and a.name != ""


def card_row(card, run_dir):
    for r in card:
        if (r.get("run_dir") or "").strip() and _same_dir(run_dir, r["run_dir"].strip().rstrip("/")):
            return r
    return None


def is_bench(row):
    if row is None:
        return False
    s = ((row.get("los_nlos") or "") + " " + (row.get("site_name") or "")).lower()
    return "bench" in s or "loopback" in s


def site_of(row):
    return (row.get("site_name") or "").strip() or "unknown site" if row else "unknown site"


# ------------------------------------------------------------------ helpers
def pct(v, p):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.percentile(v, p)) if len(v) else float("nan")


def fspl_db(d_m, f_hz):
    return 20 * math.log10(4 * math.pi * d_m * f_hz / LAMBDA_C)


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371000.0 * math.asin(math.sqrt(a))


def _float(s):
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s or "")
    return float(m.group()) if m else None


def run_gain_key(run, row=None):
    """Canonical gain key (rx_calibration.setting_key) of a run: from sounder:gain_elements of its recording metadata (run["meta"], or the
    .sigmf-meta named by the summary's recording, searched next to the run, in recordings/ and the working directory), else from the card's
    recorder_gain when written as "LNA=16,VGA=20". None if it cannot be determined."""
    from . import rx_calibration
    meta = run.get("meta")
    if meta is None:
        rec = (run.get("summary") or {}).get("recording")
        if rec:
            stem = Path(rec).stem
            d = Path(run["dir"]) if run.get("dir") else Path(".")
            for base in (d, d.parent, REPO / "recordings", Path.cwd()):
                f = base / f"{stem}.sigmf-meta"
                if f.exists():
                    try:
                        meta = json.loads(f.read_text())
                    except ValueError:
                        meta = None
                    break
    run["_meta"] = meta
    key = rx_calibration.key_from_meta(meta) if meta else None
    if key is None:
        g = ((row or {}).get("recorder_gain") or "").strip()
        if "=" in g:
            try:
                key = rx_calibration.setting_key(g)
            except (ValueError, KeyError):
                key = None
    return key


def calibration_offset(cal, gain_key):
    """(offset_db, uncertainty_db or None) from the calibration dict for a gain setting, or (None, None). gain_key: canonical key,
    "LNA=16,VGA=20" string, dict of gain elements or None. With no key there is no offset (setting unknown); with a key that is not
    in the file, or whose fit is not valid, there is none either (the setting was not calibrated). A file without per-setting entries
    gives its top-level offset for any key."""
    if not cal:
        return None, None
    from . import rx_calibration

    def off(d):
        for k in ("offset_db", "dbm_per_dbfs", "dbm_at_0dbfs"):
            if isinstance(d.get(k), (int, float)):
                return float(d[k])
        return None
    key = None
    if isinstance(gain_key, dict):
        key = rx_calibration.setting_key(gain_key)
    elif gain_key and gain_key.strip():
        try:
            key = rx_calibration.setting_key(gain_key.strip()) if "=" in gain_key else gain_key.strip()
        except (ValueError, KeyError):
            key = gain_key.strip()
    settings = cal.get("settings") or {}
    if not settings:  # single-offset file
        return off(cal), cal.get("uncertainty_db")
    if key is None:  # gain setting unknown: no absolute power (another receiver or setting would be off by tens of dB)
        return None, None
    d = settings.get(key)
    if not isinstance(d, dict):
        return None, None
    o = off(d)
    return o, d.get("uncertainty_db", cal.get("uncertainty_db")) if o is not None else None


def _sim_modules():
    """sim/trace_rc.py and sim/ratecontrol.py (they read their JSON tables relative to sim/, hence the chdir during import)."""
    global _SIM
    if _SIM is None:
        sim = str(REPO / "sim")
        if sim not in sys.path:
            sys.path.insert(0, sim)
        cwd = os.getcwd()
        os.chdir(sim)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                import ratecontrol
                import trace_rc
        finally:
            os.chdir(cwd)
        _SIM = (trace_rc, ratecontrol)
    return _SIM


def _in_sim(fn, *a, **k):
    cwd = os.getcwd()
    os.chdir(REPO / "sim")
    try:
        return fn(*a, **k)
    finally:
        os.chdir(cwd)


# ------------------------------------------------------------------ sounder run
def frame_gaps(cols):
    """Missing frames from the counter sequence (and the time grid when no counter): list of (first_counter, last_counter, n),
    number of bridged slots on the time grid, detected frames, frames with failed header CRC."""
    n = len(cols["t_s"])
    t = _arr(cols, "t_s")
    crc_bad = int(sum(1 for v in cols.get("crc_ok", []) if str(v) == "False"))
    gaps = []
    if "counter" in cols:
        c = _arr(cols, "counter")
        for a, b in zip(c[:-1], c[1:]):
            if b - a > 1:
                gaps.append((int(a) + 1, int(b) - 1, int(b - a - 1)))
    tf = float(np.median(np.diff(t))) if n > 2 else 0.0
    grid = int(round((t[-1] - t[0]) / tf)) + 1 if tf > 0 else n
    return {"gaps": gaps, "missing": int(sum(g[2] for g in gaps)), "bridged_slots": max(0, grid - n), "frames": n,
            "crc_failed": crc_bad, "frame_period_s": tf}


def speed_table(cols, power_rel_db, main, t):
    """Per speed bin: frames, median SNR, 1 % fade depth, RMS Doppler of the longest contiguous segment."""
    bins = [str(v) for v in cols["speed_bin"]]
    snr = _arr(cols, "snr_db")
    tf = float(np.median(np.diff(t))) if len(t) > 2 else 0.02
    out = []
    for b in sorted({x for x in bins if x not in ("", "nan")}):
        idx = np.array([i for i, x in enumerate(bins) if x == b])
        row = {"bin": b, "frames": int(len(idx)), "snr_median_db": float(np.median(snr[idx])),
               "fade_depth_1pct_db": float(-np.percentile(power_rel_db[idx], 1)) if len(idx) >= 20 else None, "doppler_rms_hz": None}
        if main is not None:
            seg = np.split(idx, np.flatnonzero(np.diff(t[idx]) > 1.5 * tf) + 1)
            seg = max(seg, key=len)
            if len(seg) >= 64:
                d = metrics.doppler(t[seg], main[seg])
                row["doppler_rms_hz"] = d["rms_doppler_hz"] if d else None
        out.append(row)
    return out


def sounder_stats(run, row, cal, args):
    cols, S = run["frames"], run["summary"]
    t = _arr(cols, "t_s")
    st = {"frames": len(t), "duration_s": float(t[-1] - t[0]) if len(t) > 1 else 0.0}
    snr, s15, s1 = _arr(cols, "snr_db"), _arr(cols, "sinr_eq15_db"), _arr(cols, "sinr_1tap_db")
    st["snr_db"] = {p: pct(snr, p) for p in (5, 50, 95)} | {"mean": float(np.nanmean(snr)), "std": float(np.nanstd(snr))}
    st["sinr_eq15_db"] = {p: pct(s15, p) for p in (5, 50, 95)}
    st["sinr_1tap_db"] = {p: pct(s1, p) for p in (5, 50, 95)}
    rd = _arr(cols, "rms_delay_s") * 1e6
    st["delay_frame_us"] = {p: pct(rd, p) for p in (50, 95)}
    st["delay_run_us"] = (S.get("run_delay") or {}).get("rms_delay_us", float("nan"))
    st["delay_run_raw_us"] = (S.get("average_profile") or {}).get("rms_delay_raw_us")
    st["kernel_us"] = S.get("kernel_rms_us")
    main = None
    if "main_tap_re" in cols and "main_tap_im" in cols:
        main = _arr(cols, "main_tap_re") + 1j * _arr(cols, "main_tap_im")
        if "start" in cols and "cfo_hz" in cols:  # phase-coherent across frames (metrics.coherent_main_tap)
            main = metrics.coherent_main_tap(_arr(cols, "start"), _arr(cols, "cfo_hz"), main, C.SYMBOL_RATE * C.SPS,
                                             C.frame_layout(C.FrameConfig()).length * C.SPS / 2)
    pw_lin = np.abs(main) ** 2 if main is not None else 10 ** (_arr(cols, "power_db") / 10)
    st["k_db"] = FS.k_factor_db(pw_lin)
    st["k_lin"] = FS.k_factor(pw_lin)
    st["k_capped"] = bool(st["k_db"] >= FS.K_MAX_DB - 1e-9)
    rel_db = 10 * np.log10(np.maximum(pw_lin, 1e-30) / np.median(pw_lin))
    st["fade_depth_db"] = FS.fade_depth_percentiles(pw_lin)
    # recomputed from the coherent tap: summaries written before the coherence fix carry a flat (invalid) spectrum
    dop = metrics.doppler(t, main) if main is not None else S.get("doppler")
    st["doppler_rms_hz"] = dop["rms_doppler_hz"] if dop else float("nan")
    # a white spectrum over +-frame_rate/2 has an RMS of frame_rate / sqrt(12) (14.4 Hz at 50 frames/s): the "spread" is then the
    # noise / phase-incoherence floor of the estimate (static channel, low SNR), not a physical Doppler spread
    st["doppler_floor"] = bool(dop and (st["doppler_rms_hz"] >= 0.8 * dop["frame_rate_hz"] / np.sqrt(12) or st["k_capped"]))
    st["fd_hz"] = FS.fd_from_rms_spread(st["doppler_rms_hz"]) if dop and not st["doppler_floor"] else float("nan")
    st["doppler"] = {"freq_hz": dop["freq_hz"], "psd_db": dop["psd_db"]} if dop else None
    st["frame_rate_hz"] = dop["frame_rate_hz"] if dop else None
    if main is not None and len(t) > 16:
        tg, hg = FS.upsample_complex(t, main)
        st["fading"] = FS.compare_with_rayleigh(tg, np.abs(hg) ** 2, 0.0 if st["doppler_floor"] else st["doppler_rms_hz"]) if dop else None
        st["fading_resampled"] = True
    else:
        st["fading"] = FS.compare_with_rayleigh(t, pw_lin, 0.0 if st["doppler_floor"] else st["doppler_rms_hz"]) if dop else None
        st["fading_resampled"] = False
    st["gaps"] = frame_gaps(cols)
    st["offsets"] = S.get("offsets", {})
    if "speed_bin" in cols:
        st["speed_bins"] = speed_table(cols, rel_db, main, t)
    if "speed_mps" in cols:
        v = _arr(cols, "speed_mps")
        if np.isfinite(v).any():
            st["speed"] = {"median_mps": pct(v, 50), "p95_mps": pct(v, 95), "max_mps": float(np.nanmax(v))}
    # absolute power, path loss
    st["absolute"] = None
    st["absolute_note"] = ""
    pdbfs = 10 * np.log10(np.mean(10 ** (_arr(cols, "power_db") / 10)))
    gkey = run_gain_key(run, row)
    off, unc = calibration_offset(cal, gkey if gkey else (row or {}).get("recorder_gain"))
    ptx = _float((row or {}).get("antenna_port_dbm"))
    dist = _float((row or {}).get("distance_to_tx_m"))
    if dist is None and "dist_tx_m" in cols:
        dist = pct(_arr(cols, "dist_tx_m"), 50)
        dist = None if not np.isfinite(dist) else dist
    if dist is None and row and args.tx_lat is not None and _float(row.get("latitude")) is not None:
        dist = haversine_m(_float(row["latitude"]), _float(row["longitude"]), args.tx_lat, args.tx_lon)
    meta_dev = ((run.get("_meta") or {}).get("global") or {}).get("sounder:device")
    if run.get("_meta") is not None and cal and cal.get("device") and meta_dev != cal.get("device"):
        off = None  # recorded with another receiver (e.g. the Lime RX of a loopback): the calibration does not apply
    if off is None:
        st["absolute_note"] = ("no receiver calibration for this run (file missing, another receiver, or the run's gain setting is not "
                               "calibrated)")
    elif ptx is None or dist is None or dist <= 0:
        st["absolute"] = {"p_rx_dbm": float(pdbfs + off), "path_loss_db": None, "fspl_db": None, "excess_db": None, "distance_m": dist,
                          "ptx_dbm": ptx, "uncertainty_db": unc}
        st["absolute_note"] = "path loss omitted: the site card lacks antenna_port_dbm or distance_to_tx_m"
    else:
        gtx = _float((row or {}).get("tx_gain")) or 0.0
        cable = _float((row or {}).get("rx_cable")) if "dB" in ((row or {}).get("rx_cable") or "") else 0.0
        prx = pdbfs + off
        pl = ptx + gtx - (cable or 0.0) - prx          # RX antenna gain taken as 0 dBi
        fsl = fspl_db(dist, args.freq)
        st["absolute"] = {"p_rx_dbm": float(prx), "path_loss_db": float(pl), "fspl_db": float(fsl), "excess_db": float(pl - fsl),
                          "distance_m": float(dist), "ptx_dbm": ptx, "gtx_dbi": gtx, "rx_cable_loss_db": cable or 0.0,
                          "uncertainty_db": unc}
    # trace-driven prediction
    st["prediction"] = None
    if args.predict and len(t) > 100:
        try:
            st["prediction"] = predict(run, args)
        except Exception as e:  # keep the report going; the reason goes into the report
            st["prediction_error"] = f"{type(e).__name__}: {e}"
    st["_series"] = {"t": t, "p": pw_lin, "main": main}
    return st


def predict(run, args):
    """sim/trace_rc.py on the run: mode availability and predicted goodput (base / OLLA / genie), plus the trace for PER predictions."""
    trace_rc, rc = _sim_modules()
    rc.set_base(args.base)
    t, snr, sinr, h = trace_rc.load_trace(run["dir"])
    tg, g, mean_snr = trace_rc.gain_series(t, snr, h)
    T = min(args.pred_duration, tg[-1] - tg[0])
    if T < 3.0:
        return None
    snr_avg_ref = mean_snr - 10 * np.log10(34000 / 28300)
    snr_peak = snr_avg_ref + PAPR_SOUNDER
    av = trace_rc.availability(sinr, pep_limited=True)
    out = {"mean_esn0_db": float(mean_snr), "snr34_avg_db": float(snr_avg_ref), "snr_peak_db": float(snr_peak), "duration_s": float(T),
           "availability": {f"{m['name']}@{rs}": av[(m["name"], rs)] for m in rc.LAD for rs in (28300, 14150, 7075)},
           "goodput": {}, "_g": g, "_snr_peak": float(snr_peak)}
    for B in args.burst:
        row = {}
        for strat in ("base", "olla", "genie"):
            r = _in_sim(rc.run, float(snr_peak), 0.0, B, strat, float(T - 1.0), seed=3, g=g)
            row[strat] = {"kbps": float(r["goodput_kbps"]), "cw_per": float(r["cw_per"])}
        out["goodput"][str(B)] = row
    return out


# ------------------------------------------------------------------ frame v1 run
def _norm_mode(s):
    return re.sub(r"[-\s]", "", str(s)).upper()


RATE_RS = {"28.3k": 28300.0, "14.15k": 14150.0, "7.08k": 7080.0}


REAL_JSON = REPO / "sim" / "real_thresholds.json"
THRESHOLD_SET = {False: "abstraction", True: "real (task 0029)"}
_SHIFT = {}


def real_threshold_db(mode_name, rate_label):
    """Measured SNR34 (dB) at 10 % PER of the full receiver (sim/real_thresholds.json, task 0029) for the mode and rate."""
    for r in json.loads(REAL_JSON.read_text())["thresholds"]:
        if _norm_mode(r["mode"]) == _norm_mode(mode_name) and r["rate"] == rate_label:
            if not isinstance(r["real_db"], (int, float)):
                raise ValueError(f"no real threshold for {mode_name} {rate_label}: {r['real_db']}")
            return float(r["real_db"])
    raise KeyError((mode_name, rate_label))


def real_shift_db(mode_name, rate_label):
    """real - abstraction (dB) for the mode and rate: the measured 10 % point minus the exact 10 % crossing of the flat abstraction
    PER curve (254 byte, bisection inside the 0.25 dB grid step of impulse_sim.threshold_db), peak-referenced SNR as predicted_per."""
    key = (_norm_mode(mode_name), rate_label)
    if key not in _SHIFT:
        _, rc = _sim_modules()
        mod = next(m["mod"] for m in rc.LAD if _norm_mode(m["name"]) == key[0])
        off = -10 * np.log10(34e3 / 28300) + rc.PAPR[mod]           # SNR34 -> peak-referenced SNR at 28.3 k
        grid = np.arange(-6.0, 30.0, 0.25)
        per = lambda s: predicted_per(mode_name, rate_label, 254, None, s + off, 7075.0)  # noqa: E731
        i = int(np.argmax(np.array([per(s) for s in grid]) <= 0.1))
        lo, hi = float(grid[max(i - 1, 0)]), float(grid[i])
        for _ in range(24):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if per(mid) <= 0.1 else (mid, hi)
        _SHIFT[key] = real_threshold_db(mode_name, rate_label) - (lo + hi) / 2
    return _SHIFT[key]


def predicted_per(mode_name, rate_label, length, trace, snr_est_peak_flat, base, real=False):
    """Predicted burst payload PER (codewords of <= 500 byte, all must pass) from sim/ratecontrol: along the sounder trace of
    the site (windows of the burst length every 50 ms) or, without a trace, flat at snr_est_peak_flat (dB, peak-referenced).
    real=True (task 0032): the PER curve of the abstraction is shifted along the SNR axis by real_shift_db(mode, rate), so that its
    10 % point (flat channel) sits at the measured threshold of the full receiver (sim/real_thresholds.json); the shape is kept,
    the SNR (flat value or the trace's) is reduced by the shift before the abstraction is evaluated. Default: the abstraction."""
    _, rc = _sim_modules()
    opt = next(((m, RATE_RS[rate_label]) for m in rc.LAD if _norm_mode(m["name"]) == _norm_mode(mode_name)), None)
    if opt is None or rate_label not in RATE_RS or not length:
        return None
    B = int(length)
    plan = rc.burst_plan(opt, B)
    dur = sum(d for _, _, d in plan)
    shift = real_shift_db(mode_name, rate_label) if real else 0.0

    def one(snr_peak, g, t0):
        t, ok = t0, 1.0
        for sz, K, d in plan:
            gw = rc.window(g, t, d) if g is not None else np.ones(1)
            ok *= 1.0 - rc.per_cw(opt, K, snr_peak, gw)
            t += d
        return 1.0 - ok
    if trace is not None:
        g, sp = trace["_g"], trace["_snr_peak"] - shift
        t0s = np.arange(0.0, max(0.05, len(g) / 1000.0 - dur - 0.1), 0.05)
        return float(np.mean([one(sp, g, t0) for t0 in t0s]))
    return float(one(snr_est_peak_flat - shift, None, 0.0))


def v1_stats(run, sound_trace, args):
    cols, S = run["bursts"], run["summary"]
    n = len(cols["t_s"])
    st = {"bursts": n, "summary": {k: S.get(k) for k in ("bursts_found", "header_ok", "header_decode_rate", "payload_bursts", "payload_ok",
                                                         "per", "codewords", "codewords_ok", "median_sinr_hdr_db", "median_sinr_pay_db",
                                                         "median_cfo_hz", "bit_errors", "seq_first", "seq_last",
                                                         "seq_missing_in_range")}}
    hdr = [str(v) == "True" for v in cols["hdr_ok"]]
    pay = [str(v) for v in cols["pay_ok"]]
    modes = {}
    for i in range(n):
        if not hdr[i] or pay[i] not in ("True", "False") or not cols["mode_name"][i]:
            continue
        key = (str(cols["mode_name"][i]), str(cols["rate"][i]))
        m = modes.setdefault(key, {"n": 0, "fail": 0, "sinr": [], "length": [], "cw_n": 0, "cw_fail": 0, "cw_idx": {}})
        m["n"] += 1
        m["fail"] += pay[i] == "False"
        for k, dst in (("sinr_pay_db", "sinr"), ("length", "length")):
            if isinstance(cols[k][i], float) and np.isfinite(cols[k][i]):
                m[dst].append(cols[k][i])
        bm = cols["cw_bitmap"][i]
        bits = re.sub(r"[^01]", "", str(bm)) if isinstance(bm, str) else ""
        for j, ch in enumerate(bits):
            m["cw_n"] += 1
            m["cw_fail"] += ch == "0"
            c = m["cw_idx"].setdefault(j, [0, 0])
            c[0] += 1
            c[1] += ch == "0"
    rows = []
    for (name, rate), m in sorted(modes.items()):
        med_sinr = float(np.median(m["sinr"])) if m["sinr"] else None
        length = float(np.median(m["length"])) if m["length"] else None
        pred = basis = None
        if rate in RATE_RS and length:
            try:
                if sound_trace is not None:
                    pred, basis = predicted_per(name, rate, length, sound_trace, None, args.base, real=args.real_thresholds), "sounder trace of the site"
                elif med_sinr is not None:
                    _, rc = _sim_modules()
                    mod = next((mm["mod"] for mm in rc.LAD if _norm_mode(mm["name"]) == _norm_mode(name)), None)
                    if mod:
                        sp = med_sinr + rc.PAPR[mod] - 10 * np.log10(34e3 / RATE_RS[rate])
                        pred, basis = predicted_per(name, rate, length, None, float(sp), args.base, real=args.real_thresholds), "flat channel at the measured SINR"
            except Exception as e:  # noqa: BLE001
                basis = f"prediction failed: {e}"
        per = m["fail"] / m["n"]
        ok = None if pred is None else bool(abs(per - pred) <= max(0.2 * pred, 0.02))
        rows.append({"mode": name, "rate": rate, "bursts": m["n"], "per": per, "sinr_median_db": med_sinr, "length_median": length,
                     "predicted_per": pred, "basis": basis, "within_20pct": ok,
                     "cw_per": m["cw_fail"] / m["cw_n"] if m["cw_n"] else None,
                     "cw_index_per": {j: v[1] / v[0] for j, v in sorted(m["cw_idx"].items())}})
    st["modes"] = rows
    t = _arr(cols, "t_s")
    seqs = sorted({int(s) for s, h in zip(cols["seq"], hdr) if h and isinstance(s, float)})
    st["missing_seq"] = []
    if seqs and seqs[-1] - seqs[0] < 1 << 15:
        have = set(seqs)
        miss = [s for s in range(seqs[0], seqs[-1] + 1) if s not in have]
        # compact ranges
        for s in miss:
            if st["missing_seq"] and st["missing_seq"][-1][1] == s - 1:
                st["missing_seq"][-1][1] = s
            else:
                st["missing_seq"].append([s, s])
    st["duration_s"] = float(t[-1] - t[0]) if n > 1 else 0.0
    return st



# ------------------------------------------------------------------ frame v1: per-speed / per-segment table (task 0059 item 4a)
SPEED_BINS = (("0-5 km/h", 0.0, 5.0), ("5-30 km/h", 5.0, 30.0), ("30-60 km/h", 30.0, 60.0), ("60-90 km/h", 60.0, 90.0),
              (">90 km/h", 90.0, 1e9))
SEG_WINDOW_S = 10.0                  # route segment: median GPS speed within +-10 s of the burst
SEG_HIGHWAY_KMH, SEG_TOWN_KMH = 80.0, 50.0
SEGMENTS = ("highway", "town", "country road")
MIN_BEST_BURSTS, MAX_BEST_PER = 5, 0.1


def segment_of(t_rel, t_log, v_kmh):
    """Route class of time t_rel from the GPS speed: median within +-SEG_WINDOW_S >= 80 km/h highway, < 50 km/h town (stops,
    traffic), else country road. Weakness: speed only, no map: a fast country road (limit 100) counts as highway, a slow
    vehicle on the highway as town, and the class changes up to 10 s before / after the real transition."""
    m = np.abs(t_log - t_rel) <= SEG_WINDOW_S
    if not m.any():
        return None
    v = float(np.median(v_kmh[m]))
    return "highway" if v >= SEG_HIGHWAY_KMH else "town" if v < SEG_TOWN_KMH else "country road"


def _gps_of_run(run_dir, recordings=None):
    """(recording path, GPS log dict, recording start POSIX s) of a v1 result directory; (None, None, None) without a log."""
    from . import field_check as FC, gps
    fcj = json.loads((Path(run_dir) / "field_check.json").read_text())
    rec = Path(recordings or REPO / "recordings") / fcj["recording"]
    meta = FC.meta_global(rec)
    g, cap = meta["global"], (meta.get("captures") or [{}])[0]
    f = FC.gps_file_of(rec, g)
    t0, _ = FC.run_interval(g, cap)
    if f is None or t0 is None:
        return rec, None, None
    return rec, gps.load_log(f), t0


def _burst_airtime_s(mode_name, rate, length):
    from modem import fec
    from sounder import frame_v1 as F
    from . import rx_v1
    h = type("H", (), {"mode": fec.mode(mode_name)["id"], "rate": F.RATE_LABELS.index(rate), "length": int(length), "has_payload": True})()
    return rx_v1.burst_samples(h) / F.FS, F.user_length(int(length)) * 8


def _bin_row(label, idx, cols, hdr, pay, clip, sinr, speed_kmh, dist_km):
    """Row of one bin / segment. Header % over all bursts; PER, SINR and goodput over non-overloaded bursts with a header
    (as analysis.field_check.mode_table / best_mode). Goodput = user bits x (1 - PER) / burst airtime, gaps between bursts excluded."""
    from . import field_check as FC, overload as OV
    modes = {}
    n_ov = 0
    for i in idx:
        if hdr[i] and OV.is_overloaded(clip[i]):
            n_ov += 1
            continue
        if not hdr[i] or pay[i] not in ("True", "False") or not cols["mode_name"][i]:
            continue
        modes.setdefault((str(cols["mode_name"][i]), str(cols["rate"][i])), []).append(i)
    table = []
    for (name, rate), ii in modes.items():
        ok = sum(pay[i] == "True" for i in ii)
        per = 1 - ok / len(ii)
        sv = [sinr[i] for i in ii if np.isfinite(sinr[i])]
        air, bits = _burst_airtime_s(name, rate, cols["length"][ii[0]])
        table.append({"mode": name, "rate": rate, "bursts": len(ii), "payload_ok": ok, "per": per,
                      "sinr_db": float(np.median(sv)) if sv else None, "goodput_kbps": bits / air * (1 - per) / 1000})
    table.sort(key=lambda r: (r["rate"] != "28.3k", r["rate"] != "14.15k", r["mode"]))
    allsinr = [sinr[i] for i in idx if hdr[i] and np.isfinite(sinr[i])]
    best = FC.best_mode([r for r in table if r["bursts"] >= MIN_BEST_BURSTS and r["per"] <= MAX_BEST_PER] or [])
    return {"bin": label, "bursts": len(idx), "header_ok": int(sum(hdr[i] for i in idx)),
            "header_pct": 100.0 * sum(hdr[i] for i in idx) / len(idx) if len(idx) else None, "overloaded_excluded": n_ov,
            "sinr_median_db": float(np.median(allsinr)) if allsinr else None,
            "speed_median_kmh": float(np.median(speed_kmh[idx])) if len(idx) else None,
            "dist_tx_km_median": float(np.median(dist_km[idx])) if dist_km is not None and len(idx) else None,
            "modes": table, "best": None if best is None else {k: best[k] for k in ("mode", "rate", "per", "goodput_kbps")}}


def v1_speed_table(run_dir, recordings=None, segments=False, bins=SPEED_BINS):
    """Per-speed-bin (and, with segments=True, per route segment) table of a frame v1 result directory (bursts.csv +
    field_check.json). Burst time t_s (s from the recording start) + core:datetime of the recording = GPS time; speed (and
    distance to the TX from the untracked station file, if present) interpolated from the GPS log (analysis.gps.at_times; no
    position leaves this function). Columns per bin: bursts, header %, per mode (only modes with bursts) PER and median SINR
    (sinr_pay_db, else sinr_hdr_train_db), goodput in kbit/s as analysis.field_check.mode_table (user bits x (1 - PER) over the
    airtime of the burst, gaps excluded); bursts with ADC overload (clip_frac > 1 %) are excluded from PER / goodput as in
    field_check. Returns {"note": ...} without a GPS log."""
    from . import gps
    cols = read_csv_cols(Path(run_dir) / "bursts.csv")
    rec, log, t0 = _gps_of_run(run_dir, recordings)
    if log is None or not len(log["t_utc"]):
        return {"note": f"no GPS log for {Path(run_dir).name}"}
    n = len(cols["t_s"])
    at = gps.at_times(log, t0 + _arr(cols, "t_s"))
    v = at["speed_mps"] * 3.6
    dist = None
    try:
        st, _ = gps.load_station()
        if st:
            dist = gps.distance_bearing(at["lat"], at["lon"], st["tx_lat"], st["tx_lon"])[0] / 1000.0
    except Exception:  # noqa: BLE001  no station file: no distance
        dist = None
    hdr = [str(x) == "True" for x in cols["hdr_ok"]]
    pay = [str(x) for x in cols["pay_ok"]]
    clip = [x if isinstance(x, float) else None for x in cols["clip_frac"]] if "clip_frac" in cols else [None] * n
    sinr = np.array([next((x for x in (cols["sinr_pay_db"][i], cols["sinr_hdr_train_db"][i]) if isinstance(x, float) and np.isfinite(x)),
                          np.nan) for i in range(n)])
    out = {"run": Path(run_dir).name, "bursts": n, "bursts_without_gps_speed": int(np.isnan(v).sum()), "bins": [], "goodput_note":
           "user bits x (1 - PER) / burst airtime (gaps excluded), non-overloaded bursts, as analysis.field_check.mode_table"}
    for label, lo, hi in bins:
        idx = np.flatnonzero((v >= lo) & (v < hi))
        if len(idx):
            out["bins"].append(_bin_row(label, idx, cols, hdr, pay, clip, sinr, v, dist))
    if segments:
        tl, vl = log["t_utc"] - t0, log["speed_mps"] * 3.6
        seg = np.array([segment_of(t, tl, vl) or "" for t in _arr(cols, "t_s")])
        out["segment_rule"] = (f"median GPS speed within +-{SEG_WINDOW_S:.0f} s of the burst: >= {SEG_HIGHWAY_KMH:.0f} km/h highway, "
                               f"< {SEG_TOWN_KMH:.0f} km/h town, else country road (speed only, no map)")
        out["segments"] = [_bin_row(s_, np.flatnonzero(seg == s_), cols, hdr, pay, clip, sinr, v, dist) for s_ in SEGMENTS if (seg == s_).any()]
    return out


def speed_table_md(res, per_mode=True):
    """Markdown of v1_speed_table results (a list): summary row per bin / segment, then PER % per mode (rows) against the bins
    (columns, "-" below 5 bursts; the full per-mode rows with SINR and goodput are in the json)."""
    L = []
    for r in res:
        L.append(f"## {r['run']}\n")
        if "note" in r:
            L.append(r["note"] + "\n")
            continue
        for key, title in (("bins", "speed bin"), ("segments", "route segment")):
            rows = r.get(key)
            if not rows:
                continue
            L.append(f"By {title}" + (f" ({r['segment_rule']})" if key == "segments" else "") + ":\n")
            L.append(f"| {title} | bursts | header % | median SINR dB | median km/h | dist TX km | overload excl. | pooled PER % (all modes) | best mode, goodput |")
            L.append("|---|---|---|---|---|---|---|---|---|")
            for b in rows:
                n = sum(m["bursts"] for m in b["modes"])
                per = 100 * sum(m["bursts"] * m["per"] for m in b["modes"]) / n if n else None
                bs = b["best"]
                L.append(f"| {b['bin']} | {b['bursts']} | {b['header_pct']:.0f} | {f(b['sinr_median_db'])} | {f(b['speed_median_kmh'], 0)} | "
                         f"{f(b['dist_tx_km_median'])} | {b['overloaded_excluded']} | {f(per, 0)} | "
                         f"{'-' if not bs else bs['mode'] + ' @' + bs['rate'] + ', ' + format(bs['goodput_kbps'], '.1f') + ' kbit/s'} |")
            L.append("")
            if per_mode:
                names = sorted({(m["rate"], m["mode"]) for b in rows for m in b["modes"]},
                               key=lambda x: (["28.3k", "14.15k", "7.08k"].index(x[0]), x[1]))
                L.append("PER % per mode (n >= 5), kbit/s in brackets:\n")
                L.append("| mode | " + " | ".join(b["bin"] for b in rows) + " |")
                L.append("|---|" + "---|" * len(rows))
                for rate, name in names:
                    cells = []
                    for b in rows:
                        m = next((m for m in b["modes"] if (m["rate"], m["mode"]) == (rate, name) and m["bursts"] >= 5), None)
                        cells.append("-" if m is None else f"{100 * m['per']:.0f} ({m['goodput_kbps']:.1f})")
                    L.append(f"| {name} @{rate} | " + " | ".join(cells) + " |")
                L.append("")
        L.append(r["goodput_note"] + ". Best = highest goodput among modes with >= 5 bursts and PER <= 10 %.\n")
    return "\n".join(L)


# ------------------------------------------------------------------ campaign
def campaign(sound):
    """Distributions over runs of the run-level delay spread, RMS Doppler spread and 1 % fade depth, and the proposed ADR 0005 update."""
    onair = [r for r in sound if not r["bench"]]
    note = ""
    use = onair
    if not onair:
        use = sound
        if sound:
            note = "WARNING: no on-air sounder runs; the distributions below use bench runs and only demonstrate the method."
    if not use:
        return None
    vals = {"delay_us": [r["st"]["delay_run_us"] for r in use], "doppler_hz": [r["st"]["doppler_rms_hz"] for r in use if not r["st"]["doppler_floor"]],
            "fade_depth_db": [r["st"]["fade_depth_db"][1] for r in use]}
    out = {"runs": len(use), "note": note, "quantities": {}}
    pooled = np.concatenate([_arr(r["frames"], "rms_delay_s") * 1e6 for r in use])
    out["frame_delay_pooled_us"] = {"median": pct(pooled, 50), "p95": pct(pooled, 95)}
    for k, v in vals.items():
        v = [x for x in v if x is not None and np.isfinite(x)]
        med, p95 = pct(v, 50), pct(v, 95)
        out["quantities"][k] = {"n": len(v), "median": med, "p95": p95, "target_lo": 1.5 * p95, "target_hi": 2.0 * p95}
    d = out["quantities"]["delay_us"]
    if not np.isfinite(d["p95"]):
        out["delay_verdict"] = "no delay spread values"
    elif d["p95"] > STRESS_US:
        out["delay_verdict"] = "above STRESS (14.2 us): re-check the equalizer span and the ladder"
    elif d["p95"] <= ALPINE_US:
        out["delay_verdict"] = "at or below ALPINE (5.7 us): the equalizer can stay short"
    else:
        out["delay_verdict"] = "between ALPINE (5.7 us) and STRESS (14.2 us): ALPINE and STRESS stay as test cases"
    out["delay_target_vs_scenarios"] = {"alpine_us": ALPINE_US, "stress_us": STRESS_US,
                                        "target_hi_above_stress": bool(d["target_hi"] > STRESS_US)}
    dq = out["quantities"]["doppler_hz"]
    out["speed_kmh_at_p95_fd"] = float(np.sqrt(2) * dq["p95"] * (LAMBDA_C / 144.88e6) * 3.6) if np.isfinite(dq["p95"]) else None
    return out


# ------------------------------------------------------------------ plots
def plots(sound, camp, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import SERIES, style
    files = {}
    for r in sound:
        st = r["st"]
        s = st["_series"]
        p = s["p"]
        fig, ax = plt.subplots(1, 2, figsize=(9, 3.4))
        rel = np.sort(10 * np.log10(np.maximum(p, 1e-30) / p.mean()))
        ax[0].semilogy(rel, np.arange(1, len(rel) + 1) / len(rel), color=SERIES[0], lw=2, label="measured")
        x = np.linspace(-35, 5, 200)
        ax[0].semilogy(x, FS.rayleigh_cdf(x), color=SERIES[1], lw=1.5, ls="--", label="Rayleigh")
        ax[0].set_xlim(-35, 8)
        ax[0].set_ylim(1e-3, 1)
        ax[0].legend(frameon=False)
        style(ax[0], "Channel power CDF", "Power rel. to mean (dB)", "P(power < x)")
        f = st["fading"]
        if f and f["rows"]:
            th = [q["threshold_db"] for q in f["rows"]]
            ax[1].semilogy(th, [max(q["lcr_emp"], 1e-3) for q in f["rows"]], "o-", color=SERIES[0], label="measured")
            if f["rows"][0]["lcr_theory"]:
                ax[1].semilogy(th, [q["lcr_theory"] for q in f["rows"]], "s--", color=SERIES[1],
                               label=f"Rayleigh, fd {f['fd_hz']:.1f} Hz")
            ax[1].legend(frameon=False)
        style(ax[1], "Level crossing rate", "Threshold rel. to mean (dB)", "Crossings / s")
        fig.tight_layout()
        fn = f"{r['name']}_fading.png"
        fig.savefig(out / fn, dpi=75)
        plt.close(fig)
        r["plot"] = fn
    if camp:
        use = [r for r in sound if not r["bench"]] or sound
        fig, ax = plt.subplots(1, 3, figsize=(10, 3.2))
        lab = [str(i + 1) for i in range(len(use))]
        for a, key, ttl, yl in ((ax[0], lambda r: r["st"]["delay_run_us"], "Run-level RMS delay spread", "us"),
                                (ax[1], lambda r: r["st"]["doppler_rms_hz"], "RMS Doppler spread", "Hz"),
                                (ax[2], lambda r: r["st"]["fade_depth_db"][1], "1 % fade depth below median", "dB")):
            a.bar(lab, [key(r) for r in use], color=SERIES[0])
            style(a, ttl, "Run (see table)", yl)
        ax[0].axhline(ALPINE_US, color=SERIES[1], ls="--", lw=1)
        ax[0].axhline(STRESS_US, color=SERIES[2 % len(SERIES)], ls="--", lw=1)
        fig.tight_layout()
        fig.savefig(out / "campaign.png", dpi=75)
        plt.close(fig)
        files["campaign"] = "campaign.png"
    return files


# ------------------------------------------------------------------ markdown
def f(x, nd=1, unit=""):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "n/a"
    return f"{x:.{nd}f}{unit}"


def render(sound, v1, camp, args, notes, plotfiles, card):
    L = []
    w = L.append
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    w(f"# On-air campaign report\n\nGenerated {now} by `analysis.onair_report` (task 0014 part 3). Structure follows `docs/onair-evaluation.md`. "
      f"{len(sound)} sounder run(s), {len(v1)} frame v1 run(s); site card rows: {len(card)}.\n")
    w(f"PER prediction thresholds: {THRESHOLD_SET[bool(getattr(args, 'real_thresholds', False))]}.\n")
    if notes:
        w("Notes:\n" + "\n".join(f"- {n}" for n in notes) + "\n")
    w("## 1. Runs and sites\n")
    w("| # | Site | Run | Kind | Run directory | Type |\n|---|---|---|---|---|---|")
    for i, r in enumerate(sound + v1, 1):
        w(f"| {i} | {r['site']} | {r['row'].get('run_id', '') if r['row'] else ''} | {r['kind']} | `{r['name']}` | "
          f"{'bench (no on-air)' if r['bench'] else ('on-air' if r['row'] else 'unknown')} |")
    w("")
    if sound:
        w("## 2. Sounder v0 runs, per site\n")
        w("| # | Site | Frames | SNR p5 / 50 / 95 (dB) | SINR eq15 med | SINR 1-tap med | Delay run (us) | Delay frame p50 / p95 (us) | K (dB) | "
          "Fade 1 % / 5 % (dB) | Doppler RMS (Hz) | fd (Hz) |\n|---|---|---|---|---|---|---|---|---|---|---|---|")
        for i, r in enumerate(sound, 1):
            s = r["st"]
            k = (">" if s["k_capped"] else "") + f(s["k_db"], 1) if s["k_lin"] > 0 else "< -30 (Rayleigh)"
            w(f"| {i} | {r['site']} | {s['frames']} | {f(s['snr_db'][5])} / {f(s['snr_db'][50])} / {f(s['snr_db'][95])} | "
              f"{f(s['sinr_eq15_db'][50])} | {f(s['sinr_1tap_db'][50])} | {f(s['delay_run_us'], 2)} | "
              f"{f(s['delay_frame_us'][50], 2)} / {f(s['delay_frame_us'][95], 2)} | {k} | "
              f"{f(s['fade_depth_db'][1])} / {f(s['fade_depth_db'][5])} | {f(s['doppler_rms_hz'], 2)}{'*' if s['doppler_floor'] else ''} | {f(s['fd_hz'], 2)} |")
        w("\n\\* Doppler spread not physical: a static channel (K at the cap) or a white spectrum near frame rate / sqrt(12) = 14.4 Hz at 50 frames/s (too low SNR), "
          "no physical Doppler value; fd and the Rayleigh theory are then not given and the run is left out of the Doppler distribution.\n\nSNR = Es/N0 of the 28.3 ksym/s QPSK sounder; SINR from `analysis.analyze` (15-tap T/2 equalizer and single tap). Delay run = frequency-"
          "correlation fit of the run (resolves compact profiles below the 29 us resolution of 34 kHz), per frame values are coarse. "
          "K = Rician K-factor of the main tap, moment method (`analysis/fading_stats.py`); `>` marks the cap at "
          f"{FS.K_MAX_DB:.0f} dB (static channel). Fade depth = depth below the median power exceeded 1 % / 5 % of the time. fd = sqrt(2) x RMS "
          "Doppler spread (Jakes).\n")
        w("### Fading: level crossing rate and average fade duration against Rayleigh theory\n")
        w("Thresholds relative to the mean (RMS) power, which is the convention of the Rayleigh formulas (`analysis.metrics.fading` uses "
          "the median; the Rayleigh median is 1.6 dB below the mean). Empirical values from the main-tap power, band-limited interpolated to "
          "1 kHz when the complex tap is available. Theory at fd = sqrt(2) x measured RMS Doppler spread.\n")
        w("| # | Threshold (dB) | Time below meas. / Rayleigh | LCR meas. / theory (1/s) | AFD meas. / theory (ms) |\n|---|---|---|---|---|")
        for i, r in enumerate(sound, 1):
            fd = r["st"]["fading"]
            if not fd:
                continue
            for q in fd["rows"]:
                w(f"| {i} | {q['threshold_db']:.0f} | {100 * q['fraction_below']:.2f} % / {100 * q['fraction_theory']:.2f} % | "
                  f"{f(q['lcr_emp'], 3)} / {f(q['lcr_theory'], 3)} | "
                  f"{f(q['afd_emp_s'] * 1e3 if q['afd_emp_s'] else None, 1)} / {f(q['afd_theory_s'] * 1e3 if q['afd_theory_s'] else None, 1)} |")
        w("\nTheory is meaningful for a Rayleigh-like channel (K close to 0) with a Doppler spectrum of Jakes shape; a static or strongly Rician "
          "channel has fewer crossings than the Rayleigh formula. Frame rate about 50 per second: Doppler above about 25 Hz is not resolved. "
          "The per-frame estimate averages over 20 ms, so above fd x T_frame of about 0.15 (fd above about 8 Hz) fades deeper than about -15 dB come out "
          "shallow and the LCR at -20 / -30 dB is several times below theory (task 0014 part 2: emulator at 13.4 Hz).\n")
        w("### Doppler, offsets\n")
        w("| # | Doppler RMS (Hz) | Frame rate (Hz) | CFO mean / std (Hz) | CFO drift (Hz/s) | SFO (ppm) |\n|---|---|---|---|---|---|")
        for i, r in enumerate(sound, 1):
            s, o = r["st"], r["st"]["offsets"]
            w(f"| {i} | {f(s['doppler_rms_hz'], 2)} | {f(s['frame_rate_hz'], 1)} | {f(o.get('cfo_hz_mean'), 2)} / {f(o.get('cfo_hz_std'), 2)} | "
              f"{f(o.get('cfo_drift_hz_per_s'), 3)} | {f(o.get('sfo_ppm'), 2)} |")
        w("")
        sp = [(i, r) for i, r in enumerate(sound, 1) if "speed_bins" in r["st"] or "speed" in r["st"]]
        if sp:
            w("### Speed (GPS columns present)\n")
            for i, r in sp:
                s = r["st"]
                if "speed" in s:
                    w(f"Run {i}: speed median {s['speed']['median_mps'] * 3.6:.1f} km/h, p95 {s['speed']['p95_mps'] * 3.6:.1f} km/h, "
                      f"max {s['speed']['max_mps'] * 3.6:.1f} km/h.\n")
                if "speed_bins" in s:
                    w("| Bin | Frames | SNR median (dB) | 1 % fade depth (dB) | Doppler RMS (Hz) |\n|---|---|---|---|---|")
                    for b in s["speed_bins"]:
                        w(f"| {b['bin']} | {b['frames']} | {f(b['snr_median_db'])} | {f(b['fade_depth_1pct_db'])} | {f(b['doppler_rms_hz'], 2)} |")
                    w("")
        w("### Absolute received power and path loss\n")
        ab = [(i, r) for i, r in enumerate(sound, 1) if r["st"]["absolute"]]
        if ab:
            w("| # | Site | Distance (m) | P_tx antenna port (dBm) | P_rx (dBm) | Path loss (dB) | Free space (dB) | Excess loss (dB) | Calibration uncertainty (dB) |\n"
              "|---|---|---|---|---|---|---|---|---|")
            for i, r in ab:
                a = r["st"]["absolute"]
                w(f"| {i} | {r['site']} | {f(a['distance_m'], 0)} | {f(a['ptx_dbm'])} | {f(a['p_rx_dbm'])} | {f(a['path_loss_db'])} | "
                  f"{f(a['fspl_db'])} | {f(a['excess_db'])} | {f(a['uncertainty_db'])} |")
            w("\nPath loss = P_tx + G_tx - RX cable loss - P_rx (RX antenna gain taken as 0 dBi); excess loss = path loss - free space "
              "(obstruction loss of the site).\n")
        for i, r in enumerate(sound, 1):
            if not r["st"]["absolute"]:
                w(f"- Run {i}: absolute power omitted: {r['st']['absolute_note']}.")
            elif r["st"]["absolute_note"]:
                w(f"- Run {i}: {r['st']['absolute_note']}.")
        w("")
        w("### Trace-driven prediction (`sim/trace_rc.py` functions, `sim/ratecontrol.py` model)\n")
        pr = [(i, r) for i, r in enumerate(sound, 1) if r["st"]["prediction"]]
        if pr:
            w("| # | Mean Es/N0 (dB) | SNR 34 kHz avg (dB) | Trace (s) | Burst (B) | Base (kbps) | OLLA (kbps) | Genie (kbps) | OLLA cw PER |\n"
              "|---|---|---|---|---|---|---|---|---|")
            for i, r in pr:
                p = r["st"]["prediction"]
                for B, g in p["goodput"].items():
                    w(f"| {i} | {p['mean_esn0_db']:.1f} | {p['snr34_avg_db']:.1f} | {p['duration_s']:.0f} | {B} | {g['base']['kbps']:.1f} | "
                      f"{g['olla']['kbps']:.1f} | {g['genie']['kbps']:.1f} | {g['olla']['cw_per']:.2f} |")
            w("\nShare of frames in which a mode meets Es/N0 >= PER10 threshold + 1 dB (PEP-limited), per symbol rate (28.3 / 14.15 / 7.08 k):\n")
            w("| Mode | " + " | ".join(f"Run {i}" for i, _ in pr) + " |\n|---|" + "---|" * len(pr))
            names = list(next(iter(pr))[1]["st"]["prediction"]["availability"])
            for nm in sorted({k.split("@")[0] for k in names}, key=lambda s: names.index(s + "@28300")):
                w(f"| {nm} | " + " | ".join(" / ".join(f"{100 * r['st']['prediction']['availability'][f'{nm}@{rs}']:.0f}" for rs in (28300, 14150, 7075))
                                              + " %" for _, r in pr) + " |")
            w("\nLimits: frame rate about 50 per second (Doppler above about 25 Hz not resolved); missing frames are bridged by interpolation "
              "(deep fades under-represented, see section 5); noise assumed constant; an unloaded bench trace with very high SNR only "
              "shows the ceiling of the ladder.\n")
        for i, r in enumerate(sound, 1):
            if not r["st"]["prediction"]:
                w(f"- Run {i}: no prediction ({r['st'].get('prediction_error', 'disabled or trace shorter than 3 s')}).")
        w("")
    if v1:
        w("## 3. Frame v1 runs: PER per mode with the prediction\n")
        for r in v1:
            s = r["st"]
            sm = s["summary"]
            w(f"**{r['site']} / `{r['name']}`**: {sm['bursts_found']} bursts, header decode rate {f(sm['header_decode_rate'], 3)}, payload bursts "
              f"{sm['payload_bursts']}, payload PER {f(sm['per'], 3)}, median SINR header {f(sm['median_sinr_hdr_db'])} dB / payload "
              f"{f(sm['median_sinr_pay_db'])} dB, bit errors {sm['bit_errors']}.\n")
            bk = r.get("blanker") or {}
            if bk.get("enabled") and bk.get("compared", True):
                bw = bk.get("best_without")
                w(f"Impulse blanker (ADR 0022): {f(bk['impulses_per_s'])} impulses/s, {f(100 * bk['blanked_fraction'], 2)} % blanked; payload OK "
                  f"with {bk['payload_ok_with']} / without {bk['payload_ok_without']}; best mode without the blanker "
                  f"{bw['mode'] + ' @' + bw['rate'] + ', ' + f(bw['goodput_kbps']) + ' kbps' if bw else 'none'} (the table is with it).\n")
            ov = r.get("overload")
            if ov and (ov.get("events") or ov.get("bursts")):
                w(f"ADC overload (task 0030): {len(ov['events'])} events, {f(ov['event_s'])} s; {ov['bursts']} bursts overloaded ({ov['failed']} failed), "
                  "excluded from the PER table.\n")
            elif ov is not None:
                w("ADC overload: none.\n")
            cf = r.get("channel_filter") or {}
            if cf.get("enabled") and cf.get("compared", True):
                bw = cf.get("best_without")
                w(f"Channel-select filter (ADR 0023): payload OK with {cf['payload_ok_with']} / without {cf['payload_ok_without']}, header OK "
                  f"{cf['header_ok_with']} / {cf['header_ok_without']}; best mode without the filter "
                  f"{bw['mode'] + ' @' + bw['rate'] + ', ' + f(bw['goodput_kbps']) + ' kbps' if bw else 'none'} (the table is with it).\n")
            if s["modes"]:
                w("| Mode | Rate | Bursts | PER meas. | PER predicted | Within 20 % | Basis | SINR median (dB) | Codeword PER | PER per codeword index |\n"
                  "|---|---|---|---|---|---|---|---|---|---|")
                for m in s["modes"]:
                    ok = {True: "yes", False: "NO (finding)", None: "n/a"}[m["within_20pct"]]
                    few = " (few bursts)" if m["bursts"] < 20 else ""
                    idx = ", ".join(f"{j}: {v:.2f}" for j, v in m["cw_index_per"].items()) or "n/a"
                    w(f"| {m['mode']} | {m['rate']} | {m['bursts']}{few} | {f(m['per'], 3)} | {f(m['predicted_per'], 3)} | {ok} | {m['basis'] or ''} | "
                      f"{f(m['sinr_median_db'])} | {f(m['cw_per'], 3)} | {idx} |")
                w("")
        w("Prediction: `sim/ratecontrol.py` link abstraction (EESM on the AWGN curves), along the sounder trace of the same site when the "
          "card has one, else flat at the measured payload SINR. Measured PER should lie within 20 % of the prediction (floor 0.02 absolute); "
          "larger deviations are findings (receiver tracking, interference, impulsive noise). Assumes the v1 bursts and the sounder were sent "
          "at the same peak power.\n")
    if camp:
        w("## 4. Campaign-wide distributions and the proposed ADR 0005 update\n")
        if camp["note"]:
            w(f"**{camp['note']}**\n")
        w(f"Over {camp['runs']} sounder run(s) (one value per run; fewer than about 10 runs make the 95th percentile a rough figure).\n")
        w("| Quantity | Runs | Median | 95th percentile | Proposed target (95th x 1.5 .. x 2) |\n|---|---|---|---|---|")
        names = {"delay_us": ("Run-level RMS delay spread (us)", 2), "doppler_hz": ("RMS Doppler spread (Hz)", 2),
                 "fade_depth_db": ("1 % fade depth below the median (dB)", 1)}
        for k, (lab, nd) in names.items():
            q = camp["quantities"][k]
            w(f"| {lab} | {q['n']} | {f(q['median'], nd)} | {f(q['p95'], nd)} | {f(q['target_lo'], nd)} .. {f(q['target_hi'], nd)} |")
        d = camp["quantities"]["delay_us"]
        pooled = camp["frame_delay_pooled_us"]
        w(f"\nDelay spread: ALPINE {ALPINE_US} us, STRESS {STRESS_US} us (ADR 0005). 95th percentile {f(d['p95'], 2)} us: {camp['delay_verdict']}. "
          f"Proposed target {f(d['target_lo'], 1)} .. {f(d['target_hi'], 1)} us"
          f"{' (upper end exceeds STRESS)' if camp['delay_target_vs_scenarios']['target_hi_above_stress'] else ' (below STRESS: ALPINE and STRESS stay as upper test cases)'}. "
          f"Pooled per-frame delay spread (coarse): median {f(pooled['median'], 2)} us, 95th percentile {f(pooled['p95'], 2)} us. " +
          (f"Doppler: 95th percentile spread corresponds to fd = {f(np.sqrt(2) * camp['quantities']['doppler_hz']['p95'], 1)} Hz, "
           f"about {f(camp['speed_kmh_at_p95_fd'], 0)} km/h at 144.88 MHz. " if camp["quantities"]["doppler_hz"]["n"] else
           "Doppler: no run with a usable Doppler spread (static channel or estimator floor). ") +
          f"The rule (docs/onair-evaluation.md section 6): target = 95th percentile "
          "x 1.5-2; the dB value of the fade depth is scaled the same way as stated in the rule.\n")
        if "campaign" in plotfiles:
            w(f"![campaign]({plotfiles['campaign']})\n")
    w("## 5. Bridged and missing frames per run\n")
    w("| # | Run | Frames detected | Missing (counter gaps) | Bridged grid slots | Header CRC failed | Gaps (counter first-last, n) |\n|---|---|---|---|---|---|---|")
    for i, r in enumerate(sound, 1):
        g = r["st"]["gaps"]
        gl = "; ".join(f"{a}-{b} ({n})" for a, b, n in g["gaps"][:12]) + (f"; ... {len(g['gaps']) - 12} more" if len(g["gaps"]) > 12 else "")
        w(f"| {i} | `{r['name']}` | {g['frames']} | {g['missing']} | {g['bridged_slots']} | {g['crc_failed']} | {gl or 'none'} |")
    for r in v1:
        ms = r["st"]["missing_seq"]
        gl = "; ".join(f"{a}-{b}" for a, b in ms[:12]) + (f"; ... {len(ms) - 12} more" if len(ms) > 12 else "")
        w(f"\nv1 run `{r['name']}`: sequence numbers with no valid header in range: {gl or 'none'}.")
    w("\n## 6. Plots\n")
    for r in sound:
        if r.get("plot"):
            w(f"`{r['name']}`:\n\n![{r['name']}]({r['plot']})\n")
    w("## 7. Site card rows used\n")
    used = [r["row"] for r in sound + v1 if r["row"]]
    if used:
        keys = ["run_id", "site_name", "utc_start", "distance_to_tx_m", "los_nlos", "rx_antenna", "rx_height_m", "antenna_port_dbm", "recorder_gain", "notes"]
        w("| " + " | ".join(keys) + " |\n|" + "---|" * len(keys))
        for row in used:
            w("| " + " | ".join((row.get(k) or "").replace("|", "/") for k in keys) + " |")
    else:
        w("No run has a matching site card row (all runs: unknown site).")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ main
def build(run_paths, card_path=None, cal_path=None, out=None, tx_lat=None, tx_lon=None, burst=(2048,), base=7075.0, predict_on=True,
          freq=144.88e6, pred_duration=120.0, real_thresholds=False):
    a = argparse.Namespace(tx_lat=tx_lat, tx_lon=tx_lon, burst=list(burst), base=base, predict=predict_on, freq=freq,
                           pred_duration=pred_duration, real_thresholds=real_thresholds)
    out = Path(out) if out else REPO / "analysis" / "results" / f"onair_{dt.date.today():%Y%m%d}"
    out.mkdir(parents=True, exist_ok=True)
    card = load_card(card_path)
    cal = json.loads(Path(cal_path).read_text()) if cal_path and Path(cal_path).exists() else None
    notes = []
    if cal_path and cal is None:
        notes.append(f"calibration file {cal_path} not found: absolute power and path loss omitted.")
    elif cal is None:
        notes.append("no receiver calibration given: absolute power and path loss omitted.")
    if not card:
        notes.append("no site card rows: all runs listed under 'unknown site'; TX power and distance unknown.")
    runs = []
    for p in run_paths:
        r = load_run(p, out)
        r["row"] = card_row(card, r["dir"])
        r["site"] = site_of(r["row"])
        r["bench"] = is_bench(r["row"])
        runs.append(r)
    sound = [r for r in runs if r["kind"] == "sounder"]
    v1 = [r for r in runs if r["kind"] == "v1"]
    for r in sound:
        r["st"] = sounder_stats(r, r["row"], cal, a)
    for r in v1:
        trace = next((s["st"]["prediction"] for s in sound if s["site"] == r["site"] and s["site"] != "unknown site" and s["st"]["prediction"]), None)
        r["st"] = v1_stats(r, trace, a)
    camp = campaign(sound)
    pf = plots(sound, camp, out)
    (out / "report.md").write_text(render(sound, v1, camp, a, notes, pf, card))

    def clean(o):
        if isinstance(o, dict):
            return {str(k): clean(v) for k, v in o.items() if not str(k).startswith("_") and k != "doppler"}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        if isinstance(o, (np.floating, np.integer)):
            return o.item()
        return o
    res = {"threshold_set": THRESHOLD_SET[bool(real_thresholds)], "campaign": camp, "sounder": {r["name"]: {"site": r["site"], "bench": r["bench"]} | clean(r["st"]) for r in sound},
           "v1": {r["name"]: {"site": r["site"]} | clean(r["st"]) for r in v1}}
    (out / "results.json").write_text(json.dumps(res, indent=1, default=lambda o: None if o is None else str(o)))
    return out, res


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("runs", nargs="+", type=Path, help="analysis output directories (or recordings)")
    p.add_argument("--site-card", type=Path, default=REPO / "docs" / "onair-site-card.csv")
    p.add_argument("--calibration", type=Path, default=None)
    p.add_argument("--out", type=Path)
    p.add_argument("--tx-lat", type=float)
    p.add_argument("--tx-lon", type=float)
    p.add_argument("--burst", default="2048", help="burst sizes (bytes, comma separated) for the goodput prediction")
    p.add_argument("--base", type=float, default=7075.0, help="base symbol rate of the rate-control model")
    p.add_argument("--freq", type=float, default=144.88e6)
    p.add_argument("--pred-duration", type=float, default=120.0, help="longest trace used for the goodput prediction, s")
    p.add_argument("--no-predict", action="store_true")
    p.add_argument("--real-thresholds", action="store_true", help="PER prediction with the measured thresholds of the full receiver "
                   "(sim/real_thresholds.json, task 0029) instead of the abstraction")
    a = p.parse_args(argv)
    if (a.tx_lat is None) != (a.tx_lon is None):
        p.error("give --tx-lat and --tx-lon together")
    out, res = build(a.runs, a.site_card, a.calibration, a.out, a.tx_lat, a.tx_lon, [int(x) for x in a.burst.split(",")], a.base,
                     not a.no_predict, a.freq, a.pred_duration, a.real_thresholds)
    print("report in", out / "report.md")
    return out, res


if __name__ == "__main__":
    main()
