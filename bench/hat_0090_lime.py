# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 H3 (rest of HAT group 5): decimator droop and alias rejection of the HAT's RX at 150 kS/s, with the Lime tone at J1.

    python3 -m bench.hat_0090_lime plan --pads-db 40 [--cal ...]                         limits, points, time; writes plan_h3.json (touches nothing)
    python3 -m bench.hat_0090_lime run  --pads-db 40 --cabling-confirmed [--repeats 3]   the measurement; writes h3_droop_alias.json

Cabling (the owner): Lime TX -> pads of at least 40 dB -> J1, the group 3 cabling; J2 not connected to anything except its pads / termination as the owner
chooses. The chip's TX is never enabled (only group3.sh `setup`, `tone`, `end` are used; no --allow-tx anywhere). The Lime runs at its minimum TX gain
(sounder.lime.LimeTx sets it first, CLAUDE.md), CW tone at LIME_LO + 10 kHz (RMS -12 dBFS, as the group 3 calibration), LIME_LO = 430.000 MHz and never moved.

Method: the Lime tone stays where it is (RF = 430.010 MHz, level at J1 fixed by the group 3 FSU calibration, -101.7 dBm with 40 dB of pads); the CHIP's
RX LO is moved (group3.sh `tone --freq`): chip LO = RF - d puts the tone at the offset d from the chip's LO, d = 0 .. +-450 kHz. The 150 kS/s decimator
then sees a tone at d: |d| < 75 kHz is the RX band (droop = level against the centre), |d| > 75 kHz folds to the baseband frequency b = wrap(d) (alias
rejection = the in-band level at the same b minus the level at d). One variable (the chip LO) moves, the Lime level cannot differ between points. The
tone is searched by g3_analyse.py around +-|b| (OFFSET_HZ environment variable of group3.sh), read at the expected sign.
Points: in-band |b| = 5 .. 70 kHz both signs (finer at the 34 kHz channel edge +-17 kHz), the transition |d| = 80 .. 140 kHz (folds to b = -70 .. -10), and the
alias tones d = +-(k x 150 kHz) + b for k = 1, 2 (3 with --k-max 3) and b in -30, -17, +5, +17, +30 kHz. Repeats of every point give the spread; the
centre point is re-read at the start, the middle and the end (Lime level drift).
Limits: J1 at most -30 dBm (predicted from the group 3 calibration and the pads; refused when the prediction is above -33 dBm); a reading in band that rises
more than 3 dB above the first stops the run (the Lime or the cabling changed); a reading whose J1 estimate (dBFS minus the group 3 chip gain) is above -33 dBm
stops; the RX peak above 0.5 FS stops; the first reading must show the tone at +10 kHz within 6 dB of the group 3 level.
The Lime is muted and closed and the board step `end` runs on every way out. Output: analysis/results/hat_bringup_0084/group5/h3_droop_alias.json.
"""
import argparse
import json
import math
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

import numpy as np

from bench import hat_group3 as G3

REPO = G3.REPO
OUT = REPO / "analysis" / "results" / "hat_bringup_0084" / "group5"
G3_OUT = G3.OUT
BOARD_SCRIPT = G3.BOARD_SCRIPT
RATE = 150000.0
F_LIME = G3.F_PASS                    # the Lime's LO, never moved
TONE_OFFSET_HZ = G3.OFFSET_HZ         # the Lime's tone above its LO
F_RF = F_LIME + TONE_OFFSET_HZ
MIN_PADS_DB = 40.0
J1_LIMIT_DBM = G3.LIMIT_DBM           # -30
J1_MARGIN_DB = G3.MARGIN_DB           # 3
RISE_STOP_DB = 3.0
RX_PEAK_STOP_FS = 0.5
FIRST_TOL_DB = 6.0
NOISE_READING_DB = 17.5               # a noise-only reading (peak of the +-3 kHz window, g3_analyse.tone_metrics) above floor_dbfs_hz: 17.5 dB (max of 32 simulated 1 s captures 19)
DETECT_MARGIN_DB = 6.0
CAPTURE_S = 6.0                       # one group3.sh tone step through ssh: PLL lock wait 0.3 s + 1 s capture + analysis + ssh (estimate, not measured)
REF_B_HZ = (-10e3, -5e3, 5e3, 10e3)   # the centre of the band: the droop reference
INBAND_B_KHZ = (5, 10, 14, 17, 20, 25, 30, 35, 40, 50, 60, 70)
TRANSITION_D_KHZ = (80, 90, 100, 115, 130, 140)
ALIAS_B_KHZ = (-30, -17, 5, 17, 30)
EDGE_KHZ = 17.0                       # the 34 kHz channel: +-17 kHz


def wrap_bb(d_hz, rate=RATE):
    """The baseband frequency of a tone at the offset d from the chip's LO after the 150 kS/s decimator (aliased into +-rate/2)."""
    return (d_hz + rate / 2) % rate - rate / 2


