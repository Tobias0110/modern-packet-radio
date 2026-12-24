# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 L remedy (c'): how fast the SX1255's TX driver settles after driver_enable is set (MODE 0x07 -> 0x0F), i.e. what "TX enabled, driver
off while receiving" costs the turn-around. Seen by the HAT's own RX through the board path (J2 -> 50 ohm, J1 -> 40 dB -> Lime muted; session
`board` of bench/hat_0091_lo.py).

    python3 -m bench.hat_0091_drv run --cabling-confirmed [--starts 20]     the board: play the tone file with MODE 0x07, the driver toggled on / off
    python3 -m bench.hat_0091_drv analyse                                   rise, settle (0.1 dB / 1 degree), switch-off, SPI-write-to-RF latency

Stream: a tone at +10 kHz, -13 dBFS (-12 dBFS predicts +9.5 dBm, at the target), plus the correction c(3, 4), 1.2 s, (3, 4); every linked duplex start begins with MODE 0x07 (tx_enable,
driver off), the board writes MODE 0x0F after DRV_ON_MS and MODE 0x07 after DRV_OFF_MS from cores 0-1 (txcal.sh play --driver-toggle), the write's
start and end are time-stamped on the board's clock (CLOCK_REALTIME) as is the capture's start (i2s_duplex start_time_ns): the latency from the
SPI write to the RF is read in the capture. Limits: the play step's J2 prediction (T.predict_j2_pep_dbm, tone and offset in phase with the
leakage) at or below +9.5 dBm; J2 goes into 50 ohm (no J1 path from J2 except the board's); the 0.98 FS stop; the board `end` on every way out.
Output: analysis/results/lo_into_rx_0091/driver_settle.json; captures in bench/hat_0091_caps/drv/ (gitignored).
"""
import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone

import numpy as np

from bench import hat_0089 as H
from bench import hat_0090 as H90
from bench import hat_0091_lo as L
from bench import hat_group4 as G4

T = L.T
I2SF = L.I2SF
REPO = L.REPO
OUT = L.OUT
FILE = L.FILES / "drv_tone_d3m4.i2sf"
CAPS = L.CAPS / "drv"
RATE = L.RATE
TONE_HZ = 10000.0
TONE_DBFS = -13.0
FILE_S = 1.2
DRV_ON_MS, DRV_OFF_MS = 400, 800
GAIN = (3, 4)
AVG = 30                      # 0.2 ms amplitude / phase averages


def build(c0):
    c = H.c_at(c0, GAIN)
    n = int(FILE_S * RATE)
    amp = 10 ** (TONE_DBFS / 20)
    x = amp * np.exp(2j * np.pi * TONE_HZ / RATE * np.arange(n)) + c
    L.FILES.mkdir(parents=True, exist_ok=True)
    I2SF.write_frames(str(FILE), x, RATE, order="iq", fmt="s32msb")
    return c, T.predict_j2_pep_dbm(GAIN[0], GAIN[1], c, TONE_DBFS, 1)


def envelope(x, avg=AVG):
    """Complex tone phasor every avg samples (mixed down from +10 kHz, block means)."""
    z = np.asarray(x) * np.exp(-2j * np.pi * TONE_HZ / RATE * np.arange(len(x)))
    m = len(z) // avg
    return z[:m * avg].reshape(m, avg).mean(1)


def settle_metrics(x, t_on_s, t_off_s, avg=AVG):
    """From a capture whose driver-on write ended at t_on_s and driver-off write ended at t_off_s (seconds after the capture start). The python SPI
    tool returns about 30 ms after its SPI transfer, so the edges are taken from the capture: the on edge = the first 0.2 ms block after
    t_on_s - 0.2 s whose amplitude reaches half of the final, the off edge = the first block after it that falls below half. Final phasor = mean
    of the 100 ms before the off edge (20 ms guard). Reported: the write-return time minus the on edge (the tool's tail), rise 10-90 %, the time
    from the on edge after which amplitude and phase stay within 0.1 dB and 1 degree of the final, the fall to -40 dB after the off edge, and
    the level with the driver off before the on edge."""
    e = envelope(x, avg)
    dt = avg / RATE
    t = (np.arange(len(e)) + 0.5) * dt
    a = np.abs(e)
    win = (t > t_on_s - 0.2) & (t < t_off_s + 0.05)
    ref = float(np.quantile(a[win], 0.9))
    i_on = int(np.where(win & (a >= 0.5 * ref))[0][0])
    after = np.where((t > t[i_on] + 0.05) & (a < 0.5 * ref))[0]
    i_off = int(after[0]) if len(after) else len(a) - 1
    t_on_e, t_off_e = float(t[i_on]), float(t[i_off])
    fin = complex(np.mean(e[(t > t_off_e - 0.12) & (t < t_off_e - 0.02)]))
    rel = e / fin
    a_db = 20 * np.log10(np.maximum(np.abs(rel), 1e-9))
    ph = np.degrees(np.angle(rel))
    seg = np.where((t >= t_on_e - 0.01) & (t < t_off_e - 0.02))[0]
    up10 = seg[np.abs(rel[seg]) >= 0.1]
    up90 = seg[np.abs(rel[seg]) >= 0.9]
    ok = (np.abs(a_db) <= 0.1) & (np.abs(ph) <= 1.0)
    bad = seg[~ok[seg]]
    t_settle = float(t[bad[-1]] + dt) if len(bad) else t_on_e
    pre = (t > t_on_e - 0.15) & (t < t_on_e - 0.01)
    offs = np.where((t >= t_off_e - dt) & (a_db <= -40))[0]
    return {"final_dbfs": 20 * math.log10(abs(fin)), "before_on_db": 20 * math.log10(max(float(np.mean(a[pre])), 1e-12) / abs(fin)),
            "tool_tail_on_ms": 1e3 * (t_on_s - t_on_e), "tool_tail_off_ms": 1e3 * (t_off_s - t_off_e),
            "rise_10_90_ms": 1e3 * (t[up90[0]] - t[up10[0]]) if len(up10) and len(up90) else None,
            "settle_ms": 1e3 * (t_settle - t_on_e), "off_40db_ms": 1e3 * (t[offs[0]] - t_off_e) if len(offs) else None,
            "ripple_after_10ms_db": float(np.max(np.abs(a_db[seg][t[seg] > t_on_e + 0.01]))) if len(seg) else None,
            "phase_after_10ms_deg": float(np.max(np.abs(ph[seg][t[seg] > t_on_e + 0.01]))) if len(seg) else None}


def marks(lines):
    """{start: {on_req, on_done, off_req, off_done}} from the board's '#drv' lines."""
    out = {}
    for l in lines:
        m = re.match(r"#drv (on_req|on_done|off_req|off_done) (\d+) ([0-9.]+)", l.strip())
        if m:
            out.setdefault(int(m.group(2)), {})[m.group(1)] = float(m.group(3))
    return out


def do_run(a):
    if not a.cabling_confirmed:
        raise SystemExit("--cabling-confirmed (J2 -> 50 ohm, J1 -> 40 dB -> Lime muted)")
    c0 = H.stored_c0(H.BOARD_ID)
    c, pred = build(c0)
    if pred > L.J2_TARGET_DBM:
        raise SystemExit("predicted J2 %.1f dBm above the target" % pred)
    run = L.BoardRunner(a)
    res = {"task": "0091 L driver settle", "start": datetime.now(timezone.utc).isoformat(), "commit": G4.git_commit(), "cabling": L.cabling_text(a),
           "gain": list(GAIN), "c": [c.real, c.imag], "tone_hz": TONE_HZ, "tone_dbfs": TONE_DBFS, "pred_j2_dbm": round(pred, 2),
           "drv_on_ms": DRV_ON_MS, "drv_off_ms": DRV_OFF_MS, "setups": []}
    stop = None
    try:
        run.setup_offset(res, L.RX_WEAK, 0)
        run.clear()
        rel = str(FILE.relative_to(REPO))
        run.sync_file(rel)
        args = ["play", "--file", rel, "--dac-gain", str(GAIN[0]), "--mixer-gain", str(GAIN[1]), "--mode-bits", "tx-only", "--rx-lna", str(L.RX_WEAK[0]),
                "--rx-pga", str(L.RX_WEAK[1]), "--pred-dbm", "%.2f" % pred, "--starts", str(a.starts), "--batch", str(min(a.starts, 20)),
                "--driver-toggle", "%d,%d" % (DRV_ON_MS, DRV_OFF_MS)]
        rc, lines = run.play(args, a.starts * 6 + 300)
        res.update(args=args, board_rc=rc, marks={str(k): v for k, v in marks(lines).items()},
                   placement=next((l.strip() for l in lines if l.startswith("Placement:")), None),
                   items=[l.strip() for l in lines if l.startswith(("PASS", "FAIL", "SUMMARY"))][-20:])
        if rc != 0:
            stop = "board play exit %s" % rc
        else:
            for p in CAPS.glob("*"):
                p.unlink()
            res["captures"] = len(run.fetch(CAPS))
    except L.StopRun as e:
        stop = str(e)
    finally:
        res["end_ok"] = run.end(res)
        res["stop"] = stop
        res.pop("_synced", None)
        (OUT / "driver_settle_run.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
        print("stop:", stop, "end:", res["end_ok"])
    return 0 if stop is None and res["end_ok"] else 1


def do_analyse(a):
    run = json.loads((OUT / "driver_settle_run.json").read_text())
    rows = []
    for k, mk in sorted(((int(k), v) for k, v in run["marks"].items())):
        cp = CAPS / ("cap_%03d.i2sf" % k)
        js = CAPS / ("cap_%03d.json" % k)
        if not cp.exists() or not js.exists() or "on_done" not in mk or "off_done" not in mk:
            continue
        t0 = json.loads(js.read_text())["start_time_ns"] / 1e9
        hdr, w = I2SF.read_file(str(cp))
        x = I2SF.to_complex(w, hdr)
        m = settle_metrics(x, mk["on_done"] - t0, mk["off_done"] - t0)
        m.update(start=k, spi_call_ms=1e3 * (mk["on_done"] - mk["on_req"]), on_done_s=mk["on_done"] - t0)
        rows.append(m)
    def stat(key):
        v = [r[key] for r in rows if r.get(key) is not None]
        return {"n": len(v), "median": float(np.median(v)), "min": float(min(v)), "max": float(max(v))} if v else None
    out = {"rows": rows, "stats": {k: stat(k) for k in ("rise_10_90_ms", "settle_ms", "off_40db_ms", "ripple_after_10ms_db",
                                                            "phase_after_10ms_deg", "tool_tail_on_ms", "tool_tail_off_ms", "spi_call_ms",
                                                            "before_on_db", "final_dbfs")},
           "note": "edges from the capture (the python SPI tool returns tool_tail ms after its transfer); settle = from the on edge until amplitude "
                   "and phase stay within 0.1 dB / 1 degree of the final; 0.2 ms phasor averages: resolution 0.2 ms."}
    (OUT / "driver_settle.json").write_text(json.dumps(out, indent=1) + "\n")
    for k, v in out["stats"].items():
        print("%-16s %s" % (k, v))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("run", "analyse"))
    ap.add_argument("--starts", type=int, default=20)
    ap.add_argument("--cabling-confirmed", action="store_true")
    ap.add_argument("--session", default="board")
    ap.add_argument("--pads-db", type=float, default=L.PADS_DB)
    ap.add_argument("--board-id", default=H.BOARD_ID)
    ap.add_argument("--freq-mhz", type=float, default=430.0)
    a = ap.parse_args(argv)
    return do_run(a) if a.step == "run" else (do_analyse(a) or 0)


if __name__ == "__main__":
    sys.exit(main())
