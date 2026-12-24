# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 L item 2: the sensitivity effect of the chip's TX state. PER of a weak v1 signal from the Lime at J1 with the HAT's chip TX off (A),
enabled-idle uncorrected (B) and enabled-idle corrected (C); the number the owner needs is the change of threshold B - A and C - A in dB.

    python3 -m bench.hat_0091_weak plan  [--modes qpsk,qam64,ack] [--states A,B,C] [--centre-dbfs ...] [--levels-db ...]   limits, levels, time (no hardware; needs modem_native)
    python3 -m bench.hat_0091_weak build                          the cyclic Lime streams (C++ TX build, core rate = the Lime's rate) + manifests (no hardware)
    python3 -m bench.hat_0091_weak run --cabling-confirmed [--states A,B,C] [--modes qpsk,qam64,ack] [--bursts 200] [--rounds 2] [--lime-gain G]
    python3 -m bench.hat_0091_weak decode [--jobs N] [--no-python]   both receivers on every capture, alignment to the stream, counts per level (PC only)
    python3 -m bench.hat_0091_weak summary [--labels L1,L2]       PER with Wilson intervals, thresholds (10 % PER), B - A and C - A (analysis/results/lo_into_rx_0091/weak_summary[_<labels>].md/.json)
    --label NAME (build / run / decode / summary) keeps several runs side by side: streams and captures in bench/hat_0091_caps/weak/NAME/, weak_run_NAME.json,
    weak_decode_NAME.json. `summary --labels L1,L2` pools them on the ABSOLUTE level axis (stream dBFS + Lime gain above the minimum = dBm at J1 - offset): the
    same mode at different centres per state (A around its threshold, B / C 15-35 dB higher) is the normal case, thresholds and B - A / C - A are in dB of that axis.
    The RX level per level is measured in state A where A has that level, else the stream level plus A's median measured offset (marked *).

Cabling (the owner's, confirmed with --cabling-confirmed): Lime TX -> 40 dB pads -> J1; J2 -> 50 ohm directly (owner). HAT RX at (1, 15) (the weak-signal
gain), RX LO = TX LO = 430.000 MHz (setup offset 0: the chip's TX line falls on the RX's own DC, the product case), the Lime LO 430.000 MHz, never moved
(no Lime LO offset, docs/hardware/lime-dc-offset.md). The Lime starts at its minimum gain (sounder.lime sets it first); --lime-gain raises it.

Signals: three modes, each one cyclic Lime stream: qpsk = ladder mode 0 (QPSK 1/2), 250 user bytes; qam64 = ladder mode 10 (64-QAM 5/6), 250 user bytes; ack =
QPSK 1/2 with 20 user bytes (the product's ACK receive case). The stream holds n_levels x reps bursts, burst idx at level idx mod n_levels (interleaved: drift
hits every level alike); the level of a burst is its RMS while it is on (dBFS of the Lime stream) = centre + the relative level. seq = 0x4000 | mode_id << 8 | idx
gives mode and level of every decoded burst (the payload is regenerable from seq: sounder.frame_v1.test_payload). Gaps 30 ms.
Run: mode outer (one Lime stream per mode), per mode `rounds` rounds of the states in the given order (drift is spread over the states); the HAT captures 10 s
windows (A: `txcal.sh rxfloor --save`, B / C: `play` of the idle files of bench.hat_0091_lo, which `python3 -m bench.hat_0091_lo build` writes) until every
level has at least --bursts bursts sent inside the captured windows.
Alignment of a capture with the cyclic stream (the clocks differ by tens of ppm: 10 s = well below 1 ms): the header events of the C++ receiver (decoded or
not: header_ok with a valid seq) give the phase of the stream at capture start (stream position of the burst minus its event start, circular cluster of 10 ms),
refined by a search of the burst-on / burst-off power contrast (+-15 ms, 0.2 ms steps; the bursts of a mode have nearly equal length, so power alone cannot
tell which burst is which: no power-only alignment). A capture without any valid header event is `unaligned` and counted with the expected number of sent
bursts per level, none decoded (its decodes, if any, cannot exist without a header). Decodes are matched to the burst windows by seq AND start time (the seq
repeats every cycle). A burst counts as sent when it lies wholly inside the capture less 50 ms at each end; decoded = the right payload (C++ receiver: PAYLOAD_DECODED, every codeword
ok; Python receiver rx_v1 as in bench.hat_0090), matched to the burst window by seq and start time (the seq repeats every cycle). The RX level of every level (noise-subtracted burst power, dBFS and dBm at J1) is measured in every capture;
the table uses state A.
Threshold per (state, mode, receiver): the level (dBFS of the Lime stream, the same axis in every state) where PER crosses 10 %, linear in PER between the levels
of the isotonic (monotone) curve; uncertainty: parametric bootstrap over the binomial counts (400 draws). B - A and C - A with the quadrature sum of both.
Limits (written into the plan before the Lime starts): the level at J1 predicted from the group 3 calibration (RMS -12 dBFS at the minimum gain and 40 dB of pads
= -101.7 dBm) plus the stream level plus 3 dB peak plus the Lime gain above the minimum (1 dB per unit) must be at most -30 dBm (the project limit) and
-60 dBm (this tool's own cap): refused otherwise; the HAT's TX limits are those of bench.hat_0091_lo (predicted J2 at or below the target, the play step refuses
again); a capture at 0.98 FS stops; the Pi stops at 75 degC (board). Every way out (also Ctrl-C and SIGTERM) stops the Lime stream, mutes and closes the Lime
and runs the board `end`.
"""
import argparse
import json
import math
import signal
import sys
import time
from fractions import Fraction
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

from bench import hat_0089 as H
from bench import hat_0090 as H90
from bench import hat_0091_lo as LO
from bench import hat_group3 as G3

T = LO.T
REPO = LO.REPO
sys.path.insert(0, str(REPO / "tools"))
import i2s_file as I2SF  # noqa: E402

OUT = REPO / "analysis" / "results" / "lo_into_rx_0091"
CAPS = REPO / "bench" / "hat_0091_caps" / "weak"          # gitignored (bench/hat_0091_caps/)
RATE = 150000
CORE_RATE = 226400                                          # 28.3 ksym/s x 8: the Lime's rate and the core's
FILE_S = LO.FILE_S
GAP_S = 0.030
GUARD_S = 0.050
SEQ_BASE = 0x4000
MODES = {"qpsk": dict(id=0, mode=0, user=250), "qam64": dict(id=1, mode=10, user=250), "ack": dict(id=2, mode=0, user=20)}
# first guesses: group 3 gives the chip's floor -135.5 dBFS/Hz and -64.27 dBFS for a Lime tone at RMS -12 dBFS (min gain, 40 dB pads), i.e. 26.7 dB SNR at -12
# in the 28.3 kHz of the signal; QPSK 1/2 is expected near 4 dB, 64-QAM 5/6 near 22-24 dB (to be corrected from the first plan / pilot run).
CENTRE_DBFS = {"qpsk": -34.0, "ack": -34.0, "qam64": -14.0}
LEVELS_DB = tuple(-3.5 + i for i in range(8))
REF_RMS_DBFS = -12.0
REF_J1_DBM = -101.68                                        # group 3 calibration (cal.json: the Lime tone at RMS -12 dBFS, minimum gain, 40 dB pads)
REF_PADS_DB = 40.0
COUPLING_DB = -64.268 - REF_RMS_DBFS                        # chip reading (dBFS) of that tone minus its stream level: -52.27 dB
FLOOR_DBFS_HZ = -135.511
NOISE_BW_HZ = 28300.0
PEAK_ALLOW_DB = 3.0
TOOL_CAP_J1_DBM = -60.0
LIME_MIN_GAIN_ASSUMED = 0.0
PER_TARGET = 0.10
STATE_KINDS = ("floor", "idle")
CHUNK = 12                                                  # captures per board call (the board keeps them in playcap/ until the next play)
NBOOT = 400


class StopRun(LO.StopRun):
    pass


# ---- seq <-> level, layout (pure) ----------------------------------------------------------------------------------------------------------------
def seq_encode(mode_id, idx):
    if not (0 <= mode_id < 4 and 0 <= idx < 256):
        raise ValueError("mode_id < 4 and idx < 256")
    return SEQ_BASE | (mode_id << 8) | idx


def seq_decode(seq, n_levels):
    """(mode_id, idx, level) or None for a seq that is not ours."""
    if (seq & ~0x3FF) != SEQ_BASE:
        return None
    mode_id, idx = (seq >> 8) & 3, seq & 0xFF
    return mode_id, idx, idx % n_levels


def level_of(idx, n_levels):
    return idx % n_levels


def cycle_layout(lengths, fs=CORE_RATE, gap_s=GAP_S):
    """Start / end sample of every burst of the cycle (each burst preceded by a gap) and the cycle length."""
    gap = int(round(gap_s * fs))
    pos, at = [], gap
    for n in lengths:
        pos.append((at, at + n))
        at += n + gap
    return pos, at


def cyc_blocks(x, block=8192):
    """Endless blocks of the cyclic stream x (phase continuous across the wrap)."""
    n, at = len(x), 0
    while True:
        idx = (at + np.arange(block)) % n
        yield None, x[idx]
        at = (at + block) % n


def burst_header(mode_id, idx):
    from sounder import frame_v1 as F
    m = next(v for v in MODES.values() if v["id"] == mode_id)
    seq = seq_encode(mode_id, idx)
    return dict(type=F.TYPE_DATA, source="OE3TEC", dest=0x1234, seq=seq, sinr=255, src_ssid=0, mode=m["mode"], rate=0), F.test_payload(seq, m["user"])


def level_plan(mode, centre, levels_db):
    return [round(centre[mode] + r, 3) for r in levels_db]


def j1_peak_dbm(level_dbfs, lime_gain, min_gain, pads_db):
    """Predicted peak level at J1: the group 3 calibration scaled to the stream level, the Lime gain above the minimum (1 dB per unit) and the pads."""
    return REF_J1_DBM + (level_dbfs - REF_RMS_DBFS) + max(0.0, lime_gain - min_gain) + (REF_PADS_DB - pads_db) + PEAK_ALLOW_DB


def check_j1(centre, levels_db, modes, lime_gain, min_gain, pads_db):
    """Per mode the predicted peak at J1 at the highest level; raises SystemExit above the tool cap or the project limit."""
    rows = {}
    for m in modes:
        top = max(level_plan(m, centre, levels_db))
        p = j1_peak_dbm(top, lime_gain, min_gain, pads_db)
        rows[m] = round(p, 2)
        if p > T.J1_LIMIT_DBM:
            raise SystemExit("mode %s: predicted peak %.1f dBm at J1 is above the project limit %.0f dBm: refused" % (m, p, T.J1_LIMIT_DBM))
        if p > TOOL_CAP_J1_DBM:
            raise SystemExit("mode %s: predicted peak %.1f dBm at J1 is above this tool's cap %.0f dBm: refused (lower --centre-dbfs / --lime-gain)" % (m, p, TOOL_CAP_J1_DBM))
    return rows


def expected_snr_db(level_dbfs, lime_gain, min_gain):
    return level_dbfs + COUPLING_DB + max(0.0, lime_gain - min_gain) - (FLOOR_DBFS_HZ + 10 * math.log10(NOISE_BW_HZ))


# ---- build (C++ TX build, no hardware) -----------------------------------------------------------------------------------------------------------
def caps_dir(label=""):
    return CAPS / label if label else CAPS


def sfx(label=""):
    return "_" + label if label else ""


def run_path(label=""):
    return OUT / ("weak_run%s.json" % sfx(label))


DC_BLOCK = "none"         # decode / summary: --dc-block none | mean | ma10 (task 0091 L: the receiver has no DC removal; the HAT's own RX DC kills detection)
DC_MA_N = 1500            # ma10: subtract the 10 ms moving average (a notch of about +-50 Hz; tracks the corrected TX residual's wander)


def dc_block(x, how):
    """The DC removal applied before the receivers (none: no removal; rx: none here, the receivers' own DC removal of task 0092 A, see rx_dc_env)."""
    if how in ("none", "rx"):
        return x
    if how == "mean":
        return x - np.mean(x)
    if how == "ma10":
        k = np.ones(DC_MA_N) / DC_MA_N
        return x - (np.convolve(x.real, k, "same") + 1j * np.convolve(x.imag, k, "same"))
    raise ValueError(how)


def rx_dc_env(how):
    """Task 0092 H.1: 'rx' switches the receivers' own DC removal on (C++ MODEM_DC=1: the stage and the DC column, the product default since
    task 0092; Python rx_v1.DC_REMOVE / DC_FIT); every other choice pins it off, so that the decodes of task 0091 L stay reproducible."""
    import os
    from analysis import rx_v1
    on = how == "rx"
    os.environ["MODEM_DC"] = "1" if on else "0"
    rx_v1.DC_REMOVE = rx_v1.DC_FIT = on


BLOCK = 4096              # decode: the C++ block (task 0091 L: 4096; the product default since task 0092 B: 1024, --block 1024)


def decode_path(label=""):
    return CAPS / ("weak_decode%s%s%s.json" % (sfx(label), "" if DC_BLOCK == "none" else "_dc" + DC_BLOCK, "" if BLOCK == 4096 else "_b%d" % BLOCK))


def stream_path(mode, label=""):
    return caps_dir(label) / ("stream_%s.npy" % mode)


def manifest_path(mode, label=""):
    return caps_dir(label) / ("stream_%s.json" % mode)


def build_mode(srv, mode, centre, levels_db, reps, fs=CORE_RATE):
    """The cyclic stream of one mode: n_levels x reps bursts (core rate output of the C++ TX build, each scaled to its level: RMS while on), the manifest."""
    m = MODES[mode]
    n_lev = len(levels_db)
    if n_lev * reps > 256:
        raise SystemExit("levels x reps must be at most 256 (seq idx is 8 bit)")
    lv = level_plan(mode, centre, levels_db)
    raw = []
    for idx in range(n_lev * reps):
        h, user = burst_header(m["id"], idx)
        iq, _, _ = srv.tx_burst(h, user)
        # the layer returns device-rate samples only (150 kS/s): back to the core rate 226.4 kS/s (566/375), the Lime's rate (task 0096 D; the old server gave core rate)
        fr = Fraction(CORE_RATE, srv.device_rate)
        iq = resample_poly(np.asarray(iq, np.complex128), fr.numerator, fr.denominator)
        rms = math.sqrt(float(np.mean(np.abs(iq) ** 2)))
        raw.append((h["seq"], iq * (10 ** (lv[level_of(idx, n_lev)] / 20) / rms)))
    pos, ncyc = cycle_layout([len(b) for _, b in raw], fs)
    x = np.zeros(ncyc, np.complex64)
    for (a, b), (_, iq) in zip(pos, raw):
        x[a:b] = iq
    peak = float(np.max(np.abs(np.r_[x.real, x.imag])))
    if peak > 0.99:
        raise SystemExit("mode %s: the stream peaks at %.2f FS: lower --centre-dbfs" % (mode, peak))
    man = {"mode": mode, "mode_id": m["id"], "ladder_mode": m["mode"], "user_bytes": m["user"], "fs": fs, "cycle_n": ncyc, "cycle_s": ncyc / fs, "n_levels": n_lev,
           "reps": reps, "levels_rel_db": list(levels_db), "centre_dbfs": centre[mode], "levels_dbfs": lv, "peak_fs": peak,
           "bursts": [{"idx": i, "level": level_of(i, n_lev), "seq": s, "start": a, "end": b} for i, ((a, b), (s, _)) in enumerate(zip(pos, raw))]}
    return x, man


def do_build(a, srv=None):
    from sim.iqloop import layer as S
    caps_dir(a.label).mkdir(parents=True, exist_ok=True)
    own = srv is None
    srv = srv or S.LayerServer(None, RATE, 4096, a.scan_ms)
    try:
        for mode in a.modes:
            x, man = build_mode(srv, mode, a.centre, a.levels_db, a.reps)
            np.save(stream_path(mode, a.label), x)
            manifest_path(mode, a.label).write_text(json.dumps(man, indent=1) + "\n")
            print("  %-6s cycle %.2f s, %d bursts, burst %.0f-%.0f ms, peak %.2f FS" % (mode, man["cycle_s"], len(man["bursts"]),
                  1e3 * min(b["end"] - b["start"] for b in man["bursts"]) / man["fs"], 1e3 * max(b["end"] - b["start"] for b in man["bursts"]) / man["fs"], man["peak_fs"]))
    finally:
        if own:
            srv.close()
    return 0


# ---- plan --------------------------------------------------------------------------------------------------------------------------------------------
def windows_needed(man, bursts, file_s=FILE_S):
    """Capture windows per (state, mode) so that every level has at least `bursts` sent bursts inside the windows (expected count, 5 % margin)."""
    t_eff = file_s - 2 * GUARD_S
    per_window = man["reps"] * t_eff / man["cycle_s"]
    return max(1, math.ceil(1.05 * bursts / per_window)), per_window


def time_estimate_s(state_kind, windows, rounds):
    per_round = math.ceil(windows / rounds)
    if state_kind == "floor":
        return windows * (FILE_S + 4.0) + rounds * 15
    return windows * (FILE_S + H90.START_OVERHEAD_S + 1.5) + rounds * (math.ceil(per_round / max(1, H90.max_batch(FILE_S))) * H90.BATCH_OVERHEAD_S + 20)


def check_states(states):
    for s in states:
        if s not in LO.STATES or LO.STATES[s]["kind"] not in STATE_KINDS:
            raise SystemExit("state %s: only floor / idle states of hat_0091_lo.STATES (A, A2, B, C, Bt, Ct, D0, D2, D7, D7u)" % s)


def do_plan(a, mans=None, srv=None, write=True):
    check_states(a.states)
    c0 = H.stored_c0(H.BOARD_ID)
    min_gain = LIME_MIN_GAIN_ASSUMED
    j1 = check_j1(a.centre, a.levels_db, a.modes, a.lime_gain if a.lime_gain is not None else min_gain, min_gain, a.pads_db)
    if a.pads_db < H.MIN_PADS_DB:
        raise SystemExit("--pads-db below 40")
    states = []
    for s in a.states:
        st = LO.STATES[s]
        p = LO.pred_j2(st, c0)
        if p is not None and (p > LO.J2_TARGET_DBM or p - a.pads_db > T.J1_LIMIT_DBM):
            raise SystemExit("state %s: predicted J2 %.1f dBm above the target" % (s, p))
        states.append({"state": s, "kind": st["kind"], "what": st["what"], "pred_j2_dbm": None if p is None else round(p, 2), "file": None if st["kind"] == "floor" else LO.idle_file(st, c0).name})
    if mans is None:
        from sim.iqloop import layer as S
        own = srv is None
        srv = srv or S.LayerServer(None, RATE, 4096, a.scan_ms)
        try:
            mans = {m: build_mode(srv, m, a.centre, a.levels_db, a.reps)[1] for m in a.modes}
        finally:
            if own:
                srv.close()
    gain = a.lime_gain if a.lime_gain is not None else min_gain
    modes, total = {}, 0.0
    for m in a.modes:
        man = mans[m]
        w, per_window = windows_needed(man, a.bursts)
        est = sum(time_estimate_s(LO.STATES[s]["kind"], w, a.rounds) for s in a.states)
        total += est + 30
        modes[m] = {"cycle_s": round(man["cycle_s"], 3), "bursts_per_cycle": len(man["bursts"]), "levels_dbfs": man["levels_dbfs"], "levels_rel_db": man["levels_rel_db"],
                    "peak_fs": round(man["peak_fs"], 3), "pred_j1_peak_dbm": j1[m], "windows_per_state": w, "sent_per_level_per_window": round(per_window, 2),
                    "expected_snr_db": [round(expected_snr_db(l, gain, min_gain), 1) for l in man["levels_dbfs"]], "time_min": round(est / 60, 1)}
    plan = {"task": "0091 L.2", "cabling": cabling_text(a), "freq_mhz": 430.0, "rx_gain": list(LO.RX_WEAK), "rx_lo_offset_hz": 0, "lime_lo_mhz": 430.0, "lime_gain": a.lime_gain,
            "lime_min_gain_assumed": min_gain, "pads_db": a.pads_db, "bursts_per_level": a.bursts, "rounds": a.rounds, "reps": a.reps, "states": states, "modes": modes,
            "limits": {"j1_limit_dbm": T.J1_LIMIT_DBM, "tool_cap_j1_dbm": TOOL_CAP_J1_DBM, "peak_allow_db": PEAK_ALLOW_DB, "j2_target_dbm": LO.J2_TARGET_DBM, "clip_fs": LO.CLIP_FS,
                       "temp_stop_mc": T.TEMP_STOP_MC, "ref_j1_dbm_at_minus12_dbfs": REF_J1_DBM, "lime_gain_db_per_unit": 1.0},
            "time_estimate_min": round(total / 60, 1)}
    if write:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / ("weak_plan%s.json" % sfx(a.label))).write_text(json.dumps(plan, indent=1) + "\n")
    for m in a.modes:
        r = modes[m]
        print("  %-6s levels %s dBFS  SNR %s dB  J1 peak %.1f dBm  cycle %.2f s  %d windows per state (%.1f sent/level/window)  %.0f min" % (
            m, r["levels_dbfs"], r["expected_snr_db"], r["pred_j1_peak_dbm"], r["cycle_s"], r["windows_per_state"], r["sent_per_level_per_window"], r["time_min"]))
    print("states %s; time estimate %.0f min" % (",".join(a.states), plan["time_estimate_min"]))
    return plan


def cabling_text(a):
    return ("Lime TX (minimum gain unless --lime-gain) -> %g dB pads -> J1; J2 -> %s; HAT RX (1, 15), "
            "RX LO = TX LO = 430.000 MHz, Lime LO 430.000 MHz never moved" % (a.pads_db, a.j2))


# ---- run ---------------------------------------------------------------------------------------------------------------------------------------------
def open_lime_default(lime_gain):
    """(radio, fs, min_gain): the Lime at its minimum gain first (LimeTx), then the optional gain."""
    radio, fs = G3.open_lime(430.0e6)
    min_gain = float(radio.dev.getGainRange(radio.TX, radio.ch).minimum())
    if lime_gain is not None and lime_gain > min_gain:
        radio.set_gain(lime_gain)
    return radio, fs, min_gain


def start_stream(radio, x):
    from bench.rs_measure import Streaming
    s = Streaming(radio, cyc_blocks(x))
    s.__enter__()
    return s


def run_state_windows(a, run, res, mode, state, rnd, nwin, c0, dest_root):
    """One state in one round: nwin captures of FILE_S seconds, in chunks (floor: rxfloor --save; idle: play --starts); returns the list of capture paths."""
    st = LO.STATES[state]
    rx = LO.RX_WEAK
    paths = []
    k = 0
    while k < nwin:
        n = min(CHUNK, nwin - k)
        dest = dest_root / mode / ("%s_r%d_c%d" % (state, rnd, k // CHUNK))
        if dest.exists():
            for p in dest.glob("*"):
                p.unlink()
        run.clear()
        t0 = time.time()
        entry = {"mode": mode, "state": state, "round": rnd, "dir": str(dest.relative_to(dest_root)), "n": n, "t0": datetime.now(timezone.utc).isoformat()}
        res["runs"].append(entry)
        if st["kind"] == "floor":
            lines = []
            for i in range(n):
                args = ["--seconds", "%g" % FILE_S, "--rx-lna", str(rx[0]), "--rx-pga", str(rx[1]), "--save", "cap_%03d" % i] + (["--supply"] if st.get("supply") else [])
                rc, out = run.rxfloor(args, timeout=int(FILE_S + 120))
                if rc != 0 and "FAIL  capture: rc 3" in out:      # i2s_rec stopped on a capture overrun (TX off): repeat this capture once, counted
                    entry["capture_overrun_retries"] = entry.get("capture_overrun_retries", 0) + 1
                    print("  capture overrun (i2s_rec rc 3), capture %d repeated" % i, flush=True)
                    rc, out = run.rxfloor(args, timeout=int(FILE_S + 120))
                lines += out.splitlines()
                if rc != 0:
                    print("\n".join(l for l in out.splitlines() if l.startswith(("FAIL", "SUMMARY", "#", "Trace", "  File", "Error")) or "Error" in l), flush=True)
                    raise StopRun("%s: rxfloor rc %s: %s" % (state, rc, out[-600:]))
            entry["placement"] = next((l.strip() for l in lines if l.startswith("Placement:")), None)
        else:
            p = LO.pred_j2(st, c0)
            if p > LO.J2_TARGET_DBM or p - a.pads_db > T.J1_LIMIT_DBM:
                raise StopRun("%s: predicted J2 %.1f dBm above the target" % (state, p))
            fp = LO.idle_file(st, c0)
            rel = str(fp.relative_to(REPO))
            run.sync_file(rel)
            args = ["play", "--file", rel, "--dac-gain", str(st["gain"][0]), "--mixer-gain", str(st["gain"][1]), "--mode-bits", st["mode"], "--rx-lna", str(rx[0]),
                    "--rx-pga", str(rx[1]), "--pred-dbm", "%.2f" % p, "--starts", str(n), "--batch", str(H90.max_batch(FILE_S))]
            rc, lines = run.play(args, n * (FILE_S + 3) + 300)
            entry.update(args=args, pred_j2_dbm=round(p, 2), placement=next((l.strip() for l in lines if l.startswith("Placement:")), None),
                         items=[l.strip() for l in lines if l.startswith(("PASS", "FAIL", "SUMMARY", "#play_done", "#temp"))][-12:])
            if rc != 0:
                raise StopRun("%s: board play exit %s: %s" % (state, rc, " | ".join(entry["items"][-5:])))
        caps = run.fetch(dest)
        entry["captures"], entry["board_s"] = len(caps), round(time.time() - t0, 1)
        if len(caps) < n:
            raise StopRun("%s: %d captures fetched, %d expected" % (state, len(caps), n))
        for cp in caps[:n]:
            hdr, w = I2SF.read_file(str(cp))
            x = I2SF.to_complex(w, hdr)
            pk = float(np.max(np.abs(np.r_[x.real, x.imag])))
            if pk >= LO.CLIP_FS:
                raise StopRun("%s: capture %s clipped (peak %.3f FS)" % (state, cp.name, pk))
            paths.append(str(cp))
        entry["peak_fs_max"] = max(entry.get("peak_fs_max", 0.0), pk)
        print("  %-6s %-3s round %d: %d captures, %.0f s" % (mode, state, rnd, n, entry["board_s"]), flush=True)
        k += n
    return paths


def do_run(a, runner=None, lime=None, mans=None):
    if not a.cabling_confirmed:
        raise SystemExit("--cabling-confirmed: the owner has confirmed the cabling (%s)" % cabling_text(a))
    plan = do_plan(a, mans=None if mans is None else {m: v[1] for m, v in mans.items()}, write=mans is None)
    c0 = H.stored_c0(H.BOARD_ID)
    for s in a.states:
        st = LO.STATES[s]
        if st["kind"] == "idle" and not LO.idle_file(st, c0).exists():
            raise SystemExit("run `python3 -m bench.hat_0091_lo build` first (%s)" % LO.idle_file(st, c0).name)
    streams = {}
    for m in a.modes:
        if mans is not None:
            streams[m] = mans[m]
        else:
            if not stream_path(m, a.label).exists() or not manifest_path(m, a.label).exists():
                raise SystemExit("run `build` first")
            streams[m] = (np.load(stream_path(m, a.label)), json.loads(manifest_path(m, a.label).read_text()))
    res = {"task": "0091 L.2", "label": a.label, "cabling": plan["cabling"], "start": datetime.now(timezone.utc).isoformat(), "plan": plan, "runs": [], "setups": [],
           "lime_gain": a.lime_gain, "pads_db": a.pads_db}
    run = runner or LO.BoardRunner(a)
    radio, stream, stop = None, None, None
    try:
        radio, fs, min_gain = (lime or (lambda g: open_lime_default(g)))(a.lime_gain)
        res["lime_min_gain"] = min_gain
        if abs(fs - CORE_RATE) > 1:
            raise StopRun("the Lime runs at %s S/s, the streams are built for %d" % (fs, CORE_RATE))
        gain = a.lime_gain if a.lime_gain is not None else min_gain
        check_j1(a.centre, a.levels_db, a.modes, gain, min_gain, a.pads_db)         # again with the real minimum gain of the device
        delta = run.setup_offset(res, LO.RX_WEAK, 0)
        if delta is None:
            raise StopRun("setup gave no carrier words")
        for mode in a.modes:
            x, man = streams[mode]
            w, _ = windows_needed(man, a.bursts)
            per_round = math.ceil(w / a.rounds)
            stream = start_stream(radio, x)
            for rnd in range(a.rounds):
                nwin = min(per_round, w - rnd * per_round)
                if nwin <= 0:
                    break
                for state in a.states:
                    run_state_windows(a, run, res, mode, state, rnd, nwin, c0, caps_dir(a.label))
            stream.__exit__(None, None, None)
            stream = None
    except B_STOP as e:
        stop = str(e)
        print("STOP:", stop, flush=True)
    except BaseException as e:
        stop = "interrupted: %r" % e
        raise
    finally:
        if stream is not None:
            try:
                stream.__exit__(None, None, None)
            except Exception as e:  # noqa: BLE001
                res["lime_stream_error"] = repr(e)
        if radio is not None:
            try:
                radio.mute()
            finally:
                radio.close()
        ok_end = run.end(res)
        res["stop"], res["end_ok"], res["stop_time"] = stop, ok_end, datetime.now(timezone.utc).isoformat()
        res.pop("_synced", None)
        try:
            OUT.mkdir(parents=True, exist_ok=True)
            run_path(a.label).write_text(json.dumps(res, indent=1, default=str) + "\n")
            print("->", run_path(a.label))
        except OSError as e:
            print("could not write the run file:", e)
    a.last_result = res
    return 0 if stop is None and ok_end else 1


B_STOP = LO.B.StopRun


# ---- alignment, counting, power (pure) ---------------------------------------------------------------------------------------------------------
def coarse_phase(events, man, fs=CORE_RATE, bias_s=0.0):
    """Phase (s, in [0, cycle)) of the stream at capture time 0 from header events [{seq, start (core-rate index)}]: stream position of the burst minus the
    event time, circular; the densest 10 ms cluster. Returns (phase, n_events_in_cluster) or (None, 0)."""
    Tc = man["cycle_s"]
    by_seq = {b["seq"]: b for b in man["bursts"]}
    cand = []
    for e in events:
        b = by_seq.get(e["seq"])
        if b is not None:
            cand.append((b["start"] / man["fs"] - e["start"] / fs - bias_s) % Tc)
    if not cand:
        return None, 0
    cand = np.array(cand)
    best, bn = None, 0
    for c in cand:
        d = (cand - c + Tc / 2) % Tc - Tc / 2
        n = int(np.sum(np.abs(d) < 0.010))
        if n > bn:
            best, bn = c, n
    d = (cand - best + Tc / 2) % Tc - Tc / 2
    sel = np.abs(d) < 0.010
    return float((best + np.mean(d[sel])) % Tc), int(sel.sum())


def burst_windows(man, phase, t_cap, guard=GUARD_S):
    """[(idx, level, seq, t0, t1)] of every burst lying wholly inside [guard, t_cap - guard] of the capture (capture time = stream time - phase + m cycle)."""
    Tc, fs = man["cycle_s"], man["fs"]
    out = []
    for b in man["bursts"]:
        a, e = b["start"] / fs, b["end"] / fs
        m = int(math.floor((phase - a) / Tc))
        while True:
            t0, t1 = a - phase + m * Tc, e - phase + m * Tc
            if t0 > t_cap:
                break
            if t0 >= guard and t1 <= t_cap - guard:
                out.append((b["idx"], b["level"], b["seq"], t0, t1))
            m += 1
    out.sort(key=lambda w: w[3])
    return out


def _cum(x):
    return np.concatenate([[0.0], np.cumsum(np.abs(x) ** 2)])


def contrast(cum, man, phase, rate, t_cap):
    """Mean power inside the burst windows minus the mean power in the gaps for a phase (s)."""
    wins = burst_windows(man, phase, t_cap, guard=0.0)
    if len(wins) < 2:
        return -np.inf
    n = len(cum) - 1
    a = np.clip((np.array([w[3] for w in wins]) * rate).astype(int), 0, n)
    b = np.clip((np.array([w[4] for w in wins]) * rate).astype(int), 0, n)
    on = (cum[b] - cum[a]).sum() / max(1, (b - a).sum())
    tot = cum[n]
    off = (tot - (cum[b] - cum[a]).sum()) / max(1, n - (b - a).sum())
    return float(on - off)


def refine_phase(x, man, phase, rate=RATE, span_s=0.015, step_s=0.0002):
    cum = _cum(x - np.mean(x))
    t_cap = len(x) / rate
    ph = phase + np.arange(-span_s, span_s + step_s / 2, step_s)
    sc = np.array([contrast(cum, man, p % man["cycle_s"], rate, t_cap) for p in ph])
    return float(ph[int(np.argmax(sc))] % man["cycle_s"])


def level_power(x, man, wins, rate=RATE, gap_guard_s=0.002):
    """Per level the burst power (mean over the windows) and the gap power around them (dBFS-linear): {level: [sum_power, n_bursts]}, gap [sum, n_samples]."""
    x = x - np.mean(x)
    cum = _cum(x)
    n = len(x)
    per = {}
    gsum, gn = 0.0, 0
    for i, (idx, lev, seq, t0, t1) in enumerate(wins):
        a, b = int(t0 * rate), int(t1 * rate)
        if b > a:
            p = per.setdefault(lev, [0.0, 0])
            p[0] += (cum[b] - cum[a]) / (b - a)
            p[1] += 1
        if i + 1 < len(wins):
            ga, gb = int((t1 + gap_guard_s) * rate), int((wins[i + 1][3] - gap_guard_s) * rate)
            if gb > ga and gb <= n:
                gsum += cum[gb] - cum[ga]
                gn += gb - ga
    return {lv: v for lv, v in per.items()}, [gsum, gn]


def count_capture(wins, n_levels, got, tol_s=0.2):
    """Sent and decoded per level from the burst windows and the decoded bursts got = [(seq, t_s)] (capture time of the burst start). The seq repeats with the
    cycle, so a window counts as decoded only with a decode of its seq within tol_s of its start."""
    by = {}
    for seq, t in got:
        by.setdefault(seq, []).append(t)
    sent = [0] * n_levels
    ok = [0] * n_levels
    for idx, lev, seq, t0, t1 in wins:
        sent[lev] += 1
        ok[lev] += 1 if any(abs(t - t0) <= tol_s for t in by.get(seq, ())) else 0
    return sent, ok


def expected_sent(man, t_cap, guard=GUARD_S):
    per = man["reps"] * (t_cap - 2 * guard) / man["cycle_s"]
    return [int(round(per))] * man["n_levels"]


# ---- statistics (pure) -------------------------------------------------------------------------------------------------------------------------
def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - h) / d), min(1.0, (c + h) / d))


def isotonic_decreasing(p, w):
    """Pool-adjacent-violators for a non-increasing sequence p (weights w)."""
    blocks = []
    for pi, wi in zip(p, w):
        blocks.append([pi * wi, wi, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] < blocks[-1][0] / blocks[-1][1]:
            s, wt, c = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += wt
            blocks[-1][2] += c
    out = []
    for s, wt, c in blocks:
        out += [s / wt] * c
    return np.array(out)


def threshold_point(levels, fail, sent, target=PER_TARGET):
    """(threshold, status): the level where the monotone PER curve crosses `target` going up in level. status: 'ok', 'below_range' (PER at or below the target at the
    lowest level: the threshold is at most the lowest level), 'above_range' (never reaches the target: at least the highest), 'nodata'."""
    levels = np.asarray(levels, float)
    sent = np.asarray(sent, float)
    fail = np.asarray(fail, float)
    keep = sent > 0
    if keep.sum() < 2:
        return None, "nodata"
    levels, sent, fail = levels[keep], sent[keep], fail[keep]
    o = np.argsort(levels)
    levels, sent, fail = levels[o], sent[o], fail[o]
    p = isotonic_decreasing(fail / sent, sent)
    if p[0] <= target:
        return float(levels[0]), "below_range"
    if p[-1] > target:
        return float(levels[-1]), "above_range"
    i = int(np.argmax(p <= target))
    p0, p1 = p[i - 1], p[i]
    return float(levels[i - 1] + (levels[i] - levels[i - 1]) * (p0 - target) / (p0 - p1)), "ok"


def threshold(levels, fail, sent, target=PER_TARGET, nboot=NBOOT, seed=1):
    """{threshold, status, sd}: the interpolated threshold and the standard deviation of a parametric bootstrap over the binomial counts (ok draws only)."""
    t, status = threshold_point(levels, fail, sent, target)
    if t is None:
        return {"threshold": None, "status": status, "sd": None, "n_boot_ok": 0}
    rng = np.random.default_rng(seed)
    sent = np.asarray(sent, int)
    p = np.asarray(fail, float) / np.maximum(sent, 1)
    draws = []
    for _ in range(nboot):
        f = rng.binomial(sent, np.clip(p, 0.0, 1.0))
        tb, sb = threshold_point(levels, f, sent, target)
        if sb == "ok":
            draws.append(tb)
    return {"threshold": t, "status": status, "sd": float(np.std(draws, ddof=1)) if len(draws) > 2 else None, "n_boot_ok": len(draws)}


def delta_threshold(a, b):
    """b - a (dB) with the quadrature sum of both sds; a bound note when either threshold is not an 'ok' crossing."""
    if a["threshold"] is None or b["threshold"] is None:
        return {"delta_db": None, "sd_db": None, "note": "no data"}
    note = None if a["status"] == b["status"] == "ok" else "bound: A %s, other %s" % (a["status"], b["status"])
    sd = None if a["sd"] is None or b["sd"] is None else float(math.hypot(a["sd"], b["sd"]))
    return {"delta_db": float(b["threshold"] - a["threshold"]), "sd_db": sd, "note": note}


# ---- decode (PC) --------------------------------------------------------------------------------------------------------------------------------
def cpp_events(xs, srv):
    ev = srv.rx_feed(np.concatenate([xs, np.zeros(16384, complex)]).astype(np.complex64))
    return ev


def cpp_result(ev, n_levels, mode_id, ubytes):
    """(header events [{seq, start}], decoded [(seq, start time s)], status counts) of the C++ events for one mode's stream."""
    from sounder import frame_v1 as F
    hdr, got, stat = [], [], {}
    for e in ev:
        stat[e.status] = stat.get(e.status, 0) + 1
        d = seq_decode(e.seq, n_levels) if e.header_ok else None
        if d is None or d[0] != mode_id or e.source != "OE3TEC" or e.dest != 0x1234:
            continue
        hdr.append({"seq": e.seq, "start": e.start})
        if e.status == "PAYLOAD_DECODED" and all(e.cw_ok) and e.user == F.test_payload(e.seq, ubytes):
            got.append((e.seq, e.start / CORE_RATE))
    return hdr, got, stat


def py_result(xs, n_levels, mode_id, ubytes):
    from scipy.signal import resample_poly
    from analysis import rx_v1
    from sounder import frame_v1 as F
    got = []
    for rec in rx_v1.receive(resample_poly(xs, 566, 375)):
        h = rec.get("header")
        seq = getattr(h, "seq", None) if h is not None else None
        d = seq_decode(seq, n_levels) if seq is not None else None
        if d is not None and d[0] == mode_id and rec.get("pay_ok") and bytes(rec.get("payload") or b"") == F.test_payload(seq, ubytes):
            got.append((seq, float(rec["t_s"])))
    return got


def analyse_capture(x, man, hdr_events, got_cpp, got_py=None, rate=RATE):
    """Alignment, counts per level (both receivers), levels at the RX. x: the capture (complex)."""
    t_cap = len(x) / rate
    phase, n_ev = coarse_phase(hdr_events, man)
    method = "header" if phase is not None else "unaligned"
    if phase is not None:
        phase = refine_phase(x, man, phase, rate)
    nl = man["n_levels"]
    row = {"t_cap": t_cap, "phase": phase, "align": method, "n_header_events": len(hdr_events)}
    if phase is None:
        row["sent"] = expected_sent(man, t_cap)
        row["cpp_ok"] = [0] * nl
        row["py_ok"] = None if got_py is None else [0] * nl
        row["level_power"], row["gap_power"] = {}, [0.0, 0]
        return row
    wins = burst_windows(man, phase, t_cap)
    row["sent"], row["cpp_ok"] = count_capture(wins, nl, got_cpp)
    row["py_ok"] = None if got_py is None else count_capture(wins, nl, got_py)[1]
    lp, gp = level_power(x, man, wins, rate)
    row["level_power"], row["gap_power"] = {str(k): v for k, v in lp.items()}, gp
    return row


def _decode_job(job):
    path, mode, state, run_dir, want_py, scan_ms, man_path, root, label = job[:9]
    how = job[9] if len(job) > 9 else "none"
    block = job[10] if len(job) > 10 else 4096
    rx_dc_env(how)
    from sim.iqloop import layer as S
    man = json.loads(Path(man_path).read_text())
    hdr, w = I2SF.read_file(path)
    x = dc_block(I2SF.to_complex(w, hdr), how)
    nl, mid, ub = man["n_levels"], man["mode_id"], man["user_bytes"]
    with S.LayerServer(None, RATE, block, scan_ms) as srv:
        ev = cpp_events(x, srv)
    hdr_ev, got_c, stat = cpp_result(ev, nl, mid, ub)
    got_p = py_result(x, nl, mid, ub) if want_py else None
    row = analyse_capture(x, man, hdr_ev, got_c, got_p)
    row.update(capture=str(Path(path).relative_to(root)), label=label, mode=mode, state=state, run_dir=run_dir, cpp_status=stat,
               peak_fs=float(np.max(np.abs(np.r_[x.real, x.imag]))))
    return row


def decode_jobs(run, want_py, scan_ms, label=""):
    jobs = []
    for e in run["runs"]:
        d = caps_dir(label) / e["dir"]
        for p in sorted(d.glob("cap_*.i2sf"))[:e["n"]]:
            jobs.append((str(p), e["mode"], e["state"], e["dir"], want_py, scan_ms, str(manifest_path(e["mode"], label)), str(caps_dir(label)), label, DC_BLOCK, BLOCK))
    return jobs


def do_decode(a):
    from modem import parallel
    run = json.loads(run_path(a.label).read_text())
    jobs = decode_jobs(run, not a.no_python, a.scan_ms, a.label)
    print("decoding %d captures" % len(jobs), flush=True)
    rows = parallel.pmap(_decode_job, jobs, jobs=a.jobs)
    CAPS.mkdir(parents=True, exist_ok=True)
    decode_path(a.label).write_text(json.dumps({"task": "0091 L.2 decode", "label": a.label, "scan_ms": a.scan_ms, "block": BLOCK, "dc_block": DC_BLOCK, "rows": rows}) + "\n")
    print("->", decode_path(a.label))
    return 0


# ---- summary -----------------------------------------------------------------------------------------------------------------------------------
def aggregate(rows, mans):
    """{(state, mode): {sent, cpp_ok, py_ok (per level), n_captures, n_unaligned, level_power}}."""
    agg = {}
    for r in rows:
        man = mans[r["mode"]]
        nl = man["n_levels"]
        g = agg.setdefault((r["state"], r["mode"]), {"sent": [0] * nl, "cpp_ok": [0] * nl, "py_ok": [0] * nl, "has_py": True, "n_captures": 0, "n_unaligned": 0,
                                                       "pow": {}, "gap": [0.0, 0]})
        g["n_captures"] += 1
        g["n_unaligned"] += r["align"] == "unaligned"
        for i in range(nl):
            g["sent"][i] += r["sent"][i]
            g["cpp_ok"][i] += r["cpp_ok"][i]
            if r.get("py_ok") is None:
                g["has_py"] = False
            else:
                g["py_ok"][i] += r["py_ok"][i]
        for lv, (s, n) in r["level_power"].items():
            p = g["pow"].setdefault(int(lv), [0.0, 0])
            p[0] += s
            p[1] += n
        g["gap"][0] += r["gap_power"][0]
        g["gap"][1] += r["gap_power"][1]
    return agg


def rx_level_dbfs(g, level):
    """Noise-subtracted burst power at the RX of a level (dBFS) or None."""
    p = g["pow"].get(level)
    if not p or p[1] == 0 or g["gap"][1] == 0:
        return None
    d = p[0] / p[1] - g["gap"][0] / g["gap"][1]
    return None if d <= 0 else 10 * math.log10(d)


def gain_above_min(run):
    """The Lime gain above its minimum of a run (dB: 1 dB per unit): the absolute level axis is stream dBFS + this."""
    if run is None:
        return 0.0
    mg = run.get("lime_min_gain", LIME_MIN_GAIN_ASSUMED)
    g = run.get("lime_gain")
    return max(0.0, (g if g is not None else mg) - mg)


def j1_offset(run):
    """dBm at J1 = absolute level (stream dBFS at the minimum Lime gain) + this."""
    return REF_J1_DBM - REF_RMS_DBFS + (REF_PADS_DB - (run or {}).get("pads_db", REF_PADS_DB))


def pool(rows, mans, runs):
    """Pool the decoded rows of several runs (labels) on the absolute level axis (stream dBFS + Lime gain above the minimum, rounded to 0.01 dB):
    {(state, mode): {"levels": {abs: {sent, cpp_ok, py_ok}}, "has_py", "n_captures", "n_unaligned", "labels"}} and the RX levels of state A
    {mode: {abs: [dBFS, ...]}}. mans: {label: {mode: manifest}}, runs: {label: run json or None}."""
    pooled, rxa = {}, {}
    for label in sorted({r.get("label", "") for r in rows}):
        rl = [r for r in rows if r.get("label", "") == label]
        off = gain_above_min(runs.get(label))
        agg = aggregate(rl, mans[label])
        for (state, mode), g in agg.items():
            lv = mans[label][mode]["levels_dbfs"]
            pg = pooled.setdefault((state, mode), {"levels": {}, "has_py": True, "n_captures": 0, "n_unaligned": 0, "labels": []})
            pg["n_captures"] += g["n_captures"]
            pg["n_unaligned"] += g["n_unaligned"]
            pg["has_py"] = pg["has_py"] and g["has_py"]
            pg["labels"].append(label)
            for i, l in enumerate(lv):
                ab = round(l + off, 2)
                c = pg["levels"].setdefault(ab, {"sent": 0, "cpp_ok": 0, "py_ok": 0})
                c["sent"] += g["sent"][i]
                c["cpp_ok"] += g["cpp_ok"][i]
                c["py_ok"] += g["py_ok"][i]
                if state == "A":
                    rx = rx_level_dbfs(g, i)
                    if rx is not None:
                        rxa.setdefault(mode, {}).setdefault(ab, []).append(rx)
    return pooled, rxa


def rx_axis(rxa_mode, ab):
    """(dBFS at the RX, estimated?) for an absolute level: the state A measurement there, else the level plus the median offset of A's measurements."""
    if rxa_mode:
        if ab in rxa_mode:
            return float(np.mean(rxa_mode[ab])), False
        off = float(np.median([np.mean(v) - k for k, v in rxa_mode.items()]))
        return ab + off, True
    return None, True


def summarise(rows, mans, runs=None):
    """rows carry "label"; mans {label: {mode: manifest}}; runs {label: run json or None}."""
    runs = runs or {}
    pooled, rxa = pool(rows, mans, runs)
    j1off = {l: j1_offset(runs.get(l)) for l in mans}
    j1o = next(iter(j1off.values()), j1_offset(None))
    out = {"axis": "absolute level: Lime stream dBFS (RMS while on) + Lime gain above the minimum; j1_dbm = axis + %.2f" % j1o, "j1_offset_db": j1o, "modes": {}}
    for mode in sorted({m for (_, m) in pooled}):
        mo = {"states": {}, "thresholds": {}, "delta": {}}
        for (state, m), g in pooled.items():
            if m != mode:
                continue
            axis = sorted(g["levels"])
            st = {"n_captures": g["n_captures"], "n_unaligned": g["n_unaligned"], "labels": g["labels"], "levels": []}
            for ab in axis:
                c = g["levels"][ab]
                rx, est = rx_axis(rxa.get(mode), ab)
                row = {"level_abs_dbfs": ab, "j1_dbm": ab + j1o, "sent": c["sent"], "cpp_ok": c["cpp_ok"], "cpp_per": None, "cpp_ci": None, "rx_dbfs": rx, "rx_estimated": est}
                if c["sent"]:
                    row["cpp_per"] = 1 - c["cpp_ok"] / c["sent"]
                    row["cpp_ci"] = list(wilson(c["sent"] - c["cpp_ok"], c["sent"]))
                    if g["has_py"]:
                        row["py_ok"], row["py_per"] = c["py_ok"], 1 - c["py_ok"] / c["sent"]
                        row["py_ci"] = list(wilson(c["sent"] - c["py_ok"], c["sent"]))
                st["levels"].append(row)
            mo["states"][state] = st
            for rx in ("cpp", "py") if g["has_py"] else ("cpp",):
                key = "cpp_ok" if rx == "cpp" else "py_ok"
                mo["thresholds"].setdefault(rx, {})[state] = threshold(axis, [g["levels"][ab]["sent"] - g["levels"][ab][key] for ab in axis], [g["levels"][ab]["sent"] for ab in axis])
        for rx, th in mo["thresholds"].items():
            if "A" in th:
                for s_ in th:
                    if s_ != "A":
                        mo["delta"].setdefault(rx, {})[s_] = delta_threshold(th["A"], th[s_])
        out["modes"][mode] = mo
    return out


def markdown(summ, run=None):
    L = ["# Weak-signal PER with the chip TX state (task 0091 L.2)", "", "Level axis: " + summ["axis"], ""]
    L += ["## Threshold change (absolute level where PER crosses 10 %, dB; a positive change = the receiver needs more signal)", "",
          "| mode | receiver | state | threshold (abs dBFS) | at J1 (dBm) | sd | status | change vs A (dB) | sd | note |", "|---|---|---|---|---|---|---|---|---|---|"]
    for mode, mo in summ["modes"].items():
        for rx, th in mo["thresholds"].items():
            for s, t in th.items():
                d = mo["delta"].get(rx, {}).get(s)
                L.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                    mode, rx, s, "-" if t["threshold"] is None else "%.2f" % t["threshold"], "-" if t["threshold"] is None else "%.1f" % (t["threshold"] + summ["j1_offset_db"]),
                    "-" if t["sd"] is None else "%.2f" % t["sd"], t["status"], "-" if not d or d["delta_db"] is None else "%+.2f" % d["delta_db"],
                    "-" if not d or d["sd_db"] is None else "%.2f" % d["sd_db"], (d or {}).get("note") or ""))
    for mode, mo in summ["modes"].items():
        axis = sorted({r["level_abs_dbfs"] for st in mo["states"].values() for r in st["levels"]})
        L += ["", "## %s: PER per absolute level" % mode, "", "| level (abs dBFS) | J1 (dBm) | RX (dBFS, A; * = estimated) | " + " | ".join("%s sent / PER cpp [Wilson]" % s for s in mo["states"]) + " |",
              "|---|---|---|" + "---|" * len(mo["states"])]
        for ab in axis:
            cells, rx = [], None
            for s, st in mo["states"].items():
                r = next((q for q in st["levels"] if q["level_abs_dbfs"] == ab), None)
                if r is not None and rx is None:
                    rx = r
                cells.append("-" if r is None else "%d / %s" % (r["sent"], "-" if r["cpp_per"] is None else "%.3f [%.3f, %.3f]" % (r["cpp_per"], *r["cpp_ci"])))
            L.append("| %.2f | %.1f | %s | %s |" % (ab, ab + summ["j1_offset_db"], "-" if rx is None or rx["rx_dbfs"] is None else "%.1f%s" % (rx["rx_dbfs"], "*" if rx["rx_estimated"] else ""),
                                                  " | ".join(cells)))
        L.append("")
        L.append("captures: " + ", ".join("%s %d (%d unaligned; runs %s)" % (s, st["n_captures"], st["n_unaligned"], "+".join(l or "-" for l in st["labels"])) for s, st in mo["states"].items()))
    return "\n".join(L) + "\n"


