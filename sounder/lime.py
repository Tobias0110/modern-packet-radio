# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""LimeSDR Mini v2 transmit through the SoapySDR Python API (driver 'lime', LimeSuite 23.11).

TX DC / LO-leakage correction (bench results, docs/test-plan.md): the driver's own calibration runs at every stream
start, fails below gain 32 and is erratic above; uncorrected LO leakage is -12.6 dBc. Default mode 'stored' skips
the driver calibration and applies a DC offset nulled against the analyzer (bench/rs_measure.py --steps dcnull),
which gives about -50 dBc without emitting anything for calibration.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

from .soapy import open_device

_LOG = []  # driver log lines of this process (calibration results end up here)
_HANDLER = []  # registered once: replacing a SoapySDR log handler restores the default one


def _log_handler(level, message):
    _LOG.append(message)
    if level <= 4:  # SOAPY_SDR_WARNING and more severe
        print(f"[driver] {message}", file=sys.stderr)


CALIBRATION_MODES = ("stored", "driver", "explicit", "off")
CORRECTION_FILE = Path(__file__).resolve().parent.parent / "bench" / "lime_tx_correction.json"
CAL_GAIN = 40.0  # CALIBRATE_TX fails ("loopback signal weak") below gain 32
# The driver's default TX buffering holds 4.2 M samples (18.7 s at 226.4 kS/s, measured): writes run far ahead of the
# air and deactivating the stream discards the rest. These stream arguments bring it down to about 0.25 s.
TX_STREAM_ARGS = {"bufferLength": "16384", "latency": "0"}
# RX stream of the same chip (loopback): without skipCal LimeSuite calibrates the RX at activation, with the TX as test
# source, and leaves the TX LO at -9 to +1 dBc instead of the stored null (-40 dBc; task 0019). The RX is never calibrated
# (docs/hardware/lime-dc-offset.md).
RX_STREAM_ARGS = {"skipCal": "true"}


def lookup_correction(table, serial, freq, gain, max_df=1e6):
    """DC offset from the correction table for this board, nearest frequency within max_df, first entry whose
    gain_max covers the gain; None if there is none."""
    sets = [s for s in table.get(serial, []) if abs(s["freq_hz"] - freq) <= max_df]
    if not sets:
        return None
    s = min(sets, key=lambda s: abs(s["freq_hz"] - freq))
    for e in sorted(s["entries"], key=lambda e: e["gain_max"]):
        if gain <= e["gain_max"]:
            return complex(*e["dc"])
    return None


