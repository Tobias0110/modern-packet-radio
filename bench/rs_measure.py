# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Conducted bench sweep: LimeSDR Mini v2 TX directly into the R&S FSU26 (task 0003).

    python3 -m bench.rs_measure [--steps idle,dcnull,cw,wave,freq,spur] [--calibration driver,off,explicit,stored]

Steps
    idle    radio configured, no stream, FSU max hold: what the TX chain emits by itself (LO leakage)
    dcnull  null the LO leakage with the TX DC offset (closed loop on the FSU) at NULL_GAINS and write the
            correction table bench/lime_tx_correction.json used by calibration mode 'stored'
    cw      CW at fc + cw_offset, -12 dBFS, gain stepped from the lowest setting: tone, LO leakage (fc) and image
            (fc - cw_offset) versus gain, once per calibration mode (sounder.lime: driver = driver calibrates at
            every stream start; off; explicit = CALIBRATE_TX once at gain 40; stored = nulled DC offset).
            Each mode runs in its own device session.
    wave  sounder waveform (QPSK/16/64-QAM): channel power in 34 kHz, 99 % bandwidth, ACP in 20-40 kHz and in
          the band next to the 40 kHz channel, computed from an RMS trace and cross-checked with the FSU OBW function
    freq    CW frequency error against the FSU (marker counter, 1 Hz resolution)
    spur    CW, 100 MHz - 1 GHz overview plus a zoom on every LO harmonic n*fc (n = 2..6)

Output: bench/results/<UTC>/ with results.json, CSV per step and PNG plots. Conducted only: no antenna.
The bench switch is set to `fsu` for the run and back to `term` at the end (`--no-switch` for a direct cable); readings are
corrected for the measured switch insertion loss with the FSU reference-level offset (`--uncorrected` to skip).
Stops a gain sweep when the tone exceeds MAX_DBM or the FSU reports overload.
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
from sounder.lime import CORRECTION_FILE as CORRECTION, LimeTx
from sounder.pulse import cw_blocks, sounder_blocks
from sounder.sigmf import software_versions, utc_now

from .fsu import FSU, band_power_dbm, obw_hz
from .switch import Switch, loss_db

FC = C.CENTER_FREQ
FS = C.SYMBOL_RATE * C.SPS
CW_OFFSET = 10e3
RMS_DBFS = -12.0
MAX_DBM = 12.0  # Lime maximum is about 10 dBm; FSU input rated 30 dBm
GAINS = np.arange(-12, 65, 4.0)
# DC nulls: one for the PAD-only range (gain <= 52, IAMP 0 dB), separate ones where IAMP adds gain
NULL_GAINS = ((40.0, 52.0), (56.0, 58.0), (60.0, 62.0), (64.0, 64.0))  # (null at, valid up to)
RESULTS = Path(__file__).resolve().parent / "results"


class Streaming:
    """Context manager: stream blocks in a background thread until the block exits."""

    def __init__(self, radio, blocks, settle=1.0):
        self.radio, self.blocks, self.settle = radio, blocks, settle
        self.stop = threading.Event()
        self.stats = None

    def __enter__(self):
        def run():
            self.stats = self.radio.transmit(self.blocks, 1e9, stop=self.stop.is_set)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        time.sleep(self.settle)
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(10)


def level_at(f, y, freq, tol):
    sel = np.abs(f - freq) <= tol
    return float(y[sel].max())


def open_radio(gain=None, calibration="stored"):
    r = LimeTx(calibration=calibration)
    r.configure(FS, FC, gain=gain)
    return r


