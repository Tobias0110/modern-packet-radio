# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0088 part C (SX1255 TX LO / DC calibration on the Pi HAT), the PC side: the FSU at J2, the board steps of tools/raspi-board/hat0088/txcal.sh.

    python3 -m bench.hat_txcal rfloop    --pads-db 20 --pads-watt 1 --board-id ID                 C.1 the chip's rf loopback with VBAT3 on (table)
    python3 -m bench.hat_txcal rxfloor   --pads-db 20 --pads-watt 1 --board-id ID                 C.1 RX noise floor, VBAT3 off / on (TX bits 0)
    python3 -m bench.hat_txcal leak      --pads-db 20 --pads-watt 1 --board-id ID [settings]      one reading (LO leakage, tone, image at J2)
    python3 -m bench.hat_txcal search    --pads-db 20 --pads-watt 1 --board-id ID [--dac-gain D --mixer-gain M]   C.3 the reference calibration
    python3 -m bench.hat_txcal gainsweep --pads-db 20 --pads-watt 1 --board-id ID                 C.4 TX gain steps with / without the correction
    python3 -m bench.hat_txcal freqs     --pads-db 20 --pads-watt 1 --board-id ID [--search]      C.4 428.5 / 430 / 431.5 MHz
    python3 -m bench.hat_txcal levels    --pads-db 20 --pads-watt 1 --board-id ID                 C.4 tone level -30 .. -6 dBFS, correction fixed
    python3 -m bench.hat_txcal repeat    --pads-db 20 --pads-watt 1 --board-id ID --condition TEXT   C.3 second power-up / temperature
    python3 -m bench.hat_txcal product   --pads-db 20 --pads-watt 1 --board-id ID                 C.5 tools/sx1255_txcal.py on the board, FSU watching
    python3 -m bench.hat_txcal compare   --pads-db 20 --pads-watt 1 --board-id ID [--loopback-json F]   C.5 J2 with the FSU and the loopback correction

CONDUCTED ONLY; the owner does all cabling. ONE cabling for all of C: J2 -> pads of at least 20 dB rated at least 1 W -> FSU RF input (FSU input
attenuation 20 dB, refused below; level offset = --pads-db, so every reading is the level AT J2), J1 terminated 50 ohm. The chip's TX is switched
on only inside txcal.sh _burst under `hat_pa.py run --tx`; every board step ends with the TX bits off and `hat_pa safe`; on any stop this driver
ends the burst, runs the board step `end` and exits 1.

Limits (computed before the first step; sx1255_txcal.py holds the model; README.md of hat0088 writes out the derivation):
  J2_LIMIT_DBM = +10 at J2 (group 4b); the FSU mixer then sees at most -30 dBm.
  Prediction of every burst before it starts: the worst-case strongest line = the full-scale level of the gain step (group 4b: -0.34 dBm at
  TXFE1 0x00, +3 dB per tx_dac_gain step, +2 dB per tx_mixer_gain step) + 20 log10 of the larger of (|offset| + leakage, in phase) and the tone
  amplitude. The leakage is the group 4b value (0.753 FS at the lowest gain) scaled with the gain until a reading at that gain exists; after a
  reading the measured LO line is used (the coherent sum with the offset). A burst whose prediction exceeds +10 dBm is not started.
  Gain steps (gainsweep, rfloop): a step whose LO or tone reading rises more than its nominal size + 2 dB over the previous step stops the run
  (3 dB step: more than 5 dB stops; group 4b); before a step the last reading + nominal step + 2 dB must stay <= +10 dBm.
  FSU overload flag: stop. Tone (when 20 dB above the floor) not at +10 kHz: stop (slot phase). Pi at 75 degC: stop.