class LimeTx:
    def __init__(self, serial=None, channel=0, calibration="stored", correction_file=CORRECTION_FILE):
        """calibration: stored (DC offset from correction_file, driver calibration skipped), driver (driver
        calibrates at every stream start), explicit (CALIBRATE_TX at CAL_GAIN, emits about 0.4 s of carrier),
        off (no correction)."""
        if calibration not in CALIBRATION_MODES:
            raise ValueError(f"calibration must be one of {CALIBRATION_MODES}")
        import SoapySDR
        from SoapySDR import SOAPY_SDR_TX
        self.soapy, self.TX, self.ch = SoapySDR, SOAPY_SDR_TX, channel
        if not _HANDLER:
            SoapySDR.registerLogHandler(_log_handler)
            _HANDLER.append(True)
        args = {"driver": "lime"} | ({"serial": serial} if serial else {})
        self.mode, self.skip_cal = calibration, calibration != "driver"
        self.dev = open_device(SoapySDR, args)
        # registers can keep the gain of an earlier session: lowest gain before anything else
        self.dev.setGain(SOAPY_SDR_TX, channel, self.dev.getGainRange(SOAPY_SDR_TX, channel).minimum())
        if self.skip_cal:  # chip correction registers survive between sessions (e.g. after CALIBRATE_TX)
            self.dev.setDCOffset(SOAPY_SDR_TX, channel, 0j)
            self.dev.setIQBalance(SOAPY_SDR_TX, channel, 1 + 0j)
        self.serial = dict(self.dev.getHardwareInfo()).get("boardSerialNumber", "")
        self.table = json.loads(Path(correction_file).read_text()) if Path(correction_file).exists() else {}
        self.stream = None
        self.calibration = {"stored": "no stored correction applied yet", "driver": "driver calibrates at stream start",
                            "explicit": "not run yet", "off": "off"}[calibration]
        self.calibration_log = []

    def configure(self, sample_rate, center_freq, gain=None, antenna=None, bandwidth=None, clock_source=None):
        d, tx, ch = self.dev, self.TX, self.ch
        if clock_source:
            d.setClockSource(clock_source)
        d.setSampleRate(tx, ch, sample_rate)
        if abs(d.getSampleRate(tx, ch) / sample_rate - 1) > 1e-6:  # PLL resolution gives ~1e-8 deviations
            raise RuntimeError(f"device runs at {d.getSampleRate(tx, ch)} S/s instead of {sample_rate} S/s")
        d.setFrequency(tx, ch, center_freq)
        # always select the port: close()/mute() leave it at NONE, and a later session in the same process can get the
        # same device back with NONE still set (the TX then stays silent)
        d.setAntenna(tx, ch, antenna or "Auto")
        if bandwidth:
            d.setBandwidth(tx, ch, bandwidth)
        gain = d.getGainRange(tx, ch).minimum() if gain is None else gain
        if self.mode == "explicit":
            d.setGain(tx, ch, CAL_GAIN)
            self.calibrate()
        self.set_gain(gain)

    def set_gain(self, gain):
        """Set the overall TX gain; in 'stored' mode also apply the DC offset for that gain."""
        d, tx, ch = self.dev, self.TX, self.ch
        d.setGain(tx, ch, gain)
        if self.mode == "stored":
            dc = lookup_correction(self.table, self.serial, d.getFrequency(tx, ch), gain)
            d.setDCOffset(tx, ch, dc or 0j)
            self.calibration = (f"stored DC offset {dc.real:+.4f}{dc.imag:+.4f}j" if dc is not None else
                                f"no stored correction for {self.serial} at this frequency/gain: uncorrected")
            if dc is None:
                print(f"warning: {self.calibration}", file=sys.stderr)

    def mute(self):
        """Silence the TX for switching: lowest gain and TX port NONE (the configured chain otherwise emits its LO).
        The current port is remembered for unmute()."""
        d, tx, ch = self.dev, self.TX, self.ch
        ant = d.getAntenna(tx, ch)
        if ant != "NONE":
            self._antenna = ant
        d.setGain(tx, ch, d.getGainRange(tx, ch).minimum())
        d.setAntenna(tx, ch, "NONE")

    def unmute(self, gain):
        if getattr(self, "_antenna", None):
            self.dev.setAntenna(self.TX, self.ch, self._antenna)
        self.set_gain(gain)

    def calibrate(self, bandwidth=2.5e6):
        """SoapyLMS7 channel setting CALIBRATE_TX (DC / IQ). Result string in self.calibration."""
        n = len(_LOG)
        try:
            self.dev.writeSetting(self.TX, self.ch, "CALIBRATE_TX", str(bandwidth))
            self.calibration = f"CALIBRATE_TX {bandwidth:.0f} Hz ok"
        except Exception as e:  # noqa: BLE001  (driver errors arrive as generic exceptions)
            self.calibration = f"CALIBRATE_TX failed: {e}"
        self.calibration_log = _LOG[n:]
        return self.calibration

    def info(self):
        d, tx, ch = self.dev, self.TX, self.ch
        hw = d.getHardwareInfo()
        return {
            "driver": d.getDriverKey(), "hardware": d.getHardwareKey(), "hardware_info": dict(hw),
            "sample_rate": d.getSampleRate(tx, ch), "frequency": d.getFrequency(tx, ch),
            "frequency_components": {n: d.getFrequency(tx, ch, n) for n in d.listFrequencies(tx, ch)},
            "antenna": d.getAntenna(tx, ch), "bandwidth": d.getBandwidth(tx, ch),
            "gain": d.getGain(tx, ch), "gain_elements": {n: d.getGain(tx, ch, n) for n in d.listGains(tx, ch)},
            "clock_source": d.getClockSource(), "lo_locked": self._sensor("lo_locked"),
            "calibration_mode": self.mode, "calibration": self.calibration, "calibration_log": self.calibration_log,
            "dc_offset": str(d.getDCOffset(tx, ch)), "iq_balance": str(d.getIQBalance(tx, ch)),
        }

    def _sensor(self, key):
        try:
            return self.dev.readSensor(self.TX, self.ch, key)
        except Exception:  # noqa: BLE001
            return "unavailable"

    @staticmethod
    def driver_log():
        return list(_LOG)

    def transmit(self, blocks, duration_s, on_block=None, stop=None, unmute_gain=None):
        """Stream blocks (iterable of (tag, samples)) until duration_s of samples have been written
        or stop() returns true. Returns statistics; Ctrl-C stops cleanly.
        unmute_gain (amplifier path, task 0055): the radio is muted when called; it is unmuted at this gain only after the first
        block is in the running stream, and muted again before the stream is closed (also on errors), so the LO that a configured
        but idle TX emits (-16.5 dBm at gain 30) never reaches the amplifier at the operating gain."""
        s, d = self.soapy, self.dev
        fs = d.getSampleRate(self.TX, self.ch)
        if self.stream is None:
            self.setup_stream()
        stats = {"samples": 0, "blocks": 0, "underflows": 0, "write_errors": 0, "interrupted": False}
        limit = int(duration_s * fs)
        d.activateStream(self.stream)
        stats["start"] = time.time()
        try:
            for tag, x in blocks:
                buf = np.ascontiguousarray(x, np.complex64)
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
                if unmute_gain is not None and stats["blocks"] == 1:
                    self.unmute(unmute_gain)
                if on_block:
                    on_block(tag, buf)
                self._poll_status(stats)
                if stats["samples"] >= limit or (stop and stop()):
                    break
            # let the buffered samples play out before the stream is torn down
            time.sleep(max(0.0, stats["samples"] / fs - (time.time() - stats["start"])) + 0.05)
        except KeyboardInterrupt:
            stats["interrupted"] = True
        finally:
            stats["stop"] = time.time()
            try:
                if unmute_gain is not None:
                    self.mute()
            finally:
                self.close_stream()
        return stats

    def setup_stream(self):
        """Create the TX stream without starting it. With a simultaneous RX stream on the same board, set up
        both before activating either: adding a stream restarts LimeSuite's streamer and stalls a running TX."""
        self.stream = self.dev.setupStream(self.TX, self.soapy.SOAPY_SDR_CF32, [self.ch],
                                           TX_STREAM_ARGS | ({"skipCal": "true"} if self.skip_cal else {}))

    def _poll_status(self, stats):
        sr = self.dev.readStreamStatus(self.stream, timeoutUs=0)
        if sr.ret == self.soapy.SOAPY_SDR_UNDERFLOW:
            stats["underflows"] += 1

    def close_stream(self):
        if self.stream is not None:
            self.dev.deactivateStream(self.stream)
            self.dev.closeStream(self.stream)
            self.stream = None

    def close(self):
        """The TX chain keeps emitting LO leakage while the device object lives (measured -50 dBm at lowest
        gain); antenna NONE and the lowest gain silence it before the device is released."""
        self.close_stream()
        self.dev.setGain(self.TX, self.ch, self.dev.getGainRange(self.TX, self.ch).minimum())
        self.dev.setAntenna(self.TX, self.ch, "NONE")
        self.dev = None
