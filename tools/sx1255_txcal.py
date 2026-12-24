#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""SX1255 TX LO / DC calibration through the chip's own RF loopback (task 0088 item C.5; the product method, no FSU). Runs ON THE BOARD as klaus.

    python3 tools/sx1255_txcal.py --allow-tx --j2-pads-db 20 --board-id ID [--freq-mhz 430] [--dac-gain 0 --mixer-gain 0] [--out FILE]
    python3 tools/sx1255_txcal.py --fake [--seed 1] [...]              the same search on a simulated chip (no hardware; pytest, demonstration)

Method (docs/hardware/sx1255-tx-calibration.md section 3): the TX LO sits OFFSET_HZ (+20 kHz, `--tx-offset-hz`) above the RX LO (the TX LO
stays on the wanted frequency, the RX LO moves down), `rf_loopback_en` is on with GPIO22 high (VBAT3 on) and the TX bits set, so the TX LO
leakage and any constant (I, Q) added to the TX stream appear together as ONE line at +offset in the RX baseband (the "slot-phase detector 1"
of docs/hardware/sx1255-interface.md section 6, step 3). Its complex amplitude L(c) is affine in the added offset c = I + jQ:
L(c) = L0 + gI * I + gQ * Q. One capture holds three states (c, c + dI, c + j dQ) back to back (distinct lengths, repeated); a matched
single-bin DFT per state gives r0, r1, r2 in a common phase reference, so gI = (r1 - r0)/dI, gQ = (r2 - r0)/dQ and the offset that nulls the
line solves a real 2 x 2 system in closed form. 2-3 iterations absorb the DAC's non-linearity; a last capture (c_final, 0) gives the residual
relative to the uncorrected leakage in the same capture.
Sign (a checked parameter, `--expect-sign`, default +1): with the RX slots in order (group 3: tone sign right) a line above the RX LO is at a
positive baseband frequency, so the leakage must be at +offset; at -offset (or less than 10 dB above the noise) the tool stops with an error.
The carrier step is XOSC / 2^20 and the sample rate XOSC / 256, so the beat is exactly (word_tx - word_rx) / 4096 cycles per sample whatever
the crystal's true frequency (546 words = 19 995 Hz at 38.4 MHz).

