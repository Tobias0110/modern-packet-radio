# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Drift test of the C++ constants header (task 0053 item 5, docs/cpp-port/porting-guide.md section 3): the committed
cpp/generated/modem_constants.{h,json} must equal the output of tools/gen_cpp_constants.py."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import gen_cpp_constants as G  # noqa: E402


def test_committed_files_equal_generator_output():
    for name, text in G.generate().items():
        assert (G.OUT_DIR / name).read_text() == text, f"{name} differs: run python3 tools/gen_cpp_constants.py"


def test_check_mode_and_determinism(tmp_path):
    a = G.generate()
    b = G.generate()
    assert a == b
    assert G.main(["--out", str(tmp_path)]) == 0
    assert G.main(["--check", "--out", str(tmp_path)]) == 0
    (tmp_path / "modem_constants.h").write_text("x")
    assert G.main(["--check", "--out", str(tmp_path)]) == 1


def test_values_come_from_python_sources():
    from modem import fec
    from sounder import frame_v1 as F
    from tnc import hwprofile
    j = json.loads((G.OUT_DIR / "modem_constants.json").read_text())["groups"]
    c = {k: v["value"] for g in j.values() for k, v in g["constants"].items()}
    assert c["FS"] == F.FS and c["INTERLEAVER_SEED"] == fec.INTERLEAVER_SEED and c["N_MODES"] == len(fec.MODES) == 11
    assert c["KAISER_BETA"] == F.KAISER_BETA == 6.0 and c["MAX_CODEWORDS"] == 16
    assert c["HW_HACKRF_MIN_ACK_DELAY_S"] == hwprofile.HACKRF.min_ack_delay_s
    for pname, prof in hwprofile.PRESETS.items():
        if prof.has_decode_model:                       # task 0071: the h3_* presets and the decode-model fields are not exported to the C++ constants yet (cpp/ unchanged)
            assert f"HW_{pname.upper()}_TA_S" not in c
            continue
        assert f"HW_{pname.upper().replace('-', '_')}_TA_S" in c
    assert c["CRC16_CHECK"] == 0x29B1 and c["CRC32_CHECK"] == 0xCBF43926      # well-known check values of the two CRCs


@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")
def test_header_compiles():
    r = subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Wpedantic", "-Wshadow", "-Werror", "-fsyntax-only", "-x", "c++",
                        str(G.OUT_DIR / "modem_constants.h")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_channel_filter_taps_are_the_stored_taps():
    """Task 0074 item 4b: the fused decimating filter of the C++ idle stage takes the stored taps (taps.f64), which are the taps of the Python channel filter."""
    import numpy as np
    from analysis import channel_filter as CF
    j = json.loads((G.OUT_DIR / "modem_constants.json").read_text())["groups"]
    c = {k: v["value"] for g in j.values() for k, v in g["constants"].items()}
    assert len(c["CHANNEL_FILTER_TAPS_F64"]) == c["CHANNEL_FILTER_TAPS"] == 125
    assert np.array_equal(np.array(c["CHANNEL_FILTER_TAPS_F64"]), CF.taps())


def test_test_error_codes_are_not_used_by_library_code():
    """Task 0083 item D (style guide 4.1): the TEST_ codes duplicate general codes for the test utilities; library code (cpp/src outside
    *.test.cpp) never uses them, and each one names a general code with the same low byte."""
    sys.path.insert(0, str(REPO / "tools"))
    import cpp_error_codes as EC
    values = {name: value for name, value, _ in EC.CODES}
    test_codes = [name for name in values if name.startswith("TEST_")]
    assert test_codes, "the test group is empty"
    for name in test_codes:
        general = name[len("TEST_"):]
        assert general in values and values[general] < 0x100, f"{name} duplicates no general code"
        assert values[name] & 0xFF == values[general] and values[name] >> 8 == 0xF0, name
    pattern = re.compile(r"\bTEST_[A-Z_]+\b")
    offenders = []
    for path in sorted((REPO / "cpp" / "src").rglob("*")):
        if path.suffix in (".cpp", ".h") and not path.name.endswith(".test.cpp"):
            for k, line in enumerate(path.read_text().splitlines(), 1):
                if any(m in test_codes for m in pattern.findall(line)):
                    offenders.append(f"{path.relative_to(REPO)}:{k}")
    assert not offenders, "library code uses a TEST_ error code: " + ", ".join(offenders)
