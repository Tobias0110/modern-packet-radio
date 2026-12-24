# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0031: TX shaping options (frame_v1.Shaping), default output bit-exact, the pedestal generator, the spectrum helpers."""
import hashlib
import sys

import numpy as np
import pytest

from analysis import rx_v1
from sim import interferers as I
from sounder import frame_v1 as F

sys.path.insert(0, str(F.__file__).rsplit("/sounder", 1)[0] + "/sim")

# sha256 over build_burst (3 modes / rates, header-only), 3 ladder blocks and 2 packet blocks, computed before Shaping existed
DEFAULT_HASH = "e33322ec7eaebf5ac5dc547dadca6bf940e7f5f7bc59f851551090d80e027395"   # plain RRC (F.PLAIN)
KAISER_HASH = "df02743cf84d1c7591a9f7263611b099d2d03eb9d6d7ad71b6bbe5d180ebac4f"   # the same set with the default Kaiser beta 6 (task 0047)


def default_hash(**kw):
    s = hashlib.sha256()
    for mode, rate in [(0, 28300), (5, 14150), (10, 7080)]:
        x, _ = F.build_burst(F.Header(seq=7), F.test_payload(7, 250), mode, rate, None, 4, **kw)
        s.update(x.tobytes())
    x, _ = F.build_burst(F.Header(), None, None, F.BASE_RATE, -10, 4, **kw)
    s.update(x.tobytes())
    g = F.ladder_blocks_v1(-10, 0.02, rates=F.PAYLOAD_RATES, **kw)
    for _ in range(3):
        s.update(next(g)[1].tobytes())
    g = F.packet_blocks_v1(-10, 0.02, **kw)
    for _ in range(2):
        s.update(next(g)[1].tobytes())
    return s.hexdigest()


def test_plain_bit_exact():
    """The plain RRC (the default before task 0047) is still bit-exact with the hash from before Shaping existed."""
    assert default_hash(shaping=F.PLAIN) == DEFAULT_HASH
    assert default_hash(shaping=F.Shaping.parse("plain")) == DEFAULT_HASH
    assert default_hash(shaping=F.Shaping.parse("today")) == DEFAULT_HASH


def test_kaiser_default_bit_exact():
    """Task 0047: the default (Kaiser beta 6, ADR 0024) is a second fixed vector set."""
    assert F.Shaping().kaiser_beta == F.KAISER_BETA == 6.0
    assert default_hash() == KAISER_HASH
    assert default_hash(shaping=F.Shaping()) == KAISER_HASH
    assert default_hash(shaping=F.Shaping(kaiser_beta=6.0)) == KAISER_HASH


def test_parse():
    assert F.Shaping.parse("") == F.Shaping() == F.Shaping.parse("default")
    assert F.Shaping.parse("plain") == F.PLAIN == F.Shaping.parse("today") == F.Shaping(kaiser_beta=None)
    assert F.Shaping.parse("plain,ramp=16") == F.Shaping(ramp_symbols=16, kaiser_beta=None)
    assert (F.PLAIN.label, F.Shaping().label, F.Shaping(kaiser_beta=8).label, F.Shaping(ramp_symbols=16).label) == ("plain", "kaiser6", "kaiser8", "custom")
    s = F.Shaping.parse("ramp=16,shape=hann2,mode=taper,span=24,beta=6,pre=8")
    assert (s.ramp_symbols, s.ramp_shape, s.ramp_mode, s.rrc_span, s.kaiser_beta, s.preamble_ramp) == (16, "hann2", "taper", 24, 6.0, 8)


def burst(shaping, mode=0, rate=28300, payload=True):
    return F.build_burst(F.Header(seq=3), F.test_payload(3, 250) if payload else None, mode, rate, None, 4, shaping)


@pytest.mark.parametrize("rate", F.CLI_RATES)
@pytest.mark.parametrize("ramp", [8, 16, 32])
def test_ramp_length_extend(ramp, rate):
    """A ramp beyond the tail (span/2 = 8 symbols) adds e = ramp - 8 symbols at the base rate in front and e at the payload rate behind."""
    x0, i0 = burst(None, rate=rate)
    x, i = burst(F.Shaping(ramp_symbols=ramp), rate=rate)
    e = ramp - 8
    assert len(x) - len(x0) == e * (F.BASE_SPS + i0["sps_payload"])
    assert i["preamble_peak"] - i0["preamble_peak"] == e * F.BASE_SPS
    assert i["n_payload"] == i0["n_payload"]
    assert abs(x[:e * F.BASE_SPS + 8]).max() < abs(x).max()      # still starts at zero