def build_points(k_max=2):
    """[{kind, d_hz, b_hz, k}] in run order: the centre, the in-band points (+-), the transition, the aliases (both signs of k)."""
    pts = [{"kind": "centre", "d_hz": 10e3, "b_hz": 10e3, "k": 0}]
    for kk in INBAND_B_KHZ:
        for s in (1, -1):
            pts.append({"kind": "inband", "d_hz": s * kk * 1e3, "b_hz": s * kk * 1e3, "k": 0})
    for kk in TRANSITION_D_KHZ:
        for s in (1, -1):
            d = s * kk * 1e3
            pts.append({"kind": "transition", "d_hz": d, "b_hz": wrap_bb(d), "k": 0})
    for k in range(1, k_max + 1):
        for s in (1, -1):
            for b in ALIAS_B_KHZ:
                d = s * k * RATE + b * 1e3
                pts.append({"kind": "alias", "d_hz": d, "b_hz": wrap_bb(d), "k": s * k})
    pts.append({"kind": "centre", "d_hz": 10e3, "b_hz": 10e3, "k": 0})
    return pts


def chip_lo_mhz(d_hz, corr_hz=0.0):
    """The chip's RX LO that puts the Lime tone at d from it; corr_hz: the measured offset of the baseband tone from its nominal position (the TCXOs of the
    chip and the Lime differ by about 0.7 kHz), applied to every later point."""
    return (F_RF - d_hz + corr_hz) / 1e6


def level_at_sign(metrics, b_hz):
    """The tone level (dBFS) at the expected sign of b (g3_analyse reports both windows)."""
    return metrics["level_plus_dbfs"] if b_hz > 0 else metrics["level_minus_dbfs"]


def detected(level_dbfs, floor_dbfs_hz):
    return bool(level_dbfs > floor_dbfs_hz + NOISE_READING_DB + DETECT_MARGIN_DB)


def noise_level_dbfs(floor_dbfs_hz):
    """The level a reading shows without a tone (floor + 17.5 dB), plus the detection margin: a tone below this is not a detection."""
    return floor_dbfs_hz + NOISE_READING_DB + DETECT_MARGIN_DB


def chip_gain_db(cal, board, f=G3.F_PASS):
    """dBFS in the chip per dBm at J1: the group 3 chip reading at 430 MHz minus the FSU level of the same tone at the pad output."""
    cal_r = next(r for r in cal["rows"] if round(r["freq_hz"]) == round(f))
    b = next(t for t in board["tones"] if abs(t["freq_mhz"] * 1e6 - f) < 1 and t["metrics"])
    return b["metrics"]["tone_dbfs"] - cal_r["tone_dbm"], b["metrics"]["tone_dbfs"], cal_r["tone_dbm"]


def predicted_j1_dbm(cal, pads_db):
    """The tone at J1: the group 3 calibration's maximum (Lime at its minimum gain, the pads of that cabling) less the extra pads."""
    return cal["max_tone_dbm"] - (pads_db - cal.get("pads_db", MIN_PADS_DB))


def check_setup(pads_db, att_fsu=None):
    if pads_db < MIN_PADS_DB:
        raise SystemExit("pads %g dB refused: at least %.0f dB between the Lime and J1" % (pads_db, MIN_PADS_DB))