Safety (task 0084 / 0087 rules): refuses without --allow-tx (exit 2) unless --fake; refuses --j2-pads-db below 20 (J2 -> at least 20 dB ->
FSU or 50 ohm: the owner confirms); refuses a gain whose worst-case J2 level (group 4b model, every offset up to --max-dc adding in phase to
the leakage) exceeds +10 dBm; the PA control only through tools/hat_pa.py: the TX bits are set only in the child `_child`, which runs only as
the child of `hat_pa.py run --tx` (pinctrl evidence GPIO22 high, GPIO23 low; parent check) and turns the TX bits, the loopback bit and TXFE1
off on every way out; the parent then runs `hat_pa.py safe` and reads `hat_pa.py status` (row 1). The ID EEPROM is never touched.
Output: one JSON line `#txcal_result {...}` on stdout, --out FILE, and with --store the per-board file (same format as bench/hat_txcal.py).
Placement: this tool and the SPI access on the bookkeeping cores 0-1 (SCHED_OTHER), i2s_play on core 2 SCHED_FIFO 80, i2s_rec on core 3
SCHED_FIFO 80 (as group 4); nothing here is a timing number except the wall time of the calibration.
"""
import argparse
import json
import math
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).resolve().parent
for _p in (TOOLS, TOOLS / "raspi-board" / "hat0088", TOOLS / "raspi-board" / "hat0084"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import sx1255_ctl as CTL  # noqa: E402
import txcal_stream as S  # noqa: E402

# ---- limits model (group 4b, analysis/results/hat_bringup_0084/report.md) ----------------------------------------------------------------------
FS_TONE_DBM_LOWEST = -0.34        # J2 = -0.34 dBm + 1.000 x stream dBFS at TXFE1 0x00
LEAK_DBM_LOWEST = -2.8            # LO leakage at J2 at TXFE1 0x00, independent of the stream
LEAK_AMP_FS = 10 ** ((LEAK_DBM_LOWEST - FS_TONE_DBM_LOWEST) / 20)    # 0.753: the leakage as an offset in full-scale units at that gain
J2_LIMIT_DBM = 10.0
DAC_STEP_DB = 3.0                 # tx_dac_gain, SX1255 p. 34
MIXER_STEP_DB = 2.0               # tx_mixer_gain "about 2 dB", p. 34
JUMP_MARGIN_DB = 2.0              # a step may rise by its nominal size + 2 dB (group 4b: 3 dB step, more than 5 dB stops)
MIN_PADS_DB = 20.0
MAX_DC_FS = S.MAX_DC_FS
TEMP_STOP_MC = 75000
# ---- task 0089: the measured model of task 0088 C.4 (gainsweep.json), J2 -> 40 dB -> J1, no FSU ----------------------------------------------------
LEAK_DBM_MEAS = -3.1              # LO leakage at J2, independent of the TX gain (dac 0..3, mixer 0..4: -3.05 .. -3.24 dBm)
# TX gain above TXFE1 0x00 from the tone of gainsweep.json (used to SCALE the correction, c(g) = c0 10^(-(g - g0)/20)):
GAIN_MEAS_DB = {(0, 0): 0.0, (1, 0): 2.87, (2, 0): 5.93, (3, 0): 8.88, (3, 1): 10.09, (3, 2): 12.47, (3, 3): 14.39, (3, 4): 16.30}
MIXER_STEPS_MEAS_DB = (1.2, 2.4, 1.9, 1.9)   # tx_mixer_gain 0->1 .. 3->4 (rounded, report C.4); used for the LIMIT prediction
MIXER_STEP_BEYOND_DB = 2.5        # codes above 4 are not measured: nominal 2 dB + 0.5 dB margin per code (limit prediction only)
J2_J1_PADS_DB = 40.0              # the cabling of task 0089 (nominal; group 4c implied 40.7 dB: the limit uses the nominal, smaller value)
J1_LIMIT_DBM = -30.0              # => J2 at most +10 dBm with 40 dB of pads (= J2_LIMIT_DBM)
# Task 0090 H2 (the FSU at J2 through >= 20 dB / 1 W pads, J1 terminated; NOT the loop cabling): the J2 limit may be raised up to this value, and
# only by the PC driver's explicit --fsu-cabling (the owner confirmed that cabling). Reason (docs/hardware/hat-datasheet-notes.md sections 2, 5):
# the planning bound of U4 + FL1 is +25 dBm at J2; +22 dBm keeps 3 dB to it and is above the lower P1dB reading at J2 (+19.2 dBm), so the
# compression can be seen; into 20 dB pads that is 1.6 mW at the FSU input and 0.16 W in the pads (rated >= 1 W); with 20 dB FSU input
# attenuation the FSU mixer sees at most -18 dBm.
J2_FSU_LIMIT_DBM = 22.0
# ---- task 0089 C.4: the absolute target of the product calibration (owner, 2026-12-08) ---------------------------------------------------------
LO_TARGET_N_DB = 35.0             # residual LO at least N dB below the mean 64-QAM signal at the stream's peak limit; N from B.1
                                  # (analysis/results/lo_effect_0089/summary.md: 64-QAM 5/6 penalty 0.1 dB at 35.1 dB AWGN, 35.3 dB ALPINE)
LO_TARGET_MIN_READINGS = 5        # the target is judged on the median of at least 5 verify readings
PAPR_64QAM_DB = 7.3               # CLAUDE.md, PRBS at alpha 0.2: mean = peak limit - 7.3 dB


def gain_limit_db(dac, mixer):
    """TX gain above TXFE1 0x00 for the LIMIT prediction (task 0089): 3 dB per dac code, the measured mixer steps 1.2 / 2.4 / 1.9 / 1.9 dB for
    codes 1-4, 2.5 dB per code beyond (nominal 2 dB + margin)."""
    txfe1_value(dac, mixer)
    m = sum(MIXER_STEPS_MEAS_DB[:min(mixer, 4)]) + MIXER_STEP_BEYOND_DB * max(mixer - 4, 0)
    return DAC_STEP_DB * dac + m


def gain_scale_db(dac, mixer):
    """TX gain above TXFE1 0x00 for the SCALING of the correction: the measured tone steps of gainsweep.json; codes not measured: dac 3.0 dB per
    code (0088) plus the measured mixer steps, beyond mixer 4 the nominal 2 dB (no margin: a scaling, not a limit). The C.5 run replaces them."""
    txfe1_value(dac, mixer)
    if (dac, mixer) in GAIN_MEAS_DB:
        return GAIN_MEAS_DB[(dac, mixer)]
    base = GAIN_MEAS_DB.get((dac, 0), DAC_STEP_DB * dac)
    return base + GAIN_MEAS_DB[(3, min(mixer, 4))] - GAIN_MEAS_DB[(3, 0)] + MIXER_STEP_DB * max(mixer - 4, 0)


def scale_correction(c0, g_db, g0_db=0.0):
    """c(g) = c0 x 10^(-(g - g0)/20) (task 0088 C.4: the leakage enters after the gain stages)."""
    return complex(c0) * 10 ** (-(g_db - g0_db) / 20.0)


def predict_j2_pep_dbm(dac, mixer, c=0j, tone_dbfs=None, n_tones=0, iq_gain_db=0.0, word_format_worst=False, excess_db=0.0):
    """Task 0089 limit model: the peak envelope power at J2 (the amplitudes of every line added in phase; stricter than the strongest line of
    predict_j2_dbm). LO line = the measured leakage (-3.1 dBm, gain independent; scaled with the gain above mixer 4, not measured there) plus the
    offset's line |c| x full scale, in phase; each of n_tones tones at tone_dbfs (x 10^(|g|/40) for an I/Q gain imbalance). word_format_worst: an
    offset with a negative component is taken as sqrt(2) FS (what an offset-binary DAC word would make of a small negative two's-complement
    value; task 0089 Q15a). excess_db: the measured excess of the run over the model so far (the jump rule allows up to 2 dB)."""
    g = gain_limit_db(dac, mixer)
    fs_amp = 10 ** ((FS_TONE_DBM_LOWEST + g) / 20)
    leak = 10 ** ((LEAK_DBM_MEAS + MIXER_STEP_BEYOND_DB * max(mixer - 4, 0)) / 20)
    cabs = abs(complex(c))
    if word_format_worst and (complex(c).real < 0 or complex(c).imag < 0):
        cabs = max(cabs, math.sqrt(2))
    tones = n_tones * S.tone_amp(tone_dbfs) * 10 ** (abs(iq_gain_db) / 40) if tone_dbfs is not None else 0.0
    return 20 * math.log10(leak + cabs * fs_amp + tones * fs_amp) + max(excess_db, 0.0)


def j1_limit_reason(pred_j2_dbm, pads_db=J2_J1_PADS_DB, limit=J1_LIMIT_DBM):
    """J1 = J2 - pads must stay at or below -30 dBm."""
    j1 = pred_j2_dbm - pads_db
    return None if j1 <= limit else "predicted %.1f dBm at J1 (J2 %.1f dBm - %.0f dB of pads) is above the limit %+.0f dBm" % (j1, pred_j2_dbm, pads_db, limit)


# ---- loopback method ---------------------------------------------------------------------------------------------------------------------------
RATE = S.RATE
DECIMATION = 256                  # 38.4 MHz / 150 kS/s (init-rx-b2: mant 8, n 5)
XOSC_HZ = 38.4e6
DEFAULT_OFFSET_HZ = 20000.0
SIGN_DECIDE_DB = 10.0
RX_CLIP_FS = 0.98
BLOCK = 150                       # 1 ms blocks for the pattern alignment
GUARD_BLOCKS = 4                  # blocks dropped at every state change (the chip's interpolator / decimator settle)
SEG_S = (0.12, 0.06, 0.09)        # state lengths (distinct: the alignment is unique); 0.27 s period
VERIFY_S = (0.18, 0.09)           # (c_final, 0)
CAPTURE_PERIODS = 3
SKIP_SAMPLES = 1024               # the capture's start transient (as g3_analyse.py)
STEP_SNR = 10.0                   # each probe step must be 10 x its standard error
D_MIN = 0.005
D0 = 0.1
TOL_FS = 0.002                    # converged when the correction moves less than this (about 1/4 of an 8-bit LSB)
MODE_BITS = {"tx-driver": 0x0F, "tx-only": 0x07}     # ref + rx + tx_enable (+ driver_enable)
LNA_CODES = range(1, 7)           # RXFE1.rx_lna_gain 1 = 0 dB (max) .. 6 = -48 dB
PGA_CODES = range(0, 16)          # RXFE1.rx_pga_gain 0 = lowest .. 15


class TxcalError(Exception):
    """The calibration cannot go on (no line, wrong sign, clipping, a singular step): the TX is turned off, the result says why."""


# ---- pure functions ----------------------------------------------------------------------------------------------------------------------------
def gain_db(dac, mixer):
    """TX gain above TXFE1 0x00 (datasheet steps)."""
    return DAC_STEP_DB * dac + MIXER_STEP_DB * mixer


def txfe1_value(dac, mixer):
    if not (0 <= dac <= 3 and 0 <= mixer <= 15):
        raise ValueError("tx_dac_gain 0..3 (4..7 are test modes), tx_mixer_gain 0..15; got %r, %r" % (dac, mixer))
    return (dac << 4) | mixer


def rxfe1_value(lna, pga):
    if lna not in LNA_CODES or pga not in PGA_CODES:
        raise ValueError("rx_lna_gain 1..6, rx_pga_gain 0..15; got %r, %r" % (lna, pga))
    return (lna << 5) | (pga << 1)          # rx_zin_200 = 0 (50 ohm, as init-rx-b2)


def predict_j2_dbm(dac, mixer, i_dc=0.0, q_dc=0.0, tone_dbfs=None, leak_amp_fs=LEAK_AMP_FS):
    """Worst-case strongest line at J2: the full-scale level of the gain step plus the larger of (offset + leakage, both in phase) and the tone.
    The leakage is assumed to scale with the gain (the worst case until a measurement says otherwise)."""
    lo = abs(complex(i_dc, q_dc)) + leak_amp_fs
    tone = S.tone_amp(tone_dbfs)
    return FS_TONE_DBM_LOWEST + gain_db(dac, mixer) + 20 * math.log10(max(lo, tone, 1e-12))


def limit_reason(pred_dbm, limit=J2_LIMIT_DBM):
    return None if pred_dbm <= limit else "predicted %.1f dBm at J2 is above the limit %+.0f dBm" % (pred_dbm, limit)


def search_box_reason(dac, mixer, max_dc, leak_amp_fs=LEAK_AMP_FS, leak_model="0088"):
    """Before the first step: every offset the search may write (each component up to max_dc) must keep J2 below the limit.
    leak_model "0088": the 0088 C.4 model (the leakage scaling with the gain: conservative, the default); "0089" (task 0090): the 0089 model
    predict_j2_pep_dbm (the leakage measured at -3.1 dBm independent of the gain for dac 0..3 / mixer 0..4, scaled beyond mixer 4), the whole box
    in phase with it."""
    if not 0 < max_dc <= MAX_DC_FS:
        return "--max-dc must be in (0, %.1f]" % MAX_DC_FS
    if leak_model == "0089":
        return limit_reason(predict_j2_pep_dbm(dac, mixer, complex(max_dc, max_dc), None, 0))
    return limit_reason(predict_j2_dbm(dac, mixer, max_dc, max_dc, None, leak_amp_fs))


def carrier_words(freq_hz, offset_hz, xosc_hz=XOSC_HZ):
    """TX LO on freq, RX LO offset_hz below it (the words sx1255_ctl's freq command writes). Returns the words, the actual offset and the beat in
    cycles per sample at the RX rate (exact: (word_tx - word_rx) * DECIMATION / 2^20)."""
    wt = round(freq_hz * 2 ** 20 / xosc_hz)
    wr = round((freq_hz - offset_hz) * 2 ** 20 / xosc_hz)
    dw = wt - wr
    return {"word_tx": wt, "word_rx": wr, "delta_words": dw, "offset_hz": dw * xosc_hz / 2 ** 20, "f_cyc": dw * DECIMATION / 2 ** 20,
            "rx_mhz": (freq_hz - offset_hz) / 1e6, "tx_mhz": freq_hz / 1e6}


def bin_phasor(x, f_cyc):
    """Matched single-bin DFT: mean of x[n] exp(-j 2 pi f n), n counted from the capture start."""
    n = np.arange(len(x))
    return complex(np.mean(x * np.exp(-2j * np.pi * f_cyc * n)))


def db(v):
    return 20 * math.log10(max(abs(v), 1e-15))


def noise_bin(x, f_cyc, k=8):
    """RMS of single-bin DFTs at k frequencies 1.5-5 kHz away from +-f (no line expected there): the noise of one bin, amplitude."""
    pw = []
    for m in range(k):
        df = (0.01 + 0.0035 * m) * (1 if m % 2 else -1)
        pw.append(abs(bin_phasor(x, f_cyc + df)) ** 2)
    return math.sqrt(float(np.mean(pw)))


def sign_check(x, f_cyc, expect_sign=+1):
    """The leakage line must be at expect_sign * f and SIGN_DECIDE_DB above both the noise and its mirror; otherwise TxcalError."""
    x = x - x.mean()
    lp, lm, nz = db(bin_phasor(x, f_cyc)), db(bin_phasor(x, -f_cyc)), db(noise_bin(x, f_cyc))
    out = {"plus_dbfs": lp, "minus_dbfs": lm, "noise_dbfs": nz}
    if max(lp, lm) - nz < SIGN_DECIDE_DB:
        raise TxcalError("no line: +f %.1f / -f %.1f dBFS, noise %.1f dBFS (loop off, RX gain too low, or the TX not on)" % (lp, lm, nz))
    sign = +1 if lp - lm >= SIGN_DECIDE_DB else (-1 if lm - lp >= SIGN_DECIDE_DB else 0)
    out["sign"] = sign
    if sign != expect_sign:
        raise TxcalError("the leakage line is at sign %+d (expected %+d): +f %.1f, -f %.1f dBFS (RX slots swapped or the offset reversed)" % (sign, expect_sign, lp, lm))
    return out


def fit_pattern(x, f_cyc, lens, block=BLOCK, guard=GUARD_BLOCKS):
    """Align a capture with the repeated piecewise-constant pattern (state lengths `lens` in samples, multiples of `block`, distinct) and return
    the complex line amplitude of every state (common phase reference), its standard error, and the drift of state 0 over the repetitions."""
    if any(l % block for l in lens):
        raise ValueError("state lengths must be multiples of the block")
    x = np.asarray(x) - np.mean(x)
    y = x * np.exp(-2j * np.pi * f_cyc * np.arange(len(x)))
    nb = len(y) // block
    z = y[:nb * block].reshape(nb, block).mean(axis=1)
    lb = [l // block for l in lens]
    period = sum(lb)
    if nb < 2 * period:
        raise TxcalError("capture of %d blocks shorter than two pattern periods (%d)" % (nb, 2 * period))
    state = np.concatenate([np.full(n, k) for k, n in enumerate(lb)])
    within = np.concatenate([np.arange(n) for n in lb])
    ok_pos = np.concatenate([(np.arange(n) >= guard) & (np.arange(n) < n - guard) for n in lb])
    if not all((w >= 1 for w in [int(ok_pos[state == k].sum()) for k in range(len(lb))])):
        raise ValueError("a state is shorter than two guards")
    best = None
    b = np.arange(nb)
    for s in range(period):
        pos = (b + s) % period
        st, ok = state[pos], ok_pos[pos]
        res, cnt = 0.0, 0
        for k in range(len(lb)):
            v = z[ok & (st == k)]
            res += float(np.sum(np.abs(v - v.mean()) ** 2))
            cnt += len(v)
        res /= max(cnt, 1)
        if best is None or res < best[0]:
            best = (res, s)
    s = best[1]
    pos = (b + s) % period
    st, ok = state[pos], ok_pos[pos]
    occ = (b + s) // period
    ph, se = [], []
    for k in range(len(lb)):
        v = z[ok & (st == k)]
        ph.append(complex(v.mean()))
        se.append(float(np.std(v) / math.sqrt(len(v))) if len(v) > 1 else float("inf"))
    sel0 = ok & (st == 0)
    occ_means = [complex(z[sel0 & (occ == o)].mean()) for o in np.unique(occ[sel0]) if np.sum(sel0 & (occ == o)) >= 3]
    drift = max((abs(m - ph[0]) for m in occ_means), default=0.0)
    return {"shift_blocks": int(s), "phasors": ph, "stderr": se, "residual_rms": math.sqrt(best[0]), "drift": float(drift),
            "drift_db_rel": db(drift) - db(ph[0]) if abs(ph[0]) > 0 else None, "periods": len(occ_means), "within": int(within[0])}


def solve_step(r0, r1, r2, d_i, d_q):
    """Closed form: L(c + (u, v)) = r0 + gI u + gQ v with gI = (r1 - r0)/d_i, gQ = (r2 - r0)/d_q; the (u, v) with L = 0."""
    gi, gq = (r1 - r0) / d_i, (r2 - r0) / d_q
    m = np.array([[gi.real, gq.real], [gi.imag, gq.imag]])
    det = float(np.linalg.det(m))
    scale = abs(gi) * abs(gq)
    if scale == 0 or abs(det) < 1e-3 * scale:
        raise TxcalError("singular step: gI %s, gQ %s (the I and Q responses are parallel)" % (gi, gq))
    u, v = np.linalg.solve(m, [-r0.real, -r0.imag])
    return complex(u, v), gi, gq


def seg_lengths(secs):
    return [int(round(s * RATE / BLOCK)) * BLOCK for s in secs]


def loop_search(backend, f_cyc, c0=0j, d0=D0, iterations=3, tol=TOL_FS, expect_sign=+1, max_dc=MAX_DC_FS, log=print, verify_repeats=1):
    """The product search on a backend with capture(states, lens, capture_s) -> complex samples. Returns the result dict (no exception for an
    infeasible correction: feasible False and the reason)."""
    t0 = time.time()
    lens = seg_lengths(SEG_S)
    cap_s = CAPTURE_PERIODS * sum(lens) / RATE + SKIP_SAMPLES / RATE + 0.01
    c, d = complex(c0), float(d0)
    steps, res = [], {"converged": False, "feasible": True, "stop_reason": None, "sign": None}
    for it in range(iterations):
        si = -1.0 if c.real + d > max_dc else 1.0
        sq = -1.0 if c.imag + d > max_dc else 1.0
        states = [c, c + si * d, c + 1j * sq * d]
        x = backend.capture(states, lens, cap_s)[SKIP_SAMPLES:]
        peak = float(np.max(np.abs(np.r_[x.real, x.imag])))
        if peak >= RX_CLIP_FS:
            raise TxcalError("RX clipped (peak %.3f FS): lower the RX gain" % peak)
        if it == 0:
            res["sign"] = sign_check(x, f_cyc, expect_sign)
        fit = fit_pattern(x, f_cyc, lens)
        r0, r1, r2 = fit["phasors"]
        for k, r in ((1, r1), (2, r2)):
            if abs(r - r0) < STEP_SNR * max(fit["stderr"][0], fit["stderr"][k]):
                raise TxcalError("probe step %d only %.1f x its standard error: d = %.4f too small for this loop level" % (k, abs(r - r0) / max(fit["stderr"][k], 1e-30), d))
        delta, gi, gq = solve_step(r0, r1, r2, si * d, sq * d)
        cn = c + delta
        step = {"iteration": it + 1, "c": [c.real, c.imag], "d": d, "r_dbfs": [db(r0), db(r1), db(r2)], "stderr_dbfs": db(fit["stderr"][0]),
                "gI_dbfs_per_fs": db(gi), "gQ_dbfs_per_fs": db(gq), "gQ_over_gI_deg": math.degrees(np.angle(gq / gi)), "delta": [delta.real, delta.imag],
                "c_new": [cn.real, cn.imag], "drift_db_rel": fit["drift_db_rel"], "periods": fit["periods"], "peak_fs": peak}
        steps.append(step)
        log("  step %d: c (%+.4f, %+.4f) line %.1f dBFS, |gI| %.1f dB, gQ/gI %+.1f deg -> delta (%+.4f, %+.4f)" % (
            it + 1, c.real, c.imag, db(r0), db(gi), step["gQ_over_gI_deg"], delta.real, delta.imag))
        if abs(cn.real) > max_dc or abs(cn.imag) > max_dc:
            res["feasible"], res["stop_reason"] = False, "the correction (%+.3f, %+.3f) FS is beyond %.2f FS per component: not reachable by an offset at this gain" % (cn.real, cn.imag, max_dc)
            step["c_new_refused"] = True
            break
        c = cn
        d = float(np.clip(2 * abs(delta), D_MIN, d0))
        if abs(delta) < tol:
            res["converged"] = True
            break
    if res["stop_reason"] is None:
        res["stop_reason"] = "converged" if res["converged"] else "iterations used"
    vl = seg_lengths(VERIFY_S)
    sup = []
    for k in range(max(1, int(verify_repeats))):     # task 0089 C.4: repeated pattern readings for the median of the absolute target
        xv = backend.capture([c, 0j], vl, CAPTURE_PERIODS * sum(vl) / RATE + SKIP_SAMPLES / RATE + 0.01)[SKIP_SAMPLES:]
        fk = fit_pattern(xv, f_cyc, vl)
        if k == 0:
            fv = fk
        sup.append(db(fk["phasors"][1]) - db(fk["phasors"][0]))
    res["suppression_readings_db"] = [round(v, 2) for v in sup]
    rc, ru = fv["phasors"]
    res.update({"correction": [c.real, c.imag], "uncorrected_level": db(ru), "residual_level": db(rc), "suppression_db": db(ru) - db(rc),
                "floor_level": db(fv["stderr"][0]), "level_unit": "dBFS at the RX (line at +offset, loopback)", "steps": steps,
                "n_readings": len(steps) + 1, "seconds": round(time.time() - t0, 2)})
    log("  verify: uncorrected %.1f dBFS, corrected %.1f dBFS (suppression %.1f dB; bin noise %.1f dBFS), %d captures, %.1f s" % (
        res["uncorrected_level"], res["residual_level"], res["suppression_db"], res["floor_level"], res["n_readings"], res["seconds"]))
    return res


def stream_peak_limit_fs(c):
    """The stream's peak limit per component with the correction c applied (txcal_stream CLIP_FS minus the offset): 0.445 FS at the lowest gain
    and 0.79 FS at dac 3 for the stored 0088 correction (the values of analysis/lo_effect_0089.py)."""
    return S.CLIP_FS - max(abs(complex(c).real), abs(complex(c).imag))


def lo_target_check(suppressions_db, dac, mixer, c, n_db=LO_TARGET_N_DB, min_readings=LO_TARGET_MIN_READINGS):
    """Task 0089 C.4, the absolute target: the residual LO line at least n_db below the mean 64-QAM signal at the stream's peak limit, judged on
    the median of at least min_readings loopback suppressions (uncorrected line minus corrected line, pattern bursts). The uncorrected line is the
    measured leakage LEAK_DBM_MEAS against the J2 full scale FS_TONE_DBM_LOWEST + gain (the leakage does not depend on the gain, 0088 C.4), so
    M = mean signal - uncorrected line needs no level instrument; the ratio is M + median suppression. Returns a dict with the verdict; the
    loop's view of the suppression differs from the FSU's by -1.0 dB at dac 3 (0088 C.5), inside the readings' scatter."""
    x = [float(v) for v in suppressions_db]
    out = {"n_db": n_db, "readings": len(x), "min_readings": min_readings, "tx_dac_gain": dac, "tx_mixer_gain": mixer}
    if len(x) < min_readings:
        out.update(met=None, verdict="too few readings (%d < %d): no verdict" % (len(x), min_readings))
        return out
    g = gain_scale_db(dac, mixer)
    peak = stream_peak_limit_fs(c)
    mean_dbfs = 20 * math.log10(peak) - PAPR_64QAM_DB
    lo_unc_dbfs = LEAK_DBM_MEAS - (FS_TONE_DBM_LOWEST + g)
    m = mean_dbfs - lo_unc_dbfs
    med = float(np.median(x))
    ratio = m + med
    out.update(peak_limit_fs=round(peak, 4), mean64_dbfs=round(mean_dbfs, 2), uncorrected_lo_dbfs=round(lo_unc_dbfs, 2), m_db=round(m, 2),
               required_suppression_db=round(n_db - m, 2), median_suppression_db=round(med, 2), spread_db=round(float(np.std(x, ddof=1)), 2),
               ratio_db=round(ratio, 2), margin_db=round(ratio - n_db, 2), met=bool(ratio >= n_db),
               verdict="%s: residual LO %.1f dB below the mean 64-QAM signal (target %.0f dB, margin %+.1f dB)" % (
                   "MET" if ratio >= n_db else "NOT MET", ratio, n_db, ratio - n_db))
    return out


# ---- per-board result file (shared with bench/hat_txcal.py) ------------------------------------------------------------------------------------
def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=TOOLS.parent, timeout=10).stdout.strip() or None
    except Exception:  # noqa: BLE001 - the board has no repository
        return None


