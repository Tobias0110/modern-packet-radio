# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.record against a fake SoapySDR module (no radio, RX only)."""
import json
import sys
import types

import numpy as np
import pytest

from analysis import record

TONE = -75e3  # Hz, where the sounder signal would sit in the recording


class _Range:
    def __init__(self, lo, hi):
        self.lo, self.hi = lo, hi

    def minimum(self): return self.lo
    def maximum(self): return self.hi


class _Result:
    def __init__(self, ret):
        self.ret = ret


class FakeRx:
    """RX-only fake: any method not defined here (writeStream, setSampleRate on TX, ...) raises AttributeError."""
    instances = []
    min_rate = 225e3
    overflow_every = 0
    gain_names = ["TUNER"]

    def __init__(self, args):
        self.args, self.calls, self.n_read, self.reads, self.gain = args, [], 0, 0, 0.0
        self.closed = self.stream_closed = False
        FakeRx.instances.append(self)

    def _rx(self, d):
        assert d == 1, "non-RX direction used"

    def setSampleRate(self, d, c, r): self._rx(d); self.rate = r
    def getSampleRate(self, d, c): return self.rate
    def getSampleRateRange(self, d, c): return [_Range(self.min_rate, 3.2e6)]
    def setFrequency(self, d, c, f): self._rx(d); self.freq = f
    def getFrequency(self, d, c, name=None): return self.freq
    def setFrequencyCorrection(self, d, c, p): self._rx(d); self.ppm = p
    def setGainMode(self, d, c, auto): self._rx(d); self.auto = auto
    def setGain(self, d, c, *a):
        self._rx(d)
        if len(a) == 2:
            self.elements = {**getattr(self, "elements", {}), a[0]: a[1]}
        else:
            self.gain = a[0]
    def getGain(self, d, c, name=None): return getattr(self, "elements", {}).get(name, self.gain) if name else self.gain
    def listGains(self, d, c): return self.gain_names
    def getStreamFormats(self, d, c): return ["CF32", "CS16", "CU8"]
    def getHardwareInfo(self): return {"origin": "fake"}
    def getDriverKey(self): return "FakeRx"
    def getHardwareKey(self): return "FakeRx-hw"
    def setupStream(self, d, fmt, chans, args=None): self._rx(d); self.fmt = fmt; return "stream"
    def getStreamMTU(self, s): return 4096
    def activateStream(self, s): pass
    def deactivateStream(self, s): pass
    def closeStream(self, s): self.stream_closed = True
    def close(self): self.closed = True

    def readStream(self, s, buffs, n, timeoutUs=0):
        self.reads += 1
        if self.overflow_every and self.reads % self.overflow_every == 0:
            return _Result(-4)
        k = min(n, 1000)
        t = (self.n_read + np.arange(k)) / self.rate
        tone = (0.5 * np.exp(2j * np.pi * TONE * t)).astype(np.complex64)
        if self.fmt == "CU8":
            buffs[0][:2 * k:2] = np.round(127.5 + 127.5 * tone.real)
            buffs[0][1:2 * k:2] = np.round(127.5 + 127.5 * tone.imag)
        else:
            buffs[0][:k] = tone
        self.n_read += k
        return _Result(k)


@pytest.fixture
def fake(monkeypatch):
    FakeRx.instances, FakeRx.min_rate, FakeRx.overflow_every, FakeRx.gain_names = [], 225e3, 0, ["TUNER"]
    m = types.ModuleType("SoapySDR")
    m.Device = FakeRx
    m.SOAPY_SDR_RX, m.SOAPY_SDR_CF32, m.SOAPY_SDR_CU8 = 1, "CF32", "CU8"
    m.SOAPY_SDR_TIMEOUT, m.SOAPY_SDR_OVERFLOW = -1, -4
    m.errToStr = str
    m.getAPIVersion = lambda: "fake"
    m.getLibVersion = lambda: "fake"
    monkeypatch.setitem(sys.modules, "SoapySDR", m)
    return FakeRx


def run(tmp_path, *args):
    base = tmp_path / "rec"
    record.main(["--duration", "0.4", "--out", str(base), *args])
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())
    return base, meta["global"], meta["captures"][0]


def peak_hz(x, fs):
    return np.fft.fftfreq(len(x), 1 / fs)[np.argmax(np.abs(np.fft.fft(x)))]


