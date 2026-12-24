# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 3c: the PC loopback of the whole C++ modem (analysis/loopback_0075.py, cpp/tools/modem_loopback.cpp), quick mode: a few cases, one clean cell
and one ALPINE cell of 16-QAM 3/4. Skipped when no C++ compiler is available; the tool is built into cpp/build-loop0075 (or LOOPBACK_BUILD_DIR) when missing."""
import json
import os
import sys
import shutil
import subprocess

import pytest

from analysis import loopback_0075 as L

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.environ.get("LOOPBACK_BUILD_DIR") or L.BUILD_DEFAULT


@pytest.fixture(scope="module")
def build_dir():
    if not os.path.exists(os.path.join(BUILD, L.BINARY_REL)):
        if shutil.which("g++") is None or shutil.which("gcc") is None:
            pytest.skip("no C++ compiler, modem_loopback is not built")
        subprocess.run([sys.executable, os.path.join(REPO, "cpp", "build.py"), "release", "--build-dir", BUILD], check=True, capture_output=True)
    return BUILD


def test_cell_list_covers_modes_sizes_and_channels():
    cells = L.cell_list(["main", "thr"])
    assert {c["scenario"] for c in cells} == {"clean", "ALPINE"}
    assert {c["mode"] for c in cells} == set(L.MODES) and {c["size"] for c in cells} == set(L.SIZES)
    assert len({c["key"] for c in cells}) == len(cells)


def test_quick_loopback_agrees(build_dir, tmp_path):
    rc = L.main(["--cases", "2", "--chunk", "2", "--jobs", "1", "--sets", "main", "--only", "16-QAM 3/4/256B", "--build-dir", build_dir, "--out", str(tmp_path)])
    assert rc == 0
    res = json.load(open(tmp_path / "results.json"))
    assert len(res["cells"]) == 2 and res["totals"]["cases"] == 4
    assert res["totals"]["tx_rel_rms_max"] < 1e-5          # the two TX builds are the same waveform within float32
    assert res["totals"]["disagree_py_vs_cpp_rx"] == 0 and res["totals"]["disagree_cross"] == 0 and res["totals"]["disagree_tx_effect"] == 0
    t = res["totals"]
    assert t["py_py"] == t["py_cpp"] == t["cpp_py"] == t["cpp_cpp"] >= 3   # 16-QAM 3/4 at 18 dB: the frames decode (an ALPINE fade may take one)
    assert (tmp_path / "report.md").read_text().startswith("Written for: the project owner and Matthias (task 0075 item 3c).")


def test_no_burst_found_is_a_failed_frame():
    c = {"seq": 5}
    assert L._norm_py([], c, 0)["success"] is False
    assert L._norm_cpp({"file": "x", "n_samples": 1, "n_candidates": 0, "bursts": []}, c, 0)["success"] is False
    assert L._norm_cpp({"file": "x", "error": "e"}, c, 0)["success"] is False
