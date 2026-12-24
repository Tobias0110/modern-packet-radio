# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sim/vectors/search: the stored test vectors for the C++ port of burst search v2 equal what the Python reference produces now (task 0039)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))
import search_vectors as V  # noqa: E402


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
        # cfo_hz (1024-bin grid, 6.9 Hz) and rho: tolerance; n0, edge, stage and edge lists are ints and compare exactly
        assert a == pytest.approx(b, rel=1e-6, abs=1e-3), path
    else:
        assert a == b, path


@pytest.fixture(scope="module", params=[(s, n) for s in V.SETS for n in sorted(V.CASES)], ids=lambda p: f"{p[0]}-{p[1]}")
def case(request):
    s, name = request.param
    return name, V.build(name, V.SETS[s][0]), V.OUT / V.SETS[s][1], s


def test_input_file_matches(case):
    name, (x, _), d, _ = case
    f = np.fromfile(d / f"{name}.cf32", np.float32).view(np.complex64)
    assert np.array_equal(f, x)


def test_expected_json_matches(case):
    name, (_, js), d, _ = case
    _same(json.loads((d / f"{name}.json").read_text()), json.loads(json.dumps(js)))


def test_vectors_say_what_they_should(case):
    name, (_, js), _, s = case
    assert js["shaping"].startswith("plain" if s == "plain" else "F.Shaping")
    cands = js["candidates"]
    true_n0 = [b["true_n0"] for b in js["bursts"]]
    if name == "noise_only":
        assert cands == [] and js["edges"] != []       # edges exist, no candidate passes the coherent threshold
    elif name == "low_snr":
        assert len(cands) == 1 and abs(cands[0]["cells"][0]["n0"] - true_n0[0]) <= 64
    else:
        assert len(cands) == len(true_n0)
        for c, n0 in zip(cands, true_n0):
            assert abs(c["cells"][0]["n0"] - n0) <= 64
    for b, c in zip(js["bursts"], cands):
        assert abs(c["cells"][0]["cfo_hz"] - b["cfo_hz"]) < 30