def analyse(points, ref_b_hz=REF_B_HZ):
    """points: [{kind, d_hz, b_hz, reads: [{level_dbfs, floor_dbfs_hz, tone_hz, ...}]}]. Returns the in-band table (level, spread, droop against the centre
    reference), the transition / alias rows (level, rejection = in-band level at the same b minus the level at d, a lower bound when the tone is not
    detected), the drift of the centre point and the numbers for the 34 kHz channel."""
    def lv(p):
        return [r["level_dbfs"] for r in p["reads"]]

    inband = [p for p in points if p["kind"] in ("inband", "centre")]
    centre = [p for p in points if p["kind"] == "centre"]
    ref_pts = [p for p in inband if any(abs(p["b_hz"] - b) < 1 for b in ref_b_hz)]
    ref = float(np.mean([x for p in ref_pts for x in lv(p)])) if ref_pts else None
    by_b = {}
    for p in inband:
        by_b.setdefault(round(p["b_hz"]), []).extend(lv(p))
    table = []
    for b in sorted(by_b):
        v = np.array(by_b[b])
        table.append({"b_hz": b, "level_dbfs": float(v.mean()), "std_db": float(v.std(ddof=1)) if len(v) > 1 else None, "n": len(v),
                      "droop_db": None if ref is None else float(v.mean() - ref)})
    inband_level = {r["b_hz"]: r["level_dbfs"] for r in table}
    rows = []
    for p in points:
        if p["kind"] not in ("transition", "alias"):
            continue
        v = np.array(lv(p))
        floor = float(np.mean([r["floor_dbfs_hz"] for r in p["reads"]]))
        base = inband_level.get(round(p["b_hz"]))
        det = [r["detected"] for r in p["reads"]]
        top = float(v.max())
        mean = float(v.mean())
        row = {"kind": p["kind"], "d_hz": p["d_hz"], "b_hz": p["b_hz"], "k": p["k"], "level_dbfs": mean, "std_db": float(v.std(ddof=1)) if len(v) > 1 else None,
               "n": len(v), "detected_reads": int(sum(det)), "floor_dbfs_hz": floor, "inband_dbfs": base}
        if base is None:
            row["rejection_db"] = None
        elif all(det):
            row["rejection_db"], row["bound"] = float(base - mean), "measured"
        else:
            row["rejection_db"], row["bound"] = float(base - max(noise_level_dbfs(floor), top)), "at least"
        rows.append(row)
    drift = None
    if len(centre) >= 2:
        m = [float(np.mean(lv(p))) for p in centre]
        drift = {"levels_dbfs": m, "max_minus_min_db": max(m) - min(m)}
    edge = {}
    for name, sgn in (("plus", 1), ("minus", -1)):
        r = next((x for x in table if x["b_hz"] == sgn * 17000), None)
        edge[name] = None if r is None else {"droop_db": r["droop_db"], "std_db": r["std_db"]}
    in_chan = [r for r in rows if r["kind"] == "alias" and abs(r["b_hz"]) <= EDGE_KHZ * 1e3 and r["rejection_db"] is not None]
    worst_in = min(in_chan, key=lambda r: r["rejection_db"]) if in_chan else None
    worst = min((r for r in rows if r["rejection_db"] is not None), key=lambda r: r["rejection_db"], default=None)
    out = {"reference_dbfs": ref, "inband": table, "rows": rows, "drift": drift, "edge_17k": edge,
           "alias_into_channel_min_rejection_db": None if worst_in is None else worst_in["rejection_db"],
           "alias_into_channel_bound": None if worst_in is None else worst_in["bound"],
           "worst_row": None if worst is None else {k: worst[k] for k in ("d_hz", "b_hz", "rejection_db", "bound")}}
    return out


# ---- board and Lime access (monkeypatched in the tests) -----------------------------------------------------------------------------------------
def ssh_group3(*args, env=None, timeout=120):
    prefix = "".join("%s=%s " % kv for kv in (env or {}).items())
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "raspi", "cd work && %sbash %s %s" % (prefix, BOARD_SCRIPT, " ".join(args))]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def sync_up():
    G3.sync_up()


def open_lime():
    radio, fs = G3.open_lime(F_LIME)
    return radio, fs


def start_tone(radio, fs):
    s = G3.tone_stream(radio, fs, G3.RMS_DBFS)
    s.__enter__()
    return s


def read_tone(freq_mhz, label, offset_hz):
    rc, out = ssh_group3("tone", "--freq", "%.6f" % freq_mhz, "--label", label, env={"OFFSET_HZ": int(round(offset_hz))})
    m = re.search(r"^#tone \S+ \S+ (\{.*\})$", out, re.M)
    return rc, (json.loads(m.group(1)) if m else None), out


