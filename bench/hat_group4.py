# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Group 4 of the HAT bring-up (task 0084; task 0087 item D), the PC side: the FSU at J2, the board steps of group4.sh.

    python3 -m bench.hat_group4 idle   --cabling j2-pads-fsu --pads-db 20 --pads-watt 1 [--d1 lit|dark|unseen --record-only]   4a
    python3 -m bench.hat_group4 tx     --cabling j2-pads-fsu --pads-db 20 --pads-watt 1 [--start-dbfs -30]                     4b
    python3 -m bench.hat_group4 rfloop --cabling j2-pads-fsu --pads-db 20 --pads-watt 1                                         4c (J2 still on the FSU)
    python3 -m bench.hat_group4 loop   --cabling j2-pads-j1  --pads-db 80 --pads-watt 1 --dbfs -30                              4c cable loopback

CONDUCTED ONLY; the owner does all cabling (`--cabling` states what the owner confirmed and is written into the results). The chip's TX is switched on
only inside group4.sh _burst, under `hat_pa.py run --tx` (GPIO23 low, GPIO22 high); every board step ends with the TX bits off and `hat_pa safe`; on any
stop this driver ends the burst, runs the board step `end` and exits 1. `--pads-db` is the attenuation between J2 and the FSU (or J1): required; the FSU
level offset is set to it, so every reading is the level AT J2. `--att` (FSU input attenuation) defaults to 20 dB and is REFUSED below 20 (CLAUDE.md);
`--pads-watt` (what the owner confirms the pads are rated for) is REFUSED below 1 W (+25 dBm into 20 dB dissipates about 0.3 W).

Limits (constants below; derivation from docs/hardware/hat-datasheet-notes.md section 5):
  J2_BOUND_DBM = +25    planning upper bound of U4's output (P1dB +23.5 dBm at 600 MHz + about 2 dB to saturation - FL1 0.8 dB, rounded up; section 2).
  IDLE_LIMIT_DBM = -30  at J2 with the chip's TX off: U4's own noise is about -104 dBm in 34 kHz, the chip's leakage unknown; anything above -30 dBm is
                        unexpected (74 dB above the estimate): stop.
  TX_LIMIT_DBM = +10    at J2 in 4b at the lowest TX gain: the estimate at a full-scale tone is about -8 dBm (+7 dBm saturated - 39 dB gain range + 24.4 dB
                        U4 - 0.8 dB FL1), so the limit is 18 dB above it and 15 dB below the bound; with 20 dB pads and 20 dB FSU attenuation the FSU
                        mixer then sees at most -30 dBm. Computed BEFORE the first step; the predicted level of every step (estimate at 0 dBFS + the
                        stream level) is written into the result.
  STEP_DB = 3           the stream level rises in steps of 3 dB; a reading that rises by more than STEP_DB + JUMP_MARGIN_DB (2 dB) over the previous tone
                        reading is unexpected: stop. Before a step is started, the last reading + STEP_DB + JUMP_MARGIN_DB must stay <= TX_LIMIT_DBM.
  FSU overload flag (RF, IF, trace, input protection): stop.
  A tone that is at least 20 dB above the floor must lie within 1.5 kHz of +10 kHz above the LO (at -10 kHz: the slot phase / sign is wrong): stop.
  Loop: the level at J1 (max J2 level of tx.json at that stream level minus the pads) must be <= -33 dBm (-30 dBm of task 0087 less 3 dB margin);
  the first loop run needs pads >= 80 dB; lower pads only after a loop reading exists in loop.json.
