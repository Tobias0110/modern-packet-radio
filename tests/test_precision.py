# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""modem.precision (task 0034 item 2): the default leaves the receiver bit-exact; every float32 stage decodes and stays in single precision."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))

from analysis import rx_v1  # noqa: E402
from modem import fec, precision as PR  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import impulse_sim as IS  # noqa: E402


def _signal(mode="16-QAM 3/4", rate="14.15k", snr=16.0, seed=3, cfo=2.7e3):
    rng = np.random.default_rng(seed)
    s = IS.wanted(mode, rate, 77)
    pad = int(0.03 * F.FS)
    n = max(len(s) + 2 * pad, int(0.25 * F.FS))
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x[pad:pad + len(s)] += np.sqrt(10 ** (snr / 10) * IS.NOISE34) * s * np.exp(2j * np.pi * cfo * np.arange(len(s)) / F.FS)
    return x


def _key(bursts):
    return [(b["hdr_ok"], b["pay_ok"], b["start_f"], b["cfo_hz"], b.get("bit_errors"),
             None if "pay" not in b else (b["pay"]["z"].tobytes(), np.asarray(b["pay"]["nv"]).tobytes())) for b in bursts]


@pytest.fixture(autouse=True)
def _reset():
    PR.reset()
    yield
    PR.reset()


def test_default_and_reset_are_bit_exact():
    x = _signal()
    a = _key(rx_v1.receive(x))
    PR.configure(f32=PR.STAGES, cfo="rotator", offset=10 ** 8)
    b = _key(rx_v1.receive(x))
    PR.reset()
    c = _key(rx_v1.receive(x))
    assert a == c
    assert a != b          # the float32 run really computes something else


@pytest.mark.parametrize("cfg", [{"f32": (s,)} for s in PR.STAGES] + [{"cfo": "rotator", "offset": 10 ** 8},
                                                                        {"f32": PR.STAGES, "cfo": "rotator", "offset": 10 ** 8}])
def test_float32_stages_decode_in_single_precision(cfg):
    PR.configure(**cfg)
    bs = rx_v1.receive(_signal())
    assert len(bs) == 1 and bs[0]["pay_ok"] and bs[0]["bit_errors"] == 0
    assert PR.LEAKS == {}


def test_rotator_phase_accuracy():
    k = np.arange(5000)
    ref = np.exp(-2j * np.pi * 4e3 * (k + 10 ** 8) / F.FS)
    PR.configure(cfo="rotator", offset=10 ** 8)
    e = np.angle(PR.rotator(len(k), 4e3, 0, F.FS) * np.conj(ref))
    assert PR.rotator(len(k), 4e3, 0, F.FS).dtype == np.complex64
    assert np.abs(e).max() < 1e-4
    PR.configure(cfo="float32", offset=10 ** 8)   # per-sample float32 phase at a large stream index: tenths of a radian
    e = np.angle(PR.rotator(len(k), 4e3, 0, F.FS) * np.conj(ref))
    assert np.std(e) > 0.05


def test_viterbi_hook_and_unknown_stage():
    calls = []

    def dec(llr, K):
        calls.append(llr.shape)
        return fec.viterbi(llr, K)
    PR.configure(viterbi=dec)
    bits = np.random.default_rng(1).integers(0, 2, 96)
    assert np.array_equal(fec.decode_block(fec.encode_block(bits, "QPSK 1/2"), 0.1, 96, "QPSK 1/2"), bits)
    assert calls
    with pytest.raises(ValueError):
        PR.configure(f32=("nope",))
