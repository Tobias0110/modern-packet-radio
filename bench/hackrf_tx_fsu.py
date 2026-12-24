# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0038 item 1: TX characterisation of the HackRF One clone, conducted into the FSU (no antenna, no switch).

    python3 -m bench.hackrf_tx_fsu --steps power,level,cw,spectrum,spurious [--att-pad 38]

Cabling (owner, 2026-10-30, docs/hardware/bench-switch-setup.md): HackRF RF port -> 38 dB attenuator -> FSU RF input. All readings
carry a level offset of --att-pad dB (the attenuator's nominal value; cable loss not measured), i.e. they are levels at the HackRF
connector. The HackRF's maximum output is not documented in the repository: the power step starts at VGA 0 / AMP off and goes upwards,
FSU input attenuation at least 20 dB, and stops if the FSU input sees more than MAX_FSU_INPUT_DBM (never reached with the pad).
Waveforms are generated at 226.4 kS/s and interpolated by --interp (default sounder.hackrf.INTERP = 13, 2.9432 MS/s).
The FSU input stays below -29 dBm (HackRF maximum +8.5 dBm CW at full scale, 38 dB pad), so 10 dB input attenuation is used after
the first contact at 20 dB (--att).
Steps:
- power: CW at fc + 10 kHz, digital level --cw-dbfs, VGA 0-47 in 1 dB steps with AMP off and on: CW power, LO leakage at fc, image at
  fc - 10 kHz (span 60 kHz, RBW 1 kHz, RMS, 5 averages). Writes bench/hackrf_operating_point.json (power table).
- level: CW power and LO / image against the digital level (-40 to 0 dBFS) at the VGA of the -10 and 0 dBm points (compression,
  DAC range).
- cw: frequency counter on the CW (TCXO against the FSU's internal reference), and the CW skirt in 34 kHz windows at 40 / 60 / 80 / 120 kHz
  from the carrier (LO phase noise, as cw_phase_noise.py of task 0031) at the 0 dBm point.
- spectrum: the v1 ladder (11 modes x 28.3 / 14.15 / 7.08 k, 2 bursts per mode, 250 B, gaps 20 ms, -12 dBFS RMS) at the -10 and 0 dBm
  points and at the maximum, with the windows and the ACP function of bench.tx_spectrum_fsu (ungated: behind the 38 dB pad the burst level
  at the FSU mixer is below the range of the IF-power trigger, -50 dBm; task 0031 found gated and ungated within 0.5 dB); the FSU floor with
  the HackRF stream stopped.
- spurious: 150 kHz - 4 GHz scan and the targeted products of bench.spurious (n f_LO for n = 2..7, images at fc +- k 226.4 kHz and
  fc +- k 2.264 MHz) with the 64-QAM ladder at the 0 dBm point and at the maximum, and in stand-by (device open, no stream).
Output bench/results/hackrf_tx_<UTC>/ (results.json, decimated traces; full spurious traces under traces/, git-ignored).
"""
import argparse
import csv
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder import frame_v1 as V1
from sounder.hackrf import INTERP, HackRfTx
from sounder.pulse import cw_blocks
from sounder.sigmf import software_versions, utc_now

from . import spurious as S
from . import tx_spectrum_fsu as T
from .fsu import FSU, band_power_dbm

FC = C.CENTER_FREQ
FS = V1.FS
CW_OFF = 10e3
MAX_FSU_INPUT_DBM = 0.0  # stop the power step above this at the FSU input (rated 30 dBm)
RESULTS = Path(__file__).resolve().parent / "results"
TABLE = Path(__file__).resolve().parent / "hackrf_operating_point.json"
LADDER_RATES = (28300, 14150, 7080)


class Streaming:
    """Loop one pre-built waveform (or a block generator) through the HackRF in a thread until the block exits."""

    def __init__(self, radio, x=None, blocks=None, settle=1.5):
        self.radio, self.x, self.blocks, self.settle = radio, x, blocks, settle
        self.stop = threading.Event()

    def _loop(self):
        n = 8192
        while True:
            for i in range(0, len(self.x), n):
                yield None, self.x[i:i + n]

    def __enter__(self):
        blocks = self.blocks if self.blocks is not None else self._loop()
        self.thread = threading.Thread(target=lambda: setattr(self, "stats", self.radio.transmit(blocks, 1e9, stop=self.stop.is_set)),
                                       daemon=True)
        self.thread.start()
        time.sleep(self.settle)
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(15)


def cw(dbfs):
    return cw_blocks(FS, CW_OFF, dbfs)


def ladder(rms_dbfs=-12.0, bursts_per_mode=2, modulation=None):
    """One ladder cycle as an array (optionally only the modes of one modulation, e.g. '64-QAM')."""
    out, seq = [], 0
    for mode, rate in V1.ladder_schedule(LADDER_RATES):
        name = V1.fec.MODES[mode]["name"]
        if modulation and not name.startswith(modulation):
            continue
        for _ in range(bursts_per_mode):
            h = V1.Header(type=V1.TYPE_DATA, source=C.CALLSIGN, dest=V1.BROADCAST, seq=seq)
            x, _ = V1.build_burst(h, V1.test_payload(seq, 250), mode, rate, rms_dbfs, 4)
            out += [x, np.zeros(int(0.02 * FS), complex)]
            seq += 1
    return np.concatenate(out)


def cw_levels(fsu, att, avg=5):
    """CW, LO and image power (dBm at the HackRF port) from one 60 kHz trace around fc."""
    fsu.setup(FC, 60e3, 1e3, points=601, detector="RMS", att=att, ref=ref_for(fsu), mode="AVER", count=avg)
    fsu.send("SENS:AVER:TYPE LIN")
    fsu.single()
    ov = fsu.overload()
    f, y = fsu.trace()
    bp = lambda c: band_power_dbm(f, y, 1e3, c - 2e3, c + 2e3, 1.065)  # noqa: E731
    car, lo, im = bp(FC + CW_OFF), bp(FC), bp(FC - CW_OFF)
    floor = band_power_dbm(f, y, 1e3, FC + 20e3, FC + 24e3, 1.065)
    return {"cw_dbm": car, "lo_dbm": lo, "image_dbm": im, "lo_dbc": lo - car, "image_dbc": im - car, "floor_dbm_4k": floor,
            "overload": ov}


_REF = {"ref": 10.0}


def ref_for(fsu):
    return _REF["ref"]


def check_input(res, pad):
    """Stop rule: FSU input level (reading minus the pad offset) above MAX_FSU_INPUT_DBM."""
    if res["cw_dbm"] - pad > MAX_FSU_INPUT_DBM:
        raise RuntimeError(f"FSU input {res['cw_dbm'] - pad:.1f} dBm above {MAX_FSU_INPUT_DBM} dBm: stopped")


def step_power(fsu, radio, a, res):
    rows = []
    with Streaming(radio, blocks=cw(a.cw_dbfs)):
        for amp in (False, True):
            for vga in range(0, 48):
                radio.set_gain(vga, amp)
                time.sleep(0.2)
                r = cw_levels(fsu, a.att)
                check_input(r, a.att_pad)
                if r["overload"]["rf"] or r["overload"]["if"]:
                    _REF["ref"] += 10.0
                    r = cw_levels(fsu, a.att)
                _REF["ref"] = max(_REF["ref"], r["cw_dbm"] + 5.0)
                rows.append({"vga": vga, "amp": amp, "cw_dbfs": a.cw_dbfs} | {k: v for k, v in r.items() if k != "overload"}
                            | {"overload": r["overload"]["raw"], "ref_dbm": _REF["ref"]})
                print(f"amp {int(amp)} vga {vga:2d}: {r['cw_dbm']:7.2f} dBm, LO {r['lo_dbc']:6.1f} dBc, image {r['image_dbc']:6.1f} dBc",
                      flush=True)
        radio.mute()
    res["power"] = rows
    TABLE.write_text(json.dumps({"created": utc_now(), "device": "HackRF One clone (TCXO)", "freq_hz": FC,
                                 "port": "HackRF RF connector (FSU reading + %g dB pad, cable loss not included)" % a.att_pad,
                                 "waveform": f"CW at fc + 10 kHz, {a.cw_dbfs:g} dBFS (block rate {FS:g} S/s, interpolated by {a.interp})",
                                 "rows": [{k: r[k] for k in ("vga", "amp", "cw_dbm", "lo_dbc", "image_dbc")} for r in rows]}, indent=1))


REF_MARGIN_DB = 10.0
MAX_RMS_DBFS = -7.5  # 64-QAM peak-to-mean 7.3 dB: the highest RMS level without clipping the 8-bit DAC


def settings_for(target_dbm, cw_dbfs, rms_dbfs=-12.0, max_rms=MAX_RMS_DBFS):
    """Lowest VGA (AMP off first, then on) whose CW power at cw_dbfs, moved to rms_dbfs, reaches the target; the digital
    level is then lowered by the excess. If no gain reaches it at rms_dbfs, the highest gain with the digital level raised up to
    max_rms. Returns (vga, amp, rms_dbfs, expected dBm)."""
    rows = json.loads(TABLE.read_text())["rows"]
    for amp in (False, True):
        for r in sorted((r for r in rows if r["amp"] == amp), key=lambda r: r["vga"]):
            p = r["cw_dbm"] + rms_dbfs - cw_dbfs
            if p >= target_dbm:
                return r["vga"], amp, rms_dbfs - (p - target_dbm), target_dbm
    best = max(rows, key=lambda r: r["cw_dbm"])
    rms = min(max_rms, rms_dbfs + target_dbm - (best["cw_dbm"] + rms_dbfs - cw_dbfs))
    return best["vga"], best["amp"], rms, best["cw_dbm"] + rms - cw_dbfs


def step_level(fsu, radio, a, res):
    out = {}
    for name, target in (("m10", -10.0), ("p0", 0.0)):
        vga, amp, _, _ = settings_for(target, a.cw_dbfs)
        rows = []
        for dbfs in range(-40, 1, 2):
            radio.set_gain(vga, amp)
            with Streaming(radio, blocks=cw(float(dbfs)), settle=1.0):
                r = cw_levels(fsu, a.att)
            check_input(r, a.att_pad)
            rows.append({"dbfs": dbfs} | {k: v for k, v in r.items() if k != "overload"} | {"overload": r["overload"]["raw"]})
            print(f"{name} vga {vga} amp {int(amp)} {dbfs:4d} dBFS: {r['cw_dbm']:7.2f} dBm, LO {r['lo_dbm']:7.1f} dBm, "
                  f"image {r['image_dbc']:6.1f} dBc", flush=True)
        radio.mute()
        out[name] = {"vga": vga, "amp": amp, "rows": rows}
    res["level"] = out


def step_cw(fsu, radio, a, res):
    vga, amp, rms, exp = settings_for(0.0, a.cw_dbfs)
    radio.set_gain(vga, amp)
    out = {"vga": vga, "amp": amp, "dbfs": a.cw_dbfs}
    with Streaming(radio, blocks=cw(a.cw_dbfs)):
        fsu.setup(FC + CW_OFF, 100e3, 1e3, points=1001, detector="RMS", att=a.att, ref=ref_for(fsu))
        f_meas = fsu.count(resolution=0.1)
        out["counter_hz"] = f_meas
        out["offset_hz"] = f_meas - (FC + CW_OFF)
        out["offset_ppm"] = out["offset_hz"] / FC * 1e6
        print(f"counter {f_meas:.1f} Hz: {out['offset_hz']:+.1f} Hz = {out['offset_ppm']:+.3f} ppm", flush=True)
        for att in (a.att,):
            fsu.setup(FC + CW_OFF, T.SPAN, T.RBW, T.VBW, T.POINTS, "RMS", T.SWEEP_S, att=att, ref=ref_for(fsu), mode="WRIT", count=1)
            fsu.send("SENS:AVER:TYPE LIN")
            fr, y, ov = T.sweep_trace(fsu, a.avg)
            np.savetxt(a.out / f"cw_att{att:g}.csv", np.c_[fr - FC - CW_OFF, y], delimiter=",", header="offset_from_carrier_hz,dbm",
                       comments="", fmt=["%.1f", "%.2f"])
            car = band_power_dbm(fr, y, T.RBW, FC + CW_OFF - 2e3, FC + CW_OFF + 2e3)
            w = {}
            for o in (40e3, 60e3, 80e3, 120e3):
                lo = band_power_dbm(fr, y, T.RBW, FC + CW_OFF - o - 17e3, FC + CW_OFF - o + 17e3) - car
                hi = (band_power_dbm(fr, y, T.RBW, FC + CW_OFF + o - 17e3, FC + CW_OFF + o + 17e3) - car
                      if o + 17e3 < T.SPAN / 2 else None)
                w[f"{o / 1e3:g}"] = {"lower_dbc_34k": lo, "upper_dbc_34k": hi, "lower_dbc_hz": lo - 10 * np.log10(34e3)}
            out[f"att{att:g}"] = {"carrier_dbm": car, "w34": w, "overload": ov}
            print("cw skirt", round(car, 2), {k: round(v["lower_dbc_hz"], 1) for k, v in w.items()}, flush=True)
    radio.mute()
    res["cw"] = out


def points(a):
    pts = {}
    for name, target in (("m10", -10.0), ("p0", 0.0)):
        vga, amp, rms, exp = settings_for(target, a.cw_dbfs)
        pts[name] = {"vga": vga, "amp": amp, "rms_dbfs": rms, "expected_dbm": exp}
    rows = json.loads(TABLE.read_text())["rows"]
    best = max(rows, key=lambda r: r["cw_dbm"])
    pts["max"] = {"vga": best["vga"], "amp": best["amp"], "rms_dbfs": MAX_RMS_DBFS, "expected_dbm": best["cw_dbm"] + MAX_RMS_DBFS - a.cw_dbfs}
    return pts


def spectrum_point(fsu, a, tag, ch_dbm):
    """Ungated windows and the ACP function (without noise correction: the HackRF skirt is far above the FSU floor, and NCOR ON
    took the instrument past the VISA timeout) at one operating point."""
    # reference level 10 dB above the channel power (64-QAM peak-to-mean 7.3 dB plus margin), raised further only on overload;
    # starting below the channel power (bench.tx_spectrum_fsu) overloads the IF on purpose during the search
    T.configure(fsu, a.att, ch_dbm + REF_MARGIN_DB, a.avg)
    ref, _ = T.fit_ref(fsu, ch_dbm + REF_MARGIN_DB)
    f, y, ov = T.sweep_trace(fsu, a.avg)
    T.save_trace(a.out / f"{tag}_att{a.att:g}_ungated.csv", f, y)
    acp = T.acp(fsu, a.avg, False)
    r = {"att_db": a.att, "ref_dbm": ref, "ungated": T.windows(f, y) | {"overload": ov}, "acp": {"ncor_off": acp | {"overload": fsu.overload()}},
         "settings": fsu.settings()}
    if ov["rf"] or ov["if"] or ov["trace"] or r["acp"]["ncor_off"]["overload"]["raw"]:
        print(f"WARNING {tag}: overload during the measurement {ov} / {r['acp']['ncor_off']['overload']}", flush=True)
    print(tag, "w34:", {k: round(min(v.values()), 1) for k, v in r["ungated"]["w34"].items()}, "acp", r["acp"]["ncor_off"], flush=True)
    return r


def step_spectrum(fsu, radio, a, res):
    fsu.offset_for = lambda f: a.att_pad
    out = {"points": points(a)}
    for name, p in out["points"].items():
        x = ladder(p["rms_dbfs"])
        radio.set_gain(p["vga"], p["amp"])
        with Streaming(radio, x):
            out[name] = spectrum_point(fsu, a, f"ladder_{name}", p["expected_dbm"])
        radio.mute()
    out["floor"] = spectrum_point(fsu, a, "floor", out["points"]["p0"]["expected_dbm"])
    res["spectrum"] = out


def step_spurious(fsu, radio, a, res):
    S.segment_offset = lambda lo, hi: a.att_pad
    (a.out / "traces").mkdir(exist_ok=True)
    pts = points(a)
    out = {}
    for mode, p in (("transmit_p0", pts["p0"]), ("transmit_max", pts["max"]), ("standby", None)):
        smode = "transmit" if p else "standby"
        if p:
            radio.set_gain(p["vga"], p["amp"])
            ctx = Streaming(radio, ladder(p["rms_dbfs"], modulation="64-QAM"))
        else:
            radio.mute()
            ctx = None
        try:
            if ctx:
                ctx.__enter__()
            spurs, segs, dec = S.sweep(fsu, smode, a.att, a.out / "traces")
            tg = {}
            for fs in (FS, FS * a.interp):
                S.FS = fs
                tg |= {f"{k}@{fs / 1e3:g}k": v for k, v in S.targeted(fsu, smode, a.att).items()
                       if k.startswith("fc") or fs == FS}
            lv = S.levels(fsu, a.att) if p else None
        finally:
            if ctx:
                ctx.__exit__(None, None, None)
            radio.mute()
        with open(a.out / f"trace_{mode}.csv", "w", newline="") as fh:
            csv.writer(fh).writerows([("bin_start_hz", "max_dbm"), *dec])
        S.plot(smode, dec, spurs, a.out, f"HackRF, {mode}" + (f", VGA {p['vga']} AMP {int(p['amp'])}" if p else ""))
        (a.out / f"spurious_{smode}.png").rename(a.out / f"spurious_{mode}.png")
        worst = min([x["margin_db"] for x in spurs if not x["carrier_skirt"]] + [t["margin_db"] for t in tg.values()])
        out[mode] = {"point": p, "segments": segs, "targeted": tg, "spurs": spurs, "levels": lv, "worst_margin_db": worst}
        print(mode, "worst margin", round(worst, 1), {k: round(v["dbm"], 1) for k, v in tg.items()}, flush=True)
    res["spurious"] = out


def free_run(fsu):
    """No gate, immediate trigger, no power function: a gated IF-power trigger left behind by an aborted session never fires behind
    the 38 dB pad, and every later sweep then waits forever (seen 2026-10-30, display UNCAL)."""
    for c in ("ABOR", "SWE:EGAT OFF", "TRIG:SOUR IMM", "CALC:MARK:FUNC:POW OFF", "SENS:POW:NCOR OFF"):
        fsu.inst.write(c)
    fsu.query("*OPC?")


STEPS = {"power": step_power, "level": step_level, "cw": step_cw, "spectrum": step_spectrum, "spurious": step_spurious}


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.hackrf_tx_fsu", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--steps", default="power,level,cw,spectrum,spurious")
    p.add_argument("--att", type=float, default=20.0, help="FSU input attenuation (20 dB at first contact, CLAUDE.md; at least 10)")
    p.add_argument("--att-pad", type=float, default=38.0, help="attenuator between HackRF and FSU, dB (level offset)")
    p.add_argument("--cw-dbfs", type=float, default=-6.0, help="digital CW level of the power table")
    p.add_argument("--avg", type=int, default=30)
    p.add_argument("--interp", type=int, default=INTERP, help="device rate = 226.4 kS/s x interp")
    p.add_argument("--out", type=Path)
    p.add_argument("--ip", default="192.168.10.10")
    a = p.parse_args(argv)
    if a.att < 10:
        p.error("--att: at least 10 dB")
    a.out = a.out or RESULTS / f"hackrf_tx_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    a.out.mkdir(parents=True, exist_ok=True)
    res = {"start": utc_now(), "args": {k: str(v) for k, v in vars(a).items()}, "software": software_versions(),
           "cabling": f"HackRF -> {a.att_pad:g} dB attenuator -> FSU (direct, no switch); readings at the HackRF port"}
    fsu = FSU(a.ip)
    fsu.inst.clear()  # device clear: a timed-out earlier session can leave the instrument unresponsive
    fsu.send("*CLS")  # and its error queue filled (T.err() checks it)
    free_run(fsu)
    res["fsu"] = fsu.idn
    fsu.offset_for = lambda f: a.att_pad
    fsu.safe_input(a.att)
    radio = HackRfTx()
    path = a.out / "results.json"
    if path.exists():
        res = json.loads(path.read_text()) | {"resumed": utc_now()}
    try:
        radio.configure(FS, FC, 0, False, interp=a.interp)
        res["radio"] = radio.info()
        for s in a.steps.split(","):
            STEPS[s](fsu, radio, a, res)
            path.write_text(json.dumps(res, indent=1, default=str))
    finally:
        radio.close()
        free_run(fsu)
        fsu.safe_input()
        fsu.send("DISP:TRAC:Y:RLEV:OFFS 0dB")
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        path.write_text(json.dumps(res, indent=1, default=str))
    print("results in", a.out)
    return a.out


if __name__ == "__main__":
    main()