def null_dc(radio, fsu, z0=0j, a=0.1, iterations=6, verbose=False):
    """Closed-loop LO null: LO power P(w) = |k|^2 |w - z|^2 for DC offset w; four probes per iteration
    (w, w +- a, w + ja) give |k|^2 and the optimum z. A step is kept only if the LO drops; w stays within
    the register range +-1. Needs a running CW stream and the cw FSU setup."""
    d, tx, ch = radio.dev, radio.TX, radio.ch
    clamp = lambda w: complex(np.clip(w.real, -1, 1), np.clip(w.imag, -1, 1))  # noqa: E731

    def p(w):
        d.setDCOffset(tx, ch, w)
        time.sleep(0.3)
        return 10 ** (cw_measure(fsu)["lo_dbm"] / 10)

    z = complex(z0)  # a start near the optimum avoids the large first step that sometimes went astray
    pz = p(z)
    for _ in range(iterations):
        p1, p3, p2 = p(clamp(z + a)), p(clamp(z - a)), p(clamp(z + 1j * a))
        k2 = (p1 + p3 - 2 * pz) / (2 * a * a)
        if k2 <= 0:
            a *= 2
            continue
        dz = complex(-(p1 - pz - k2 * a * a) / (2 * a * k2), -(p2 - pz - k2 * a * a) / (2 * a * k2))
        for scale in (1, 0.5, 0.25):
            zn = clamp(z + scale * dz)
            pn = p(zn)
            if pn < pz:
                z, pz = zn, pn
                break
        if verbose:
            print(f"  w {z:.4f}  LO {10 * np.log10(pz):.1f} dBm  probes {[round(10 * np.log10(v), 1) for v in (p1, p3, p2)]}"
                  f"  k2 {k2:.3g}  dz {dz:.4f}", flush=True)
        a = float(np.clip(abs(dz) / 2, 0.005, 0.2))
    d.setDCOffset(tx, ch, z)
    time.sleep(0.3)
    return z, cw_measure(fsu)


def step_dcnull(fsu, out):
    fsu.setup(FC, 50e3, 300, points=1251, detector="POS")
    radio = open_radio(calibration="off")
    entries = []
    old = json.loads(CORRECTION.read_text()) if CORRECTION.exists() else {}
    start = {e["null_gain"]: complex(*e["dc"]) for s in old.get(radio.serial, []) if abs(s["freq_hz"] - FC) <= 1
             for e in s["entries"] if e.get("lo_dbc", 0) <= -35}
    z_prev = 0j
    try:
        for g, gmax in NULL_GAINS:
            radio.set_gain(g)  # before the stream starts: nulls taken after a gain change mid-stream were unreliable
            for attempt in range(2):
                with Streaming(radio, cw_blocks(FS, CW_OFFSET, RMS_DBFS)):
                    z, m = null_dc(radio, fsu, z0=start.get(g, z_prev) if attempt == 0 else 0j)
                e = {"null_gain": g, "gain_max": gmax, "dc": [z.real, z.imag],
                     "lo_dbc": m["lo_dbm"] - m["tone_dbm"], "image_dbc": m["image_dbm"] - m["tone_dbm"]}
                print(f"DC null at gain {g}: w = {z:.4f}, LO {e['lo_dbc']:.1f} dBc", flush=True)
                if e["lo_dbc"] <= -35:
                    break
            else:
                raise RuntimeError(f"DC null at gain {g} reached only {e['lo_dbc']:.1f} dBc; table not written")
            entries.append(e)
            z_prev = z
        serial = radio.serial
    finally:
        radio.close()
    table = json.loads(CORRECTION.read_text()) if CORRECTION.exists() else {}
    sets = [s for s in table.get(serial, []) if abs(s["freq_hz"] - FC) > 1]
    table[serial] = sets + [{"freq_hz": FC, "measured": utc_now(), "rms_dbfs": RMS_DBFS, "entries": entries}]
    CORRECTION.write_text(json.dumps(table, indent=1) + "\n")
    return {"serial": serial, "entries": entries}


