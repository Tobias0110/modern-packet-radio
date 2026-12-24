# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0055: ENI 406L power amplifier on the conducted bench (no antenna, no switch).

    python3 -m bench.pa_eni406l idle                       amplifier idle output, Lime not opened (FSU only)
    python3 -m bench.pa_eni406l cw [--gain 50] [--start -45] [--stop-dbm 35]
                                                           CW drive ladder: gain and compression
    python3 -m bench.pa_eni406l wave [--gain 56] [--mods 64qam,qpsk]
                                                           v1 sounder waveform ladder: channel power, adjacent channels (+-40 / 80 kHz)
    python3 -m bench.pa_eni406l spur --means 15,21,27 [--gain 56]
                                                           spurious sweep of task 0005 (bench.spurious) at three mean output levels
    python3 -m bench.pa_eni406l decode --transmit --conducted [--rx-gain 40]
                                                           test 1: v1 ladder (11 modes, 28.3 ksym/s, 250 B) through the amplifier and
                                                           88 dB into the Lime RX (sounder.loopback --no-switch), decoded with analysis.rx_v1
Chain (owner wires): Lime TX -> Homemade1 -> ENI 406L -> 2 m low-pass -> 6 dB (12 W) -> 6 dB (12 W) -> 10 dB (10 W) -> 6 dB (1 W pads)
-> FSU. --chain-db (28, nominal, +-1.5 dB) is the FSU level offset, so readings refer to the amplifier output (after the low-pass,
whose loss is unknown and taken as 0 dB).

