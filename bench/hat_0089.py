# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0089 part C (C.2 Semtech questions 15 / 14 / 16, C.3 LO scatter and drift, C.5 mixer codes): the PC side, NO FSU. The board steps are
those of tools/raspi-board/hat0088/txcal.sh (setup / burst / end, extended for 0089: offset patterns, several tones, an I/Q imbalance of the
stream, TXFE2); every reading is the chip's own RX baseband (`--rec`).

    python3 -m bench.hat_0089 plan                                  the limits and the RX gain of every step, before the first burst (no board)
    python3 -m bench.hat_0089 paths                                 which path the RX sees: RF loopback (MODE 0x0F + rf_loopback_en) and the cable
    python3 -m bench.hat_0089 scatter [--modes const,pattern] [--n 32]          C.3 the LO line repeated, uncorrected and with c(g)
    python3 -m bench.hat_0089 drift [--minutes 30 --interval-s 60]              C.3 the corrected and uncorrected line over 30 min with the temperature
    python3 -m bench.hat_0089 dacfmt                                Q15a the DAC word format (+d / -d in I and Q), lowest TX gain
    python3 -m bench.hat_0089 dacstep [--k-max 24]                  Q15b 1/1024 FS steps around c(g) at the working gain: 8-bit staircase or smooth
    python3 -m bench.hat_0089 image                                 Q14 an I/Q gain / phase imbalance of the stream against the TX image
    python3 -m bench.hat_0089 tank                                  Q16 TXFE2 one value at a time: LO, tones at +4 / +14 kHz, images, the null
    python3 -m bench.hat_0089 mixer [--mixers 0,1,2,3,4]            C.5 tx_mixer_gain at dac 3: the steps (tone) and c(g) (the null) per code

CONDUCTED ONLY, the owner's cabling of task 0089 (no re-cabling, no FSU): J2 -> 40 dB of pads -> J1 (J1 not terminated otherwise), fan on.
--pads-db is that attenuation (refused below 40). Every way out runs the board step `end` (TX bits, loopback bits, TXFE1 off, TXFE2 back to its
reset value 0x1F (measured; datasheet 0x24), GPIO22 low, both lines released: hat_pa status row 1).