Output: analysis/results/hat_bringup_0084/group4/{idle,tx,loop,rfloop}.json (small summaries; the captures stay on the board and are deleted).
"""
import argparse
import json
import math
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "hat_bringup_0084" / "group4"
G3_BOARD = REPO / "analysis" / "results" / "hat_bringup_0084" / "group3" / "board.json"
RASPI = REPO / "tools" / "raspi-board"
BOARD_SCRIPT = "tools/raspi-board/hat0084/group4.sh"
F_LO = 430.000e6
OFFSET_HZ = 10e3
J2_BOUND_DBM = +25.0
IDLE_LIMIT_DBM = -30.0
TX_LIMIT_DBM = +10.0
EST_FULLSCALE_DBM = -8.0          # section 5: lowest TX gain, full-scale tone
STEP_DB = 3.0
JUMP_MARGIN_DB = 2.0
MIN_ATT_DB = 20.0
MIN_PADS_WATT = 1.0
TONE_TOL_HZ = 1500.0
TONE_SNR_DB = 20.0
J1_LIMIT_DBM = -30.0
J1_MARGIN_DB = 3.0
LOOP_FIRST_PADS_DB = 80.0
TEMP_STOP_MC = 75000
MAX_BURST_S = 10.0
SUPPLY_MAX_S = 120.0
CABLINGS = ("j2-pads-fsu", "j2-pads-j1")
D1_VALUES = ("lit", "dark", "unseen")


class StopRun(Exception):
    """Something exceeded a limit or is unexpected: end the burst, run `end` on the board, write the result, exit 1."""


# ---- pure functions (tested without hardware) -------------------------------------------------------------------------------------------------------
def check_att(att):
    if att < MIN_ATT_DB:
        raise SystemExit(f"FSU input attenuation {att} dB refused: at least {MIN_ATT_DB:.0f} dB (CLAUDE.md)")


def check_pads(pads_db, pads_watt):
    if pads_watt < MIN_PADS_WATT:
        raise SystemExit(f"pads rated {pads_watt} W refused: at least {MIN_PADS_WATT:.0f} W")
    if pads_db < 20.0:
        raise SystemExit(f"pads {pads_db} dB refused: at least 20 dB between J2 and anything")


def idle_reason(max_dbm):
    return None if max_dbm <= IDLE_LIMIT_DBM else f"{max_dbm:.1f} dBm at J2 with the chip's TX off is above {IDLE_LIMIT_DBM:.0f} dBm"


def tx_levels(start_dbfs, stop_dbfs=0.0, step=STEP_DB):
    """The stream levels in dBFS: start, +step, ... up to stop (the last step shortened to land on stop)."""
    if start_dbfs > stop_dbfs:
        raise ValueError("start above stop")
    out, x = [], float(start_dbfs)
    while x < stop_dbfs - 1e-9:
        out.append(round(x, 6))
        x += step
    out.append(float(stop_dbfs))
    return out


def predicted_dbm(dbfs):
    return EST_FULLSCALE_DBM + dbfs


def level_reason(max_dbm):
    """Any reading in a 4b trace above the TX limit."""
    return None if max_dbm <= TX_LIMIT_DBM else f"{max_dbm:.1f} dBm at J2 is above the limit {TX_LIMIT_DBM:+.0f} dBm"


def tone_reason(tone_off_hz, tone_dbm, floor_dbm):
    """The tone (the larger of the windows at +-10 kHz) must be at +10 kHz when it is clearly above the floor."""
    if tone_dbm - floor_dbm < TONE_SNR_DB:
        return None
    if abs(tone_off_hz - OFFSET_HZ) <= TONE_TOL_HZ:
        return None
    side = "at -10 kHz (slot phase or sign mirrored: use --swap-slots)" if abs(tone_off_hz + OFFSET_HZ) <= TONE_TOL_HZ else "not at +10 kHz"
    return f"tone {tone_off_hz:+.0f} Hz from the LO, {side}"


def jump_reason(prev_tone_dbm, prev_floor_dbm, tone_dbm):
    """A step (STEP_DB) that rises more than STEP_DB + JUMP_MARGIN_DB over the previous reading, when that was clearly above the floor."""
    if prev_tone_dbm is None or prev_tone_dbm - prev_floor_dbm < TONE_SNR_DB:
        return None
    rise = tone_dbm - prev_tone_dbm
    return None if rise <= STEP_DB + JUMP_MARGIN_DB else f"a {STEP_DB:.0f} dB step rose by {rise:.1f} dB (more than {STEP_DB + JUMP_MARGIN_DB:.0f} dB)"


def next_step_reason(last_tone_dbm):
    """Before a step: even the unexpected-rise bound over the last reading must stay below the limit."""
    if last_tone_dbm is None:
        return None
    worst = last_tone_dbm + STEP_DB + JUMP_MARGIN_DB
    return None if worst <= TX_LIMIT_DBM else f"the next step could reach {worst:.1f} dBm (last reading {last_tone_dbm:.1f} dBm), above {TX_LIMIT_DBM:+.0f} dBm"


def overload_reason(ov):
    return None if not ov else f"FSU overload flag {ov}"


def temp_reason(temp_mc):
    return None if temp_mc is None or temp_mc < TEMP_STOP_MC else f"Pi at {temp_mc} mC (limit {TEMP_STOP_MC})"


def read_tx_trace(fr, y, lo=F_LO, offset=OFFSET_HZ):
    """One 4b sweep centred on the LO: tone at +offset (and where the larger of the +-offset windows is), image, LO, floor, trace maximum."""
    fr, y = np.asarray(fr), np.asarray(y)
    win = lambda c, w=2500.0: y[np.abs(fr - c) <= w]
    plus, minus = win(lo + offset), win(lo - offset)
    fp = fr[np.abs(fr - (lo + offset)) <= 2500.0][int(np.argmax(plus))]
    fm = fr[np.abs(fr - (lo - offset)) <= 2500.0][int(np.argmin(-minus))]
    if plus.max() >= minus.max():
        tone, f_tone = float(plus.max()), float(fp)
    else:
        tone, f_tone = float(minus.max()), float(fm)
    image = float(minus.max() if f_tone > lo else plus.max())
    keep = (np.abs(fr - lo) > 3e3) & (np.abs(np.abs(fr - lo) - offset) > 3e3)
    return {"tone_dbm": tone, "tone_off_hz": f_tone - lo, "image_dbm": image, "lo_dbm": float(win(lo, 1000.0).max()),
            "floor_dbm": float(np.median(y[keep])), "max_dbm": float(y.max())}


def harmonic_dbm(fr, y, f_center, width=100e3):
    fr, y = np.asarray(fr), np.asarray(y)
    return float(y[np.abs(fr - f_center) <= width].max())


def fit_relation(rows):
    """Stream level -> J2 level over the tone rows that are at least TONE_SNR_DB above their floor: slope, and the level at 0 dBFS."""
    pts = [(r["dbfs"], r["tone_dbm"]) for r in rows if r.get("dbfs") is not None and r["tone_dbm"] - r["floor_dbm"] >= TONE_SNR_DB]
    if len(pts) < 3:
        return {"n": len(pts), "slope": None, "dbm_at_0dbfs": None, "rms_residual_db": None}
    x, y = np.array(pts).T
    slope, icpt = np.polyfit(x, y, 1)
    return {"n": len(pts), "slope": float(slope), "dbm_at_0dbfs": float(icpt), "rms_residual_db": float(np.sqrt(np.mean((y - (slope * x + icpt)) ** 2)))}


def tx_j2_level(tx, dbfs):
    """The strongest J2 line of tx.json at that stream level (the sweep maximum: tone or LO leakage, whichever is higher; 4b found the LO leakage
    at about -2.8 dBm, above the tone below -3 dBFS), repeated readings included; refuses a level that was not measured."""
    vals = [max(r["tone_dbm"], r.get("max_dbm", r["tone_dbm"]), r.get("lo_dbm") or -999.0) for r in tx.get("rows", [])
            if r.get("dbfs") is not None and abs(r["dbfs"] - dbfs) < 0.05 and r.get("tone_dbm") is not None]
    if not vals:
        raise SystemExit(f"tx.json has no reading at {dbfs} dBFS: measure it in 4b first")
    return max(vals)


def j1_level(tx, dbfs, pads_db):
    return tx_j2_level(tx, dbfs) - pads_db


def check_loop(j1_dbm, pads_db, prev_loop):
    """Refusals of the loop step. prev_loop: the parsed loop.json (or None)."""
    lim = J1_LIMIT_DBM - J1_MARGIN_DB
    if j1_dbm > lim:
        raise SystemExit(f"level at J1 {j1_dbm:.1f} dBm is above {lim:.0f} dBm: refused (more pads or a lower stream level)")
    has_reading = bool(prev_loop and prev_loop.get("runs"))
    if pads_db < LOOP_FIRST_PADS_DB and not has_reading:
        raise SystemExit(f"the first loop run needs at least {LOOP_FIRST_PADS_DB:.0f} dB between J2 and J1 (got {pads_db}); lower pads only after a reading")


def group3_gain_db(path=G3_BOARD, f_hz=F_LO):
    """Group 3's calibration: chip dBFS minus level at J1 in dBm at 430.000 MHz."""
    b = json.loads(Path(path).read_text())
    for p in b["x1_response"]:
        if round(p["freq_hz"]) == round(f_hz):
            return float(p["gain_db"])
    raise SystemExit(f"{path}: no calibration point at {f_hz / 1e6:.3f} MHz")


