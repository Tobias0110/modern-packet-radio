# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.listen: synthetic spectra through the stream processor, and a run against the fake RTL-SDR (no radio, RX only)."""
import json

import numpy as np
import pytest

from analysis import listen
from test_record import FakeRx, fake  # noqa: F401  (fake is a fixture)

FS, CENTER = 1.024e6, 144.925e6
N = int(FS)


def synth(seconds=12, on=(3, 4, 5), aprs=True, seed=1, planned_off=5e3):
    """Noise sigma 0.01 per component, 144.800 MHz carrier always, a carrier at 144.930 MHz in the seconds `on`."""
    rng = np.random.default_rng(seed)
    t = np.arange(N) / FS
    for s in range(seconds):
        x = 0.01 * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
        if aprs:
            x += 0.02 * np.exp(2j * np.pi * (144.8e6 - CENTER) * t)
        if s in on:
            x += 0.02 * np.exp(2j * np.pi * planned_off * t)
        yield x.astype(np.complex64)


def run(gen, **kw):
    lis = listen.Listener(FS, CENTER, raw_seconds=0, **kw)
    for x in gen:
        for i in range(0, N, 100_000 + 7):  # odd chunk size on purpose
            lis.feed(x[i:i + 100_007])
    return lis, lis.finish()


def test_occupancy_floor_carriers_verdict():
    lis, res = run(synth())
    assert res["psd_db"].shape == (12, 1024) and res["max_db"].shape == (12, 1024)
    st = listen.analyse(res, 10.0, CENTER)
    pl = st["planned"]
    assert pl["occupancy_power"] == pytest.approx(0.25, abs=1e-6) and pl["occupancy_peak"] == pytest.approx(0.25)
    assert pl["max_power_over_floor_db"] > 15 and not pl["free"]
    # floor: complex noise variance 2e-4 -> PSD 2e-4/fs = -97 dB re FS^2/Hz (Hann window, density scaling)
    assert np.median(st["floor"]) == pytest.approx(10 * np.log10(2e-4 / FS), abs=1.0)
    cars = {round(c["freq_hz"] / 1e3): c for c in st["carriers"]}
    aprs = cars[144800]
    assert aprs["persistent"] and aprs["label"] == "APRS 144.800" and aprs["fraction"] == 1.0
    tone = cars[144930]
    assert tone["fraction"] == pytest.approx(0.25) and not tone["persistent"]
    ch = {round(r["centre_hz"]): r for r in st["ch12k5"]}
    assert ch[144_800_000]["occupancy_power"] == 1.0
    assert ch[144_925_000]["occupancy_power"] == pytest.approx(0.25)
    assert ch[144_850_000]["occupancy_power"] == 0.0
    assert {round(r["centre_hz"]): r for r in st["ch25k"]}[144_925_000]["occupancy_peak"] == pytest.approx(0.25)


def test_free_channel_and_no_false_alarm():
    _, res = run(synth(on=()))
    st = listen.analyse(res, 10.0, CENTER)
    assert st["planned"]["free"] and st["planned"]["occupancy_power"] == 0 and st["planned"]["occupancy_peak"] == 0
    assert all(r["occupancy_peak"] == 0 for r in st["ch12k5"] if r["centre_hz"] != 144.8e6)
    # a carrier exactly at the tuned centre (DC spike) is flattened, not reported as activity
    _, res = run(synth(4, on=range(4), aprs=False, planned_off=0.0))
    assert listen.analyse(res, 10.0, CENTER)["planned"]["free"]


def test_clipping_count():
    def gen():
        for s, x in enumerate(synth(4, on=(), aprs=False)):
            if s == 2:
                x[1000:1100] = 1.0 + 0.0j        # 100 clipped samples
                x[2000:2050] = 0.0 - 1.0j        # 50 more
                x[3000] = 0.98 + 0.98j           # not clipped
            yield x
    _, res = run(gen())
    assert res["clip"][2] == pytest.approx(150 / N) and res["clip"][[0, 1, 3]].sum() == 0


def test_ppm_estimate():
    t = np.arange(1 << 22) / FS
    cal, ppm = 144.800e6, 12.0
    f_true = (cal * (1 + ppm * 1e-6)) - CENTER
    x = (0.1 * np.exp(2j * np.pi * f_true * t) + 0.01 * np.random.default_rng(2).standard_normal(len(t))).astype(np.complex64)
    r = listen.estimate_ppm(x, FS, CENTER, cal)
    assert r["ppm_error"] == pytest.approx(ppm, abs=0.02)


def test_trigger_snippets():
    got = {}
    lis = listen.Listener(FS, CENTER, raw_seconds=2, min_trigger_gap=3, on_snippet=lambda n, b, s: got.update({n: (len(b), s)}))
    for x in synth(14, on=(11, 12)):
        lis.feed(x)
    lis.finish()
    assert got["start"] == (2 * N * 2, 0) and got["end"][0] == 2 * N * 2
    assert got["trigger_00011s"] == (2 * N * 2, 11) and len(lis.triggers) == 1


