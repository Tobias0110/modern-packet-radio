# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0020 part 1: HackRF AMP on/off, conducted (Lime CW -> switch loopback RF2 -> ~48 dB -> HackRF). Writes JSON."""
import json, sys, threading, time
from datetime import datetime, timezone
sys.path.insert(0, "/home/tobias/modern-packet-radio")
import numpy as np
import SoapySDR
from SoapySDR import SOAPY_SDR_RX as RX
from scipy.signal import welch
from bench.operating_point import load_table
from bench.switch import Switch
from sounder.lime import LimeTx
from sounder.pulse import cw_blocks
from sounder.soapy import open_device

F0, CWOFF, RXOFF, FS_TX, FS_RX = 144.925e6, 10e3, 75e3, 226.4e3, 2e6
CHAIN_DB = 48.0 + 1.32
TABLE = {r["gain_set"]: r["lime_dbm"] for r in load_table()["rows"] if r["modulation"] == "qpsk"}
MODE = sys.argv[2] if len(sys.argv) > 2 else 'part1'
TX_GAINS = [0, 10, 20, 30, 40, 50, 60] if MODE == 'part1' else list(range(0, 65, 4))
F_TONE, F_CH = -RXOFF + CWOFF, -RXOFF
OUT = sys.argv[1]

def measure(dev, st, seconds=0.5):
    n = int(seconds * FS_RX); buf = np.empty(n, np.complex64); i = 0
    while i < n:
        sr = dev.readStream(st, [buf[i:]], min(131072, n - i), timeoutUs=2_000_000)
        if sr.ret > 0:
            i += sr.ret
    x = buf[int(0.1 * FS_RX):]
    clip = float(np.mean((np.abs(x.real) >= 0.99) | (np.abs(x.imag) >= 0.99)))
    f, p = welch(x, FS_RX, nperseg=65536, return_onesided=False); df = f[1] - f[0]
    tone = 10 * np.log10(p[np.abs(f - F_TONE) <= 150].sum() * df + 1e-30)
    band = 10 * np.log10(p[np.abs(f - F_CH) <= 17e3].sum() * df + 1e-30)
    return {"tone_dbfs": tone, "band34_dbfs": band, "clip": clip, "peak_dbfs": float(20 * np.log10(np.max(np.abs(x)) + 1e-12))}

def open_stream(dev, lna, vga, amp, order):
    dev.setSampleRate(RX, 0, FS_RX); dev.setFrequency(RX, 0, F0 + RXOFF); dev.setGainMode(RX, 0, False)
    dev.setGain(RX, 0, "LNA", lna); dev.setGain(RX, 0, "VGA", vga)
    if order == "before":
        dev.setGain(RX, 0, "AMP", amp)
    st = dev.setupStream(RX, SoapySDR.SOAPY_SDR_CF32, [0]); dev.activateStream(st)
    if order == "after":
        dev.setGain(RX, 0, "AMP", amp)
    time.sleep(0.2)
    return st, {n: dev.getGain(RX, 0, n) for n in dev.listGains(RX, 0)}