def do_summary(a):
    rows, mans, runs = [], {}, {}
    for label in a.labels:
        dec = json.loads(decode_path(label).read_text())
        rows += [dict(r, label=label) for r in dec["rows"]]
        mans[label] = {m: json.loads(manifest_path(m, label).read_text()) for m in MODES if manifest_path(m, label).exists() and any(r["mode"] == m for r in dec["rows"])}
        runs[label] = json.loads(run_path(label).read_text()) if run_path(label).exists() else None
    summ = summarise(rows, mans, runs)
    OUT.mkdir(parents=True, exist_ok=True)
    name = "weak_summary" + ("_" + "+".join(a.labels) if a.labels != [""] else "") + ("" if DC_BLOCK == "none" else "_dc" + DC_BLOCK) + ("" if BLOCK == 4096 else "_b%d" % BLOCK)
    (OUT / (name + ".json")).write_text(json.dumps(summ, indent=1) + "\n")
    md = markdown(summ)
    (OUT / (name + ".md")).write_text(md)
    print(md)
    return 0


# ---- cli ---------------------------------------------------------------------------------------------------------------------------------------
def parse_centre(text):
    c = dict(CENTRE_DBFS)
    if text is None:
        return c
    if "=" not in text:
        return {m: float(text) for m in MODES}
    for part in text.split(","):
        k, v = part.split("=")
        if k not in MODES:
            raise SystemExit("--centre-dbfs: unknown mode %s" % k)
        c[k] = float(v)
    return c


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_0091_weak", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan", "build", "run", "decode", "summary"))
    ap.add_argument("--label", default="", help="run / decode / summary: a name so several runs co-exist (weak_run_<label>.json, caps/weak/<label>/, weak_decode_<label>.json)")
    ap.add_argument("--labels", default=None, help="summary: pool these labels (L1,L2,...) into one table on the absolute level axis")
    ap.add_argument("--modes", type=lambda s: s.split(","), default=list(MODES))
    ap.add_argument("--states", type=lambda s: s.split(","), default=["A", "B", "C"])
    ap.add_argument("--levels-db", type=lambda s: [float(v) for v in s.split(",")], default=list(LEVELS_DB), help="relative levels (dB) around the centre")
    ap.add_argument("--centre-dbfs", default=None, help="RMS level of the stream in dBFS: one number or qpsk=-34,qam64=-14,ack=-34")
    ap.add_argument("--bursts", type=int, default=200, help="at least this many sent bursts per level and state")
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--reps", type=int, default=4, help="bursts per level in one stream cycle")
    ap.add_argument("--pads-db", type=float, default=LO.PADS_DB)
    ap.add_argument("--lime-gain", type=float, default=None)
    ap.add_argument("--scan-ms", type=float, default=10.0)
    ap.add_argument("--dc-block", default="none", choices=("none", "mean", "ma10", "rx"),
                    help="decode / summary: DC removal before the receivers (rx: the receivers' own, task 0092 A)")
    ap.add_argument("--block", type=int, default=4096, help="decode / summary: the C++ block (1024: the product default since task 0092)")
    ap.add_argument("--cabling-confirmed", action="store_true")
    ap.add_argument("--j2", default="50 ohm termination directly (owner, 2026-12-11: no pad)",
                    help="task 0092 H.1: what terminates J2 (recorded in the cabling text), e.g. '20 dB / 1 W pads -> FSU (50 ohm input)'")
    ap.add_argument("--jobs", type=int, default=None)
    ap.add_argument("--no-python", action="store_true")
    ap.add_argument("--starts", type=int, default=LO.STARTS)       # used by hat_0091_lo.BoardRunner only
    ap.add_argument("--freq-mhz", type=float, default=430.0)
    ap.add_argument("--board-id", default=H.BOARD_ID)
    return ap


def parse(argv=None):
    a = build_parser().parse_args(argv)
    global DC_BLOCK, BLOCK
    DC_BLOCK = a.dc_block
    BLOCK = a.block
    a.centre = parse_centre(a.centre_dbfs)
    if a.label and not all(c.isalnum() or c in "-_" for c in a.label):
        raise SystemExit("--label: letters, digits, - and _ only")
    a.labels = [l for l in a.labels.split(",")] if a.labels else [a.label]
    for m in a.modes:
        if m not in MODES:
            raise SystemExit("unknown mode %s" % m)
    if not a.levels_db or a.rounds < 1 or a.reps < 1 or a.bursts < 1:
        raise SystemExit("levels / rounds / reps / bursts")
    return a


def main(argv=None, runner=None, lime=None):
    a = parse(argv)
    if a.step == "plan":
        do_plan(a)
        return 0
    if a.step == "build":
        return do_build(a)
    if a.step == "decode":
        return do_decode(a)
    if a.step == "summary":
        return do_summary(a)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("SIGTERM")))
    return do_run(a, runner, lime)


if __name__ == "__main__":
    sys.exit(main())
