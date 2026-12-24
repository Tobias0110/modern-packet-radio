# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 H2 (HAT group 6, FSU at J2): the LO verification at the working point, TX power and linearity, the spectrum of a 64-QAM stream.

    python3 -m bench.hat_0090_fsu plan     --pads-db 20 --pads-watt 1 --fsu-att-db 20      limits, predictions, bursts, time; writes plan_h2.json (touches nothing)
    python3 -m bench.hat_0090_fsu options  ... --cabling-confirmed                         *OPT? of the FSU only (is there an EVM option?)
    python3 -m bench.hat_0090_fsu lo       ... --cabling-confirmed [--readings 5]          H2.1 residual LO at (3,4) against N = 35 dB (+ (3,0), (3,2), (0,0))
    python3 -m bench.hat_0090_fsu product  ... --cabling-confirmed                         H2.1 sx1255_txcal.py --target-readings 5 on the board, FSU watching J2
    python3 -m bench.hat_0090_fsu power    ... --cabling-confirmed                         H2.2 AM/AM at (3,4), then mixer codes 5, 6, 7
    python3 -m bench.hat_0090_fsu spectrum ... --cabling-confirmed [--levels "3,4@-9 ..."] H2.3 ACPR, OBW, image, harmonics, spurs of a 64-QAM stream

Cabling (the owner does it; every command except `plan` needs --cabling-confirmed): J2 -> pads of at least 20 dB rated at least 1 W -> FSU RF input with at
least 20 dB input attenuation; J1 terminated 50 ohm; 430.000 MHz; --pads-db is the FSU level offset, so every reading is the level AT J2. Refused: pads below
20 dB or 1 W, FSU attenuation below 20 dB, a combination whose FSU mixer level at the J2 limit would exceed FSU_MIXER_LIMIT_DBM.
The chip's TX is switched on only by the board steps of tools/raspi-board/hat0088/txcal.sh (`burst` up to +10 dBm at J2; `play --fsu-cabling --j2-limit-dbm`
up to J2_FSU_LIMIT_DBM = +22 dBm, a PC-built stream file with the correction c(g) inside). Every way out (end, stop rule, exception, SIGTERM) runs the board
step `end`. The limits are computed first, written into the result and printed by `plan`.
Stop rules: J2 limit (+22 dBm at J2; +10 dBm for the `burst` steps), FSU overload flag, a step whose reading rises more than expected + 2 dB, Pi at 75 degC,
tone not at +10 kHz. A step that falls short of the expected rise by more than 3 dB marks the compression point and ends that sweep.
Results: analysis/results/hat_txcal_0090/<step>[_<label>].json; the stream files stay in bench/hat_0090_files/ (gitignored).
"""
import argparse
import json
import math
import signal
import sys
import time
from datetime import datetime, timezone

import numpy as np

from bench import hat_0089 as H89
from bench import hat_group4 as G4
from bench import hat_txcal as B

T = B.T
S = T.S
REPO = B.REPO
OUT = REPO / "analysis" / "results" / "hat_txcal_0090"
FILES = REPO / "bench" / "hat_0090_files"
BOARD_ID = "hat-4206e123"
F_MHZ = 430.0
WORK_POINT = H89.WORK_POINT                       # (3, 4)
J2_LIMIT_DBM = T.J2_FSU_LIMIT_DBM                 # +22 dBm: 3 dB below the +25 dBm planning bound, above the lower P1dB reading (+19.2) so compression can be seen
J2_BURST_LIMIT_DBM = T.J2_LIMIT_DBM               # +10: the `burst` step of txcal.sh (tones with offsets) keeps it
FSU_MIXER_LIMIT_DBM = -10.0                       # FSU mixer level (J2 - pads - input attenuation) never above this (the FSU's 1 dB compression is about 0 dBm)
JUMP_MARGIN_DB = T.JUMP_MARGIN_DB                 # 2 dB
SHORTFALL_DB = 3.0                                # a step that falls short of the expected rise by more than this marks compression
COMPRESSION_P1DB = 1.0
COMPRESSION_END_DB = 3.0                          # the sweep also ends when a reading is this far below the small-signal line (a step of at most 3 dB can never fall short by MORE than 3 dB unless the curve folds back)
READING_S = 15.6                                  # 0088: one burst + one FSU reading
FILE_SYNC_S = 3.0                                 # a stream file of up to 12 MB over the LAN + generation (estimate)
REF_DBFS = -20.0                                  # the reduced tone that measures the full-scale level at J2
LO_SPAN, LO_RBW = 6e3, 300.0                      # the LO line: its window +-1.5 kHz (FSU and chip TCXO differ by up to about 0.5 kHz)
LO_WINDOW = 1500.0
SWEEP_S = 0.7                                     # one LO sweep including the VISA round trips (estimate)
ACP_SPAN, ACP_RBW = 300e3, 3e3
ACP_OFFSETS_KHZ = (25, 40, 50, 75, 100)
ACP_BW = 34e3
NOISE_FROM_HZ = 125e3                             # the noise floor of the ACP trace: bins beyond this distance from the carrier
WIDE_SPAN, WIDE_RBW = 20e6, 10e3                  # group 4b / 4a: the spurious lines over +-10 MHz
HARM_SPAN, HARM_RBW = 2e6, 10e3
PAPR_64QAM_DB = T.PAPR_64QAM_DB
RS = 28300.0
ALPHA = 0.2
RATE = S.RATE                                     # 150000
LOOP_0089 = {"loop_suppression_db": 33.9, "loop_margin_db": 9.7, "source": "analysis/results/hat_txcal_0089/report.md (loop-baseband view, constant c(g))"}


class StopRun(G4.StopRun):
    pass


# ---- pure functions (tested without hardware) -----------------------------------------------------------------------------------------------
def check_cabling(pads_db, pads_watt, att):
    """The refusals of every command: pads >= 20 dB / 1 W, FSU attenuation >= 20 dB, and the FSU mixer level at the J2 limit."""
    G4.check_att(att)
    G4.check_pads(pads_db, pads_watt)
    mixer = J2_LIMIT_DBM - pads_db - att
    if mixer > FSU_MIXER_LIMIT_DBM:
        raise SystemExit("pads %g dB + FSU attenuation %g dB leave %.1f dBm at the FSU mixer for %+.0f dBm at J2: above %.0f dBm (more pads or attenuation)" % (
            pads_db, att, mixer, J2_LIMIT_DBM, FSU_MIXER_LIMIT_DBM))
    p_pads_w = 10 ** (J2_LIMIT_DBM / 10) / 1000.0
    if p_pads_w > pads_watt / 4.0:
        raise SystemExit("%+.0f dBm at J2 is %.2f W into the pads: more than a quarter of their %g W rating" % (J2_LIMIT_DBM, p_pads_w, pads_watt))
    return {"fsu_mixer_at_limit_dbm": mixer, "pads_dissipation_w": p_pads_w}


def fsu_mixer_dbm(j2_dbm, pads_db, att):
    return j2_dbm - pads_db - att


def c_for(c0, gain):
    """The stored correction scaled to this gain (bench.hat_0089.c_at: c(g) = c0 10^(-g/20), the measured gain steps)."""
    return H89.c_at(c0, gain)


def peak_limit_dbfs(c):
    """The stream's envelope peak limit in dBFS: per component 0.98 - max(|cI|, |cQ|) (txcal_stream CLIP_FS), taken as a magnitude (conservative)."""
    return 20 * math.log10(T.stream_peak_limit_fs(c))


def file_peak_limit_dbfs(c):
    """The level limit of a PC-built stream FILE: the clip rule (per component 0.98 - max|c|, peak_limit_dbfs) and, because `txcal.sh play` refuses an
    envelope peak (amplitude + |c|) above 0.98 FS (sx1255_txcal.py predict checks the file's |x| peak like a tone against CLIP_FS: task 0090 H2 run 1 was refused at 0.994), amplitude + |c| <= 0.98."""
    return 20 * math.log10(min(T.stream_peak_limit_fs(c), 0.98 - abs(complex(c))))


def pep(gain, c, dbfs, excess_db=0.0):
    """Limit prediction at J2 (dBm) of a CW tone or stream envelope peak at dbfs with the offset c inside (tools/sx1255_txcal.predict_j2_pep_dbm:
    LO leakage -3.1 dBm + |c| x full scale + the peak, all added in phase)."""
    return T.predict_j2_pep_dbm(gain[0], gain[1], c, dbfs, n_tones=1 if dbfs is not None else 0, excess_db=excess_db)


