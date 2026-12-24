# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""HAT group 5 (task 0089 C.1): the chip delays TX stream -> RX stream by a marker, over >= 100 fresh linked duplex starts, the 20 kHz leakage
line (TNR in 100 Hz) and the slot-phase detectors 1 and 2 of docs/cpp-port/slotphase-detector-notes.md on every start. PC side; the board step is
`txcal.sh delay` (tools/raspi-board/hat0088), the per-start analysis `g5_delay.py` (runs on the board after every batch, the same code here).

    python3 -m bench.hat_group5 plan                          limits, predicted J1, RX gain and duration of every variant (no board)
    python3 -m bench.hat_group5 delay --loop rf [--starts 100] [--batch 25]     RF loopback (MODE 0x0F + rf_loopback_en)
    python3 -m bench.hat_group5 delay --loop cable [--starts 100]               the cable path J2 -> 40 dB -> J1 (+ the on-board leak), no loopback bit
    python3 -m bench.hat_group5 delay --loop dig [--starts 20]                  the digital loopback (dig_loopback_en, MODE 0x03: the chip's TX off)
    python3 -m bench.hat_group5 summary                       the table of every variant run so far, the path comparison, the profile fields

CONDUCTED ONLY, the owner's cabling of task 0089: J2 -> 40 dB -> J1 (J1 not otherwise terminated), fan on, no FSU, no re-cabling. Every way
out runs the board step `end` (TX bits, loopback bits, TXFE1 off, TXFE2 at its measured reset 0x1F, GPIO22 low, both lines released: row 1).
Limits (before every run): the marker and the tone are sent at --dbfs peak (default -12 dBFS) at the lowest TX gain (TXFE1 0x00): the peak
envelope at J2 = the LO leakage (-3.1 dBm) + the -12 dBFS peak in phase (tools/sx1255_txcal.py predict_j2_pep_dbm) = -0.5 dBm, J1 = -40.5 dBm
with the 40 dB pads (limit -30 dBm, j1_limit_reason); the board refuses again (`predict` with the PC's number). RX gain: the highest whose
predicted peak (every path in phase, bench.hat_0089.choose_rx) stays at or below -12 dBFS; a capture at 0.98 FS is flagged (clipped). Pi at
75 degC: stop (before every start on the board, and between batches). TX on per batch: at most 40 starts and 60 s (board refusal).

What the delay is: (RX capture index - play index) of the marker at one linked start (snd_pcm_link, one trigger) = TX stream -> the chip's
interpolator, DAC, mixer, RF path, mixer, ADC, decimator -> RX stream, PLUS the SoC side's FIFO / DMA alignment of the start (i2s_duplex.cpp
run_file: per-start estimate play_ahead_est_frames from the ALSA pointers). The RF loopback, the cable path and the on-board leakage share the
digital filters and differ by nanoseconds (cable: about 5 ns/m) against 6.67 us per sample: they give one correlation peak, the same delay; the
variants with and without rf_loopback_en show it (same delay within the spread, different level). The split into TX and RX delay is NOT
possible in-band: every loop of the chip contains both filters (the digital loopback, if it returns anything, loops at the converters' bit
streams per the datasheet text: interpolator + decimator again, without the analogue part). It needs an external reference: the Lime (or any
source with a known time) into J1 against a time stamp of the RX stream (RX alone), or a scope on the I2S data line and on J2 (TX alone).
Output: analysis/results/hat_bringup_0084/group5/delay_<loop>[_<label>].json, summary.json.
"""
import argparse
import json
import math
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from bench import hat_0089 as H
from bench import hat_group4 as G4
from bench import hat_txcal as B

T = B.T
REPO = B.REPO
sys.path.insert(0, str(REPO / "tools" / "raspi-board" / "hat0088"))
import g5_delay as G5  # noqa: E402

OUT = REPO / "analysis" / "results" / "hat_bringup_0084" / "group5"
BINARY = "cpp-spike/build-a64/bin/i2s_duplex"
OFFSET_HZ = 20000                 # TX LO 20 kHz above the RX LO: detector 1 needs it; at 0 the LO line sits on the RX DC (0088 C.1 Table 3)
GAIN = (0, 0)                     # TXFE1 0x00: the lowest TX gain (every level of group 4 / 0088 C.1 is known there)
RATE = G5.RATE
PER_START_S = 0.48 + 0.06 + 0.35  # play + tail + process start / ALSA open (estimate, measured by the first run)
ANALYSE_S = 1.0                   # g5_delay.py analyse per start on the Pi (estimate: 0.25 s on the PC)
BATCH_OVERHEAD_S = 15.0           # ssh, hat_pa run, register writes per batch (estimate)
SOC_FIFO_FRAMES_0079 = 53         # task 0079: the Pi's I2S FIFO / DMA round trip in the wire loopback (192 kS/s, Pi master): inside CHAIN_S (0.276 ms)
TNR_NEEDED_DB = 12.6              # bench plan step 8: 9.6 dB (P_wrong < 1e-6, N = 16384, IRR 24 dB) + 3 dB margin
DETECT_LOOPS = {"rf": True, "cable": False, "dig": None}


class StopRun(B.StopRun):
    pass


# ---- limits and the plan (pure) ---------------------------------------------------------------------------------------------------------------
def j2_lines(dbfs, gain=GAIN):
    """The J2 lines of the stream (model): the LO leakage and the marker / tone peak (sent one after the other, never together)."""
    return [H.lo_j2_dbm(gain), H.tone_j2_dbm(gain, dbfs)]


def prediction(dbfs, pads_db, gain=GAIN):
    """Peak envelope at J2 (the LO line and the marker / tone peak in phase) and the refusal reason, if any."""
    p = T.predict_j2_pep_dbm(*gain, 0j, dbfs, 1)
    return p, (T.limit_reason(p) or T.j1_limit_reason(p, pads_db))


def rx_choice(loop, dbfs, fixed=None, gain=GAIN):
    """The RX gain of a variant: rf / cable by choose_rx (the detector-1 window as the noise bandwidth); dig: the lowest (6, 0) (a digital loop
    has no analogue level to predict). fixed: --rx, checked against the target."""
    cap = G5.DET_N / RATE
    if loop == "dig":
        return {"rx": list(fixed or (6, 0)), "path": "dig", "peak_dbfs": None, "lines_dbfs": None}
    rfloop = DETECT_LOOPS[loop]
    if fixed:
        r = H.rx_prediction(j2_lines(dbfs, gain), rfloop, *fixed, cap)
        if r["peak_dbfs"] > H.RX_PEAK_TARGET_DBFS:
            raise StopRun("--rx %s: predicted peak %.1f dBFS above %.0f dBFS" % (fixed, r["peak_dbfs"], H.RX_PEAK_TARGET_DBFS))
        return r
    return H.choose_rx(j2_lines(dbfs, gain), rfloop, cap)


def duration_s(starts, batch):
    nb = math.ceil(starts / batch)
    return starts * (PER_START_S + ANALYSE_S) + nb * BATCH_OVERHEAD_S + 40.0     # + setup and end


def plan_rows(a):
    rows = []
    p, why = prediction(a.dbfs, a.pads_db)
    for loop in ("rf", "cable", "dig"):
        r = rx_choice(loop, a.dbfs)
        paths = {}
        if loop != "dig":
            for path in ("loop", "cable", "board"):
                if path == "loop" and loop != "rf":
                    continue
                paths[path] = round(H.tone_j2_dbm(GAIN, a.dbfs) + H.path_db(path, *r["rx"]), 1)
        rows.append({"loop": loop, "gain": list(GAIN), "dbfs": a.dbfs, "pred_j2_dbm": round(p, 2) if loop != "dig" else None,
                     "pred_j1_dbm": round(p - a.pads_db, 2) if loop != "dig" else None, "refused": why if loop != "dig" else None, "rx": r["rx"],
                     "rx_peak_dbfs": None if r["peak_dbfs"] is None else round(r["peak_dbfs"], 1), "marker_peak_rx_dbfs_by_path": paths,
                     "starts": a.starts, "minutes": round(duration_s(a.starts, a.batch) / 60, 1),
                     "tx_on_per_batch_s": round(min(a.batch, a.starts) * PER_START_S, 1)})
    return rows


# ---- the per-start rows and their summary (pure) ----------------------------------------------------------------------------------------------
def compact(g):
    """One "#g5" result -> the row kept in the JSON."""
    d = g.get("duplex") or {}
    al = d.get("align") or {}
    return {"start": g.get("start"), "delay_samples": g.get("delay_samples"), "delay_ms": g.get("delay_ms"), "marker_spread": g.get("marker_spread_samples"),
            "markers_found": g.get("markers_found"), "gain_db": g.get("gain_db"), "peak_snr_db": g.get("peak_snr_db"), "slot_phase": g.get("slot_phase"),
            "det1": {k: (g.get("det1") or {}).get(k) for k in ("decision", "tnr_100hz_db", "plus_dbfs", "minus_dbfs", "noise_dbfs")},
            "det2": {k: (g.get("det2") or {}).get(k) for k in ("decision", "tnr_100hz_db", "in_place_dbfs", "shifted_dbfs", "noise_dbfs", "rx_conjugated")},
            "peak_fs": g.get("peak_fs"), "clipped": g.get("clipped"), "error": g.get("error"),
            "linked": d.get("linked"), "basis": al.get("basis"), "trigger_diff_ns": al.get("trigger_diff_ns"), "play_ahead_est_frames": al.get("play_ahead_est_frames"),
            "play_delay_first_read": al.get("play_delay_first_read"), "cap_avail_first_read": al.get("cap_avail_first_read"),
            "xruns": (d.get("xruns_capture") or 0) + (d.get("xruns_playback") or 0), "exit": d.get("exit"), "temp_c": d.get("temp_c")}


def counts(v):
    out = {}
    for x in v:
        out[str(x)] = out.get(str(x), 0) + 1
    return out


def summarise(rows, rate=RATE):
    """The statistics of one variant over its starts. Only linked starts with a marker enter the delay."""
    ok = [r for r in rows if r.get("delay_samples") is not None and r.get("linked") is not False and not r.get("xruns")]
    d = [r["delay_samples"] for r in ok]
    s = {"starts": len(rows), "used": len(ok), "unlinked": sum(1 for r in rows if r.get("linked") is False),
         "xrun_starts": sum(1 for r in rows if r.get("xruns")), "no_marker": sum(1 for r in rows if r.get("delay_samples") is None),
         "delay_samples": G5.stats(d), "delay_ms": G5.stats([x / rate * 1e3 for x in d]),
         "delay_integer_hist": counts(int(round(x)) for x in d), "marker_spread_max": max((r["marker_spread"] or 0.0 for r in ok), default=None),
         "gain_db": G5.stats([r["gain_db"] for r in ok]), "peak_snr_db_min": min((r["peak_snr_db"] for r in ok), default=None),
         "slot_phase": counts(r.get("slot_phase") for r in rows), "det1": counts((r.get("det1") or {}).get("decision") for r in rows),
         "det2": counts((r.get("det2") or {}).get("decision") for r in rows),
         "tnr_100hz_db": G5.stats([(r.get("det1") or {}).get("tnr_100hz_db") for r in rows]),
         "det2_tnr_100hz_db": G5.stats([(r.get("det2") or {}).get("tnr_100hz_db") for r in rows]),
         "play_ahead_est_frames": G5.stats([r.get("play_ahead_est_frames") for r in ok]), "trigger_diff_ns": G5.stats([r.get("trigger_diff_ns") for r in ok]),
         "clipped": sum(1 for r in rows if r.get("clipped")), "temp_c": G5.stats([r.get("temp_c") for r in rows])}
    n = len(rows)
    s["detectors_pass"] = bool(n) and s["det1"].get("in place", 0) == n and s["det2"].get("in place", 0) == n
    s["tnr_pass"] = s["tnr_100hz_db"] is not None and s["tnr_100hz_db"]["min"] >= TNR_NEEDED_DB
    return s


def compare_paths(a, b, name_a="rf", name_b="cable"):
    """Same delay within the spread? |median a - median b| <= 3 sqrt(std_a^2 + std_b^2) + 0.05 samples (the estimator's own error on the PC
    simulation is below 0.02 samples). The level difference says which path each variant saw."""
    if not (a and b and a.get("delay_samples") and b.get("delay_samples")):
        return None
    da, db_ = a["delay_samples"], b["delay_samples"]
    diff = da["median"] - db_["median"]
    tol = 3 * math.hypot(da["std"], db_["std"]) + 0.05
    return {"pair": [name_a, name_b], "delay_diff_samples": diff, "tolerance_samples": tol, "same_delay": abs(diff) <= tol,
            "gain_diff_db": (a["gain_db"]["median"] - b["gain_db"]["median"]) if a.get("gain_db") and b.get("gain_db") else None}


# ---- the profile fields and the draft preset (pure) -------------------------------------------------------------------------------------------
def chip_delay_s(total_delay_s, soc_frames=SOC_FIFO_FRAMES_0079, rate=RATE):
    """The chip's share of the measured loop delay: the total minus the SoC FIFO / DMA round trip, which the Pi presets already count in CHAIN_S
    (task 0079: 53 frames in the Pi-master wire loopback; assumed the same in frames in slave mode until a wire loopback in slave mode measures it)."""
    return total_delay_s - soc_frames / rate


def pi4_hat150_draft(total_delay_s, soc_frames=SOC_FIFO_FRAMES_0079, device_rate=150000, period=128):
    """DRAFT (task 0089 C.1; the preset is added to tnc/hwprofile.py only with the measured numbers): what a `pi4_hat150` preset would take from
    group 5. Returns the loop's chip parameters (sim.iqloop ChipParams: the whole TX+RX chip delay on the RX side, as the 7 ms of the repository,
    since the split is not measured) and the HwProfile overrides of pi4_batch_neon: c0's two I2S period terms at the device rate (CHAIN_S counts
    one RX and one TX period of 128 frames at 192 kS/s, 0.667 ms each; at 150 kS/s they are 0.853 ms: a consequence of the rate, not a
    measurement). Everything else stays the Pi preset's (decode model: local configuration)."""
    from tnc import hwprofile
    chip = chip_delay_s(total_delay_s, soc_frames, device_rate)
    d_periods = 2 * (period / device_rate - period / 192000.0)
    base = hwprofile.PI4_BATCH_NEON
    over = {"decode_c0_s": round(base.decode_c0_s + d_periods, 6)}
    return {"chip": {"device_rate": device_rate, "rx_filter_delay_s": chip, "tx_filter_delay_s": 0.0},
            "hw_overrides": over, "hw": replace(base, name="pi4_hat150", **over),
            "loop_table_args": ["--rx-filter-delay-ms", "%.3f" % (chip * 1e3), "--tx-filter-delay-ms", "0"],
            "notes": ["chip delay = measured TX stream -> RX stream delay %.3f ms - SoC FIFO / DMA %d frames (task 0079, Pi master; not measured in "
                      "slave mode)" % (total_delay_s * 1e3, soc_frames),
                      "TX / RX split not measured (needs an external reference): the whole chip delay on the RX side, as the 7 ms assumption was",
                      "c0: + %.3f ms for the two I2S periods at %d S/s (derived)" % (d_periods * 1e3, device_rate)]}


