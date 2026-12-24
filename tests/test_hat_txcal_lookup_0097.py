# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0097 E.4: tools/hat_txcal_lookup.py on the stored file bench/hat_txcal/hat-4206e123.json (pure Python): the scaling law, the choice of the entry, the peak
limit, the refusals, the CLI."""
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import hat_txcal_lookup as H  # noqa: E402
import sx1255_txcal as T  # noqa: E402

BOARD = "hat-4206e123"
F430 = 430.0e6


def stored():
    return json.loads((ROOT / "bench" / "hat_txcal" / (BOARD + ".json")).read_text())["entries"]


def test_exact_entry_is_returned_unscaled():
    e = [x for x in stored() if x["method"] == "fsu" and x["tx_dac_gain"] == 0 and x["tx_mixer_gain"] == 0][-1]
    r = H.lookup(BOARD, F430, 0, 0, method="fsu")
    assert (r["i"], r["q"]) == (e["correction"][0], e["correction"][1])
    assert r["scaled_db"] == 0.0 and r["peak_limit"] == pytest.approx(0.98 - max(e["correction"]), abs=1e-12)


def test_working_point_follows_the_law_with_the_measured_steps():
    r = H.lookup(BOARD, F430, 3, 4, method="fsu")
    c0 = [x for x in stored() if x["method"] == "fsu" and x["tx_dac_gain"] == 3 and x["tx_mixer_gain"] == 0][-1]["correction"]
    steps = 1.22 + 2.38 + 1.93 + 1.90   # the measured mixer steps: 7.43 dB (the tool's table gives 16.30 - 8.88 = 7.42)
    assert r["scaled_db"] == pytest.approx(steps, abs=0.02)
    k = 10 ** (-r["scaled_db"] / 20)
    assert r["i"] == pytest.approx(c0[0] * k, rel=1e-9) and r["q"] == pytest.approx(c0[1] * k, rel=1e-9)
    assert r["peak_limit"] == pytest.approx(0.98 - max(abs(r["i"]), abs(r["q"])), abs=1e-12)
    assert 0.89 < r["peak_limit"] < 0.90 and 0.07 < r["i"] < 0.09
    assert r["peak_limit"] == pytest.approx(T.stream_peak_limit_fs(complex(r["i"], r["q"])))


def test_dac_steps_scale_by_three_db_and_the_lowest_gain_value_is_the_largest():
    a = H.lookup(BOARD, F430, 3, 0, method="fsu")
    b = H.lookup(BOARD, F430, 0, 0, method="fsu")
    assert abs(complex(b["i"], b["q"])) / abs(complex(a["i"], a["q"])) == pytest.approx(10 ** (8.88 / 20), rel=0.01)   # 0088: 0.357 inverse
    mid = H.lookup(BOARD, F430, 1, 0, method="fsu")   # nearest stored gain is dac 0 (2.87 dB away) rather than dac 3 (6.0 dB)
    assert mid["source_entry"]["tx_dac_gain"] == 0 and mid["scaled_db"] == pytest.approx(2.87)


def test_method_choice_and_latest_entry_by_default():
    latest = H.lookup(BOARD, F430, 3, 4)
    assert latest["source_entry"]["method"] == "loopback"   # the later file entry at the same gain
    assert H.lookup(BOARD, F430, 3, 4, method="fsu")["source_entry"]["method"] == "fsu"


def test_frequency_rules():
    near = H.lookup(BOARD, 431.5e6, 3, 4)
    assert near["freq_offset_hz"] == pytest.approx(-1.5e6)
    with pytest.raises(H.LookupError_):
        H.lookup(BOARD, 437.7e6, 3, 4)                       # outside the tolerance: no guess
    with pytest.raises(H.LookupError_):
        H.lookup(BOARD, 431.5e6, 3, 4, freq_tol_hz=0.0)      # exact frequency only
    with pytest.raises(H.LookupError_):
        H.lookup("hat-00000000", F430, 3, 4)


def test_correction_outside_the_box_is_refused(tmp_path):
    d = {"board_id": "x", "entries": [{"method": "fsu", "freq_hz": F430, "tx_dac_gain": 0, "tx_mixer_gain": 0, "correction": [0.95, 0.1], "feasible": True}]}
    (tmp_path / "x.json").write_text(json.dumps(d))
    with pytest.raises(H.LookupError_, match="0.9"):
        H.lookup("x", F430, 0, 0, store=tmp_path)
    d["entries"][0]["feasible"] = False
    (tmp_path / "x.json").write_text(json.dumps(d))
    with pytest.raises(H.LookupError_, match="no feasible"):
        H.lookup("x", F430, 0, 0, store=tmp_path)


def test_board_id_auto_from_uuid_or_the_single_file(tmp_path):
    uuid = tmp_path / "uuid"
    uuid.write_text("4206e123-aaaa-bbbb-cccc-000000000000\x00")
    assert H.board_id_auto(uuid_path=uuid) == BOARD
    assert H.board_id_auto(uuid_path=tmp_path / "absent") == BOARD   # the repository holds one stored file


def test_cli_prints_one_json_line_the_c_tools_can_use():
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "hat_txcal_lookup.py"), "--freq-mhz", "430.0", "--dac", "3", "--mixer", "4"], capture_output=True, text=True)
    assert p.returncode == 0 and len(p.stdout.strip().splitlines()) == 1
    r = json.loads(p.stdout)
    assert set(("i", "q", "peak_limit", "source_entry", "scaled_db")) <= set(r) and math.isfinite(r["i"])
    bad = subprocess.run([sys.executable, str(ROOT / "tools" / "hat_txcal_lookup.py"), "--freq-mhz", "437.7", "--dac", "3", "--mixer", "4"], capture_output=True, text=True)
    assert bad.returncode == 2 and "no feasible entry" in bad.stderr