def expected_dbm(gain, dbfs):
    """Best estimate of the level at J2 (not a limit): the measured gain steps (gain_scale_db)."""
    return T.FS_TONE_DBM_LOWEST + T.gain_scale_db(*gain) + dbfs


def max_level_dbfs(gain, c, limit=J2_LIMIT_DBM):
    """The highest stream peak level (dBFS) allowed at this gain and correction: the smaller of the peak limit (clip rule) and the level whose
    limit prediction pep() reaches `limit` (bisection; pep rises monotonically)."""
    lo, hi = -80.0, 0.0
    if pep(gain, c, lo) > limit:
        return None
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if pep(gain, c, mid) <= limit else (lo, mid)
    return min(lo, file_peak_limit_dbfs(c) - 0.001)


def levels_up(start_dbfs, stop_dbfs, step_db):
    if step_db > 3.0 + 1e-9:
        raise SystemExit("--step-db %g: at most 3 dB" % step_db)
    return G4.tx_levels(start_dbfs, stop_dbfs, step_db) if start_dbfs < stop_dbfs else [round(stop_dbfs, 3)]


def floor2(x):
    """Round DOWN to 0.01 dB (a level never above its limit)."""
    return math.floor(x * 100 + 1e-9) / 100.0


def lin_mean_dbm(values_dbm):
    """The linear-power mean of readings in dBm (reduces the FSU scatter of the POS detector's noise-like line)."""
    v = np.asarray(values_dbm, float)
    return float(10 * np.log10(np.mean(10 ** (v / 10))))


def mean64_dbm(fs_j2_dbm, c):
    """Mean power of a 64-QAM stream at its peak limit: full-scale tone level at J2 + 20 log10(0.98 - max|c|) - 7.3 dB (as lo_target_check)."""
    return fs_j2_dbm + peak_limit_dbfs(c) - PAPR_64QAM_DB


def lo_verdict(lo_dbm, fs_j2_dbm, c, unc_dbm=None, n_db=T.LO_TARGET_N_DB, min_readings=T.LO_TARGET_MIN_READINGS):
    """H2.1: the residual LO line (one linear-mean reading per list entry, dBm at J2) in dB below the mean 64-QAM signal at the peak limit; the
    verdict on the median against N. With the model numbers (fs_j2 = FS_TONE_DBM_LOWEST + gain_scale_db, uncorrected line LEAK_DBM_MEAS) the ratio
    equals sx1255_txcal.lo_target_check's ratio_db for the suppressions LEAK_DBM_MEAS - lo (tested)."""
    x = np.asarray(lo_dbm, float)
    m64 = mean64_dbm(fs_j2_dbm, c)
    ratios = m64 - x
    out = {"n_db": n_db, "readings": len(x), "min_readings": min_readings, "fs_j2_dbm": round(fs_j2_dbm, 2), "mean64_dbm": round(m64, 2),
           "peak_limit_fs": round(T.stream_peak_limit_fs(c), 4), "lo_median_dbm": float(np.median(x)), "lo_readings_dbm": [round(float(v), 2) for v in x]}
    if unc_dbm is not None:
        out["uncorrected_dbm"] = round(float(unc_dbm), 2)
        out["suppression_median_db"] = round(float(unc_dbm - np.median(x)), 2)
        out["m_db"] = round(float(m64 - unc_dbm), 2)                  # the uncorrected line below the mean 64-QAM (lo_target_check's M)
    if len(x) < min_readings:
        out.update(met=None, verdict="too few readings (%d < %d): no verdict" % (len(x), min_readings))
        return out
    med = float(np.median(ratios))
    out.update(ratio_db=round(med, 2), spread_db=round(float(np.std(ratios, ddof=1)), 2), margin_db=round(med - n_db, 2), worst_ratio_db=round(float(ratios.min()), 2),
               met=bool(med >= n_db),
               verdict="%s: residual LO %.1f dB below the mean 64-QAM signal (target %.0f dB, margin %+.1f dB; worst reading %.1f dB)" % (
                   "MET" if med >= n_db else "NOT MET", med, n_db, med - n_db, float(ratios.min())))
    return out


def band_power_dbm(f, y_dbm, lo, hi, rbw, noise_dbm_per_bin=None, nbw_factor=1.0):
    """Power in [lo, hi] from a trace in dBm per bin (RMS detector): the sum of the bin powers times bin spacing / (RBW x noise-bandwidth factor); the
    noise power per bin (median far from the carrier) is subtracted when given. dBc values use one factor for every band, so it cancels."""
    f, y = np.asarray(f, float), np.asarray(y_dbm, float)
    sel = (f >= lo) & (f <= hi)
    if not sel.any():
        return None
    p = 10 ** (y[sel] / 10)
    if noise_dbm_per_bin is not None:
        p = np.maximum(p - 10 ** (noise_dbm_per_bin / 10), 0.0)
    tot = float(p.sum() * (f[1] - f[0]) / (rbw * nbw_factor))
    return 10 * math.log10(tot) if tot > 0 else None


def trace_noise_dbm(f, y, center, from_hz=NOISE_FROM_HZ, n_avg=1):
    """The noise floor of an ACP trace: the median of the bins at least from_hz from the carrier, corrected by the median/mean ratio of noise-like power
    (the mean of n_avg exponentially distributed sweeps is gamma distributed: median about (1 - 1/(3 n_avg)) x mean)."""
    f, y = np.asarray(f, float), np.asarray(y, float)
    far = np.abs(f - center) >= from_hz
    return float(np.median(y[far]) - 10 * math.log10(1.0 - 1.0 / (3.0 * max(n_avg, 1)))) if far.any() else None


def acp_table(f, y, rbw, center, offsets_khz=ACP_OFFSETS_KHZ, bw=ACP_BW, n_avg=1):
    """Channel power in `bw` at the carrier and the adjacent-channel power in `bw` at +-offsets, in dBc (noise subtracted); a channel within 3 dB of the
    noise is flagged noise_limited (its dBc is then an upper bound)."""
    noise = trace_noise_dbm(f, y, center, n_avg=n_avg)
    ch = band_power_dbm(f, y, center - bw / 2, center + bw / 2, rbw, noise)
    out = {"channel_dbm": ch, "noise_dbm_per_bin": noise, "rows": []}
    for k in offsets_khz:
        for sign in (-1, 1):
            c = center + sign * k * 1e3
            p = band_power_dbm(f, y, c - bw / 2, c + bw / 2, rbw, noise)
            raw = band_power_dbm(f, y, c - bw / 2, c + bw / 2, rbw)
            out["rows"].append({"offset_khz": sign * k, "dbc": None if p is None or ch is None else p - ch, "raw_dbc": None if raw is None or ch is None else raw - ch,
                                "noise_limited": bool(raw is not None and noise is not None and
                                                      raw - 10 * math.log10(max(1, int(bw / (f[1] - f[0])))) - noise < 3.0)})
    return out


def obw_hz(f, y_dbm, center, noise_dbm_per_bin=None, fraction=0.99, half_span=150e3):
    """Occupied bandwidth (99 % of the power within +-half_span of the carrier, noise subtracted)."""
    f, y = np.asarray(f, float), np.asarray(y_dbm, float)
    sel = np.abs(f - center) <= half_span
    p = 10 ** (y[sel] / 10)
    if noise_dbm_per_bin is not None:
        p = np.maximum(p - 10 ** (noise_dbm_per_bin / 10), 0.0)
    ff = f[sel]
    c = np.cumsum(p) / p.sum()
    return float(np.interp(1 - (1 - fraction) / 2, c, ff) - np.interp((1 - fraction) / 2, c, ff))


def spurs(f, y, center, channel_dbm, exclude_hz=150e3, n=8, above_median_db=10.0):
    """The strongest local maxima of a wide trace outside +-exclude_hz of the carrier, more than above_median_db over the trace median; dBc to the channel power."""
    f, y = np.asarray(f, float), np.asarray(y, float)
    keep = np.abs(f - center) > exclude_hz
    med = float(np.median(y))
    loc = np.flatnonzero(keep[1:-1] & (y[1:-1] > y[:-2]) & (y[1:-1] >= y[2:]) & (y[1:-1] > med + above_median_db)) + 1
    top = loc[np.argsort(y[loc])[::-1][:n]]
    return {"median_dbm": med, "max_outside_dbm": float(y[keep].max()) if keep.any() else None,
            "lines": [{"offset_hz": float(f[j] - center), "dbm": float(y[j]), "dbc": None if channel_dbm is None else float(y[j] - channel_dbm)} for j in top]}


