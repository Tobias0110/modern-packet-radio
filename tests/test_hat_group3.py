# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0086 item E (HAT group 3): the capture analysis tools/raspi-board/hat0084/g3_analyse.py on synthetic I2S frame files, and the level
gate and X1 response arithmetic of bench/hat_group3.py (no hardware)."""
import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools" / "raspi-board" / "hat0084"))
import g3_analyse as G  # noqa: E402
from bench import hat_group3 as H  # noqa: E402

FS = 150000


def write_i2s(path, x, order=0, fmt=0):
    """x complex, full scale 1.0 -> an I2S frame file as i2s_rec writes it (slot 0 = I for order 0)."""
    scale = 2.0 ** 31 if fmt == 0 else 2.0 ** 23
    i = np.clip(np.round(x.real * scale), -scale, scale - 1).astype("<i4")
    q = np.clip(np.round(x.imag * scale), -scale, scale - 1).astype("<i4")
    slots = np.stack([i, q] if order == 0 else [q, i], axis=1)
    hdr = struct.pack("<IHHIBBBBQQQII", 0x46533249, 1, 64, FS, 32, order, fmt, 1, 0, len(x), 0, 0, 128).ljust(64, b"\0")
    path.write_bytes(hdr + slots.tobytes())


def tone(f, amp, n=FS // 4, image_db=None, noise=1e-5, seed=1):
    t = np.arange(n) / FS
    x = amp * np.exp(2j * np.pi * f * t)
    if image_db is not None:
        x += amp * 10 ** (-image_db / 20) * np.exp(-2j * np.pi * f * t)
    rng = np.random.default_rng(seed)
    return x + noise * (rng.standard_normal(n) + 1j * rng.standard_normal(n))


def test_tone_sign_level_and_image(tmp_path):
    p = tmp_path / "a.i2s"
    write_i2s(p, tone(10.4e3, 0.1, image_db=30.0))
    x, h = G.read_i2s(p)
    m = G.tone_metrics(x, h["rate"])
    assert m["phase"] == 1
    assert abs(m["tone_hz"] - 10.4e3) < 10
    assert abs(m["tone_dbfs"] - 20 * np.log10(0.1)) < 0.2          # -20 dBFS: amplitude 0.1 of full scale
    assert abs(m["image_db"] - 30.0) < 0.5
    assert m["floor_dbfs_hz"] < -120


def test_swapped_slots_mirror_the_tone(tmp_path):
    """I and Q exchanged in the slots (a one-slot shift of the frame): the tone is found at -offset, phase -1."""
    x = tone(10e3, 0.05)
    p = tmp_path / "s.i2s"
    write_i2s(p, x.imag + 1j * x.real)
    y, h = G.read_i2s(p)
    m = G.tone_metrics(y, h["rate"])
    assert m["phase"] == -1 and abs(m["tone_hz"] + 10e3) < 10


def test_channel_order_and_s24_format(tmp_path):
    p = tmp_path / "o.i2s"
    write_i2s(p, tone(10e3, 0.2), order=1, fmt=1)                  # slot 0 = Q in the file header: the reader puts I first again
    x, h = G.read_i2s(p)
    m = G.tone_metrics(x, h["rate"])
    assert m["phase"] == 1 and abs(m["tone_dbfs"] - 20 * np.log10(0.2)) < 0.2


def test_noise_only_is_undecided(tmp_path):
    p = tmp_path / "n.i2s"
    write_i2s(p, tone(10e3, 0.0, noise=1e-3))
    x, h = G.read_i2s(p)
    assert G.tone_metrics(x, h["rate"])["phase"] == 0


def test_starts_cli_counts_phases(tmp_path):
    files = []
    for k, swap in enumerate([False, False, True]):
        x = tone(10e3, 0.1, seed=k)
        p = tmp_path / f"s{k}.i2s"
        write_i2s(p, (x.imag + 1j * x.real) if swap else x)
        files.append(str(p))
    (tmp_path / "bad.i2s").write_bytes(b"nope" * 20)
    r = subprocess.run([sys.executable, str(REPO / "tools/raspi-board/hat0084/g3_analyse.py"), "starts", *files, str(tmp_path / "bad.i2s")],
                       capture_output=True, text=True, check=True)
    d = json.loads(r.stdout)
    assert (d["starts"], d["phase_plus"], d["phase_minus"], d["undecided"], d["unreadable"]) == (4, 2, 1, 0, 1)


def test_level_gate_and_frequencies():
    assert H.check_level([{"tone_dbm": -60.0}, {"tone_dbm": -33.0}])[0]
    ok, worst = H.check_level([{"tone_dbm": -60.0}, {"tone_dbm": -32.9}])
    assert not ok and worst["tone_dbm"] == -32.9
    f = H.frequencies()
    assert H.F_PASS in f and H.F_AIR in f and min(f) == 424.0e6 and max(f) == 441.0e6 and f == sorted(f)
    with pytest.raises(SystemExit):
        H.main(["board", "--cabling", "lime-pads-fsu"])           # the board steps need the J1 cabling
    with pytest.raises(SystemExit):
        H.main(["cal", "--cabling", "lime-pads-fsu", "--att", "10"])


def test_x1_response_relative_to_430():
    cal = [{"freq_hz": 430e6, "tone_dbm": -70.0}, {"freq_hz": 437.7e6, "tone_dbm": -71.0}]
    tones = [{"freq_mhz": 430.0, "metrics": {"phase": 1, "tone_dbfs": -40.0, "floor_dbfs_hz": -130}},
             {"freq_mhz": 437.7, "metrics": {"phase": 1, "tone_dbfs": -69.0, "floor_dbfs_hz": -130}}]
    r = {p["freq_hz"]: p for p in H.x1_response(cal, tones)}
    assert r[round(430e6)]["rel_db"] == 0.0 and r[round(437.7e6)]["rel_db"] == pytest.approx(-28.0)


def test_a_spur_near_the_mirror_is_not_the_image(tmp_path):
    """The chip has lines of about -110 dBFS near +-10 kHz (J1 terminated): a weak tone with such a line 1.2 kHz from its mirror keeps its
    phase, and the image is read at the exact mirror frequency (here noise), the line is listed as a spur."""
    n = FS // 4
    t = np.arange(n) / FS
    x = tone(9.26e3, 10 ** (-100 / 20), noise=1e-7) + 10 ** (-110 / 20) * np.exp(-2j * np.pi * 8.06e3 * t)
    p = tmp_path / "w.i2s"
    write_i2s(p, x)
    y, h = G.read_i2s(p)
    m = G.tone_metrics(y, h["rate"])
    assert m["phase"] == 1 and abs(m["tone_hz"] - 9.26e3) < 10
    assert m["image_db"] > 25
    assert any(abs(f + 8.06e3) < 10 for f, _ in m["spurs"])


def test_floor_of_white_noise():
    """The floor (dBFS/Hz) of complex white noise equals its power density within 0.2 dB (the median of the bins is corrected by 1/ln 2)."""
    rng = np.random.default_rng(3)
    sig = 1e-4
    x = sig * (rng.standard_normal(FS) + 1j * rng.standard_normal(FS))
    assert abs(G.tone_metrics(x, FS)["floor_dbfs_hz"] - 10 * np.log10(2 * sig ** 2 / FS)) < 0.2
