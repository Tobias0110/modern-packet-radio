# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.channel_choice on synthetic PSD data (no hardware)."""
import json

import numpy as np

from analysis import channel_choice as cc

CENTER = 144.925e6
FREQS = CENTER + (np.arange(1024) - 512) * 1e3   # displayed frequencies, 1 kHz bins
SECONDS = 200


def synth(seed=0):
    """Flat noise; a persistent line at true 144.700 MHz, a 10 kHz burst source at true 144.960 MHz in 10 % of the seconds,
    and 3 broadband impulse seconds."""
    rng = np.random.default_rng(seed)
    psd = -100 + rng.normal(0, 0.3, (SECONDS, 1024))
    mx = psd + 3 + rng.normal(0, 0.3, (SECONDS, 1024))
    ft = FREQS + cc.SHIFT_HZ
    line = np.abs(ft - 144.700e6) < 1.5e3
    psd[:, line] += 20
    mx[:, line] += 20
    src = np.abs(ft - 144.960e6) < 5e3
    on = np.arange(SECONDS) % 10 == 0
    psd[np.ix_(on, src)] += 25
    mx[np.ix_(on, src)] += 25
    imp = [7, 77, 147]
    mx[imp, :] += 30
    return psd.astype(np.float32), mx.astype(np.float32), imp


def test_impulses_found_and_excluded():
    psd, mx, imp = synth()
    rows, info = cc.evaluate(FREQS, psd, mx)
    assert sorted(np.flatnonzero(info["impulse"])) == imp
    r = next(r for r in rows if round(r["centre_hz"]) == 144.880e6)
    assert r["occ_peak_raw"] >= 3 / SECONDS - 1e-9      # impulses hit every window in the raw figure
    assert r["occ_peak"] == 0.0


def test_activity_and_guard():
    psd, mx, _ = synth()
    rows, info = cc.evaluate(FREQS, psd, mx)
    f = sorted(round(g["freq_hz"] / 1e3) for g in info["activity"])
    assert f == [144700, 144960]
    by = {round(r["centre_hz"]): r for r in rows}
    r = by[round(144.880e6)]
    # window 144.860-144.900, active bins from 144.955 (burst source) -> guard about 54.5 kHz
    assert 53e3 < r["guard_edge_hz"] < 56e3
    assert 74e3 < r["guard_centre_hz"] < 80e3
    assert r["free"]
    assert by[round(144.950e6)]["occ_peak"] > 0.05 and not by[round(144.950e6)]["free"]
    assert by[round(144.700e6)]["guard_edge_hz"] == 0.0


def test_window_inside_segment_and_ranking():
    psd, mx, _ = synth()
    rows, _ = cc.evaluate(FREQS, psd, mx)
    assert rows[0]["centre_hz"] == 144.511e6 and rows[-1]["centre_hz"] == 144.955e6
    assert all(r["centre_hz"] - 20e3 >= cc.SEGMENT[0] and r["centre_hz"] + 20e3 <= cc.SEGMENT[1] for r in rows)
    order, top = cc.rank(rows)
    assert len(top) == cc.TOP_N and top[0]["qualified"]
    assert top[0]["guard_edge_hz"] >= 54e3
    # the best centre is far from both the line and the burst source; picks are separated
    assert abs(top[0]["centre_hz"] - 144.700e6) > 50e3 and abs(top[0]["centre_hz"] - 144.960e6) > 50e3
    cs = [t["centre_hz"] for t in top]
    assert all(abs(a - b) >= cc.TOP_SEP for i, a in enumerate(cs) for b in cs[i + 1:])


def test_frequency_correction_moves_activity():
    psd, mx, _ = synth()
    _, a = cc.evaluate(FREQS, psd, mx, shift_hz=cc.SHIFT_HZ)
    _, b = cc.evaluate(FREQS, psd, mx, shift_hz=0.0)
    d = sorted(g["freq_hz"] for g in b["activity"])[0] - sorted(g["freq_hz"] for g in a["activity"])[0]
    assert abs(d + cc.SHIFT_HZ) < 1


def test_run_writes_outputs(tmp_path):
    psd, mx, _ = synth()
    folder = tmp_path / "listen_x"
    folder.mkdir()
    np.savez(folder / "psd_timeseries.npz", freqs_hz=FREQS, psd_db=psd.astype(np.float16), max_db=mx.astype(np.float16))
    s, out = cc.run(folder)
    assert out.name == "channel_choice_listen_x"
    for n in ("candidates.csv", "summary.json", "channel_choice.png"):
        assert (out / n).exists()
    j = json.loads((out / "summary.json").read_text())
    assert len(j["top"]) == 5 and j["impulse_seconds"]["count"] == 3
