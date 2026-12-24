# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Software timing of the HackRF API (task 0038 item 2): how long the host side takes, repeated N times, median / p90.

    python3 -m bench.hackrf_timing --reps 10 --json out.json                         RX only (default, nothing is transmitted)
    python3 -m bench.hackrf_timing --transmit --conducted --reps 10 --json out.json  also TX and RX<->TX switching

Measures (all with time.perf_counter around SoapySDR calls, i.e. host-side API time, not RF timing; the RF on/off and
first valid sample latency need the analyzer / a second receiver and are not part of this script):
  a) open_to_first_rx   open_device -> configure (rate, frequency, gain) -> setupStream -> activateStream -> first readStream with
                        samples; reported as open_s, configure_s, activate_to_first_samples_s and the total
  b) tx_stream          activateStream (TX) -> first writeStream return; deactivateStream time           (--transmit only)
  c) rx_to_tx, tx_to_rx deactivate + close one stream, set up + activate the other, until the first writeStream return (TX) or
                        the first readStream with samples (RX). (--transmit only); rx_restart (RX deactivate -> RX first samples)
                        is the RX-only baseline of the same procedure and is always measured.
Without --transmit no TX stream is ever created. With --transmit, --conducted is required (cable + attenuator, no antenna);
TX runs at VGA 0 / AMP off with zero samples unless --tx-vga, --tx-amp or --tx-level-dbfs (a tone at +10 kHz) say otherwise.
The gains are set to the minimum right after opening, before any frequency or stream change.
"""
import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder.soapy import open_device

FS_BLOCK = 226.4e3
RX_FACTOR = 9    # 2.0376 MS/s: lowest integer multiple of 226.4 kS/s at or above 2 MS/s (as analysis.record)
TX_FACTOR = 13   # sounder.hackrf.INTERP
RX_GAINS = {"LNA": 16.0, "VGA": 16.0, "AMP": 0.0}  # moderate, AMP off
READ_TIMEOUT_US = 2_000_000
WRITE_BLOCK = 1 << 15


def summarise(values):
    v = sorted(values)
    if not v:
        return None
    p90 = v[min(len(v) - 1, int(np.ceil(0.9 * len(v))) - 1)]
    return {"n": len(v), "median_s": statistics.median(v), "p90_s": p90, "min_s": v[0], "max_s": v[-1]}


class Timing:
    def __init__(self, soapy, args):
        self.s, self.a = soapy, args
        self.RX, self.TX = soapy.SOAPY_SDR_RX, soapy.SOAPY_SDR_TX
        self.dev = None
        self.rx_stream = self.tx_stream = None
        n = int(args.tx_block)
        t = np.arange(n) / (FS_BLOCK * TX_FACTOR)
        if args.tx_level_dbfs is None:
            self.tx_buf = np.zeros(n, np.complex64)
        else:
            self.tx_buf = (10 ** (args.tx_level_dbfs / 20) * np.exp(2j * np.pi * 10e3 * t)).astype(np.complex64)
        self.rx_buf = np.zeros(1 << 16, np.complex64)

    # -- device -----------------------------------------------------------------------------------------------------
    def open(self):
        d = open_device(self.s, {"driver": "hackrf"} | ({"serial": self.a.serial} if self.a.serial else {}))
        self.dev = d
        if self.a.transmit:  # minimum TX gain first, before anything else
            d.setGain(self.TX, 0, "AMP", 0.0)
            d.setGain(self.TX, 0, "VGA", 0.0)
        return d

    def configure_rx(self):
        d = self.dev
        d.setSampleRate(self.RX, 0, RX_FACTOR * FS_BLOCK)
        d.setFrequency(self.RX, 0, self.a.freq + self.a.offset)
        d.setGainMode(self.RX, 0, False)
        for k, v in RX_GAINS.items():
            d.setGain(self.RX, 0, k, v)

    def configure_tx(self):
        d = self.dev
        d.setGain(self.TX, 0, "AMP", 0.0)
        d.setGain(self.TX, 0, "VGA", 0.0)
        d.setSampleRate(self.TX, 0, TX_FACTOR * FS_BLOCK)
        d.setFrequency(self.TX, 0, self.a.freq)
        d.setGain(self.TX, 0, "AMP", 14.0 if self.a.tx_amp else 0.0)
        d.setGain(self.TX, 0, "VGA", float(self.a.tx_vga))

    def close(self):
        d = self.dev
        if d is None:
            return
        try:
            self._stop_tx()
            self._stop_rx()
        finally:
            if self.a.transmit:
                try:
                    d.setGain(self.TX, 0, "VGA", 0.0)
                    d.setGain(self.TX, 0, "AMP", 0.0)
                except Exception:  # noqa: BLE001
                    pass
            if hasattr(d, "close"):
                d.close()
            self.dev = None

    # -- streams ----------------------------------------------------------------------------------------------------
    def start_rx(self):
        d = self.dev
        self.rx_stream = d.setupStream(self.RX, self.s.SOAPY_SDR_CF32, [0])
        d.activateStream(self.rx_stream)

    def first_rx_samples(self):
        """Block until readStream returns samples (negative returns such as timeouts / overflows are retried)."""
        t_end = time.perf_counter() + 5.0
        while time.perf_counter() < t_end:
            sr = self.dev.readStream(self.rx_stream, [self.rx_buf], len(self.rx_buf), timeoutUs=READ_TIMEOUT_US)
            if sr.ret > 0:
                return
        raise RuntimeError("no RX samples within 5 s")

    def _stop_rx(self):
        if self.rx_stream is not None:
            st, self.rx_stream = self.rx_stream, None
            self.dev.deactivateStream(st)
            self.dev.closeStream(st)

    def start_tx(self):
        d = self.dev
        self.tx_stream = d.setupStream(self.TX, self.s.SOAPY_SDR_CF32, [0])
        d.activateStream(self.tx_stream)

    def write_once(self):
        t_end = time.perf_counter() + 5.0
        while time.perf_counter() < t_end:
            sr = self.dev.writeStream(self.tx_stream, [self.tx_buf], len(self.tx_buf), timeoutUs=READ_TIMEOUT_US)
            if sr.ret > 0:
                return
        raise RuntimeError("writeStream did not accept samples within 5 s")

    def _stop_tx(self):
        if self.tx_stream is not None:
            st, self.tx_stream = self.tx_stream, None
            self.dev.deactivateStream(st)
            self.dev.closeStream(st)

    # -- measurements -----------------------------------------------------------------------------------------------
    def m_open_to_first_rx(self):
        pc = time.perf_counter
        t0 = pc()
        self.open()
        t1 = pc()
        self.configure_rx()
        t2 = pc()
        self.start_rx()
        t3 = pc()
        self.first_rx_samples()
        t4 = pc()
        self._stop_rx()
        self.close()
        return {"open_s": t1 - t0, "configure_s": t2 - t1, "setup_activate_s": t3 - t2,
                "activate_to_first_samples_s": t4 - t3, "total_s": t4 - t0}

    def m_tx_stream(self):
        pc = time.perf_counter
        self.configure_tx()
        t0 = pc()
        self.start_tx()
        t1 = pc()
        self.write_once()
        t2 = pc()
        for _ in range(3):
            self.write_once()
        t3 = pc()
        self._stop_tx()
        t4 = pc()
        return {"setup_activate_s": t1 - t0, "activate_to_first_write_s": t2 - t0, "deactivate_close_s": t4 - t3}

    def m_rx_restart(self):
        pc = time.perf_counter
        t0 = pc()
        self._stop_rx()
        t1 = pc()
        self.start_rx()
        self.first_rx_samples()
        t2 = pc()
        return {"stop_s": t1 - t0, "start_to_first_samples_s": t2 - t1, "total_s": t2 - t0}

    def m_rx_to_tx(self):
        pc = time.perf_counter
        t0 = pc()
        self._stop_rx()
        self.configure_tx()
        t1 = pc()
        self.start_tx()
        self.write_once()
        t2 = pc()
        return {"stop_rx_and_configure_s": t1 - t0, "start_to_first_write_s": t2 - t1, "total_s": t2 - t0}

    def m_tx_to_rx(self):
        pc = time.perf_counter
        t0 = pc()
        self._stop_tx()
        d = self.dev
        d.setGain(self.TX, 0, "VGA", 0.0)
        d.setGain(self.TX, 0, "AMP", 0.0)
        self.configure_rx()
        t1 = pc()
        self.start_rx()
        self.first_rx_samples()
        t2 = pc()
        return {"stop_tx_and_configure_s": t1 - t0, "start_to_first_samples_s": t2 - t1, "total_s": t2 - t0}


def collect(rows):
    keys = rows[0].keys() if rows else []
    return {k: summarise([r[k] for r in rows]) for k in keys}


def run(a, soapy):
    t = Timing(soapy, a)
    out = {"created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "reps": a.reps, "transmit": a.transmit,
           "freq_hz": a.freq, "rx_device_rate": RX_FACTOR * FS_BLOCK, "tx_device_rate": TX_FACTOR * FS_BLOCK,
           "rx_gains": RX_GAINS, "note": "host-side API time (perf_counter), not RF timing"}
    if a.transmit:
        out["tx"] = {"vga_db": a.tx_vga, "amp": a.tx_amp, "level_dbfs": a.tx_level_dbfs}
    raw = {}
    try:
        raw["open_to_first_rx"] = [t.m_open_to_first_rx() for _ in range(a.reps)]
        t.open()
        t.configure_rx()
        t.start_rx()
        t.first_rx_samples()
        raw["rx_restart"] = [t.m_rx_restart() for _ in range(a.reps)]
        if a.transmit:
            t._stop_rx()
            raw["tx_stream"] = [t.m_tx_stream() for _ in range(a.reps)]
            rx_tx, tx_rx = [], []
            t.configure_rx()
            t.start_rx()
            t.first_rx_samples()
            for _ in range(a.reps):
                rx_tx.append(t.m_rx_to_tx())
                tx_rx.append(t.m_tx_to_rx())
            raw["rx_to_tx"], raw["tx_to_rx"] = rx_tx, tx_rx
    finally:
        t.close()
    out["results"] = {k: collect(v) for k, v in raw.items()}
    out["raw"] = raw
    return out


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.hackrf_timing", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reps", type=int, default=10)
    p.add_argument("--freq", type=float, default=144.925e6)
    p.add_argument("--offset", type=float, default=75e3, help="RX tuned to freq + offset, Hz")
    p.add_argument("--serial")
    p.add_argument("--json", type=Path, help="write the result here")
    p.add_argument("--transmit", action="store_true", help="also measure the TX stream and RX<->TX switching (needs --conducted)")
    p.add_argument("--conducted", action="store_true", help="confirm: cable + attenuator, no antenna (the only TX allowed here)")
    p.add_argument("--tx-vga", type=float, default=0.0, help="TX VGA, dB (default 0)")
    p.add_argument("--tx-amp", action="store_true", help="TX 14 dB amplifier (default off)")
    p.add_argument("--tx-level-dbfs", type=float, help="tone at +10 kHz at this level instead of zero samples")
    p.add_argument("--tx-block", type=int, default=WRITE_BLOCK, help="TX samples per writeStream (device rate)")
    a = p.parse_args(argv)
    if a.reps < 1:
        p.error("--reps must be at least 1")
    if a.transmit and not a.conducted:
        p.error("--transmit only together with --conducted (this tool never radiates)")
    if (a.tx_vga or a.tx_amp or a.tx_level_dbfs is not None) and not a.transmit:
        p.error("--tx-* options need --transmit --conducted")
    if not 0 <= a.tx_vga <= 47:
        p.error("--tx-vga: 0-47 dB")
    if a.tx_level_dbfs is not None and a.tx_level_dbfs > 0:
        p.error("--tx-level-dbfs must be 0 or below")
    return a


def main(argv=None, soapy=None):
    a = parse_args(argv)
    if soapy is None:
        import SoapySDR as soapy
    out = run(a, soapy)
    for name, res in out["results"].items():
        for k, v in res.items():
            print(f"{name:18s} {k:30s} median {v['median_s'] * 1e3:8.2f} ms  p90 {v['p90_s'] * 1e3:8.2f} ms  (n={v['n']})")
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(out, indent=1) + "\n")
        print("wrote", a.json)
    return out


if __name__ == "__main__":
    sys.exit(main() and 0)
