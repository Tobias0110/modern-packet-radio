# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.impulse_blanker (task 0024): detector conditions, limiter, erasure hook of rx_v1 (synthetic signals)."""
import sys
from pathlib import Path

import numpy as np

from analysis import impulse_blanker as B, rx_v1
from modem import fec
from sounder import frame_v1 as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))
import interferers as I  # noqa: E402

FS = F.FS


def noise(n, rng):
    return (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)


def pulse(n_len=6, amp=30.0):
    """Broadband pulse: one large sample followed by a small decaying tail (flat spectrum over the whole band)."""
    return amp * np.r_[1.0, 0.3 * 0.5 ** np.arange(n_len - 1)]


def add_train(x, rate, rng, amp=30.0):
    c = []
    t = rng.uniform(0, FS / rate)
    while t < len(x) - 10:
        k = int(t)
        x[k:k + 6] += pulse(amp=amp)
        c.append(k)
        t += FS / rate
    return c


def test_impulse_train_found_with_timing():
    rng = np.random.default_rng(1)
    x = noise(int(1.0 * FS), rng)
    c = add_train(x, 22.0, rng)
    ev, _ = B.detect(x, FS, 0.0)
    assert abs(len(ev) - len(c)) <= 1
    guard = int(B.Params().guard_us * 1e-6 * FS) + int(B.BLOCK_US * 1e-6 * FS)
    for k in c[1:-1]:
        assert any(a - guard <= k and k + 6 <= b + guard for a, b in ev)


def test_white_noise_false_alarm_rate():
    rng = np.random.default_rng(2)
    x = noise(int(2.0 * FS), rng)
    ev, _ = B.detect(x, FS, 0.0)
    assert len(ev) == 0   # 12 dB in both bands plus the pulse shape: no event in 2 s (about 50 000 blocks)


def test_neighbour_bursts_on_one_side_not_detected():
    rng = np.random.default_rng(3)
    n = int(1.0 * FS)
    x = noise(n, rng) + np.sqrt(1000.0) * I.v1_neighbour(n, FS, 50e3, rng)   # 30 dB above the noise, steps at every burst edge
    ev, info = B.detect(x, FS, 0.0)
    assert len(ev) == 0
    assert info["occupied_fraction"][1] > 0.3