def board_end(res):
    try:
        rc, out = ssh_group3("end", timeout=90)
    except Exception as e:  # noqa: BLE001
        rc, out = None, repr(e)
    res["end"] = {"rc": rc, "summary": [l for l in out.splitlines() if l.startswith(("SUMMARY", "FAIL", "PASS"))][-4:]}
    print("board end:", "ok" if rc == 0 else "FAILED rc %s: tell the owner" % rc, flush=True)
    return rc == 0


class StopRun(Exception):
    pass


def load_group3(cal_path, board_path):
    cal = G3.load_cal(cal_path)                       # refuses a calibration that did not pass
    board = json.loads(open(board_path).read())
    return cal, board


def build_plan(a, cal, board):
    check_setup(a.pads_db)
    gain, chip_dbfs, cal_dbm = chip_gain_db(cal, board)
    j1 = predicted_j1_dbm(cal, a.pads_db)
    if j1 > J1_LIMIT_DBM - J1_MARGIN_DB:
        raise SystemExit("predicted %.1f dBm at J1 is above %.0f dBm: refused (more pads)" % (j1, J1_LIMIT_DBM - J1_MARGIN_DB))
    pts = build_points(a.k_max)
    n_caps = len(pts) * a.repeats
    chip_los = [chip_lo_mhz(p["d_hz"]) for p in pts]
    plan = {"cabling": "Lime TX (minimum gain) -> pads %g dB -> J1; J2 not connected to the HAT's outputs except pads / termination as the owner chooses; chip TX never enabled" % a.pads_db,
            "limits": [{"name": "J1 level", "value_dbm": J1_LIMIT_DBM, "reason": "group 3 / hat-datasheet-notes: J1 at most -30 dBm (X1 and the LNA); predicted %.1f dBm" % j1},
                       {"name": "Lime", "value": "minimum TX gain", "reason": "CLAUDE.md: set first thing after opening; the tone level is the group 3 calibration's (%.1f dBm at the pad output)" % cal["max_tone_dbm"]},
                       {"name": "pads", "value_db": MIN_PADS_DB, "reason": "at least 40 dB (task 0090 H3)"},
                       {"name": "stop: level rise", "value_db": RISE_STOP_DB, "reason": "an in-band reading more than 3 dB above the first: the Lime or the cabling changed"},
                       {"name": "stop: J1 estimate", "value_dbm": J1_LIMIT_DBM - J1_MARGIN_DB, "reason": "reading (dBFS) minus the group 3 chip gain %.1f dB" % gain},
                       {"name": "stop: RX peak", "value_fs": RX_PEAK_STOP_FS, "reason": "the RX must not near full scale"}],
            "predicted_j1_dbm": j1, "group3_chip_gain_db": gain, "group3_tone_dbfs": chip_dbfs, "group3_pad_output_dbm": cal_dbm,
            "expected_inband_dbfs": chip_dbfs, "noise_reading_dbfs": noise_level_dbfs(-135.5),
            "measurable_rejection_db": chip_dbfs - noise_level_dbfs(-135.5),
            "points": {"total": len(pts), "centre": sum(1 for p in pts if p["kind"] == "centre"), "inband": sum(1 for p in pts if p["kind"] == "inband"),
                       "transition": sum(1 for p in pts if p["kind"] == "transition"), "alias": sum(1 for p in pts if p["kind"] == "alias")},
            "repeats": a.repeats, "captures": n_caps, "chip_lo_range_mhz": [min(chip_los), max(chip_los)],
            "estimate_s": round(n_caps * CAPTURE_S + 60), "estimate_note": "6 s per capture is an estimate (ssh, PLL wait 0.3 s, 1 s capture, analysis); nothing measured yet",
            "board_steps": ["group3.sh setup", "group3.sh tone --freq F --label L (OFFSET_HZ = |b|)", "group3.sh end"],
            "freq_resolution_note": "the chip LO is set with `ctl freq --rx`; the tone's measured baseband frequency (tone_hz) is stored with every reading and the first reading's offset is corrected in all later LOs",
            "dynamic_range_note": "the tone at J1 is about %.0f dB above the 1 s noise reading, so an alias rejection above about %.0f dB is reported as a lower bound" % (
                chip_dbfs - noise_level_dbfs(-135.5), chip_dbfs - noise_level_dbfs(-135.5))}
    return plan, pts