def profile_fields(summ):
    """The profile fields with measured values against the H3-era assumption (the list of task 0084 item 4 / 0089 C.1)."""
    rf = (summ.get("rf") or {}).get("delay_samples")
    tot = rf["median"] / RATE if rf else None
    out = [{"field": "chip filter delay (sim.iqloop ChipParams.rx_filter_delay_s + tx_filter_delay_s)", "assumed": "7 ms (H3-era, one number on the RX side)",
            "measured": None if tot is None else "TX stream -> RX stream %.3f ms (%.2f samples at 150 kS/s), chip share %.3f ms after the SoC FIFO / DMA "
            "estimate" % (tot * 1e3, rf["median"], chip_delay_s(tot) * 1e3),
            "status": "measured (total); split TX / RX open (external reference)" if tot else "open (group 5 not run)"},
           {"field": "adapter delays at 150 kS/s (566/375)", "assumed": "0.08 ms (design, in CHAIN_S)", "measured": None,
            "status": "not measured here (inside the C++ chain, not the chip); design value stays"},
           {"field": "I2S period terms of CHAIN_S", "assumed": "2 x 0.667 ms (128 frames at 192 kS/s)", "measured": "2 x 0.853 ms at 150 kS/s (derived)",
            "status": "derived from the rate"},
           {"field": "I2S FIFO / DMA round trip (CHAIN_S)", "assumed": "0.276 ms (53 frames, Pi master wire loopback, task 0079)",
            "measured": None if not (summ.get("rf") or {}).get("play_ahead_est_frames") else
            "ALSA pointer estimate per start: median %.1f frames (spread %.1f)" % (summ["rf"]["play_ahead_est_frames"]["median"], summ["rf"]["play_ahead_est_frames"]["std"]),
            "status": "estimate only (the DMA pointers, not the wire); a slave-mode wire loopback would measure it"},
           {"field": "I/O lateness", "assumed": "0.311 ms p99.99 (task 0079)", "measured": None, "status": "not measured in group 5 (a timing run of its own)"},
           {"field": "slave-mode start behaviour", "assumed": "static slot phase (group 3: 1200 starts)",
            "measured": None if not summ.get("rf") else "slot phase %s, detector 1 %s, detector 2 %s over %d linked duplex starts" % (
                summ["rf"]["slot_phase"], summ["rf"]["det1"], summ["rf"]["det2"], summ["rf"]["starts"]), "status": "measured" if summ.get("rf") else "open"}]
    return out


