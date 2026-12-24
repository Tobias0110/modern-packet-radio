# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0038, combiner step C4 (docs/hardware/bench-combiner-setup.md): receiver floors and level calibration on the final cabling
(Wilkinson common = HackRF, output 1 -> pad A -> Lime TX, output 2 -> pad B -> Lime RX; paths in bench/combiner_paths.json).

    python3 -m bench.combiner_c4 [--steps floors,hackrf_to_lime,lime_to_hackrf,loopback]

Conducted only (no antenna, no switch: the tools run with --no-switch). Raw recordings go to --raw (scratch, not committed); only
bench/results/combiner_c4_<date>/results.json is kept.
- floors: Lime RX (sounder.loopback --rx-only) at RX gains --lime-rx-gains and HackRF RX (analysis.record --device hackrf, 226.4 kS/s)
  at --hackrf-rx-gains, nothing transmitting: noise in 34 kHz and in 4 kHz at the signal frequency (fc + 10 kHz), dBFS.
- hackrf_to_lime: HackRF CW at fc + 10 kHz, -6 dBFS, VGA 0 / AMP off (-54.85 dBm at its port, C1) while the Lime RX records: CW level in
  dBFS -> Lime RX calibration (dBm = dBFS + k) per RX gain, with the measured path hackrf_to_lime_rx.
- lime_to_hackrf: Lime CW (sounder.loopback --conducted --mode cw, TX gain --lime-tx-low, level from bench/operating_point.json) while the
  HackRF RX records: HackRF RX calibration per gain, with the path hackrf_to_lime_tx.