def rfloop_pass(burst_max_dbm, idle_ref_dbm):
    """Nothing on air: J2 shows nothing above the 4a idle level + 3 dB."""
    return burst_max_dbm <= idle_ref_dbm + 3.0


def supply_seconds(plan):
    """Seconds of the supply step: the sum of the (estimated) sweep times * 1.3 + 10 s, at most SUPPLY_MAX_S (refused beyond)."""
    s = math.ceil(sum(sweep_time_est(span, rbw) for _, _, span, rbw in plan) * 1.3 + 10)
    if s > SUPPLY_MAX_S:
        raise SystemExit(f"the sweeps need {s} s of supply, more than {SUPPLY_MAX_S:.0f} s")
    return s


def sweep_time_est(span, rbw):
    return max(0.02, 2.5 * span / rbw ** 2)


def parse_line(line):
    """A line of the board's output -> (marker, value) or None. Markers: tx_on, play, tx_off, pa_tx_on (the JSON state event of hat_pa), temp_end."""
    line = line.strip().replace("\r", "")
    if line.startswith("#tx on"):
        return "tx_on", line.split()[2] if len(line.split()) > 2 else None
    if line.startswith("#play started"):
        return "play", None
    if line.startswith("#tx off"):
        return "tx_off", None
    m = re.match(r"#temp_end (\d+)", line)
    if m:
        return "temp_end", int(m.group(1))
    m = re.match(r"#tone \S+ \S+ (\{.*\})$", line)
    if m:
        return "tone", json.loads(m.group(1))
    if line.startswith("{"):
        try:
            d = json.loads(line)
        except ValueError:
            return None
        if d.get("event") == "state" and d.get("state") == "tx_on":
            return "pa_tx_on", d.get("t")
    return None