def test_cf32_and_metadata(fake, tmp_path):
    base, g, cap = run(tmp_path, "--gain", "20.7", "--ppm", "3", "--gps", "track.gpx")
    x = np.fromfile(base.with_suffix(".cf32"), np.complex64)
    assert len(x) == int(0.4 * 250e3)
    assert abs(peak_hz(x, 250e3) - TONE) < 20
    assert g["core:sample_rate"] == 250e3 and g["core:datatype"] == "cf32_le"
    assert cap["core:frequency"] == pytest.approx(144.925e6 + 75e3)
    assert g["sounder:signal_offset_hz"] == -75e3 and g["sounder:nominal_offset_hz"] == -75e3
    assert g["sounder:gain_db"] == 20.7 and g["sounder:gain_elements"] == {"TUNER": 20.7}
    assert g["sounder:ppm"] == 3 and g["sounder:decimation"] == 1 and g["sounder:gps_file"] == "track.gpx"
    assert g["sounder:rx_level"]["rms_dbfs"] == pytest.approx(20 * np.log10(0.5), abs=0.1)
    assert g["sounder:duration_s"] == pytest.approx(0.4)
    dev = fake.instances[0]
    assert dev.args == {"driver": "rtlsdr"} and dev.auto is False
    assert dev.closed and dev.stream_closed


def test_ppm_default_per_device(fake, tmp_path):
    _, g, _ = run(tmp_path)
    assert g["sounder:ppm"] == 30.0 and fake.instances[-1].ppm == 30.0   # RTL-SDR default
    _, g, _ = run(tmp_path, "--ppm", "0")
    assert g["sounder:ppm"] == 0.0                                         # explicit 0 disables the correction
    _, g, _ = run(tmp_path, "--ppm", "12.5")
    assert g["sounder:ppm"] == 12.5
    assert record.parse_args(["--device", "hackrf"]).ppm == 0.0
    assert record.parse_args(["--device", "rtlsdr"]).ppm == 30.0


def test_decimation(fake, tmp_path):
    fake.min_rate = 2e6
    base, g, _ = run(tmp_path, "--device", "hackrf")
    x = np.fromfile(base.with_suffix(".cf32"), np.complex64)
    dev = fake.instances[0]
    assert dev.args == {"driver": "hackrf"} and dev.rate == 2e6
    assert len(x) == int(0.4 * 250e3)
    assert abs(peak_hz(x, 250e3) - TONE) < 20
    assert g["core:sample_rate"] == 250e3
    assert g["sounder:decimation"] == 8 and g["sounder:device_rate"] == 2e6


def test_hackrf_at_least_2_msps(fake, tmp_path):
    """The HackRF offers 1 MS/s, but noise aliases below 2 MS/s (task 0020): the recorder uses 2 MS/s and decimates by 8."""
    fake.min_rate = 1e6
    _, g, _ = run(tmp_path, "--device", "hackrf")
    assert fake.instances[0].rate == 2e6 and g["sounder:decimation"] == 8
    assert record.pick_rate([type("R", (), {"minimum": lambda s: 1e6, "maximum": lambda s: 20e6})()], 250e3) == (1e6, 4)


def test_hackrf_amp_from_gain_elements(fake, tmp_path):
    """AMP=14 in --gain-elements switches the amplifier on (it was reset to 0 without --amp before task 0020)."""
    fake.min_rate, fake.gain_names = 2e6, ["LNA", "VGA", "AMP"]
    _, g, _ = run(tmp_path, "--device", "hackrf", "--gain-elements", "AMP=14,LNA=40,VGA=20")
    assert g["sounder:gain_elements"] == {"LNA": 40.0, "VGA": 20.0, "AMP": 14.0}
    _, g, _ = run(tmp_path, "--device", "hackrf", "--gain-elements", "LNA=40,VGA=20")
    assert g["sounder:gain_elements"]["AMP"] == 0.0


def test_overflow_count(fake, tmp_path):
    fake.overflow_every = 7
    _, g, _ = run(tmp_path)
    assert g["sounder:overflows"] > 0


def test_cu8_and_refusal(fake, tmp_path):
    base, g, _ = run(tmp_path, "--format", "cu8", "--rate", "1.024e6")
    assert base.with_suffix(".cu8").stat().st_size == 2 * int(0.4 * 1.024e6)
    assert g["core:datatype"] == "cu8" and g["core:sample_rate"] == 1.024e6
    fake.min_rate = 2e6
    with pytest.raises(SystemExit):
        run(tmp_path, "--format", "cu8")


def test_no_tx_methods(fake, tmp_path):
    run(tmp_path)
    for name in ("writeStream", "setGainMode"):
        assert hasattr(fake, name) == (name == "setGainMode")  # the fake has no TX API at all
    # a TX call would have raised AttributeError or tripped the direction assert inside the run
    assert all(d.args["driver"] in ("rtlsdr", "hackrf") for d in fake.instances)