def step_idle(fsu, out):
    fsu.setup(FC, 2e6, 1e3, points=2501, detector="POS", mode="MAXH")
    fsu.continuous()
    res = {}
    for name in ("before_open", "configured_lowest_gain"):
        if name == "configured_lowest_gain":
            radio = open_radio(calibration="off")
        fsu.restart_maxhold()
        time.sleep(10)
        f, y = fsu.trace()
        res[name] = {"max_dbm": float(y.max()), "max_offset_hz": float(f[np.argmax(y)] - FC),
                     "at_fc_dbm": level_at(f, y, FC, 2e3), "median_dbm": float(np.median(y))}
        save_csv(out / f"idle_{name}.csv", ["freq_hz", "dbm"], zip(f, y))
    res["radio"] = radio.info()
    radio.close()
    return res


def cw_measure(fsu):
    fsu.single()
    f, y = fsu.trace()
    return {"tone_dbm": level_at(f, y, FC + CW_OFFSET, 300), "lo_dbm": level_at(f, y, FC, 300),
            "image_dbm": level_at(f, y, FC - CW_OFFSET, 300), "floor_dbm": float(np.median(y)),
            "overload": fsu.overload()["raw"]}


def step_cw(fsu, out, variants, gains=GAINS):
    fsu.setup(FC, 50e3, 300, points=1251, detector="POS")
    rows, logs = [], {}
    for variant in variants:
        radio = open_radio(calibration=variant)
        n_log = len(radio.driver_log())
        try:
            for g in gains:
                radio.set_gain(float(g))
                cal = radio.calibration
                with Streaming(radio, cw_blocks(FS, CW_OFFSET, RMS_DBFS)):
                    m = cw_measure(fsu)
                row = {"variant": variant, "gain_set": float(g), "gain": radio.dev.getGain(radio.TX, radio.ch),
                       **{f"gain_{k}": radio.dev.getGain(radio.TX, radio.ch, k) for k in radio.dev.listGains(radio.TX, radio.ch)},
                       **m, "lo_dbc": m["lo_dbm"] - m["tone_dbm"], "image_dbc": m["image_dbm"] - m["tone_dbm"],
                       "calibration": cal}
                rows.append(row)
                print(f"{variant:8s} gain {g:5.1f}: tone {m['tone_dbm']:6.1f} dBm  LO {row['lo_dbc']:6.1f} dBc  "
                      f"image {row['image_dbc']:6.1f} dBc  {cal}", flush=True)
                if m["tone_dbm"] > MAX_DBM or m["overload"]:
                    print("stop: level limit or overload")
                    break
        finally:
            logs[variant] = radio.driver_log()[n_log:]
            radio.close()
            del radio
    save_rows(out / "cw_gain_sweep.csv", rows)
    return {"rows": rows, "driver_log": logs}