def p1db(rows):
    """From CW rows [{dbfs, tone_dbm, floor_dbm}] of one gain, ascending in level: the small-signal line (slope 1 through the mean offset of the first
    three rows) and the compression of every row; the output P1dB (interpolated) or None when 1 dB is not reached. Returns (rows with compression_db, p1db)."""
    ok = [r for r in rows if r["tone_dbm"] - r["floor_dbm"] >= G4.TONE_SNR_DB]
    if len(ok) < 3:
        return rows, None
    off = float(np.mean([r["tone_dbm"] - r["dbfs"] for r in ok[:3]]))
    prev, hit = None, None
    for r in rows:
        r["compression_db"] = round(r["dbfs"] + off - r["tone_dbm"], 2)
        if hit is None and prev is not None and prev["compression_db"] < COMPRESSION_P1DB <= r["compression_db"]:
            w = (COMPRESSION_P1DB - prev["compression_db"]) / (r["compression_db"] - prev["compression_db"])
            hit = prev["tone_dbm"] + w * (r["tone_dbm"] - prev["tone_dbm"])
        prev = r
    return rows, hit


def step_reasons(last, level, tone_dbm, floor_dbm, expected_rise):
    """The rules between two consecutive readings. last = (tone_dbm, floor_dbm) or None. Returns (stop reason, compression flag)."""
    if last is None or last[0] - last[1] < G4.TONE_SNR_DB:
        return None, False
    rise = tone_dbm - last[0]
    if rise > expected_rise + JUMP_MARGIN_DB:
        return "the reading rose by %.1f dB, expected %.1f dB (+%.0f dB margin)" % (rise, expected_rise, JUMP_MARGIN_DB), False
    return None, bool(rise < expected_rise - SHORTFALL_DB)


def next_pred(model_dbm, last_tone_dbm, expected_rise):
    """Before a step: the last measured reading + the nominal step + 2 dB; without a reading the model prediction (pep)."""
    if last_tone_dbm is None:
        return model_dbm
    return last_tone_dbm + max(expected_rise, 0.0) + JUMP_MARGIN_DB