# ---- board access -------------------------------------------------------------------------------------------------------------------------------
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "raspi"]


def ssh_board(*args, timeout=120):
    r = subprocess.run(SSH + ["cd work && bash " + BOARD_SCRIPT + " " + " ".join(args)], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def sync_up():
    for p in ("tools/raspi-board/hat0084", "tools/sx1255_ctl.py", "tools/hat_pa.py", "tools/i2s_file.py"):
        subprocess.run([str(RASPI / "raspi-sync-up"), p], check=True, cwd=REPO)


def git_commit():
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=REPO).stdout.strip()


class Burst:
    """A board step in a Popen (ssh -tt: closing the connection hangs up the remote session, hat_pa then ends the hold with GPIO22 low first)."""

    def __init__(self, *args):
        self.lines, self.t, self.ev, self.tone, self.temp_end = [], {}, {k: threading.Event() for k in ("tx_on", "play", "tx_off", "pa_tx_on", "done")}, None, None
        cmd = SSH[:1] + ["-tt"] + SSH[1:] + ["cd work && bash " + BOARD_SCRIPT + " " + " ".join(args)]
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            line = line.rstrip("\r\n")
            self.lines.append(line)
            got = parse_line(line)
            if got:
                k, v = got
                self.t[k] = time.time()
                if k == "tone":
                    self.tone = v
                elif k == "temp_end":
                    self.temp_end = v
                else:
                    self.ev[k].set()
        self.ev["done"].set()

    def wait(self, key, timeout):
        return self.ev[key].wait(timeout)

    def finish(self, timeout):
        self.ev["done"].wait(timeout)
        try:
            return self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.stop()
            return None

    def stop(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.p.kill()

    def text(self):
        return "\n".join(self.lines)

    def placement(self):
        return next((l for l in self.lines if l.startswith("Placement:")), None)


def board_end(res):
    """The board step `end` (TX bits off, hat_pa safe, status must say row 1); the result of it goes into the result file."""
    try:
        rc, out = ssh_board("end", timeout=90)
    except Exception as e:  # noqa: BLE001
        rc, out = None, repr(e)
    res["end"] = {"rc": rc, "summary": [l for l in out.splitlines() if l.startswith(("SUMMARY", "  FAIL", "#pa_status"))]}
    print("board end:", "ok" if rc == 0 else f"FAILED rc {rc}: tell the owner, the TX state is unverified", flush=True)
    return rc == 0


def write_result(name, res):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(res, indent=1, default=str))
    print(f"-> {OUT / (name + '.json')}")


def open_fsu(a):
    from bench.fsu import FSU
    return FSU(a.ip)


def fsu_sweep(fsu, center, span, rbw, a, ref, points=801, detector="POS"):
    """Configure, sweep once, return (f, y, overload dict, sweep time s). Readings are at J2: the level offset is the pads."""
    fsu.setup(center, span, rbw, points=points, detector=detector, att=a.att, ref=ref, level_offset=a.pads_db)
    t0 = time.time()
    fsu.single()
    fr, y = fsu.trace()
    return fr, y, fsu.overload(), time.time() - t0


def common_result(a, step):
    return {"step": step, "start": datetime.now(timezone.utc).isoformat(), "cabling": a.cabling, "pads_db": a.pads_db, "pads_watt": a.pads_watt,
            "fsu_att_db": a.att, "commit": git_commit(), "f_lo_hz": F_LO, "offset_hz": OFFSET_HZ,
            "limits": {"j2_bound_dbm": J2_BOUND_DBM, "idle_limit_dbm": IDLE_LIMIT_DBM, "tx_limit_dbm": TX_LIMIT_DBM, "step_db": STEP_DB,
                       "jump_margin_db": JUMP_MARGIN_DB, "j1_limit_dbm": J1_LIMIT_DBM, "j1_margin_db": J1_MARGIN_DB}}


def board_setup(res):
    sync_up()
    rc, out = ssh_board("setup", timeout=120)
    res["setup"] = {"rc": rc, "placement": next((l for l in out.splitlines() if l.startswith("Placement:")), None),
                    "items": [l for l in out.splitlines() if l.startswith(("PASS", "FAIL", "INFO", "SUMMARY"))]}
    if rc != 0:
        print(out[-2500:])
    return rc == 0


# ---- 4a ----------------------------------------------------------------------------------------------------------------------------------------
IDLE_PLAN = [("harm2", 2 * F_LO, 2e6, 10e3), ("harm3", 3 * F_LO, 2e6, 10e3), ("wide", F_LO, 20e6, 10e3), ("narrow", F_LO, 200e3, 100.0)]