- loopback: Lime CW at TX gain --lime-tx-high into its own RX: loss = Lime TX dBm - (RX dBFS + k), against the computed lime_tx_to_lime_rx.
Every level in dBm comes from the measured paths and tables; the floors in dBm follow from k.
"""
import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from sounder import common as C

REPO = Path(__file__).resolve().parent.parent
FC = C.CENTER_FREQ
FS = 226.4e3
CW_OFF = 10e3
LIME_RX_OFFSET = 50e3   # sounder.loopback default
HACKRF_RX_OFFSET = 75e3  # analysis.record default
PATHS = json.loads((REPO / "bench" / "combiner_paths.json").read_text())["paths"]
LIME_TABLE = json.loads((REPO / "bench" / "operating_point.json").read_text())["rows"]
HACKRF_PORT_VGA0_DBM = -54.85  # C1 reference, CW -6 dBFS, VGA 0, AMP off


def lime_dbm(gain):
    rows = sorted((r["gain"], r["lime_dbm"]) for r in LIME_TABLE if r["modulation"] == "qpsk")
    g, p = zip(*rows)
    return float(np.interp(gain, g, p))


def levels(path, tone_hz):
    """CW power in 4 kHz at tone_hz (baseband), noise in 34 kHz and 4 kHz from a band beside it, dBFS (full scale = |x| 1)."""
    x = np.fromfile(path, np.complex64)
    x = x[int(0.5 * FS):]  # transient
    n = 1 << 14
    m = len(x) // n
    seg = x[:m * n].reshape(m, n) * np.hanning(n)
    psd = (np.abs(np.fft.fftshift(np.fft.fft(seg, axis=1), axes=1)) ** 2).mean(0) / (n * (np.hanning(n) ** 2).sum())  # power per bin
    f = np.fft.fftshift(np.fft.fftfreq(n, 1 / FS))
    band = lambda lo, hi: float(10 * np.log10(psd[(f >= lo) & (f < hi)].sum() + 1e-30))  # noqa: E731
    noise_bin = np.median(psd[(np.abs(f - tone_hz) > 6e3) & (np.abs(f - tone_hz) < 30e3)])
    nbin = FS / n
    return {"cw_dbfs_4k": band(tone_hz - 2e3, tone_hz + 2e3), "noise_dbfs_34k": float(10 * np.log10(noise_bin * 34e3 / nbin)),
            "noise_dbfs_4k": float(10 * np.log10(noise_bin * 4e3 / nbin)), "peak_dbfs": float(20 * np.log10(np.abs(x).max() + 1e-12))}


def run(cmd, raw_log):
    print("$", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
    raw_log.write(" ".join(cmd) + "\n" + r.stdout[-3000:] + r.stderr[-3000:] + "\n")
    if r.returncode:
        raise RuntimeError(f"{cmd[2]} failed: {r.stderr[-800:]}")
    return r.stdout


def lime_rx(base, gain, dur, raw_log):
    run([sys.executable, "-m", "sounder.loopback", "--rx-only", "--no-switch", "--rx-gain", str(gain), "--duration", str(dur),
         "--out", str(base)], raw_log)
    return levels(base.with_suffix(".cf32"), FC + CW_OFF - (FC + LIME_RX_OFFSET))


def hackrf_rx(base, lna, vga, dur, raw_log):
    run([sys.executable, "-m", "analysis.record", "--device", "hackrf", "--rate", str(FS), "--offset", str(HACKRF_RX_OFFSET),
         "--gain-elements", f"LNA={lna},VGA={vga}", "--duration", str(dur), "--no-gps", "--out", str(base)], raw_log)
    return levels(base.with_suffix(".cf32"), FC + CW_OFF - (FC + HACKRF_RX_OFFSET))


class HackRfCw:
    """HackRF CW at fc + 10 kHz, -6 dBFS, VGA 0 / AMP off in this process (lowest gain first, closed on exit)."""

    def __enter__(self):
        from bench.hackrf_tx_fsu import Streaming, cw
        from sounder.hackrf import HackRfTx
        self.radio = HackRfTx()
        self.radio.configure(FS, FC, 0, False)
        self.s = Streaming(self.radio, blocks=cw(-6.0))
        self.s.__enter__()
        return self

    def __exit__(self, *exc):
        self.s.__exit__(None, None, None)
        self.radio.close()


def lime_cw(base, tx_gain, rx_gain, dur, raw_log):
    out = run([sys.executable, "-m", "sounder.loopback", "--conducted", "--no-switch", "--mode", "cw", "--tx-gain", str(tx_gain),
               "--rx-gain", str(rx_gain), "--duration", str(dur), "--out", str(base)], raw_log)
    return levels(base.with_suffix(".cf32"), FC + CW_OFF - (FC + LIME_RX_OFFSET)), out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--steps", default="floors,hackrf_to_lime,lime_to_hackrf,loopback")
    p.add_argument("--lime-rx-gains", default="30,50")
    p.add_argument("--hackrf-rx-gains", default="16/16,32/20", help="LNA/VGA pairs")
    p.add_argument("--lime-tx-low", type=float, default=20.0)
    p.add_argument("--lime-tx-high", type=float, default=50.0)
    p.add_argument("--duration", type=float, default=5.0)
    p.add_argument("--raw", type=Path, required=True, help="scratch folder for the raw recordings (not committed)")
    p.add_argument("--out", type=Path, default=REPO / "bench" / "results" / "combiner_c4_20261031")
    a = p.parse_args(argv)
    a.raw.mkdir(parents=True, exist_ok=True)
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / "results.json"
    res = json.loads(path.read_text()) if path.exists() else {}
    res["paths"] = PATHS
    lrx = [float(g) for g in a.lime_rx_gains.split(",")]
    hrx = [tuple(int(v) for v in g.split("/")) for g in a.hackrf_rx_gains.split(",")]
    raw_log = open(a.raw / "commands.log", "a")
    steps = a.steps.split(",")
    try:
        if "floors" in steps:
            res["floors"] = {"lime": {f"{g:g}": lime_rx(a.raw / f"floor_lime_{g:g}", g, a.duration, raw_log) for g in lrx},
                             "hackrf": {f"{l}/{v}": hackrf_rx(a.raw / f"floor_hackrf_{l}_{v}", l, v, a.duration, raw_log) for l, v in hrx}}
            print(json.dumps(res["floors"], indent=1), flush=True)
        if "hackrf_to_lime" in steps:
            at_rx = HACKRF_PORT_VGA0_DBM - PATHS["hackrf_to_lime_rx"]["loss_db"]
            out = {"cw_at_lime_rx_dbm": at_rx}
            with HackRfCw():
                for g in lrx:
                    lv = lime_rx(a.raw / f"h2l_{g:g}", g, a.duration, raw_log)
                    k = at_rx - lv["cw_dbfs_4k"]
                    fl = res.get("floors", {}).get("lime", {}).get(f"{g:g}")
                    out[f"{g:g}"] = lv | {"k_db": k} | ({"floor_dbm_34k": fl["noise_dbfs_34k"] + k} if fl else {})
                    print(f"Lime RX gain {g:g}: CW {lv['cw_dbfs_4k']:.1f} dBFS for {at_rx:.1f} dBm, k = {k:.1f} dB", flush=True)
            res["hackrf_to_lime"] = out
        if "lime_to_hackrf" in steps:
            tx = lime_dbm(a.lime_tx_low)
            at_h = tx - PATHS["hackrf_to_lime_tx"]["loss_db"]
            out = {"lime_tx_gain": a.lime_tx_low, "lime_dbm_table": tx, "cw_at_hackrf_dbm": at_h}
            for l, v in hrx:
                res_h = {}
                th = threading.Thread(target=lambda: res_h.update(lv=hackrf_rx(a.raw / f"l2h_{l}_{v}", l, v, a.duration + 2, raw_log)))
                th.start()
                time.sleep(0.5)
                lime_cw(a.raw / f"l2h_lime_{l}_{v}", a.lime_tx_low, lrx[0], a.duration + 4, raw_log)
                th.join()
                lv = res_h["lv"]
                k = at_h - lv["cw_dbfs_4k"]
                fl = res.get("floors", {}).get("hackrf", {}).get(f"{l}/{v}")
                out[f"{l}/{v}"] = lv | {"k_db": k} | ({"floor_dbm_34k": fl["noise_dbfs_34k"] + k} if fl else {})
                print(f"HackRF LNA {l} VGA {v}: CW {lv['cw_dbfs_4k']:.1f} dBFS for {at_h:.1f} dBm, k = {k:.1f} dB", flush=True)
            res["lime_to_hackrf"] = out
        if "loopback" in steps:
            tx = lime_dbm(a.lime_tx_high)
            out = {"lime_tx_gain": a.lime_tx_high, "lime_dbm_table": tx, "computed_loss_db": PATHS["lime_tx_to_lime_rx"]["loss_db"]}
            for g in lrx:
                lv, _ = lime_cw(a.raw / f"loop_{g:g}", a.lime_tx_high, g, a.duration, raw_log)
                k = res.get("hackrf_to_lime", {}).get(f"{g:g}", {}).get("k_db")
                loss = tx - (lv["cw_dbfs_4k"] + k) if k is not None else None
                out[f"{g:g}"] = lv | {"loss_db": loss, "cw_minus_noise_4k_db": lv["cw_dbfs_4k"] - lv["noise_dbfs_4k"]}
                print(f"loopback Lime RX gain {g:g}: CW {lv['cw_dbfs_4k']:.1f} dBFS (noise 4k {lv['noise_dbfs_4k']:.1f}), loss "
                      f"{loss if loss is None else round(loss, 1)} dB (computed {out['computed_loss_db']})", flush=True)
            res["loopback"] = out
    finally:
        raw_log.close()
        path.write_text(json.dumps(res, indent=1))
    print("results in", path)


if __name__ == "__main__":
    main()