Safety (task 0055): the Lime opens at its lowest gain (LimeTx), is muted (lowest gain, port NONE) except while a step is measured,
and the stream runs before the unmute: a configured but idle Lime emits its LO (-16.5 dBm at gain 30, test plan) which the amplifier
would raise by 40 dB. The drive ladder changes only the digital level of the tone (exact steps) at a fixed Lime gain, at most 3 dB
per step and 1 dB above --fine-dbm; predicted output = last measured + step; stop when the prediction exceeds --stop-dbm (+35 dBm
peak), when the gain has dropped by 1 dB from the small-signal gain (largest gain of the steps with a clean tone, LO residual < -20 dBc), at an FSU overload, or when
the estimated amplifier input would exceed +5 dBm (rated +13 dBm). Duty: a step is on for about 2 s and off for 3 times as long
(25 %). Amplifier input = Lime power from bench/operating_point_direct.json (Homemade1 output, sounder at -12 dBFS RMS; a tone of the
same RMS has the same power) + (level + 12 dB). Output in bench/results/pa_eni406l_<date>/.
"""
import argparse
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder.sigmf import software_versions, utc_now

from . import operating_point as OP
from .fsu import FSU, band_power_dbm

FC = C.CENTER_FREQ
FS = C.SYMBOL_RATE * C.SPS
CW_OFFSET = 10e3
RESULTS = Path(__file__).resolve().parent / "results"
MAX_INPUT_DBM = 5.0  # refuse a step whose estimated amplifier input is above this (rated maximum +13 dBm)
MAX_LEVEL_DBFS = -6.0
OUT_DATE = "20261106"  # task 0057: one folder for the checks


def out_dir():
    d = RESULTS / ("pa_eni406l_" + (OUT_DATE or datetime.now(timezone.utc).strftime('%Y%m%d')))
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(name, res):
    p = out_dir() / name
    p.write_text(json.dumps(res, indent=1, default=str))
    print("written", p)


def lime_dbm_at(gain, table=None):
    """Lime power at the Homemade1 output for gain at -12 dBFS RMS (direct table, nearest measured gain)."""
    t = table or OP.load_table(OP.DIRECT_TABLE)
    rows = [r for r in t["rows"] if r["modulation"] == "qpsk"]
    r = min(rows, key=lambda r: abs(r["gain_set"] - gain))
    if abs(r["gain_set"] - gain) > 0.01:
        raise ValueError(f"gain {gain} not in the direct table (2 dB steps)")
    return r["antenna_dbm"], t["measured"]


class Tone:
    """Phase-continuous tone whose level can change while streaming."""

    def __init__(self, level_dbfs):
        self.a = 10 ** (level_dbfs / 20)

    def set(self, level_dbfs):
        self.a = 10 ** (level_dbfs / 20)

    def blocks(self, block=8192):
        n0 = 0
        while True:
            n = n0 + np.arange(block)
            yield None, self.a * np.exp(2j * np.pi * CW_OFFSET * n / FS)
            n0 += block


def idle(a):
    fsu = FSU(a.ip)
    res = {"start": utc_now(), "fsu": fsu.idn, "chain_db": a.chain_db, "lime": "not opened (TX off)", "software": software_versions()}
    try:
        # (1) oscillation check at 20 dB attenuation, 9 kHz - 1 GHz
        fsu.setup(500e6, 1e9, 100e3, points=10001, detector="RMS", att=20, ref=10, level_offset=a.chain_db, count=3, mode="AVER")
        fsu.send("FREQ:STAR 9000")
        fsu.send("FREQ:STOP 1000000000")
        fsu.single()
        f, y = fsu.trace()
        sel = f >= 1e6  # below about 1 MHz the 100 kHz RBW shows the FSU's own LO feedthrough at 0 Hz
        i = int(np.flatnonzero(sel)[np.argmax(y[sel])])
        res["wide"] = {"att": 20, "rbw": 100e3, "max_dbm": float(y[i]), "max_freq_hz": float(f[i]), "median_dbm": float(np.median(y)),
                       "max_below_1mhz_dbm": float(y[~sel].max()), "overload": fsu.overload()["raw"],
                       "top5": sorted(((float(y[k]), float(f[k])) for k in np.flatnonzero(sel)[np.argsort(y[sel])[-5:]]), reverse=True)}
        print(f"wide 9 kHz-1 GHz (amp output): max {y[i]:.1f} dBm at {f[i] / 1e6:.3f} MHz, median {np.median(y):.1f} dBm")
        if y[i] - a.chain_db > -40:
            res["stopped"] = "line above -40 dBm at the FSU input: no preamp step"
            return res
        # (2) noise density at the carrier with the FSU preamp (input is only noise here)
        out = {}
        for att, pre in ((10, False), (0, True)):
            fsu.setup(FC, 1e6, 10e3, points=1001, detector="RMS", att=att, ref=-20 + a.chain_db, level_offset=a.chain_db,
                      count=20, mode="AVER")
            if pre:
                fsu.send("INP:GAIN:STAT ON")
            fsu.single()
            f, y = fsu.trace()
            p = band_power_dbm(f, y, 10e3, FC - 400e3, FC + 400e3, 1.065)
            dens = p - 10 * np.log10(800e3)
            out[f"att{att}_pre{int(pre)}"] = {"dbm_per_hz_at_amp_output": float(dens), "dbm_in_100k": float(dens + 50),
                                              "fsu_input_dbm_per_hz": float(dens - a.chain_db), "max_dbm": float(y.max())}
            print(f"att {att} preamp {pre}: {dens:.1f} dBm/Hz at the amp output ({dens - a.chain_db:.1f} dBm/Hz at the FSU input), "
                  f"{dens + 50:.1f} dBm in 100 kHz")
        fsu.send("INP:GAIN:STAT OFF")
        res["noise"] = out
        res["expected_from_datasheet"] = "NF < 10 dB, gain 40 dB: about -124 dBm/Hz at the output (-74 dBm in 100 kHz)"
    finally:
        fsu.send("INP:GAIN:STAT OFF")
        fsu.safe_input()
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        save("idle.json", res)
    return res


def measure_tone(fsu):
    fsu.single()
    f, y = fsu.trace()
    tone = band_power_dbm(f, y, 1e3, FC + CW_OFFSET - 2e3, FC + CW_OFFSET + 2e3, 1.065)
    lo = band_power_dbm(f, y, 1e3, FC - 2e3, FC + 2e3, 1.065)
    img = band_power_dbm(f, y, 1e3, FC - CW_OFFSET - 2e3, FC - CW_OFFSET + 2e3, 1.065)
    return {"tone_dbm": float(tone), "lo_dbc": float(lo - tone), "image_dbc": float(img - tone), "overload": fsu.overload()["raw"]}


def cw(a):
    from sounder.lime import LimeTx
    lime_ref, measured = lime_dbm_at(a.gain)
    res = {"start": utc_now(), "chain_db": a.chain_db, "lime_gain": a.gain, "lime_dbm_at_m12dbfs": lime_ref, "lime_table": measured,
           "cw_offset_hz": CW_OFFSET, "stop_dbm": a.stop_dbm, "software": software_versions(), "steps": []}
    fsu = FSU(a.ip)
    res["fsu"] = fsu.idn
    fsu.setup(FC, 60e3, 1e3, points=601, detector="RMS", att=a.att, ref=a.stop_dbm + 5, level_offset=a.chain_db, count=3, mode="AVER")
    tone = Tone(a.start)
    radio = LimeTx()  # lowest gain first
    stop_ev = threading.Event()
    th = None
    try:
        radio.configure(FS, FC)  # lowest gain
        radio.mute()
        th = threading.Thread(target=lambda: res.__setitem__("stream", radio.transmit(tone.blocks(), 1e9, stop=stop_ev.is_set)), daemon=True)
        th.start()
        time.sleep(1.0)
        level, step, g0, last_out = a.start, a.step, None, None
        while True:
            pin = lime_ref + level + 12.0
            if pin > MAX_INPUT_DBM or level > MAX_LEVEL_DBFS:
                res["stopped"] = f"next input {pin:.1f} dBm / level {level:.1f} dBFS above the limit"
                break
            tone.set(level)
            time.sleep(0.2)
            t0 = time.time()
            radio.unmute(a.gain)
            time.sleep(0.3)
            m = measure_tone(fsu)
            radio.mute()
            on = time.time() - t0
            m |= {"level_dbfs": level, "pin_dbm": pin, "gain_db": m["tone_dbm"] - pin, "on_s": on}
            res["steps"].append(m)
            # small-signal gain: the largest gain of the steps where the tone is clean (Lime LO residual < -20 dBc); the first
            # three steps are NOT a reference (2026-11-05: the LO residual at -60..-48 dBFS falsified them by up to 7 dB)
            clean = [s["gain_db"] for s in res["steps"] if s["lo_dbc"] < -20]
            g0 = max(clean) if len(clean) >= 2 else None
            comp = None if g0 is None else g0 - m["gain_db"]
            print(f"level {level:6.1f} dBFS  in {pin:6.1f} dBm  out {m['tone_dbm']:6.2f} dBm  gain {m['gain_db']:5.2f} dB"
                  f"{'' if comp is None else f'  compression {comp:4.2f} dB'}  LO {m['lo_dbc']:.0f} dBc  img {m['image_dbc']:.0f} dBc"
                  f"  ovl {m['overload']}  on {on:.1f} s", flush=True)
            if m["overload"] & 0b10001101:
                res["stopped"] = f"FSU overload {m['overload']}"
                break
            if comp is not None and comp >= 1.0:
                res["stopped"] = f"compression {comp:.2f} dB"
                break
            last_out = m["tone_dbm"]
            step = a.step if last_out < a.fine_dbm else 1.0
            if last_out + step > a.stop_dbm:
                res["stopped"] = f"next step would give {last_out + step:.1f} dBm > {a.stop_dbm} dBm"
                break
            level += step
            time.sleep(3 * on)
        res["small_signal_gain_db"] = g0
    finally:
        try:
            radio.mute()
        finally:
            stop_ev.set()
            if th:
                th.join(10)
            radio.close()
            fsu.continuous()
            fsu.close()
            res["stop"] = utc_now()
            save(f"cw_gain{a.gain:g}_{datetime.now(timezone.utc).strftime('%H%M%S')}.json", res)
    print("stopped:", res.get("stopped"))
    return res


PAPR_DB = {"qpsk": 5.2, "16qam": 6.8, "64qam": 7.3}  # v1 waveform, alpha 0.2 (CLAUDE.md)


class Wave:
    """Sounder waveform (continuous frames) scaled by a level that can change while streaming."""

    def __init__(self, modulation, level_dbfs):
        from sounder.pulse import sounder_blocks
        self.src = sounder_blocks(C.FrameConfig(modulation=modulation), -12.0)
        self.set(level_dbfs)

    def set(self, level_dbfs):
        self.g = 10 ** ((level_dbfs + 12.0) / 20)

    def blocks(self):
        for tag, x in self.src:
            yield tag, self.g * x


class Session:
    """Lime opened at the lowest gain, muted, streaming `source` in the background; on() / off() around a measurement."""

    def __init__(self, source, gain):
        from sounder.lime import LimeTx
        self.gain, self.stop = gain, threading.Event()
        self.radio = LimeTx()
        self.radio.configure(FS, FC)
        self.radio.mute()
        self.stats = {}
        self.th = threading.Thread(target=lambda: self.stats.update(self.radio.transmit(source.blocks(), 1e9, stop=self.stop.is_set)),
                                   daemon=True)
        self.th.start()
        time.sleep(1.0)

    def on(self):
        self.t0 = time.time()
        self.radio.unmute(self.gain)
        time.sleep(0.3)

    def off(self, pause_factor=3.0):
        self.radio.mute()
        on = time.time() - self.t0
        return on, pause_factor * on

    def close(self):
        try:
            self.radio.mute()
        finally:
            self.stop.set()
            self.th.join(10)
            self.radio.close()


def acp(f, y, rbw=1e3):
    bp = lambda lo, hi: band_power_dbm(f, y, rbw, FC + lo, FC + hi, 1.065)  # noqa: E731
    ch = bp(-17e3, 17e3)
    out = {"channel_dbm": float(ch)}
    for k in (40e3, 80e3):
        out[f"adj{k / 1e3:g}_lo_dbc"] = float(bp(-k - 17e3, -k + 17e3) - ch)
        out[f"adj{k / 1e3:g}_hi_dbc"] = float(bp(k - 17e3, k + 17e3) - ch)
    return out


def wave(a):
    lime_ref, measured = lime_dbm_at(a.gain)
    res = {"start": utc_now(), "chain_db": a.chain_db, "lime_gain": a.gain, "lime_dbm_at_m12dbfs": lime_ref, "lime_table": measured,
           "stop_peak_dbm": a.stop_dbm, "papr_db": PAPR_DB, "software": software_versions(), "ladders": {}}
    fsu = FSU(a.ip)
    res["fsu"] = fsu.idn
    try:
        fsu.setup(FC, 300e3, 1e3, points=1251, detector="RMS", att=a.att, ref=a.stop_dbm + 5, level_offset=a.chain_db, count=10,
                  mode="AVER", vbw=3e3, sweep_time=0.2)
        for mod in a.mods.split(","):
            papr = PAPR_DB[mod]
            mean = a.wave_start
            src = Wave(mod, mean - 12.0 - lime_ref - 39.5)  # first level from the nominal gain; then from the measured gain
            ses = Session(src, a.gain)
            steps = []
            try:
                while True:
                    level = mean - lime_ref - 12.0 - (steps[-1]["gain_db"] if steps else 39.5)
                    pin = lime_ref + level + 12.0
                    if pin > MAX_INPUT_DBM:
                        res.setdefault("stopped", {})[mod] = "input limit"
                        break
                    src.set(level)
                    time.sleep(0.2)
                    ses.on()
                    fsu.single()
                    f, y = fsu.trace()
                    ovl = fsu.overload()["raw"]
                    on, pause = ses.off()
                    m = acp(f, y) | {"level_dbfs": level, "pin_dbm": pin, "overload": ovl, "on_s": on}
                    m["gain_db"] = m["channel_dbm"] - pin
                    m["peak_dbm_est"] = m["channel_dbm"] + papr
                    steps.append(m)
                    print(f"{mod:6s} in {pin:6.1f} dBm  mean {m['channel_dbm']:6.2f} dBm  peak~{m['peak_dbm_est']:5.1f}  gain {m['gain_db']:5.2f}"
                          f"  +-40k {m['adj40_lo_dbc']:6.1f}/{m['adj40_hi_dbc']:6.1f} dBc  +-80k {m['adj80_lo_dbc']:6.1f}/{m['adj80_hi_dbc']:6.1f}"
                          f"  ovl {ovl}  on {on:.1f} s", flush=True)
                    if ovl & 0b10001101:
                        res.setdefault("stopped", {})[mod] = f"overload {ovl}"
                        break
                    step = 3.0 if m["peak_dbm_est"] < a.fine_dbm else 1.0
                    if m["peak_dbm_est"] + step > a.stop_dbm:
                        res.setdefault("stopped", {})[mod] = f"next peak {m['peak_dbm_est'] + step:.1f} dBm > {a.stop_dbm}"
                        break
                    mean = m["channel_dbm"] + step
                    time.sleep(pause)
            finally:
                ses.close()
                res["ladders"][mod] = steps
            time.sleep(5)
        # analyzer floor (TX not opened): what the FSU shows without drive in the same setting
        fsu.single()
        f, y = fsu.trace()
        res["floor"] = acp(f, y)
    finally:
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        save(f"wave_gain{a.gain:g}_{datetime.now(timezone.utc).strftime('%H%M%S')}.json", res)
    return res


def spur(a):
    """bench.spurious sweep and targeted readings with the chain offset instead of the switch loss, in chunks of at most 30 s."""
    from . import spurious as SP
    SP.segment_offset = lambda lo, hi: a.chain_db
    lime_ref, measured = lime_dbm_at(a.gain)
    res = {"start": utc_now(), "chain_db": a.chain_db, "lime_gain": a.gain, "lime_dbm_at_m12dbfs": lime_ref, "lime_table": measured,
           "modulation": a.spur_mod, "limit": "EN 301 783 Table 6: -13 dBm absolute above 30 MHz (PEP up to 500 W); uncertainty 4 dB",
           "software": software_versions(), "levels": {}}
    fsu = FSU(a.ip)
    res["fsu"] = fsu.idn
    out = out_dir() / "traces"
    out.mkdir(exist_ok=True)
    gain_db = a.pa_gain
    try:
        for mean in [float(v) for v in a.means.split(",")]:
            if mean + PAPR_DB[a.spur_mod] > a.stop_dbm:
                raise SystemExit(f"mean {mean} + PAPR above {a.stop_dbm} dBm peak")
            level = mean - lime_ref - 12.0 - gain_db
            pin = lime_ref + level + 12.0
            src = Wave(a.spur_mod, level)
            ses = Session(src, a.gain)
            lv = {"target_mean_dbm": mean, "level_dbfs": level, "pin_dbm": pin, "segments": [], "spurs": [], "targeted": {}}
            try:
                # carrier (mean) first
                fsu.setup(FC, 300e3, 1e3, points=1251, detector="RMS", att=a.att, ref=a.stop_dbm + 5, level_offset=a.chain_db,
                          count=10, mode="AVER", vbw=3e3, sweep_time=0.2)
                ses.on()
                fsu.single()
                f, y = fsu.trace()
                on, pause = ses.off()
                lv["acp"] = acp(f, y)
                time.sleep(pause)
                # pedestal 143-146.5 MHz, 100 kHz RBW, outside the 85 kHz exclusion band
                fsu.setup(144.75e6, 3.5e6, 100e3, points=3501, detector="RMS", att=a.att, ref=a.stop_dbm + 5, level_offset=a.chain_db,
                          count=3, mode="AVER", sweep_time=3501 * SP.DWELL_S)
                ses.on()
                fsu.single()
                f, y = fsu.trace()
                on, pause = ses.off()
                sel = np.abs(f - FC) > SP.EXCLUSION_HZ + 100e3
                lv["pedestal"] = {"max_dbm_100k": float(y[sel].max()), "max_freq_hz": float(f[sel][np.argmax(y[sel])]),
                                  "at_fc_pm_200k_dbm": float(np.interp(FC + 200e3, f, y)), "at_fc_pm_1M_dbm": float(np.interp(FC + 1e6, f, y)),
                                  "median_dbm_100k": float(np.median(y[sel])), "limit_dbm": -13.0}
                np.savetxt(out / f"pedestal_mean{mean:g}.csv", np.c_[f, y][::5], delimiter=",", fmt="%.6g")
                time.sleep(pause)
                for lo, hi, rbw in SP.SEGMENTS:
                    pts = SP.POINTS
                    sw = pts * SP.DWELL_S
                    fsu.setup((lo + hi) / 2, hi - lo, rbw, points=pts, detector="RMS", att=a.att, mode="AVER", count=1,
                              level_offset=a.chain_db, sweep_time=sw, ref=a.stop_dbm + 5)
                    fsu.send(f"FREQ:STAR {lo:.0f}")
                    fsu.send(f"FREQ:STOP {hi:.0f}")
                    ys = []
                    for _ in range(3):  # three sweeps of 9 s, each its own on-period
                        ses.on()
                        fsu.single()
                        f, y = fsu.trace()
                        ovl = fsu.overload()["raw"]
                        on, pause = ses.off()
                        ys.append(10 ** (y / 10))
                        time.sleep(pause)
                    y = 10 * np.log10(np.mean(ys, axis=0))
                    sp, floor = SP.find_spurs(f, y, rbw, "transmit")
                    lv["spurs"] += sp
                    lv["segments"].append({"start_hz": lo, "stop_hz": hi, "rbw_hz": rbw, "floor_dbm": floor, "max_dbm": float(y.max()),
                                           "overload": ovl})
                    step = 1e6 if hi <= 1e9 else 5e6
                    b = np.floor((f - lo) / step).astype(int)
                    dec = [(float(lo + k * step), float(y[b == k].max())) for k in np.unique(b)]
                    np.savetxt(out / f"spur_mean{mean:g}_{lo / 1e6:g}_{hi / 1e6:g}MHz.csv", np.array(dec), delimiter=",", fmt="%.6g")
                    print(f"mean {mean:g}: {lo / 1e6:8.2f}-{hi / 1e6:7.1f} MHz floor {floor:.1f} max {y.max():.1f} dBm, {len(sp)} spurs, ovl {ovl}",
                          flush=True)
                for n in range(2, 8):
                    fm = n * FC
                    fsu.setup(fm, 2e6, 100e3, points=401, detector="RMS", att=a.att, mode="AVER", count=3, level_offset=a.chain_db,
                              sweep_time=401 * SP.DWELL_S, ref=a.stop_dbm + 5)
                    ses.on()
                    fsu.single()
                    f, y = fsu.trace()
                    on, pause = ses.off()
                    v = float(y[np.abs(f - fm) <= 50e3].max())
                    lv["targeted"][f"{n}f"] = {"freq_hz": fm, "dbm": v, "floor_dbm": float(np.median(y[np.abs(f - fm) > 300e3])),
                                               "dbc": v - lv["acp"]["channel_dbm"], "margin_db": -13.0 - v}
                    print(f"  {n}f {fm / 1e6:8.3f} MHz: {v:6.1f} dBm ({v - lv['acp']['channel_dbm']:.1f} dBc), margin {-13 - v:.1f} dB", flush=True)
                    time.sleep(pause)
            finally:
                ses.close()
            nonskirt = [x for x in lv["spurs"] if not x["carrier_skirt"]]
            lv["worst_margin_db"] = min([x["margin_db"] for x in nonskirt] + [t["margin_db"] for t in lv["targeted"].values()]
                                        + [-13.0 - lv["pedestal"]["max_dbm_100k"]])
            print(f"mean {lv['acp']['channel_dbm']:.2f} dBm: worst margin {lv['worst_margin_db']:.1f} dB, pedestal max "
                  f"{lv['pedestal']['max_dbm_100k']:.1f} dBm/100 kHz", flush=True)
            res["levels"][f"{mean:g}"] = lv
            save(f"spur_{datetime.now(timezone.utc).strftime('%H%M%S')}_partial.json", res)
            time.sleep(10)
    finally:
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        save(f"spur_gain{a.gain:g}_{datetime.now(timezone.utc).strftime('%H%M%S')}.json", res)
    return res


# test 1 drive plan: (Lime TX gain, burst RMS dBFS). Lime gain steps of 2 dB (at most 2.6 dB of power in the direct table between 30
# and 44), then the digital level at gain 44 in 1 dB steps; the mean output is predicted from the table and the gain measured with
# the FSU at gain 44 (38.9 dB, wave_gain44); 64-QAM peak = mean + 7.3 dB must stay <= --stop-dbm.
DECODE_PLAN = [(g, -12.0) for g in range(30, 46, 2)] + [(44, r) for r in (-11.0, -10.0, -9.0)]


def decode(a):
    import csv
    import subprocess
    import sys
    if not (a.transmit and a.conducted):
        for g, r in DECODE_PLAN:
            print(f"plan: TX gain {g} RMS {r} dBFS -> mean {lime_dbm_at(g)[0] + r + 12 + a.pa_gain:5.1f} dBm, peak "
                  f"{lime_dbm_at(g)[0] + r + 12 + a.pa_gain + PAPR_DB['64qam']:5.1f} dBm")
        print("dry run: add --transmit --conducted")
        return None
    raw = Path(a.raw)
    raw.mkdir(parents=True, exist_ok=True)
    res = {"start": utc_now(), "rx_gain": a.rx_gain, "chain_db": 88.0, "pa_gain_db": a.pa_gain, "gap_ms": a.gap_ms,
           "bursts_per_mode": a.bursts_per_mode, "software": software_versions(), "steps": []}
    last_mean = None
    plan = [(int(x.split(":")[0]), float(x.split(":")[1])) for x in a.plan.split(",")] if a.plan else DECODE_PLAN
    jobs = [(g, r, m) for g, r in plan for m in a.payload_modes.split(",")]
    try:
        for g, r, pmode in jobs:
            mean = lime_dbm_at(g)[0] + r + 12 + a.pa_gain
            pin = lime_dbm_at(g)[0] + r + 12
            if pin > a.max_input or r > -9.0:
                res["stopped"] = f"gain {g} RMS {r}: input {pin:.1f} dBm > {a.max_input} or level above -9 dBFS"
                break
            if mean + PAPR_DB["64qam"] > a.stop_dbm:
                res["stopped"] = f"gain {g} RMS {r}: predicted peak {mean + PAPR_DB['64qam']:.1f} dBm > {a.stop_dbm}"
                break
            if last_mean is not None and mean - last_mean > 3.0 + 0.1 and pmode == jobs[0][2]:
                res["stopped"] = f"step {mean - last_mean:.1f} dB > 3 dB"
                break
            out = raw / (f"pa_g{g}_r{-r:g}".replace(".", "p") + ("" if pmode == "ladder" else "_" + pmode.replace(" ", "").replace("/", "-")))
            cmd = [sys.executable, "-m", "sounder.loopback", "--conducted", "--no-switch", "--frame", "v1", "--payload-mode", pmode,
                   "--ladder-rates", "28300", "--payload-rate", "28300", "--bursts-per-mode", str(a.bursts_per_mode), "--payload-bytes", "250",
                   "--gap-ms", str(a.gap_ms), "--tx-gain", str(g), "--rms-dbfs", str(r), "--rx-gain", str(a.rx_gain),
                   "--duration", str(a.duration if pmode == "ladder" else a.mode_duration), "--out", str(out)]
            t0 = time.time()
            lp = subprocess.run(cmd, capture_output=True, text=True)
            on = time.time() - t0
            dec = raw / "dec" / out.name
            subprocess.run([sys.executable, "-m", "analysis.rx_v1", str(out) + ".cf32", "--out", str(dec)], capture_output=True, text=True)
            rows = list(csv.DictReader(open(dec / "bursts.csv"))) if (dec / "bursts.csv").exists() else []
            per_mode = {}
            for row in rows:
                m = per_mode.setdefault(row.get("mode_name") or "?", {"bursts": 0, "hdr_ok": 0, "pay_ok": 0, "sinr": []})
                m["bursts"] += 1
                m["hdr_ok"] += row.get("hdr_ok") in ("True", "1")
                m["pay_ok"] += row.get("pay_ok") in ("True", "1")
                try:
                    v = float(row.get("sinr_pay_db") or "nan")
                    if np.isfinite(v):
                        m["sinr"].append(v)
                except ValueError:
                    pass
            for m in per_mode.values():
                m["sinr_median_db"] = float(np.median(m["sinr"])) if m["sinr"] else None
                m.pop("sinr")
            st = {"tx_gain": g, "rms_dbfs": r, "payload_mode": pmode, "mean_out_dbm_pred": mean, "peak_out_dbm_pred": mean + PAPR_DB["64qam"], "on_s": on,
                  "loopback_rc": lp.returncode, "loopback_tail": lp.stdout.strip().splitlines()[-4:], "stderr_tail": lp.stderr.strip().splitlines()[-3:],
                  "per_mode": per_mode, "bursts": len(rows)}
            res["steps"].append(st)
            print(f"gain {g} rms {r:5.1f}: mean {mean:5.1f} dBm  bursts {len(rows)}  " + "  ".join(
                f"{k}: {v['pay_ok']}/{v['bursts']} {'' if v['sinr_median_db'] is None else format(v['sinr_median_db'], '.1f')}"
                for k, v in sorted(per_mode.items())), flush=True)
            print("   loopback:", " | ".join(st["loopback_tail"][-2:]), flush=True)
            save("decode_partial.json", res)
            if lp.returncode != 0:
                res["stopped"] = f"loopback rc {lp.returncode}"
                break
            last_mean = mean
            step_pass = [x for x in res["steps"] if (x["tx_gain"], x["rms_dbfs"]) == (g, r)]
            if pmode == jobs[-1][2] and a.stop_when_all_fail and step_pass and all(
                    sum(v["pay_ok"] for v in x["per_mode"].values()) == 0 for x in step_pass):
                res["stopped"] = f"gain {g} RMS {r}: no payload passed in any mode"
                break
            time.sleep(max(a.pause, on))
    finally:
        res["stop"] = utc_now()
        save(f"decode_{datetime.now(timezone.utc).strftime('%H%M%S')}.json", res)
    return res


def zero_span(fsu, att, ref, chain_db, sweep_s, points, rbw=100e3, center=FC, det="POS"):
    fsu.setup(center, 0, rbw, points=points, detector=det, att=att, ref=ref, level_offset=chain_db, count=1, mode="WRIT",
              sweep_time=sweep_s, vbw=3 * rbw)


def mutecheck(a):
    """Task 0057 item 1 (a): amplifier output while the Lime is closed, opened and muted, around the stream, at the normal end of
    `sounder.tx --path amplifier` and after Ctrl-C (SIGINT). One zero-span sweep (positive peak, RBW 100 kHz at fc) with host
    timestamps for each phase. sounder.tx runs in a subprocess with its owner-flag check replaced in that process only (the
    config file is not touched; the output goes into the FSU chain, nothing radiates) and its run log in the results folder."""
    import signal
    import subprocess
    import sys
    from sounder.lime import LimeTx
    out = out_dir()
    log = out / "mutecheck_tx_log.jsonl"
    wrapper = ("import sys, sounder.tx as t; t.owner_flag = lambda n: n == t.AMPLIFIER_FLAG; "
               "sys.exit(t.main(sys.argv[1:]))")
    tx_args = ["--transmit", "--path", "amplifier", "--callsign", "OE3TEC", "--yes", "--frame", "v1", "--mode", "packets",
               "--payload-mode", "ladder", "--gap-ms", "300", "--power-dbm", str(a.mc_power), "--log", str(log),
               "--out", str(Path(a.raw) / "mutecheck_tx")]
    fsu = FSU(a.ip)
    res = {"start": utc_now(), "chain_db": a.chain_db, "sweep_s": a.mc_sweep, "points": a.mc_points, "rbw_hz": 100e3, "detector": "POS",
           "power_dbm": a.mc_power, "phases": [], "software": software_versions()}
    try:
        zero_span(fsu, a.att, a.stop_dbm + 5, a.chain_db, a.mc_sweep, a.mc_points)
        fsu.send("INIT:CONT OFF")
        fsu.inst.write("INIT")
        t0 = time.time()
        mark = lambda name: res["phases"].append((name, round(time.time() - t0, 3)))  # noqa: E731
        mark("closed")
        time.sleep(3)
        mark("open_lowest_gain")
        r = LimeTx()
        mark("configure_lowest")
        r.configure(FS, FC)
        mark("mute")
        r.mute()
        time.sleep(3)
        mark("close")
        r.close()
        time.sleep(2)
        mark("tx_normal_start")
        subprocess.run([sys.executable, "-u", "-c", wrapper] + tx_args + ["--duration", "3"], capture_output=True, text=True, timeout=60)
        mark("tx_normal_end")
        time.sleep(3)
        mark("tx_sigint_start")
        pr = subprocess.Popen([sys.executable, "-u", "-c", wrapper] + tx_args + ["--duration", "20"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + 25
        for line in pr.stdout:  # SIGINT 2 s after the stream starts
            if "transmitting" in line:
                mark("tx_sigint_streaming")
                time.sleep(2.0)
                mark("sigint")
                pr.send_signal(signal.SIGINT)
                break
            if time.time() > deadline:
                break
        rest = pr.communicate(timeout=30)[0]
        mark("tx_sigint_end")
        res["sigint_tail"] = rest.strip().splitlines()[-3:]
        old = fsu.inst.timeout
        fsu.inst.timeout = int((a.mc_sweep + 30) * 1000)
        fsu.query("*OPC?")
        fsu.inst.timeout = old
        f, y = fsu.trace()
        dt = a.mc_sweep / len(y)
        tt = np.arange(len(y)) * dt
        np.savetxt(out / "mutecheck_trace.csv", np.c_[tt, y], delimiter=",", fmt="%.4f")
        res["overload"] = fsu.overload()["raw"]
        names = [n for n, _ in res["phases"]] + ["end"]
        times = [t for _, t in res["phases"]] + [a.mc_sweep]
        res["windows"] = {}
        for k in range(len(names) - 1):
            sel = (tt >= times[k]) & (tt < times[k + 1])
            if sel.any():
                res["windows"][names[k]] = {"from_s": times[k], "to_s": times[k + 1], "max_dbm": float(y[sel].max()),
                                            "median_dbm": float(np.median(y[sel]))}
        for n, w in res["windows"].items():
            print(f"{n:22s} {w['from_s']:6.2f}-{w['to_s']:6.2f} s: max {w['max_dbm']:6.1f} dBm, median {w['median_dbm']:6.1f} dBm")
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(12, 4))
        ax.plot(tt, y, lw=0.5)
        for n, t in res["phases"]:
            ax.axvline(t, color="k", lw=0.5)
            ax.text(t, max(y) + 1, n, rotation=90, fontsize=6, va="top")
        ax.axhline(-13, color="r", lw=0.8)
        ax.set_xlabel("s from sweep start (host clock)")
        ax.set_ylabel("dBm at the amplifier output (RBW 100 kHz, peak)")
        fig.tight_layout()
        fig.savefig(out / "mutecheck.png", dpi=120)
    finally:
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        save("mutecheck.json", res)
    return res


def chaincal(a):
    """Task 0057 item 1 (b): amplifier taken out (Lime -> Homemade1 -> low-pass -> 28 dB -> FSU): CW at fc + 10 kHz, -12 dBFS, at
    a few Lime gains; loss = Lime power at the Homemade1 output (direct table) - FSU reading (no offset)."""
    lime_rows = {g: lime_dbm_at(g)[0] for g in a.cal_gains}
    res = {"start": utc_now(), "gains": a.cal_gains, "lime_table": lime_dbm_at(a.cal_gains[0])[1], "points": [], "software": software_versions()}
    fsu = FSU(a.ip)
    res["fsu"] = fsu.idn
    fsu.setup(FC, 60e3, 1e3, points=601, detector="RMS", att=a.att, ref=10, level_offset=0.0, count=5, mode="AVER")
    tone = Tone(-12.0)
    from sounder.lime import LimeTx
    radio = LimeTx()
    stop_ev = threading.Event()
    th = None
    try:
        radio.configure(FS, FC)
        radio.mute()
        th = threading.Thread(target=lambda: radio.transmit(tone.blocks(), 1e9, stop=stop_ev.is_set), daemon=True)
        th.start()
        time.sleep(1.0)
        for g in a.cal_gains:
            radio.unmute(g)
            time.sleep(0.3)
            m = measure_tone(fsu)
            radio.mute()
            loss = lime_rows[g] - m["tone_dbm"]
            res["points"].append({"gain": g, "lime_dbm": lime_rows[g], "fsu_dbm": m["tone_dbm"], "loss_db": loss, "overload": m["overload"]})
            print(f"gain {g}: Lime {lime_rows[g]:.2f} dBm, FSU {m['tone_dbm']:.2f} dBm, loss {loss:.2f} dB, ovl {m['overload']}", flush=True)
            time.sleep(2)
        ls = [p["loss_db"] for p in res["points"]]
        res["loss_db_mean"], res["loss_db_spread"] = float(np.mean(ls)), float(np.ptp(ls))
        res["nominal_db"] = a.chain_db
        print(f"chain loss {res['loss_db_mean']:.2f} dB (spread {res['loss_db_spread']:.2f}), nominal {a.chain_db:g} dB")
    finally:
        try:
            radio.mute()
        finally:
            stop_ev.set()
            if th:
                th.join(10)
            radio.close()
            fsu.continuous()
            fsu.close()
            res["stop"] = utc_now()
            save("chaincal.json", res)
    return res


def thermal(a):
    """Task 0057 item 1 (c): v1 ladder (all 11 modes, 250 B, 28.3 ksym/s) at Lime gain 44 / -12 dBFS (the recommended maximum, about
    +24.5 dBm mean in the burst) with a gap that gives at most 25 % duty, for --minutes; every minute the burst level at fc and at 2 fc
    (zero span, RBW 100 kHz, RMS, burst-on = mean of the top 5 % of the points). Stops on a drift of more than 1 dB of either."""
    from sounder import frame_v1 as V1
    res = {"start": utc_now(), "chain_db": a.chain_db, "gain": 44, "rms_dbfs": -12.0, "gap_ms": a.gap_ms, "minutes": a.minutes, "points": [],
           "software": software_versions()}

    class Ladder:
        def blocks(self):
            return V1.ladder_blocks_v1(-12.0, a.gap_ms / 1e3, C.CALLSIGN, 250, (28300,), 2)
    fsu = FSU(a.ip)
    res["fsu"] = fsu.idn
    ses = Session(Ladder(), 44)
    ref = {}
    try:
        ses.on()
        t0 = time.time()
        k = 0
        while True:
            row = {"t_s": round(time.time() - t0, 1)}
            for name, fc, rbw in (("fc", FC, 100e3), ("2f", 2 * FC, 100e3)):
                zero_span(fsu, a.att, a.stop_dbm + 5, a.chain_db, 2.0, 2001, rbw=rbw, center=fc, det="RMS")
                fsu.single()
                _, y = fsu.trace()
                top = np.sort(y)[-len(y) // 20:]  # top 5 %: burst points only (duty 10-22 %)
                row[name + "_burst_dbm"] = float(10 * np.log10(np.mean(10 ** (top / 10))))
                row[name + "_overload"] = fsu.overload()["raw"]
            for name in ("fc", "2f"):
                ref.setdefault(name, row[name + "_burst_dbm"])
                row[name + "_drift_db"] = row[name + "_burst_dbm"] - ref[name]
            res["points"].append(row)
            print(f"t {row['t_s']:6.1f} s: fc {row['fc_burst_dbm']:6.2f} dBm (drift {row['fc_drift_db']:+.2f}), 2f {row['2f_burst_dbm']:6.1f} dBm "
                  f"(drift {row['2f_drift_db']:+.2f}), ovl {row['fc_overload']}/{row['2f_overload']}", flush=True)
            save("thermal_partial.json", res)
            if abs(row["fc_drift_db"]) > 1.0 or row["2f_drift_db"] > 1.0:  # a falling harmonic is not a fault (mode mix in the window)
                res["stopped"] = "gain drift above 1 dB or 2nd harmonic up by more than 1 dB"
                break
            k += 1
            if k > a.minutes:
                break
            while time.time() - t0 < 60 * k:
                time.sleep(1)
    finally:
        ses.close()
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        save("thermal.json", res)
    print("stopped:", res.get("stopped", "time"))
    return res


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m bench.pa_eni406l", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step_name", choices=["idle", "cw", "wave", "spur", "decode", "mutecheck", "chaincal", "thermal"])
    p.add_argument("--mc-power", type=float, default=24.5, help="mutecheck: sounder.tx --power-dbm")
    p.add_argument("--mc-sweep", type=float, default=40.0, help="mutecheck: zero-span sweep time, s")
    p.add_argument("--mc-points", type=int, default=30001)
    p.add_argument("--cal-gains", type=lambda v: [float(x) for x in v.split(",")], default=[40.0, 50.0, 56.0])
    p.add_argument("--minutes", type=int, default=10)
    p.add_argument("--transmit", action="store_true")
    p.add_argument("--plan", default=None, help="decode: comma list gain:rms_dbfs (default DECODE_PLAN)")
    p.add_argument("--payload-modes", default="ladder", help="decode: 'ladder' or comma list of payload modes per step")
    p.add_argument("--conducted", action="store_true")
    p.add_argument("--rx-gain", type=float, default=40.0)
    p.add_argument("--gap-ms", type=float, default=300.0)
    p.add_argument("--bursts-per-mode", type=int, default=8)
    p.add_argument("--duration", type=float, default=26.0)
    p.add_argument("--pause", type=float, default=30.0)
    p.add_argument("--max-input", type=float, default=MAX_INPUT_DBM, help="decode: highest amplifier input (mean), dBm")
    p.add_argument("--stop-when-all-fail", action="store_true", help="decode: stop after a step where no mode passed a payload")
    p.add_argument("--mode-duration", type=float, default=12.0, help="decode: seconds per single-mode step")
    p.add_argument("--raw", default=str(Path(__file__).resolve().parent.parent / "recordings" / "pa_eni406l_20261105"))
    p.add_argument("--mods", default="64qam,qpsk")
    p.add_argument("--wave-start", type=float, default=12.0, help="first mean output, dBm")
    p.add_argument("--means", default="15,21,27", help="spur: mean output levels, dBm")
    p.add_argument("--spur-mod", default="64qam")
    p.add_argument("--pa-gain", type=float, default=39.6, help="spur: amplifier gain used to set the level (measured)")
    p.add_argument("--ip", default="192.168.10.10")
    p.add_argument("--chain-db", type=float, default=28.0)
    p.add_argument("--att", type=float, default=20.0, help="FSU RF attenuation (at least 20 dB with drive)")
    p.add_argument("--gain", type=float, default=50.0, help="fixed Lime TX gain of the ladder (in the direct table, 2 dB steps)")
    p.add_argument("--start", type=float, default=-45.0, help="first digital level, dBFS")
    p.add_argument("--step", type=float, default=3.0)
    p.add_argument("--fine-dbm", type=float, default=29.0, help="1 dB steps above this output")
    p.add_argument("--stop-dbm", type=float, default=35.0)
    a = p.parse_args(argv)
    if a.att < 20 and a.step_name != "idle":
        p.error("at least 20 dB FSU attenuation with drive")
    if a.step > 3:
        p.error("steps of at most 3 dB")
    return {"idle": idle, "cw": cw, "wave": wave, "spur": spur, "decode": decode, "mutecheck": mutecheck, "chaincal": chaincal,
            "thermal": thermal}[a.step_name](a)


if __name__ == "__main__":
    main()