def measure_plan(fsu, a, plan, abort=None):
    """The 4a sweeps; a reading above IDLE_LIMIT_DBM or an overload flag raises StopRun at once (the caller ends the supply and runs `end`)."""
    out = {}
    for name, center, span, rbw in plan:
        fr, y, ov, dt = fsu_sweep(fsu, center, span, rbw, a, ref=IDLE_LIMIT_DBM)
        near = np.abs(fr - F_LO) <= 15e3
        out[name] = {"center_hz": center, "span_hz": span, "rbw_hz": rbw, "sweep_s": round(dt, 2), "max_dbm": float(y.max()), "max_hz": float(fr[int(np.argmax(y))]),
                     "median_dbm": float(np.median(y)), "overload": ov["raw"]}
        if name == "narrow":
            out[name]["max_pm15k_dbm"] = float(y[near].max())
        print(f"  {name:7s} {center / 1e6:9.3f} MHz span {span / 1e3:8.0f} kHz RBW {rbw:7.0f} Hz: max {y.max():7.1f} dBm at {fr[int(np.argmax(y))] / 1e6:.4f} MHz, "
              f"median {np.median(y):7.1f} dBm  ({dt:.1f} s)", flush=True)
        why = overload_reason(ov["raw"]) or idle_reason(float(y.max()))
        if why:
            out[name]["stop"] = why
            raise StopRun(why)
    return out


def cmd_idle(a):
    path = OUT / "idle.json"
    if a.record_only:
        d = json.loads(path.read_text())
        d["d1"] = a.d1
        d["d1_recorded"] = datetime.now(timezone.utc).isoformat()
        write_result("idle", d)
        return 0
    res = common_result(a, "idle")
    res["d1"] = a.d1
    stop = None
    fsu = None
    b = None
    try:
        if not board_setup(res):
            res["stop"] = "board setup failed"
            write_result(res["step"], res)
            return 1
        fsu = open_fsu(a)
        res["fsu"] = fsu.idn
        print("4a: chip TX off, GPIO22 low (supply off)", flush=True)
        res["off"] = measure_plan(fsu, a, IDLE_PLAN)
        secs = supply_seconds(IDLE_PLAN)
        print(f"4a: GPIO22 high for {secs} s (chip TX bits 0); LOOK AT THE RED LED D1 on the HAT now (expected: lit) and report it with --d1 lit|dark --record-only", flush=True)
        b = Burst("supply", "--seconds", str(secs))
        if not b.wait("pa_tx_on", 60):
            raise StopRun("hat_pa did not report tx_on: " + b.text()[-600:])
        res["supply_s"] = secs
        # the fast sweeps first, the 50 s sweep last
        res["on"] = measure_plan(fsu, a, IDLE_PLAN)
        rc = b.finish(secs + 60)
        res["supply_rc"], res["placement"] = rc, b.placement()
        if rc != 0:
            raise StopRun(f"supply step exit {rc}: {b.text()[-600:]}")
        t = temp_reason(b.temp_end)
        if t:
            raise StopRun(t)
    except StopRun as e:
        stop = str(e)
        print("STOP:", stop, flush=True)
        if b:
            b.stop()
    finally:
        if b and b.p.poll() is None:
            b.stop()
        if fsu:
            fsu.continuous()
            fsu.close()
        ok_end = board_end(res)
    res["stop"] = stop
    if "off" in res and "on" in res:
        res["delta_on_minus_off_db"] = {k: res["on"][k]["max_dbm"] - res["off"][k]["max_dbm"] for k in res["on"] if k in res["off"]}
    res["end_ok"] = ok_end
    write_result("idle", res)
    return 0 if stop is None and ok_end else 1


# ---- 4b ----------------------------------------------------------------------------------------------------------------------------------------
def burst_seconds(sweep_s, margin=4.5):
    s = math.ceil(sweep_s + margin)
    if s > MAX_BURST_S:
        raise SystemExit(f"a sweep of {sweep_s:.1f} s does not fit into a burst of at most {MAX_BURST_S:.0f} s")
    return s