def test_step_of_a_neighbour_burst_not_detected():
    rng = np.random.default_rng(4)
    n = int(0.5 * FS)
    x = noise(n, rng)
    t = np.arange(n)
    x[n // 2:] += 30 * np.exp(2j * np.pi * 50e3 / FS * t[n // 2:]) + 30 * np.exp(-2j * np.pi * 50e3 / FS * t[n // 2:])   # a step in both bands
    ev, _ = B.detect(x, FS, 0.0)
    assert len(ev) == 0


def test_pulse_in_both_bands_detected_and_one_band_pulse_not():
    rng = np.random.default_rng(5)
    n = int(0.3 * FS)
    x = noise(n, rng)
    x[n // 2:n // 2 + 6] += pulse()
    assert len(B.detect(x, FS, 0.0)[0]) == 1
    y = noise(n, rng)
    t = np.arange(20)
    y[n // 2:n // 2 + 20] += 30 * np.exp(2j * np.pi * 60e3 / FS * t)   # short burst in the upper band only
    assert len(B.detect(y, FS, 0.0)[0]) == 0


def test_duty_cycle_limiter():
    ev = [(k * 1000, k * 1000 + 300) for k in range(100)]   # 30 % of every 0.1 s window
    keep, dropped = B.limit(ev, 100_000, FS, 0.10)
    assert keep == [] and dropped == 100
    keep, dropped = B.limit(ev[:5], 100_000, FS, 0.10)
    assert dropped == 0 or len(keep) + dropped == 5


def _burst(seed=3, snr_db=10.0):
    rng = np.random.default_rng(seed)
    h = F.Header(type=F.TYPE_DATA, source=F.CALLSIGN, dest=F.BROADCAST, seq=77)
    s, _ = F.build_burst(h, F.test_payload(77, 250), fec.mode("16-QAM 1/2")["id"], F.PAYLOAD_RATES[0], None, 4)
    s = s / np.sqrt(np.mean(np.abs(s) ** 2)) * np.sqrt(10 ** (snr_db / 10) * 34e3 / FS)
    x = noise(len(s) + 8000, rng)
    x[4000:4000 + len(s)] += s
    return x


def test_rx_v1_default_bit_exact_and_empty_erase_mask_changes_nothing():
    x = _burst()
    a = rx_v1.receive(x)
    b = rx_v1.receive(x, erase=None)
    c = rx_v1.receive(x, erase=np.zeros(len(x), bool))
    for r in (b, c):
        assert len(r) == len(a)
        for p, q in zip(a, r):
            assert p["pay_ok"] == q["pay_ok"] and p["bit_errors"] == q["bit_errors"]
            assert np.array_equal(p["pay"]["z"], q["pay"]["z"])
    assert c[0].get("erased_symbols") == 0


def test_erase_mask_marks_symbols_and_recovers_an_impulse():
    x = _burst(seed=5, snr_db=14.0)
    k = 4000 + 9000
    x[k:k + 6] += 300.0 * pulse(amp=1.0)
    ev, _ = B.detect(x, FS, 0.0)
    assert ev
    xb, m = B.apply(x, ev, "erase")
    r = rx_v1.receive(xb, erase=m)
    assert r[0]["erased_symbols"] > 0 and r[0]["pay_ok"]


def test_outlier_symbols_flags_short_runs_only():
    rng = np.random.default_rng(7)
    n = 400
    mask = np.zeros(n, bool)
    mask[::16] = True
    lv = 1 / np.sqrt(2)
    z = lv * (np.sign(rng.standard_normal(n)) + 1j * np.sign(rng.standard_normal(n)))
    ref = z[mask].copy()
    nv = 0.01
    z = z + np.sqrt(nv / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    assert not rx_v1.outlier_symbols(z, nv, mask, ref, 2).any()   # clean QPSK at 20 dB: nothing flagged
    zi = z.copy()
    zi[101:103] += 3.0   # impulse on two data symbols
    f = rx_v1.outlier_symbols(zi, nv, mask, ref, 2)
    data_idx = np.flatnonzero(~mask)
    assert set(np.flatnonzero(np.isin(data_idx, [101, 102]))) <= set(np.flatnonzero(f)) and f.sum() <= 6
    zl = z.copy()
    zl[200:220] += 3.0   # long disturbance: not an impulse
    assert not rx_v1.outlier_symbols(zl, nv, mask, ref, 2)[np.isin(data_idx, np.arange(200, 220))].any()


def test_inchannel_retry_and_always_change_nothing_on_a_clean_burst():
    x = _burst(seed=9, snr_db=12.0)
    a = rx_v1.receive(x)
    for mode in ("retry", "always"):
        b = rx_v1.receive(x, inchannel=mode)
        assert [r["pay_ok"] for r in a] == [r["pay_ok"] for r in b]


def test_inchannel_retry_recovers_an_impulse():
    x = _burst(seed=5, snr_db=14.0)
    k = 4000 + 9000
    x[k:k + 6] += 300.0 * pulse(amp=1.0)
    assert not rx_v1.receive(x)[0]["pay_ok"]
    r = rx_v1.receive(x, inchannel="retry")[0]
    assert r["pay_ok"] and r.get("ic_retry") and r["ic_flagged"] > 0


def test_layouts_bands_at_device_rate():
    p = B.Params()
    assert B.side_bands(FS, -75e3, B.layout_params(p, "r226_o-75"))[0] is None   # no room below the channel
    lo, hi = B.side_bands(FS, -75e3, B.layout_params(p, "r226_o-75_n12"))[1]
    assert (lo, hi) == (-50e3, -37.5e3)
    assert all(b is not None for b in B.side_bands(FS, -50e3, B.layout_params(p, "r226_o-50")))


def test_field_check_blanker_line_and_card_note():
    from analysis import field_check as FC
    best = {"mode": "16-QAM 5/6", "rate": "28.3k", "goodput_kbps": 32.7}
    r = {"best": best, "blanker": {"enabled": True, "impulses_per_s": 2.88, "blanked_fraction": 0.0005, "payload_ok_with": 1147,
                                   "payload_ok_without": 1103, "best_without": best | {"goodput_kbps": 31.1}}}
    line = FC.blanker_line(r)
    assert "2.9 impulses/s" in line and "0.05 % blanked" in line and "without 1103" in line and "31.1 kbps" in line
    assert FC.blanker_line({"blanker": {"enabled": False}}).startswith("blanker: off")