def print_plan(plan):
    print(plan["cabling"])
    for l in plan["limits"]:
        print("  limit %-18s %s  (%s)" % (l["name"], l.get("value_dbm", l.get("value_db", l.get("value", l.get("value_fs")))), l["reason"]))
    p = plan["points"]
    print("  predicted J1 %.1f dBm; chip gain %.1f dB; in-band reading expected %.1f dBFS; measurable rejection about %.0f dB (lower bound above)" % (
        plan["predicted_j1_dbm"], plan["group3_chip_gain_db"], plan["expected_inband_dbfs"], plan["measurable_rejection_db"]))
    print("  points: %d (centre %d, in-band %d, transition %d, alias %d) x %d repeats = %d captures, chip LO %.4f .. %.4f MHz, about %.0f min" % (
        p["total"], p["centre"], p["inband"], p["transition"], p["alias"], plan["repeats"], plan["captures"], plan["chip_lo_range_mhz"][0], plan["chip_lo_range_mhz"][1],
        plan["estimate_s"] / 60))


def measure(a, res, radio_open=None, tone_start=None):
    cal, board = load_group3(a.cal, a.board_json)
    plan, pts = build_plan(a, cal, board)
    res["plan"] = {k: plan[k] for k in ("limits", "predicted_j1_dbm", "points", "repeats")}
    gain_db, ref_dbfs0 = plan["group3_chip_gain_db"], plan["group3_tone_dbfs"]
    sync_up()
    rc, out = ssh_group3("setup", timeout=150)
    res["setup"] = {"rc": rc, "log": out[-2000:]}
    if rc != 0:
        raise StopRun("board setup failed: " + out[-600:])
    radio, fs = (radio_open or open_lime)()
    res["radio"] = getattr(radio, "info", lambda: None)()
    stream = None
    corr = 0.0
    first = None
    try:
        stream = (tone_start or start_tone)(radio, fs)
        res["points"] = out_pts = []
        n_read = 0
        for i, p in enumerate(pts):
            rec = dict(p, reads=[], chip_lo_mhz=None)
            out_pts.append(rec)
            nominal_b = p["b_hz"]
            for rep in range(a.repeats):
                lo = chip_lo_mhz(p["d_hz"], corr)
                rec["chip_lo_mhz"] = lo
                rc, m, text = read_tone(lo, "h3_%03d_%d" % (i, rep), abs(nominal_b))
                n_read += 1
                if rc != 0 or m is None:
                    raise StopRun("board tone step failed at d = %+.0f Hz: rc %s: %s" % (p["d_hz"], rc, text[-500:]))
                lvl = level_at_sign(m, nominal_b)
                read = {"tone_hz": m["tone_hz"], "level_dbfs": lvl, "floor_dbfs_hz": m["floor_dbfs_hz"], "peak_abs_fs": m["peak_abs_fs"], "phase": m["phase"],
                        "detected": detected(lvl, m["floor_dbfs_hz"]), "other_sign_dbfs": m["level_minus_dbfs"] if nominal_b > 0 else m["level_plus_dbfs"]}
                rec["reads"].append(read)
                if m["peak_abs_fs"] > RX_PEAK_STOP_FS:
                    raise StopRun("RX peak %.3f FS above %.1f" % (m["peak_abs_fs"], RX_PEAK_STOP_FS))
                if p["kind"] in ("centre", "inband"):
                    if first is None:
                        first = lvl
                        if abs(lvl - ref_dbfs0) > FIRST_TOL_DB or m["phase"] != 1:
                            raise StopRun("the first reading %.1f dBFS (phase %s) differs from the group 3 level %.1f dBFS by more than %.0f dB: wrong cabling or level" % (
                                lvl, m["phase"], ref_dbfs0, FIRST_TOL_DB))
                        corr = m["tone_hz"] - p["d_hz"]       # the TCXO offset of chip and Lime: the later LOs hit the nominal baseband frequencies
                        res["freq_corr_hz"] = corr
                    elif lvl > first + RISE_STOP_DB:
                        raise StopRun("an in-band reading %.1f dBFS is %.1f dB above the first (%.1f dBFS): the Lime level or the cabling changed" % (lvl, lvl - first, first))
                    j1 = lvl - gain_db
                    if j1 > J1_LIMIT_DBM - J1_MARGIN_DB:
                        raise StopRun("J1 estimate %.1f dBm above %.0f dBm" % (j1, J1_LIMIT_DBM - J1_MARGIN_DB))
            r0 = rec["reads"]
            print("  d %+8.0f Hz (b %+8.0f): level %s dBFS, floor %.1f%s" % (p["d_hz"], nominal_b, ", ".join("%.1f" % r["level_dbfs"] for r in r0), r0[0]["floor_dbfs_hz"],
                  "" if all(r["detected"] for r in r0) else "  (below detection)"), flush=True)
    finally:
        if stream is not None:
            try:
                stream.__exit__(None, None, None)
            except Exception as e:  # noqa: BLE001
                res["lime_stream_error"] = repr(e)
        try:
            radio.mute()
        finally:
            radio.close()
    res["analysis"] = analyse(res["points"])
    an = res["analysis"]
    e = an["edge_17k"]
    res["channel_meaning"] = ("droop at +-17 kHz against the centre: %s dB; the 34 kHz channel's edge sees this much slope, an equalizer with 15 T/2 taps absorbs a smooth droop; "
                              "alias into the channel: at least %s dB down (%s)" % (
                                  {k: (None if v is None or v["droop_db"] is None else round(v["droop_db"], 2)) for k, v in e.items()},
                                  None if an["alias_into_channel_min_rejection_db"] is None else round(an["alias_into_channel_min_rejection_db"], 1), an["alias_into_channel_bound"]))
    print("H3:", res["channel_meaning"], flush=True)