def step_wave(fsu, out, gains, calibration):
    """Waveform per gain and constellation: RMS trace, span 200 kHz, RBW 300 Hz, 20 averaged sweeps.
    ACP windows are 20 kHz wide; 'floor_80_100k_dbc' is the same width far out, i.e. the analyzer floor
    the ACP figures cannot go below. Spectral regrowth shows as ACP rising above that floor with gain."""
    rbw = 300.0
    fsu.setup(FC, 200e3, rbw, points=2501, detector="RMS", mode="AVER", count=20)
    res = {}
    for gain in gains:
        radio = open_radio(gain, calibration)
        r = res[f"gain_{gain:g}"] = {"gain": gain, "calibration": radio.calibration}
        try:
            for mod in C.MODULATIONS:
                cfg = C.FrameConfig(modulation=mod)
                with Streaming(radio, sounder_blocks(cfg, RMS_DBFS)):
                    fsu.single()
                    f, y = fsu.trace()
                    fsu.send("SENS:POW:BWID 99PCT")
                    fsu.send("CALC:MARK:FUNC:POW:SEL OBW")
                    fsu.single()
                    fsu_obw = float(fsu.query("CALC:MARK:FUNC:POW:RES? OBW"))
                    fsu.send("CALC:MARK:FUNC:POW OFF")
                    ovl = fsu.overload()["raw"]
                # FSU Gaussian RBW filters: noise bandwidth about 1.065 x RBW
                ch = band_power_dbm(f, y, rbw, FC - 17e3, FC + 17e3, 1.065)
                p = lambda lo, hi: band_power_dbm(f, y, rbw, FC + lo, FC + hi, 1.065) - ch  # noqa: E731
                sel = np.abs(f - FC) <= 40e3
                r[mod] = {"channel_power_dbm": ch, "obw99_hz": obw_hz(f[sel], y[sel]), "fsu_obw99_hz": fsu_obw,
                          "acp_20_40k_lower_dbc": p(-40e3, -20e3), "acp_20_40k_upper_dbc": p(20e3, 40e3),
                          "acp_40_60k_lower_dbc": p(-60e3, -40e3), "acp_40_60k_upper_dbc": p(40e3, 60e3),
                          "floor_80_100k_dbc": max(p(-100e3, -80e3), p(80e3, 100e3)), "overload": ovl}
                save_csv(out / f"wave_g{gain:g}_{mod}.csv", ["freq_hz", "dbm"], zip(f, y))
                print(f"gain {gain:g}", mod, {k: round(v, 1) for k, v in r[mod].items()}, flush=True)
            r["radio"] = radio.info()
        finally:
            radio.close()
    return res


def step_spur(fsu, out, gain):
    """Overview 100 MHz - 1 GHz, then a zoom on every LO harmonic n*fc (n = 2..6). A quadrature mixer driven by a
    square LO puts signal replicas at n*f_LO -+ f_bb (3rd at 3 f_LO - f_bb, 5th at 5 f_LO + f_bb), not at n*f_tone;
    the zoom reports the strongest line within +-20 kHz of n*fc."""
    tone = FC + CW_OFFSET
    radio = open_radio(gain)
    zoom = {}
    try:
        with Streaming(radio, cw_blocks(FS, CW_OFFSET, RMS_DBFS)):
            fsu.setup(550e6, 900e6, 100e3, points=9001, detector="POS", mode="MAXH", count=5)
            fsu.single()
            f, y = fsu.trace()
            for n in range(1, 7):
                fsu.setup(n * FC, 100e3, 300, points=1251, detector="POS")
                fsu.single()
                fz, yz = fsu.trace()
                sel = np.abs(fz - n * FC) <= 20e3
                i = np.argmax(np.where(sel, yz, -999))
                zoom[n] = {"freq_hz": float(fz[i]), "offset_from_n_fc_hz": float(fz[i] - n * FC), "dbm": float(yz[i]),
                           "floor_dbm": float(np.median(yz))}
                save_csv(out / f"spur_zoom_{n}fc.csv", ["freq_hz", "dbm"], zip(fz, yz))
    finally:
        radio.close()
    save_csv(out / "spur_100M_1G.csv", ["freq_hz", "dbm"], zip(f, y))
    carrier = zoom[1]["dbm"]
    for n in zoom:
        zoom[n]["dbc"] = zoom[n]["dbm"] - carrier
        print(f"n={n}: {zoom[n]['dbm']:6.1f} dBm ({zoom[n]['dbc']:6.1f} dBc) at n*fc {zoom[n]['offset_from_n_fc_hz'] / 1e3:+.1f} kHz",
              flush=True)
    mask = np.ones_like(f, bool)
    for n in range(1, 7):
        mask &= np.abs(f - n * FC) > 500e3
    idx = np.argsort(y[mask])[::-1][:10]
    spurs = [{"freq_hz": float(f[mask][i]), "dbc": float(y[mask][i] - carrier)} for i in idx]
    return {"gain": gain, "tone_hz": tone, "carrier_dbm": carrier, "lo_harmonics": zoom,
            "largest_other_dbc_overview": spurs, "overview_floor_dbm": float(np.median(y))}


