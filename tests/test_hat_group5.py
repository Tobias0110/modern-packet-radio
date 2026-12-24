# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""HAT group 5 (task 0089 C.1): the marker stream and the delay estimator of g5_delay.py on synthetic captures (a fractional delay, the 20 kHz
beat, the LO leakage line, noise, slot shifts), detectors 1 and 2, the limits and the PC driver bench/hat_group5.py with a fake board (the end
step on every way out), the delay step of txcal.sh (text checks and refusals under a fake environment), i2s_duplex's file mode with file and
loop devices, the loop_table filter-delay option and the pi4_hat150 draft. No hardware."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
H88 = REPO / "tools" / "raspi-board" / "hat0088"
for p in (H88, REPO / "tools"):
    sys.path.insert(0, str(p))
import g5_delay as G5  # noqa: E402
import i2s_file as F  # noqa: E402
from bench import hat_group5 as HG  # noqa: E402

SH = (H88 / "txcal.sh").read_text()
F_CYC = G5.f_cyc_of(546)                     # the 0089 setup: 546 carrier words = 19 995.1 Hz


def slot_shift(z):
    """One stray 32-bit word: the pairs (Q[n-1], I[n]) (slotphase-detector-notes.md (a))."""
    w = np.empty(2 * len(z))
    w[0::2], w[1::2] = z.real, z.imag
    w = np.r_[0.0, w][:len(w)]
    return w[0::2] + 1j * w[1::2]