# ---- the board run ------------------------------------------------------------------------------------------------------------------------------
class BoardRunner:
    def __init__(self, a):
        self.a = a

    def setup(self, res, rx):
        subprocess.run([str(G4.RASPI / "raspi-sync-up"), BINARY], check=True, cwd=REPO)
        return B.board_setup(res, self.a, offset_hz=OFFSET_HZ, rx=tuple(rx))

    def delay(self, args, timeout):
        b = B.TxBurst(*args)
        try:
            rc = b.finish(timeout)
        except BaseException:
            b.stop()
            raise
        return rc, b.lines

    def end(self, res):
        return B.board_end(res)


def board_args(a, loop, rx, pred):
    args = ["delay", "--dac-gain", str(GAIN[0]), "--mixer-gain", str(GAIN[1]), "--dbfs", "%g" % a.dbfs, "--tone-hz", "%g" % a.tone_hz,
            "--rx-lna", str(rx[0]), "--rx-pga", str(rx[1]), "--starts", str(a.starts), "--batch", str(a.batch), "--keep", str(a.keep)]
    if loop == "rf":
        args.append("--rfloop")
    elif loop == "dig":
        args += ["--digloop", "--mode-bits", a.dig_mode]
    if pred is not None:
        args += ["--pred-dbm", "%.2f" % pred]
    return args


