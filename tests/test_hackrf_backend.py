# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""HackRF backend of sounder.tx, the recorder and bench.hackrf_timing against fake SoapySDR devices (nothing radiated)."""
import json
import sys
import types

import numpy as np
import pytest

from bench import hackrf_timing as HT
from sounder import common as C
from sounder import hackrf as HR
from sounder import tx
from test_onair import FakeRadio, env  # noqa: F401  (env: fake relay board, injected LBT, table)
from test_record import fake as fake_rx, run as record_run  # noqa: F401


# -- operating-point mapping ------------------------------------------------------------------------------------------
def test_mapping_reproduces_measured_points():
    r = HR.settings_for(-10.0)
    assert (r["vga"], r["amp"]) == (40, True) and r["rms_dbfs"] == pytest.approx(-12.1, abs=0.1)
    r = HR.settings_for(0.0)
    assert (r["vga"], r["amp"]) == (47, True) and r["rms_dbfs"] == pytest.approx(-8.8, abs=0.1)
    r = HR.settings_for(-40.0)
    assert r["rms_dbfs"] <= -11.9 and r["rms_dbfs"] >= -13.0  # lowest gain that leaves the digital level at -12 dBFS or lower
    # the predicted power of the chosen row at the chosen level is the target
    for t in (-55, -30, -20, -10, -3, 0):
        r = HR.settings_for(t)
        assert r["table_row"]["cw_dbm"] + r["rms_dbfs"] - HR.CW_REF_DBFS == pytest.approx(t, abs=0.06)
        assert r["rms_dbfs"] <= HR.MAX_RMS_DBFS + 0.06 and r["rms_dbfs"] >= HR.MIN_RMS_DBFS


def test_mapping_refusals():
    with pytest.raises(HR.PowerLimitError, match="ADR 0013"):
        HR.settings_for(0.5)
    with pytest.raises(HR.PowerLimitError, match="largest measured"):
        HR.settings_for(3.0, allow_high_power=True)
    with pytest.raises(HR.PowerLimitError, match="below"):
        HR.settings_for(-90.0)
    with pytest.raises(ValueError, match="measured at"):
        HR.settings_for(-10.0, freq=432e6)


# -- fake HackRF through SoapySDR -------------------------------------------------------------------------------------
class _Res:
    def __init__(self, ret):
        self.ret = ret


class FakeHackrf:
    instances = []

    def __init__(self, args):
        self.args, self.calls, self.written, self.rate = args, [], [], {}
        self.gains, self.freq, self.bw, self.active = {}, {}, {}, set()
        FakeHackrf.instances.append(self)

    def setGainMode(self, d, c, auto): pass
    def setGain(self, d, c, name, v): self.calls.append(("gain", d, name, v)); self.gains[(d, name)] = v
    def getGain(self, d, c, name): return self.gains.get((d, name), 0.0)
    def listGains(self, d, c): return ["AMP", "VGA"]
    def setSampleRate(self, d, c, r): self.calls.append(("rate", d, r)); self.rate[d] = r
    def getSampleRate(self, d, c): return self.rate[d]
    def setBandwidth(self, d, c, b): self.bw[d] = b
    def getBandwidth(self, d, c): return self.bw[d]
    def setFrequency(self, d, c, f): self.calls.append(("freq", d, f)); self.freq[d] = f
    def getFrequency(self, d, c): return self.freq[d]
    def getAntenna(self, d, c): return "TX/RX"
    def getDriverKey(self): return "HackRF"
    def getHardwareKey(self): return "HackRF One"
    def getHardwareInfo(self): return {"serial_number": "abc"}
    def setupStream(self, d, fmt, ch): self.calls.append(("setup", d)); return ("stream", d)
    def activateStream(self, s): self.calls.append(("activate", s[1])); self.active.add(s[1])
    def deactivateStream(self, s): self.calls.append(("deactivate", s[1])); self.active.discard(s[1])
    def closeStream(self, s): self.calls.append(("close", s[1]))
    def close(self): self.calls.append(("devclose",))

    def writeStream(self, s, buffs, n, timeoutUs=0):
        assert s[1] == 0 and 0 in self.active
        k = min(n, 5000)
        self.written.append(np.array(buffs[0][:k]))
        return _Res(k)

    def readStream(self, s, buffs, n, timeoutUs=0):
        assert s[1] == 1 and 1 in self.active
        k = min(n, 1000)
        buffs[0][:k] = 0.1
        return _Res(k)


def fake_hackrf_soapy():
    m = types.ModuleType("SoapySDR")
    m.Device = FakeHackrf
    m.SOAPY_SDR_TX, m.SOAPY_SDR_RX, m.SOAPY_SDR_CF32 = 0, 1, "CF32"
    m.SOAPY_SDR_TIMEOUT = -1
    m.errToStr = str
    m.registerLogHandler = lambda handler: None
    m.getAPIVersion = lambda: "fake"
    m.getLibVersion = lambda: "fake"
    return m


