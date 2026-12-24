# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Stage-B file tools (task 0075 item 4): the I2S frame file (tools/i2s_file.py, cpp/tools/i2s_file.h), the record / play tools of cpp-spike (file devices,
no ALSA) and the converter cpp/tools/stageb_convert.cpp (file -> rate adapter -> 226.4 kS/s) against the Python adapter model. The C++ parts are skipped
when no compiler / no built stageb_convert is found (build: python3 cpp/build.py release --build-dir cpp/build-stageb0075)."""
import glob
import json
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))

import i2s_file as IF  # noqa: E402
import make_stageb_synth as MS  # noqa: E402
from analysis import rate_adapter_0063 as RA  # noqa: E402


FC_HZ = {192000: 58e3, 150000: 52e3, 200000: 52e3}      # cut-offs of cpp/src/dsp/rate_adapter.h (report analysis/results/rate_adapter_0067/report.md)


def rates(rate):
    return RA.Rates(rate, fc_hz=FC_HZ[rate])


def envelope_peak(y, fs=226400.0, win_ms=10.0):
    """Start (s) of the 10 ms window of maximum power and its ratio to the median window power (dB)."""
    w = int(fs * win_ms / 1000)
    n = len(y) // w
    p = np.mean(np.abs(y[:n * w]).reshape(n, w) ** 2, axis=1)
    return int(np.argmax(p)) * win_ms / 1000, 10 * np.log10(p.max() / np.median(p))


def test_header_roundtrip_and_formats(tmp_path):
    rng = np.random.default_rng(1)
    iq = (rng.uniform(-0.9, 0.9, 1000) + 1j * rng.uniform(-0.9, 0.9, 1000))
    for order in ("iq", "qi"):
        for fmt in ("s32msb", "s24low"):
            p = tmp_path / f"{order}_{fmt}.i2sf"
            IF.write_frames(str(p), iq, 150000, order, fmt, flags=IF.FLAG_SLAVE, first_frame=12345, period_frames=128)
            hdr, words = IF.read_file(str(p))
            assert hdr["rate_hz"] == 150000 and hdr["order"] == order and hdr["fmt"] == fmt and hdr["first_frame"] == 12345
            assert hdr["flags"] == IF.FLAG_SLAVE and hdr["frame_count"] == 1000 and hdr["period_frames"] == 128
            assert os.path.getsize(p) == 64 + 8000
            back = IF.to_complex(words, hdr)
            lsb = 2 ** -31 if fmt == "s32msb" else 2 ** -23
            assert np.max(np.abs(back - iq)) <= lsb          # rounding to the word
            # an override of the order swaps I and Q
            swapped = IF.to_complex(words, hdr, order="qi" if order == "iq" else "iq")
            assert np.allclose(swapped, iq.imag + 1j * iq.real, atol=lsb)
    # s24low words are sign-extended low 24 bits
    w = IF.to_words(np.array([-0.5 + 0.25j]), "iq", "s24low")
    assert w[0, 0] == -4194304 and w[0, 1] == 2097152
    with pytest.raises(ValueError):
        IF.decode_header(b"XXXX" + bytes(60))


@pytest.mark.parametrize("rate", [150000, 192000])
def test_synthetic_burst_found_through_python_adapter(tmp_path, rate):
    x, info = MS.synth(rate, seconds=2.0, burst_at=0.8, snr_db=20.0, seed=2)
    p = str(tmp_path / "s.i2sf")
    IF.write_frames(p, x, rate)
    hdr, words = IF.read_file(p)
    y = RA.adapter(IF.to_complex(words, hdr), "rx", rt=rates(rate))
    assert len(y) == len(x) * rates(rate).l_rx // rates(rate).m_rx
    t, db = envelope_peak(y)
    assert info["burst_start_s"] - 0.01 <= t <= info["burst_end_s"] + 0.005
    assert db > 15
    xn, _ = MS.synth(rate, burst=False, seed=2)
    assert envelope_peak(RA.adapter(xn, "rx", rt=rates(rate)))[1] < 3       # noise only: no peak


# ---------------------------------------------------------------- C++ parts
def find_convert():
    env = os.environ.get("STAGEB_BIN")
    cands = [env] if env else []
    cands += sorted(glob.glob(os.path.join(REPO, "cpp", "build*", "native-release-vext", "bin", "stageb_convert")), key=os.path.getmtime, reverse=True)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


@pytest.fixture(scope="module")
def spike_tools(tmp_path_factory):
    cxx = shutil.which("g++")
    if not cxx:
        pytest.skip("no g++")
    out = tmp_path_factory.mktemp("spike")
    for t in ("i2s_rec", "i2s_play"):
        # cpp/tools/i2s_file.h uses the module's base (Span, fatal; task 0089 A.2): cpp/src on the include path, base/check.cpp compiled in
        r = subprocess.run([cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-DI2S_NO_ALSA", "-I", os.path.join(REPO, "cpp-spike", "src"),
                            "-I", os.path.join(REPO, "cpp", "src"), os.path.join(REPO, "cpp-spike", "src", t + ".cpp"),
                            os.path.join(REPO, "cpp", "src", "base", "check.cpp"), "-o", str(out / t)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    return out


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, **kw)


def raw_frames(n, seed=5):
    rng = np.random.default_rng(seed)
    return rng.integers(-2 ** 31, 2 ** 31 - 1, size=(n, 2), dtype=np.int64).astype("<i4")


def test_record_play_file_devices(tmp_path, spike_tools):
    rec, play = spike_tools / "i2s_rec", spike_tools / "i2s_play"
    w = raw_frames(5000)
    raw = tmp_path / "in.raw"
    raw.write_bytes(w.tobytes())
    out = tmp_path / "r.i2sf"
    r = run([rec, "--device", f"file:{raw}", "--out", out, "--rate", 150000, "--alsa-rate", 192000, "--frames", 4000, "--slave", "--channel-order", "qi",
             "--first-frame", 7, "--period", 128])
    assert r.returncode == 0, r.stderr
    hdr, words = IF.read_file(str(out))
    assert hdr["rate_hz"] == 150000 and hdr["order"] == "qi" and hdr["flags"] == IF.FLAG_SLAVE and hdr["first_frame"] == 7
    assert hdr["frame_count"] == 4000 and hdr["overruns"] == 0 and hdr["start_time_ns"] > 0
    assert np.array_equal(words, w[:4000])                         # stored as received, never reordered
    assert json.loads(r.stderr.decode())["frames"] == 4000
    # play to a file device: identical words, no underruns; --swap-slots exchanges the slots
    back = tmp_path / "back.raw"
    r = run([play, "--device", f"file:{back}", out])
    assert r.returncode == 0 and json.loads(r.stderr.decode())["underruns"] == 0
    assert back.read_bytes() == w[:4000].tobytes()
    r = run([play, "--device", f"file:{back}", "--swap-slots", out])
    assert np.array_equal(np.frombuffer(back.read_bytes(), "<i4").reshape(-1, 2), w[:4000, ::-1])
    # a pipe stands in for the device: stdin -> rec -> stdout -> play (-)
    p1 = subprocess.run([str(rec), "--device", "-", "--out", "-", "--rate", "192000", "--frames", "1000", "--quiet"], input=w[:1000].tobytes(), capture_output=True)
    assert p1.returncode == 0 and len(p1.stdout) == 64 + 8000
    hdr2 = IF.decode_header(p1.stdout)
    assert hdr2["rate_hz"] == 192000 and hdr2["frame_count"] == 0       # a pipe cannot be rewound: the length is the file length
    p2 = subprocess.run([str(play), "--device", "-", "--quiet", "-"], input=p1.stdout, capture_output=True)
    assert p2.returncode == 0 and p2.stdout == w[:1000].tobytes()


def test_underrun_counter_overrun_and_refusals(tmp_path, spike_tools):
    rec, play = spike_tools / "i2s_rec", spike_tools / "i2s_play"
    w = raw_frames(3000)
    IF.write_words(str(tmp_path / "f.i2sf"), w, 150000)
    back = tmp_path / "b.raw"
    r = run([play, "--device", f"file:{back}", "--inject-xrun-at", "128,1024", "--period", 128, tmp_path / "f.i2sf"])
    assert r.returncode == 3 and json.loads(r.stderr.decode())["underruns"] == 2      # counted, data still complete
    assert back.read_bytes() == w.tobytes()
    # an audio device needs --transmit; a missing device argument is a usage error
    r = run([play, "--device", "hw:0,0", tmp_path / "f.i2sf"])
    assert r.returncode == 2 and b"--transmit" in r.stderr
    assert run([play, tmp_path / "f.i2sf"]).returncode == 2
    assert run([rec, "--out", tmp_path / "x.i2sf", "--rate", 150000]).returncode == 2
    # overrun: stops (exit 3) unless --allow-gaps (flag set, counted)
    raw = tmp_path / "in.raw"
    raw.write_bytes(w.tobytes())
    r = run([rec, "--device", f"file:{raw}", "--out", tmp_path / "o1.i2sf", "--rate", 150000, "--frames", 3000, "--inject-xrun-at", 256, "--quiet"])
    assert r.returncode == 3
    assert IF.read_file(str(tmp_path / "o1.i2sf"))[0]["overruns"] == 1
    r = run([rec, "--device", f"file:{raw}", "--out", tmp_path / "o2.i2sf", "--rate", 150000, "--frames", 3000, "--inject-xrun-at", 256, "--allow-gaps", "--quiet"])
    hdr, words = IF.read_file(str(tmp_path / "o2.i2sf"))
    assert r.returncode == 0 and hdr["overruns"] == 1 and hdr["flags"] & IF.FLAG_GAPS and len(words) == 3000


@pytest.mark.parametrize("rate", [150000, 192000])
def test_stageb_convert_matches_python_adapter(tmp_path, spike_tools, rate):
    conv = find_convert()
    if conv is None:
        pytest.skip("stageb_convert not built (python3 cpp/build.py release --build-dir cpp/build-stageb0075)")
    x, info = MS.synth(rate, seconds=1.5, burst_at=0.5, snr_db=20.0, seed=4)
    p = str(tmp_path / "s.i2sf")
    # the record tool in the middle: raw device words -> file
    words = IF.to_words(x, "iq", "s32msb")
    raw = tmp_path / "dev.raw"
    raw.write_bytes(words.tobytes())
    r = run([spike_tools / "i2s_rec", "--device", f"file:{raw}", "--out", p, "--rate", rate, "--frames", len(x), "--quiet"])
    assert r.returncode == 0
    cf = tmp_path / "o.cf32"
    r = run([conv, p, cf])
    assert r.returncode == 0, r.stderr
    summary = json.loads(r.stdout.decode())
    y = np.fromfile(cf, dtype="<c8")
    hdr, w = IF.read_file(p)
    ref = RA.adapter(IF.to_complex(w, hdr), "rx", rt=rates(rate))
    assert len(y) == len(ref) == summary["samples_out"]
    assert np.max(np.abs(y - ref)) <= 2e-5 * np.max(np.abs(ref))                   # float32 against the double model
    assert info["burst_start_s"] - 0.01 <= summary["peak_window_start_ms"] / 1000 <= info["burst_end_s"] + 0.005 and summary["peak_to_median_db"] > 15
    # order override and conj: I / Q exchange and sign
    r = run([conv, p, tmp_path / "q.cf32", "--order", "qi", "--conj"])
    yq = np.fromfile(tmp_path / "q.cf32", dtype="<c8")
    refq = RA.adapter(IF.to_complex(w, hdr, order="qi", conj=True), "rx", rt=rates(rate))
    assert np.max(np.abs(yq - refq)) <= 2e-5 * np.max(np.abs(refq))
    assert run([conv, tmp_path / "missing.i2sf", cf]).returncode == 2
