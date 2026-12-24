# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Tests of modem.fec against the reference simulation sim/fec_bcc.py (ADR 0014)."""
import hashlib
import json
import os
import struct
import sys
import numpy as np
import pytest

from modem import fec

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sim"))
import fec_bcc as sim  # noqa: E402
import interleaver as sim_il  # noqa: E402

K = 2000
RATES = ("1/2", "2/3", "3/4", "5/6")
SIM_MOD = {"qpsk": "QPSK", "16qam": "16QAM", "64qam": "64QAM"}


def rbits(n, seed=3):
    return np.random.default_rng(seed).integers(0, 2, n).astype(np.uint8)


def test_ladder():
    assert len(fec.MODES) == 11 and fec.MODES[0]["name"] == "QPSK 1/2"
    assert [m["id"] for m in fec.MODES] == list(range(11))
    assert fec.mode("64-QAM 5/6")["id"] == 10 and fec.mode(4)["name"] == "16-QAM 1/2"
    assert "64-QAM 1/2" not in [m["name"] for m in fec.MODES]


@pytest.mark.parametrize("rate", RATES)
def test_encode_matches_sim(rate):
    b = rbits(K)
    coded = fec.conv_encode(b)
    ref = sim.encode(b[None].astype(int))[0]
    assert np.array_equal(coded, ref)
    assert np.array_equal(fec.puncture(coded, rate), ref[sim.puncture_mask(len(ref), rate)])
    assert fec.coded_bits(K, rate) == int(sim.puncture_mask(len(ref), rate).sum())


@pytest.mark.parametrize("md", fec.MODES, ids=lambda m: m["name"])
def test_symbols_match_sim(md):
    """Whole chain (encode, puncture, interleave, map) equals the simulation's transmit path."""
    b = rbits(K, 5)
    coded = sim.encode(b[None].astype(int))[0]
    tx = coded[sim.puncture_mask(len(coded), md["rate"])]
    perm = sim.get_perm(len(tx))                 # default PERM_SOURCE of the simulation = xorshift (ADR 0018)
    assert sim.PERM_SOURCE == "xorshift" and np.array_equal(perm, fec.interleaver(len(tx)))
    m2 = md["bits_per_symbol"]
    padded = np.concatenate([tx[perm], np.zeros((-len(tx)) % m2, int)])[None]
    ref = sim.map_bits(padded, SIM_MOD[md["modulation"]])[0]
    got = fec.encode_block(b, md)
    assert len(got) == fec.n_symbols(K, md)
    assert np.allclose(got, ref)


def test_known_answer():
    b = np.array([1, 0, 1, 1, 0, 0, 1, 0, 1, 1], np.uint8)
    assert fec.conv_encode(b).tolist() == sim.encode(b[None].astype(int))[0].tolist()
    assert fec.conv_encode(np.array([1], np.uint8))[:4].tolist() == [1, 1, 0, 1]   # impulse: 133 and 171 MSB-first taps


@pytest.mark.parametrize("rate", RATES)
def test_puncture_roundtrip(rate):
    c = rbits(2 * (K + 6))
    p = fec.puncture(c, rate)
    d = fec.depuncture(2.0 * p - 1, rate, len(c))
    m = fec.puncture_mask(len(c), rate)
    assert np.array_equal(d[m], 2.0 * p - 1) and not d[~m].any()


VECTORS = json.load(open(os.path.join(os.path.dirname(__file__), "..", "sim", "interleaver_vectors.json")))["vectors"]


@pytest.mark.parametrize("n", sorted(VECTORS, key=int))
def test_interleaver_vectors(n):
    """ADR 0018 test vectors: first 16 entries and SHA-256 of the permutation as big-endian uint16."""
    p = fec.interleaver(int(n))
    assert len(p) == int(n) and sorted(p.tolist()) == list(range(int(n)))
    assert p[:16].tolist() == VECTORS[n]["first16"]
    assert hashlib.sha256(b"".join(struct.pack(">H", int(v)) for v in p)).hexdigest() == VECTORS[n]["sha256_uint16_be"]
    assert np.array_equal(p, np.array(sim_il.perm(int(n))))