def build_qam64_stream(seconds, c=0j, peak_dbfs=-6.0, rate=RATE, rs=RS, alpha=ALPHA, seed=1):
    """A continuous random 64-QAM stream at the symbol rate with RRC roll-off 0.2: symbols x RRC at 8 samples/symbol (sim/cmp.py rrc, 226.4 kS/s) resampled
    226.4 -> 150 kS/s with scipy resample_poly (1875/2830; the product's polyphase TX adapter is not used here: a spectrum measurement of the chip and U4 does not
    depend on it, the adapter's own stop band is in analysis/results/rate_adapter_0063). Scaled so that the envelope peak |x| = peak_dbfs; the offset c is added
    (the file carries the correction); the file's per-component peak is then at most 0.98."""
    from scipy.signal import resample_poly
    from sim.cmp import rrc
    sps = 8
    span = 12
    n_sym = int(math.ceil(seconds * rs)) + 4 * span
    rng = np.random.default_rng(seed)
    lv = np.arange(-7, 8, 2)
    s = (rng.choice(lv, n_sym) + 1j * rng.choice(lv, n_sym)) / math.sqrt(42.0)
    up = np.zeros(n_sym * sps, complex)
    up[::sps] = s
    y = np.convolve(up, rrc(alpha, sps, span))
    g = math.gcd(rate, int(rs * sps))
    y = resample_poly(y, rate // g, int(rs * sps) // g)         # 150000 / 226400 = 1875 / 2830
    n = int(round(seconds * rate))
    a0 = (len(y) - n) // 2
    y = y[a0:a0 + n]
    y = y / np.max(np.abs(y)) * 10 ** (peak_dbfs / 20)
    return y + complex(c)


def build_tone(seconds, c, dbfs, tone_hz=G4.OFFSET_HZ):
    return S.make_stream(c.real, c.imag, seconds, dbfs=dbfs, tone_hz=tone_hz)


def stream_name(kind, gain, dbfs, c):
    return "fsu_%s_d%dm%d_%s.i2sf" % (kind, gain[0], gain[1], ("%+.2f" % dbfs).replace("+", "p").replace("-", "m").replace(".", "_"))


def write_stream(name, x):
    FILES.mkdir(parents=True, exist_ok=True)
    p = FILES / name
    S.write_stream_file(p, x)
    chk = S.check_file(p)
    return p, chk


def parse_points(text):
    """'3,4@-9 3,4@-0.93' -> [((3, 4), -9.0), ((3, 4), -0.93)]"""
    out = []
    for t in text.split():
        g, l = t.split("@")
        out.append((tuple(int(v) for v in g.split(",")), float(l)))
    return out


def suggest_spectrum_points(power):
    """From a power result: (3,4) 6 dB below its peak limit (linear), (3,4) at its peak limit (the product's full drive) and the highest-power reading
    of any gain code whose compression is at most 1 dB (near compression). Each entry: (gain, level, label)."""
    rows = power.get("rows_main", [])
    ok = [r for r in rows if r.get("compression_db", 0.0) < 0.3]
    lim = power["limits"]["main"]["max_level_dbfs"]
    lin_target = lim - 6.0
    lin = max((r["dbfs"] for r in ok if r["dbfs"] <= lin_target + 1e-6), default=None)
    pts = []
    if lin is not None:
        pts.append((tuple(power["limits"]["main"]["gain"]), lin, "linear"))
    pts.append((tuple(power["limits"]["main"]["gain"]), floor2(lim), "peak_limit_working_point"))
    cand = [r for r in rows + power.get("rows_mixer", []) if r.get("compression_db", 0.0) <= COMPRESSION_P1DB]
    if cand:
        r = max(cand, key=lambda r: r["tone_dbm"])
        if (tuple(r["gain"]), round(r["dbfs"], 2)) not in [(p[0], round(p[1], 2)) for p in pts]:
            pts.append((tuple(r["gain"]), r["dbfs"], "near_compression"))
    return pts


# ---- the plan --------------------------------------------------------------------------------------------------------------------------------
def lo_burst_seconds(n_sweeps):
    s = math.ceil(n_sweeps * SWEEP_S + 3.0)
    if s > G4.MAX_BURST_S:
        raise SystemExit("%d sweeps do not fit into a burst of at most %.0f s" % (n_sweeps, G4.MAX_BURST_S))
    return s


def build_plan(a):
    cab = check_cabling(a.pads_db, a.pads_watt, a.att)
    c0 = H89.stored_c0(a.board_id, a.freq_mhz)
    pads, att = a.pads_db, a.att
    mix = lambda j2: round(fsu_mixer_dbm(j2, pads, att), 1)  # noqa: E731
    limits = [
        {"name": "J2 limit, play steps", "value_dbm": J2_LIMIT_DBM, "reason": "3 dB below the +25 dBm planning bound of U4 + FL1 (hat-datasheet-notes sections 2, 5), above the lower P1dB reading at J2 (+19.2 dBm) so that compression is visible; "
         "%.2f W into the pads (rating >= %g W), FSU mixer at most %.1f dBm" % (cab["pads_dissipation_w"], a.pads_watt, cab["fsu_mixer_at_limit_dbm"])},
        {"name": "J2 limit, burst steps (LO readings, reference tone)", "value_dbm": J2_BURST_LIMIT_DBM, "reason": "txcal.sh `burst` keeps the group 4b limit; the LO steps need at most +2 dBm"},
        {"name": "FSU mixer level", "value_dbm": FSU_MIXER_LIMIT_DBM, "reason": "FSU 1 dB compression about 0 dBm; the cabling gives %.1f dBm at the J2 limit" % cab["fsu_mixer_at_limit_dbm"]},
        {"name": "FSU input attenuation", "value_db": att, "reason": "at least 20 dB (CLAUDE.md)"},
        {"name": "jump rule", "value_db": JUMP_MARGIN_DB, "reason": "a reading that rises more than expected + 2 dB stops the run (group 4b)"},
        {"name": "compression rule", "value_db": SHORTFALL_DB, "reason": "a step that falls short of the expected rise by more than 3 dB marks the compression point and ends the sweep"},
        {"name": "Pi temperature", "value_mc": T.TEMP_STOP_MC, "reason": "stop at 75 degC (groups 2-5)"},
        {"name": "burst length", "value_s": G4.MAX_BURST_S, "reason": "at most 10 s per burst (txcal.sh)"},
    ]
    plan = {"cabling": "J2 -> pads %g dB (>= %g W) -> FSU (input attenuation %g dB, level offset = pads); J1 terminated 50 ohm; %.3f MHz" % (pads, a.pads_watt, att, a.freq_mhz),
            "board_id": a.board_id, "c0_lowest_gain": [c0.real, c0.imag], "limits": limits, "model": {
                "fs_tone_dbm_lowest": T.FS_TONE_DBM_LOWEST, "dac_step_db": T.DAC_STEP_DB, "mixer_steps_measured_db": T.MIXER_STEPS_MEAS_DB, "mixer_beyond_db": T.MIXER_STEP_BEYOND_DB,
                "leak_dbm": T.LEAK_DBM_MEAS, "gain_scale_working_point_db": T.gain_scale_db(*WORK_POINT), "gain_limit_working_point_db": T.gain_limit_db(*WORK_POINT)}}
    # lo
    lo_rows = []
    for g in a.gains:
        c = c_for(c0, g)
        fs = T.FS_TONE_DBM_LOWEST + T.gain_scale_db(*g)
        n = a.readings if g == WORK_POINT else a.record_readings
        zero = pep(g, c, None)
        lo_rows.append({"gain": list(g), "c": [round(c.real, 4), round(c.imag, 4)], "readings": n, "fs_tone_j2_dbm": round(fs, 2), "peak_limit_dbfs": round(peak_limit_dbfs(c), 2),
                        "pred_zeros_j2_dbm": round(zero, 1), "pred_ref_tone_j2_dbm": round(pep(g, c, REF_DBFS), 1), "expected_ref_tone_j2_dbm": round(expected_dbm(g, REF_DBFS), 1),
                        "fsu_mixer_max_dbm": mix(max(zero, pep(g, c, REF_DBFS))), "mean64_dbm_expected": round(mean64_dbm(fs, c), 1)})
    bursts_lo = sum(2 + r["readings"] for r in lo_rows)
    plan["lo"] = {"gains": lo_rows, "bursts": bursts_lo, "sweeps_per_reading": a.sweeps, "burst_s": lo_burst_seconds(a.sweeps), "estimate_s": round(bursts_lo * READING_S),
                  "target_n_db": T.LO_TARGET_N_DB, "compare_0089": LOOP_0089}
    # product tool
    pa = T.parse_args(["--allow-tx", "--j2-pads-db", str(pads), "--board-id", a.board_id, "--freq-mhz", str(a.freq_mhz), "--dac-gain", str(WORK_POINT[0]),
                       "--mixer-gain", str(WORK_POINT[1]), "--max-dc", str(a.product_max_dc), "--target-readings", "5", "--leak-model", "0089"])
    why = T.refusal(pa)
    plan["product"] = {"gain": list(WORK_POINT), "refused_by_tool": why,
                       "note": "tools/sx1255_txcal.py checks the search box with the old model (leakage scaled with the gain) and refuses (3,4) at every --max-dc; "
                               "the run needs a change of its refusal() (use predict_j2_pep_dbm / --fsu-cabling) or a lower gain" if why else "accepted",
                       "estimate_s": 240}
    # power
    g = WORK_POINT
    c = c_for(c0, g)
    mx = max_level_dbfs(g, c)
    main_levels = levels_up(a.start_dbfs, mx, a.step_db)
    main = [{"dbfs": l, "pred_j2_dbm": round(pep(g, c, l), 1), "expected_j2_dbm": round(expected_dbm(g, l), 1), "fsu_mixer_dbm": mix(pep(g, c, l))} for l in main_levels]
    mixer = []
    for m in a.mixer_codes:
        gm = (WORK_POINT[0], m)
        cm = c_for(c0, gm)
        lim = max_level_dbfs(gm, cm)
        for l in a.mixer_levels:
            ok = lim is not None and l <= lim
            mixer.append({"gain": list(gm), "dbfs": l, "pred_j2_dbm": round(pep(gm, cm, l), 1), "expected_j2_dbm": round(expected_dbm(gm, l), 1),
                          "fsu_mixer_dbm": mix(pep(gm, cm, l)), "within_limit": bool(ok)})
    n_play = len(main) + sum(1 for r in mixer if r["within_limit"])
    plan["power"] = {"working_point": list(g), "max_level_dbfs": round(mx, 3), "max_pred_j2_dbm": round(pep(g, c, mx), 1), "peak_limit_dbfs": round(peak_limit_dbfs(c), 3), "file_peak_limit_dbfs": round(file_peak_limit_dbfs(c), 3),
                     "limit_reason": "file peak limit (clip rule 0.98 - |c| per component, and amplitude + |c| <= 0.98 for the board's envelope check)" if mx >= file_peak_limit_dbfs(c) - 0.002 else "J2 limit",
                     "main": main, "mixer": mixer, "bursts": n_play, "estimate_s": round(n_play * (READING_S + FILE_SYNC_S)),
                     "max_pred_j2_all_dbm": max([r["pred_j2_dbm"] for r in main] + [r["pred_j2_dbm"] for r in mixer if r["within_limit"]]),
                     "max_fsu_mixer_all_dbm": max([r["fsu_mixer_dbm"] for r in main] + [r["fsu_mixer_dbm"] for r in mixer if r["within_limit"]])}
    # spectrum
    pts = parse_points(a.levels) if a.levels else [(WORK_POINT, floor2(mx - 6.0)), (WORK_POINT, floor2(mx))]
    sp = []
    for gp, l in pts:
        cp = c_for(c0, gp)
        top = max_level_dbfs(gp, cp)
        sp.append({"gain": list(gp), "dbfs": l, "pred_j2_dbm": round(pep(gp, cp, l), 1), "fsu_mixer_dbm": mix(pep(gp, cp, l)), "within_limit": bool(top is not None and l <= top + 1e-6)})
    nb = 3 * len(sp)
    plan["spectrum"] = {"points": sp, "points_note": "default = (3,4) 6 dB below the peak limit and at it; with --power-json also the near-compression point of the power run",
                        "bursts": nb, "estimate_s": round(nb * (READING_S + FILE_SYNC_S + 4)),
                        "bursts_per_point": "ACP/OBW (RMS, %d averaged sweeps, span %.0f kHz RBW %.0f kHz), spurs + harmonics (wide %.0f MHz RBW %.0f kHz, 860 and 1290 MHz), CW image" % (
                            a.acp_sweeps, ACP_SPAN / 1e3, ACP_RBW / 1e3, WIDE_SPAN / 1e6, WIDE_RBW / 1e3),
                        "stream": "random 64-QAM, %.1f ksym/s, RRC %.1f, sim/cmp.py rrc at 8 sps resampled to 150 kS/s (scipy resample_poly 1875/2830), %.0f s continuous" % (RS / 1e3, ALPHA, a.qam_seconds),
                        "evm": "not from the FSU (*OPT? = B10, B16, B25 in bench/fsu-scpi-notes.md): EVM comes from H1"}
    plan["total_estimate_s"] = plan["lo"]["estimate_s"] + plan["power"]["estimate_s"] + plan["spectrum"]["estimate_s"] + plan["product"]["estimate_s"]
    plan["order"] = ["options", "lo", "product (needs the tool change)", "power", "spectrum --power-json analysis/results/hat_txcal_0090/power.json"]
    return plan


def print_plan(plan):
    print(plan["cabling"])
    for l in plan["limits"]:
        print("  limit %-48s %s  (%s)" % (l["name"], l.get("value_dbm", l.get("value_db", l.get("value_mc", l.get("value_s")))), l["reason"]))
    for r in plan["lo"]["gains"]:
        print("  lo %-6s c (%+.4f, %+.4f): %d readings, pred zeros %+.1f dBm, ref tone pred %+.1f (expected %+.1f), FSU mixer max %.1f dBm, expected mean64 %.1f dBm" % (
            tuple(r["gain"]), r["c"][0], r["c"][1], r["readings"], r["pred_zeros_j2_dbm"], r["pred_ref_tone_j2_dbm"], r["expected_ref_tone_j2_dbm"], r["fsu_mixer_max_dbm"], r["mean64_dbm_expected"]))
    print("  lo: %d bursts of %d s, about %.0f min" % (plan["lo"]["bursts"], plan["lo"]["burst_s"], plan["lo"]["estimate_s"] / 60))
    print("  product: %s" % (plan["product"]["refused_by_tool"] or "accepted"))
    p = plan["power"]
    print("  power (3,4): levels %s dBFS up to %.2f (%s), max predicted J2 %.1f dBm (all steps %.1f), FSU mixer max %.1f dBm; %d bursts, about %.0f min" % (
        [r["dbfs"] for r in p["main"]], p["max_level_dbfs"], p["limit_reason"], p["max_pred_j2_dbm"], p["max_pred_j2_all_dbm"], p["max_fsu_mixer_all_dbm"], p["bursts"], p["estimate_s"] / 60))
    for r in p["mixer"]:
        print("    mixer %s at %+.0f dBFS: pred %.1f dBm (expected %.1f), %s" % (tuple(r["gain"]), r["dbfs"], r["pred_j2_dbm"], r["expected_j2_dbm"], "ok" if r["within_limit"] else "OVER THE LIMIT: skipped"))
    for r in plan["spectrum"]["points"]:
        print("  spectrum %s at %+.2f dBFS peak: pred %.1f dBm, FSU mixer %.1f dBm, %s" % (tuple(r["gain"]), r["dbfs"], r["pred_j2_dbm"], r["fsu_mixer_dbm"], "ok" if r["within_limit"] else "OVER THE LIMIT"))
    print("  spectrum: %d bursts, about %.0f min; total about %.0f min" % (plan["spectrum"]["bursts"], plan["spectrum"]["estimate_s"] / 60, plan["total_estimate_s"] / 60))


# ---- board and FSU access (monkeypatched in the tests) ----------------------------------------------------------------------------------------
def sync_file(path):
    import subprocess
    rel = str(path.relative_to(REPO))
    subprocess.run([str(G4.RASPI / "raspi-sync-up"), rel], check=True, cwd=REPO)
    return rel


def play_args(rel, gain, pred_dbm, a):
    args = ["play", "--file", rel, "--dac-gain", str(gain[0]), "--mixer-gain", str(gain[1]), "--mode-bits", "tx-driver", "--pred-dbm", "%.2f" % pred_dbm,
            "--fsu-cabling", "--j2-limit-dbm", "%g" % J2_LIMIT_DBM]
    if a.swap_slots:
        args.append("--swap-slots")
    return args


def play_burst(fsu, a, rel, gain, pred_dbm, prep, meas, secs):
    """One `txcal.sh play` burst of a synced stream file: prep(fsu) configures the FSU while the board starts, meas(fsu, burst, t_play) sweeps."""
    why = limit_refusal(pred_dbm)
    if why:
        raise StopRun("not started: " + why)
    b = B.TxBurst(*play_args(rel, gain, pred_dbm, a))
    r = None
    try:
        prep(fsu)
        if not b.wait("play", 60):
            raise StopRun("the burst did not start: " + b.text()[-800:])
        r = meas(fsu, b, b.t.get("play", time.time()))
        r["overran_burst"] = bool(time.time() - b.t.get("play", time.time()) > secs - 0.3)
        r["rc"] = b.finish(secs + 60)
        r["temp_end_mc"], r["placement"] = b.temp_end, b.placement()
        if r["rc"] != 0:
            raise StopRun("board burst exit %s: %s" % (r["rc"], b.text()[-800:]))
        t = G4.temp_reason(b.temp_end)
        if t:
            raise StopRun(t)
        return r
    except StopRun as e:
        e.reading = r
        b.stop()
        raise
    except BaseException:
        b.stop()
        raise


def limit_refusal(pred_dbm):
    return None if pred_dbm <= J2_LIMIT_DBM else "predicted %.1f dBm at J2 is above the limit %+.0f dBm" % (pred_dbm, J2_LIMIT_DBM)


def checked(fsu, a, trace_y, limit=J2_LIMIT_DBM):
    ov = fsu.overload()
    why = G4.overload_reason(ov["raw"])
    if not why and float(np.max(trace_y)) > limit:
        why = "%.1f dBm at J2 is above the limit %+.0f dBm" % (float(np.max(trace_y)), limit)
    if why:
        raise StopRun(why)
    return ov["raw"]


def tone_measure(a):
    """meas() of a CW burst: one 40 kHz / 300 Hz sweep (group 4b), the line positions and the tone rule."""
    def prep(fsu):
        fsu.setup(a.freq_mhz * 1e6, B.SWEEP[0], B.SWEEP[1], points=801, detector="POS", att=a.att, ref=J2_LIMIT_DBM, level_offset=a.pads_db)

    def meas(fsu, b, t_play):
        fsu.single()
        fr, y = fsu.trace()
        ov = checked(fsu, a, y)
        r = G4.read_tx_trace(fr, y, lo=a.freq_mhz * 1e6, offset=B.TONE_HZ)
        r["overload"] = ov
        r["stop"] = G4.tone_reason(r["tone_off_hz"], r["tone_dbm"], r["floor_dbm"])
        if r["stop"]:
            raise StopRun(r["stop"])
        return r
    return prep, meas


def lo_reading(fsu, a, c, gain, n_sweeps):
    """One zeros burst with the offset c (the `burst` step, J2 <= +10 dBm) and n_sweeps FSU sweeps of the LO line; the reading is the linear-power mean
    of the sweeps' line levels (window +-1.5 kHz around the LO, POS detector)."""
    pred = pep(gain, c, None)
    why = T.limit_reason(pred)
    if why:
        raise StopRun("not started: " + why)
    secs = lo_burst_seconds(n_sweeps)
    args = ["burst", "--i-dc", "%.6f" % c.real, "--q-dc", "%.6f" % c.imag, "--dac-gain", str(gain[0]), "--mixer-gain", str(gain[1]), "--mode-bits", "tx-driver",
            "--pred-dbm", "%.2f" % pred, "--zeros", "--seconds", str(secs)]
    if a.swap_slots:
        args.append("--swap-slots")
    b = B.TxBurst(*args)
    r = None
    f_lo = a.freq_mhz * 1e6
    try:
        fsu.setup(f_lo, LO_SPAN, LO_RBW, points=401, detector="POS", att=a.att, ref=B.J2_LIMIT_DBM, level_offset=a.pads_db)
        if not b.wait("play", 60):
            raise StopRun("the burst did not start: " + b.text()[-800:])
        t_play = b.t.get("play", time.time())
        lines, floors, maxes = [], [], []
        while len(lines) < n_sweeps and time.time() - t_play + SWEEP_S + 0.5 < secs:
            fsu.single()
            fr, y = fsu.trace()
            checked(fsu, a, y, limit=B.J2_LIMIT_DBM)
            win = np.abs(fr - f_lo) <= LO_WINDOW
            lines.append(float(y[win].max()))
            floors.append(float(np.median(y[~win])) if (~win).any() else float(np.median(y)))
            maxes.append(float(y.max()))
        r = {"c": [c.real, c.imag], "gain": list(gain), "predicted_dbm": pred, "n_sweeps": len(lines), "sweeps_dbm": [round(v, 2) for v in lines],
             "lo_dbm": lin_mean_dbm(lines) if lines else None, "sweep_std_db": float(np.std(lines, ddof=1)) if len(lines) > 1 else None,
             "floor_dbm": float(np.mean(floors)) if floors else None, "max_dbm": max(maxes) if maxes else None}
        r["floor_limited"] = bool(lines and r["lo_dbm"] - r["floor_dbm"] < 6.0)
        if len(lines) < min(5, n_sweeps):
            raise StopRun("only %d sweeps fitted into the %d s burst (at least 5 wanted)" % (len(lines), secs))
        r["rc"] = b.finish(secs + 60)
        r["temp_end_mc"], r["placement"] = b.temp_end, b.placement()
        if r["rc"] != 0:
            raise StopRun("board burst exit %s: %s" % (r["rc"], b.text()[-800:]))
        t = G4.temp_reason(b.temp_end)
        if t:
            raise StopRun(t)
        print("  c (%+.4f, %+.4f) gain %s zeros: LO %.1f dBm (mean of %d sweeps, sd %s dB), floor %.1f%s" % (
            c.real, c.imag, tuple(gain), r["lo_dbm"], len(lines), "%.2f" % r["sweep_std_db"] if r["sweep_std_db"] is not None else "-", r["floor_dbm"],
            ", FLOOR-LIMITED" if r["floor_limited"] else ""), flush=True)
        return r
    except StopRun as e:
        e.reading = r
        b.stop()
        raise
    except BaseException:
        b.stop()
        raise


def board_end_all(res):
    return B.board_end(res)


def common_result(a, step):
    d = B.common_result(a, step)
    d["cabling"] = "j2-pads-fsu, J1 50 ohm"
    d["limits"] = {"j2_limit_play_dbm": J2_LIMIT_DBM, "j2_limit_burst_dbm": J2_BURST_LIMIT_DBM, "fsu_mixer_limit_dbm": FSU_MIXER_LIMIT_DBM, "jump_margin_db": JUMP_MARGIN_DB,
                   "shortfall_db": SHORTFALL_DB, "lo_target_n_db": T.LO_TARGET_N_DB}
    d["board_id"] = a.board_id
    return d


def write_result(name, res):
    OUT.mkdir(parents=True, exist_ok=True)
    res.pop("_synced", None)
    p = OUT / ("%s.json" % name)
    p.write_text(json.dumps(res, indent=1, default=str) + "\n")
    print("->", p)
    return p


def run_cmd(a, step, body, label=None, needs_board=True):
    """The frame of every command: FSU open, StopRun handling, the board `end` on every way out (also an exception or SIGTERM), the result file."""
    res = common_result(a, step)
    fsu, stop = None, None
    try:
        fsu = G4.open_fsu(a)
        res["fsu"] = fsu.idn
        body(a, res, fsu)
    except G4.StopRun as e:
        stop = str(e)
        res["stop_reading"] = getattr(e, "reading", None)
        print("STOP:", stop, flush=True)
    except BaseException as e:  # noqa: BLE001 - recorded, then re-raised after the end step
        stop = "%s: %s" % (type(e).__name__, e)
        res["exception"] = stop
        raise
    finally:
        if fsu:
            try:
                fsu.continuous()
                fsu.close()
            except Exception as e:  # noqa: BLE001
                res["fsu_close_error"] = repr(e)
        ok_end = B.board_end(res) if needs_board else True
        res["stop"], res["end_ok"] = stop, ok_end
        write_result(step + ("_%s" % label if label else ""), res)
    return 0 if stop is None and ok_end else 1


# ---- the steps ----------------------------------------------------------------------------------------------------------------------------------
def body_options(a, res, fsu):
    opt = fsu.query("*OPT?")
    res["opt"] = opt
    res["options"] = [o.strip() for o in opt.replace('"', "").split(",") if o.strip()]
    res["evm_option"] = any(o.upper().startswith(("K70", "K72", "K73", "K74", "K76", "K82", "K83", "K84", "K91", "K93")) for o in res["options"])
    print("FSU *OPT?: %s -> EVM option %s" % (opt, "PRESENT" if res["evm_option"] else "absent: EVM comes from H1"))


def body_lo(a, res, fsu):
    B.board_setup(res, a)
    c0 = H89.stored_c0(a.board_id, a.freq_mhz)
    res["c0"] = [c0.real, c0.imag]
    pts = res["points"] = []
    prev_tone, unc0 = None, None
    for g in sorted(a.gains, key=lambda g: T.gain_db(*g)):
        c = c_for(c0, g)
        n = a.readings if g == WORK_POINT else a.record_readings
        pt = {"gain": list(g), "c": [c.real, c.imag], "gain_scale_db": T.gain_scale_db(*g)}
        pts.append(pt)
        nom = T.gain_db(*g) - (T.gain_db(*prev_tone[2]) if prev_tone else 0.0)
        ref = B.reading(fsu, a, c=c, dbfs=REF_DBFS, gain=g, pred_dbm=pep(g, c, REF_DBFS))
        pt["tone_ref"] = ref
        if prev_tone:
            j = B.gain_jump_reason(prev_tone[0], prev_tone[1], ref["tone_dbm"], nom, "reference tone")
            if j:
                raise StopRun(j)
        prev_tone = (ref["tone_dbm"], ref["floor_dbm"], g)
        fs_j2 = ref["tone_dbm"] - REF_DBFS
        pt["fs_j2_dbm"] = fs_j2
        unc = pt["uncorrected"] = lo_reading(fsu, a, 0j, g, a.sweeps)
        if unc0 is None:
            unc0 = unc["lo_dbm"]
        elif unc["lo_dbm"] > unc0 + JUMP_MARGIN_DB:
            raise StopRun("the uncorrected LO line rose by %.1f dB over the first gain (it is gain independent, 0088 C.4)" % (unc["lo_dbm"] - unc0))
        rd = pt["readings"] = []
        for _ in range(n):
            rd.append(lo_reading(fsu, a, c, g, a.sweeps))
        pt["verdict"] = lo_verdict([r["lo_dbm"] for r in rd], fs_j2, c, unc["lo_dbm"], min_readings=T.LO_TARGET_MIN_READINGS if g == WORK_POINT else 1)
        pt["floor_limited"] = any(r["floor_limited"] for r in rd)
        print("  %s: %s" % (tuple(g), pt["verdict"].get("verdict")), flush=True)
    wp = next((p for p in pts if tuple(p["gain"]) == WORK_POINT), None)
    if wp:
        v = wp["verdict"]
        res["verdict"] = v
        res["compare_0089"] = dict(LOOP_0089, fsu_suppression_db=v.get("suppression_median_db"), fsu_margin_db=v.get("margin_db"),
                                   loop_minus_fsu_suppression_db=None if v.get("suppression_median_db") is None else round(LOOP_0089["loop_suppression_db"] - v["suppression_median_db"], 2),
                                   floor_limited=wp["floor_limited"])


def product_argv(a, c):
    return ["--allow-tx", "--j2-pads-db", "%g" % a.pads_db, "--board-id", a.board_id, "--freq-mhz", "%g" % a.freq_mhz, "--dac-gain", str(WORK_POINT[0]),
            "--mixer-gain", str(WORK_POINT[1]), "--rx-lna", "6", "--rx-pga", "0", "--max-dc", "%g" % a.product_max_dc, "--start-i", "%.5f" % c.real,
            "--start-q", "%.5f" % c.imag, "--d", "%g" % a.product_d, "--target-readings", "5", "--leak-model", "0089", "--out", "hat0090/txcal_product.json"]


def body_product(a, res, fsu):
    """H2.1: tools/sx1255_txcal.py --target-readings 5 at (3,4) on the board (its own TX steps under hat_pa run --tx), the FSU watching J2 and reading the line
    before and after; the tool's verdict and the FSU's are put side by side. Refused before any step when the tool's own refusal() refuses."""
    c0 = H89.stored_c0(a.board_id, a.freq_mhz)
    c = c_for(c0, WORK_POINT)
    argv = product_argv(a, c)
    why = T.refusal(T.parse_args(argv))
    res["tool_argv"] = argv
    if why:
        res["refused_by_tool"] = why
        raise StopRun("the product tool refuses before any step: %s (change of tools/sx1255_txcal.py needed: its search box uses the old model at (3,4))" % why)
    B.sync_up()
    res["_synced"] = True
    pre = None
    if a.watch_first:
        B.board_setup(res, a)                # the board steps need txcal.sh setup (MODE 0x03) first; the tool does its own setup afterwards
        pre = lo_reading(fsu, a, c, WORK_POINT, a.sweeps)
        B.board_end(res)
    cmd = "cd work && mkdir -p hat0090 && python3 tools/sx1255_txcal.py " + " ".join(argv)
    b = B.TxBurst(command=cmd)
    sweeps = []
    try:
        fsu.setup(a.freq_mhz * 1e6, B.SWEEP[0], B.SWEEP[1], points=801, detector="POS", att=a.att, ref=B.J2_LIMIT_DBM, level_offset=a.pads_db)
        while not b.ev["done"].is_set():
            fsu.single()
            fr, y = fsu.trace()
            ov = fsu.overload()
            sweeps.append({"t": time.time(), "max_dbm": float(y.max()), "overload": ov["raw"]})
            why = G4.overload_reason(ov["raw"]) or G4.level_reason(float(y.max()))
            if why:
                raise StopRun(why)
            if len(sweeps) > 600:
                raise StopRun("the tool runs longer than about 12 minutes")
        rc = b.finish(60)
    except StopRun:
        b.stop()
        raise
    finally:
        res["j2_watch"] = {"sweeps": len(sweeps), "max_dbm": max((s["max_dbm"] for s in sweeps), default=None)}
    res["tool_rc"], res["tool_tail"] = rc, b.text()[-2500:]
    if b.result is None:
        raise StopRun("no #txcal_result from the tool (rc %s)" % rc)
    e = b.result["entry"]
    res["entry"] = e
    tgt = e.get("lo_target") or (b.result.get("run") or {}).get("lo_target")
    res["tool_verdict"] = tgt
    if rc != 0:
        raise StopRun("the tool ended with rc %s: %s" % (rc, e.get("error")))
    res["compare_0089"] = LOOP_0089
    if tgt:
        print("tool: %s" % tgt.get("verdict"), flush=True)


def body_power(a, res, fsu):
    """H2.2: CW tone AM/AM at the working point, then the mixer codes at fixed stream levels; the PC builds every file (the correction c(g) inside) and the board plays it."""
    plan = build_plan(a)
    res["plan"] = {k: plan[k] for k in ("limits", "power")}
    B.board_setup(res, a)
    c0 = H89.stored_c0(a.board_id, a.freq_mhz)
    g = WORK_POINT
    c = c_for(c0, g)
    mx = max_level_dbfs(g, c)
    res["limits"]["main"] = {"gain": list(g), "c": [c.real, c.imag], "max_level_dbfs": mx, "peak_limit_dbfs": peak_limit_dbfs(c), "file_peak_limit_dbfs": file_peak_limit_dbfs(c), "max_pred_j2_dbm": pep(g, c, mx)}
    prep, meas = tone_measure(a)
    secs = a.tone_seconds
    rows = res["rows_main"] = []
    res["rows_mixer"] = []
    res["ended"] = {}

    def one(gain, cc, level, pred):
        x = build_tone(secs, cc, level)
        p, chk = write_stream(stream_name("tone", gain, level, cc), x)
        rel = sync_file(p)
        r = play_burst(fsu, a, rel, gain, pred, prep, meas, int(math.ceil(chk["seconds"])))
        r.update({"gain": list(gain), "dbfs": level, "pred_j2_dbm": pred, "file_env_peak_dbfs": chk["env_peak_dbfs"], "fsu_mixer_dbm": fsu_mixer_dbm(r["max_dbm"], a.pads_db, a.att)})
        print("  %s %+6.2f dBFS: tone %7.2f dBm (pred %5.1f), image %7.1f, LO %7.1f, floor %7.1f, FSU mixer %.1f dBm" % (
            tuple(gain), level, r["tone_dbm"], pred, r["image_dbm"], r["lo_dbm"], r["floor_dbm"], r["fsu_mixer_dbm"]), flush=True)
        return r

    last = None
    for lv in levels_up(a.start_dbfs, mx, a.step_db):
        step = lv - last["dbfs"] if last else 0.0
        pred = next_pred(pep(g, c, lv), last["tone_dbm"] if last else None, step)
        if pred > J2_LIMIT_DBM:
            res["ended"]["main"] = "the next step could reach %.1f dBm (last %.1f dBm), above %+.0f dBm" % (pred, last["tone_dbm"] if last else float("nan"), J2_LIMIT_DBM)
            break
        r = one(g, c, lv, pred)
        why, comp = step_reasons((last["tone_dbm"], last["floor_dbm"]) if last else None, lv, r["tone_dbm"], r["floor_dbm"], step)
        rows.append(r)
        if why:
            raise StopRun(why)
        last = r
        rows, _ = p1db(rows)
        if comp or r.get("compression_db", 0.0) >= COMPRESSION_END_DB:
            r["compression_marker"] = True
            res["ended"]["main"] = ("compression: the reading fell short of the expected rise by more than %.0f dB" % SHORTFALL_DB if comp else
                                    "compression: %.1f dB below the small-signal line (limit %.0f dB)" % (r["compression_db"], COMPRESSION_END_DB))
            break
    rows, res["p1db_main_dbm"] = p1db(rows)
    # mixer codes at fixed levels; the reading of the previous code at the same level (the main sweep for code 5) is the basis of the first step of a code
    prev_m, prev_rows = WORK_POINT[1], {round(r["dbfs"], 2): r for r in rows}
    for m in a.mixer_codes:
        gm = (WORK_POINT[0], m)
        cm = c_for(c0, gm)
        lim = max_level_dbfs(gm, cm)
        last_in_code = None
        for lv in a.mixer_levels:
            if lim is None or lv > lim:
                res["ended"]["mixer_%d" % m] = "level %+.1f dBFS above the limit %.2f for code %d" % (lv, lim if lim is not None else float("nan"), m)
                break
            if last_in_code:
                basis, step, step_pred = last_in_code, lv - last_in_code["dbfs"], lv - last_in_code["dbfs"]
            else:
                basis = prev_rows.get(round(lv, 2))
                step, step_pred = (m - prev_m) * T.MIXER_STEP_DB, (m - prev_m) * T.MIXER_STEP_BEYOND_DB      # expected 2 dB per code, predicted 2.5 dB (margin)
            pred = next_pred(pep(gm, cm, lv), basis["tone_dbm"] if basis else None, step_pred)
            if pred > J2_LIMIT_DBM:
                res["ended"]["mixer_%d" % m] = "the next step could reach %.1f dBm (basis %s), above %+.0f dBm" % (pred, basis["tone_dbm"] if basis else "model", J2_LIMIT_DBM)
                break
            r = one(gm, cm, lv, pred)
            why, comp = step_reasons((basis["tone_dbm"], basis["floor_dbm"]) if basis else None, lv, r["tone_dbm"], r["floor_dbm"], step)
            res["rows_mixer"].append(r)
            if why:
                raise StopRun(why)
            last_in_code = r
            if comp:
                r["compression_marker"] = True
                res["ended"]["mixer_%d" % m] = "compression: the reading fell short of the expected rise by more than %.0f dB" % SHORTFALL_DB
                break
        got = {round(r["dbfs"], 2): r for r in res["rows_mixer"] if tuple(r["gain"]) == gm}
        if got:
            prev_m, prev_rows = m, got
    for m in a.mixer_codes:                                           # compression of each code's own rows against its first reading's small-signal line
        sel = [r for r in res["rows_mixer"] if r["gain"][1] == m]
        if len(sel) >= 3:
            p1db(sel)
    allr = rows + res["rows_mixer"]
    top = max(allr, key=lambda r: r["max_dbm"]) if allr else None
    res["summary"] = {"max_j2_dbm": top["max_dbm"] if top else None, "max_j2_at": [top["gain"], top["dbfs"]] if top else None,
                      "max_fsu_mixer_dbm": max((r["fsu_mixer_dbm"] for r in allr), default=None), "p1db_main_dbm": res["p1db_main_dbm"],
                      "compression_marked": [[r["gain"], r["dbfs"]] for r in allr if r.get("compression_marker")],
                      "max_level_justification": "highest stream level used at (3,4) = %.2f dBFS: %s" % (mx, "the file peak limit (clip rule and the board's 0 dBFS envelope check) before the J2 limit" if mx >= file_peak_limit_dbfs(c) - 0.002 else "the J2 limit"),
                      "ended": res["ended"]}
    print("power: max J2 %s, P1dB %s, ended %s" % (res["summary"]["max_j2_dbm"], res["p1db_main_dbm"], res["ended"]), flush=True)


def acp_measure(a):
    def prep(fsu):
        fsu.setup(a.freq_mhz * 1e6, ACP_SPAN, ACP_RBW, points=801, detector="RMS", att=a.att, ref=J2_LIMIT_DBM, level_offset=a.pads_db, mode="AVER", count=a.acp_sweeps)
        fsu.send("SENS:AVER:TYPE LIN")

    def meas(fsu, b, t_play):
        fsu.single()
        fr, y = fsu.trace()
        ov = checked(fsu, a, y)
        c = a.freq_mhz * 1e6
        t = acp_table(fr, y, ACP_RBW, c, n_avg=a.acp_sweeps)
        t["obw99_hz"] = obw_hz(fr, y, c, t["noise_dbm_per_bin"])
        t.update({"overload": ov, "max_dbm": float(y.max()), "sweeps": a.acp_sweeps, "rbw_hz": ACP_RBW, "span_hz": ACP_SPAN})
        return t
    return prep, meas


def spur_measure(a, channel_dbm):
    def prep(fsu):
        fsu.setup(a.freq_mhz * 1e6, WIDE_SPAN, WIDE_RBW, points=801, detector="POS", att=a.att, ref=J2_LIMIT_DBM, level_offset=a.pads_db)

    def meas(fsu, b, t_play):
        c = a.freq_mhz * 1e6
        fsu.single()
        fr, y = fsu.trace()
        ov = fsu.overload()["raw"]
        r = {"wide": spurs(fr, y, c, channel_dbm), "wide_overload": ov, "wide_rbw_hz": WIDE_RBW, "wide_span_hz": WIDE_SPAN}
        if ov:
            raise StopRun(G4.overload_reason(ov))
        for n in (2, 3):
            fsu.setup(n * c, HARM_SPAN, HARM_RBW, points=401, detector="POS", att=a.att, ref=J2_LIMIT_DBM, level_offset=a.pads_db)
            fsu.single()
            fh, yh = fsu.trace()
            ovh = fsu.overload()["raw"]
            if ovh:
                raise StopRun(G4.overload_reason(ovh))
            hm = G4.harmonic_dbm(fh, yh, n * c, width=HARM_SPAN / 2)
            r["harm%d_dbm" % n] = hm
            r["harm%d_dbc" % n] = None if channel_dbm is None else hm - channel_dbm
        return r
    return prep, meas


def body_spectrum(a, res, fsu):
    plan = build_plan(a)
    res["plan"] = {k: plan[k] for k in ("limits", "spectrum")}
    B.board_setup(res, a)
    c0 = H89.stored_c0(a.board_id, a.freq_mhz)
    pts = parse_points(a.levels) if a.levels else None
    if pts is None:
        pj = OUT / "power.json"
        src = a.power_json or (pj if pj.exists() else None)
        if src is None:
            raise StopRun("no --levels and no power.json: run `power` first or give --levels")
        power = json.loads(open(src).read())
        pts = [(g, l) for g, l, _ in suggest_spectrum_points(power)]
        res["levels_from"] = str(src)
    res["points"] = []
    for gain, lv in pts:
        c = c_for(c0, gain)
        top = max_level_dbfs(gain, c)
        if top is None or lv > top + 1e-6:
            raise StopRun("level %+.2f dBFS at %s is above the limit (%.2f dBFS): refused" % (lv, gain, top if top is not None else float("nan")))
        pt = {"gain": list(gain), "dbfs": lv, "c": [c.real, c.imag], "pred_j2_dbm": pep(gain, c, lv)}
        res["points"].append(pt)
        x = build_qam64_stream(a.qam_seconds, c=c, peak_dbfs=lv, seed=a.seed)
        p, chk = write_stream(stream_name("qam64", gain, lv, c), x)
        rel = sync_file(p)
        pt["file"] = {"name": p.name, "env_peak_dbfs": chk["env_peak_dbfs"], "mean_dbfs": chk["mean_dbfs"], "papr_db": chk["env_peak_dbfs"] - chk["mean_dbfs"], "seconds": chk["seconds"]}
        pred = max(pep(gain, c, chk["env_peak_dbfs"]), pt["pred_j2_dbm"])
        pt["pred_j2_dbm"] = pred
        secs = int(math.ceil(chk["seconds"]))
        prep, meas = acp_measure(a)
        acp = pt["acp"] = play_burst(fsu, a, rel, gain, pred, prep, meas, secs)
        print("  %s %+.2f dBFS: channel %.1f dBm, OBW99 %.1f kHz, ACPR %s" % (tuple(gain), lv, acp["channel_dbm"], acp["obw99_hz"] / 1e3,
              ", ".join("%+d: %.1f" % (r["offset_khz"], r["dbc"]) for r in acp["rows"] if r["dbc"] is not None)), flush=True)
        prep, meas = spur_measure(a, acp["channel_dbm"])
        pt["spurs"] = play_burst(fsu, a, rel, gain, pred, prep, meas, secs)
        xt = build_tone(a.tone_seconds, c, lv)
        pt_tone, chk_t = write_stream(stream_name("tone", gain, lv, c), xt)
        rel_t = sync_file(pt_tone)
        prep, meas = tone_measure(a)
        pt["tone"] = play_burst(fsu, a, rel_t, gain, max(pep(gain, c, chk_t["env_peak_dbfs"]), 0.0), prep, meas, int(math.ceil(chk_t["seconds"])))
        pt["image_dbc"] = pt["tone"]["image_dbm"] - pt["tone"]["tone_dbm"]
        pt["lo_dbc_to_tone"] = pt["tone"]["lo_dbm"] - pt["tone"]["tone_dbm"]
        print("    harmonics 860 / 1290 MHz: %s / %s dBc, tone image %.1f dBc, LO %.1f dBc" % (
            pt["spurs"].get("harm2_dbc"), pt["spurs"].get("harm3_dbc"), pt["image_dbc"], pt["lo_dbc_to_tone"]), flush=True)


STEPS = {"options": body_options, "lo": body_lo, "product": body_product, "power": body_power, "spectrum": body_spectrum}


def floats(text):
    return [float(x) for x in text.split(",")]


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_0090_fsu", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan",) + tuple(STEPS))
    ap.add_argument("--pads-db", type=float, required=True, help="attenuation between J2 and the FSU (the FSU level offset)")
    ap.add_argument("--pads-watt", type=float, required=True, help="power rating of the pads in W (at least 1)")
    ap.add_argument("--fsu-att-db", "--att", dest="att", type=float, default=20.0, help="FSU RF input attenuation, dB (refused below 20)")
    ap.add_argument("--ip", default="192.168.10.10")
    ap.add_argument("--board-id", default=BOARD_ID)
    ap.add_argument("--label", default=None)
    ap.add_argument("--freq-mhz", type=float, default=F_MHZ)
    ap.add_argument("--cabling-confirmed", action="store_true", help="the owner has cabled J2 -> pads -> FSU and J1 terminated (every command except plan)")
    ap.add_argument("--swap-slots", action="store_true")
    ap.add_argument("--gains", default="3,4 3,0 3,2 0,0", help="lo: 'dac,mixer ...' (run in increasing order of gain)")
    ap.add_argument("--readings", type=int, default=5, help="lo: readings at (3,4), at least 5")
    ap.add_argument("--record-readings", type=int, default=3, help="lo: readings at the other gains (for the record)")
    ap.add_argument("--sweeps", type=int, default=8, help="lo: FSU sweeps per reading (5..10), averaged in linear power")
    ap.add_argument("--product-max-dc", type=float, default=0.2)   # with --leak-model 0089: +7.9 dBm worst case at (3,4); c(3,4) is about 0.08 per component
    ap.add_argument("--product-d", type=float, default=0.02)
    ap.add_argument("--watch-first", action="store_true", help="product: one FSU reading of the line before the tool runs")
    ap.add_argument("--start-dbfs", type=float, default=-30.0, help="power: first stream level")
    ap.add_argument("--step-db", type=float, default=3.0, help="power: level step, at most 3 dB")
    ap.add_argument("--mixer-codes", default="5 6 7")
    ap.add_argument("--mixer-levels", default="-9,-6,-3", help="power: the fixed stream levels of the mixer-code sweep (ascending)")
    ap.add_argument("--tone-seconds", type=int, default=5)
    ap.add_argument("--levels", default=None, help="spectrum: 'dac,mixer@dBFS ...' (peak level of the stream); default from --power-json")
    ap.add_argument("--power-json", default=None)
    ap.add_argument("--qam-seconds", type=int, default=8)
    ap.add_argument("--acp-sweeps", type=int, default=10)
    ap.add_argument("--seed", type=int, default=1)
    return ap


