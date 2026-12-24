# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.rx_opcount on a short synthetic ladder recording: counters are consistent, the instrumentation changes nothing."""
import itertools

import numpy as np
import pytest

from analysis import field_check as FC, rx_opcount as OC, rx_v1
from sounder import frame_v1 as F


def make_window(d, lead):
    x = np.concatenate([s for _, s in itertools.islice(F.ladder_blocks_v1(-12, 0.02, rates=(28300,), bursts_per_mode=1, payload_bytes=40), 6)])
    x = np.r_[np.zeros(lead, complex), x, np.zeros(8000, complex)]
    x = x * np.exp(2j * np.pi * 800 * np.arange(len(x)) / F.FS)
    rng = np.random.default_rng(3)
    sigma = np.sqrt(10 ** (-12 / 10) * 10 ** (-25 / 10) / 2)
    x = x + sigma * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))
    path = d / "w.cf32"
    x.astype(np.complex64).tofile(path)
    info = FC.file_info(path, {"core:sample_rate": F.FS, "core:datatype": "cf32_le", "sounder:device": None}, 0.0)
    return info, len(x)


@pytest.fixture(scope="module")
def window(tmp_path_factory):
    return make_window(tmp_path_factory.mktemp("opc"), 4000)


@pytest.fixture(scope="module")
def window_fast(tmp_path_factory):
    return make_window(tmp_path_factory.mktemp("opcf"), 8000)   # search v2 needs >= 4096 samples before the first burst


def test_counters_and_identity(window):
    info, n = window
    r = OC.work(("t", info, 0, 0, n, False))
    assert r["identical"], "instrumentation changed the decoded result"
    c = r["counts"]
    assert r["n_bursts"] == 6 and r["n_hdr_ok"] == 6 and r["n_pay_ok"] == 6
    assert r["decoded_s"] == pytest.approx(n / F.FS, rel=1e-3)
    # every coherent search does one coarse FFT call and one per fine cell; hypotheses are tried per power edge
    cs = c["coherent_search_calls"] - c.get("coherent_search_none", 0)
    assert c["fft_calls@coherent_search"] == cs + c["coherent_search_fine_cells"]
    assert c["coherent_search_calls"] >= c["edges"] >= c["candidates"] >= 6
    assert c["header_attempts"] >= 6 and c["refine_calls"] >= c["header_attempts"]
    assert c["codewords_header"] >= c["header_attempts"] and c["codewords_payload"] >= 6
    # Viterbi: trellis steps = codewords x (K + 6); header codewords are 8 * HEADER_BYTES bits
    assert c["viterbi_steps_header"] == c["codewords_header"] * (8 * F.HEADER_BYTES + 6)
    assert c["payload_stage_calls"] == 6 and c.get("sample_clock_calls", 0) <= 6   # 0 with the 5-point grid option (short bursts skip)
    # exclusive times add up to the inclusive total of the path
    st = r["stages"]
    assert sum(v[2] for v in st.values()) == pytest.approx(st["path_total"][1], rel=0.02)
    assert st["path_total"][1] >= st["receive"][1] >= st["coherent_search"][1] > 0
    assert sum(v["n"] for v in (dict(n=b["n"]) for b in r["burst"].values())) == 6


def test_wrappers_are_removed(window):
    before = (rx_v1.receive, np.fft.fft, OC.S.coherent_search, OC.fec.viterbi)
    r = OC.Recorder()
    with OC.instrument(r):
        assert rx_v1.receive is not before[0] and np.fft.fft is not before[1]
    assert (rx_v1.receive, np.fft.fft, OC.S.coherent_search, OC.fec.viterbi) == before


def test_noise_input_is_deterministic(tmp_path):
    a = OC.make_noise(tmp_path / "a.cf32", seconds=0.2, seed=5)
    b = OC.make_noise(tmp_path / "b.cf32", seconds=0.2, seed=5)
    assert a.read_bytes() == b.read_bytes() and a.stat().st_size == int(0.2 * F.FS) * 8


def test_fast_search_counters_and_identity(window_fast):
    info, n = window_fast
    sync_method = OC.S.METHOD
    r = OC.work(("t", info, 0, 0, n, False, "fast"))
    assert OC.S.METHOD == sync_method, "METHOD must be restored"
    assert r["identical"], "instrumentation changed the decoded result"
    c = r["counts"]
    assert r["n_bursts"] == 6 and r["n_hdr_ok"] == 6 and r["n_pay_ok"] == 6
    assert c["ops_fft_points"] > 0 and c["mf_macs_ops"] > 0 and c["decim_macs"] > 0
    assert c["fft_points_wrapper"] == c["ops_fft_points"], "wrapper shape count and rx_v1_search.OPS must agree"
    assert c["coherent_search_calls"] == c["searches_ops"] >= 6 and c["edges"] >= c["candidates"] >= 6
    st = r["stages"]
    assert sum(v[2] for v in st.values()) == pytest.approx(st["path_total"][1], rel=0.02)
    assert st["coarse"][0] == c["coherent_search_calls"] and "power_edges" in st and "detect_v2" in st
    assert 6 <= r["cand_own"] <= c["candidates"]


def test_fast_wrappers_are_removed():
    import scipy.fft
    before = (OC.RS.coarse, OC.RS.decimate, scipy.fft.fft, np.fft.fft)
    r = OC.Recorder()
    with OC.instrument(r, "fast"):
        assert OC.RS.coarse is not before[0] and scipy.fft.fft is not before[2]
    assert (OC.RS.coarse, OC.RS.decimate, scipy.fft.fft, np.fft.fft) == before