def test_interleaver_known_and_cached():
    assert fec.interleaver(16).tolist() == [0, 8, 11, 5, 4, 7, 15, 3, 2, 1, 12, 13, 6, 14, 10, 9]
    assert fec.interleaver(100) is fec.interleaver(100)
    assert not fec.interleaver(100).flags.writeable
    assert fec.interleaver(1).tolist() == [0]


def test_interleave_roundtrip():
    for n in (2, 100, 2006, 3011, 8016):
        x = rbits(n)
        assert np.array_equal(fec.deinterleave(fec.interleave(x)), x)
        assert np.array_equal(fec.interleave(x), x[fec.interleaver(n)])
        assert np.array_equal(fec.deinterleave(np.tile(fec.interleave(x), (3, 1))), np.tile(x, (3, 1)))
        inv = np.argsort(fec.interleaver(n))          # inverse permutation
        assert np.array_equal(fec.interleave(fec.interleave(x), inv), x)


def test_mapping_agrees_with_sounder():
    from sounder import qam
    for bps in (2, 4, 6):
        b = rbits(bps * 500)
        assert np.allclose(fec.qam_map(b, bps), sim.map_bits(b[None].astype(int), {2: "QPSK", 4: "16QAM", 6: "64QAM"}[bps])[0])
        assert np.array_equal(qam.qam_demap(fec.qam_map(b, bps), bps), b)


@pytest.mark.parametrize("md", fec.MODES, ids=lambda m: m["name"])
def test_noiseless_decode(md):
    for k in (2000, 160, 1):
        b = rbits(k, k)
        assert np.array_equal(fec.decode_block(fec.encode_block(b, md), 1e-3, k, md), b)


def test_demap_matches_sim():
    rng = np.random.default_rng(2)
    for bps, name in ((2, "QPSK"), (4, "16QAM"), (6, "64QAM")):
        y = (rng.standard_normal((2, 50)) + 1j * rng.standard_normal((2, 50))) * 0.7
        assert np.allclose(fec.soft_demap(y, 0.1, bps), sim.demap_llr(y, name, 10.0))


def test_viterbi_vs_reference_and_sim():
    rng = np.random.default_rng(4)
    k = 120
    for rate in RATES:
        b = rbits(k, 9)
        c = fec.conv_encode(b)
        llr = (1 - 2.0 * c) * 1.0 + rng.standard_normal(len(c)) * 1.2
        full = fec.depuncture(fec.puncture(llr, rate), rate, len(c))
        v = fec.viterbi(full, k)
        assert np.array_equal(v, fec.viterbi_reference(full, k))
        assert np.array_equal(v, sim.viterbi(full[None], k)[0])


@pytest.mark.slow
@pytest.mark.parametrize("name", ["QPSK 1/2", "16-QAM 3/4", "64-QAM 5/6"])
def test_awgn_per_at_threshold(name):
    """K = 2000 info bits (250 byte) as in sim/fec_sweep.py; PER 10 % within +-0.3 dB of the simulated threshold
    (2000 packets per point; python3 -m modem.interleaver_check runs the full check)."""
    from modem.interleaver_check import per
    thr = json.load(open(os.path.join(os.path.dirname(__file__), "..", "sim", "fec_K2000_thresholds.json")))
    t = thr[name.replace("-", "")]["EsN0_dB_PER10"]
    md = fec.mode(name)
    lo, hi = per(md, t - 0.3, 2000), per(md, t + 0.3, 2000)
    print(f"\n{name}: threshold {t:.2f} dB, PER({t - 0.3:.2f})={lo:.3f}, PER({t + 0.3:.2f})={hi:.3f}")
    assert lo > 0.10 and hi < 0.10
