# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0038, combiner calibration step C1 (docs/hardware/bench-combiner-setup.md): HackRF -> pad of 10 dB or less -> FSU.

    python3 -m bench.hackrf_c1 [--att-pad 10] [--steps reference,standby]

- reference: CW at fc + 10 kHz, -6 dBFS, VGA 0 / 10 / 20 with AMP off (FSU attenuation 20 dB); compared with the item-1 table
  (bench/hackrf_operating_point.json, read through the 38 dB pad): the difference is the error of the two nominal pad values.
- standby: the stand-by output of the HackRF in three states, each with the 150 kHz - 4 GHz scan and the targeted products of
  bench.spurious and the in-channel level at fc (60 kHz span, RBW 1 kHz): "open" (device open and configured, no stream, lowest gain),
  "rx" (receive stream running at fc, 2.0376 MS/s, AMP off; what an idle station in receive emits), "tx_idle" (TX stream running with
  zero samples at VGA 0 / AMP off; informative, not a stand-by state). Stand-by limits -57 / -47 dBm (bench.spurious).
- path (steps C2 / C3): the HackRF drives combiner port 1, the FSU sits at the far end of a path (--path-name, --att-pad 0). CW at
  VGA 0 / 10 / 20; path loss = HackRF port level of the C1 reference (same setting) - FSU reading. Stored in bench/combiner_paths.json.