res = {"started": datetime.now(timezone.utc).isoformat(), "chain_db": CHAIN_DB, "tx_table_lime_dbm": TABLE, "runs": []}
sw = Switch(); sw.select("loopback", mute=lambda: None)
radio = LimeTx(calibration="stored")
hk = open_device(SoapySDR, {"driver": "hackrf"})
res["hackrf_hw"] = dict(hk.getHardwareInfo()); res["hackrf_gains"] = {n: [hk.getGainRange(RX, 0, n).minimum(), hk.getGainRange(RX, 0, n).maximum()] for n in hk.listGains(RX, 0)}
stop = threading.Event()
t = None
try:
    radio.configure(FS_TX, F0, TX_GAINS[0])
    t = threading.Thread(target=lambda: radio.transmit(cw_blocks(FS_TX, CWOFF, -12.0), 1e9, stop=stop.is_set), daemon=True)
    t.start(); time.sleep(1.0)
    plan = []
    if MODE == "part1":
        for rep in (0, 1):
            for lna, vga in ((16, 20), (16, 30), (30, 20), (30, 30), (40, 20), (40, 30)):
                amps = (0, 14) if rep == 0 else (14, 0)
                plan += [(rep, lna, vga, a, "before") for a in amps]
        plan += [(2, 30, 30, a, "after") for a in (0, 14, 0, 14)]
    else:
        plan = [(0, lna, vga, 14, "before") for lna in (16, 24, 30, 32, 40) for vga in (20, 30, 40)]
    for rep, lna, vga, amp, order in plan:
        st, rb = open_stream(hk, lna, vga, amp, order)
        run = {"rep": rep, "lna": lna, "vga": vga, "amp": amp, "order": order, "readback": rb, "points": []}
        sw.select("term", mute=radio.mute); time.sleep(0.2)
        run["noise"] = measure(hk, st, 1.0)
        sw.select("loopback", mute=radio.mute)
        for g in TX_GAINS:
            radio.unmute(float(g)); time.sleep(0.3)
            m = measure(hk, st) | {"tx_gain": g, "p_in_dbm": TABLE[float(g)] - CHAIN_DB}
            run["points"].append(m)
            if m["clip"] > 1e-4 or m["peak_dbfs"] > -1.0:
                break
        radio.mute(); radio.unmute(float(TX_GAINS[0]))
        hk.deactivateStream(st); hk.closeStream(st)
        res["runs"].append(run)
        json.dump(res, open(OUT, "w"), indent=1, default=float)
        lin = [p for p in run["points"] if p["clip"] <= 1e-4]
        off = np.median([p["p_in_dbm"] - p["tone_dbfs"] for p in lin[1:]]) if len(lin) > 1 else float("nan")
        print(f"rep {rep} LNA {lna} VGA {vga} AMP {amp:2d} {order:6s} rb {rb} | noise34 {run['noise']['band34_dbfs']:.1f} dBFS "
              f"| tone@g30 {next((p['tone_dbfs'] for p in run['points'] if p['tx_gain']==30), float('nan')):.1f} dBFS | offset {off:.1f} "
              f"| noise {run['noise']['band34_dbfs'] + off:.1f} dBm | clip at g {run['points'][-1]['tx_gain'] if run['points'][-1]['clip']>1e-4 else '-'}", flush=True)
    del hk
    if MODE == "part1":  # raw path: hackrf_transfer -a 0 / -a 1 at LNA 30 / VGA 30, CW at TX gain 30, then noise on term
        import subprocess, gc
        gc.collect(); time.sleep(1.0)
        res["hackrf_transfer"] = []
        raw = OUT.replace(".json", "_raw.s8")
        for amp in (0, 1, 0, 1):
            row = {"amp": amp}
            for what in ("tone", "noise"):
                if what == "tone":
                    sw.select("loopback", mute=radio.mute); radio.unmute(30.0)
                else:
                    sw.select("term", mute=radio.mute)
                time.sleep(0.3)
                r = subprocess.run(["hackrf_transfer", "-r", raw, "-f", str(int(F0 + RXOFF)), "-s", str(int(FS_RX)), "-n", str(int(FS_RX)),
                                    "-l", "30", "-g", "30", "-a", str(amp)], capture_output=True, text=True, timeout=30)
                b = np.fromfile(raw, np.int8).astype(np.float32) / 128.0
                x = (b[0::2] + 1j * b[1::2])[int(0.1 * FS_RX):]
                f, p = welch(x, FS_RX, nperseg=65536, return_onesided=False); df = f[1] - f[0]
                row[what + "_tone_dbfs"] = 10 * np.log10(p[np.abs(f - F_TONE) <= 150].sum() * df + 1e-30)
                row[what + "_band34_dbfs"] = 10 * np.log10(p[np.abs(f - F_CH) <= 17e3].sum() * df + 1e-30)
                row[what + "_rc"] = r.returncode
            print("hackrf_transfer", row, flush=True)
            res["hackrf_transfer"].append(row)
            json.dump(res, open(OUT, "w"), indent=1, default=float)
finally:
    stop.set()
    if t is not None:
        t.join(10)
    radio.mute(); radio.close(); sw.close()
json.dump(res, open(OUT, "w"), indent=1, default=float)
print("wrote", OUT)
