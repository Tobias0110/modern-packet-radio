# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0031 item 2: spectrum of the real Lime output with the v1 burst stream, conducted into the FSU (switch path fsu, RF1).

    python3 -m bench.tx_spectrum_fsu [--points m10,p0,idle] [--atts 20,10] [--avg 50]

Per operating point a `sounder.tx --transmit --conducted --path fsu` subprocess sends the v1 ladder (all 11 modes at 28.3 / 14.15 /
7.08 k, ramp 4, gaps 20 ms, 250-byte test payloads); it sets the switch to fsu and back to term itself (mute first). Points:
m10 / p0 = the gain and digital level that give -10 / 0 dBm at the antenna port (bench/operating_point.json, 64-QAM row);
idle = the gain of p0 with the digital level at -80 dBfs (what the TX chain emits without a signal).
FSU settings (manual 1313.9646.12-02, commands checked against the instrument's error queue): span 300 kHz, RBW 1 kHz, VBW 3 kHz, RMS
detector, 1251 points, sweep 2 s, trace average (AVER:TYPE LIN, power averaging) over --avg sweeps, reference level raised until no
RF/IF overload, input attenuation per --atts (20 dB first, CLAUDE.md), level offset = switch RF1 path loss (readings at the Lime port).
Per point and attenuation: (a) ungated trace, (b) gated trace (IF-power trigger 10 dB below the channel power, gate 2 ms after the
burst start for 8 ms: mid-burst spectrum without the burst edges), (c) the FSU ACP function (34 kHz channels at 40 / 80 / 120 kHz)
with and without noise correction (POW:NCOR). The analyzer floor: the same traces with the switch at term (no Lime path).
Windows from the traces (band_power_dbm): channel +-17 kHz, 34 kHz at +-40 / 60 / 80 / 120 kHz, 20 kHz from 20 to 140 kHz, both sides,
in dBc of the channel. Output bench/results/tx_spectrum_<UTC>/ (results.json, traces as CSV). Conducted only, no antenna.
"""
import argparse
import json
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder.sigmf import software_versions, utc_now

from . import operating_point as OP
from .fsu import FSU, band_power_dbm
from .switch import Switch, loss_db

FC = C.CENTER_FREQ
REPO = Path(__file__).resolve().parent.parent
RESULTS = Path(__file__).resolve().parent / "results"
SPAN, RBW, VBW, POINTS, SWEEP_S = 300e3, 1e3, 3e3, 1251, 2.0
CH = 17e3
OFF34 = (40e3, 60e3, 80e3, 120e3)
EDGES20 = np.arange(20e3, 141e3, 20e3)


def windows(f, y):
    """dBc per window (both sides) relative to the channel +-17 kHz of an RMS trace (dBm)."""
    bp = lambda lo, hi: band_power_dbm(f, y, RBW, FC + lo, FC + hi)   # noqa: E731
    ch = bp(-CH, CH)
    out = {"channel_dbm": ch, "w34": {}, "w20": {}}
    for o in OFF34:
        out["w34"][f"{o / 1e3:g}"] = {"lower": bp(-o - CH, -o + CH) - ch, "upper": bp(o - CH, o + CH) - ch}
    for lo, hi in zip(EDGES20[:-1], EDGES20[1:]):
        out["w20"][f"{lo / 1e3:g}-{hi / 1e3:g}"] = {"lower": bp(-hi, -lo) - ch, "upper": bp(lo, hi) - ch}
    return out


def err(fsu):
    e = fsu.query("SYST:ERR?")
    if not e.startswith("0"):
        raise RuntimeError(f"FSU: {e}")


def configure(fsu, att, ref, avg):
    fsu.setup(FC, SPAN, RBW, VBW, POINTS, "RMS", SWEEP_S, att=att, ref=ref, mode="WRIT", count=1)
    fsu.send("SENS:AVER:TYPE LIN")
    err(fsu)


def sweep_trace(fsu, avg, gated=False, trig_dbm=None):
    fsu.send("TRIG:SOUR IFP" if gated else "TRIG:SOUR IMM")
    if gated:
        fsu.send(f"TRIG:LEV:IFP {trig_dbm:.1f}dBm")
        fsu.send("SWE:EGAT:SOUR IFP")
        fsu.send("SWE:EGAT:TYPE EDGE")
        fsu.send("SWE:EGAT:POL POS")
        fsu.send("SWE:EGAT:HOLD 2ms")
        fsu.send("SWE:EGAT:LENG 8ms")
    fsu.send(f"SWE:EGAT {'ON' if gated else 'OFF'}")
    fsu.send(f"SWE:COUN {avg}")
    fsu.send("DISP:TRAC1:MODE AVER")
    err(fsu)
    fsu.single(timeout_ms=1_800_000)
    ov = fsu.overload()
    f, y = fsu.trace()
    fsu.send("SWE:EGAT OFF")
    fsu.send("TRIG:SOUR IMM")
    return f, y, ov


def fit_ref(fsu, ref0):
    """Reference level from ref0 upwards in 5 dB steps until one sweep shows no RF/IF overload."""
    ref = ref0
    for _ in range(8):
        fsu.send(f"DISP:TRAC:Y:RLEV {ref}")
        fsu.send("SWE:COUN 1")
        fsu.send("DISP:TRAC1:MODE WRIT")
        fsu.single()
        ov = fsu.overload()
        if not (ov["rf"] or ov["if"]):
            return ref, ov
        ref += 5.0
    raise RuntimeError("FSU overload at every reference level tried")


def acp(fsu, avg, ncor):
    fsu.send("CALC:MARK:FUNC:POW:SEL ACP")
    fsu.send("SENS:POW:ACH:ACP 3")
    for c, cmd in (("CHAN", "34kHz"), ("ACH", "34kHz"), ("ALT1", "34kHz"), ("ALT2", "34kHz")):
        fsu.send(f"SENS:POW:ACH:BWID:{c} {cmd}")
    fsu.send("SENS:POW:ACH:SPAC 40kHz")
    fsu.send("SENS:POW:ACH:SPAC:ALT1 80kHz")
    fsu.send("SENS:POW:ACH:SPAC:ALT2 120kHz")
    fsu.send("SENS:POW:ACH:MODE REL")
    old = fsu.inst.timeout
    fsu.inst.timeout = 1_800_000            # NCOR ON runs a reference measurement of the instrument noise first
    try:
        fsu.send(f"SENS:POW:NCOR {'ON' if ncor else 'OFF'}")
    finally:
        fsu.inst.timeout = old
    fsu.send(f"FREQ:SPAN {SPAN:.0f}")
    fsu.send(f"BAND {RBW:.0f}")
    fsu.send(f"SWE:TIME {SWEEP_S}")
    fsu.send(f"SWE:COUN {avg}")
    fsu.send("DISP:TRAC1:MODE AVER")
    err(fsu)
    fsu.single(timeout_ms=1_800_000)
    v = [float(x) for x in fsu.query("CALC:MARK:FUNC:POW:RES? ACP").split(",")]
    fsu.send("SENS:POW:NCOR OFF")
    fsu.send("CALC:MARK:FUNC:POW OFF")
    names = ["channel_dbm", "adj40_lower", "adj40_upper", "alt80_lower", "alt80_upper", "alt120_lower", "alt120_upper"]
    return dict(zip(names, v))


def save_trace(path, f, y):
    np.savetxt(path, np.c_[f - FC, y], delimiter=",", header="offset_hz,dbm", comments="", fmt=["%.1f", "%.2f"])


def measure(fsu, out, tag, atts, avg, ch_dbm, gate=True):
    res = {}
    for att in atts:
        configure(fsu, att, ch_dbm - 5.0, avg)
        ref, _ = fit_ref(fsu, ch_dbm - 5.0)
        r = {"att_db": att, "ref_dbm": ref}
        f, y, ov = sweep_trace(fsu, avg)
        save_trace(out / f"{tag}_att{att:g}_ungated.csv", f, y)
        r["ungated"] = windows(f, y) | {"overload": ov}
        if gate:
            trig = ch_dbm - 10.0 - loss_db("fsu", FC)      # at the FSU input (the level offset is not applied to the trigger)
            f, y, ov = sweep_trace(fsu, avg, True, trig)
            save_trace(out / f"{tag}_att{att:g}_gated.csv", f, y)
            r["gated"] = windows(f, y) | {"overload": ov, "ifp_trigger_dbm": trig}
        r["acp"] = {"ncor_off": acp(fsu, avg, False), "ncor_on": acp(fsu, avg, True)}
        r["settings"] = fsu.settings()
        res[f"att{att:g}"] = r
        print(tag, f"att {att:g}", json.dumps({k: r[k] for k in ("ref_dbm",)}),
              "ungated w34:", {k: round(min(v.values()), 1) for k, v in r["ungated"]["w34"].items()}, flush=True)
    return res


def point_settings(name):
    if name == "idle":
        s = OP.settings_for(0.0, modulation="64qam")
        return s["gain"], -80.0, s["lime_dbm"]
    s = OP.settings_for({"m10": -10.0, "p0": 0.0}[name], modulation="64qam")
    return s["gain"], s["rms_dbfs"], s["lime_dbm"]


def start_tx(gain, rms, duration, log):
    cmd = [sys.executable, "-m", "sounder.tx", "--transmit", "--conducted", "--path", "fsu", "--frame", "v1", "--mode", "packets",
           "--payload-mode", "ladder", "--ladder-rates", "28300,14150,7080", "--gain", f"{gain:g}", "--rms-dbfs", f"{rms:g}",
           "--duration", f"{duration:g}", "--yes"]
    p = subprocess.Popen(cmd, cwd=REPO, stdout=log, stderr=subprocess.STDOUT)
    time.sleep(25.0)        # signal generation, device open, switch to fsu, stream start
    if p.poll() is not None:
        raise RuntimeError(f"sounder.tx ended early ({p.returncode}), see {log.name}")
    return p, cmd


def stop_tx(p):
    if p.poll() is None:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(60)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    return p.returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--points", default="m10,p0,idle")
    ap.add_argument("--atts", default="20,10")
    ap.add_argument("--avg", type=int, default=50)
    ap.add_argument("--duration", type=float, default=1500.0, help="TX run per point (stopped earlier when done)")
    ap.add_argument("--ip", default="192.168.10.10")
    a = ap.parse_args(argv)
    atts = [float(x) for x in a.atts.split(",")]
    out = RESULTS / ("tx_spectrum_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    out.mkdir(parents=True)
    fsu = FSU(a.ip)
    fsu.offset_for = lambda f: loss_db("fsu", f)
    fsu.send("*CLS")
    res = {"start": utc_now(), "fsu": fsu.idn, "software": software_versions(), "fc": FC, "span": SPAN, "rbw": RBW, "vbw": VBW,
           "points": POINTS, "sweep_s": SWEEP_S, "avg": a.avg, "switch_loss_db": loss_db("fsu", FC), "runs": {}}
    try:
        with Switch() as sw:
            res["floor_switch_state"] = sw.state()
            if sw.state()["path"] != "term":
                raise RuntimeError("switch not at term before the floor measurement")
        for name in a.points.split(","):
            gain, rms, lime = point_settings(name)
            ch_ref = lime if name != "idle" else point_settings("p0")[2]
            # floor of the analyzer at the same settings as this point (switch at term, no Lime path)
            if name != "idle":
                res["runs"][f"floor_{name}"] = measure(fsu, out, f"floor_{name}", atts, a.avg, ch_ref, gate=False)
            with open(out / f"tx_{name}.log", "w") as log:
                p, cmd = start_tx(gain, rms, a.duration, log)
                try:
                    r = measure(fsu, out, name, atts if name != "idle" else atts[:1], a.avg, ch_ref, gate=name != "idle")
                finally:
                    rc = stop_tx(p)
            res["runs"][name] = {"gain": gain, "rms_dbfs": rms, "lime_dbm_expected": lime, "tx_cmd": cmd, "tx_returncode": rc} | r
            (out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    finally:
        fsu.send("SWE:EGAT OFF")
        fsu.send("TRIG:SOUR IMM")
        fsu.safe_input()
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        (out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    print("results in", out)
    return out


if __name__ == "__main__":
    main()