def chip(x, delay, f_cyc=F_CYC, gain_db=-55.0, lo_dbfs=-62.0, noise_dbfs=-88.0, tx_shift=False, rx_shift=False, seed=0):
    """A synthetic capture: x (+ tail) delayed by `delay` samples (band-limited), low-pass (the chip's filters, linear phase), scaled, shifted
    by the beat, plus the LO line at the beat and white noise."""
    rng = np.random.default_rng(seed)
    n = len(x) + int(0.06 * G5.RATE)
    xx = np.r_[x, np.zeros(n - len(x))]
    if tx_shift:
        xx = slot_shift(xx)
    nf = 1 << int(np.ceil(np.log2(2 * n)))
    f = np.fft.fftfreq(nf)
    y = np.fft.ifft(np.fft.fft(xx, nf) * np.exp(-2j * np.pi * f * delay) * (np.abs(f) < 0.4))[:n] * 10 ** (gain_db / 20)
    k = np.arange(n)
    y = y * np.exp(2j * np.pi * f_cyc * k + 0.7j) + 10 ** (lo_dbfs / 20) * np.exp(2j * np.pi * f_cyc * k + 0.3j)
    y = y + 10 ** (noise_dbfs / 20) / np.sqrt(2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    return slot_shift(y) if rx_shift else y


@pytest.fixture(scope="module")
def stream():
    return G5.make_stream()


# ---- the stream ---------------------------------------------------------------------------------------------------------------------------------
def test_marker_sequences_and_mirror_rejection():
    for taps in G5.PN_TAPS:
        m = G5.mseq(taps=taps)
        assert len(m) == 511 and (m > 0).sum() == 256                       # an m-sequence: period 511, balanced
    mk = G5.marker()
    assert abs(np.max(np.abs(mk)) - 10 ** (-12 / 20)) < 1e-12
    z = np.r_[mk, np.zeros(200)]
    direct, mirror = np.abs(G5.xcorr(z, mk)).max(), np.abs(G5.xcorr(z, np.conj(mk))).max()
    assert 20 * np.log10(mirror / direct) < -15                              # the conjugate marker does not look like the marker


def test_stream_layout_and_levels(tmp_path, stream):
    x, lay = stream
    assert lay["markers"] == [3000, 18000, 33000] and lay["zeros"][1] - lay["zeros"][0] == G5.DET_N
    assert np.all(x[lay["zeros"][0] - lay["guard"]:lay["zeros"][1] + lay["guard"]] == 0)
    assert np.max(np.abs(x)) <= 10 ** (-12 / 20) + 1e-12
    info = G5.write_stream(tmp_path / "s.i2sf")
    hdr, w = F.read_file(tmp_path / "s.i2sf")
    assert hdr["rate_hz"] == 150000 and len(w) == info["frames"] == len(x)
    with pytest.raises(ValueError):
        G5.make_stream(dbfs=0.0)


# ---- the delay estimator and the detectors ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("delay", [3.71, 812.37, 1000.0, 1499.5])
def test_delay_estimator_fraction_of_a_sample(stream, delay):
    x, lay = stream
    r = G5.analyse(chip(x, delay, seed=int(delay)), x, lay, F_CYC, 10000.0)
    assert r["markers_found"] == 3 and abs(r["delay_samples"] - delay) < 0.05 and r["marker_spread_samples"] < 0.05
    assert abs(r["delay_ms"] - delay / 150.0) < 1e-3 and abs(r["gain_db"] + 55.0) < 0.5 and r["slot_phase"] == "0"
    assert r["det1"]["decision"] == "in place" and r["det2"]["decision"] == "in place" and r["det1"]["tnr_100hz_db"] > 40


def test_delay_independent_of_the_level_and_noise(stream):
    """The cable path through 40 dB (20 dB more noise relative) gives the same delay as the loop: the estimator does not depend on the path."""
    x, lay = stream
    a = G5.analyse(chip(x, 640.25, gain_db=-55.0, seed=1), x, lay, F_CYC, 10000.0)
    b = G5.analyse(chip(x, 640.25, gain_db=-75.0, seed=2), x, lay, F_CYC, 10000.0)
    assert abs(a["delay_samples"] - b["delay_samples"]) < 0.1 and a["gain_db"] - b["gain_db"] > 19


def test_slot_shifts_and_detectors(stream):
    x, lay = stream
    t = G5.analyse(chip(x, 500.2, tx_shift=True), x, lay, F_CYC, 10000.0)
    assert t["slot_phase"] == "shifted" and t["det1"]["decision"] == "in place" and t["det2"]["decision"] == "shifted"
    r = G5.analyse(chip(x, 500.2, rx_shift=True), x, lay, F_CYC, 10000.0)
    assert r["slot_phase"] == "shifted" and r["det1"]["decision"] == "shifted" and r["det2"]["decision"] == "in place" and r["det2"]["rx_conjugated"]


def test_undecided_without_a_line(stream):
    x, lay = stream
    r = G5.analyse(chip(x, 300.0, gain_db=-200.0, lo_dbfs=-300.0), x, lay, F_CYC, 10000.0)
    assert r["markers_found"] == 0 and r["delay_samples"] is None and r["slot_phase"] == "no marker"
    assert r["det1"]["decision"] == "undecided" and r["det2"]["decision"] == "undecided"


# ---- i2s_duplex file mode (PC devices) ----------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def duplex(tmp_path_factory):
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("no g++")
    out = tmp_path_factory.mktemp("dup") / "i2s_duplex"
    src = REPO / "cpp-spike" / "src"
    r = subprocess.run([gxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-I" + str(src), "-I" + str(REPO / "cpp" / "src"), "-DI2S_NO_ALSA",
                        str(src / "i2s_duplex.cpp"), str(REPO / "cpp" / "src" / "base" / "check.cpp"), "-o", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out


@pytest.mark.parametrize("slots", [0, 154, 155])
def test_duplex_file_mode_loop_device(tmp_path, duplex, stream, slots):
    G5.write_stream(tmp_path / "s.i2sf")
    cap = tmp_path / "cap_000.i2sf"
    r = subprocess.run([str(duplex), "--play-file", str(tmp_path / "s.i2sf"), "--cap-file", str(cap), "--summary", str(tmp_path / "cap_000.json"),
                        "--play-device", "file:" + str(tmp_path / "played.raw"), "--cap-device", "loop:%d" % slots, "--tail-ms", "60", "--quiet"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    s = json.loads((tmp_path / "cap_000.json").read_text())
    hdr, w = F.read_file(cap)
    _, wi = F.read_file(tmp_path / "s.i2sf")
    assert s["exit"] == 0 and s["xruns_capture"] == 0 and s["align"]["basis"] == "file" and s["captured_frames"] == len(w) >= len(wi) + 9000
    assert np.array_equal(w.reshape(-1)[slots:slots + wi.size], wi.reshape(-1)) and not w.reshape(-1)[:slots].any()
    played = np.fromfile(tmp_path / "played.raw", dtype="<i4")
    assert np.array_equal(played[:wi.size], wi.reshape(-1)) and not played[wi.size:].any()
    x, lay = stream
    g = G5.analyse_file(cap, F.to_complex(wi, hdr), lay, 0.0, 10000.0)
    if slots % 2 == 0:
        assert abs(g["delay_samples"] - slots / 2) < 0.02 and g["slot_phase"] == "0"
    else:
        assert g["slot_phase"] == "shifted"
    assert g["duplex"]["exit"] == 0 and g["duplex"]["linked"] is True


def test_duplex_refuses_alsa_without_transmit_and_mixed_devices(tmp_path, duplex):
    G5.write_stream(tmp_path / "s.i2sf")
    base = [str(duplex), "--play-file", str(tmp_path / "s.i2sf"), "--cap-file", str(tmp_path / "c.i2sf")]
    r = subprocess.run(base + ["--play-device", "hw:1,1", "--cap-device", "hw:1,0"], capture_output=True, text=True)
    assert r.returncode == 2 and "--transmit" in r.stderr
    r = subprocess.run(base + ["--play-device", "null", "--cap-device", "hw:1,0"], capture_output=True, text=True)
    assert r.returncode == 2 and "mixed" in r.stderr
    r = subprocess.run(base + ["--play-device", "null"], capture_output=True, text=True)
    assert r.returncode == 2


# ---- the PC driver ------------------------------------------------------------------------------------------------------------------------------
def test_limits_and_plan():
    p, why = HG.prediction(-12.0, 40.0)
    assert abs(p - (-0.52)) < 0.05 and why is None                         # J1 -40.5 dBm
    p2, why2 = HG.prediction(-1.0, 40.0, gain=(3, 15))
    assert why2 and "J1" in why2 or "limit" in (why2 or "")
    a = HG.parse(["plan"])
    rows = {r["loop"]: r for r in HG.plan_rows(a)}
    assert rows["rf"]["pred_j1_dbm"] <= -30 and rows["rf"]["rx"][0] == 6 and rows["cable"]["rx_peak_dbfs"] <= -12
    assert rows["dig"]["rx"] == [6, 0]
    with pytest.raises(SystemExit):
        HG.parse(["delay", "--pads-db", "30"])
    with pytest.raises(SystemExit):
        HG.parse(["delay", "--batch", "41"])


class FakeRunner:
    """The board: synthetic captures through g5_delay.analyse, the '#g5' lines of txcal.sh delay; records the calls."""

    def __init__(self, stream, delay=812.4, fail=None, n=None):
        self.stream, self.d, self.fail, self.n, self.calls = stream, delay, fail, n, []

    def setup(self, res, rx):
        self.calls.append(("setup", tuple(rx)))

    def delay(self, args, timeout):
        self.calls.append(("delay", list(args)))
        if self.fail == "interrupt":
            raise KeyboardInterrupt
        x, lay = self.stream
        n = self.n or int(args[args.index("--starts") + 1])
        lines = ["Placement: i2s_duplex (I/O thread, play and capture) on core 2, SCHED_FIFO 80 (fake)"]
        for i in range(n):
            g = G5.analyse(chip(x, self.d + 0.01 * (i % 3), seed=i), x, lay, F_CYC, 10000.0)
            g["start"] = i
            g["duplex"] = {"exit": 0, "linked": True, "align": {"basis": "linked", "trigger_diff_ns": 0, "play_ahead_est_frames": 48 + i % 2},
                           "xruns_capture": 0, "xruns_playback": 0, "temp_c": 40.0}
            lines.append("#g5 " + json.dumps(g))
        return (2 if self.fail == "rc" else 0), lines

    def end(self, res):
        self.calls.append(("end",))
        return True


def run_fake(tmp_path, stream, *argv, **kw):
    a = HG.parse(["delay", "--no-write", "--fake-commit", "--out", str(tmp_path), *argv])
    run = FakeRunner(stream, **kw)
    rc = HG.run_delay(a, run)
    return rc, a.last_result, run


def test_driver_rows_summary_and_end(tmp_path, stream):
    rc, res, run = run_fake(tmp_path, stream, "--loop", "rf", "--starts", "6", "--batch", "3")
    assert rc == 0 and run.calls[-1] == ("end",) and res["end_ok"]
    args = next(c[1] for c in run.calls if c[0] == "delay")
    assert "--rfloop" in args and args[args.index("--pred-dbm") + 1] == "-0.52" and args[args.index("--batch") + 1] == "3"
    s = res["summary"]
    assert s["used"] == 6 and abs(s["delay_samples"]["median"] - 812.41) < 0.05 and s["detectors_pass"] and s["tnr_pass"]
    assert s["slot_phase"] == {"0": 6} and s["play_ahead_est_frames"]["median"] == 48.5
    rc, res, run = run_fake(tmp_path, stream, "--loop", "dig", "--starts", "2")
    args = next(c[1] for c in run.calls if c[0] == "delay")
    assert "--digloop" in args and "rx-only" in args and "--pred-dbm" not in args


@pytest.mark.parametrize("fail", ["rc", "interrupt"])
def test_driver_end_on_every_way_out(tmp_path, stream, fail):
    if fail == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            run_fake(tmp_path, stream, "--starts", "2", fail=fail)
        return
    rc, res, run = run_fake(tmp_path, stream, "--starts", "3", fail=fail, n=2)
    assert rc == 1 and run.calls[-1] == ("end",) and "exit 2" in res["stop"]


def test_end_after_an_interrupt_is_called(tmp_path, stream):
    a = HG.parse(["delay", "--no-write", "--fake-commit", "--out", str(tmp_path), "--starts", "2"])
    run = FakeRunner(stream, fail="interrupt")
    with pytest.raises(KeyboardInterrupt):
        HG.run_delay(a, run)
    assert run.calls[-1] == ("end",) and a.last_result["stop"].startswith("interrupted")


def test_compare_paths_and_profile_fields():
    a = {"delay_samples": {"median": 812.40, "std": 0.01}, "gain_db": {"median": -55.0}}
    b = {"delay_samples": {"median": 812.43, "std": 0.02}, "gain_db": {"median": -60.0}}
    c = HG.compare_paths(a, b)
    assert c["same_delay"] and abs(c["gain_diff_db"] - 5.0) < 1e-9
    assert not HG.compare_paths(a, {"delay_samples": {"median": 813.0, "std": 0.01}, "gain_db": {"median": -60.0}})["same_delay"]
    f = HG.profile_fields({"rf": {"delay_samples": {"median": 750.0, "std": 0.0}, "play_ahead_est_frames": {"median": 48.0, "std": 1.0},
                                  "slot_phase": {"0": 100}, "det1": {"in place": 100}, "det2": {"in place": 100}, "starts": 100}})
    assert "5.000 ms" in f[0]["measured"] and f[0]["status"].startswith("measured")


def test_pi4_hat150_draft():
    from tnc import hwprofile
    d = HG.pi4_hat150_draft(0.005)
    assert abs(d["chip"]["rx_filter_delay_s"] - (0.005 - 53 / 150000)) < 1e-12 and d["chip"]["tx_filter_delay_s"] == 0.0
    assert d["hw"].name == "pi4_hat150" and abs(d["hw"].decode_c0_s - hwprofile.PI4_BATCH_NEON.decode_c0_s - 2 * (128 / 150000 - 128 / 192000)) < 1e-6
    # the preset was added from the measured device rate (task 0089 C.1, commit 19d3fdc): its c0 equalled the draft's. Since task 0091 H.4 the preset runs V3b: the draft (batch
    # NEON, V3b off) differs by the V3b-on fit's c0 (4.054 ms) minus the V3b-off fit's c0 (4.608 ms of the preset it was drafted from) and by nothing else
    assert abs(hwprofile.PRESETS["pi4_hat150"].decode_c0_s - d["hw"].decode_c0_s - (0.004054 - 0.004608)) < 2e-6
    assert d["loop_table_args"][:2] == ["--rx-filter-delay-ms", "%.3f" % ((0.005 - 53 / 150000) * 1e3)]


# ---- txcal.sh delay ------------------------------------------------------------------------------------------------------------------------------
def function_body(name):
    m = re.search(r"^%s\(\) \{[^\n]*\n(.*?)^\}" % re.escape(name), SH, re.M | re.S)
    assert m, name
    return m.group(1)


def test_delay_step_text():
    step = re.search(r"^delay\)\n(.*?)^(?:play|rxfloor)\)", SH, re.M | re.S).group(1)
    assert step.index("predict") < step.index("run_burst") and step.index("pre_state") < step.index("run_burst")
    assert "--starts" in step and "g5_delay.py" in step and step.rstrip().endswith("finish txcal_delay ;;")
    assert step.rindex("tx_off_check") > step.index("run_burst") and step.rindex("pa_row1") > step.rindex("tx_off_check") and "TEMP_STOP_MC" in step
    b = function_body("burst")
    loop = b[b.index('if [ -n "$starts" ]; then\n        local i k t'):]
    assert loop.index("TEMP_STOP_MC") < loop.index("i2s_duplex") and loop.index("chip_tx_off") < loop.index("exit $prc")
    assert "--transmit --core 2 --fifo 80" in loop and "taskset -c 2 chrt -f 80" in loop
    assert b.index("--starts 1..40") < b.index("burst_evidence") < b.index("ctl --allow-tx")
    assert "dig_loopback_en 1" in b and "& 0x08" in b


@pytest.fixture
def no_stray_work_dir():
    d = REPO / "hat0088"                    # txcal.sh makes $WORK/hat0088 (WORK = the repository here)
    existed = d.exists()
    yield
    if not existed and d.exists():
        shutil.rmtree(d)


@pytest.mark.parametrize("extra,why", [(["--mode", "0x03"], "0x03 only with --digloop"),
                                       (["--mode", "0x0F", "--starts", "41"], "--starts 1..40"),
                                       (["--mode", "0x0F", "--starts", "40"], "exceed 60 s"),
                                       (["--mode", "0x0F", "--starts", "3"], "--capdir DIR"),
                                       (["--mode", "0x0F", "--rfloop", "--digloop"], "together")])
def test_burst_delay_refusals_before_any_register(tmp_path, no_stray_work_dir, extra, why):
    fake = tmp_path / "bin"
    fake.mkdir()
    f = tmp_path / "x.i2sf"
    G5.write_stream(f)
    env = {"PATH": f"{fake}:/usr/bin:/bin", "PLACED": "1", "PLACE_NOT_PRODUCT": "1", "PLACE_BOARD": "nanopi", "HOME": str(tmp_path)}
    secs = "1.5" if "40" in extra else "0.4823"
    r = subprocess.run(["bash", str(H88 / "txcal.sh"), "_burst", str(f), secs, "--txfe1", "0", *extra], capture_output=True, text=True, env=env, timeout=60,
                       cwd=tmp_path)
    assert r.returncode == 2 and why in r.stdout and "#tx on" not in r.stdout and "--allow-tx" not in r.stdout


# ---- loop_table ----------------------------------------------------------------------------------------------------------------------------------
class _Stop(Exception):
    pass


def _cases_of(monkeypatch, argv):
    import tools.loop_table as LT
    got = {}

    def pmap(fn, cases, jobs=None):
        got["cases"] = cases
        raise _Stop
    monkeypatch.setattr(LT.parallel, "pmap", pmap)
    with pytest.raises(_Stop):
        LT.main(argv)
    return got["cases"]


def test_loop_table_filter_delay_option(monkeypatch, tmp_path):
    base = _cases_of(monkeypatch, ["--out", str(tmp_path), "--scenarios", "AWGN"])
    assert base and all("chip" not in c for c in base)                       # default: the cases are the old ones (bit-identical runs)
    opt = _cases_of(monkeypatch, ["--out", str(tmp_path), "--scenarios", "AWGN", "--rx-filter-delay-ms", "4.2"])
    assert [dict(c, chip=None) for c in opt] == [dict(c, chip=None) for c in base]
    assert all(c["chip"] == {"rx_filter_delay_s": pytest.approx(0.0042)} for c in opt)
    from sim.iqloop.chip import ChipParams
    assert ChipParams(**opt[0]["chip"]).rx_filter_delay_s == pytest.approx(0.0042) and ChipParams().rx_filter_delay_s == 0.007