def make_entry(method, board_id, freq_hz, dac, mixer, result, **extra):
    """One calibration entry; the same keys for the FSU method (bench/hat_txcal.py) and the loopback method (this tool)."""
    e = {"method": method, "board_id": board_id, "date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": git_commit(),
         "freq_hz": freq_hz, "tx_dac_gain": dac, "tx_mixer_gain": mixer, "txfe1": txfe1_value(dac, mixer)}
    for k in ("correction", "uncorrected_level", "residual_level", "suppression_db", "floor_level", "level_unit", "n_readings", "seconds",
              "converged", "feasible", "stop_reason", "lo_target"):
        e[k] = result.get(k)
    e.update(extra)
    return e


def append_entry(path, entry, identity=None, key="entries"):
    p = Path(path)
    d = json.loads(p.read_text()) if p.exists() else {"board_id": entry.get("board_id"), "identity": identity or {}, "entries": [], "repeats": []}
    if d.get("board_id") != entry.get("board_id"):
        raise ValueError("%s belongs to board %r, not %r" % (p, d.get("board_id"), entry.get("board_id")))
    if identity:
        d["identity"] = identity
    d.setdefault(key, []).append(entry)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, indent=1) + "\n")
    return d


def latest_entry(d, method, freq_hz=None, dac=None, mixer=None):
    for e in reversed(d.get("entries", [])):
        if e["method"] == method and (freq_hz is None or abs(e["freq_hz"] - freq_hz) < 1) and (dac is None or e["tx_dac_gain"] == dac) \
                and (mixer is None or e["tx_mixer_gain"] == mixer) and e.get("feasible", True):
            return e
    return None


