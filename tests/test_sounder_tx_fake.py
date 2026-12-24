# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Transmit path against a fake SoapySDR module (no radio needed, nothing radiated)."""
import json
import sys
import types

import numpy as np

from sounder import common as C
from sounder import tx


class _Range:
    def __init__(self, lo, hi):
        self.lo, self.hi = lo, hi

    def minimum(self):
        return self.lo


class _Result:
    def __init__(self, ret):
        self.ret = ret


class FakeDevice:
    instances = []

    def __init__(self, args):
        self.args, self.gain, self.written, self.settings = args, None, [], {}
        self.rate = self.freq = self.bw = None
        self.active = False
        FakeDevice.instances.append(self)

    def setSampleRate(self, d, c, r): self.rate = r
    def getSampleRate(self, d, c): return self.rate
    def setFrequency(self, d, c, f): self.freq = f
    def getFrequency(self, d, c, name=None): return self.freq
    def listFrequencies(self, d, c): return ["RF", "BB"]
    def setAntenna(self, d, c, a): self.antenna = a
    def getAntenna(self, d, c): return "BAND1"
    def setBandwidth(self, d, c, b): self.bw = b
    def getBandwidth(self, d, c): return self.bw or 5e6
    def getGainRange(self, d, c): return _Range(-12.0, 64.0)
    def setGain(self, d, c, g): self.gain = g
    def setDCOffset(self, d, c, v): self.dc = v
    def getDCOffset(self, d, c): return getattr(self, "dc", 0j)
    def getIQBalance(self, d, c): return 1 + 0j
    def setIQBalance(self, d, c, v): pass
    def getGain(self, d, c, name=None): return self.gain
    def listGains(self, d, c): return ["PAD", "IAMP"]
    def writeSetting(self, d, c, k, v): self.settings[k] = v
    def setClockSource(self, s): self.clock = s
    def getClockSource(self): return "internal"
    def readSensor(self, d, c, k): return "true"
    def getHardwareInfo(self): return {"boardSerialNumber": "0x1dbb79bb097f95"}
    def getDriverKey(self): return "FakeLime"
    def getHardwareKey(self): return "LimeSDR-Mini_v2"
    def setupStream(self, d, fmt, chans, args=None): return "stream"
    def activateStream(self, s): self.active = True
    def deactivateStream(self, s): self.active = False
    def closeStream(self, s): pass
    def readStreamStatus(self, s, timeoutUs=0): return _Result(-1)

    def writeStream(self, s, buffs, n, timeoutUs=0):
        assert self.active
        k = min(n, 3000)  # partial writes, like a real driver
        self.written.append(np.array(buffs[0][:k]))
        return _Result(k)


def fake_soapy():
    m = types.ModuleType("SoapySDR")
    m.Device = FakeDevice
    m.SOAPY_SDR_TX, m.SOAPY_SDR_CF32 = 0, "CF32"
    m.SOAPY_SDR_TIMEOUT, m.SOAPY_SDR_UNDERFLOW = -1, -7
    m.errToStr = str
    m.registerLogHandler = lambda handler: None
    m.getAPIVersion = lambda: "fake"
    m.getLibVersion = lambda: "fake"
    return m


def test_conducted_transmit_with_fake_radio(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "SoapySDR", fake_soapy())
    FakeDevice.instances.clear()
    base = tmp_path / "tx"
    tx.main(["--transmit", "--conducted", "--duration", "0.2", "--out", str(base)])
    dev = FakeDevice.instances[-1]
    x = np.concatenate(dev.written)
    fs = C.SYMBOL_RATE * C.SPS
    assert dev.rate == fs and dev.freq == C.CENTER_FREQ
    assert dev.gain == -12.0  # lowest gain by default and after close
    assert "CALIBRATE_TX" not in dev.settings  # default mode 'stored' never runs the chip calibration
    assert len(x) >= 0.2 * fs
    assert np.max(np.abs(x)) < 1
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())["global"]
    assert meta["sounder:stats"]["first_counter"] == 0
    assert meta["sounder:stats"]["samples"] == len(x)
    assert meta["sounder:radio"]["antenna"] == "BAND1"
    assert not base.with_suffix(".cf32").exists()


def test_lookup_correction():
    from sounder.lime import lookup_correction
    table = {"0xabc": [{"freq_hz": 144.925e6, "entries": [
        {"gain_max": 52, "dc": [-0.67, -0.25]}, {"gain_max": 58, "dc": [-0.5, -0.2]}]}]}
    assert lookup_correction(table, "0xabc", 144.925e6, 16) == complex(-0.67, -0.25)
    assert lookup_correction(table, "0xabc", 145.3e6, 56) == complex(-0.5, -0.2)
    assert lookup_correction(table, "0xabc", 144.925e6, 64) is None
    assert lookup_correction(table, "0xabc", 432e6, 16) is None
    assert lookup_correction(table, "0xdef", 144.925e6, 16) is None
