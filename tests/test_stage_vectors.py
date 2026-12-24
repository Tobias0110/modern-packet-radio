# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sim/vectors/stages: the stored stage vectors for the C++ port equal what the Python reference produces now (task 0053 item 4)."""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import gen_stage_vectors as G  # noqa: E402

from modem import fec  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

STORED = G.OUT
REL, ABS = 1e-6, 1e-9     # float tolerance of the regeneration check (different NumPy / BLAS builds differ in the last bits)


def same(a, b, path=""):
    if isinstance(a, dict):
        assert isinstance(b, dict) and a.keys() == b.keys(), path
        for k in a:
            same(a[k], b[k], f"{path}/{k}")
    elif isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), path
        for i, (p, q) in enumerate(zip(a, b)):
            same(p, q, f"{path}[{i}]")
    elif isinstance(a, float) and isinstance(b, (float, int)) and not isinstance(b, bool):
        assert (math.isnan(a) and math.isnan(b)) or a == pytest.approx(b, rel=REL, abs=ABS), path
    else:
        assert a == b, path


@pytest.fixture(scope="module")
def fresh(tmp_path_factory):
    d = tmp_path_factory.mktemp("stages")
    return d, G.generate(d)


def test_all_stored_files_are_regenerated(fresh):
    d, files = fresh
    assert sorted(files) == sorted(p.name for p in STORED.iterdir()), "stored folder and generator output list the same files"


def test_json_files_match(fresh):
    d, files = fresh
    for f in files:
        if f.endswith(".json"):
            same(json.loads((d / f).read_text()), json.loads((STORED / f).read_text()), f)


def test_binary_files_match(fresh):
    d, files = fresh
    for f in files:
        if f.endswith(".cf32") or f.endswith(".f32"):
            a, b = np.fromfile(d / f, np.float32), np.fromfile(STORED / f, np.float32)
            assert a.shape == b.shape, f
            tol = 1e-5 if f.startswith("burst_tx") else 1e-4      # stage outputs after solves: see the tolerance table in the readiness audit
            assert np.allclose(a, b, rtol=tol, atol=tol), f


def test_size_budget():
    assert sum(p.stat().st_size for p in STORED.iterdir()) < 1_200_000


# ---- the vectors say what they should (guards against regenerating a broken state)
def test_vectors_content():
    tx = json.loads((STORED / "tx_stages.json").read_text())
    assert tx["crc16_ccitt_false"][1]["crc"] == 0x29B1 and tx["crc32_zlib"][1]["crc"] == 0xCBF43926
    assert [m["name"] for m in tx["modes"]][0] == "QPSK 1/2" and len(tx["modes"]) == 11
    assert tx["codeword_split"][-1]["sizes"] == [500] * 16
    assert all(h["crc_ok"] and not h["bad_crc_ok"] for h in tx["header"])
    assert tx["header_block"]["n_symbols_with_pilots"] == 196
    assert tx["descramble_one_error"]["cw_ok"] == [True, False]
    rx = json.loads((STORED / "rx_stages.json").read_text())
    assert all(v["reference_equal"] for v in rx["viterbi"])
    b = json.loads((STORED / "bursts.json").read_text())["rx"]
    ack, data = b["ack_cfo3k"], b["d16qam56_300B_cfo-4k2_sfo35"]
    third = b["d64qam34_40B_14k_cfo1k5"]
    assert third["result"]["pay_ok"] and third["payload_stage"]["sfo_ppm"] == 0.0 and third["payload_stage"]["half"] == 9
    assert ack["result"]["hdr_ok"] and ack["result"]["header"]["type"] == F.TYPE_ACK
    assert data["result"]["pay_ok"] and data["result"]["payload_hex"] == data["user_hex"] and data["result"]["bit_errors"] == 0
    assert abs(data["payload_stage"]["sfo_ppm"] - 35) < 12      # the sample-clock search ran (>= 30 pilots) and found the applied offset


def test_decode_block_vectors_decode_to_the_info_bits_in_the_easy_cases():
    rx = json.loads((STORED / "rx_stages.json").read_text())
    for c in rx["decode_block"][:2]:
        assert c["decoded_hex"] == c["info_hex"]


def test_viterbi_vectors_are_decided_by_the_decoder_not_by_the_info_bits():
    """The expected bits are what the decoder returns, also where it differs from the transmitted bits (third case): the port must reproduce the decoder."""
    rx = json.loads((STORED / "rx_stages.json").read_text())
    assert [v["equals_info"] for v in rx["viterbi"]][:2] == [True, True]


# ---- Kaiser window without NumPy's Bessel function (the numpy-version sensitivity of the TX default pulse)
@pytest.mark.parametrize("M", [129, 257, 513])
def test_kaiser_series_equals_numpy(M):
    assert np.max(np.abs(G.kaiser_series(M, 6.0) - np.kaiser(M, 6.0))) < 1e-14


def test_stored_pulse_taps_follow_the_definition():
    p = json.loads((STORED / "pulse_taps.json").read_text())
    for sps, t in p["taps"].items():
        plain = np.array(t["plain"])
        h = plain * G.kaiser_series(len(plain), 6.0)
        h /= np.sqrt(np.sum(h ** 2))
        assert np.max(np.abs(h - np.array(t["kaiser6"]))) < 1e-13
        assert abs(np.sum(plain ** 2) - 1) < 1e-12 and len(plain) == 16 * int(sps) + 1
    assert fec.MODES[0]["name"] == "QPSK 1/2"


# ---- idle receiver vectors (fused decimating filter, gates B and D; task 0057 item 3)
def test_idle_vectors_are_consistent():
    d = json.loads((STORED / "idle_stages.json").read_text())
    assert d["gates"]["B"]["thr"] == 0.20 and d["gates"]["B"]["nfft"] == 64 and d["gates"]["D"]["thr"] == 0.17
    for name, c in d["cases"].items():
        z = np.fromfile(STORED / c["fused_file"], np.float32).view(np.complex64)
        assert len(z) == c["n_fused"] and len(c["edges"]) >= 1
        y = np.fromfile(STORED / c["input_file"], np.float32).view(np.complex64).astype(complex)
        assert abs(len(y) - 4 * len(z)) < 4
        for e in c["edges"]:
            for k in ("B", "D"):
                g = e[f"gate_{k}"]
                thr = d["gates"][k]["thr"]
                assert g["pass"] == (g["stat"] >= thr) and abs(g["stat"] - thr) > 0.01 * thr, (name, k)
            # the gate lets the real burst through and the gated search equals v2 (the equivalence rule of the ADR 0025 addendum)
            assert e["gate_B"]["n0"] == e["v2"]["n0"] and e["gate_D"]["n0"] == e["v2"]["n0"] and e["v2"]["rho"] >= 0.3
        assert [x["n0"] for x in c["v2_candidates"]] == [e["v2"]["n0"] for e in c["edges"]]


def test_idle_fused_stream_is_every_fourth_filtered_sample():
    from analysis import channel_filter as CF
    d = json.loads((STORED / "idle_stages.json").read_text())
    name, c = next(iter(d["cases"].items()))
    y = np.fromfile(STORED / c["input_file"], np.float32).view(np.complex64).astype(complex)
    z = np.fromfile(STORED / c["fused_file"], np.float32).view(np.complex64)
    f = CF.apply(y, CF.taps())             # the full-rate channel-filtered stream of the receiver (centred, same length)
    n = min(len(z), len(f[::4]))
    guard = 100
    assert np.max(np.abs(z[guard:n - guard] - f[::4][guard:n - guard])) < 1e-5 * np.sqrt(np.mean(np.abs(f) ** 2))