def step_freq(fsu, out, gain=40.0, repeats=5):
    """Frequency error of the Lime (internal reference) against the FSU (internal reference, aging 1e-7/year):
    marker counter at 1 Hz resolution on the CW tone; expected = fc + cw_offset (+ the PLL's reported rounding)."""
    radio = open_radio(gain)
    expected = radio.dev.getFrequency(radio.TX, radio.ch) + CW_OFFSET
    try:
        with Streaming(radio, cw_blocks(FS, CW_OFFSET, RMS_DBFS)):
            fsu.setup(FC + CW_OFFSET, 20e3, 100, points=1251, detector="POS")
            counts = [fsu.count(1) for _ in range(repeats)]
    finally:
        radio.close()
    err = np.array(counts) - expected
    res = {"expected_hz": expected, "counted_hz": counts, "error_hz_mean": float(err.mean()),
           "error_hz_std": float(err.std()), "error_ppm": float(err.mean() / expected * 1e6),
           "fsu_reference": fsu.query("SENS:ROSC:SOUR?")}
    print(f"frequency error {res['error_hz_mean']:+.1f} Hz ({res['error_ppm']:+.3f} ppm), spread {res['error_hz_std']:.1f} Hz")
    return res


def save_csv(path, header, rows):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def save_rows(path, rows):
    if rows:
        save_csv(path, list(rows[0]), [list(r.values()) for r in rows])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--steps", default="idle,dcnull,cw,wave,freq,spur")
    p.add_argument("--calibration", default="driver,off,explicit,stored", help="cw step: calibration modes")
    p.add_argument("--wave-gains", default="40,52,60,64", help="gains for the waveform step (spectral regrowth)")
    p.add_argument("--wave-calibration", default="stored")
    p.add_argument("--spur-gain", type=float, default=40.0)
    p.add_argument("--ip", default="192.168.10.10")
    p.add_argument("--freq", type=float, default=C.CENTER_FREQ, help="centre frequency (LO), Hz")
    p.add_argument("--no-switch", action="store_true", help="Lime connected directly to the FSU (no bench switch)")
    p.add_argument("--uncorrected", action="store_true", help="do not add the switch insertion loss to the readings")
    a = p.parse_args(argv)
    global FC
    FC = a.freq
    out = RESULTS / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True)
    fsu = FSU(a.ip)
    res = {"start": utc_now(), "fsu": fsu.idn, "software": software_versions(), "fc": FC, "fs": FS,
           "cw_offset": CW_OFFSET, "rms_dbfs": RMS_DBFS}
    steps = a.steps.split(",")
    sw = None
    if a.no_switch:
        res["path"] = "direct"
    else:
        sw = Switch()
        # no Lime is configured yet in this process and every step closes its radio (TX port NONE)
        res["path"] = sw.select("fsu", mute=lambda: None)
        corrected = not a.uncorrected and loss_db("fsu", FC) is not None
        if corrected:
            fsu.offset_for = lambda f: loss_db("fsu", f)
        res["switch_loss_corrected"] = corrected
        res["switch_loss_db_at_fc"] = loss_db("fsu", FC)
    try:
        if "idle" in steps:
            res["idle"] = step_idle(fsu, out)
        if "dcnull" in steps:
            res["dcnull"] = step_dcnull(fsu, out)
        if "cw" in steps:
            res["cw"] = step_cw(fsu, out, a.calibration.split(","))
        if "wave" in steps:
            res["wave"] = step_wave(fsu, out, [float(g) for g in a.wave_gains.split(",")], a.wave_calibration)
        if "freq" in steps:
            res["freq"] = step_freq(fsu, out)
        if "spur" in steps:
            res["spur"] = step_spur(fsu, out, a.spur_gain)
        res["fsu_settings_last"] = fsu.settings()
    finally:
        if sw:
            sw.close()
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        (out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    print("results in", out)
    return out


if __name__ == "__main__":
    main()