Never more than VGA 20 with AMP off (FSU input at most about -40 dBm with the 10 dB pad). Output bench/results/hackrf_c1_<UTC>/.
"""
import argparse
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder.hackrf import HackRfTx
from sounder.sigmf import software_versions, utc_now

from . import spurious as S
from .fsu import FSU, band_power_dbm
from .hackrf_tx_fsu import CW_OFF, FC, FS, RESULTS, TABLE, Streaming, cw, cw_levels, free_run

RX_RATE = FS * 9  # 2.0376 MS/s, as analysis.record --device hackrf --rate 226.4e3
MAX_VGA = 20


class RxStreaming:
    """Receive stream on the HackRF in a thread (samples discarded) until the block exits."""

    def __init__(self, radio, freq=FC, lna=16.0, vga=16.0):
        self.r, self.freq, self.lna, self.vga = radio, freq, lna, vga
        self.stop = threading.Event()

    def __enter__(self):
        import SoapySDR
        from SoapySDR import SOAPY_SDR_RX, SOAPY_SDR_CF32
        d = self.r.dev
        d.setGain(SOAPY_SDR_RX, 0, "AMP", 0.0)
        d.setGain(SOAPY_SDR_RX, 0, "LNA", self.lna)
        d.setGain(SOAPY_SDR_RX, 0, "VGA", self.vga)
        d.setSampleRate(SOAPY_SDR_RX, 0, RX_RATE)
        d.setFrequency(SOAPY_SDR_RX, 0, self.freq)
        self.st = d.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CF32, [0])
        d.activateStream(self.st)
        buf = np.zeros(65536, np.complex64)
        self.n = 0

        def loop():
            while not self.stop.is_set():
                sr = d.readStream(self.st, [buf], len(buf), timeoutUs=200_000)
                if sr.ret > 0:
                    self.n += sr.ret
        self.t = threading.Thread(target=loop, daemon=True)
        self.t.start()
        time.sleep(1.0)
        self.SoapySDR = SoapySDR
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.t.join(5)
        self.r.dev.deactivateStream(self.st)
        self.r.dev.closeStream(self.st)


def in_channel(fsu, att):
    """Level at fc (LO) and the 34 kHz channel power around fc, dBm at the HackRF port (60 kHz span, RBW 1 kHz, RMS, 10 averages)."""
    fsu.setup(FC, 60e3, 1e3, points=601, detector="RMS", att=att, ref=-30.0, mode="AVER", count=10)
    fsu.send("SENS:AVER:TYPE LIN")
    fsu.single()
    f, y = fsu.trace()
    return {"lo_dbm_4k": band_power_dbm(f, y, 1e3, FC - 2e3, FC + 2e3, 1.065),
            "channel_dbm_34k": band_power_dbm(f, y, 1e3, FC - 17e3, FC + 17e3, 1.065),
            "max_dbm_1k": float(y.max()), "overload": fsu.overload()["raw"]}


def step_reference(fsu, radio, a, res):
    old = {(r["vga"], r["amp"]): r["cw_dbm"] for r in json.loads(TABLE.read_text())["rows"]}
    rows = []
    with Streaming(radio, blocks=cw(-6.0)):
        for vga in (0, 10, MAX_VGA):
            radio.set_gain(vga, False)
            time.sleep(0.3)
            r = cw_levels(fsu, 20.0)
            d = r["cw_dbm"] - old[(vga, False)]
            rows.append({"vga": vga, "amp": False, "cw_dbm": r["cw_dbm"], "item1_dbm": old[(vga, False)], "diff_db": d,
                         "lo_dbc": r["lo_dbc"], "image_dbc": r["image_dbc"], "overload": r["overload"]["raw"]})
            print(f"vga {vga:2d}: {r['cw_dbm']:7.2f} dBm (item 1 via 38 dB: {old[(vga, False)]:7.2f}, diff {d:+.2f} dB)", flush=True)
    radio.mute()
    res["reference"] = {"rows": rows, "mean_diff_db": float(np.mean([r["diff_db"] for r in rows])),
                        "note": "diff = reading via the C1 pad (offset --att-pad) - reading via the 38 dB pad (offset 38); "
                                "positive: the 38 dB pad (+ cable) loses more than 38 - (att_pad nominal) relative to the C1 pad"}


def step_standby(fsu, radio, a, res):
    (a.out / "traces").mkdir(exist_ok=True)
    out = {}
    for state in a.states.split(","):
        radio.mute()
        ctx = {"open": None, "rx": RxStreaming(radio), "tx_idle": Streaming(radio, blocks=cw(-300.0))}[state]
        if ctx:
            ctx.__enter__()
        try:
            ic = in_channel(fsu, a.att)
            spurs, segs, dec = S.sweep(fsu, "standby", a.att, a.out / "traces")
            tg = S.targeted(fsu, "standby", a.att)
        finally:
            if ctx:
                ctx.__exit__(None, None, None)
            radio.mute()
        for p in (a.out / "traces").glob("standby_*.csv"):
            p.rename(p.with_name(p.name.replace("standby_", f"{state}_")))
        worst = min([x["margin_db"] for x in spurs] + [t["margin_db"] for t in tg.values()] + [S.limit_dbm("standby", FC) - ic["max_dbm_1k"]])
        out[state] = {"in_channel": ic, "segments": segs, "targeted": tg, "spurs": spurs, "worst_margin_db": worst,
                      "decimated": dec}
        print(state, "in channel", {k: round(v, 1) for k, v in ic.items() if isinstance(v, float)}, "worst margin", round(worst, 1),
              "floors", [round(s["floor_dbm"], 1) for s in segs], flush=True)
        (a.out / "results.json").write_text(json.dumps(res | {"standby": out}, indent=1, default=str))
    res["standby"] = out


PATHS = Path(__file__).resolve().parent / "combiner_paths.json"
C1_REF = RESULTS / "hackrf_c1_20261031" / "results.json"


def path_point(fsu, f):
    """CW reading at f + CW_OFF and the floor beside it (dBm in 4 kHz; att 10, ref -30, 10 averages: floor about -108 dBm)."""
    fsu.setup(f, 60e3, 1e3, points=601, detector="RMS", att=10.0, ref=-30.0, mode="AVER", count=10, level_offset=0.0)
    fsu.send("SENS:AVER:TYPE LIN")
    fsu.single()
    fr, y = fsu.trace()
    return (band_power_dbm(fr, y, 1e3, f + CW_OFF - 2e3, f + CW_OFF + 2e3, 1.065),
            band_power_dbm(fr, y, 1e3, f + 20e3, f + 24e3, 1.065), fsu.overload()["raw"])


def step_path(fsu, radio, a, res):
    """Loss of one path at several frequencies (VGA 20, AMP off; the HackRF output is taken as flat over 144-146 MHz and equal to the
    C1 reference at 144.935 MHz), plus VGA 10 at fc as a linearity check. A reading within 10 dB of the floor is flagged."""
    ref = {r["vga"]: r["cw_dbm"] for r in json.loads(C1_REF.read_text())["reference"]["rows"]}
    rows = []
    freqs = [float(x) * 1e6 for x in a.freqs.split(",")] + [FC]
    for k, f in enumerate(freqs):
        vga = MAX_VGA if k < len(freqs) - 1 else 10
        radio.configure(FS, f, 0, False)
        with Streaming(radio, blocks=cw(-6.0)):
            radio.set_gain(vga, False)
            time.sleep(0.3)
            lvl, floor, ovl = path_point(fsu, f)
        radio.mute()
        loss = ref[vga] - lvl
        rows.append({"freq_hz": f + CW_OFF, "vga": vga, "fsu_dbm": lvl, "floor_dbm_4k": floor, "port_dbm_c1": ref[vga], "loss_db": loss,
                     "near_floor": lvl - floor < 10, "overload": ovl})
        print(f"{(f + CW_OFF) / 1e6:9.4f} MHz vga {vga:2d}: FSU {lvl:7.2f} dBm (floor {floor:6.1f}), loss {loss:6.2f} dB"
              + ("  NEAR FLOOR" if lvl - floor < 10 else ""), flush=True)
    radio.configure(FS, FC, 0, False)
    at_fc = [r for r in rows if abs(r["freq_hz"] - (FC + CW_OFF)) < 1 and r["vga"] == MAX_VGA]
    loss = at_fc[0]["loss_db"] if at_fc else float("nan")
    res["path"] = {"name": a.path_name, "rows": rows, "loss_db": loss}
    book = json.loads(PATHS.read_text())
    book["paths"][a.path_name] = {"loss_db": round(loss, 2), "date": utc_now(), "method": a.path_desc, "results": str(a.out),
                                  "loss_vs_freq_db": {f"{r['freq_hz'] / 1e6:.4f}": round(r["loss_db"], 2) for r in rows if r["vga"] == MAX_VGA},
                                  "vga10_check_db": round(rows[-1]["loss_db"], 2), "near_floor": any(r["near_floor"] for r in rows)}
    PATHS.write_text(json.dumps(book, indent=1))


STEPS = {"reference": step_reference, "standby": step_standby, "path": step_path}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--steps", default="reference,standby")
    p.add_argument("--states", default="open,rx,tx_idle")
    p.add_argument("--att", type=float, default=10.0, help="FSU input attenuation for the stand-by scan (reference: always 20 dB)")
    p.add_argument("--att-pad", type=float, default=10.0, help="attenuator between HackRF and FSU, dB (level offset)")
    p.add_argument("--path-name", default="hackrf_to_lime_rx")
    p.add_argument("--freqs", default="144.0,144.5,144.925,145.5,146.0", help="path step: HackRF centre frequencies, MHz (CW at +10 kHz)")
    p.add_argument("--path-desc", default="C2: combiner port 1 (HackRF) -> port 3 -> pad B -> FSU; port 2 -> pad A -> 50 ohm")
    p.add_argument("--out", type=Path)
    p.add_argument("--ip", default="192.168.10.10")
    a = p.parse_args(argv)
    if "path" not in a.steps and not 0 < a.att_pad <= 10:
        p.error("C1 is the <= 10 dB pad step")
    a.out = a.out or RESULTS / f"hackrf_c1_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    a.out.mkdir(parents=True, exist_ok=True)
    res = {"start": utc_now(), "args": {k: str(v) for k, v in vars(a).items()}, "software": software_versions(),
           "cabling": f"HackRF -> {a.att_pad:g} dB attenuator -> FSU (C1, owner 2026-10-30); readings at the HackRF port"}
    S.segment_offset = lambda lo, hi: a.att_pad
    fsu = FSU(a.ip)
    fsu.inst.clear()
    fsu.send("*CLS")
    free_run(fsu)
    res["fsu"] = fsu.idn
    fsu.offset_for = lambda f: a.att_pad
    fsu.safe_input(20.0)
    radio = HackRfTx()
    try:
        radio.configure(FS, FC, 0, False)
        res["radio"] = radio.info()
        for s in a.steps.split(","):
            STEPS[s](fsu, radio, a, res)
            (a.out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    finally:
        radio.close()
        free_run(fsu)
        fsu.safe_input()
        fsu.send("DISP:TRAC:Y:RLEV:OFFS 0dB")
        fsu.continuous()
        fsu.close()
        res["stop"] = utc_now()
        (a.out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    print("results in", a.out)


if __name__ == "__main__":
    main()