def tx_burst(fsu, a, board_args, dbfs, prev, secs, harmonics=True):
    """One 4b burst: start the board step, wait for the stream to play, one sweep centred on the LO, the harmonics when time allows; limits checked."""
    b = Burst("tx", *board_args, "--seconds", str(secs), *(["--swap-slots"] if a.swap_slots else []))
    try:
        fsu.setup(F_LO, 40e3, 300.0, points=801, detector="POS", att=a.att, ref=TX_LIMIT_DBM, level_offset=a.pads_db)
        if not b.wait("play", 60):
            raise StopRun("the burst did not start: " + b.text()[-800:])
        t_play = b.t["play"]
        fsu.single()
        fr, y = fsu.trace()
        ov = fsu.overload()
        r = read_tx_trace(fr, y)
        r.update({"dbfs": dbfs, "overload": ov["raw"], "predicted_dbm": None if dbfs is None else predicted_dbm(dbfs), "sweep_end_after_play_s": round(time.time() - t_play, 2)})
        print(f"  {'zeros' if dbfs is None else f'{dbfs:+6.1f} dBFS'}: tone {r['tone_dbm']:7.1f} dBm at {r['tone_off_hz']:+7.0f} Hz, image {r['image_dbm']:7.1f}, "
              f"LO {r['lo_dbm']:7.1f}, floor {r['floor_dbm']:7.1f}, max {r['max_dbm']:7.1f} dBm", flush=True)
        r["stop"] = overload_reason(ov["raw"]) or level_reason(r["max_dbm"])
        if dbfs is not None and not r["stop"]:
            r["stop"] = tone_reason(r["tone_off_hz"], r["tone_dbm"], r["floor_dbm"]) or jump_reason(prev["tone_dbm"] if prev else None, prev["floor_dbm"] if prev else 0, r["tone_dbm"])
        if r["stop"]:
            raise StopRun(r["stop"])
        if harmonics and dbfs is not None and time.time() - t_play + 2.0 < secs - 0.5:
            for n in (2, 3):
                fh, yh, ovh, _ = fsu_sweep(fsu, n * F_LO, 2e6, 10e3, a, ref=TX_LIMIT_DBM, points=401)
                r[f"harm{n}_dbm"] = harmonic_dbm(fh, yh, n * (F_LO + OFFSET_HZ))
                r[f"harm{n}_overload"] = ovh["raw"]
                if ovh["raw"]:
                    raise StopRun(overload_reason(ovh["raw"]))
        r["rc"] = b.finish(secs + 40)
        r["temp_end_mc"], r["placement"] = b.temp_end, b.placement()
        if r["rc"] != 0:
            raise StopRun(f"board burst exit {r['rc']}: {b.text()[-800:]}")
        t = temp_reason(b.temp_end)
        if t:
            r["stop"] = t
            raise StopRun(t)
        return r
    except StopRun as e:
        e.reading = locals().get("r")
        b.stop()
        raise
    except BaseException:
        b.stop()
        raise


def cmd_tx(a):
    res = common_result(a, "tx")
    res.update({"estimate_fullscale_dbm": EST_FULLSCALE_DBM, "start_dbfs": a.start_dbfs, "swap_slots": a.swap_slots})
    levels = tx_levels(a.start_dbfs)
    res["predicted_dbm"] = {str(l): predicted_dbm(l) for l in levels}
    if max(res["predicted_dbm"].values()) > TX_LIMIT_DBM:
        raise SystemExit("the predicted level of the last step is above the limit: refused")
    stop, fsu, rows = None, None, []
    res["rows"] = rows
    try:
        if not board_setup(res):
            res["stop"] = "board setup failed"
            write_result(res["step"], res)
            return 1
        fsu = open_fsu(a)
        res["fsu"] = fsu.idn
        sweep_s = sweep_time_est(40e3, 300.0)
        secs = burst_seconds(sweep_s + 2.0) if a.seconds is None else a.seconds
        res["burst_s"] = secs
        print(f"4b: bursts of {secs} s, limit {TX_LIMIT_DBM:+.0f} dBm at J2, tone levels {levels[0]} .. {levels[-1]} dBFS", flush=True)
        r0 = tx_burst(fsu, a, ["--zeros"], None, None, secs)
        res["zeros"] = r0
        prev = None
        repeat = min(levels, key=lambda l: abs(l + 12.0))        # one level read twice: the spread of two readings
        for lv, is_rep in [(l, False) for l in levels] + [(repeat, True)]:
            if not is_rep:
                why = next_step_reason(prev["tone_dbm"] if prev else None)
                if why:
                    raise StopRun(why)
            time.sleep(a.pause)
            r = tx_burst(fsu, a, ["--dbfs", str(lv)], lv, None if is_rep else prev, secs)
            r["repeat"] = is_rep
            rows.append(r)
            if not is_rep:
                prev = r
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
    main = [r for r in rows if not r["repeat"]]
    res["complete"] = stop is None and len(main) == len(levels)
    res["relation"] = fit_relation(main)
    if main:
        tone = [r for r in main if r["tone_dbm"] - r["floor_dbm"] >= TONE_SNR_DB]
        res["image_dbc_median"] = float(np.median([r["image_dbm"] - r["tone_dbm"] for r in tone])) if tone else None
        res["lo_dbc_median"] = float(np.median([r["lo_dbm"] - r["tone_dbm"] for r in tone])) if tone else None
        for n in (2, 3):
            h = [r[f"harm{n}_dbm"] - r["tone_dbm"] for r in tone if f"harm{n}_dbm" in r]
            res[f"harm{n}_dbc_median"] = float(np.median(h)) if h else None
    rep = [r for r in rows if r["repeat"]]
    if rep:
        orig = next(r for r in main if r["dbfs"] == rep[0]["dbfs"])
        res["repeat"] = {"dbfs": rep[0]["dbfs"], "tone_dbm": [orig["tone_dbm"], rep[0]["tone_dbm"]], "spread_db": abs(orig["tone_dbm"] - rep[0]["tone_dbm"])}
    if res.get("zeros"):
        res["zeros_lo_dbm"], res["zeros_floor_dbm"] = res["zeros"]["lo_dbm"], res["zeros"]["floor_dbm"]
    write_result("tx", res)
    return 0 if res["complete"] and ok_end else 1