Output: analysis/results/hat_txcal_0088/<step>[_<label>].json (small summaries) and the per-board file bench/hat_txcal/<board-id>.json
(entries of the FSU and the loopback method in one format, repeats; sx1255_txcal.append_entry). The board id: --board-id, else from the HAT
EEPROM's uuid as /proc/device-tree/hat shows it (read only; absent with force_eeprom_read=0); the EEPROM is never written.
"""
import argparse
import json
import math
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from bench import hat_group4 as G4

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import sx1255_txcal as T  # noqa: E402

OUT = REPO / "analysis" / "results" / "hat_txcal_0088"
BOARD_DIR = REPO / "bench" / "hat_txcal"
BOARD_SCRIPT = "tools/raspi-board/hat0088/txcal.sh"
F_LO = 430.000e6
TONE_HZ = G4.OFFSET_HZ            # 10 kHz: the tone checks of group 4 apply unchanged
J2_LIMIT_DBM = T.J2_LIMIT_DBM
JUMP_MARGIN_DB = T.JUMP_MARGIN_DB
FLOOR_MARGIN_DB = 6.0             # "at the floor": the LO window's maximum (POS detector) within 6 dB of the trace median
A0 = 0.25                         # the first probe step of the FSU search, FS
A_MIN = 2e-5                      # the smallest step: the FSU floor (about -84 dBm) is 6.6e-5 FS below the full-scale tone (-0.34 dBm)
MAX_READINGS = 30
COMPARE_TOL_DB = 6.0              # C.5: the loopback correction's residual at J2 within 6 dB of the FSU one (proposed; the owner may set another)
FREQS_MHZ = (428.5, 430.0, 431.5)
GAINS = ((0, 0), (1, 0), (2, 0), (3, 0), (3, 1), (3, 2), (3, 3), (3, 4))
RX_GAINS = ((6, 0), (6, 8), (6, 15), (1, 15))
LEVELS = tuple(float(x) for x in range(-30, -5, 3))
SWEEP = (40e3, 300.0)              # span, RBW: LO, tone at +10 kHz, image, floor in one sweep (about 1.1 s)


class StopRun(G4.StopRun):
    pass


# ---- pure functions (tested without hardware) -------------------------------------------------------------------------------------------------------
def parse_pairs(text):
    """"0,0 1,0 3,2" -> ((0, 0), (1, 0), (3, 2))."""
    return tuple(tuple(int(v) for v in p.split(",")) for p in text.split())


def step_db(prev, cur):
    """Nominal gain change from one (dac, mixer) step to the next."""
    return T.gain_db(*cur) - T.gain_db(*prev)


def gain_jump_reason(prev_dbm, prev_floor, cur_dbm, nominal_db, what):
    """A gain step whose reading rises more than nominal + JUMP_MARGIN_DB (prev clearly above the floor)."""
    if prev_dbm is None or prev_dbm - prev_floor < G4.TONE_SNR_DB:
        return None
    rise = cur_dbm - prev_dbm
    lim = max(nominal_db, 0.0) + JUMP_MARGIN_DB
    return None if rise <= lim else "%s rose by %.1f dB on a %.1f dB gain step (more than %.1f dB)" % (what, rise, nominal_db, lim)


def next_gain_reason(last_max_dbm, nominal_db):
    if last_max_dbm is None:
        return None
    worst = last_max_dbm + max(nominal_db, 0.0) + JUMP_MARGIN_DB
    return None if worst <= J2_LIMIT_DBM else "the next gain step could reach %.1f dBm (last %.1f dBm), above %+.0f dBm" % (worst, last_max_dbm, J2_LIMIT_DBM)


def predict_measured(lo_dbm_meas, dac, mixer, c=0j, tone_dbfs=None):
    """With a measured uncorrected LO line at this gain: the offset's line (|c| at the gain's full-scale level) added in phase to it, against the
    tone; without a measurement the model of sx1255_txcal."""
    if lo_dbm_meas is None:
        return T.predict_j2_dbm(dac, mixer, c.real, c.imag, tone_dbfs)
    fs = T.FS_TONE_DBM_LOWEST + T.gain_db(dac, mixer)
    lo = 10 ** (lo_dbm_meas / 20) + (10 ** ((fs + 20 * math.log10(abs(c))) / 20) if abs(c) > 0 else 0.0)
    tone = 10 ** ((fs + tone_dbfs) / 20) if tone_dbfs is not None else 0.0
    return 20 * math.log10(max(lo, tone, 1e-15))


def usable_levels(levels, c):
    """The tone levels that fit next to the offset (txcal_stream's clip rule); the others are skipped and reported."""
    ok, skip = [], []
    for lv in levels:
        try:
            T.S.check_levels(c.real, c.imag, lv)
            ok.append(lv)
        except ValueError:
            skip.append(lv)
    return ok, skip


def fsu_search(read, c0=0j, a0=A0, max_readings=MAX_READINGS, floor_margin_db=FLOOR_MARGIN_DB, a_min=A_MIN, max_dc=T.MAX_DC_FS, allowed=None,
               quad_passes=6):
    """The reference search (C.3). read(c) -> (lo_dbm, floor_dbm), one FSU reading per call. The LO power is quadratic in the offset
    (P = K |c - c*|^2 + floor, also with an I/Q imbalance as long as the cross term is small), so:
      1. quadratic passes: per axis (I, then Q) three readings c - a, c, c + a give the curvature and the vertex, which is read as a fourth point;
         the best of the points is kept; the step a is a0 until a curvature K is known, then sqrt((P_best - P_floor) / K), the distance
         to the optimum the excess over the floor implies, within [a_min, a0]; at most quad_passes passes;
      2. coordinate refinement: c +- h on I, then Q; the first improvement is kept, h halves when none;
    stop when the LO line is within floor_margin_db of the trace floor, after max_readings readings, or when h < a_min.
    allowed(c) False: that probe is not read (the limit); every reading is kept in the history."""
    hist = []
    st = {"floor": None}

    def clamp(c):
        return complex(float(np.clip(c.real, -max_dc, max_dc)), float(np.clip(c.imag, -max_dc, max_dc)))

    def n():
        return sum(1 for h in hist if "lo_dbm" in h)

    def R(c, phase):
        c = clamp(c)
        if allowed is not None and not allowed(c):
            hist.append({"c": [c.real, c.imag], "phase": phase, "refused": "prediction above the limit"})
            return None
        lo, fl = read(c)
        st["floor"] = fl
        hist.append({"c": [c.real, c.imag], "phase": phase, "lo_dbm": lo, "floor_dbm": fl})
        return lo

    best_c = clamp(c0)
    best = R(best_c, "start")
    if best is None:
        raise StopRun("the start point is refused by the limit")

    def at_floor():
        return st["floor"] is not None and best <= st["floor"] + floor_margin_db

    def done():
        return n() >= max_readings or at_floor()

    lin = lambda dbm: 10 ** (dbm / 10)  # noqa: E731
    st["k2"] = None

    def scale():
        """The probe step: a0 until a curvature is known, then the distance to the optimum the excess over the floor implies,
        sqrt((P - P_floor) / K) (P = K |c - c*|^2 + P_floor), within [a_min, a0]."""
        if st["k2"] is None:
            return float(a0)
        excess = lin(best) - (lin(st["floor"]) if st["floor"] is not None else 0.0)
        return float(np.clip(math.sqrt(max(excess, 0.0) / st["k2"]), a_min, a0))

    passes = 0
    while not done() and passes < quad_passes:
        passes += 1
        for ax in (1, 1j):
            if done() or n() + 2 > max_readings:
                break
            a = scale()
            cp, cm = clamp(best_c + a * ax), clamp(best_c - a * ax)
            pp, pm = R(cp, "quadratic"), R(cm, "quadratic")
            cands = [(best, best_c)] + [(p, c) for p, c in ((pp, cp), (pm, cm)) if p is not None]
            if pp is not None and pm is not None and n() < max_readings:
                k2 = (lin(pp) + lin(pm) - 2 * lin(best)) / (2 * a * a)
                if k2 > 0:
                    st["k2"] = k2
                    t = float(np.clip((lin(pm) - lin(pp)) / (4 * a * k2), -4 * a, 4 * a))
                    cv = clamp(best_c + t * ax)
                    pv = R(cv, "vertex")
                    if pv is not None:
                        cands.append((pv, cv))
            best, best_c = min(cands, key=lambda x: x[0])
    h = scale()
    while not done() and h >= a_min:
        improved = False
        for ax in (1, -1, 1j, -1j):
            if done():
                break
            p = R(best_c + h * ax, "refine")
            if p is not None and p < best:
                best, best_c, improved = p, clamp(best_c + h * ax), True
                break
        if not improved:
            h /= 2
    reason = "floor" if at_floor() else ("max_readings" if n() >= max_readings else "step below a_min")
    return {"correction": [best_c.real, best_c.imag], "best_dbm": best, "floor_dbm": st["floor"], "n_readings": n(), "stop_reason": reason,
            "readings": hist, "converged": reason in ("floor", "step below a_min")}


def compare_verdict(lo_fsu, lo_loop, lo_unc):
    d = lo_loop - lo_fsu
    return {"uncorrected_dbm": lo_unc, "fsu_dbm": lo_fsu, "loopback_dbm": lo_loop, "loopback_minus_fsu_db": d, "tolerance_db": COMPARE_TOL_DB,
            "within_tolerance": d <= COMPARE_TOL_DB, "fsu_suppression_db": lo_unc - lo_fsu, "loopback_suppression_db": lo_unc - lo_loop}


def board_id_from(arg, setup_lines):
    """--board-id, else the uuid of /proc/device-tree/hat (setup prints '#hat uuid = ...'); both given and different: refused."""
    uuid = next((l.split("=", 1)[1].strip() for l in setup_lines if l.startswith("#hat uuid")), "")
    if arg and uuid and uuid[:8] not in arg:
        print(f"note: --board-id {arg} does not contain the EEPROM uuid {uuid}; the given id is used", flush=True)
    if arg:
        return arg, uuid
    if uuid:
        return "hat-" + uuid[:8], uuid
    raise StopRun("no --board-id and no /proc/device-tree/hat/uuid on the board (force_eeprom_read=0): give --board-id")


def board_file(board_id):
    return BOARD_DIR / f"{board_id}.json"


def stored_correction(board_id, freq_hz=F_LO, dac=0, mixer=0, method="fsu"):
    p = board_file(board_id)
    if not p.exists():
        return None
    e = T.latest_entry(json.loads(p.read_text()), method, freq_hz, dac, mixer)
    return None if e is None else complex(*e["correction"])


# ---- board access ---------------------------------------------------------------------------------------------------------------------------------
def ssh_board(*args, timeout=180):
    r = subprocess.run(G4.SSH + ["cd work && bash " + BOARD_SCRIPT + " " + " ".join(args)], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def sync_up():
    for p in ("tools/raspi-board/hat0084", "tools/raspi-board/hat0088", "tools/sx1255_ctl.py", "tools/sx1255_txcal.py", "tools/hat_pa.py", "tools/i2s_file.py"):
        subprocess.run([str(G4.RASPI / "raspi-sync-up"), p], check=True, cwd=REPO)


class TxBurst(G4.Burst):
    """A board step of txcal.sh in a Popen (ssh -tt), the group 4 markers plus #loop and #predict."""

    def __init__(self, *args, command=None):
        self.lines, self.t, self.tone, self.temp_end, self.loop, self.result = [], {}, None, None, None, None
        self.ev = {k: threading.Event() for k in ("tx_on", "play", "tx_off", "pa_tx_on", "done")}
        cmd = G4.SSH[:1] + ["-tt"] + G4.SSH[1:] + [command or ("cd work && bash " + BOARD_SCRIPT + " " + " ".join(args))]
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            line = line.rstrip("\r\n")
            self.lines.append(line)
            if line.startswith("#loop "):
                self.loop = json.loads(line[6:])
            elif line.startswith("#txcal_result "):
                self.result = json.loads(line[14:])
            got = G4.parse_line(line)
            if got:
                k, v = got
                self.t[k] = time.time()
                if k == "temp_end":
                    self.temp_end = v
                elif k in self.ev:
                    self.ev[k].set()
        self.ev["done"].set()


def board_end(res):
    try:
        rc, out = ssh_board("end", timeout=90)
    except Exception as e:  # noqa: BLE001
        rc, out = None, repr(e)
    res["end"] = {"rc": rc, "summary": [l for l in out.splitlines() if l.startswith(("SUMMARY", "  FAIL", "#pa_status"))]}
    print("board end:", "ok" if rc == 0 else f"FAILED rc {rc}: tell the owner, the TX state is unverified", flush=True)
    return rc == 0


def board_setup(res, a, freq_mhz=None, offset_hz=0, rx=None):
    sync_up() if not res.get("_synced") else None
    res["_synced"] = True
    args = ["setup", "--freq-mhz", str(freq_mhz or a.freq_mhz), "--tx-offset-hz", str(int(offset_hz))]
    if rx:
        args += ["--rx-lna", str(rx[0]), "--rx-pga", str(rx[1])]
    rc, out = ssh_board(*args, timeout=150)
    lines = out.splitlines()
    res.setdefault("setups", []).append({"args": args, "rc": rc, "placement": next((l for l in lines if l.startswith("Placement:")), None),
                                         "words": next((l for l in lines if l.startswith("#words")), None),
                                         "items": [l for l in lines if l.startswith(("PASS", "FAIL", "INFO", "SUMMARY"))]})
    if rc != 0:
        print(out[-2500:])
        raise StopRun("board setup failed")
    bid, uuid = board_id_from(a.board_id, lines)
    res["board_id"], res["hat_uuid"] = bid, uuid or None
    a.board_id = bid
    return lines


def write_result(name, res):
    OUT.mkdir(parents=True, exist_ok=True)
    res.pop("_synced", None)
    p = OUT / f"{name}.json"
    p.write_text(json.dumps(res, indent=1, default=str) + "\n")
    print(f"-> {p}")


def common_result(a, step):
    return {"step": step, "start": datetime.now(timezone.utc).isoformat(), "cabling": "j2-pads-fsu, J1 50 ohm", "pads_db": a.pads_db, "pads_watt": a.pads_watt,
            "fsu_att_db": a.att, "commit": G4.git_commit(), "freq_mhz": a.freq_mhz,
            "limits": {"j2_limit_dbm": J2_LIMIT_DBM, "jump_margin_db": JUMP_MARGIN_DB, "fs_tone_dbm_lowest": T.FS_TONE_DBM_LOWEST,
                       "leak_dbm_lowest": T.LEAK_DBM_LOWEST, "dac_step_db": T.DAC_STEP_DB, "mixer_step_db": T.MIXER_STEP_DB, "max_dc_fs": T.MAX_DC_FS,
                       "clip_fs": T.S.CLIP_FS}}


def reading(fsu, a, *, c=0j, dbfs=None, gain=(0, 0), rfloop=False, mode_bits="tx-driver", rec=False, rx=None, pred_dbm=None, freq_mhz=None):
    """One burst and one FSU sweep at J2 (LO, tone at +10 kHz, image, floor); the limit checks; the board's #loop metrics with --rec."""
    f_lo = (freq_mhz or a.freq_mhz) * 1e6
    pred = pred_dbm if pred_dbm is not None else T.predict_j2_dbm(gain[0], gain[1], c.real, c.imag, dbfs)
    why = T.limit_reason(pred)
    if why:
        raise StopRun("not started: " + why)
    args = ["burst", "--i-dc", "%.6f" % c.real, "--q-dc", "%.6f" % c.imag, "--dac-gain", str(gain[0]), "--mixer-gain", str(gain[1]),
            "--mode-bits", mode_bits, "--pred-dbm", "%.2f" % pred]
    args += ["--zeros"] if dbfs is None else ["--dbfs", str(dbfs), "--tone-hz", str(int(TONE_HZ))]
    if rfloop:
        args.append("--rfloop")
    if rec:
        args.append("--rec")
    if rx:
        args += ["--rx-lna", str(rx[0]), "--rx-pga", str(rx[1])]
    if a.swap_slots:
        args.append("--swap-slots")
    secs = G4.burst_seconds(G4.sweep_time_est(*SWEEP) + 2.0 + (1.5 if rec else 0.0))
    b = TxBurst(*args, "--seconds", str(secs))
    r = None
    try:
        fsu.setup(f_lo, SWEEP[0], SWEEP[1], points=801, detector="POS", att=a.att, ref=J2_LIMIT_DBM, level_offset=a.pads_db)
        if not b.wait("play", 60):
            raise StopRun("the burst did not start: " + b.text()[-800:])
        fsu.single()
        fr, y = fsu.trace()
        ov = fsu.overload()
        r = G4.read_tx_trace(fr, y, lo=f_lo, offset=TONE_HZ)
        r.update({"c": [c.real, c.imag], "dbfs": dbfs, "gain": list(gain), "rfloop": rfloop, "mode_bits": mode_bits, "rx": list(rx) if rx else None,
                  "predicted_dbm": pred, "overload": ov["raw"], "freq_mhz": f_lo / 1e6})
        r["stop"] = G4.overload_reason(ov["raw"]) or G4.level_reason(r["max_dbm"])
        if dbfs is not None and not r["stop"]:
            r["stop"] = G4.tone_reason(r["tone_off_hz"], r["tone_dbm"], r["floor_dbm"])
        if r["stop"]:
            raise StopRun(r["stop"])
        r["rc"] = b.finish(secs + 60)
        r["temp_end_mc"], r["placement"], r["loop"] = b.temp_end, b.placement(), b.loop
        if r["rc"] != 0:
            raise StopRun(f"board burst exit {r['rc']}: {b.text()[-800:]}")
        t = G4.temp_reason(b.temp_end)
        if t:
            raise StopRun(t)
        lp = r["loop"] or {}
        print(f"  c ({c.real:+.4f}, {c.imag:+.4f}) gain {gain} {'zeros' if dbfs is None else f'{dbfs:+.0f} dBFS'}{' rfloop ' + mode_bits if rfloop else ''}: "
              f"LO {r['lo_dbm']:7.1f} dBm, tone {r['tone_dbm']:7.1f}, image {r['image_dbm']:7.1f}, floor {r['floor_dbm']:7.1f}, max {r['max_dbm']:6.1f} "
              f"(pred {pred:5.1f})" + (f"; RX leak {lp.get('leak_plus_dbfs', lp.get('dc_dbfs')):.1f} dBFS, peak {lp.get('peak_fs', 0):.3f}" if lp else ""), flush=True)
        return r
    except StopRun as e:
        e.reading = r
        b.stop()
        raise
    except BaseException:
        b.stop()
        raise


def run_cmd(a, step, body, label=None):
    """Common frame: result dict, FSU open, StopRun handling, the board `end` on every way out, the summary file."""
    res = common_result(a, step)
    fsu, stop = None, None
    try:
        fsu = G4.open_fsu(a) if step not in ("rxfloor",) else None
        if fsu:
            res["fsu"] = fsu.idn
        body(a, res, fsu)
    except StopRun as e:
        stop = str(e)
        res["stop_reading"] = getattr(e, "reading", None)
        print("STOP:", stop, flush=True)
    finally:
        if fsu:
            fsu.continuous()
            fsu.close()
        ok_end = board_end(res)
    res["stop"], res["end_ok"] = stop, ok_end
    write_result(step + (f"_{label}" if label else ""), res)
    return 0 if stop is None and ok_end else 1


# ---- the steps ------------------------------------------------------------------------------------------------------------------------------------
def body_leak(a, res, fsu):
    board_setup(res, a, offset_hz=a.tx_offset_hz, rx=a.rx)
    c = complex(a.i_dc, a.q_dc)
    if a.use_stored:
        c = stored_correction(a.board_id, a.freq_mhz * 1e6, *a.gain) or 0j
    res["reading"] = reading(fsu, a, c=c, dbfs=a.dbfs, gain=a.gain, rfloop=a.rfloop, mode_bits=a.mode_bits, rec=a.rec, rx=a.rx)


def body_rfloop(a, res, fsu):
    """C.1: for each LO offset, MODE variant, TX gain (increasing, the jump rule) and RX gain: J2 at the FSU and the chip's RX through its loop."""
    rows = res["rows"] = []
    res["plan"] = {"offsets_hz": a.offsets, "modes": a.modes, "gains": a.gains, "rx_gains": a.rx_gains, "dbfs": a.dbfs}
    for off in a.offsets:
        board_setup(res, a, offset_hz=off)
        for mode in a.modes:
            prev = None
            for i, g in enumerate(a.gains):
                nom = step_db(a.gains[i - 1], g) if i else 0.0
                why = next_gain_reason(prev["max_dbm"] if prev else None, nom)
                if why:
                    res.setdefault("stopped_steps", []).append({"offset": off, "mode": mode, "gain": g, "why": why})
                    print("  gain steps end here:", why, flush=True)
                    break
                pred = predict_measured(prev["lo_dbm"] + nom if prev else None, g[0], g[1], 0j, a.dbfs)
                for rx in a.rx_gains:
                    r = reading(fsu, a, dbfs=a.dbfs, gain=g, rfloop=True, mode_bits=mode, rec=True, rx=rx, pred_dbm=pred)
                    r["offset_hz"] = off
                    if prev:
                        for what, k in (("LO line", "lo_dbm"), ("tone", "tone_dbm")):
                            j = gain_jump_reason(prev[k], prev["floor_dbm"], r[k], nom, what)
                            if j:
                                rows.append(r)
                                raise StopRun(j)
                    rows.append(r)
                prev = rows[-1]
    res["table"] = [{"offset_hz": r["offset_hz"], "mode": r["mode_bits"], "gain": r["gain"], "rx": r["rx"], "j2_lo_dbm": r["lo_dbm"], "j2_tone_dbm": r["tone_dbm"],
                     "rx_leak_dbfs": (r["loop"] or {}).get("leak_plus_dbfs", (r["loop"] or {}).get("dc_dbfs")),
                     "rx_leak_mirror_dbfs": (r["loop"] or {}).get("leak_minus_dbfs"), "rx_bin_noise_dbfs": (r["loop"] or {}).get("bin_noise_dbfs"),
                     "rx_tone_dbfs": ((r["loop"] or {}).get("tone") or {}).get("tone_dbfs"), "rx_peak_fs": (r["loop"] or {}).get("peak_fs"),
                     "rx_clipped": (r["loop"] or {}).get("clipped")} for r in rows]


def body_rxfloor(a, res, fsu):
    rows = res["rows"] = []
    for rx in a.rx_gains:
        board_setup(res, a, rx=rx)
        for supply in (False, True):
            rc, out = ssh_board("rxfloor", "--seconds", "3", *(["--supply"] if supply else []), timeout=120)
            m = next((json.loads(l[6:]) for l in out.splitlines() if l.startswith("#loop ")), None)
            rows.append({"rx": list(rx), "vbat3": "on" if supply else "off", "rc": rc, "metrics": m,
                         "placement": next((l for l in out.splitlines() if l.startswith("Placement:")), None)})
            print(f"  RX {rx} VBAT3 {'on ' if supply else 'off'}: floor {(m or {}).get('floor_dbfs_hz')} dBFS/Hz, DC {(m or {}).get('dc_dbfs')} dBFS (rc {rc})", flush=True)
            if rc != 0:
                raise StopRun(f"rxfloor rc {rc}: {out[-600:]}")


def do_search(a, res, fsu, gain, freq_mhz=None, c0=0j, label=""):
    """C.3 at one gain and frequency; stores the entry (method fsu) in the per-board file."""
    why = T.search_box_reason(gain[0], gain[1], a.max_dc)
    if why:
        raise StopRun("search refused before the first step: " + why)
    t0 = time.time()
    unc = reading(fsu, a, gain=gain, freq_mhz=freq_mhz)               # the uncorrected LO at this gain: the reference
    meas = unc["lo_dbm"]

    def allowed(c):
        return T.limit_reason(predict_measured(meas, gain[0], gain[1], c)) is None

    def read(c):
        r = reading(fsu, a, c=c, gain=gain, freq_mhz=freq_mhz, pred_dbm=predict_measured(meas, gain[0], gain[1], c))
        return r["lo_dbm"], r["floor_dbm"]

    s = fsu_search(read, c0, a.a0, a.max_readings, max_dc=a.max_dc, allowed=allowed)
    fin = reading(fsu, a, c=complex(*s["correction"]), dbfs=a.ref_dbfs, gain=gain, freq_mhz=freq_mhz)   # the result with a reference tone
    fs = T.FS_TONE_DBM_LOWEST + T.gain_db(*gain)
    out = {"correction": s["correction"], "uncorrected_level": meas, "residual_level": s["best_dbm"], "suppression_db": meas - s["best_dbm"],
           "floor_level": s["floor_dbm"], "level_unit": "dBm at J2", "n_readings": s["n_readings"] + 2, "seconds": round(time.time() - t0, 1),
           "converged": s["converged"], "feasible": True, "stop_reason": s["stop_reason"]}
    entry = T.make_entry("fsu", a.board_id, (freq_mhz or a.freq_mhz) * 1e6, gain[0], gain[1], out, residual_dbc_fullscale=s["best_dbm"] - fs,
                         uncorrected_dbc_fullscale=meas - fs, with_tone=fin, readings=s["readings"], fullscale_dbm_model=fs)
    T.append_entry(board_file(a.board_id), entry, identity={"hat_uuid": res.get("hat_uuid")})
    print(f"search {label}: correction ({s['correction'][0]:+.4f}, {s['correction'][1]:+.4f}) FS, LO {meas:.1f} -> {s['best_dbm']:.1f} dBm "
          f"({s['best_dbm'] - fs:.1f} dBc to full scale), {out['n_readings']} readings, {out['seconds']:.0f} s, stop: {s['stop_reason']}", flush=True)
    return entry


def body_search(a, res, fsu):
    board_setup(res, a)
    res["entry"] = do_search(a, res, fsu, a.gain)


def body_gainsweep(a, res, fsu):
    """C.4: per gain step the uncorrected burst (reference tone) first, then the same with the stored correction."""
    board_setup(res, a)
    c = complex(a.i_dc, a.q_dc) if (a.i_dc or a.q_dc) else stored_correction(a.board_id, a.freq_mhz * 1e6, 0, 0)
    if c is None:
        raise StopRun("no stored correction at the lowest gain: run search first (or give --i-dc / --q-dc)")
    res["correction"] = [c.real, c.imag]
    rows, prev = res.setdefault("rows", []), None
    for i, g in enumerate(a.gains):
        nom = step_db(a.gains[i - 1], g) if i else 0.0
        why = next_gain_reason(prev["max_dbm"] if prev else None, nom)
        if why:
            res["stopped_at"] = {"gain": g, "why": why}
            print("  gain steps end here:", why, flush=True)
            break
        pred_u = predict_measured(prev["unc"]["lo_dbm"] + nom if prev else None, g[0], g[1], 0j, a.ref_dbfs)
        ru = reading(fsu, a, dbfs=a.ref_dbfs, gain=g, pred_dbm=pred_u)
        if prev:
            for what, k in (("LO line", "lo_dbm"), ("tone", "tone_dbm")):
                j = gain_jump_reason(prev["unc"][k], prev["unc"]["floor_dbm"], ru[k], nom, what)
                if j:
                    rows.append({"gain": list(g), "unc": ru})
                    raise StopRun(j)
        pred_c = predict_measured(ru["lo_dbm"], g[0], g[1], c, a.ref_dbfs)
        row = {"gain": list(g), "gain_db": T.gain_db(*g), "unc": ru}
        if T.limit_reason(pred_c):
            row["corr_skipped"] = T.limit_reason(pred_c)
        else:
            rc_ = reading(fsu, a, c=c, dbfs=a.ref_dbfs, gain=g, pred_dbm=pred_c)
            row.update({"corr": rc_, "lo_unc_dbc": ru["lo_dbm"] - ru["tone_dbm"], "lo_corr_dbc": rc_["lo_dbm"] - rc_["tone_dbm"],
                        "suppression_db": ru["lo_dbm"] - rc_["lo_dbm"]})
        row["max_dbm"] = max(ru["max_dbm"], row.get("corr", {}).get("max_dbm", -999))
        rows.append(row)
        prev = row
    res["summary"] = [{"gain": r["gain"], "gain_db": r.get("gain_db"), "lo_unc_dbm": r["unc"]["lo_dbm"], "tone_dbm": r["unc"]["tone_dbm"],
                       "lo_unc_dbc": r.get("lo_unc_dbc"), "lo_corr_dbc": r.get("lo_corr_dbc"), "suppression_db": r.get("suppression_db")} for r in rows if "unc" in r]


def body_freqs(a, res, fsu):
    c = stored_correction(a.board_id, F_LO, 0, 0) if a.board_id else None
    rows = res["rows"] = []
    for f in a.freqs:
        board_setup(res, a, freq_mhz=f)
        if c is None:
            c = stored_correction(a.board_id, F_LO, 0, 0)
        if c is None:
            raise StopRun("no stored correction at 430.000 MHz and the lowest gain: run search first")
        row = {"freq_mhz": f, "unc": reading(fsu, a, freq_mhz=f), "corr": reading(fsu, a, c=c, freq_mhz=f)}
        row["suppression_db"] = row["unc"]["lo_dbm"] - row["corr"]["lo_dbm"]
        if a.search:
            row["search"] = do_search(a, res, fsu, (0, 0), freq_mhz=f, c0=c, label=f"{f} MHz")
        rows.append(row)
    res["correction_430"] = [c.real, c.imag] if c is not None else None


def body_levels(a, res, fsu):
    board_setup(res, a)
    c = stored_correction(a.board_id, a.freq_mhz * 1e6, *a.gain)
    if c is None:
        raise StopRun("no stored correction at this frequency and gain: run search first")
    ok, skip = usable_levels(a.levels, c)
    res.update({"correction": [c.real, c.imag], "levels": ok, "skipped_levels_clip": skip})
    rows = res["rows"] = []
    rows.append({"dbfs": None, "corr": reading(fsu, a, c=c, gain=a.gain)})
    for lv in ok:
        rows.append({"dbfs": lv, "corr": reading(fsu, a, c=c, dbfs=lv, gain=a.gain)})
    for lv in (ok[0], ok[-1]) if ok else ():
        rows.append({"dbfs": lv, "unc": reading(fsu, a, dbfs=lv, gain=a.gain)})
    pts = [(r["dbfs"], r["corr"]["lo_dbm"]) for r in rows if r["dbfs"] is not None and "corr" in r]
    if len(pts) >= 3:
        x, y = np.array(pts).T
        slope = float(np.polyfit(x, y, 1)[0])
        res["residual_vs_level"] = {"slope_db_per_db": slope, "spread_db": float(y.max() - y.min()), "zeros_dbm": rows[0]["corr"]["lo_dbm"]}


def body_repeat(a, res, fsu):
    board_setup(res, a)
    c = stored_correction(a.board_id, a.freq_mhz * 1e6, *a.gain)
    if c is None:
        raise StopRun("no stored correction: run search first")
    ru, rc_ = reading(fsu, a, gain=a.gain), reading(fsu, a, c=c, gain=a.gain)
    rep = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "condition": a.condition, "freq_hz": a.freq_mhz * 1e6, "gain": list(a.gain),
           "correction": [c.real, c.imag], "uncorrected_dbm": ru["lo_dbm"], "corrected_dbm": rc_["lo_dbm"], "floor_dbm": rc_["floor_dbm"],
           "suppression_db": ru["lo_dbm"] - rc_["lo_dbm"], "pi_temp_end_mc": rc_.get("temp_end_mc")}
    T.append_entry(board_file(a.board_id), rep | {"board_id": a.board_id}, key="repeats")
    res["repeat"] = rep


def compare_readings(a, res, fsu, loop_entry):
    gain = (loop_entry["tx_dac_gain"], loop_entry["tx_mixer_gain"])
    c_f = stored_correction(a.board_id, loop_entry["freq_hz"], *gain)
    if c_f is None:
        raise StopRun("no FSU entry at this frequency and gain: run search first")
    c_l = complex(*loop_entry["correction"])
    unc, rf, rl = reading(fsu, a, gain=gain), reading(fsu, a, c=c_f, gain=gain), reading(fsu, a, c=c_l, gain=gain)
    v = compare_verdict(rf["lo_dbm"], rl["lo_dbm"], unc["lo_dbm"])
    v.update({"c_fsu": [c_f.real, c_f.imag], "c_loopback": [c_l.real, c_l.imag], "c_distance_fs": abs(c_f - c_l), "floor_dbm": rl["floor_dbm"]})
    res["compare"] = v
    print(f"compare: uncorrected {v['uncorrected_dbm']:.1f}, FSU correction {v['fsu_dbm']:.1f}, loopback correction {v['loopback_dbm']:.1f} dBm "
          f"(difference {v['loopback_minus_fsu_db']:+.1f} dB, tolerance {COMPARE_TOL_DB:.0f} dB: {'within' if v['within_tolerance'] else 'OUTSIDE'})", flush=True)


def body_compare(a, res, fsu):
    board_setup(res, a)
    if a.loopback_json:
        d = json.loads(Path(a.loopback_json).read_text())
        e = d.get("entry", d)
        if e.get("board_id") in (None, a.board_id):
            e["board_id"] = a.board_id
            T.append_entry(board_file(a.board_id), e)
    else:
        e = T.latest_entry(json.loads(board_file(a.board_id).read_text()), "loopback", a.freq_mhz * 1e6)
    if e is None:
        raise StopRun("no loopback entry: run product (or give --loopback-json)")
    res["loopback_entry"] = {k: e.get(k) for k in ("date", "correction", "suppression_db", "n_readings", "seconds", "converged", "feasible")}
    compare_readings(a, res, fsu, e)


def body_product(a, res, fsu):
    """C.5: tools/sx1255_txcal.py on the board (its own setup and end state), the FSU sweeping J2 meanwhile (stop above the limit), then compare."""
    sync_up()
    res["_synced"] = True
    if not a.board_id:
        raise StopRun("product needs --board-id (the tool writes it into the entry)")
    why = T.search_box_reason(*a.gain, a.max_dc)
    if why:
        raise StopRun("refused before the first step: " + why)
    cmd = ("cd work && python3 tools/sx1255_txcal.py --allow-tx --j2-pads-db %g --board-id %s --freq-mhz %g --dac-gain %d --mixer-gain %d "
           "--rx-lna %d --rx-pga %d --mode-bits %s --max-dc %g --out hat0088/txcal_loopback.json" % (
               a.pads_db, a.board_id, a.freq_mhz, a.gain[0], a.gain[1], a.loop_rx[0], a.loop_rx[1], a.mode_bits, a.max_dc))
    b = TxBurst(command=cmd)
    sweeps = []
    try:
        fsu.setup(a.freq_mhz * 1e6, SWEEP[0], SWEEP[1], points=801, detector="POS", att=a.att, ref=J2_LIMIT_DBM, level_offset=a.pads_db)
        while not b.ev["done"].is_set():
            fsu.single()
            fr, y = fsu.trace()
            ov = fsu.overload()
            sweeps.append({"t": time.time(), "max_dbm": float(y.max()), "overload": ov["raw"]})
            why = G4.overload_reason(ov["raw"]) or G4.level_reason(float(y.max()))
            if why:
                raise StopRun(why)
            if len(sweeps) > 400:
                raise StopRun("the tool runs longer than about 8 minutes")
        rc = b.finish(60)
    except StopRun:
        b.stop()
        raise
    finally:
        res["j2_watch"] = {"sweeps": len(sweeps), "max_dbm": max((s["max_dbm"] for s in sweeps), default=None)}
    res["tool_rc"], res["tool_tail"] = rc, b.text()[-2500:]
    if b.result is None:
        raise StopRun(f"no #txcal_result from the tool (rc {rc})")
    e = b.result["entry"]
    res["loopback_entry"] = e
    if rc != 0:
        raise StopRun(f"the tool ended with rc {rc}: {e.get('error')}")
    T.append_entry(board_file(a.board_id), e)
    board_setup(res, a)
    compare_readings(a, res, fsu, e)


STEPS = {"leak": body_leak, "rfloop": body_rfloop, "rxfloor": body_rxfloor, "search": body_search, "gainsweep": body_gainsweep, "freqs": body_freqs,
         "levels": body_levels, "repeat": body_repeat, "compare": body_compare, "product": body_product}


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_txcal", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=tuple(STEPS))
    ap.add_argument("--pads-db", type=float, required=True, help="attenuation between J2 and the FSU (the FSU level offset)")
    ap.add_argument("--pads-watt", type=float, required=True, help="power rating of the pads in W (at least 1)")
    ap.add_argument("--att", type=float, default=20.0, help="FSU RF input attenuation, dB (refused below 20)")
    ap.add_argument("--ip", default="192.168.10.10")
    ap.add_argument("--board-id", default=None)
    ap.add_argument("--label", default=None, help="suffix of the summary file name")
    ap.add_argument("--freq-mhz", type=float, default=F_LO / 1e6)
    ap.add_argument("--tx-offset-hz", type=float, default=0.0, help="leak: TX LO minus RX LO (0 or 20000)")
    ap.add_argument("--i-dc", type=float, default=0.0)
    ap.add_argument("--q-dc", type=float, default=0.0)
    ap.add_argument("--dbfs", type=float, default=None, help="leak / rfloop: tone level (rfloop default -12)")
    ap.add_argument("--ref-dbfs", type=float, default=-20.0, help="the reference tone of search's final reading and of gainsweep")
    ap.add_argument("--dac-gain", type=int, default=0)
    ap.add_argument("--mixer-gain", type=int, default=0)
    ap.add_argument("--rfloop", action="store_true")
    ap.add_argument("--rec", action="store_true")
    ap.add_argument("--rx", default=None, help="leak: RX gain 'LNA,PGA' codes (default: as setup, the lowest)")
    ap.add_argument("--mode-bits", choices=tuple(T.MODE_BITS), default="tx-driver")
    ap.add_argument("--use-stored", action="store_true", help="leak: apply the stored FSU correction of this frequency and gain")
    ap.add_argument("--offsets", default="20000,0", help="rfloop: TX LO offsets in Hz")
    ap.add_argument("--modes", default="tx-driver,tx-only", help="rfloop: MODE variants")
    ap.add_argument("--gains", default=" ".join("%d,%d" % g for g in GAINS), help="rfloop / gainsweep: 'dac,mixer ...' in increasing order")
    ap.add_argument("--rx-gains", default=" ".join("%d,%d" % g for g in RX_GAINS), help="rfloop / rxfloor: 'lna,pga ...'")
    ap.add_argument("--freqs", default=",".join(str(f) for f in FREQS_MHZ))
    ap.add_argument("--search", action="store_true", help="freqs: also search at each frequency")
    ap.add_argument("--levels", default=",".join("%g" % l for l in LEVELS))
    ap.add_argument("--condition", default=None, help="repeat: what changed (second power-up, fan off 45 degC, ...)")
    ap.add_argument("--max-readings", type=int, default=MAX_READINGS)
    ap.add_argument("--a0", type=float, default=A0)
    ap.add_argument("--max-dc", type=float, default=T.MAX_DC_FS)
    ap.add_argument("--loopback-json", default=None, help="compare: the tool's --out file (fetched with raspi-sync-down)")
    ap.add_argument("--loop-rx", default="6,0", help="product: RX gain of the loop 'LNA,PGA' (from the rfloop table)")
    ap.add_argument("--swap-slots", action="store_true")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    G4.check_att(a.att)
    G4.check_pads(a.pads_db, a.pads_watt)
    a.gain = (a.dac_gain, a.mixer_gain)
    T.txfe1_value(*a.gain)
    a.gains = parse_pairs(a.gains)
    a.rx_gains = parse_pairs(a.rx_gains)
    a.rx = parse_pairs(a.rx)[0] if a.rx else None
    a.loop_rx = parse_pairs(a.loop_rx)[0]
    a.offsets = [float(x) for x in a.offsets.split(",")]
    a.modes = [m.strip() for m in a.modes.split(",")]
    a.freqs = [float(x) for x in a.freqs.split(",")]
    a.levels = [float(x) for x in a.levels.split(",")]
    if a.step == "rfloop" and a.dbfs is None:
        a.dbfs = -12.0
    for g in a.gains:
        T.txfe1_value(*g)
    if any(T.gain_db(*q) < T.gain_db(*p) for p, q in zip(a.gains, a.gains[1:])):
        raise SystemExit("--gains must be in increasing order of gain")
    for m in a.modes:
        if m not in T.MODE_BITS:
            raise SystemExit(f"unknown mode {m}")
    if a.step == "repeat" and not a.condition:
        raise SystemExit("repeat needs --condition")
    # the limits before the first step: the a-priori predictions of every planned burst
    first = T.predict_j2_dbm(*a.gain, a.i_dc, a.q_dc, a.dbfs)
    if a.step in ("leak",) and T.limit_reason(first):
        raise SystemExit("refused before the first step: " + T.limit_reason(first))
    if a.step in ("search", "product") and T.search_box_reason(*a.gain, a.max_dc):
        raise SystemExit("refused before the first step: " + T.search_box_reason(*a.gain, a.max_dc))
    label = a.label or ({"search": "d%dm%d_%g" % (a.dac_gain, a.mixer_gain, a.freq_mhz)}.get(a.step))
    return run_cmd(a, a.step, STEPS[a.step], label)


if __name__ == "__main__":
    sys.exit(main())
