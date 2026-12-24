# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sim/vectors/blanker: the stored test vectors for the C++ port equal what the Python reference produces now (task 0026)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))
import blanker_vectors as V  # noqa: E402


def _same(a, b, path=""):
    if isinstance(a, dict):
        assert a.keys() == b.keys(), path
        for k in a:
            _same(a[k], b[k], f"{path}/{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), path
        for i, (p, q) in enumerate(zip(a, b)):
            _same(p, q, f"{path}[{i}]")
    elif isinstance(a, float) and not isinstance(b, bool):
        assert a == pytest.approx(b, rel=1e-9, abs=1e-3), path    # sample positions and fractions, not decisions
    else:
        assert a == b, path


@pytest.fixture(scope="module", params=list(V.SETS))
def built(request):
    return V.build(V.SETS[request.param][0]) + (V.OUT / V.SETS[request.param][1], request.param)


def test_input_file_matches(built):
    x, _, _, arrays, d, _ = built
    f = np.fromfile(d / "input.cf32", np.float32).view(np.complex64)
    assert np.array_equal(f, x)
    for k, v in arrays.items():
        g = np.fromfile(d / f"{k}.f32", np.float32)
        assert g.shape == v.shape and np.allclose(g, v, rtol=1e-5, atol=0), k


def test_input_json_and_expected_outputs_match(built):
    _, inp, exp, _, d, _ = built
    _same(json.loads((d / "input.json").read_text()), json.loads(json.dumps(inp)))
    _same(json.loads((d / "expected.json").read_text()), json.loads(json.dumps(exp)))


def test_vectors_say_what_they_should(built):
    _, inp, exp, _, _, s = built
    assert inp["shaping"].startswith("plain" if s == "plain" else "F.Shaping")
    ev = exp["events"]
    assert len(ev) == len(V.PULSES_NOISE) + len(V.PULSES_BURST)              # every pulse once
    assert not any(a < V.TONE["stop"] and V.TONE["start"] < b for a, b in ev)    # the narrow-band step is not detected
    assert [r["pay_ok"] for r in exp["decode_no_blanker"]] == [False, False]
    assert [r["pay_ok"] for r in exp["decode_blank_and_erase"]] == [True, True]
    assert all(r["pay_ok"] for r in exp["inchannel_retry_without_blanker"]["result"])
    assert exp["erased_symbols"]["none"] == []
