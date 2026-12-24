# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 L: does the chip's TX leak into its own RX? The RX stream of the HAT in the TX states of the product (off, supply only, enabled-idle
uncorrected / corrected at several gains, the driver off, a 64-QAM stream playing): the DC line, the noise floor in the channel, the flatness.

    python3 -m bench.hat_0091_lo plan [--session loop]           limits, states, RX gains, time (no board; writes lo_plan_<session>.json)
    python3 -m bench.hat_0091_lo build                           the idle stream files (zeros, constant c(g)) (no board)
    python3 -m bench.hat_0091_lo run --cabling-confirmed [--session loop] [--states A,B,...] [--starts 6]   the board (captures fetched to the PC)
    python3 -m bench.hat_0091_lo analyse [--session loop]        per state: DC line, floor, flatness, the noise rise against state A (PC only)

Sessions (the owner does all cabling): `loop` = J2 -> 40 dB -> J1 as left by task 0090 (cable path + board path together); `board` = J2 -> 40 dB
pads -> 50 ohm and J1 -> 40 dB pads -> the Lime (muted) or 50 ohm (the board path alone: J1 sees 50 ohm through the pads either way).
States (TX LO on 430.000 MHz; the RX LO on the same frequency (offset 0: the product, the TX line falls on the RX's own DC) or 20 kHz below
(offset 20000: the TX line at +20 kHz, separated from the RX's own DC)):
    A     chip TX bits 0, GPIO22 low (VBAT3 off)                               rxfloor --save
    A2    chip TX bits 0, GPIO22 high (VBAT3 on: the PA-control "supply only")  rxfloor --supply --save
    B     (3, 4), MODE 0x0F, stream zeros (enabled-idle, uncorrected)           play --starts
    C     (3, 4), MODE 0x0F, stream the constant c(3, 4) (enabled-idle, corrected: the product's idle)
    Bt/Ct as B / C with MODE 0x07 (tx_enable, driver off): a remedy candidate
    D0/D2/D7  (3, 0) / (3, 2) / (3, 7) corrected (3, 7: the highest mixer code whose corrected LO prediction stays <= +9.5 dBm at J2)
    D7u   (3, 7) uncorrected
    E     (3, 4) + c, the 64-QAM 5/6 ladder file of task 0090 H1 (bench/hat_0090_files/corr_m10.i2sf: bursts and gaps), RX (1, 5) as H1
Every idle state is read at the RX gain (1, 15) (the weak-signal gain: the highest) unless the model line puts the RX peak above RX_IDLE_TARGET_DBFS;
then the highest RX gain that keeps it below. 60 s per state (6 starts / captures of 10 s).
Limits (written into the plan before the first start): J1 at most -30 dBm = J2 at most +10 dBm with the 40 dB pads (the play step refuses with the
PC's prediction T.predict_j2_pep_dbm: the LO leakage and the offset in phase, the stream envelope like a tone; target +9.5 dBm); a capture at
0.98 FS stops the run; the Pi stops at 75 degC; every way out runs the board `end` (TX bits off, GPIO22 / 23 low). The ID EEPROM is not touched.
Output: analysis/results/lo_into_rx_0091/ (lo_plan_*.json, lo_run_*.json, lo_states_*.json); the captures in bench/hat_0091_caps/ (gitignored).
"""
import argparse
import json
import math
import subprocess
import sys
import time
from datetime import datetime, timezone

import numpy as np
from scipy import signal as sps

from bench import hat_0089 as H
from bench import hat_0090 as H90
from bench import hat_group4 as G4
from bench import hat_txcal as B

T = B.T
REPO = B.REPO
sys.path.insert(0, str(REPO / "tools"))
import i2s_file as I2SF  # noqa: E402

OUT = REPO / "analysis" / "results" / "lo_into_rx_0091"
FILES = REPO / "bench" / "hat_0091_files"
CAPS = REPO / "bench" / "hat_0091_caps"
BOARD_CAPDIR = "hat0088/playcap"
RATE = 150000
FILE_S = 10.0
STARTS = 6
PADS_DB = 40.0
J2_TARGET_DBM = T.J2_LIMIT_DBM - 0.5
RX_WEAK = (1, 15)
RX_E = (1, 5)
RX_IDLE_TARGET_DBFS = -4.0          # a constant line plus noise: no crest factor (the 0.98 FS stop stays)
CORR_SUPPRESSION_DB = 25.0          # for the RX gain choice only: the corrected line at least 25 dB below the uncorrected one (0090 H1: 32-46 dB)
CLIP_FS = 0.98
SKIP = 4096
NPERSEG = 15000                     # 10 Hz bins
IN_LO, IN_HI = 1e3, 17e3            # the floor in the channel: +-1 .. +-17 kHz
OFFSETS = (0, 20000)

STATES = {
    "A": dict(kind="floor", supply=False, what="chip TX bits 0, VBAT3 off"),
    "A2": dict(kind="floor", supply=True, what="chip TX bits 0, VBAT3 on"),
    "B": dict(kind="idle", gain=(3, 4), corr=False, mode="tx-driver", what="(3,4) enabled-idle, uncorrected"),
    "C": dict(kind="idle", gain=(3, 4), corr=True, mode="tx-driver", what="(3,4) enabled-idle, corrected (the product's idle)"),
    "Bt": dict(kind="idle", gain=(3, 4), corr=False, mode="tx-only", what="(3,4) tx_enable, driver off, uncorrected"),
    "Ct": dict(kind="idle", gain=(3, 4), corr=True, mode="tx-only", what="(3,4) tx_enable, driver off, corrected"),
    "D0": dict(kind="idle", gain=(3, 0), corr=True, mode="tx-driver", what="(3,0) enabled-idle, corrected"),
    "D2": dict(kind="idle", gain=(3, 2), corr=True, mode="tx-driver", what="(3,2) enabled-idle, corrected"),
    "D7": dict(kind="idle", gain=(3, 7), corr=True, mode="tx-driver", what="(3,7) enabled-idle, corrected (highest allowed)"),
    "D7u": dict(kind="idle", gain=(3, 7), corr=False, mode="tx-driver", what="(3,7) enabled-idle, uncorrected"),
    "E": dict(kind="stream", gain=(3, 4), corr=True, mode="tx-driver", what="(3,4)+c, 64-QAM 5/6 bursts playing (0090 H1 file)"),
}
ORDER = ("A", "A2", "B", "C", "Bt", "Ct", "D0", "D2", "D7", "D7u", "E", "A")
ORDER_OFFSET20 = ("A", "B", "C", "D7", "E")


class StopRun(B.StopRun):
    pass


# ---- pure ------------------------------------------------------------------------------------------------------------------------------------------
def c_of(st, c0):
    return H.c_at(c0, st["gain"]) if st.get("corr") else 0j


def idle_file(st, c0):
    c = c_of(st, c0)
    return FILES / ("idle_%s.i2sf" % ("zeros" if c == 0 else "c_d%dm%d" % st["gain"]))


def pred_j2(st, c0):
    """The play step's prediction (dBm at J2): the LO leakage and the offset in phase; E: plus the file's envelope like a tone."""
    if st["kind"] == "floor":
        return None
    c = c_of(st, c0)
    if st["kind"] == "stream":
        man = json.loads(H90.manifest_path("corr", 10).read_text())
        return float(man["pred_j2_dbm"])
    return T.predict_j2_pep_dbm(st["gain"][0], st["gain"][1], c)


def rx_for(st, c0):
    if st["kind"] == "floor":
        return RX_WEAK
    if st["kind"] == "stream":
        return RX_E
    line = H.lo_j2_dbm(st["gain"], 0j) - (CORR_SUPPRESSION_DB if st["corr"] else 0.0)
    cands = sorted(((l, p) for l in H.LNA_DB for p in range(16)), key=lambda lp: -H.path_db("cable", *lp))
    for lna, pga in cands:
        if H.rx_prediction([line], False, lna, pga)["peak_dbfs"] <= RX_IDLE_TARGET_DBFS:
            return (lna, pga)
    raise StopRun("no RX gain for %s" % st)


def j1_dbm_per_dbfs(rx):
    """dBm at J1 of a 0 dBFS line at the RX gain rx (the cable model of hat_0089: FS -37.4 dBm at (1, 15))."""
    return -(H.path_db("cable", *rx) + H.CABLE_PADS_MEAS_DB)


def capture_metrics(x, f_line_hz=0.0, rate=RATE):
    """DC (mean), the line at f_line_hz (single-bin), PSD (Welch, 10 Hz bins, dBFS/Hz: a full-scale complex tone = 0 dBFS), the floor in the
    channel (median over +-1..+-17 kHz, the line's +-500 Hz excluded), the flatness (max - min of the 1 kHz-averaged PSD in the channel) and a
    coarse PSD (1 kHz bins) for the report."""
    x = np.asarray(x)[SKIP:]
    n = np.arange(len(x))
    dc = complex(np.mean(x))
    out = {"frames": int(len(x)), "peak_fs": float(np.max(np.abs(np.r_[x.real, x.imag]))), "dc_dbfs": 20 * math.log10(max(abs(dc), 1e-15))}
    if f_line_hz:
        ph = complex(np.mean((x - dc) * np.exp(-2j * np.pi * f_line_hz / rate * n)))
        out["line_dbfs"] = 20 * math.log10(max(abs(ph), 1e-15))
        out["line_hz"] = f_line_hz
    f, p = sps.welch(x - dc, fs=rate, nperseg=NPERSEG, return_onesided=False, scaling="density", detrend=False)
    o = np.argsort(f)
    f, p = f[o], p[o]
    af = np.abs(f)
    sel = (af >= IN_LO) & (af <= IN_HI)
    if f_line_hz:
        sel &= np.abs(f - f_line_hz) > 500
    out["floor_dbfs_hz"] = float(10 * np.log10(np.median(p[sel])))
    out["floor_mean_dbfs_hz"] = float(10 * np.log10(np.mean(p[sel])))
    k = np.round(f / 1000).astype(int)
    coarse = {int(kk): float(10 * np.log10(np.mean(p[k == kk]))) for kk in range(-74, 75)}
    inch = [coarse[kk] for kk in range(-17, 18) if abs(kk) >= 2 and not (f_line_hz and abs(kk - f_line_hz / 1000) < 1.5)]
    out["flatness_db"] = float(max(inch) - min(inch))
    out["psd_1khz_dbfs_hz"] = coarse
    return out


def summarise_state(rows, rx, f_line_hz):
    if not rows:
        return {}
    med = lambda k: float(np.median([r[k] for r in rows if k in r]))  # noqa: E731
    s = {"captures": len(rows), "rx": list(rx), "dc_dbfs": med("dc_dbfs"), "floor_dbfs_hz": med("floor_dbfs_hz"), "floor_mean_dbfs_hz": med("floor_mean_dbfs_hz"),
         "flatness_db": med("flatness_db"), "peak_fs": float(max(r["peak_fs"] for r in rows))}
    if f_line_hz:
        s["line_dbfs"] = med("line_dbfs")
    off = j1_dbm_per_dbfs(rx)
    s["dc_j1_dbm"] = s["dc_dbfs"] + off
    s["floor_j1_dbm_hz"] = s["floor_dbfs_hz"] + off
    if "line_dbfs" in s:
        s["line_j1_dbm"] = s["line_dbfs"] + off
    s["psd_1khz_dbfs_hz"] = {k: float(np.median([r["psd_1khz_dbfs_hz"][k] for r in rows])) for k in rows[0]["psd_1khz_dbfs_hz"]}
    return s


# ---- board -----------------------------------------------------------------------------------------------------------------------------------------
class BoardRunner(H90.BoardRunner):
    def setup_offset(self, res, rx, offset):
        subprocess.run([str(G4.RASPI / "raspi-sync-up"), "cpp-spike/build-a64/bin/i2s_duplex"], check=True, cwd=REPO)
        B.board_setup(res, self.a, offset_hz=offset, rx=tuple(rx))
        words = (res.get("setups") or [{}])[-1].get("words") or ""
        return int(words.split("delta")[1].split()[0]) if "delta" in words else None

    def rxfloor(self, args, timeout=120):
        return B.ssh_board(*(["rxfloor"] + args), timeout=timeout)

    def clear(self):
        subprocess.run(["ssh", "-o", "BatchMode=yes", "raspi", "rm -rf /home/klaus/work/%s" % BOARD_CAPDIR], timeout=60)


def do_plan(a):
    c0 = H.stored_c0(H.BOARD_ID)
    rows = []
    for name, st in STATES.items():
        p = pred_j2(st, c0)
        rows.append({"state": name, **{k: v for k, v in st.items() if k != "gain"}, "gain": list(st["gain"]) if "gain" in st else None,
                     "c": [round(c_of(st, c0).real, 5), round(c_of(st, c0).imag, 5)] if "gain" in st else None,
                     "pred_j2_dbm": None if p is None else round(p, 2), "pred_j1_dbm": None if p is None else round(p - a.pads_db, 2),
                     "rx": list(rx_for(st, c0)), "j1_dbm_per_dbfs": round(j1_dbm_per_dbfs(rx_for(st, c0)), 2)})
        if p is not None and (p > J2_TARGET_DBM or p - a.pads_db > T.J1_LIMIT_DBM):
            raise SystemExit("state %s: predicted J2 %.1f dBm above the target" % (name, p))
    secs = len(ORDER) * (a.starts * (FILE_S + 3) + 30) + len(ORDER_OFFSET20) * (a.starts * (FILE_S + 3) + 30) + 2 * 60
    plan = {"task": "0091 L", "session": a.session, "cabling": cabling_text(a), "freq_mhz": 430.0, "offsets_hz": list(OFFSETS), "c0": [c0.real, c0.imag],
            "limits": {"j1_limit_dbm": T.J1_LIMIT_DBM, "j2_limit_dbm": T.J2_LIMIT_DBM, "j2_target_dbm": J2_TARGET_DBM, "pads_db": a.pads_db, "clip_fs": CLIP_FS,
                       "temp_stop_mc": T.TEMP_STOP_MC, "rx_idle_target_dbfs": RX_IDLE_TARGET_DBFS},
            "order_offset0": list(ORDER), "order_offset20000": list(ORDER_OFFSET20), "starts": a.starts, "file_s": FILE_S, "states": rows,
            "time_estimate_min": round(secs / 60, 1)}
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / ("lo_plan_%s.json" % a.session)
    p.write_text(json.dumps(plan, indent=1) + "\n")
    for r in rows:
        print("  %-4s %-48s gain %-7s pred J2 %6s dBm  RX %s" % (r["state"], r["what"], r["gain"], r["pred_j2_dbm"], r["rx"]))
    print("time estimate %.0f min ->" % plan["time_estimate_min"], p)
    return plan


def cabling_text(a):
    return {"loop": "J2 -> %g dB -> J1 (as left by task 0090; J1 not terminated otherwise), fan on" % a.pads_db,
            "board": "J2 -> 50 ohm termination directly (owner, 2026-12-11: no pad); J1 -> %g dB pads -> the Lime (muted when not sending): the board path alone" % a.pads_db}[a.session]


def do_build(a):
    c0 = H.stored_c0(H.BOARD_ID)
    FILES.mkdir(parents=True, exist_ok=True)
    n = int(FILE_S * RATE)
    done = set()
    for st in STATES.values():
        if st["kind"] != "idle":
            continue
        fp = idle_file(st, c0)
        if fp in done:
            continue
        x = np.full(n, c_of(st, c0), complex)
        I2SF.write_frames(str(fp), x, RATE, order="iq", fmt="s32msb")
        done.add(fp)
        print("  ", fp.name, "c =", c_of(st, c0))
    if not H90.file_path("corr", 10).exists():
        raise SystemExit("missing %s: run `python3 -m bench.hat_0090 build` first" % H90.file_path("corr", 10))


def run_state(a, run, name, offset, f_cyc, c0, res, tag):
    st = STATES[name]
    rx = rx_for(st, c0)
    dest = CAPS / a.session / ("off%d" % offset) / tag
    if dest.exists():
        for p in dest.glob("*"):
            p.unlink()
    entry = {"state": name, "what": st["what"], "rx": list(rx), "offset_hz": offset, "t0": datetime.now(timezone.utc).isoformat()}
    res["runs"].append(entry)
    run.clear()
    t0 = time.time()
    if st["kind"] == "floor":
        lines_all = []
        for i in range(a.starts):
            args = ["--seconds", "%g" % FILE_S, "--rx-lna", str(rx[0]), "--rx-pga", str(rx[1]), "--save", "cap_%03d" % i] + (["--supply"] if st["supply"] else [])
            rc, out = run.rxfloor(args, timeout=int(FILE_S + 120))
            lines_all += out.splitlines()
            if rc != 0:
                entry["items"] = [l for l in lines_all if l.startswith(("PASS", "FAIL", "SUMMARY"))][-10:]
                raise StopRun("%s: rxfloor rc %s: %s" % (name, rc, out[-600:]))
        entry["placement"] = next((l.strip() for l in lines_all if l.startswith("Placement:")), None)
    else:
        if st["kind"] == "stream":
            fp = H90.file_path("corr", 10)
            secs = json.loads(H90.manifest_path("corr", 10).read_text())["seconds"]
        else:
            fp = idle_file(st, c0)
            secs = FILE_S
        p = pred_j2(st, c0)
        if p > J2_TARGET_DBM or p - a.pads_db > T.J1_LIMIT_DBM:
            raise StopRun("%s: predicted J2 %.1f dBm above the target" % (name, p))
        rel = str(fp.relative_to(REPO))
        run.sync_file(rel)
        args = ["play", "--file", rel, "--dac-gain", str(st["gain"][0]), "--mixer-gain", str(st["gain"][1]), "--mode-bits", st["mode"],
                "--rx-lna", str(rx[0]), "--rx-pga", str(rx[1]), "--pred-dbm", "%.2f" % p, "--starts", str(a.starts), "--batch", str(H90.max_batch(secs))]
        rc, lines = run.play(args, a.starts * (secs + 3) + 300)
        entry.update(args=args, pred_j2_dbm=round(p, 2), placement=next((l.strip() for l in lines if l.startswith("Placement:")), None),
                     items=[l.strip() for l in lines if l.startswith(("PASS", "FAIL", "SUMMARY", "#batch", "#play_done", "#temp"))][-20:])
        if rc != 0:
            raise StopRun("%s: board play exit %s: %s" % (name, rc, " | ".join(entry["items"][-6:])))
    caps = run.fetch(dest)
    entry["board_s"] = round(time.time() - t0, 1)
    entry["captures"] = len(caps)
    if len(caps) < a.starts:
        raise StopRun("%s: %d captures fetched, %d expected" % (name, len(caps), a.starts))
    rows = []
    for cp in caps[:a.starts]:
        hdr, w = I2SF.read_file(str(cp))
        x = I2SF.to_complex(w, hdr)
        m = capture_metrics(x, f_cyc * RATE if offset else 0.0)
        if m["peak_fs"] >= CLIP_FS:
            raise StopRun("%s: capture %s clipped (peak %.3f FS)" % (name, cp.name, m["peak_fs"]))
        rows.append(m)
    entry["summary"] = summarise_state(rows, rx, f_cyc * RATE if offset else 0.0)
    s = entry["summary"]
    print("  %-4s off %5d RX %-7s DC %6.1f dBFS (J1 %6.1f dBm)  floor %6.1f dBFS/Hz (J1 %6.1f dBm/Hz)  flat %4.1f dB  peak %.3f  %s%s" % (
        name, offset, rx, s["dc_dbfs"], s["dc_j1_dbm"], s["floor_dbfs_hz"], s["floor_j1_dbm_hz"], s["flatness_db"], s["peak_fs"],
        ("line %.1f dBFS " % s["line_dbfs"]) if "line_dbfs" in s else "", "%.0f s" % entry["board_s"]), flush=True)


def do_run(a, runner=None):
    if not a.cabling_confirmed:
        raise SystemExit("--cabling-confirmed: the owner has confirmed the cabling of the session (%s)" % cabling_text(a))
    if a.pads_db < H.MIN_PADS_DB:
        raise SystemExit("--pads-db below 40")
    c0 = H.stored_c0(H.BOARD_ID)
    for st in STATES.values():
        if st["kind"] == "idle" and not idle_file(st, c0).exists():
            raise SystemExit("run `build` first")
    plan = do_plan(a)
    res = {"task": "0091 L", "session": a.session, "cabling": cabling_text(a), "start": datetime.now(timezone.utc).isoformat(), "commit": G4.git_commit(),
           "limits": plan["limits"], "runs": [], "setups": []}
    run = runner or BoardRunner(a)
    stop = None
    offsets = [int(o) for o in a.offsets.split(",")]
    try:
        for off in offsets:
            order = [s for s in (ORDER if off == 0 else ORDER_OFFSET20) if not a.states or s in a.states]
            delta = run.setup_offset(res, RX_WEAK, off)
            if delta is None:
                raise StopRun("setup gave no carrier words")
            f_cyc = H90.H_fcyc(delta) if off else 0.0
            res.setdefault("f_cyc", {})[str(off)] = f_cyc
            seen = {}
            for name in order:
                seen[name] = seen.get(name, 0) + 1
                tag = name if seen[name] == 1 else "%s_%d" % (name, seen[name])
                run_state(a, run, name, off, f_cyc, c0, res, tag)
            if not run.end(res):
                raise StopRun("board end failed after offset %d" % off)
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
        OUT.mkdir(parents=True, exist_ok=True)
        p = OUT / ("lo_run_%s%s.json" % (a.session, ("_" + a.label) if a.label else ""))
        p.write_text(json.dumps(res, indent=1, default=str) + "\n")
        print("->", p)
    return 0 if stop is None and ok_end else 1


def trim(x, secs, rate=RATE):
    """The analysis window of a capture: from 0.1 s (the start transient) to 0.05 s before the end of the played file (after it the chip sees no
    stream and the uncorrected line returns: task 0091 L, first run); a floor capture (no file) to 0.05 s before its end."""
    hi = int((secs - 0.05) * rate) if secs else len(x) - int(0.05 * rate)
    return np.asarray(x)[int(0.1 * rate):min(hi, len(x))]


def do_analyse(a):
    """Re-reads every fetched capture of the session over the trimmed window: per state the medians, the per-second DC spread, the rise of the
    floor against state A of the same offset, the PSD (1 kHz bins). Writes lo_states_<session>.json."""
    runs = json.loads((OUT / ("lo_run_%s%s.json" % (a.session, ("_" + a.label) if a.label else ""))).read_text())
    f_cyc = {int(k): v for k, v in runs.get("f_cyc", {}).items()}
    seen, out = {}, []
    for e in runs["runs"]:
        off = e["offset_hz"]
        k = (off, e["state"])
        seen[k] = seen.get(k, 0) + 1
        tag = e["state"] if seen[k] == 1 else "%s_%d" % (e["state"], seen[k])
        d = CAPS / a.session / ("off%d" % off) / tag
        caps = sorted(d.glob("cap_*.i2sf"))
        st = STATES[e["state"]]
        secs = (json.loads(H90.manifest_path("corr", 10).read_text())["seconds"] if st["kind"] == "stream" else FILE_S) if st["kind"] != "floor" else None
        fl = f_cyc.get(off, 0.0) * RATE if off else 0.0
        rows, dc_sec = [], []
        for cp in caps:
            hdr, w = I2SF.read_file(str(cp))
            x = trim(I2SF.to_complex(w, hdr), secs)
            rows.append(capture_metrics(x, fl))
            for s0 in range(0, len(x) - RATE + 1, RATE):
                dc_sec.append(20 * math.log10(max(abs(np.mean(x[s0:s0 + RATE])), 1e-15)))
        sm = summarise_state(rows, e["rx"], fl)
        if dc_sec:
            sm["dc_per_second_dbfs"] = {"min": min(dc_sec), "median": float(np.median(dc_sec)), "max": max(dc_sec), "n": len(dc_sec)}
        out.append({"state": e["state"], "tag": tag, "what": e["what"], "offset_hz": off, "rx": e["rx"], "pred_j2_dbm": e.get("pred_j2_dbm"), "summary": sm})
    for r in out:
        ref = next((q for q in out if q["offset_hz"] == r["offset_hz"] and q["state"] == "A" and q["summary"]), None)
        if ref and r["summary"]:
            r["floor_rise_db"] = r["summary"]["floor_j1_dbm_hz"] - ref["summary"]["floor_j1_dbm_hz"]
    p = OUT / ("lo_states_%s%s.json" % (a.session, ("_" + a.label) if a.label else ""))
    p.write_text(json.dumps({"session": a.session, "cabling": runs["cabling"], "states": out}, indent=1) + "\n")
    print("%-6s %6s %-8s %8s %9s %9s %11s %9s %7s %6s" % ("state", "offset", "rx", "DC dBFS", "DC J1dBm", "line dBFS", "floor/Hz", "J1 dBm/Hz", "rise dB", "flat"))
    for r in out:
        s = r["summary"]
        if not s:
            continue
        print("%-6s %6d %-8s %8.1f %9.1f %9s %11.1f %9.1f %7.1f %6.1f" % (r["tag"], r["offset_hz"], r["rx"], s["dc_dbfs"], s["dc_j1_dbm"],
              "%.1f" % s["line_dbfs"] if "line_dbfs" in s else "-", s["floor_dbfs_hz"], s["floor_j1_dbm_hz"], r.get("floor_rise_db", float("nan")), s["flatness_db"]))
    print("->", p)


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan", "build", "run", "analyse"))
    ap.add_argument("--session", default="loop", choices=("loop", "board"))
    ap.add_argument("--pads-db", type=float, default=PADS_DB)
    ap.add_argument("--starts", type=int, default=STARTS)
    ap.add_argument("--states", type=lambda s: s.split(","), default=None)
    ap.add_argument("--offsets", default="0,20000")
    ap.add_argument("--label", default="")
    ap.add_argument("--cabling-confirmed", action="store_true")
    ap.add_argument("--board-id", default=H.BOARD_ID)
    ap.add_argument("--freq-mhz", type=float, default=430.0)
    return ap


def main(argv=None, runner=None):
    a = build_parser().parse_args(argv)
    if a.step == "plan":
        do_plan(a)
        return 0
    if a.step == "build":
        do_build(a)
        return 0
    if a.step == "analyse":
        do_analyse(a)
        return 0
    return do_run(a, runner)


if __name__ == "__main__":
    sys.exit(main())