# ---- 4c ----------------------------------------------------------------------------------------------------------------------------------------
def cmd_loop(a):
    if a.cabling != "j2-pads-j1":
        raise SystemExit("loop needs --cabling j2-pads-j1")
    if a.dbfs is None:
        raise SystemExit("loop needs --dbfs")
    txp = OUT / "tx.json"
    if not txp.exists():
        raise SystemExit("loop refused: tx.json does not exist (run 4b first)")
    tx = json.loads(txp.read_text())
    prev = json.loads((OUT / "loop.json").read_text()) if (OUT / "loop.json").exists() else None
    j2 = tx_j2_level(tx, a.dbfs)                 # the strongest line (tone or LO leakage): the J1 limit
    j1 = j2 - a.pads_db
    check_loop(j1, a.pads_db, prev)
    j2_tone = max(r["tone_dbm"] for r in tx["rows"] if r.get("dbfs") is not None and abs(r["dbfs"] - a.dbfs) < 0.05)
    j1_tone = j2_tone - a.pads_db                # the tone alone: the expected level at the chip
    gain = group3_gain_db()
    res = common_result(a, "loop")
    res.update({"dbfs": a.dbfs, "j2_dbm_from_tx_json": j2, "j1_dbm": j1, "j2_tone_dbm": j2_tone, "j1_tone_dbm": j1_tone, "group3_gain_db": gain,
                "expected_chip_dbfs": j1_tone + gain})
    print(f"4c: strongest J2 line {j2:.1f} dBm (tx.json at {a.dbfs} dBFS) - {a.pads_db} dB = {j1:.1f} dBm at J1 (limit {J1_LIMIT_DBM - J1_MARGIN_DB:.0f}); "
          f"tone {j2_tone:.1f} dBm at J2, group 3 gain {gain:.1f} dB -> expected tone {j1_tone + gain:.1f} dBFS", flush=True)
    ok_end, stop, b = False, None, None
    try:
        if not board_setup(res):
            res["stop"] = "board setup failed"
            write_result(res["step"], res)
            return 1
        secs = a.seconds if a.seconds else 3.0
        b = Burst("loop", "--dbfs", str(a.dbfs), "--seconds", str(secs), *(["--swap-slots"] if a.swap_slots else []))
        rc = b.finish(secs + 60)
        res["rc"], res["placement"], res["temp_end_mc"] = rc, b.placement(), b.temp_end
        res["log_tail"] = b.text()[-1500:]
        if rc != 0 or b.tone is None:
            raise StopRun(f"board loop step exit {rc}, tone {'missing' if b.tone is None else 'found'}")
        m = b.tone
        res["metrics"] = m
        res["measured_minus_expected_db"] = m["tone_dbfs"] - (j1_tone + gain)
        res["implied_pad_db"] = j2_tone - (m["tone_dbfs"] - gain)
        res["tone_at_plus_offset"] = bool(m["phase"] == 1)
        res["image_db_at_chip"] = m["image_db"]
        t = temp_reason(b.temp_end)
        if t:
            raise StopRun(t)
    except StopRun as e:
        stop = str(e)
        print("STOP:", stop, flush=True)
    finally:
        if b and b.p.poll() is None:
            b.stop()
        ok_end = board_end(res)
    res["stop"], res["end_ok"] = stop, ok_end
    runs = (prev or {}).get("runs", [])
    if "metrics" in res:
        runs = runs + [{k: res.get(k) for k in ("start", "pads_db", "dbfs", "j1_dbm", "expected_chip_dbfs", "measured_minus_expected_db", "implied_pad_db", "image_db_at_chip")}
                       | {"tone_dbfs": res["metrics"]["tone_dbfs"], "tone_hz": res["metrics"]["tone_hz"]}]
    res["runs"] = runs
    write_result("loop", res)
    if "metrics" in res:
        m = res["metrics"]
        print(f"loop: tone {m['tone_hz']:+.0f} Hz {m['tone_dbfs']:.1f} dBFS (expected {res['expected_chip_dbfs']:.1f}, difference {res['measured_minus_expected_db']:+.1f} dB, "
              f"implied pads {res['implied_pad_db']:.1f} dB), image {m['image_db']:.1f} dB below the tone")
    return 0 if stop is None and ok_end else 1