# ---- the simulated chip -------------------------------------------------------------------------------------------------------------------------
class FakeChip:
    """A simulated SX1255 for the tests: TX DC phasor u(c) = leak + gI Re(c') + gQ Im(c'), c' = c (1 - compress |c|^2) (DAC non-linearity),
    with I/Q gain and phase imbalance; J2 line = the group 4b full-scale level + 20 log |u| added in power to the FSU floor; the RX loop sees
    (loop + board) * u + direct at +offset (board: the on-board TX -> RX path, 60 dB down; direct: an LO coupling that bypasses the TX DC path
    and that a loopback null cannot see as separate), plus the RX DC, noise and a random start phase and alignment per capture."""

    def __init__(self, leak=0.75 * np.exp(2.0j), imbalance_db=0.5, imbalance_deg=2.0, compress=0.03, loop_db=-20.0, loop_deg=40.0,
                 board_db=-60.0, board_deg=-75.0, direct=0j, rx_dc=0.02 + 0.01j, noise_rms=1e-4, sign=+1, f_cyc=546 / 4096,
                 fs_dbm=FS_TONE_DBM_LOWEST, fsu_floor_dbm=-84.0, seed=1):
        self.leak, self.compress, self.direct, self.rx_dc, self.noise_rms, self.sign, self.f_cyc = complex(leak), compress, complex(direct), rx_dc, noise_rms, sign, f_cyc
        self.g_i = 1.0 + 0j
        self.g_q = 1j * 10 ** (imbalance_db / 20) * np.exp(1j * math.radians(imbalance_deg))
        self.h = 10 ** (loop_db / 20) * np.exp(1j * math.radians(loop_deg)) + 10 ** (board_db / 20) * np.exp(1j * math.radians(board_deg))
        self.fs_dbm, self.fsu_floor_dbm = fs_dbm, fsu_floor_dbm
        self.rng = np.random.default_rng(seed)
        self.captures, self.written = 0, []

    def u(self, c):
        c = np.asarray(c, complex)
        ce = c * (1 - self.compress * np.abs(c) ** 2)
        return self.leak + self.g_i * ce.real + self.g_q * ce.imag

    def lo_dbm(self, c):
        """The LO line at J2 as the FSU reads it (noise free)."""
        p = 10 ** ((self.fs_dbm + 20 * np.log10(max(abs(complex(self.u(c))), 1e-12))) / 10) + 10 ** (self.fsu_floor_dbm / 10)
        return float(10 * np.log10(p))

    def optimum(self):
        """The offset that nulls u exactly (Newton on the compressed model)."""
        c = -self.leak
        for _ in range(50):
            r = complex(self.u(c))
            e = 1e-7
            ji, jq = (complex(self.u(c + e)) - r) / e, (complex(self.u(c + 1j * e)) - r) / e
            m = np.array([[ji.real, jq.real], [ji.imag, jq.imag]])
            du, dv = np.linalg.solve(m, [-r.real, -r.imag])
            c += complex(du, dv)
        return c

    def capture(self, states, lens, capture_s):
        self.captures += 1
        self.written.append(list(states))
        n = int(round(capture_s * RATE))
        per = np.concatenate([np.full(l, k) for k, l in enumerate(lens)])
        start = int(self.rng.integers(0, len(per)))
        idx = np.resize(np.roll(per, -start), n)
        amp = self.h * self.u(np.array(states))[idx] + self.direct
        nn = np.arange(n)
        x = amp * np.exp(1j * (self.sign * 2 * np.pi * self.f_cyc * nn + self.rng.uniform(0, 2 * np.pi))) + self.rx_dc
        x = x + self.noise_rms / math.sqrt(2) * (self.rng.standard_normal(n) + 1j * self.rng.standard_normal(n))
        return np.clip(x.real, -1, 1) + 1j * np.clip(x.imag, -1, 1)