def parse(argv=None):
    a = build_parser().parse_args(argv)
    a.gains = B.parse_pairs(a.gains)
    a.mixer_codes = [int(x) for x in a.mixer_codes.split()]
    a.mixer_levels = floats(a.mixer_levels)
    if a.mixer_levels != sorted(a.mixer_levels):
        raise SystemExit("--mixer-levels must be ascending")
    if any(m < 5 or m > 15 for m in a.mixer_codes):
        raise SystemExit("--mixer-codes: 5..15 (the codes up to 4 are the main sweep)")
    if not 5 <= a.sweeps <= 10:
        raise SystemExit("--sweeps 5..10")
    if a.readings < T.LO_TARGET_MIN_READINGS and a.step == "lo":
        raise SystemExit("--readings: at least %d at the working point" % T.LO_TARGET_MIN_READINGS)
    if a.step_db > 3.0 or a.step_db <= 0:
        raise SystemExit("--step-db: at most 3 dB")
    if not 3 <= a.tone_seconds <= 9 or not 6 <= a.qam_seconds <= 10:
        raise SystemExit("--tone-seconds 3..9, --qam-seconds 6..10 (a burst is at most 10 s)")
    for g in a.gains:
        T.txfe1_value(*g)
    check_cabling(a.pads_db, a.pads_watt, a.att)
    if a.step != "plan" and not a.cabling_confirmed:
        raise SystemExit("--cabling-confirmed is required: the owner confirms J2 -> pads (>= 20 dB, >= 1 W) -> FSU, J1 terminated 50 ohm")
    return a


def main(argv=None):
    a = parse(argv)
    if a.step == "plan":
        plan = build_plan(a)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "plan_h2.json").write_text(json.dumps(plan, indent=1, default=str) + "\n")
        print_plan(plan)
        print("->", OUT / "plan_h2.json")
        return 0
    build_plan(a)                                                  # the limits before the first step (refusals)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("SIGTERM")))
    return run_cmd(a, a.step, STEPS[a.step], a.label, needs_board=a.step != "options")


if __name__ == "__main__":
    sys.exit(main())
