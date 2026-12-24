# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 3b (last part): the case generator and the case file of analysis/demod_port_0075.py (the C++ comparison itself runs in
cpp/tools/demod_port_check.cpp; quick mode below runs it when a built binary exists: DEMOD_PORT_BINARY or the ASan build of cpp/build.py in cpp/build-demod0075)."""
import os
import struct

import numpy as np
import pytest

from analysis import demod_port_0075 as D

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _cases(n, seed=7):
    rng = np.random.default_rng(seed)
    return [D.draw_case(rng, i) for i in range(n)]


def test_generator_is_deterministic_and_covers_the_kinds():
    a, b = _cases(60), _cases(60)
    assert a == b
    assert {c["kind"] for c in a} >= {"data", "ack", "two"}
    assert {c["scenario"] for c in a} >= {"clean", "ALPINE"}
    for c in a:
        for burst in c["bursts"]:
            if burst["data"]:
                assert 1 <= burst["n_user"] <= 7936
                assert D._payload_samples(burst["n_user"], burst["mode"], burst["rate"]) <= D.MAX_AIR_SAMPLES or burst["n_user"] == 1


def test_case_file_layout():
    c = next(c for c in _cases(40) if c["kind"] == "data")
    blob, st = D.case_bytes(c)
    cid, n, n_groups, err, _pad = struct.unpack_from("<qiiii", blob, 0)
    assert (cid, n, n_groups, err) == (c["id"], st["n_samples"], st["n_groups"], 0)
    pos = 24 + 8 * n
    edge, n_cells, _p = struct.unpack_from("<qii", blob, pos)
    assert n_cells >= 1 and edge >= 0
    stage_ran, found = struct.unpack_from("<ii", blob, pos + 16 + 3 * 24)   # the flags of the first group follow its three cells
    assert found in (0, 1) and stage_ran in (0, 1)
    assert st["found"] >= 0


def test_python_reference_with_integer_viterbi_decodes_a_clean_case():
    rng = np.random.default_rng(3)
    c = D.draw_case(rng, 0)
    while c["kind"] != "data" or c["scenario"] != "clean" or c["low_snr"] or c["bursts"][0]["n_user"] > 300:
        c = D.draw_case(rng, 0)
    c["esn0"] = 30.0
    for b in c["bursts"]:
        b["esn0"] = 30.0
    y = D.make_recording(c).astype(np.complex64).astype(complex)
    groups = D.S.detect(y)
    assert groups
    bursts, hs_log, cost_log, refine_log = D.python_receive(y, groups)
    assert bursts and bursts[0]["hdr_ok"] and bursts[0]["pay_ok"]
    assert D.PR.VITERBI is None   # the integer decoder is switched off again after the run


def _binary():
    p = os.environ.get("DEMOD_PORT_BINARY") or os.path.join(REPO, "cpp", "build-demod0075", "native-asan-vext", "bin", "demod_port_check")
    return p if os.path.exists(p) else None


@pytest.mark.skipif(_binary() is None, reason="demod_port_check is not built")
def test_quick_run_against_the_cpp_checker(tmp_path):
    rc = D.main(["--cases", "8", "--chunk", "4", "--jobs", "1", "--binary", _binary(), "--out", str(tmp_path)])
    assert rc == 0


def test_results_json_and_report_serialise_complex_case_records(tmp_path):
    import json
    c = next(c for c in _cases(60) if c["paths"] is not None)
    assert isinstance(c["paths"][0][1], complex)
    res = {"fails": {}, "ties": {}, "first_mismatches": [{"line": "MISMATCH case=1", "case": c}]}
    back = json.loads(json.dumps(res, default=D._json_default))
    assert back["first_mismatches"][0]["case"]["paths"][0][1] == [c["paths"][0][1].real, c["paths"][0][1].imag]
    assert json.loads(json.dumps({"x": np.float32(1.5), "y": np.complex64(1 + 2j)}, default=D._json_default)) == {"x": 1.5, "y": [1.0, 2.0]}
