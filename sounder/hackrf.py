# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""HackRF One (clone, TCXO) transmit through the SoapySDR Python API (driver 'hackrf', SoapyHackRF 0.3.4), task 0038.

The HackRF does not run at 226.4 kS/s: blocks arrive at the modem rate `fs_in` and are interpolated by an integer factor
with a stateful FIR, so block borders are seamless. Default factor 13 (device rate 2.9432 MS/s): the HackRF emits discrete
spurs around the carrier whose offsets depend on the device rate (task 0038, FSU, 2026-10-30): at 2.264 MS/s (x10) -40 dBc
lines at +-40 kHz, i.e. in the next channel; at x13 every line within +-100 kHz is at -49 dBc or lower (1 kHz RBW). Gain elements: VGA 0-47 dB (1 dB steps), AMP 0 or 14 dB. The device is set to VGA 0 / AMP 0
right after opening (like the Lime, registers could keep an earlier session's gain); mute() does the same, close()
also tears down the stream (the HackRF leaves TX mode only when the stream stops).
"""
import json
import time
from pathlib import Path

import numpy as np
from scipy.signal import firwin, upfirdn

from .soapy import open_device

INTERP = 13
TABLE = Path(__file__).resolve().parent.parent / "bench" / "hackrf_operating_point.json"
MAX_ANTENNA_DBM = 0.0  # ADR 0013 (same limit as the Lime path)
DEFAULT_ANTENNA_DBM = -10.0
CW_REF_DBFS = -6.0     # digital RMS level of the CW of the measured table
PREFERRED_RMS_DBFS = -12.0  # first choice for the digital level (the -10 dBm point of task 0038: VGA 40, AMP on, -12.1 dBFS)
MAX_RMS_DBFS = -8.8    # highest digital RMS level used (64-QAM peak 7.3 dB stays 1.5 dB below full scale; 0 dBm point of task 0038)
MIN_RMS_DBFS = -30.0   # as bench.operating_point
LEVEL_TOL_DB = 0.05


class PowerLimitError(ValueError):
    pass


def load_table(path=TABLE):
    return json.loads(Path(path).read_text())


def settings_for(target_dbm, table=None, allow_high_power=False, freq=None, max_df=1e6, antenna_path_loss_db=0.0):
    """HackRF TX settings for `target_dbm` at the antenna port: dict with vga, amp, rms_dbfs, antenna_dbm, table_row.

    The table (bench/hackrf_operating_point.json) holds the CW power at the HackRF connector at -6 dBFS for every
    (VGA, AMP); the output is linear in the digital level (task 0038: within 0.2 dB up to 0 dBFS). Rule: the lowest total
    gain (VGA + 14 AMP) whose digital level for the target is at most PREFERRED_RMS_DBFS; if none, the lowest total gain
    with a level of at most MAX_RMS_DBFS. Refuses more than MAX_ANTENNA_DBM (ADR 0013) unless allow_high_power, and more
    than the table reaches at MAX_RMS_DBFS. The cable / switch loss between the HackRF and the antenna port is not
    calibrated (antenna_path_loss_db, default 0: the antenna port is taken as the HackRF connector)."""
    if target_dbm > MAX_ANTENNA_DBM and not allow_high_power:
        raise PowerLimitError(f"{target_dbm:g} dBm at the antenna port is above {MAX_ANTENNA_DBM:g} dBm (ADR 0013); "
                              "needs --allow-high-power after a new filter and spurious sweep")
    table = table or load_table()
    if freq is not None and abs(freq - table["freq_hz"]) > max_df:
        raise ValueError(f"HackRF operating-point table measured at {table['freq_hz'] / 1e6:.3f} MHz, not {freq / 1e6:.3f} MHz")
    rows = sorted(table["rows"], key=lambda r: (r["vga"] + (14 if r["amp"] else 0), r["vga"]))
    at_connector = target_dbm + antenna_path_loss_db
    for ceiling in (PREFERRED_RMS_DBFS, MAX_RMS_DBFS):
        for r in rows:
            rms = at_connector - r["cw_dbm"] + CW_REF_DBFS
            if rms <= ceiling + LEVEL_TOL_DB:
                if rms < MIN_RMS_DBFS:
                    raise PowerLimitError(f"{target_dbm:g} dBm needs {rms:.1f} dBFS, below {MIN_RMS_DBFS:g} dBFS")
                return {"vga": r["vga"], "amp": bool(r["amp"]), "rms_dbfs": round(rms, 2), "antenna_dbm": target_dbm,
                        "connector_dbm": at_connector, "table_row": r, "table_created": table.get("created"),
                        "antenna_path_loss_db": antenna_path_loss_db}
    top = rows[-1]
    raise PowerLimitError(f"{target_dbm:g} dBm is above the largest measured output "
                          f"({top['cw_dbm'] + MAX_RMS_DBFS - CW_REF_DBFS - antenna_path_loss_db:.1f} dBm at {MAX_RMS_DBFS:g} dBFS)")
BASEBAND_FILTER_HZ = 1.75e6  # narrowest analogue baseband filter of the MAX2837


class Interpolator:
    """Integer-factor FIR interpolation of a block stream (-6 dB at fs_in / 2; flat to about 0.35 fs_in, images of a
    +-17 kHz signal at 226.4 kS/s, from 209 kHz, more than 90 dB down)."""

    def __init__(self, factor=INTERP, taps_per_phase=24):
        self.L = factor
        self.h = factor * firwin(factor * taps_per_phase, 1.0 / factor, window=("kaiser", 8.0))
        self.k = taps_per_phase
        self.state = np.zeros(self.k, complex)

    @property
    def delay(self):
        """Group delay in output samples."""
        return (len(self.h) - 1) / 2

    def __call__(self, x):
        x = np.asarray(x, complex)
        if self.L == 1:
            return x.astype(np.complex64)
        xx = np.concatenate([self.state, x])
        y = upfirdn(self.h, xx, up=self.L)
        out = y[self.k * self.L:(self.k + len(x)) * self.L]
        self.state = xx[-self.k:]
        return out.astype(np.complex64)


class HackRfTx:
    def __init__(self, serial=None, channel=0):
        import SoapySDR
        from SoapySDR import SOAPY_SDR_TX
        self.soapy, self.TX, self.ch = SoapySDR, SOAPY_SDR_TX, channel
        self.dev = open_device(SoapySDR, {"driver": "hackrf"} | ({"serial": serial} if serial else {}))
        self._set(0.0, 0.0)  # lowest gain before anything else
        self.stream, self.interp, self.fs_in = None, None, None

    def _set(self, vga, amp):
        self.dev.setGain(self.TX, self.ch, "AMP", amp)
        self.dev.setGain(self.TX, self.ch, "VGA", vga)

    def configure(self, sample_rate, center_freq, vga=0.0, amp=False, interp=INTERP):
        """sample_rate: the modem rate of the blocks passed to transmit(); the device runs at interp x sample_rate."""
        d, tx, ch = self.dev, self.TX, self.ch
        self._set(0.0, 0.0)
        d.setSampleRate(tx, ch, sample_rate * interp)
        if abs(d.getSampleRate(tx, ch) / (sample_rate * interp) - 1) > 1e-6:
            raise RuntimeError(f"device runs at {d.getSampleRate(tx, ch)} S/s instead of {sample_rate * interp} S/s")
        d.setBandwidth(tx, ch, BASEBAND_FILTER_HZ)
        d.setFrequency(tx, ch, center_freq)
        self.fs_in, self.interp = sample_rate, Interpolator(interp)
        self.set_gain(vga, amp)

    def set_gain(self, vga, amp=False):
        if not 0 <= vga <= 47:
            raise ValueError("VGA must be 0-47 dB")
        self._set(float(vga), 14.0 if amp else 0.0)

    def mute(self):
        self._set(0.0, 0.0)

    def gains(self):
        return {n: self.dev.getGain(self.TX, self.ch, n) for n in self.dev.listGains(self.TX, self.ch)}

    def info(self):
        d, tx, ch = self.dev, self.TX, self.ch
        return {"driver": d.getDriverKey(), "hardware": d.getHardwareKey(), "hardware_info": dict(d.getHardwareInfo()),
                "device_rate": d.getSampleRate(tx, ch), "block_rate": self.fs_in, "frequency": d.getFrequency(tx, ch),
                "bandwidth": d.getBandwidth(tx, ch), "gain_elements": self.gains(), "antenna": d.getAntenna(tx, ch)}

    def transmit(self, blocks, duration_s, on_block=None, stop=None):
        """Stream blocks (iterable of (tag, samples at the block rate)) until duration_s of samples have been written or
        stop() returns true. Same statistics as LimeTx.transmit."""
        s, d = self.soapy, self.dev
        fs = d.getSampleRate(self.TX, self.ch)
        if self.stream is None:
            self.stream = d.setupStream(self.TX, s.SOAPY_SDR_CF32, [self.ch])
        stats = {"samples": 0, "blocks": 0, "underflows": 0, "write_errors": 0, "interrupted": False}
        limit = int(duration_s * fs)
        d.activateStream(self.stream)
        stats["start"] = time.time()
        try:
            for tag, x in blocks:
                buf = np.ascontiguousarray(self.interp(x), np.complex64)
                i = 0
                while i < len(buf):
                    sr = d.writeStream(self.stream, [buf[i:]], len(buf) - i, timeoutUs=1_000_000)
                    if sr.ret < 0:
                        stats["write_errors"] += 1
                        if sr.ret != s.SOAPY_SDR_TIMEOUT:
                            raise RuntimeError(f"writeStream: {s.errToStr(sr.ret)}")
                        continue
                    i += sr.ret
                stats["samples"] += len(buf)
                stats["blocks"] += 1
                if on_block:
                    on_block(tag, x)
                if stats["samples"] >= limit or (stop and stop()):
                    break
            time.sleep(max(0.0, stats["samples"] / fs - (time.time() - stats["start"])) + 0.05)
        except KeyboardInterrupt:
            stats["interrupted"] = True
        finally:
            stats["stop"] = time.time()
            self.close_stream()
        return stats

    def close_stream(self):
        if self.stream is not None:
            self.dev.deactivateStream(self.stream)
            self.dev.closeStream(self.stream)
            self.stream = None

    def close(self):
        if self.dev is None:
            return
        self.close_stream()
        self._set(0.0, 0.0)
        self.dev = None