# ---- the board ------------------------------------------------------------------------------------------------------------------------------------
def temp_mc():
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text().strip())
    except (OSError, ValueError):
        return None


def find_device(cmd):
    """hw:C,D of card sx1255 from `arecord -l` / `aplay -l` (group4.sh's device())."""
    try:
        out = subprocess.run([cmd, "-l"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        if line.startswith("card ") and ": sx1255 " in line and ", device " in line:
            card = line.split()[1].rstrip(":")
            dev = line.split(", device ")[1].split(":")[0]
            return "hw:%s,%s" % (card, dev)
    return None


class RealBoard:
    """The Pi: in-process SPI (sx1255_ctl's Ctl), hat_pa.py, pinctrl, the I2S binaries."""

    def __init__(self, a):
        self.a = a
        self.work = Path(os.environ.get("TXCAL_WORK", str(TOOLS.parent / "hat0088")))
        self.work.mkdir(parents=True, exist_ok=True)
        self._spi = None

    def ctl(self, allow_tx):
        if self._spi is None:
            self._spi = CTL.open_spi(self.a.dev, 1000000)
        return CTL.Ctl(CTL.SxSpi(self._spi), allow_tx=allow_tx)

    def reset(self):
        CTL.GpioReset().pulse()
        time.sleep(0.005)

    def pa(self, *args):
        cmd = ["taskset", "-c", "0-1", "python3", str(TOOLS / "hat_pa.py"), "--log", str(self.work / "pa.log"), *args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return r.returncode, (r.stdout + r.stderr).strip()

    def run_child(self, argv):
        cmd = ["taskset", "-c", "0-1", "python3", str(TOOLS / "hat_pa.py"), "--log", str(self.work / "pa.log"), "run", "--tx", "--",
               sys.executable, str(Path(__file__).resolve()), "_child", *argv]
        return subprocess.run(cmd).returncode

    def pins(self):
        return subprocess.run(["pinctrl", "get", "22,23"], capture_output=True, text=True, timeout=10).stdout

    def parent_args(self):
        try:
            return Path("/proc/%d/cmdline" % os.getppid()).read_bytes().replace(b"\0", b" ").decode()
        except OSError:
            return ""

    def temp(self):
        return temp_mc()


class I2sBackend:
    """capture(): writes the pattern stream, plays it (i2s_play, core 2 FIFO 80) and records (i2s_rec, core 3 FIFO 80) in the middle of it."""
    LEAD_S, TAIL_S = 0.5, 0.6

    def __init__(self, work, play_dev, rec_dev, i2s_bin, period=128, alsa_rate="192000"):
        self.work, self.play_dev, self.rec_dev, self.bin, self.period, self.alsa = Path(work), play_dev, rec_dev, Path(i2s_bin), period, alsa_rate
        self.captures = 0

    def capture(self, states, lens, capture_s):
        import g3_analyse as G3
        f, cf = self.work / "txcal_stream.i2s", self.work / "txcal_cap.i2s"
        st = [(c.real, c.imag, l / RATE) for c, l in zip(states, lens)]
        S.write_stream_file(f, S.make_pattern(st, capture_s + self.LEAD_S + self.TAIL_S))
        alsa = ["--alsa-rate", self.alsa] if self.alsa else []
        play = subprocess.Popen(["taskset", "-c", "2", "chrt", "-f", "80", str(self.bin / "i2s_play"), "--transmit", "--device", self.play_dev,
                                 "--period", str(self.period), "--quiet", *alsa, str(f)])
        try:
            time.sleep(self.LEAD_S)
            r = subprocess.run(["taskset", "-c", "3", "chrt", "-f", "80", str(self.bin / "i2s_rec"), "--device", self.rec_dev, "--rate", str(RATE),
                                "--seconds", "%.3f" % capture_s, "--period", str(self.period), "--slave", "--quiet", "--out", str(cf), *alsa],
                               capture_output=True, text=True, timeout=capture_s + 30)
            prc = play.wait(timeout=capture_s + 30)
        finally:
            if play.poll() is None:
                play.terminate()
                play.wait(timeout=10)
        if r.returncode != 0 or prc != 0:
            raise TxcalError("i2s_rec rc %s / i2s_play rc %s: %s" % (r.returncode, prc, (r.stderr or "")[-300:]))
        x, _ = G3.read_i2s(cf)
        cf.unlink(missing_ok=True)
        f.unlink(missing_ok=True)
        self.captures += 1
        return x


# ---- the end state ----------------------------------------------------------------------------------------------------------------------------------
TXFE2_RESET = 0x1F      # the chip's value after a hardware reset (tank cap 3, res 7), read on hat-4206e123 2026-12-09; the datasheet table CTL.RESET says 0x24 (task 0089 Q16)


def chip_tx_off(ctl):
    """MODE TX bits cleared (ref and rx kept), CK_SEL loopback bits cleared, TXFE1 0x00, TXFE2 back at its reset value (task 0089); returns the
    read-back state."""
    out = {}
    try:
        if ctl.read(CTL.ADDR["TXFE2"]) != TXFE2_RESET:
            ctl.write(CTL.ADDR["TXFE2"], TXFE2_RESET)
    except Exception as e:  # noqa: BLE001
        out["TXFE2_error"] = str(e)
    for name, mask in (("MODE", 0x0C), ("CK_SEL", 0x0C)):
        a = CTL.ADDR[name]
        try:
            v = ctl.read(a)
            if v & mask:
                ctl.write(a, v & ~mask & 0xFF)
        except Exception as e:  # noqa: BLE001 - go on with the next register
            out[name + "_error"] = str(e)
    try:
        ctl.write(CTL.ADDR["TXFE1"], 0x00)
    except Exception as e:  # noqa: BLE001
        out["TXFE1_error"] = str(e)
    for name in ("MODE", "CK_SEL", "TXFE1", "TXFE2"):
        try:
            out[name] = ctl.read(CTL.ADDR[name])
        except Exception as e:  # noqa: BLE001
            out[name] = None
            out[name + "_error"] = str(e)
    out["tx_off"] = out.get("MODE") is not None and out["MODE"] & 0x0C == 0 and out.get("CK_SEL") is not None and out["CK_SEL"] & 0x0C == 0 \
        and out.get("TXFE1") == 0 and out.get("TXFE2") == TXFE2_RESET
    return out


def pins_ok(text):
    """pinctrl's format "22: op -- pd | hi // GPIO22 = output": GPIO22 an output high, GPIO23 an output low."""
    import re
    return bool(re.search(r"^ *22: +op .*\| +hi( |$)", text, re.M)) and bool(re.search(r"^ *23: +op .*\| +lo( |$)", text, re.M))


def _raise_exit(signum, _frame):
    raise SystemExit(128 + signum)


def child_body(a, board, backend, result_path):
    """Inside `hat_pa.py run --tx`: the evidence, the TX bits, the search, and the TX bits off on every way out. Exit code."""
    pins = board.pins()
    print("#evidence %s" % " ".join(pins.split()), flush=True)
    if not pins_ok(pins):
        print("REFUSED: pinctrl does not show GPIO22 as output high and GPIO23 as output low", flush=True)
        return 2
    parent = board.parent_args()
    if "hat_pa.py" not in parent or " run" not in parent:
        print("REFUSED: the parent process is %r, not hat_pa.py run" % parent, flush=True)
        return 2
    t = board.temp()
    if t is not None and t >= TEMP_STOP_MC:
        print("REFUSED: Pi at %d mC, limit %d" % (t, TEMP_STOP_MC), flush=True)
        return 2
    old = {s: signal.signal(s, _raise_exit) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    ctl = board.ctl(allow_tx=True)
    rc, res = 1, {}
    try:
        ctl.write(CTL.ADDR["TXFE1"], txfe1_value(a.dac_gain, a.mixer_gain))
        ctl.set_field(CTL.ADDR["CK_SEL"], CTL.resolve_field("CK_SEL.rf_loopback_en")[2], 1)
        ctl.write(CTL.ADDR["MODE"], MODE_BITS[a.mode_bits])
        if ctl.read(CTL.ADDR["MODE"]) != MODE_BITS[a.mode_bits] or not ctl.read(CTL.ADDR["CK_SEL"]) & 0x04:
            raise TxcalError("MODE / CK_SEL read back wrong")
        time.sleep(0.2)
        stat = CTL.decode(CTL.ADDR["STAT"], ctl.read(CTL.ADDR["STAT"]))
        print("#pll tx %s rx %s" % (stat["pll_lock_tx"], stat["pll_lock_rx"]), flush=True)
        if not (stat["pll_lock_tx"] and stat["pll_lock_rx"]):
            raise TxcalError("PLL not locked (tx %s rx %s)" % (stat["pll_lock_tx"], stat["pll_lock_rx"]))
        print("#tx on %.3f" % time.time(), flush=True)
        res = loop_search(backend, a.f_cyc, complex(a.start_i, a.start_q), a.d, a.iterations, a.tol, a.expect_sign, a.max_dc, verify_repeats=max(1, a.target_readings))
        res["temp_end_mc"] = board.temp()
        rc = 0
    except TxcalError as e:
        res = {"error": str(e)}
        print("ABORT: %s" % e, flush=True)
    finally:
        off = chip_tx_off(ctl)
        print("#tx off %s" % json.dumps(off), flush=True)
        res["tx_off_child"] = off
        Path(result_path).write_text(json.dumps(res, default=str))
        for s, h in old.items():
            signal.signal(s, h)
    return rc if off["tx_off"] else 1


def board_setup(a, board):
    """hat_pa safe, chip reset, init-rx-b2, the two LOs, the RX gain, MODE 0x03 (TX bits 0) read back; no TX bit anywhere."""
    rc, out = board.pa("safe")
    if rc != 0:
        raise TxcalError("hat_pa safe rc %s: %s" % (rc, out[-300:]))
    board.reset()
    ctl = board.ctl(allow_tx=False)
    CTL.init_rx_b2(ctl)
    ns = argparse.Namespace(rx=a.words["rx_mhz"], tx=a.words["tx_mhz"])
    fr = CTL.cmd_freq(ctl, ns, XOSC_HZ)
    if fr["tx"]["freq_rf"] - fr["rx"]["freq_rf"] != a.words["delta_words"]:
        raise TxcalError("carrier words differ from the computed offset: %s" % fr)
    ctl.write(CTL.ADDR["RXFE1"], rxfe1_value(a.rx_lna, a.rx_pga))
    ctl.write(CTL.ADDR["TXFE1"], 0x00)
    ctl.write(CTL.ADDR["MODE"], 0x03)
    time.sleep(0.3)
    if ctl.read(CTL.ADDR["MODE"]) != 0x03:
        raise TxcalError("MODE not 0x03 after setup")
    return {"freq": fr, "rxfe1": ctl.read(CTL.ADDR["RXFE1"])}


def run_board(a, board, child_argv):
    """Setup, the child under hat_pa run --tx, and the end state (TX bits off, hat_pa safe, status row 1) on every way out. (rc, result)."""
    res = {"settings": {k: getattr(a, k) for k in ("freq_mhz", "tx_offset_hz", "expect_sign", "dac_gain", "mixer_gain", "rx_lna", "rx_pga", "mode_bits",
                                                     "d", "iterations", "tol", "max_dc", "j2_pads_db")} | {"words": a.words}}
    old = {s: signal.signal(s, _raise_exit) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    rc = 1
    try:
        res["setup"] = board_setup(a, board)
        rf = Path(a.result_file)
        rf.unlink(missing_ok=True)
        crc = board.run_child(child_argv + ["--result-file", str(rf)])
        res["child_rc"] = crc
        if rf.exists():
            res.update(json.loads(rf.read_text()))
            rf.unlink()
        rc = 0 if crc == 0 and "error" not in res else 1
    except TxcalError as e:
        res["error"] = str(e)
    finally:
        try:
            res["tx_off_parent"] = chip_tx_off(board.ctl(allow_tx=False))
        except Exception as e:  # noqa: BLE001
            res["tx_off_parent"] = {"tx_off": False, "error": str(e)}
        prc, _ = board.pa("safe")
        src, sout = board.pa("status")
        res["pa_safe_rc"], res["pa_status"] = prc, sout
        res["end_ok"] = bool(res["tx_off_parent"].get("tx_off")) and prc == 0 and src == 0 and '"row": 1' in sout
        for s, h in old.items():
            signal.signal(s, h)
    return (rc if res["end_ok"] else 1), res


class FakeBoard:
    """For --fake and the tests: registers in sx1255_ctl's ResetModel, the PA lines as a state, the child run in-process."""

    def __init__(self, chip, fail_at=None):
        self.regs = CTL.ResetModel()
        self.regs.regs[CTL.ADDR["STAT"]] = 0x07
        self.chip, self.fail_at, self.row = chip, fail_at, 1
        self.pa_calls = []
        self.tx_bits_seen = False

    def ctl(self, allow_tx):
        return CTL.Ctl(self.regs, allow_tx=allow_tx)

    def reset(self):
        stat = self.regs.regs[CTL.ADDR["STAT"]]
        self.regs.regs = dict(CTL.RESET)
        self.regs.regs[CTL.ADDR["STAT"]] = stat

    def pa(self, *args):
        self.pa_calls.append(args)
        if args[0] == "safe":
            self.row = 1
            return 0, ""
        return (0 if self.row == 1 else 1), json.dumps({"row": self.row})

    def run_child(self, argv):
        self.row = 2
        try:
            a = parse_args(["_child"] + argv)
            backend = _FailingBackend(self.chip, self.fail_at, self)
            return child_body(a, self, backend, a.result_file)
        finally:
            self.row = 1

    def pins(self):
        return "22: op -- pd | hi // GPIO22 = output\n23: op -- pd | lo // GPIO23 = output\n" if self.row == 2 else "22: ip pd | lo\n23: ip pd | lo\n"

    def parent_args(self):
        return "python3 tools/hat_pa.py --log pa.log run --tx -- python3 sx1255_txcal.py _child"

    def temp(self):
        return 40000


class _FailingBackend:
    """The fake chip's capture; fail_at = (capture number, exception) raises there (to test the ways out)."""

    def __init__(self, chip, fail_at, board):
        self.chip, self.fail_at, self.board, self.n = chip, fail_at, board, 0

    def capture(self, states, lens, capture_s):
        self.n += 1
        m = self.board.regs.regs
        self.board.tx_bits_seen = self.board.tx_bits_seen or bool(m[CTL.ADDR["MODE"]] & 0x0C)
        if self.fail_at and self.fail_at[0] == self.n:
            raise self.fail_at[1]
        return self.chip.capture(states, lens, capture_s)


# ---- CLI ----------------------------------------------------------------------------------------------------------------------------------------------
def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("role", nargs="?", default="main", choices=("main", "_child", "metrics", "predict"),
                   help="main (default); metrics: the loop metrics of a capture (--file); predict: the worst-case J2 level of a burst (exit 2 above the limit)")
    p.add_argument("--file", help="metrics: an I2S capture file")
    p.add_argument("--tone-hz", type=float, default=None, help="metrics: the TX tone offset; predict: unused")
    p.add_argument("--tone-dbfs", type=float, default=None, help="predict: the tone level in the stream")
    p.add_argument("--tones", default=None, help="metrics: tone offsets 'F1,F2' (Hz) for the line table (task 0089); predict: their count")
    p.add_argument("--iq-gain-db", type=float, default=0.0, help="predict: the I/Q gain imbalance of the tones (task 0089)")
    p.add_argument("--pattern", default=None, help="predict: the offset pattern 'I,Q,s;...' (every state checked, the worst one predicted)")
    p.add_argument("--pattern-s", default=None, help="metrics: the state lengths 's1,s2,...' of a pattern capture (task 0089)")
    p.add_argument("--i-dc", type=float, default=0.0, help="predict: the offset in the stream")
    p.add_argument("--q-dc", type=float, default=0.0)
    p.add_argument("--pred-dbm", type=float, default=None, help="predict: the PC driver's prediction from its measurements (used instead of the model)")
    p.add_argument("--j2-limit-dbm", type=float, default=None, help="predict, task 0090 H2: a J2 limit above +10 dBm (at most %.0f), only with "
                   "--fsu-cabling" % J2_FSU_LIMIT_DBM)
    p.add_argument("--fsu-cabling", action="store_true", help="predict, task 0090 H2: the owner confirmed J2 -> >= 20 dB / 1 W pads -> FSU, J1 terminated")
    p.add_argument("--allow-tx", action="store_true", help="needed for the real chip: the TX bits are set (inside hat_pa run --tx only)")
    p.add_argument("--fake", action="store_true", help="simulated chip and board (no hardware)")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--board-id", default=None, help="the HAT's identity (written into the result); required with --store")
    p.add_argument("--j2-pads-db", type=float, default=None, help="attenuation on J2 (the owner confirms: at least 20 dB to the FSU or a load)")
    p.add_argument("--freq-mhz", type=float, default=430.0)
    p.add_argument("--tx-offset-hz", type=float, default=DEFAULT_OFFSET_HZ, help="TX LO minus RX LO (the RX LO moves down)")
    p.add_argument("--expect-sign", type=int, default=+1, choices=(-1, 1))
    p.add_argument("--dac-gain", type=int, default=0)
    p.add_argument("--mixer-gain", type=int, default=0)
    p.add_argument("--rx-lna", type=int, default=6, help="RXFE1.rx_lna_gain code 1 (0 dB) .. 6 (-48 dB); default the lowest gain")
    p.add_argument("--rx-pga", type=int, default=0, help="RXFE1.rx_pga_gain code 0 (lowest) .. 15")
    p.add_argument("--mode-bits", choices=tuple(MODE_BITS), default="tx-driver", help="MODE during the loop: tx_enable + driver_enable, or tx_enable only")
    p.add_argument("--start-i", type=float, default=0.0)
    p.add_argument("--start-q", type=float, default=0.0)
    p.add_argument("--d", type=float, default=D0, help="the probe step in FS")
    p.add_argument("--iterations", type=int, default=3)
    p.add_argument("--target-readings", type=int, default=0, help="task 0089 C.4: judge the absolute LO target on the median of this many verify "
                   "readings (at least %d; 0 = no target verdict)" % LO_TARGET_MIN_READINGS)
    p.add_argument("--tol", type=float, default=TOL_FS)
    p.add_argument("--leak-model", choices=("0088", "0089"), default="0088", help="the J2 model of the search-box refusal: 0088 (leakage scaled "
                   "with the gain, default) or 0089 (measured gain-independent up to mixer 4; task 0090: the verdict at the working point (3, 4) with a "
                   "small --max-dc)")
    p.add_argument("--max-dc", type=float, default=MAX_DC_FS, help="the largest offset per component the search may write")
    p.add_argument("--dev", default="/dev/spidev0.0")
    p.add_argument("--out", help="write the result JSON here")
    p.add_argument("--store", help="append the entry to this per-board file (bench/hat_txcal/<board-id>.json format)")
    p.add_argument("--result-file", default=None, help=argparse.SUPPRESS)
    return p


def parse_args(argv):
    a = build_parser().parse_args(argv)
    a.words = carrier_words(a.freq_mhz * 1e6, a.tx_offset_hz)
    a.f_cyc = a.words["f_cyc"]
    return a


def refusal(a):
    """Every refusal before any hardware access (exit 2)."""
    if not a.fake and not a.allow_tx:
        return "refused: the calibration switches the chip's TX on; it needs --allow-tx (and the owner's cabling: J2 -> >= 20 dB)"
    if not a.fake and (a.j2_pads_db is None or a.j2_pads_db < MIN_PADS_DB):
        return "refused: --j2-pads-db %s: at least %.0f dB on J2 (the owner confirms the cabling)" % (a.j2_pads_db, MIN_PADS_DB)
    if a.store and not a.board_id:
        return "refused: --store needs --board-id"
    if 0 < a.target_readings < LO_TARGET_MIN_READINGS:
        return "refused: --target-readings %d: the absolute LO target needs the median of at least %d readings" % (a.target_readings, LO_TARGET_MIN_READINGS)
    try:
        txfe1_value(a.dac_gain, a.mixer_gain)
        rxfe1_value(a.rx_lna, a.rx_pga)
    except ValueError as e:
        return "refused: %s" % e
    why = search_box_reason(a.dac_gain, a.mixer_gain, a.max_dc, leak_model=a.leak_model)
    if why:
        return "refused: %s (TXFE1 0x%02X, offsets up to %.2f FS in phase with the leakage)" % (why, txfe1_value(a.dac_gain, a.mixer_gain), a.max_dc)
    if abs(a.tx_offset_hz) < 5000:
        return "refused: --tx-offset-hz must put the line away from the RX DC (at least 5 kHz)"
    return None


def line_table(xm, rate, f_cyc, tones_hz):
    """Task 0089: single-bin phasors (the beat and the stream tones are bin exact) of the LO line (+offset), each tone (+offset + f), its TX image
    (+offset - f: the TX I/Q imbalance; NOT g3_analyse's image_db, which is the RX's own image at -(offset + f)), the RX mirrors of the LO line and
    of each tone, and the bin noise at frequencies at least 700 Hz from every line. Levels in dBFS (amplitude of a complex line), phasors as
    [re, im] (their common phase is random per capture: only ratios within one capture are meaningful)."""
    n = len(xm)
    named = {"lo": f_cyc, "lo_rx_mirror": -f_cyc}
    for f in tones_hz:
        k = "%d" % round(f)
        named["tone_" + k] = f_cyc + f / rate
        named["tx_image_" + k] = f_cyc - f / rate
        named["rx_mirror_" + k] = -(f_cyc + f / rate)
    out = {}
    for k, fc in named.items():
        p = bin_phasor(xm, fc)
        out[k] = {"hz": fc * rate, "dbfs": db(p), "re": p.real, "im": p.imag}
    lines = np.array(list(named.values()))
    cand = [f_cyc + d / rate for d in np.arange(-24500.0, 24600.0, 1100.0)]
    nz = [abs(bin_phasor(xm, fc)) ** 2 for fc in cand if np.min(np.abs(lines - fc)) * rate >= 700 and abs(fc) * rate > 700][:12]
    out["bin_noise_dbfs"] = db(math.sqrt(float(np.mean(nz)))) if nz else None
    out["bin_hz"] = rate / n
    for f in tones_hz:
        k = "%d" % round(f)
        out["tx_image_db_" + k] = out["tone_" + k]["dbfs"] - out["tx_image_" + k]["dbfs"]
    return out


def pattern_states(x, f_cyc, pattern_s):
    """Task 0089: the line phasor of every state of a repeated offset pattern (fit_pattern; state lengths in seconds, rounded to 1 ms blocks)."""
    fit = fit_pattern(x, f_cyc, seg_lengths(pattern_s))
    st = [{"re": p.real, "im": p.imag, "dbfs": db(p), "stderr_dbfs": db(se)} for p, se in zip(fit["phasors"], fit["stderr"])]
    return st, {k: fit[k] for k in ("shift_blocks", "residual_rms", "drift_db_rel", "periods")}


def loop_metrics(x, rate, f_cyc, tone_hz=None, tones_hz=None, pattern_s=None):
    """C.1: what the RX sees through the loop. The leakage line at +offset (and its mirror, the bin noise) or, with offset 0, the mean (the leakage
    then sits on the RX DC); the tone (g3_analyse.tone_metrics at offset + tone_hz); the peak and the noise floor.
    Task 0089: also the complex bin phasor of the line at +offset (leak_plus_re / leak_plus_im; random common phase per capture); tones_hz: the
    line table of line_table() under "lines"; pattern_s: the state phasors of a repeated offset pattern under "states" (pattern_states())."""
    import g3_analyse as G3
    x = np.asarray(x)[SKIP_SAMPLES:] if len(x) > 4 * SKIP_SAMPLES else np.asarray(x)
    out = {"frames": len(x), "peak_fs": float(np.max(np.abs(np.r_[x.real, x.imag]))), "dc_dbfs": db(np.mean(x)), "offset_hz": f_cyc * rate}
    out["clipped"] = out["peak_fs"] >= RX_CLIP_FS
    if f_cyc:
        xm = x - x.mean()
        pl = bin_phasor(xm, f_cyc)
        out.update({"leak_plus_dbfs": db(pl), "leak_minus_dbfs": db(bin_phasor(xm, -f_cyc)), "bin_noise_dbfs": db(noise_bin(xm, f_cyc)),
                    "bin_n": len(x), "leak_plus_re": pl.real, "leak_plus_im": pl.imag})
        if tones_hz:
            out["lines"] = line_table(xm, rate, f_cyc, tones_hz)
        if pattern_s:
            out["states"], out["pattern"] = pattern_states(x, f_cyc, pattern_s)
    if tone_hz:
        m = G3.tone_metrics(x, rate, f_cyc * rate + tone_hz)
        out["tone"] = {k: m[k] for k in ("tone_hz", "tone_dbfs", "image_db", "floor_dbfs_hz", "spurs")}
    else:
        out["floor_dbfs_hz"] = G3.tone_metrics(x, rate, 10e3)["floor_dbfs_hz"]
    return out


def child_argv(argv):
    return [x for x in argv if x not in ("main",)]


def main(argv=None, board=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    a = parse_args(argv)
    if a.role == "metrics":
        import g3_analyse as G3
        x, h = G3.read_i2s(a.file)
        tones = [float(f) for f in a.tones.split(",")] if a.tones else None
        pat = [float(v) for v in a.pattern_s.split(",")] if a.pattern_s else None
        print(json.dumps(loop_metrics(x, h["rate"], a.f_cyc if a.tx_offset_hz else 0.0, a.tone_hz, tones, pat)))
        return 0
    if a.role == "predict":
        n_tones = len(a.tones.split(",")) if a.tones else 1
        states = [(i, q) for i, q, _ in S.parse_pattern(a.pattern)] if a.pattern else [(a.i_dc, a.q_dc)]
        model = max(predict_j2_dbm(a.dac_gain, a.mixer_gain, i, q, a.tone_dbfs) for i, q in states)
        use = model if a.pred_dbm is None else a.pred_dbm
        lim = J2_LIMIT_DBM
        if a.j2_limit_dbm is not None:
            if not a.fsu_cabling:
                print(json.dumps({"refused": "--j2-limit-dbm needs --fsu-cabling (J2 -> >= 20 dB pads -> FSU, J1 terminated)"}))
                return 2
            if not J2_LIMIT_DBM <= a.j2_limit_dbm <= J2_FSU_LIMIT_DBM:
                print(json.dumps({"refused": "--j2-limit-dbm %.1f outside %.0f .. %.0f dBm" % (a.j2_limit_dbm, J2_LIMIT_DBM, J2_FSU_LIMIT_DBM)}))
                return 2
            lim = a.j2_limit_dbm
        why = limit_reason(use, lim)
        try:
            for i, q in states:
                S.check_levels(i, q, a.tone_dbfs, n_tones, a.iq_gain_db)
            txfe1_value(a.dac_gain, a.mixer_gain)
        except ValueError as e:
            why = str(e)
        print(json.dumps({"model_dbm": model, "pc_dbm": a.pred_dbm, "used_dbm": use, "limit_dbm": lim, "refused": why}))
        return 2 if why else 0
    if a.role == "_child":
        if not a.allow_tx or not a.result_file:
            print("REFUSED: _child needs --allow-tx and --result-file", flush=True)
            return 2
        brd = RealBoard(a)
        be = I2sBackend(brd.work, os.environ.get("PLAY_DEVICE") or find_device("aplay"), os.environ.get("DEVICE") or find_device("arecord"),
                        os.environ.get("I2S_BIN", str(TOOLS.parent / "cpp-spike" / "build-a64" / "bin")), alsa_rate=os.environ.get("ALSA_RATE", "192000"))
        if not be.play_dev or not be.rec_dev:
            print("REFUSED: no device of card sx1255 (PLAY_DEVICE / DEVICE)", flush=True)
            return 2
        return child_body(a, brd, be, a.result_file)
    why = refusal(a)
    if why:
        print(why, file=sys.stderr)
        return 2
    print("Placement: this tool and the SPI access on cores 0-1 SCHED_OTHER; i2s_play core 2 SCHED_FIFO 80, i2s_rec core 3 SCHED_FIFO 80 (group 4 layout);"
          " only the wall time of the calibration is a time here", flush=True)
    print("#info limits: J2 worst case %.1f dBm (limit %+.0f) at TXFE1 0x%02X with offsets up to %.2f FS; RX LO %.6f MHz, TX LO %.6f MHz, offset %.1f Hz (%d words)" % (
        predict_j2_dbm(a.dac_gain, a.mixer_gain, a.max_dc, a.max_dc), J2_LIMIT_DBM, txfe1_value(a.dac_gain, a.mixer_gain), a.max_dc,
        a.words["rx_mhz"], a.words["tx_mhz"], a.words["offset_hz"], a.words["delta_words"]), flush=True)
    if board is None:
        if a.fake:
            board = FakeBoard(FakeChip(seed=a.seed, f_cyc=a.f_cyc, sign=a.expect_sign))
        else:
            board = RealBoard(a)
    if a.result_file is None:
        a.result_file = str((Path(os.environ.get("TXCAL_WORK", "/tmp")) if not a.fake else Path(os.environ.get("TMPDIR", "/tmp"))) / ("txcal_child_%d.json" % os.getpid()))
    rc, res = run_board(a, board, child_argv(argv))
    if isinstance(board, FakeBoard):
        res["fake_j2"] = {"uncorrected_dbm": board.chip.lo_dbm(0j), "corrected_dbm": board.chip.lo_dbm(complex(*res["correction"])) if res.get("correction") else None,
                          "floor_dbm": board.chip.fsu_floor_dbm, "optimum": [board.chip.optimum().real, board.chip.optimum().imag]}
    if a.target_readings and res.get("suppression_readings_db") and res.get("correction"):
        res["lo_target"] = lo_target_check(res["suppression_readings_db"], a.dac_gain, a.mixer_gain, complex(*res["correction"]))
        print("#info LO target: " + res["lo_target"]["verdict"], flush=True)
    entry = make_entry("loopback", a.board_id, a.freq_mhz * 1e6, a.dac_gain, a.mixer_gain, res, tx_offset_hz=a.words["offset_hz"],
                       rx_lna_gain=a.rx_lna, rx_pga_gain=a.rx_pga, mode_bits=a.mode_bits, steps=res.get("steps"), sign=res.get("sign"),
                       end_ok=res.get("end_ok"), error=res.get("error"), fake=bool(a.fake))
    out = {"entry": entry, "run": res}
    print("#txcal_result " + json.dumps(out, default=str), flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=1, default=str) + "\n")
    if a.store and rc == 0:
        append_entry(a.store, entry)
    print("SUMMARY txcal: %s (end state %s)%s" % ("OK" if rc == 0 else "FAILED", "TX off, PA row 1" if res.get("end_ok") else "NOT VERIFIED: tell the owner",
                                                 (" - " + res["error"]) if res.get("error") else ""), flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