Limits (computed before every burst; the plan step prints them for every step):
  J1 at most -30 dBm, i.e. J2 at most +10 dBm with the 40 dB pads (tools/sx1255_txcal.py: predict_j2_pep_dbm, j1_limit_reason). The model is
  the one of task 0088 C.4: a full-scale tone -0.34 dBm at TXFE1 0x00, 3 dB per tx_dac_gain code, the measured tx_mixer_gain steps 1.2 / 2.4 /
  1.9 / 1.9 dB (codes 1-4), 2.5 dB per code beyond (nominal 2 dB + 0.5 dB margin); LO leakage -3.1 dBm independent of the gain; the offset adds
  IN PHASE to the leakage; every tone adds its amplitude (peak envelope, stricter than the strongest line). A burst above the limit is not
  started (the board refuses it again with the PC's prediction). The working point (dac 3, mixer 4) has a full-scale tone of +16.1 dBm at J2:
  every tone there runs at a reduced stream level (default -15 dBFS for one tone, -20 dBFS each for two).
  Jump rule: per line (the uncorrected LO line, each tone) and RX gain, a reading that rises more than its expected change + 2 dB over the first
  reading of the run stops it; the excess seen so far (<= 2 dB) is added to every later prediction.
  RX: every capture with a sample at 0.98 FS stops the run; the RX gain of a step is chosen before the first burst so that the predicted peak
  (all lines, the loop AND the cable path added in phase) stays at or below -12 dBFS (choose_rx).
  Pi at 75 degC: stop.
Output: analysis/results/hat_txcal_0089/<step>[_<label>].json (small summaries).
"""
import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone

import numpy as np

from bench import hat_group4 as G4
from bench import hat_txcal as B

T = B.T
REPO = B.REPO
OUT = REPO / "analysis" / "results" / "hat_txcal_0089"
BOARD_ID = "hat-4206e123"
F_MHZ = 430.0
OFFSET_HZ = 20000
WORK_POINT = (3, 4)               # docs/hardware/tx-level-plan.md (B.2)
MIN_PADS_DB = 40.0
JUMP_MARGIN_DB = T.JUMP_MARGIN_DB
CONST_S = 4.0                     # a constant-stream burst: capture 2.5 s (txcal.sh records S - 1.5 s)
PATTERN_S = 10.0                  # a pattern burst: capture 8.5 s
VERIFY_S = T.VERIFY_S             # (c, 0.18 s), (0, 0.09 s): the corrected and the uncorrected line in one capture
DELTA_FS = 1.0 / 1024             # Q15b step
REF_STEPS = 32                    # Q15b references at -+32 steps (4 LSB of an 8-bit DAC) in every burst
# ---- the RX model (task 0088 rfloop.json, group 3, group 4c) ----------------------------------------------------------------------------------------
LOOP_RX_DB_PGA0 = -77.5 - (-3.1)  # the loop line in dBFS at PGA 0 (any LNA code) minus its J2 level: -74.4 dB (0088 C.1, Table 1)
PGA_ANCHORS = ((0, 8, 15), (0.0, 14.9, 27.9))      # measured PGA gain (0088 C.1)
LNA_DB = {1: 0.0, 2: -6.0, 3: -12.0, 4: -24.0, 5: -36.0, 6: -48.0}   # datasheet p. 34
CABLE_FS_J1_DBM = -37.4           # RX full scale referred to J1 at LNA 1, PGA 15 (group 3, X1 included)
CABLE_PADS_MEAS_DB = 40.7         # the 40 dB pads as group 4c implied them
BOARD_LEAK_DB = 60.7              # the on-board TX -> RX path: J2 appears at the chip as if 60.7 dB lower at J1 (group 4c)
RX_NOISE_DBFS_HZ = -134.0         # the highest measured RX floor (RX 1,15; 0088 rxfloor.json), conservative
RX_PEAK_TARGET_DBFS = -12.0
TEMP_STOP_MC = T.TEMP_STOP_MC


class StopRun(B.StopRun):
    pass


# ---- pure functions (tested without hardware) -------------------------------------------------------------------------------------------------------
def pga_db(pga):
    return float(np.interp(pga, *PGA_ANCHORS))


def path_db(path, lna, pga):
    """RX dBFS of a line minus its level at J2 in dBm, per path. loop: the chip's RF loopback (enters after the LNA: LNA independent); cable:
    J2 -> pads -> J1 -> LNA; board: the on-board TX -> RX leakage (as if at J1, 60.7 dB below J2)."""
    if path == "loop":
        return LOOP_RX_DB_PGA0 + pga_db(pga)
    j1_to_rx = -CABLE_FS_J1_DBM + LNA_DB[lna] - (PGA_ANCHORS[1][-1] - pga_db(pga))
    return j1_to_rx - (CABLE_PADS_MEAS_DB if path == "cable" else BOARD_LEAK_DB)


def rx_paths(rfloop):
    """(main path, the other paths that may add): with rf_loopback_en the J1 path may or may not reach the mixer (0088 C.1: the line did not
    depend on the LNA code, which says it does not; `paths` measures it): for the clipping check it is counted in phase."""
    return ("loop", ("cable", "board")) if rfloop else ("cable", ("board",))


def rx_prediction(j2_lines_dbm, rfloop, lna, pga, capture_s=CONST_S - 1.5):
    main, extra = rx_paths(rfloop)
    amp = sum(10 ** ((l + path_db(p, lna, pga)) / 20) for l in j2_lines_dbm for p in (main,) + extra)
    noise = RX_NOISE_DBFS_HZ - 10 * math.log10(capture_s)
    return {"rx": [lna, pga], "path": main, "peak_dbfs": 20 * math.log10(amp), "lines_dbfs": [l + path_db(main, lna, pga) for l in j2_lines_dbm],
            "bin_noise_dbfs": noise}


def choose_rx(j2_lines_dbm, rfloop, capture_s=CONST_S - 1.5, target=RX_PEAK_TARGET_DBFS):
    """The highest RX gain whose predicted peak stays at or below target. RF loopback: LNA code 6 (the J1 path, if it reaches the mixer, is then
    weakest), PGA 15 .. 0; cable: every LNA / PGA pair by gain. Raises StopRun if none fits."""
    if rfloop:
        cands = [(6, p) for p in range(15, -1, -1)]
    else:
        cands = sorted(((l, p) for l in LNA_DB for p in range(16)), key=lambda lp: -path_db("cable", *lp))
    for lna, pga in cands:
        r = rx_prediction(j2_lines_dbm, rfloop, lna, pga, capture_s)
        if r["peak_dbfs"] <= target:
            return r
    raise StopRun("no RX gain keeps the predicted peak at or below %.0f dBFS" % target)


def tone_j2_dbm(gain, dbfs, scale=False):
    g = T.gain_scale_db(*gain) if scale else T.gain_limit_db(*gain)
    return T.FS_TONE_DBM_LOWEST + g + dbfs


def lo_j2_dbm(gain, c=0j):
    """The LO line at J2 (model, offset in phase with the leakage)."""
    leak = 10 ** ((T.LEAK_DBM_MEAS + T.MIXER_STEP_BEYOND_DB * max(gain[1] - 4, 0)) / 20)
    return 20 * math.log10(leak + abs(c) * 10 ** ((T.FS_TONE_DBM_LOWEST + T.gain_limit_db(*gain)) / 20))


def spec_lines_dbm(spec):
    """The J2 lines of a burst (model): the LO line (worst state of a pattern) and every tone."""
    states = [c for c, _ in spec["states"]] if spec.get("states") else [spec.get("c", 0j)]
    out = [max(lo_j2_dbm(spec["gain"], c) for c in states)]
    if spec.get("dbfs") is not None:
        out += [tone_j2_dbm(spec["gain"], spec["dbfs"]) + abs(spec.get("iq_gain_db", 0.0)) / 2 for _ in spec["tones"]]
    return out


def spec_pred_j2_dbm(spec, excess_db=0.0):
    """The limit prediction of a burst: the worst state, peak envelope (T.predict_j2_pep_dbm)."""
    states = [c for c, _ in spec["states"]] if spec.get("states") else [spec.get("c", 0j)]
    n = len(spec.get("tones") or ()) if spec.get("dbfs") is not None else 0
    return max(T.predict_j2_pep_dbm(*spec["gain"], c, spec.get("dbfs"), n, spec.get("iq_gain_db", 0.0), spec.get("format_worst", False), excess_db)
               for c in states)


def limit_reason(pred_j2, pads_db):
    return T.limit_reason(pred_j2) or T.j1_limit_reason(pred_j2, pads_db)


def pattern_text(states):
    return ";".join("%.6f,%.6f,%.3f" % (c.real, c.imag, s) for c, s in states)


def distinct_lengths(n, base=0.060, step=0.003):
    """n distinct state lengths in seconds, multiples of the 1 ms block of fit_pattern."""
    return [round(base + step * i, 3) for i in range(n)]


def burst_args(spec, pred_j2):
    """The txcal.sh burst arguments of a spec (gain, c or states, dbfs + tones, iq, txfe2, rfloop, rx, secs)."""
    args = ["burst", "--dac-gain", str(spec["gain"][0]), "--mixer-gain", str(spec["gain"][1]), "--mode-bits", "tx-driver", "--pred-dbm", "%.2f" % pred_j2,
            "--rec", "--rx-lna", str(spec["rx"][0]), "--rx-pga", str(spec["rx"][1])]
    if spec.get("states"):
        args += ["--pattern", '"%s"' % pattern_text(spec["states"])]
    else:
        c = spec.get("c", 0j)
        args += ["--i-dc", "%.6f" % c.real, "--q-dc", "%.6f" % c.imag]
        if spec.get("dbfs") is None:
            args.append("--zeros")
        else:
            args += ["--dbfs", "%g" % spec["dbfs"], "--tones", ",".join("%d" % f for f in spec["tones"])]
            if spec.get("iq_gain_db") or spec.get("iq_phase_deg"):
                args += ["--iq-gain-db", "%.4f" % spec.get("iq_gain_db", 0.0), "--iq-phase-deg", "%.4f" % spec.get("iq_phase_deg", 0.0)]
    if spec.get("txfe2") is not None:
        args += ["--txfe2", str(int(spec["txfe2"]))]
    if spec.get("rfloop", True):
        args.append("--rfloop")
    args += ["--seconds", "%g" % spec["secs"]]
    return args


def phasor(d):
    return complex(d["re"], d["im"])


def reading_lines(loop, spec):
    """Named RX levels of a reading for the jump watch and the results: 'lo' (the uncorrected LO line: the zero-offset state of a pattern, or the
    line of a constant burst without an offset) and 'tone_<f>'."""
    out = {}
    if spec.get("states"):
        for (c, _), st in zip(spec["states"], loop.get("states") or []):
            if c == 0:
                out["lo"] = st["dbfs"]
                break
    elif abs(spec.get("c", 0j)) == 0:
        out["lo"] = loop.get("leak_plus_dbfs")
    for k, v in (loop.get("lines") or {}).items():
        if k.startswith("tone_"):
            out[k] = v["dbfs"]
    return {k: v for k, v in out.items() if v is not None}


class JumpWatch:
    """Per line and RX setting: the rise over the first reading against the model's expected rise (+ JUMP_MARGIN_DB)."""

    def __init__(self, margin=JUMP_MARGIN_DB):
        self.first, self.margin, self.excess = {}, margin, 0.0

    def check(self, key, model_dbm, meas_dbfs):
        if key not in self.first:
            self.first[key] = (model_dbm, meas_dbfs)
            return None
        m0, r0 = self.first[key]
        rise, exp = meas_dbfs - r0, model_dbm - m0
        self.excess = max(self.excess, rise - exp)
        if rise > exp + self.margin:
            return "%s rose by %.1f dB, expected %.1f dB (+%.0f dB margin)" % (key, rise, exp, self.margin)
        return None


def expected_line_dbm(name, spec):
    if name == "lo":
        return lo_j2_dbm(spec["gain"])
    return tone_j2_dbm(spec["gain"], spec["dbfs"], scale=True)


def stats(v):
    v = np.asarray([x for x in v if x is not None], float)
    if not len(v):
        return None
    return {"n": int(len(v)), "median": float(np.median(v)), "mean": float(v.mean()), "std": float(v.std(ddof=1)) if len(v) > 1 else 0.0,
            "min": float(v.min()), "max": float(v.max())}


def format_verdict(r, d):
    """Q15a: r = the phasors of the states 0, +dI, -dI, +jdQ, -jdQ (and optionally +dI2, -dI2 with d2 = d[1]). Two's complement: the response to
    -d is the negative of the response to +d (ratio 1, 0 deg); an offset-binary word would turn -d into about +FS (the MSB flips): the -d response
    is then about 1/d times the +d response (tens of dB). A floor (truncation) to an 8-bit word with d2 not a multiple of 1/128 gives a ratio of
    ceil / floor of d2 in LSB (e.g. 3/2 = 3.5 dB for 2.5 LSB)."""
    out = {}
    pairs = (("I", 1, 2, d[0]), ("Q", 3, 4, d[0])) + ((("I_half_lsb", 5, 6, d[1]),) if len(r) >= 7 and len(d) > 1 else ())
    for name, kp, km, dd in pairs:
        gp, gm = (r[kp] - r[0]) / dd, (r[0] - r[km]) / dd
        q = gm / gp
        out[name] = {"g_plus_dbfs_per_fs": T.db(gp), "g_minus_dbfs_per_fs": T.db(gm), "minus_over_plus_db": T.db(q), "minus_over_plus_deg": math.degrees(np.angle(q))}
    gi = (r[1] - r[2]) / (2 * d[0])
    gq = (r[3] - r[4]) / (2 * d[0])
    out["q_over_i_db"], out["q_over_i_deg"] = T.db(gq / gi), math.degrees(np.angle(gq / gi))
    sym = all(abs(out[k]["minus_over_plus_db"]) < 1.0 and abs(out[k]["minus_over_plus_deg"]) < 10 for k in ("I", "Q"))
    ob = any(out[k]["minus_over_plus_db"] > 20 for k in ("I", "Q"))
    out["verdict"] = "two's complement (symmetric)" if sym else ("offset-binary signature (-d response >> +d)" if ob else "asymmetric (neither)")
    return out


def normalised_positions(states_phasors, i_ref_minus, i_ref_plus, ref_steps=REF_STEPS):
    """Q15b: the position of every state along the probed axis in steps, from the two references at -ref_steps and +ref_steps of the same
    capture: z = (r - r(-)) / (r(+) - r(-)) x 2 ref_steps - ref_steps (complex: the imaginary part is the response across the axis)."""
    rm, rp = states_phasors[i_ref_minus], states_phasors[i_ref_plus]
    return [(r - rm) / (rp - rm) * 2 * ref_steps - ref_steps for r in states_phasors]


def staircase_fit(k, z, quanta=(1, 2, 4, 8, 16)):
    """Q15b: fit z (the measured positions, real) of the commanded steps k by z = a q floor((k + phi) / q) + b for each quantum q (1 = a smooth
    response) and grid phase phi; the RMS residual per q. The verdict: the largest q whose residual is at most 1.5 x the smallest residual and at
    most a quarter of q (a staircase of 8 = an 8-bit DAC word, 1/128 FS, in steps of 1/1024)."""
    k, z = np.asarray(k, float), np.asarray(z, float)
    res = {}
    for q in quanta:
        best = None
        for phi in range(q):
            m = q * np.floor((k + phi) / q)
            A = np.c_[m, np.ones_like(m)]
            if np.linalg.matrix_rank(A) < 2:
                continue
            coef, *_ = np.linalg.lstsq(A, z, rcond=None)
            r = float(np.sqrt(np.mean((A @ coef - z) ** 2)))
            if best is None or r < best[0]:
                best = (r, phi, float(coef[0]), float(coef[1]))
        if best:
            res[q] = {"rms": best[0], "phase": best[1], "slope": best[2], "offset": best[3]}
    rmin = min(v["rms"] for v in res.values())
    ok = [q for q, v in res.items() if v["rms"] <= 1.5 * rmin + 1e-12 and (q == 1 or v["rms"] <= q / 4)]
    qbest = max(ok) if ok else 1
    jumps = [float(k[i + 1]) for i in range(len(k) - 1) if z[i + 1] - z[i] > max(2.0, 0.5 * qbest) and k[i + 1] - k[i] == 1]
    return {"fits": {str(q): v for q, v in res.items()}, "quantum_steps": qbest, "quantum_fs": qbest * DELTA_FS,
            "verdict": "smooth (finer than 1/1024 FS)" if qbest == 1 else "staircase of %d steps = 1/%d FS" % (qbest, round(1 / (qbest * DELTA_FS))),
            "jump_positions": jumps}


def quad2d_fit(x, y, p):
    """Q14: P = a x^2 + b y^2 + c x y + d x + e y + f (linear power) by least squares; the minimum if the form is positive definite."""
    x, y, p = (np.asarray(v, float) for v in (x, y, p))
    A = np.c_[x * x, y * y, x * y, x, y, np.ones_like(x)]
    a, b, c, d, e, f = np.linalg.lstsq(A, p, rcond=None)[0]
    H = np.array([[2 * a, c], [c, 2 * b]])
    out = {"coef": [float(v) for v in (a, b, c, d, e, f)]}
    if np.all(np.linalg.eigvalsh(H) > 0):
        xm, ym = np.linalg.solve(H, [-d, -e])
        pm = a * xm * xm + b * ym * ym + c * xm * ym + d * xm + e * ym + f
        out.update({"x_min": float(xm), "y_min": float(ym), "p_min": float(pm)})
    return out


def stored_c0(board_id, freq_mhz=F_MHZ):
    """The 0088 FSU correction at the lowest gain (g0 = 0 dB) of the per-board file."""
    c = B.stored_correction(board_id, freq_mhz * 1e6, 0, 0)
    if c is None:
        raise StopRun("no stored FSU correction at the lowest gain for %s (bench/hat_txcal/%s.json)" % (board_id, board_id))
    return c


def c_at(c0, gain, g_db=None):
    return T.scale_correction(c0, T.gain_scale_db(*gain) if g_db is None else g_db, 0.0)


# ---- board access ---------------------------------------------------------------------------------------------------------------------------------
class BoardRunner:
    """The real board through hat_txcal's helpers (ssh, txcal.sh)."""

    def __init__(self, a):
        self.a = a

    def setup(self, res, rx):
        return B.board_setup(res, self.a, offset_hz=self.a.tx_offset_hz, rx=rx)

    def burst(self, spec, args):
        b = B.TxBurst(*args)
        try:
            rc = b.finish(spec["secs"] + 120)
        except BaseException:
            b.stop()
            raise
        return {"rc": rc, "loop": b.loop, "temp_end_mc": b.temp_end, "placement": b.placement(), "tail": b.text()[-800:]}

    def end(self, res):
        return B.board_end(res)

    def sleep(self, s):
        time.sleep(s)


class Ctx:
    """One run: the runner, the jump watch, the readings."""

    def __init__(self, a, res, run):
        self.a, self.res, self.run, self.watch = a, res, run, JumpWatch()
        self.n = 0

    def take(self, spec, what=""):
        """One burst: the limit, the board, the checks (rc, capture, clipping, temperature, jump rule). Returns the reading."""
        pred = spec_pred_j2_dbm(spec, self.watch.excess)
        why = limit_reason(pred, self.a.pads_db)
        if why:
            raise StopRun("not started (%s): %s" % (what, why))
        args = burst_args(spec, pred)
        r = self.run.burst(spec, args)
        self.n += 1
        loop = r.get("loop") or {}
        rd = {"what": what, "gain": list(spec["gain"]), "rx": list(spec["rx"]), "rfloop": spec.get("rfloop", True), "pred_j2_dbm": round(pred, 2),
              "pred_j1_dbm": round(pred - self.a.pads_db, 2), "temp_end_mc": r.get("temp_end_mc"), "placement": r.get("placement"),
              "t": round(time.time(), 1), "loop": loop}
        for k in ("c", "dbfs", "tones", "iq_gain_db", "iq_phase_deg", "txfe2"):
            if spec.get(k) is not None:
                v = spec[k]
                rd[k] = [v.real, v.imag] if isinstance(v, complex) else v
        if spec.get("states"):
            rd["states_c"] = [[c.real, c.imag, s] for c, s in spec["states"]]
        if r.get("rc") != 0:
            e = StopRun("board burst exit %s (%s): %s" % (r.get("rc"), what, (r.get("tail") or "")[-500:]))
            e.reading = rd
            raise e
        if not loop:
            raise StopRun("no #loop metrics from the board (%s)" % what)
        if loop.get("clipped") or loop.get("peak_fs", 0) >= T.RX_CLIP_FS:
            e = StopRun("RX clipped (peak %.3f FS, %s): lower the RX gain" % (loop.get("peak_fs", 0), what))
            e.reading = rd
            raise e
        t = G4.temp_reason(r.get("temp_end_mc"))
        if t:
            raise StopRun(t)
        rd["levels"] = reading_lines(loop, spec)
        for name, lv in rd["levels"].items():
            j = self.watch.check((name, spec.get("rfloop", True), tuple(spec["rx"])), expected_line_dbm(name, spec), lv)
            if j:
                e = StopRun("jump rule (%s): %s" % (what, j))
                e.reading = rd
                raise e
        rd["excess_db"] = round(self.watch.excess, 2)
        print("  %-28s J1 pred %6.1f dBm  %s  peak %.4f FS" % (what, rd["pred_j1_dbm"], "  ".join("%s %.1f" % kv for kv in rd["levels"].items()),
                                                           loop.get("peak_fs", 0)), flush=True)
        return rd


def common_result(a, step):
    return {"step": step, "task": "0089", "start": datetime.now(timezone.utc).isoformat(), "commit": G4.git_commit() if not a.fake_commit else "test",
            "cabling": "J2 -> %g dB -> J1 (owner, task 0089); no FSU; fan on" % a.pads_db, "freq_mhz": a.freq_mhz, "tx_offset_hz": a.tx_offset_hz,
            "board_id": a.board_id,
            "limits": {"j1_limit_dbm": T.J1_LIMIT_DBM, "j2_limit_dbm": T.J2_LIMIT_DBM, "pads_db": a.pads_db, "jump_margin_db": JUMP_MARGIN_DB,
                       "fs_tone_dbm_lowest": T.FS_TONE_DBM_LOWEST, "leak_dbm": T.LEAK_DBM_MEAS, "mixer_steps_db": list(T.MIXER_STEPS_MEAS_DB),
                       "mixer_step_beyond_db": T.MIXER_STEP_BEYOND_DB, "rx_peak_target_dbfs": RX_PEAK_TARGET_DBFS, "temp_stop_mc": TEMP_STOP_MC}}


def write_result(name, res):
    OUT.mkdir(parents=True, exist_ok=True)
    res.pop("_synced", None)
    p = OUT / f"{name}.json"
    p.write_text(json.dumps(res, indent=1, default=str) + "\n")
    print(f"-> {p}")
    return p


def run_step(a, step, body, runner=None):
    """Common frame: the result, StopRun handling, the board `end` on every way out (also an interrupt), the summary file."""
    res = common_result(a, step)
    run = runner or BoardRunner(a)
    stop = None
    try:
        body(Ctx(a, res, run))
    except B.StopRun as e:          # also the 0088 driver's own (board_setup)
        stop = str(e)
        res["stop_reading"] = getattr(e, "reading", None)
        print("STOP:", stop, flush=True)
    except BaseException as e:
        stop = "interrupted: %r" % e
        raise
    finally:
        ok_end = run.end(res)
        res["stop"], res["end_ok"] = stop, ok_end
        if not a.no_write:
            write_result(step + (f"_{a.label}" if a.label else ""), res)
        else:
            a.last_result = res
    return 0 if stop is None and ok_end else 1


def spec(a, gain, rx, **kw):
    d = {"gain": tuple(gain), "rx": tuple(rx), "rfloop": a.path == "loop", "secs": CONST_S}
    d.update(kw)
    return d


def setup_rx(ctx, j2_lines, rfloop, capture_s, fixed=None):
    """The step's RX gain (fixed: --rx) and the board setup with it; recorded in the result."""
    if fixed:
        r = rx_prediction(j2_lines, rfloop, *fixed, capture_s)
        if r["peak_dbfs"] > RX_PEAK_TARGET_DBFS:
            raise StopRun("--rx %s: predicted peak %.1f dBFS above %.0f dBFS" % (fixed, r["peak_dbfs"], RX_PEAK_TARGET_DBFS))
    else:
        r = choose_rx(j2_lines, rfloop, capture_s)
    ctx.res.setdefault("rx_choice", []).append(r)
    ctx.run.setup(ctx.res, tuple(r["rx"]))
    return tuple(r["rx"])


# ---- the steps ------------------------------------------------------------------------------------------------------------------------------------
def body_paths(ctx):
    """Which path the RX sees. RF loopback at LNA 6 and 3 (PGA 8): the same level = the J1 path does not reach the mixer with rf_loopback_en
    (0088 C.1), 36 dB more at LNA 3 = it does; without rf_loopback_en (MODE 0x0F): the cable path alone (+ the board leak, 20 dB below); the
    zeros reading is Q15c (the LO line of an all-zero stream)."""
    a, g = ctx.a, ctx.a.gain
    lo = [lo_j2_dbm(g)]
    ctx.run.setup(ctx.res, (6, 8))
    rows = ctx.res["rows"] = []
    cab = choose_rx(lo, False)
    for rfloop, rx in ((True, (6, 8)), (True, (3, 8)), (False, (6, 8)), (False, tuple(cab["rx"]))):
        r = rx_prediction(lo, rfloop, *rx)
        if r["peak_dbfs"] > RX_PEAK_TARGET_DBFS:
            raise StopRun("paths: RX %s predicted peak %.1f dBFS" % (rx, r["peak_dbfs"]))
        rd = ctx.take(dict(spec(a, g, rx, rfloop=rfloop), c=0j), "zeros %s rx %s" % ("loop" if rfloop else "cable", rx))
        rd["model_rx_dbfs"] = r["lines_dbfs"][0]
        rows.append(rd)
    lv = [x["loop"].get("leak_plus_dbfs") for x in rows]
    ctx.res["summary"] = {"loop_6_8_dbfs": lv[0], "loop_3_8_dbfs": lv[1], "lna_dependence_db": lv[1] - lv[0],
                          "j1_path_in_loop_reading": "yes" if lv[1] - lv[0] > 6 else "no (within 6 dB of 0; 36 dB expected if it were)",
                          "cable_6_8_dbfs": lv[2], "cable_auto_dbfs": lv[3], "cable_auto_rx": list(cab["rx"]),
                          "cable_model_dbfs": [rows[2]["model_rx_dbfs"], rows[3]["model_rx_dbfs"]],
                          "loop_minus_cable_6_8_db": lv[0] - lv[2], "q15c_zeros_lo_dbfs_loop_6_8": lv[0]}


def scatter_specs(a, c, rx):
    g = a.gain
    return (dict(spec(a, g, rx), c=0j), dict(spec(a, g, rx), c=c), dict(spec(a, g, rx, secs=PATTERN_S), states=[(c, VERIFY_S[0]), (0j, VERIFY_S[1])]))


def body_scatter(ctx):
    """C.3: n readings of the uncorrected LO line, n with c(g), n pattern bursts (both in one capture: the corrected line in dB below the
    uncorrected one without the burst-to-burst variation)."""
    a = ctx.a
    c0 = stored_c0(a.board_id, a.freq_mhz)
    c = c_at(c0, a.gain)
    ctx.res.update({"c0": [c0.real, c0.imag], "gain": list(a.gain), "g_db": T.gain_scale_db(*a.gain), "c": [c.real, c.imag]})
    rx = setup_rx(ctx, [lo_j2_dbm(a.gain, c)], a.path == "loop", PATTERN_S - 1.5, a.rx)
    s_unc, s_cor, s_pat = scatter_specs(a, c, rx)
    rows = ctx.res["rows"] = {"const_uncorrected": [], "const_corrected": [], "pattern": []}
    if "const" in a.modes:
        for i in range(a.n):
            rows["const_uncorrected"].append(ctx.take(s_unc, "zeros %d" % i))
        for i in range(a.n):
            rows["const_corrected"].append(ctx.take(s_cor, "c(g) %d" % i))
    if "pattern" in a.modes:
        for i in range(a.n):
            rows["pattern"].append(ctx.take(s_pat, "pattern %d" % i))
    ctx.res["summary"] = scatter_summary(rows)


def scatter_summary(rows):
    out = {}
    u = [r["loop"].get("leak_plus_dbfs") for r in rows.get("const_uncorrected", [])]
    k = [r["loop"].get("leak_plus_dbfs") for r in rows.get("const_corrected", [])]
    if u:
        out["const_uncorrected_dbfs"] = stats(u)
    if k:
        out["const_corrected_dbfs"] = stats(k)
    if u and k:
        out["const_corrected_below_uncorrected_db"] = float(np.median(u) - np.median(k))
    pc = [r["loop"]["states"][0]["dbfs"] for r in rows.get("pattern", []) if r["loop"].get("states")]
    pu = [r["loop"]["states"][1]["dbfs"] for r in rows.get("pattern", []) if r["loop"].get("states")]
    if pc:
        out["pattern_corrected_dbfs"], out["pattern_uncorrected_dbfs"] = stats(pc), stats(pu)
        out["pattern_suppression_db"] = stats([b - a_ for a_, b in zip(pc, pu)])
        out["pattern_bin_noise_dbfs"] = stats([r["loop"]["states"][0]["stderr_dbfs"] for r in rows["pattern"] if r["loop"].get("states")])
    return out


def body_drift(ctx):
    """C.3: one pattern burst (c(g), 0) every interval for the duration, with the Pi temperature (the chip has no sensor)."""
    a = ctx.a
    c0 = stored_c0(a.board_id, a.freq_mhz)
    c = c_at(c0, a.gain)
    ctx.res.update({"c0": [c0.real, c0.imag], "gain": list(a.gain), "c": [c.real, c.imag], "minutes": a.minutes, "interval_s": a.interval_s})
    rx = setup_rx(ctx, [lo_j2_dbm(a.gain, c)], a.path == "loop", PATTERN_S - 1.5, a.rx)
    s_pat = scatter_specs(a, c, rx)[2]
    rows = ctx.res["rows"] = []
    t0 = time.time()
    n = max(1, int(round(a.minutes * 60 / a.interval_s)))
    for i in range(n):
        rows.append(ctx.take(s_pat, "drift %d / %d" % (i + 1, n)))
        wait = t0 + (i + 1) * a.interval_s - time.time()
        if wait > 0 and i + 1 < n:
            ctx.run.sleep(wait)
    ctx.res["summary"] = drift_summary(rows, t0)


def drift_summary(rows, t0):
    ok = [r for r in rows if r["loop"].get("states")]
    t = [(r["t"] - t0) / 60 for r in ok]
    pc = [r["loop"]["states"][0]["dbfs"] for r in ok]
    pu = [r["loop"]["states"][1]["dbfs"] for r in ok]
    temp = [r["temp_end_mc"] / 1000 if r.get("temp_end_mc") else None for r in ok]
    out = {"corrected_dbfs": stats(pc), "uncorrected_dbfs": stats(pu), "suppression_db": stats([u - c for c, u in zip(pc, pu)]),
           "temp_c": stats(temp), "series": [[round(x, 2), round(c, 2), round(u, 2), tc] for x, c, u, tc in zip(t, pc, pu, temp)]}
    if len(ok) >= 3:
        out["uncorrected_slope_db_per_min"] = float(np.polyfit(t, pu, 1)[0])
        out["suppression_slope_db_per_min"] = float(np.polyfit(t, [u - c for c, u in zip(pc, pu)], 1)[0])
    return out


def dacfmt_states(d):
    lens = distinct_lengths(7, 0.090, 0.007)
    st = [0j, d[0], -d[0], 1j * d[0], -1j * d[0], d[1], -d[1]]
    return list(zip([complex(s) for s in st], lens))


def body_dacfmt(ctx):
    """Q15a at the lowest TX gain (the only gain where an offset-binary reading of -d, about sqrt(2) FS, stays below the J1 limit): states 0,
    +-d in I and Q (d = 3/128 FS, a whole number of 8-bit LSB) and +-d2 in I (d2 = 2.5/128 FS: a floor to 8 bits shows as 3.5 dB asymmetry)."""
    a = ctx.a
    d = (3 / 128, 2.5 / 128)
    g = (0, 0)
    st = dacfmt_states(d)
    sp = dict(spec(a, g, (6, 8), secs=PATTERN_S), states=st, format_worst=True)
    rx = setup_rx(ctx, spec_lines_dbm(dict(sp, states=[(complex(math.sqrt(2), 0), 1)])), a.path == "loop", PATTERN_S - 1.5, a.rx)
    sp["rx"] = rx
    ctx.res.update({"gain": list(g), "d_fs": list(d), "states": [[c.real, c.imag, s] for c, s in st]})
    rows = ctx.res["rows"] = []
    for i in range(a.repeats):
        rd = ctx.take(sp, "format %d" % i)
        rd["format"] = format_verdict([phasor(s) for s in rd["loop"]["states"]], d)
        rows.append(rd)
    ctx.res["summary"] = {"verdicts": [r["format"]["verdict"] for r in rows],
                          "I_minus_over_plus_db": stats([r["format"]["I"]["minus_over_plus_db"] for r in rows]),
                          "Q_minus_over_plus_db": stats([r["format"]["Q"]["minus_over_plus_db"] for r in rows]),
                          "I_half_lsb_minus_over_plus_db": stats([r["format"]["I_half_lsb"]["minus_over_plus_db"] for r in rows]),
                          "q_over_i_db": stats([r["format"]["q_over_i_db"] for r in rows]),
                          "q_over_i_deg": stats([r["format"]["q_over_i_deg"] for r in rows])}


def dacstep_bursts(c_opt, k_max, axis, chunk=8, delta=DELTA_FS, ref=REF_STEPS):
    """Q15b: per burst the states 0, c_opt - ref d, k (a chunk of the steps -k_max .. k_max), c_opt + ref d along `axis` (1 or 1j)."""
    ks = list(range(-k_max, k_max + 1))
    out = []
    for i in range(0, len(ks), chunk):
        part = ks[i:i + chunk]
        cs = [0j, c_opt - ref * delta * axis] + [c_opt + k * delta * axis for k in part] + [c_opt + ref * delta * axis]
        out.append((part, list(zip(cs, distinct_lengths(len(cs))))))
    return out


def body_dacstep(ctx):
    a = ctx.a
    g = WORK_POINT if a.gain_given is None else a.gain
    c0 = stored_c0(a.board_id, a.freq_mhz)
    c_opt = c_at(c0, g)
    plan = {"I": dacstep_bursts(c_opt, a.k_max, 1), "Q": dacstep_bursts(c_opt, a.k_max, 1j)}
    worst = max((s for bl in plan.values() for _, st in bl for s in st), key=lambda s: abs(s[0]))
    rx = setup_rx(ctx, spec_lines_dbm({"gain": g, "c": worst[0]}), a.path == "loop", PATTERN_S - 1.5, a.rx)
    ctx.res.update({"gain": list(g), "c_opt": [c_opt.real, c_opt.imag], "delta_fs": DELTA_FS, "k_max": a.k_max, "ref_steps": REF_STEPS})
    out = ctx.res["axes"] = {}
    for ax, bursts in plan.items():
        ks, zs, lv, rows = [], [], [], []
        for part, st in bursts:
            rd = ctx.take(dict(spec(a, g, rx, secs=PATTERN_S), states=st), "dacstep %s %+d..%+d" % (ax, part[0], part[-1]))
            ph = [phasor(s) for s in rd["loop"]["states"]]
            z = normalised_positions(ph, 1, len(ph) - 1)
            rd["z"] = [[v.real, v.imag] for v in z]
            ks += part
            zs += [v.real for v in z[2:-1]]
            lv += [s["dbfs"] for s in rd["loop"]["states"][2:-1]]
            rows.append(rd)
        out[ax] = {"k": ks, "z": zs, "line_dbfs": lv, "fit": staircase_fit(ks, zs), "rows": rows}
    ctx.res["summary"] = {ax: {k: v["fit"][k] for k in ("verdict", "quantum_steps", "jump_positions")} | {"rms": {q: f["rms"] for q, f in v["fit"]["fits"].items()}}
                          for ax, v in out.items()}


def image_grid(center, span, n=5):
    return [round(center + span * (i / (n - 1) * 2 - 1), 4) for i in range(n)]


def body_image(ctx):
    """Q14: the TX image of a tone (+10 kHz) under a stream-side I/Q gain and phase imbalance: a coarse 5 x 5 grid (+-1 dB, +-5 deg), a
    quadratic fit of the image power, a fine 5 x 5 grid around the fit's minimum, a second fit; the uncorrected image against the best one."""
    a = ctx.a
    g = WORK_POINT if a.gain_given is None else a.gain
    base = dict(spec(a, g, (6, 8)), c=0j, dbfs=a.dbfs, tones=[a.tone_hz])
    rx = setup_rx(ctx, spec_lines_dbm(dict(base, iq_gain_db=max(abs(x) for x in a.coarse_gain))), a.path == "loop", CONST_S - 1.5, a.rx)
    base["rx"] = rx
    key = "%d" % a.tone_hz
    ctx.res.update({"gain": list(g), "dbfs": a.dbfs, "tone_hz": a.tone_hz})

    def grid(gs, ps, label):
        rows = []
        for gd in gs:
            for pd in ps:
                rd = ctx.take(dict(base, iq_gain_db=gd, iq_phase_deg=pd), "%s %+.3f dB %+.2f deg" % (label, gd, pd))
                ln = rd["loop"]["lines"]
                rd["image_db"] = ln["tx_image_db_" + key]
                rows.append(rd)
        fit = quad2d_fit([r.get("iq_gain_db", 0.0) for r in rows], [r.get("iq_phase_deg", 0.0) for r in rows],
                         [10 ** ((r["loop"]["lines"]["tx_image_" + key]["dbfs"] - r["loop"]["lines"]["tone_" + key]["dbfs"]) / 10) for r in rows])
        if "p_min" in fit:
            fit["image_db_min"] = -10 * math.log10(max(fit["p_min"], 1e-15))
        return rows, fit

    ref = ctx.take(dict(base), "no imbalance")
    coarse, fc = grid(a.coarse_gain, a.coarse_phase, "coarse")
    cg = float(np.clip(fc.get("x_min", 0.0), min(a.coarse_gain), max(a.coarse_gain)))
    cp = float(np.clip(fc.get("y_min", 0.0), min(a.coarse_phase), max(a.coarse_phase)))
    fine, ff = grid(image_grid(cg, a.fine_gain_db), image_grid(cp, a.fine_phase_deg), "fine")
    allr = coarse + fine
    best = max(allr, key=lambda r: r["image_db"])
    ref2 = ctx.take(dict(base), "no imbalance (end)")
    ctx.res.update({"reference": [ref, ref2], "coarse": coarse, "coarse_fit": fc, "fine": fine, "fine_fit": ff})
    ctx.res["summary"] = {"image_db_uncorrected": [ref["loop"]["lines"]["tx_image_db_" + key], ref2["loop"]["lines"]["tx_image_db_" + key]],
                          "image_db_best_reading": best["image_db"], "best_at": [best.get("iq_gain_db", 0.0), best.get("iq_phase_deg", 0.0)],
                          "fit_min_at": [ff.get("x_min"), ff.get("y_min")], "fit_image_db_min": ff.get("image_db_min"),
                          "rx_own_image_db_uncorrected": ref["loop"]["lines"]["tone_" + key]["dbfs"] - ref["loop"]["lines"]["rx_mirror_" + key]["dbfs"],
                          "bin_noise_dbfs": ref["loop"]["lines"]["bin_noise_dbfs"]}


def tank_values():
    """Q16: TXFE2 one field at a time, the other at its measured reset value (cap 3, res 7: 0x1F, read after a hardware reset; the datasheet's
    0x24 is not what the chip holds), nearest to the reset first; the reset again at the end."""
    cap0, res0 = T.TXFE2_RESET >> 3, T.TXFE2_RESET & 7
    near = lambda v0: sorted((v for v in range(8) if v != v0), key=lambda v: (abs(v - v0), v))      # noqa: E731
    out = [("reset", T.TXFE2_RESET)]
    out += [("cap %d" % v, (v << 3) | res0) for v in near(cap0)]
    out += [("res %d" % v, (cap0 << 3) | v) for v in near(res0)]
    out.append(("reset (end)", T.TXFE2_RESET))
    return out


def body_tank(ctx):
    a = ctx.a
    g = WORK_POINT if a.gain_given is None else a.gain
    c0 = stored_c0(a.board_id, a.freq_mhz)
    c = c_at(c0, g)
    tones = [float(f) for f in a.tones.split(",")]
    s_t = dict(spec(a, g, (6, 8)), c=0j, dbfs=a.dbfs2, tones=tones)
    rx = setup_rx(ctx, spec_lines_dbm(s_t), a.path == "loop", CONST_S - 1.5, a.rx)
    s_t["rx"] = rx
    s_p = dict(spec(a, g, rx, secs=PATTERN_S), states=[(c, VERIFY_S[0]), (0j, VERIFY_S[1])])
    ctx.res.update({"gain": list(g), "c": [c.real, c.imag], "tones_hz": tones, "dbfs_each": a.dbfs2})
    rows = ctx.res["rows"] = []
    vals = [x for x in tank_values() if a.tank_fields == "all" or x[0].startswith(("reset", a.tank_fields))]
    for name, v in vals:
        rt = ctx.take(dict(s_t, txfe2=v), "TXFE2 0x%02X %s tones" % (v, name))
        rp = ctx.take(dict(s_p, txfe2=v), "TXFE2 0x%02X %s null" % (v, name))
        rows.append({"name": name, "txfe2": v, "tones": rt, "null": rp})
    ctx.res["summary"] = tank_summary(rows, tones)


def tank_summary(rows, tones):
    k1, k2 = "%d" % tones[0], "%d" % tones[-1]
    ref = rows[0]["tones"]["loop"]["lines"]
    out = []
    for r in rows:
        ln = r["tones"]["loop"]["lines"]
        st = r["null"]["loop"].get("states") or [{"dbfs": None}, {"dbfs": None}]
        out.append({"name": r["name"], "txfe2": r["txfe2"], "lo_db": ln["lo"]["dbfs"] - ref["lo"]["dbfs"],
                    "gain_db": ln["tone_" + k1]["dbfs"] - ref["tone_" + k1]["dbfs"],
                    "flatness_db": (ln["tone_" + k2]["dbfs"] - ln["tone_" + k1]["dbfs"]) - (ref["tone_" + k2]["dbfs"] - ref["tone_" + k1]["dbfs"]),
                    "image_db": [ln["tx_image_db_" + k1], ln["tx_image_db_" + k2]],
                    "null_suppression_db": (st[1]["dbfs"] - st[0]["dbfs"]) if st[0]["dbfs"] is not None else None})
    return out


def body_mixer(ctx):
    """C.5: tx_mixer_gain over the list at dac 3: per code a tone burst (the step, uncorrected LO) and a pattern burst (c(g), 0): does c(g) with the
    measured steps hold? Above code 4 (not measured in 0088) c is scaled with the step this run measured (the tone in the RX)."""
    a = ctx.a
    mixers = [int(m) for m in a.mixers.split(",")]
    if mixers != sorted(mixers):
        raise StopRun("--mixers must increase")
    c0 = stored_c0(a.board_id, a.freq_mhz)
    gmax = (3, max(mixers))
    s_max = dict(spec(a, gmax, (6, 8)), c=0j, dbfs=a.dbfs, tones=[a.tone_hz])
    for m in mixers:                                                       # every planned burst checked before the first one
        why = limit_reason(spec_pred_j2_dbm(dict(s_max, gain=(3, m))), a.pads_db)
        if why:
            raise StopRun("mixer %d refused before the first burst: %s" % (m, why))
    rx = setup_rx(ctx, spec_lines_dbm(s_max), a.path == "loop", CONST_S - 1.5, a.rx)
    key = "%d" % a.tone_hz
    rows = ctx.res["rows"] = []
    t0 = None
    for m in mixers:
        g = (3, m)
        rt = ctx.take(dict(spec(a, g, rx), c=0j, dbfs=a.dbfs, tones=[a.tone_hz]), "mixer %d tone" % m)
        tone = rt["loop"]["lines"]["tone_" + key]["dbfs"]
        t0 = tone if t0 is None else t0
        g_run = T.gain_scale_db(3, mixers[0]) + (tone - t0)
        g_tab = T.gain_scale_db(*g) if g in T.GAIN_MEAS_DB else None
        row = {"mixer": m, "tone": rt, "g_table_db": g_tab, "g_run_db": g_run}
        for name, gd in (("table", g_tab), ("run", g_run)):
            if gd is None or (name == "run" and g_tab is not None and abs(g_run - g_tab) < a.rescale_db):
                continue
            c = c_at(c0, g, gd)
            rp = ctx.take(dict(spec(a, g, rx, secs=PATTERN_S), states=[(c, VERIFY_S[0]), (0j, VERIFY_S[1])]), "mixer %d c(g %s %.2f dB)" % (m, name, gd))
            st = rp["loop"]["states"]
            row["null_" + name] = {"c": [c.real, c.imag], "reading": rp, "suppression_db": st[1]["dbfs"] - st[0]["dbfs"]}
        rows.append(row)
    ctx.res["summary"] = [{"mixer": r["mixer"], "tone_step_db": r["g_run_db"] - T.gain_scale_db(3, mixers[0]), "g_table_db": r["g_table_db"],
                           "g_run_db": r["g_run_db"], "lo_dbfs": r["tone"]["loop"]["lines"]["lo"]["dbfs"],
                           "suppression_table_db": (r.get("null_table") or {}).get("suppression_db"),
                           "suppression_run_db": (r.get("null_run") or {}).get("suppression_db")} for r in rows]


# ---- plan (no board) --------------------------------------------------------------------------------------------------------------------------------
def plan_rows(a):
    """The worst burst of every step: J2 / J1 prediction and the RX choice (README table)."""
    c0 = B.stored_correction(a.board_id, a.freq_mhz * 1e6, 0, 0) or complex(0.5351, 0.4838)
    loop = a.path == "loop"
    rows = []

    def add(step, sp, cap):
        p = spec_pred_j2_dbm(sp)
        r = choose_rx(spec_lines_dbm(sp), loop, cap)
        rows.append({"step": step, "gain": list(sp["gain"]), "pred_j2_dbm": round(p, 1), "pred_j1_dbm": round(p - a.pads_db, 1),
                     "refused": limit_reason(p, a.pads_db), "rx": r["rx"], "rx_peak_dbfs": round(r["peak_dbfs"], 1),
                     "rx_strongest_dbfs": round(max(r["lines_dbfs"]), 1), "rx_bin_noise_dbfs": round(r["bin_noise_dbfs"], 1)})
    g30 = (3, 0)
    add("paths (zeros, dac 3)", {"gain": g30, "c": 0j}, CONST_S - 1.5)
    c30 = c_at(c0, g30)
    add("scatter / drift (c(g), 0)", {"gain": g30, "states": [(c30, 0.18), (0j, 0.09)]}, PATTERN_S - 1.5)
    add("dacfmt (lowest gain, offset-binary worst case)", {"gain": (0, 0), "states": dacfmt_states((3 / 128, 2.5 / 128)), "format_worst": True}, PATTERN_S - 1.5)
    cw = c_at(c0, WORK_POINT)
    worst = max((s for _, st in dacstep_bursts(cw, a.k_max, 1) + dacstep_bursts(cw, a.k_max, 1j) for s in st), key=lambda s: abs(s[0]))
    add("dacstep (working point)", {"gain": WORK_POINT, "states": [worst]}, PATTERN_S - 1.5)
    add("image (working point, +-1 dB)", {"gain": WORK_POINT, "c": 0j, "dbfs": a.dbfs, "tones": [a.tone_hz], "iq_gain_db": max(abs(x) for x in a.coarse_gain)},
        CONST_S - 1.5)
    add("tank tones (working point)", {"gain": WORK_POINT, "c": 0j, "dbfs": a.dbfs2, "tones": [float(f) for f in a.tones.split(",")]}, CONST_S - 1.5)
    add("tank / mixer null (working point)", {"gain": WORK_POINT, "states": [(cw, 0.18), (0j, 0.09)]}, PATTERN_S - 1.5)
    for m in [int(x) for x in a.mixers.split(",")]:
        add("mixer %d tone" % m, {"gain": (3, m), "c": 0j, "dbfs": a.dbfs, "tones": [a.tone_hz]}, CONST_S - 1.5)
    add("full-scale tone at the working point (NOT run)", {"gain": WORK_POINT, "c": 0j, "dbfs": 0.0, "tones": [a.tone_hz]}, CONST_S - 1.5)
    return rows


def cmd_plan(a):
    rows = plan_rows(a)
    for r in rows:
        print("%-50s gain %-6s J2 %+6.1f dBm  J1 %+6.1f dBm  %-9s RX %s peak %6.1f dBFS strongest %6.1f noise %6.1f" % (
            r["step"], tuple(r["gain"]), r["pred_j2_dbm"], r["pred_j1_dbm"], "REFUSED" if r["refused"] else "ok", tuple(r["rx"]), r["rx_peak_dbfs"],
            r["rx_strongest_dbfs"], r["rx_bin_noise_dbfs"]))
    return rows


STEPS = {"paths": body_paths, "scatter": body_scatter, "drift": body_drift, "dacfmt": body_dacfmt, "dacstep": body_dacstep, "image": body_image,
         "tank": body_tank, "mixer": body_mixer}


def floats(text):
    return [float(x) for x in text.split(",")]


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_0089", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan",) + tuple(STEPS))
    ap.add_argument("--pads-db", type=float, default=MIN_PADS_DB, help="J2 -> J1 attenuation (the owner's cabling; refused below 40)")
    ap.add_argument("--board-id", default=BOARD_ID)
    ap.add_argument("--label", default=None)
    ap.add_argument("--freq-mhz", type=float, default=F_MHZ)
    ap.add_argument("--tx-offset-hz", type=float, default=OFFSET_HZ)
    ap.add_argument("--path", choices=("loop", "cable"), default="loop", help="loop: rf_loopback_en on (MODE 0x0F); cable: off (J2 -> pads -> J1 only)")
    ap.add_argument("--rx", default=None, help="RX gain 'LNA,PGA' (default: chosen per step by choose_rx)")
    ap.add_argument("--dac-gain", type=int, default=None)
    ap.add_argument("--mixer-gain", type=int, default=None)
    ap.add_argument("--n", type=int, default=32, help="scatter: readings per series")
    ap.add_argument("--modes", default="const,pattern", help="scatter: const (uncorrected then corrected bursts) and / or pattern")
    ap.add_argument("--minutes", type=float, default=30.0)
    ap.add_argument("--interval-s", type=float, default=60.0)
    ap.add_argument("--repeats", type=int, default=3, help="dacfmt: bursts")
    ap.add_argument("--k-max", type=int, default=24, help="dacstep: steps -k .. +k of 1/1024 FS")
    ap.add_argument("--dbfs", type=float, default=-15.0, help="image / mixer: the tone level (reduced: the J1 limit)")
    ap.add_argument("--tank-fields", default="all", choices=("all", "cap", "res"), help="tank: sweep only this field (the reset rows always)")
    ap.add_argument("--dbfs2", type=float, default=-20.0, help="tank: the level of each of the two tones")
    ap.add_argument("--tone-hz", type=float, default=10000.0)
    ap.add_argument("--tones", default="4000,14000", help="tank: the two tones (no TX IM3 product on an image: 2 f1 - f2 = -6 kHz)")
    ap.add_argument("--coarse-gain", default="-1,-0.5,0,0.5,1")
    ap.add_argument("--coarse-phase", default="-5,-2.5,0,2.5,5")
    ap.add_argument("--fine-gain-db", type=float, default=0.15)
    ap.add_argument("--fine-phase-deg", type=float, default=1.0)
    ap.add_argument("--mixers", default="0,1,2,3,4")
    ap.add_argument("--rescale-db", type=float, default=0.3, help="mixer: a second null burst with the run's own step if it differs this much")
    ap.add_argument("--no-write", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--fake-commit", action="store_true", help=argparse.SUPPRESS)
    return ap


def parse(argv):
    a = build_parser().parse_args(argv)
    if a.pads_db < MIN_PADS_DB:
        raise SystemExit("--pads-db %g: the cabling of task 0089 has 40 dB between J2 and J1 (refused below)" % a.pads_db)
    a.gain_given = None if a.dac_gain is None and a.mixer_gain is None else (a.dac_gain or 0, a.mixer_gain or 0)
    a.gain = a.gain_given or (3, 0)
    T.txfe1_value(*a.gain)
    a.rx = tuple(int(v) for v in a.rx.split(",")) if a.rx else None
    a.modes = [m.strip() for m in a.modes.split(",")]
    a.coarse_gain, a.coarse_phase = floats(a.coarse_gain), floats(a.coarse_phase)
    a.last_result = None
    return a


def main(argv=None, runner=None):
    a = parse(argv)
    if a.step == "plan":
        cmd_plan(a)
        return 0
    rows = plan_rows(a)                                                   # the limits before the first step
    bad = [r for r in rows if r["refused"] and "NOT run" not in r["step"]]
    if bad:
        raise SystemExit("refused before the first step: %s" % "; ".join("%s: %s" % (r["step"], r["refused"]) for r in bad))
    return run_step(a, a.step, STEPS[a.step], runner)


if __name__ == "__main__":
    sys.exit(main())