def cmd_rfloop(a):
    if a.cabling != "j2-pads-fsu":
        raise SystemExit("rfloop needs --cabling j2-pads-fsu (the FSU reads J2 while the chip loops internally)")
    if a.dbfs is None:
        raise SystemExit("rfloop needs --dbfs")
    idle = json.loads((OUT / "idle.json").read_text()) if (OUT / "idle.json").exists() else None
    idle_ref = idle["off"]["narrow"].get("max_pm15k_dbm") if idle and "off" in idle else None
    res = common_result(a, "rfloop")
    res.update({"dbfs": a.dbfs, "idle_ref_dbm": idle_ref, "gpio22": "low throughout (hat_pa run without --tx)"})
    fsu, stop, b = None, None, None
    try:
        if not board_setup(res):
            res["stop"] = "board setup failed"
            write_result(res["step"], res)
            return 1
        fsu = open_fsu(a)
        res["fsu"] = fsu.idn
        span, rbw = 30e3, 100.0
        secs = burst_seconds(sweep_time_est(span, rbw), margin=1.5)
        fr, y, ov, _ = fsu_sweep(fsu, F_LO, span, rbw, a, ref=IDLE_LIMIT_DBM, points=301)
        res["baseline"] = {"max_dbm": float(y.max()), "overload": ov["raw"]}
        print(f"4c rfloop: baseline (chip TX off) max {y.max():.1f} dBm; burst {secs} s", flush=True)
        if idle_reason(float(y.max())) or ov["raw"]:
            raise StopRun(idle_reason(float(y.max())) or overload_reason(ov["raw"]))
        b = Burst("rfloop", "--dbfs", str(a.dbfs), "--seconds", str(secs), *(["--swap-slots"] if a.swap_slots else []))
        fsu.setup(F_LO, span, rbw, points=301, detector="POS", att=a.att, ref=IDLE_LIMIT_DBM, level_offset=a.pads_db)
        if not b.wait("play", 60):
            raise StopRun("the burst did not start: " + b.text()[-800:])
        fsu.single()
        fr, y = fsu.trace()
        ov = fsu.overload()
        res["during"] = {"max_dbm": float(y.max()), "max_hz_from_lo": float(fr[int(np.argmax(y))] - F_LO), "overload": ov["raw"], "tx_off_seen_at_sweep_end": b.ev["tx_off"].is_set()}
        ref = idle_ref if idle_ref is not None else res["baseline"]["max_dbm"]
        res["pass_reference_dbm"] = ref
        res["nothing_on_air"] = rfloop_pass(float(y.max()), ref)
        print(f"  during the chip's rf loopback: J2 max {y.max():.1f} dBm (reference {ref:.1f} + 3 dB): {'nothing on air' if res['nothing_on_air'] else 'SOMETHING AT J2'}", flush=True)
        if ov["raw"] or idle_reason(float(y.max())):
            raise StopRun(overload_reason(ov["raw"]) or idle_reason(float(y.max())))
        rc = b.finish(secs + 40)
        res["rc"], res["placement"], res["temp_end_mc"] = rc, b.placement(), b.temp_end
        res["chip_metrics"] = b.tone
        res["log_tail"] = b.text()[-1200:]
        if rc != 0:
            raise StopRun(f"board rfloop step exit {rc}")
    except StopRun as e:
        stop = str(e)
        print("STOP:", stop, flush=True)
    finally:
        if b and b.p.poll() is None:
            b.stop()
        if fsu:
            fsu.continuous()
            fsu.close()
        ok_end = board_end(res)
    res["stop"], res["end_ok"] = stop, ok_end
    write_result("rfloop", res)
    return 0 if stop is None and ok_end and res.get("nothing_on_air") else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_group4", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("idle", "tx", "loop", "rfloop"))
    ap.add_argument("--cabling", required=True, choices=CABLINGS, help="the cabling the owner confirmed")
    ap.add_argument("--pads-db", type=float, required=True, help="attenuation between J2 and the FSU / J1 (the FSU level offset)")
    ap.add_argument("--pads-watt", type=float, required=True, help="power rating of the pads in W (at least 1)")
    ap.add_argument("--att", type=float, default=20.0, help="FSU RF input attenuation, dB (refused below 20)")
    ap.add_argument("--start-dbfs", type=float, default=-30.0)
    ap.add_argument("--dbfs", type=float, help="stream level of loop / rfloop")
    ap.add_argument("--seconds", type=float, default=None, help="burst length of loop (default 3; tx and rfloop derive theirs from the sweep time)")
    ap.add_argument("--pause", type=float, default=5.0, help="seconds between two bursts of 4b")
    ap.add_argument("--swap-slots", action="store_true", help="exchange the TX slots (if the tone shows at -10 kHz)")
    ap.add_argument("--d1", choices=D1_VALUES, default="unseen", help="the owner's report on the red LED D1 during the supply (idle)")
    ap.add_argument("--record-only", action="store_true", help="idle: only write the --d1 report into idle.json")
    ap.add_argument("--ip", default="192.168.10.10")
    a = ap.parse_args(argv)
    check_att(a.att)
    check_pads(a.pads_db, a.pads_watt)
    if a.step in ("idle", "tx") and a.cabling != "j2-pads-fsu":
        raise SystemExit(f"step {a.step} needs --cabling j2-pads-fsu")
    if a.seconds is not None and a.seconds > MAX_BURST_S:
        raise SystemExit(f"--seconds above {MAX_BURST_S:.0f} refused")
    return {"idle": cmd_idle, "tx": cmd_tx, "loop": cmd_loop, "rfloop": cmd_rfloop}[a.step](a)


if __name__ == "__main__":
    sys.exit(main())