def parse_lines(lines):
    out = []
    for l in lines:
        l = l.strip().replace("\r", "")
        if l.startswith("#g5 "):
            out.append(json.loads(l[4:]))
    return out


def body_delay(a, res, run):
    loop = a.loop
    pred, why = prediction(a.dbfs, a.pads_db)
    if why and loop != "dig":
        raise StopRun("not started: %s" % why)
    r = rx_choice(loop, a.dbfs, a.rx)
    res.update({"loop": loop, "rx_choice": r, "pred_j2_dbm": round(pred, 2), "pred_j1_dbm": round(pred - a.pads_db, 2), "dbfs": a.dbfs, "tone_hz": a.tone_hz,
                "gain": list(GAIN), "starts_wanted": a.starts, "batch": a.batch})
    run.setup(res, r["rx"])
    args = board_args(a, loop, r["rx"], pred if loop != "dig" else None)
    res["board_args"] = args
    t0 = time.time()
    rc, lines = run.delay(args, a.starts * 4.0 + 300.0)
    res["board_s"] = round(time.time() - t0, 1)
    res["board_rc"] = rc
    res["placement"] = next((l.strip() for l in lines if l.startswith("Placement:")), None)
    res["board_items"] = [l.strip() for l in lines if l.startswith(("PASS", "FAIL", "INFO", "SUMMARY", "  FAIL", "#temp_stop", "#batch"))]
    res["rows"] = [compact(g) for g in parse_lines(lines)]
    res["summary"] = summarise(res["rows"])
    if rc != 0:
        raise StopRun("board delay step exit %s (rows %d): %s" % (rc, len(res["rows"]), " | ".join(res["board_items"][-6:])))
    if res["summary"]["clipped"]:
        raise StopRun("%d captures clipped: lower the RX gain (--rx)" % res["summary"]["clipped"])