@pytest.mark.parametrize("span", [24, 32])
def test_span_length(span):
    x0, i0 = burst(None)
    x, i = burst(F.Shaping(rrc_span=span, kaiser_beta=6.0))
    assert len(x) - len(x0) == (span - 16) // 2 * (F.BASE_SPS + i0["sps_payload"])
    assert i["preamble_peak"] == span * F.BASE_SPS // 2


def test_taper_mode_costs_no_airtime():
    x0, _ = burst(None)
    x, _ = burst(F.Shaping(ramp_symbols=16, ramp_mode="taper"))
    assert len(x) == len(x0)


def test_header_only_extend():
    x0, _ = burst(None, payload=False)
    x, _ = burst(F.Shaping(ramp_symbols=16), payload=False)
    assert len(x) - len(x0) == 8 * 2 * F.BASE_SPS


def test_ramp_shapes():
    for kind in F.RAMP_SHAPES:
        w = F.ramp_window(64, kind)
        assert w[0] < 0.01 and w[-1] > 0.99 and np.all(np.diff(w) > 0)
    assert np.all(F.ramp_window(32, "hann2") <= F.ramp_window(32, "rc"))


def test_kaiser_taps_unit_energy():
    h = F._rrc(8, 16, 6.0)
    assert np.sum(h ** 2) == pytest.approx(1.0) and len(h) == 16 * 8 + 1
    assert np.array_equal(F._rrc(8), F.rrc(F.RRC_ALPHA, 8, F.RRC_SPAN))


@pytest.mark.parametrize("name,mode,rate", [("ramp=16,shape=hann2", 0, 28300), ("ramp=32,shape=blackman", 10, 7080),
                                           ("span=24,beta=6", 5, 14150), ("span=16,beta=6", 10, 28300), ("pre=8", 0, 28300),
                                           ("span=32,beta=6,ramp=16,shape=hann2", 5, 28300)])
def test_variants_decode(name, mode, rate):
    x, _ = burst(F.Shaping.parse(name), mode, rate)
    rng = np.random.default_rng(1)
    n = len(x) + 20000
    y = np.zeros(n, complex)
    y[10000:10000 + len(x)] = x / np.sqrt(np.mean(np.abs(x) ** 2))
    y += 0.01 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    bs = rx_v1.receive(y)
    assert any(b["hdr_ok"] and b["pay_ok"] and b["header"].seq == 3 for b in bs)


def test_pedestal_density():
    """Density ped_dbc below the in-band density (power / 34 kHz), flat to +-75 kHz, nothing beyond."""
    fs, n = F.FS, 1 << 20
    z = I.pedestal(n, fs, np.random.default_rng(2), 53.0, np.ones(n, bool))
    p = np.abs(np.fft.fft(z)) ** 2 / (n * fs)                     # PSD per Hz (two-sided)
    f = np.fft.fftfreq(n, 1 / fs)
    inband = 1 / 34e3
    assert 10 * np.log10(p[np.abs(f) < 70e3].mean() / inband) == pytest.approx(-53.0, abs=0.3)
    assert p[np.abs(f) > 85e3].mean() < 1e-4 * p[np.abs(f) < 70e3].mean()


def test_neighbour_pedestal_and_default():
    fs, n = F.FS, int(F.FS * 0.6)
    a = I.v1_neighbour(n, fs, 0.0, np.random.default_rng(3), rate_labels=("28.3k",))
    b = I.v1_neighbour(n, fs, 0.0, np.random.default_rng(3), rate_labels=("28.3k",), shaping=None, ped_dbc=None)
    assert np.array_equal(a, b)                                    # defaults unchanged
    c = I.v1_neighbour(n, fs, 0.0, np.random.default_rng(3), rate_labels=("28.3k",), ped_dbc=30.0)
    d = c - a
    assert np.mean(np.abs(d[np.abs(a) > 0]) ** 2) == pytest.approx(10 ** -3.0 * 150 / 34, rel=0.15)   # total pedestal power on the bursts


def test_neighbour_oversample_no_alias():
    """Neighbour at +80 kHz with the pedestal: oversampled generation puts nothing into the wanted channel beyond the real skirt."""
    fs, n = F.FS, int(F.FS * 0.3)
    y = I.v1_neighbour(n, fs, 80e3, np.random.default_rng(4), rate_labels=("28.3k",), shaping=F.Shaping.parse("span=16,beta=8"), oversample=4)
    assert len(y) == n
    p = np.abs(np.fft.fft(y * np.kaiser(n, 14))) ** 2
    f = np.fft.fftfreq(n, 1 / fs)
    assert p[np.abs(f) < 18e3].sum() < 1e-9 * p[np.abs(f - 80e3) < 17e3].sum()