def test_conducted_transmit_lowest_gain_first_and_log(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "SoapySDR", fake_hackrf_soapy())
    FakeHackrf.instances.clear()
    base = tmp_path / "tx"
    tx.main(["--device", "hackrf", "--transmit", "--conducted", "--duration", "0.2", "--out", str(base)])
    d = FakeHackrf.instances[-1]
    assert d.args == {"driver": "hackrf"}
    assert d.calls[0][:3] == ("gain", 0, "AMP") and d.calls[0][3] == 0.0 and d.calls[1][2:] == ("VGA", 0.0)  # lowest gain first
    assert d.gains[(0, "VGA")] == 0.0 and d.gains[(0, "AMP")] == 0.0  # and after close
    fs = C.SYMBOL_RATE * C.SPS
    assert d.rate[0] == pytest.approx(13 * fs)  # x13 inside
    x = np.concatenate(d.written)
    assert len(x) >= 0.2 * 13 * fs and np.max(np.abs(x)) < 1
    meta = json.loads(base.with_suffix(".sigmf-meta").read_text())["global"]
    assert meta["sounder:device"] == "hackrf"
    assert meta["sounder:hackrf"] == {"interpolation": 13, "device_rate": pytest.approx(13 * fs), "vga_db": 0.0, "amp": False}
    assert meta["sounder:radio"]["gain_elements"] == {"AMP": 0.0, "VGA": 0.0} and "HackRF" in meta["core:hw"]
    assert not base.with_suffix(".cf32").exists()


def test_conducted_vga_and_amp_options(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "SoapySDR", fake_hackrf_soapy())
    tx.main(["--device", "hackrf", "--transmit", "--conducted", "--duration", "0.1", "--gain", "12", "--hackrf-amp",
             "--out", str(tmp_path / "tx")])
    d = FakeHackrf.instances[-1]
    gain_calls = [c for c in d.calls if c[0] == "gain"]
    assert ("gain", 0, "VGA", 12.0) in gain_calls and ("gain", 0, "AMP", 14.0) in gain_calls
    meta = json.loads((tmp_path / "tx.sigmf-meta").read_text())["global"]
    assert meta["sounder:hackrf"]["vga_db"] == 12 and meta["sounder:hackrf"]["amp"] is True
    with pytest.raises(SystemExit):
        tx.parse_args(["--device", "hackrf", "--gain", "48"])
    with pytest.raises(SystemExit):
        tx.parse_args(["--hackrf-amp"])  # Lime default: the option needs --device hackrf


def test_dry_run_writes_iq_without_device(tmp_path, monkeypatch):
    monkeypatch.delitem(sys.modules, "SoapySDR", raising=False)
    monkeypatch.setattr(tx, "make_radio", lambda a: pytest.fail("dry run must not open a device"))
    base = tmp_path / "dry"
    tx.main(["--device", "hackrf", "--frames", "3", "--out", str(base)])
    assert base.with_suffix(".cf32").stat().st_size > 0
    g = json.loads(base.with_suffix(".sigmf-meta").read_text())["global"]
    assert g["sounder:device"] == "hackrf" and g["sounder:hackrf"]["amp"] is False and g["core:sample_rate"] == 226.4e3


# -- on air with a fake radio (same switch / log path as the Lime) ------------------------------------------------------
class FakeHackRadio(FakeRadio):
    def configure(self, fs, freq, vga, amp):
        self.calls["configure"] = (fs, freq, vga, amp)
        self.ev.append("configure")

    def info(self):
        fs, freq, vga, amp = self.calls["configure"]
        return {"device_rate": 13 * fs, "block_rate": fs, "bandwidth": 1.75e6, "frequency": freq,
                "gain_elements": {"AMP": 14.0 * amp, "VGA": vga}, "hardware_info": {"serial_number": "x"}}


@pytest.fixture
def hack_env(env, monkeypatch):  # noqa: F811
    def make_radio(a):
        env.radio = FakeHackRadio(env.ev)
        return env.radio
    monkeypatch.setattr(tx, "make_radio", make_radio)
    env.args = ["--device", "hackrf"] + env.args
    return env


def test_on_air_maps_power_to_vga_amp_level(hack_env):
    e = hack_env
    tx.main(e.args + ["--power-dbm", "-10"])
    assert e.ev == ["lbt", "radio_open", "mute", "switch:03", "configure", "transmit", "mute", "radio_close", "switch:00"]
    fs, freq, vga, amp = e.radio.calls["configure"]
    assert (freq, vga, amp) == (144.925e6, 40, True) and fs == 226.4e3
    r = json.loads(e.log.read_text())
    assert r["device"] == "hackrf" and r["hackrf_amp"] is True and r["gain"] == 40 and r["rms_dbfs"] == pytest.approx(-12.1, abs=0.1)
    assert r["callsign"] == "OE3TEC" and r["status"] == "ok"
    meta = json.loads((e.tmp / "tx.sigmf-meta").read_text())["global"]
    assert meta["sounder:hackrf"]["operating_point"]["vga"] == 40 and "HackRF" in meta["core:hw"]