def common_result(a, step):
    return {"step": step, "task": "0089 C.1 (HAT group 5)", "start": datetime.now(timezone.utc).isoformat(),
            "commit": "test" if a.fake_commit else G4.git_commit(), "cabling": "J2 -> %g dB -> J1 (owner, task 0089); no FSU; fan on" % a.pads_db,
            "freq_mhz": a.freq_mhz, "tx_offset_hz": OFFSET_HZ, "board_id": a.board_id,
            "limits": {"j1_limit_dbm": T.J1_LIMIT_DBM, "j2_limit_dbm": T.J2_LIMIT_DBM, "pads_db": a.pads_db, "rx_peak_target_dbfs": H.RX_PEAK_TARGET_DBFS,
                       "temp_stop_mc": T.TEMP_STOP_MC, "max_starts_per_child": 40, "max_tx_s_per_child": 60}}


def write_json(name, res, out=OUT):
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{name}.json"
    p.write_text(json.dumps(res, indent=1, default=str) + "\n")
    print(f"-> {p}")
    return p


def run_delay(a, runner=None):
    res = common_result(a, "delay")
    run = runner or BoardRunner(a)
    stop = None
    try:
        body_delay(a, res, run)
    except B.StopRun as e:
        stop = str(e)
        print("STOP:", stop, flush=True)
    except BaseException as e:
        stop = "interrupted: %r" % e
        raise
    finally:
        ok_end = run.end(res)
        res["stop"], res["end_ok"] = stop, ok_end
        res.pop("_synced", None)
        if a.no_write:
            a.last_result = res
        else:
            write_json("delay_%s" % a.loop + (f"_{a.label}" if a.label else ""), res, a.out)
    s = res.get("summary")
    if s:
        print(summary_text({a.loop: s}))
    return 0 if stop is None and ok_end else 1