def run(a, **kw):
    res = {"step": "h3_droop_alias", "start": datetime.now(timezone.utc).isoformat(), "cabling": "lime-pads-j1 (group 3), pads %g dB" % a.pads_db, "pads_db": a.pads_db,
           "commit": G3.git_commit() if kw.get("commit", True) else None, "lime_lo_hz": F_LIME, "tone_rf_hz": F_RF}
    stop = None
    try:
        measure(a, res, **{k: v for k, v in kw.items() if k in ("radio_open", "tone_start")})
    except (StopRun, SystemExit) as e:
        stop = str(e) if not isinstance(e, SystemExit) or e.code not in (0, None) else None
        print("STOP:", stop, flush=True)
    except BaseException as e:  # noqa: BLE001
        stop = "%s: %s" % (type(e).__name__, e)
        res["exception"] = stop
        raise
    finally:
        ok_end = board_end(res)
        res["stop"], res["end_ok"], res["stop_time"] = stop, ok_end, datetime.now(timezone.utc).isoformat()
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "h3_droop_alias.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
        print("->", OUT / "h3_droop_alias.json")
    return 0 if stop is None and ok_end else 1


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_0090_lime", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan", "run"))
    ap.add_argument("--pads-db", type=float, required=True, help="attenuation between the Lime and J1 (at least 40)")
    ap.add_argument("--cal", default=str(G3_OUT / "cal.json"), help="the group 3 FSU level calibration")
    ap.add_argument("--board-json", default=str(G3_OUT / "board.json"), help="the group 3 board result (chip gain)")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--k-max", type=int, default=2, help="alias orders k = 1 .. k-max (both signs)")
    ap.add_argument("--cabling-confirmed", action="store_true", help="the owner has cabled Lime -> pads -> J1 (run only)")
    return ap


def parse(argv=None):
    a = build_parser().parse_args(argv)
    check_setup(a.pads_db)
    if not 1 <= a.repeats <= 10 or not 1 <= a.k_max <= 3:
        raise SystemExit("--repeats 1..10, --k-max 1..3")
    if a.step == "run" and not a.cabling_confirmed:
        raise SystemExit("--cabling-confirmed is required: the owner confirms Lime -> pads (>= 40 dB) -> J1")
    return a


def main(argv=None):
    a = parse(argv)
    if a.step == "plan":
        cal, board = load_group3(a.cal, a.board_json)
        plan, _ = build_plan(a, cal, board)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "plan_h3.json").write_text(json.dumps(plan, indent=1, default=str) + "\n")
        print_plan(plan)
        print("->", OUT / "plan_h3.json")
        return 0
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("SIGTERM")))
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