def test_fake_device_run(fake, tmp_path):  # noqa: F811
    out, raw = tmp_path / "res", tmp_path / "raw"
    listen.main(["--duration", "3", "--out", str(out), "--raw-dir", str(raw), "--raw-seconds", "4", "--gain", "25",
                 "--ppm", "2", "--cal-freq", "144.85e6"])
    s = json.loads((out / "summary.json").read_text())
    dev = fake.instances[0]
    assert dev.args == {"driver": "rtlsdr"} and dev.auto is False and dev.closed and dev.stream_closed and dev.ppm == 2
    assert dev.fmt == "CU8" and s["stream_format"] == "CU8" and s["seconds"] == 3 and s["gain_db"] == 25
    assert s["clipping"]["mean_fraction"] == 0 and s["ppm_driver"] == 2
    assert abs(s["calibration"]["ppm_error"]) < 0.05
    car = max(s["carriers"], key=lambda c: c["mean_excess_db"])  # the fake's tone at tuned - 75 kHz (plus quantisation spurs)
    assert abs(car["freq_hz"] - 144.85e6) < 1500 and car["persistent"]
    assert s["planned_channel_free"] is True
    for f in ("occupancy_12k5.csv", "occupancy_25k.csv", "psd_timeseries.npz", "waterfall.png", "noise_floor.png",
              "occupancy.png"):
        assert (out / f).stat().st_size > 0
    z = np.load(out / "psd_timeseries.npz")
    assert z["psd_db"].shape == (3, 1024) and z["psd_db"].dtype == np.float16
    assert {"start", "end"} <= set(s["raw_snippets"]) and len(list(raw.glob("*.cs8"))) == 2


def test_cs8_device(fake, tmp_path, monkeypatch):  # noqa: F811
    """Driver without CU8 (the real SoapyRTLSDR offers CS8, CS16, CF32): native CS8, exact clip counting."""
    import sys

    class Cs8(FakeRx):
        def getStreamFormats(self, d, c): return ["CS8", "CF32"]

        def readStream(self, s, buffs, n, timeoutUs=0):
            k = min(n, 1000)
            t = (self.n_read + np.arange(k)) / self.rate
            tone = 100 * np.exp(2j * np.pi * -75e3 * t)
            buffs[0][:2 * k:2] = np.round(tone.real)
            buffs[0][1:2 * k:2] = np.round(tone.imag)
            if self.n_read < 50:
                buffs[0][0:2] = [-128, 127]  # one clipped sample
            self.n_read += k
            return type("R", (), {"ret": k})()

    sys.modules["SoapySDR"].SOAPY_SDR_CS8 = "CS8"
    monkeypatch.setattr(sys.modules["SoapySDR"], "Device", Cs8)
    listen.main(["--duration", "2", "--out", str(tmp_path), "--raw-seconds", "0"])
    s = json.loads((tmp_path / "summary.json").read_text())
    assert s["stream_format"] == "CS8" and s["clipping"]["seconds_with_clipping"] == 1
    assert s["clipping"]["mean_fraction"] == pytest.approx(0.5 / N)


def test_channel_parameter_and_lbt_rule():
    # default channel unchanged; a different channel sees the tone at 144.930 MHz only if it covers it
    _, res = run(synth(6, on=(1, 2), aprs=False))
    assert not listen.analyse(res, 10.0, CENTER)["planned"]["free"]
    other = listen.analyse(res, 10.0, CENTER, channel=(144.870e6, 144.904e6))["planned"]
    assert other["free"] and other["lo_hz"] == 144.870e6
    lis = listen.Listener(FS, CENTER, raw_seconds=0, channel=(144.870e6, 144.904e6))
    assert lis.freqs[lis.pmask].min() >= 144.870e6 and lis.freqs[lis.pmask].max() < 144.904e6
    assert listen.channel_occupied(listen.analyse(res, 10.0, CENTER)["planned"])
    assert not listen.channel_occupied(other)
    base = {"occupancy_power": 0.0, "occupancy_peak": 0.0, "max_power_over_floor_db": 3.0}
    assert not listen.channel_occupied(base)
    assert listen.channel_occupied(base | {"occupancy_peak": 0.02})
    assert listen.channel_occupied(base | {"occupancy_power": 0.02})
    assert listen.channel_occupied(base | {"max_power_over_floor_db": 10.5})


def test_listen_channel_fake_device(fake):  # noqa: F811
    st = listen.listen_channel(3, 144.925e6, 25.0)
    dev = fake.instances[0]
    assert dev.args == {"driver": "rtlsdr"} and dev.closed and dev.stream_closed and dev.freq == 144.925e6 + 200e3
    assert st["seconds"] == 3 and st["channel_hz"] == [144.925e6 - 17e3, 144.925e6 + 17e3]
    # the fake is a noiseless tone: its quantisation artefacts decide the verdict, so only the plumbing is checked
    assert st["occupancy_power"] == 0 and "clear" not in st and isinstance(listen.channel_occupied(st), bool)
    json.dumps(st)


def test_listen_channel_gain_check_runs_before_streaming(fake):  # noqa: F811
    seen = []
    st = listen.listen_channel(2, 144.925e6, 25.0, gain_check=seen.append)
    assert len(seen) == 1 and isinstance(seen[0], dict) and st["gain_elements"] == seen[0]

    def refuse(elements):
        raise RuntimeError("too insensitive")
    with pytest.raises(RuntimeError, match="too insensitive"):
        listen.listen_channel(2, 144.925e6, 25.0, gain_check=refuse)
    dev = fake.instances[-1]
    assert dev.closed and not dev.stream_closed  # aborted before the stream was set up