def summary_text(summ):
    lines = ["| variant | starts used | delay samples median (std; min..max) | delay ms | gain dB | slot phase | det 1 | det 2 | TNR 100 Hz min dB | "
             "SoC estimate frames |", "|---|---|---|---|---|---|---|---|---|---|"]
    for k, s in summ.items():
        if not isinstance(s, dict) or "delay_samples" not in s:
            continue
        d, m = s["delay_samples"], s["delay_ms"]
        lines.append("| %s | %d of %d | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            k, s["used"], s["starts"], "-" if not d else "%.3f (%.3f; %.3f..%.3f)" % (d["median"], d["std"], d["min"], d["max"]),
            "-" if not m else "%.4f" % m["median"], "-" if not s["gain_db"] else "%.1f" % s["gain_db"]["median"], s["slot_phase"], s["det1"], s["det2"],
            "-" if not s["tnr_100hz_db"] else "%.1f" % s["tnr_100hz_db"]["min"],
            "-" if not s["play_ahead_est_frames"] else "%.1f (%.1f)" % (s["play_ahead_est_frames"]["median"], s["play_ahead_est_frames"]["std"])))
    return "\n".join(lines)


def cmd_summary(a):
    summ = {}
    for p in sorted(Path(a.out).glob("delay_*.json")):
        d = json.loads(p.read_text())
        if d.get("summary"):
            summ[p.stem[len("delay_"):]] = d["summary"]
    res = {"variants": summ, "compare_rf_cable": compare_paths(summ.get("rf"), summ.get("cable")),
           "compare_rf_dig": compare_paths(summ.get("rf"), summ.get("dig"), "rf", "dig"), "profile_fields": profile_fields(summ),
           "skipped": ["TX / RX split of the delay: needs an external time reference (the Lime into J1 against the RX stream time, or a scope on the I2S "
                       "data line and J2)", "decimator droop and alias rejection with a swept tone (bench plan step 9): needs the group 3 cabling and the Lime"]}
    rf = (summ.get("rf") or {}).get("delay_samples")
    if rf:
        dr = pi4_hat150_draft(rf["median"] / RATE)
        res["pi4_hat150_draft"] = {k: v for k, v in dr.items() if k != "hw"}
    print(summary_text(summ))
    print(json.dumps({k: res[k] for k in ("compare_rf_cable", "compare_rf_dig")}, indent=1))
    if not a.no_write:
        write_json("summary", res, a.out)
    return res


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_group5", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan", "delay", "summary"))
    ap.add_argument("--loop", choices=("rf", "cable", "dig"), default="rf")
    ap.add_argument("--starts", type=int, default=100)
    ap.add_argument("--batch", type=int, default=25, help="starts per hat_pa run child (at most 40; at most 60 s of TX)")
    ap.add_argument("--keep", type=int, default=5, help="captures kept on the board (the first K starts)")
    ap.add_argument("--dbfs", type=float, default=G5.DEFAULT_DBFS, help="marker and tone peak in the stream")
    ap.add_argument("--tone-hz", type=float, default=G5.DEFAULT_TONE_HZ, help="detector 2's tone f0")
    ap.add_argument("--rx", default=None, help="RX gain 'LNA,PGA' (default: chosen by the model)")
    ap.add_argument("--dig-mode", choices=("rx-only", "tx-only"), default="rx-only", help="--loop dig: MODE 0x03 (default, TX off) or 0x07")
    ap.add_argument("--pads-db", type=float, default=H.MIN_PADS_DB)
    ap.add_argument("--board-id", default=H.BOARD_ID)
    ap.add_argument("--freq-mhz", type=float, default=H.F_MHZ)
    ap.add_argument("--label", default=None)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--no-write", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--fake-commit", action="store_true", help=argparse.SUPPRESS)
    return ap


def parse(argv):
    a = build_parser().parse_args(argv)
    if a.pads_db < H.MIN_PADS_DB:
        raise SystemExit("--pads-db %g: the cabling of task 0089 has 40 dB between J2 and J1 (refused below)" % a.pads_db)
    if not 1 <= a.batch <= 40 or not 1 <= a.starts <= 400:
        raise SystemExit("--batch 1..40, --starts 1..400")
    a.rx = tuple(int(v) for v in a.rx.split(",")) if a.rx else None
    a.last_result = None
    return a


def main(argv=None, runner=None):
    a = parse(argv)
    if a.step == "plan":
        rows = plan_rows(a)
        for r in rows:
            print(json.dumps(r))
        return 0
    if a.step == "summary":
        cmd_summary(a)
        return 0
    return run_delay(a, runner)


if __name__ == "__main__":
    sys.exit(main())