@pytest.mark.parametrize("extra", [["--power-dbm", "0.5"], ["--power-dbm", "3", "--allow-high-power"], ["--power-dbm", "-90"],
                                   ["--gain", "10"], ["--rms-dbfs", "-12"], ["--hackrf-amp"]])
def test_on_air_refusals_touch_nothing(hack_env, extra):
    with pytest.raises(SystemExit):
        tx.main(hack_env.args + extra)
    assert hack_env.ev == [] and not hack_env.log.exists()


def test_on_air_needs_callsign_and_antenna_path(hack_env):
    args = [x for x in hack_env.args if x != "OE3TEC"]
    i = args.index("--callsign")
    with pytest.raises(SystemExit):
        tx.main(args[:i] + args[i + 1:])
    with pytest.raises(SystemExit):
        tx.main([x for x in hack_env.args if x not in ("--path", "antenna")])
    assert hack_env.ev == []


def test_power_schedule_never_above_power(hack_env):
    with pytest.raises(SystemExit):
        tx.parse_args(hack_env.args + ["--power-dbm", "-10", "--power-schedule", "-5:10"])
    tx.main(hack_env.args + ["--power-dbm", "-10", "--power-schedule", "-10:2,-15:2"])
    assert "transmit" in hack_env.ev


# -- recorder ---------------------------------------------------------------------------------------------------------
def test_recorder_hackrf_226k4_device_rate_is_integer_multiple(fake_rx, tmp_path):
    fake_rx.min_rate, fake_rx.gain_names = 1e6, ["LNA", "VGA", "AMP"]
    base, g, _ = record_run(tmp_path, "--device", "hackrf", "--rate", "226.4e3")
    dev = fake_rx.instances[-1]
    assert dev.rate == pytest.approx(9 * 226.4e3) and g["sounder:decimation"] == 9 and dev.rate >= 2e6
    assert g["core:sample_rate"] == 226.4e3 and g["sounder:device"] == "hackrf" and g["sounder:device_rate"] == pytest.approx(dev.rate)
    x = np.fromfile(base.with_suffix(".cf32"), np.complex64)
    assert len(x) == int(round(0.4 * 226.4e3))
    assert g["sounder:gain_elements"]["AMP"] == 0.0  # amplifier off by default


def test_recorder_hackrf_gain_options_and_metadata(fake_rx, tmp_path):
    fake_rx.min_rate, fake_rx.gain_names = 1e6, ["LNA", "VGA", "AMP"]
    _, g, _ = record_run(tmp_path, "--device", "hackrf", "--rate", "226.4e3", "--gain-elements", "LNA=24,VGA=16", "--amp")
    assert g["sounder:gain_elements"] == {"LNA": 24.0, "VGA": 16.0, "AMP": 14.0}
    assert g["sounder:driver"] == "hackrf" and g["sounder:agc"] is False and "sounder:rx_level" in g


# -- timing helper ----------------------------------------------------------------------------------------------------
def test_timing_rx_only_never_touches_tx(monkeypatch, tmp_path):
    FakeHackrf.instances.clear()
    out = tmp_path / "t.json"
    res = HT.main(["--reps", "3", "--json", str(out)], soapy=fake_hackrf_soapy())
    assert set(res["results"]) == {"open_to_first_rx", "rx_restart"}
    assert all(c[1] != 0 for d in FakeHackrf.instances for c in d.calls if c[0] in ("gain", "rate", "freq", "setup", "activate"))
    assert json.loads(out.read_text())["results"]["open_to_first_rx"]["total_s"]["n"] == 3
    assert HT.summarise([1, 2, 3, 4, 10]) == {"n": 5, "median_s": 3, "p90_s": 10, "min_s": 1, "max_s": 10}


def test_timing_transmit_needs_conducted_and_is_silent_by_default(tmp_path):
    for bad in (["--transmit"], ["--tx-vga", "5"], ["--transmit", "--conducted", "--tx-vga", "48"]):
        with pytest.raises(SystemExit):
            HT.parse_args(bad)
    FakeHackrf.instances.clear()
    res = HT.main(["--reps", "2", "--transmit", "--conducted"], soapy=fake_hackrf_soapy())
    assert {"tx_stream", "rx_to_tx", "tx_to_rx"} <= set(res["results"])
    d = FakeHackrf.instances[-1]
    assert d.calls[0] == ("gain", 0, "AMP", 0.0) and d.calls[1] == ("gain", 0, "VGA", 0.0)  # minimum TX gain before anything else
    assert all(abs(x).max() == 0 for x in d.written)  # zero samples
    assert all(v == 0.0 for k, v in d.gains.items() if k[0] == 0)  # VGA 0 / AMP off at all times and at the end
