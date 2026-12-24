# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""RX phase-noise bench (task 0033 item 2): reciprocal mixing of the RTL-SDR with a CW from the Lime, conducted.

    python3 -m bench.rx_phase_noise --conducted --chain-loss-db 59.8 [--offsets 40e3,60e3,80e3] [--tx-gains 0:64:8]
        [--tuner-gains 19.7,28] [--seconds 3] [--fake]

Setup and safety: docs/hardware/rx-phase-noise-setup.md (Lime TX -> switch RF2 -> attenuator chain -> extra attenuator -> RTL-SDR).
--chain-loss-db is everything between the Lime connector and the RTL-SDR input (switch + chain + extra attenuator), from the owner's labels and
the task 0014 measurement; the tool refuses any point whose predicted input (operating-point table at -12 dBFS minus that loss) is above
MAX_RX_INPUT_DBM, and stops the gain ascent of an offset at the first point with clipped samples.
Per offset and TX gain a `sounder.tx --mode cw --conducted --path loopback` subprocess sends the carrier (Lime tuned 50 kHz above it, CW at
-50 kHz); the RTL-SDR (tuned 75 kHz above the channel, 250 kS/s) records. A recording with no TX (switch at term) per tuner gain is the floor.
Per point: carrier power, channel power in 34 kHz centred `offset` below the measured carrier, floor-corrected skirt in dBc / 34 kHz and dBc/Hz.
Result: points.csv and results.json in bench/results/rx_pn_<UTC>/; per offset and tuner gain the slope of channel against carrier power.
Expected limit (task 0016 calibration): the RTL-SDR spans only 45-48 dB from clipping to its floor in 34 kHz, less than the Lime's skirt
(-56 dBc in 34 kHz at 40 kHz); unless the dongle's reciprocal mixing is worse than about -93 dBc/Hz the result is a bound set by its dynamic
range ("range_bound_dbc_hz"), which the summary says.
"""
import argparse
import csv
import json
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
CH_FREQ = 144.925e6
RX_OFFSET_HZ = 75e3
RX_RATE = 250e3
LIME_ABOVE_HZ = 50e3
BAND_HZ = 34e3
CARRIER_HZ = 300.0
SEARCH_HZ = 8e3                 # RTL-SDR ppm error (about +30 ppm = 4.4 kHz) plus margin
MAX_RX_INPUT_DBM = -40.0
MIN_CHAIN_LOSS_DB = 45.0        # less means attenuators are missing
CLIP_MAX = 1e-4
TX_RMS_DBFS = -12.0
LIME_FSU_DBC_HZ = {40e3: -101.6, 60e3: -100.9, 80e3: -105.1}   # task 0031, CW on the FSU


def psd(x, fs=RX_RATE):
    from scipy.signal import welch
    f, p = welch(x, fs, window="hann", nperseg=8192, return_onesided=False, scaling="density", detrend=False)
    i = np.argsort(f)
    return f[i], p[i]


def band(f, p, lo, hi):
    m = (f >= lo) & (f < hi)
    return float(np.sum(p[m]) * (f[1] - f[0]))


def analyse(x, offset, noise=None, fs=RX_RATE):
    """Carrier and channel power (linear, relative to full scale) of one recording; noise: the TX-off recording."""
    f, p = psd(x, fs)
    expect = offset - RX_OFFSET_HZ
    m = (f > expect - SEARCH_HZ) & (f < expect + SEARCH_HZ)
    fc = float(f[m][np.argmax(p[m])])
    pc = band(f, p, fc - CARRIER_HZ, fc + CARRIER_HZ)
    lo, hi = fc - offset - BAND_HZ / 2, fc - offset + BAND_HZ / 2
    pch = band(f, p, lo, hi)
    r = {"carrier_hz": fc, "carrier_db": 10 * np.log10(pc), "channel_db": 10 * np.log10(pch)}
    if noise is not None:
        fn, pn = psd(noise, fs)
        floor = band(fn, pn, lo, hi)
        r["floor_db"] = 10 * np.log10(floor)
        r["excess_db"] = r["channel_db"] - r["floor_db"]
        net = pch - floor
        r["skirt_dbc_34k"] = 10 * np.log10(net / pc) if net > 0 else None
    else:
        r["skirt_dbc_34k"] = r["channel_db"] - r["carrier_db"]
    r["skirt_dbc_hz"] = None if r["skirt_dbc_34k"] is None else r["skirt_dbc_34k"] - 10 * np.log10(BAND_HZ)
    return r


def predicted_input_dbm(table, gain, loss):
    rows = sorted((r for r in table["rows"] if r["modulation"] == "qpsk"), key=lambda r: r.get("gain_set", r["gain"]))
    g = np.array([r.get("gain_set", r["gain"]) for r in rows])
    lime = np.array([r["lime_dbm"] - r["rms_dbfs"] + TX_RMS_DBFS for r in rows])
    return float(np.interp(gain, g, lime)) - loss


def parse_range(s):
    if ":" in s:
        a, b, c = (float(v) for v in s.split(":"))
        return list(np.arange(a, b + 1e-9, c))
    return [float(v) for v in s.split(",")]


# ------------------------------------------------------------------------------------------- hardware

class RealBench:
    def receiver(self, freq):
        from analysis.rx_calibration import SoapyReceiver
        return SoapyReceiver("rtlsdr", freq, RX_RATE)

    def start_tx(self, carrier, gain, log):
        cmd = [sys.executable, "-m", "sounder.tx", "--transmit", "--conducted", "--path", "loopback", "--mode", "cw",
               "--freq", f"{carrier + LIME_ABOVE_HZ:.0f}", "--cw-offset", f"{-LIME_ABOVE_HZ:.0f}", "--gain", f"{gain:g}",
               "--rms-dbfs", f"{TX_RMS_DBFS:g}", "--duration", "120", "--yes", "--out", str(log.with_suffix(""))]
        p = subprocess.Popen(cmd, cwd=REPO, stdout=open(log, "a"), stderr=subprocess.STDOUT)
        time.sleep(8.0)     # device open, switch to loopback, stream start
        if p.poll() is not None:
            raise RuntimeError(f"sounder.tx ended early ({p.returncode}), see {log}")
        return p

    def stop_tx(self, p):
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
            try:
                p.wait(60)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        return p.returncode


class FakeBench:
    """Software bench: CW with a phase-noise skirt (source + receiver, dBc/Hz flat over the channel), receiver floor, 8-bit clipping."""
    def __init__(self, table, loss, skirt_dbc_hz=-100.0, floor_dbm_hz=-175.0, k_db=10.0, seed=1):
        self.table, self.loss, self.skirt, self.floor, self.k = table, loss, skirt_dbc_hz, floor_dbm_hz, k_db
        self.rng, self.tx, self.max_input = np.random.default_rng(seed), None, -999.0
        self.bench = self

    def receiver(self, freq):
        return _FakeRx(self, freq)

    def start_tx(self, carrier, gain, log):
        self.tx = (carrier, gain)
        self.max_input = max(self.max_input, predicted_input_dbm(self.table, gain, self.loss))
        return "p"

    def stop_tx(self, p):
        self.tx = None
        return 0


class _FakeRx:
    def __init__(self, b, freq):
        self.b, self.freq, self.gain = b, freq, 0.0

    def set_gains(self, el):
        self.gain = float(el["TUNER"])

    def gain_elements(self):
        return {"TUNER": self.gain}

    def info(self):
        return {"fake": True, "frequency": self.freq}

    def record(self, seconds):
        b, n = self.b, int(seconds * RX_RATE)
        dbfs = lambda dbm: dbm + self.gain + b.k - 30          # noqa: E731
        w = lambda: (b.rng.standard_normal(n) + 1j * b.rng.standard_normal(n)) / np.sqrt(2)   # noqa: E731
        x = w() * 10 ** (dbfs(b.floor + 10 * np.log10(RX_RATE)) / 20)
        if b.tx:
            carrier, gain = b.tx
            pin = predicted_input_dbm(b.table, gain, b.loss)
            fb = carrier * (1 + 30e-6) - self.freq
            t = np.arange(n) / RX_RATE
            a = 10 ** (dbfs(pin) / 20)
            x = x + a * np.exp(2j * np.pi * fb * t) + w() * a * 10 ** ((b.skirt + 10 * np.log10(RX_RATE)) / 20)
        clip = float(np.mean((np.abs(x.real) > 1) | (np.abs(x.imag) > 1)))
        return np.clip(x.real, -1, 1) + 1j * np.clip(x.imag, -1, 1), clip

    def close(self):
        pass


# ------------------------------------------------------------------------------------------- run

def slope(points):
    pts = [p for p in points if p.get("excess_db", 0) > 3]
    if len(pts) < 2:
        return None
    c, h = np.array([p["carrier_db"] for p in pts]), np.array([p["channel_db"] for p in pts])
    return float(np.polyfit(c, h, 1)[0])


def run(a, bench, out, log=print):
    from bench.operating_point import load_table
    table = load_table()
    if a.chain_loss_db < MIN_CHAIN_LOSS_DB:
        sys.exit(f"--chain-loss-db {a.chain_loss_db:g} below {MIN_CHAIN_LOSS_DB:g} dB: attenuators missing?")
    rx = bench.receiver(CH_FREQ + RX_OFFSET_HZ)
    points, floors, txlog = [], {}, out / "tx.log"
    rx_info = None
    try:
        for tg in a.tuner_gains:
            rx.set_gains({"TUNER": tg})
            noise, clip = rx.record(a.seconds)
            floors[tg] = noise
            log(f"tuner {tg:g}: floor recorded (TX off), clip {clip:.1e}")
            for off in a.offsets:
                for g in a.tx_gains:
                    pin = predicted_input_dbm(table, g, a.chain_loss_db)
                    if pin > MAX_RX_INPUT_DBM:
                        log(f"  offset {off / 1e3:g} kHz gain {g:g}: predicted {pin:.1f} dBm above {MAX_RX_INPUT_DBM:g}: stop")
                        break
                    p = bench.start_tx(CH_FREQ + off, g, txlog)
                    try:
                        x, clip = rx.record(a.seconds)
                    finally:
                        rc = bench.stop_tx(p)
                    r = analyse(x, off, noise) | {"tuner_gain": tg, "offset_hz": off, "tx_gain": g, "input_dbm_pred": round(pin, 1),
                                                   "clip_fraction": clip, "tx_returncode": rc}
                    points.append(r)
                    log(f"  offset {off / 1e3:g} kHz gain {g:g}: input {pin:.1f} dBm, carrier {r['carrier_db']:.1f} dBFS, excess "
                        f"{r['excess_db']:.1f} dB, skirt " + (f"{r['skirt_dbc_hz']:.1f} dBc/Hz" if r["skirt_dbc_hz"] is not None else "-")
                        + f", clip {clip:.1e}")
                    if clip > CLIP_MAX:
                        log("  clipped: stop this ascent")
                        break
        rx_info = rx.info()
    finally:
        rx.close()
    summary = []
    for tg in a.tuner_gains:
        for off in a.offsets:
            pts = [p for p in points if p["tuner_gain"] == tg and p["offset_hz"] == off and p["clip_fraction"] <= CLIP_MAX
                   and p["skirt_dbc_hz"] is not None and p.get("excess_db", 0) > 10]
            best = max(pts, key=lambda p: p["excess_db"]) if pts else None
            lime = LIME_FSU_DBC_HZ.get(off)
            ok = [p for p in points if p["tuner_gain"] == tg and p["offset_hz"] == off and p["clip_fraction"] <= CLIP_MAX and "floor_db" in p]
            top = max(ok, key=lambda p: p["carrier_db"]) if ok else None
            # a skirt equal to the floor would raise the channel by 3 dB: below that only a bound (receiver + source together)
            bound = None if top is None else round(top["floor_db"] - top["carrier_db"] - 10 * np.log10(BAND_HZ), 1)
            s = {"tuner_gain": tg, "offset_hz": off, "slope": slope([p for p in points if p["tuner_gain"] == tg and p["offset_hz"] == off]),
                 "skirt_dbc_hz": None if best is None else round(best["skirt_dbc_hz"], 1), "excess_db": None if best is None else round(best["excess_db"], 1),
                 "lime_fsu_dbc_hz": lime, "range_bound_dbc_hz": bound}
            if best is None:
                s["verdict"] = ("skirt below the receiver's own floor at the highest unclipped carrier: receiver + source skirt below "
                                f"{bound} dBc/Hz (bound set by the dynamic range, not a phase-noise number)" if bound is not None else "no data")
            if best is not None and lime is not None:
                d = s["skirt_dbc_hz"] - lime
                s["over_lime_db"] = round(d, 1)
                s["rx_skirt_dbc_hz"] = (round(10 * np.log10(10 ** (s["skirt_dbc_hz"] / 10) - 10 ** (lime / 10)), 1) if d > 1.0 else None)
                s["verdict"] = ("receiver skirt measured" if d > 1.0 else
                                f"source dominates: receiver at most about {lime - 6:.0f} dBc/Hz (upper bound)")
            summary.append(s)
    fields = sorted({k for p in points for k in p})
    with open(out / "points.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fields)
        w.writeheader()
        w.writerows(points)
    res = {"setup": {"chain_loss_db": a.chain_loss_db, "ch_freq": CH_FREQ, "rx_offset_hz": RX_OFFSET_HZ, "rx_rate": RX_RATE,
                     "lime_above_hz": LIME_ABOVE_HZ, "band_hz": BAND_HZ, "tx_rms_dbfs": TX_RMS_DBFS, "fake": a.fake,
                     "receiver": rx_info},
           "summary": summary, "points": len(points)}
    (out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    for s in summary:
        log(f"tuner {s['tuner_gain']:g} offset {s['offset_hz'] / 1e3:g} kHz: skirt {s['skirt_dbc_hz']} dBc/Hz (Lime {s['lime_fsu_dbc_hz']}), "
            f"slope {s['slope'] if s['slope'] is None else round(s['slope'], 2)}: {s.get('verdict', '-')}")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--conducted", action="store_true", help="required: the setup of docs/hardware/rx-phase-noise-setup.md is connected")
    ap.add_argument("--chain-loss-db", type=float, required=True)
    ap.add_argument("--offsets", default="40e3,60e3,80e3")
    ap.add_argument("--tx-gains", default="0:64:8")
    ap.add_argument("--tuner-gains", default="19.7,28")
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--fake", action="store_true", help="software bench (tests)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if not a.conducted:
        sys.exit("--conducted is required (conducted bench only)")
    a.offsets, a.tx_gains, a.tuner_gains = parse_range(a.offsets), parse_range(a.tx_gains), parse_range(a.tuner_gains)
    out = a.out or REPO / "bench" / "results" / f"rx_pn_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    out.mkdir(parents=True, exist_ok=True)
    if a.fake:
        from bench.operating_point import load_table
        bench = FakeBench(load_table(), a.chain_loss_db)
    else:
        bench = RealBench()
    return run(a, bench, out)


if __name__ == "__main__":
    main()