def test_tx_spectrum_floor_and_skirt():
    import tx_spectrum as T
    assert max(T.self_check().values()) < -120                      # analysis floor of the 34 kHz windows
    x, spans = T.stream(F.Shaping.parse("span=16,beta=6"), ["28.3k"], 1)
    p, df = T.welch_mean(x)
    d = T.band_dbc(p, df, "images")
    assert d["+c40k"] < -90
    x0, _ = T.stream(F.PLAIN, ["28.3k"], 1)
    p, df = T.welch_mean(x0)
    assert -75 < T.band_dbc(p, df)["+c40k"] < -50                  # plain RRC: truncation skirt


def test_sounder_tx_options():
    from sounder import tx
    assert tx.shaping_of(tx.parse_args(["--frame", "v1", "--mode", "packets"])) is None           # default: Kaiser beta 6
    assert tx.shaping_label(None) == "kaiser6"
    assert tx.shaping_of(tx.parse_args(["--frame", "v1", "--mode", "packets", "--plain-rrc"])) == F.PLAIN
    assert tx.shaping_of(tx.parse_args(["--frame", "v1", "--mode", "packets", "--rrc-window", "8"])) == F.Shaping(kaiser_beta=8.0)
    with pytest.raises(SystemExit):
        tx.parse_args(["--frame", "v1", "--mode", "packets", "--plain-rrc", "--rrc-window", "6"])
    a = tx.parse_args(["--frame", "v1", "--mode", "packets", "--ramp-shape", "hann2", "--rrc-span", "24", "--rrc-window", "6", "--ramp-symbols", "12"])
    sh = tx.shaping_of(a)
    assert (sh.ramp_shape, sh.rrc_span, sh.kaiser_beta, a.ramp_symbols) == ("hann2", 24, 6.0, 12)


def test_acs_helpers():
    import acs_sim as A
    # logistic fit recovers the 10 % point from exact expected counts
    snr = np.array([-1.0, -0.5, 0.0, 0.5, 1.0])
    s0, w = 0.3, 0.45
    per = 1 / (1 + np.exp((snr - s0) / w))
    s10, w_fit = A.logistic_fit(snr, per * 10000, 10000)
    assert s10 == pytest.approx(s0 + w * np.log(9), abs=0.01) and w_fit == pytest.approx(w, abs=0.02)
    assert A.parse_levels("20:50:10") == [20.0, 30.0, 40.0, 50.0]
    cells = A.tol_cells({("QPSK 1/2", "28.3k"): 3.0}, [("today", None, None), ("best+ped", "span=16,beta=6", 53.0)], [40e3, 60e3], (1, -1),
                        [20.0, 30.0], [("QPSK 1/2", "28.3k")])
    assert len(cells) == 2 * 2 * 2 * 2 and cells[0]["snr_db"] == 6.0 and cells[-1]["ped_dbc"] == 53.0 and cells[-1]["offset"] == -60e3
    assert A.neighbour_kw(cells[-1])["shaping"] == F.Shaping.parse("span=16,beta=6") and A.neighbour_kw(cells[0]) == {"oversample": 4}
    rows = [{"variant": "v", "kind": "v1", "offset": 4e4, "mode": "m", "rate": "r", "level": lv, "per": p}
            for lv, p in zip((20, 30, 40, 50), (0.0, 0.04, 0.3, 1.0))]
    ref = A.refine_levels(rows)
    assert [lv for _, lv in ref] == [pytest.approx(32.5), pytest.approx(35.0), pytest.approx(37.5)]


def test_acs_wanted_shaping():
    import acs_sim as A
    import impulse_sim as IS
    assert np.array_equal(A.wanted("QPSK 1/2", "28.3k", 5, "span=16,beta=6"), IS.wanted("QPSK 1/2", "28.3k", 5))   # task 0047 default
    assert not np.array_equal(A.wanted("QPSK 1/2", "28.3k", 5), IS.wanted("QPSK 1/2", "28.3k", 5))                # "today" = plain RRC
    s = A.wanted("QPSK 1/2", "28.3k", 5, "span=16,beta=6")
    assert np.mean(np.abs(s) ** 2) == pytest.approx(1.0) and len(s) == len(IS.wanted("QPSK 1/2", "28.3k", 5))
