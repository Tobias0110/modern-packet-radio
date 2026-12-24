# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 item 5f driver: the C++ TX chain against the Python builder (quick run; the long runs are on the sim-box and under the sanitizers).
Skipped without g++. Also checks that the checker notices a corrupted case file."""
import json
import shutil
import subprocess

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="no g++")


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    from analysis import tx_port_0072 as P
    return P.build_binary(str(tmp_path_factory.mktemp("tx0072_build")))


def test_quick_run_passes(binary, tmp_path):
    from analysis import tx_port_0072 as P
    chunks = P.run(30, 6, 72099, None, binary, str(tmp_path))
    res = P.summarise(chunks, {"cases": 30, "jobs": 0}, 1.0)
    assert res["pass"], P.report(res)
    assert res["totals"]["cases"] == 30
    assert res["largest_relative_errors"]["max_rel_samples"] < 1e-5
    assert "PASS" in P.report(res)


def _case_file(P, tmp_path, ids):
    rng = np.random.default_rng(5)
    cases = [P.draw_case(rng, i) for i in ids]
    for c in cases:
        c["has_payload"], c["kind"], c["type"], c["ack"] = True, "data", 0, 0
        c["n_user"] = 40
    path = tmp_path / "cases.bin"
    path.write_bytes(b"".join(P.expected(c) for c in cases))
    return path


def test_checker_notices_corruption(binary, tmp_path):
    from analysis import tx_port_0072 as P
    path = _case_file(P, tmp_path, range(3))
    run = lambda: subprocess.run([binary, str(path)], capture_output=True, text=True)  # noqa: E731
    r = run()
    assert r.returncode == 0, r.stdout
    data = bytearray(path.read_bytes())
    data[-1] ^= 0x40                                  # one expected sample of the last case
    path.write_bytes(bytes(data))
    r = run()
    res = json.loads(r.stdout.split("RESULT ", 1)[1])
    assert r.returncode == 1 and res["mismatches"]["samples"] == 1 and res["bad_cases"] == 1
    data[-1] ^= 0x40
    data[4 * P.N_META] ^= 1                           # first user byte of the first case: the payload bits then differ
    path.write_bytes(bytes(data))
    res = json.loads(run().stdout.split("RESULT ", 1)[1])
    assert res["mismatches"]["payload_bits"] == 1     # the user bytes are an input: the expected bits no longer fit
