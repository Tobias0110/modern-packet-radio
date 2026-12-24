# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Test excerpts (task 0053 item 7): tools/make_excerpts.py helpers on synthetic data, and the Python receiver on every excerpt present
in tests/data/excerpts (skipped when the sample files are absent: they are added to git after the owner's content check)."""
import json
from pathlib import Path

import numpy as np
import pytest

from modem.parallel import pmap
from tools import make_excerpts as M

DATA = Path(__file__).resolve().parent / "data" / "excerpts"


def _present():
    out = []
    for m in sorted(DATA.glob("*.sigmf-meta")):
        g = json.loads(m.read_text())["global"]
        if (DATA / g["core:dataset"]).exists():
            out.append((DATA / g["core:dataset"], g))
    return out


def _check(item):
    path, g = item
    x = M.read_samples(path, g)
    got = M.decode_samples(x, g["core:sample_rate"], g["excerpt:signal_offset_hz"], g.get("excerpt:noise_power_run"))
    probs, dev = M.compare(g["excerpt:expected"], got, g.get("excerpt:tolerance_db", M.SNR_TOL_DB))
    return path.name, probs


def test_excerpt_receiver_results():
    items = _present()
    if not items:
        pytest.skip("excerpt sample files absent (pending the owner's content check)")
    bad = [r for r in pmap(_check, items) if r[1]]
    assert not bad, bad[:5]


def test_metadata_complete():
    for m in DATA.glob("*.sigmf-meta"):
        g = json.loads(m.read_text())["global"]
        for k in ("core:datatype", "core:sample_rate", "excerpt:scale", "excerpt:source_recording", "excerpt:receiver", "excerpt:site",
                  "excerpt:clock_offset_ppm", "excerpt:expected", "excerpt:category"):
            assert k in g, (m.name, k)
        assert g["excerpt:bursts"] == len(g["excerpt:expected"])
        t = g.get("excerpt:target")
        if t and "payload_sha256" in t:
            assert len(t["payload_sha256"]) == 64 and t["payload_bytes"] > 0


def test_formats_roundtrip_and_lattice(tmp_path):
    rng = np.random.default_rng(0)
    k = rng.integers(-30, 30, (2, 500))
    x = (((k[0] + 0.4) / 128) + 1j * ((k[1] + 0.4) / 128)).astype(np.complex64)     # 8-bit receiver lattice
    for fmt in M.FORMATS:
        p = tmp_path / ("a" + M.EXT[fmt])
        info = M.write_samples(p, x, fmt)
        g = {"core:datatype": info["datatype"], "excerpt:scale": info["scale"], "excerpt:offset": info["offset"]}
        y = M.read_samples(p, g)
        assert len(y) == len(x)
        assert np.max(np.abs(y - x)) < (1e-6 if fmt != "cs16" else 1e-6)
    p = tmp_path / "b.ci8"
    z = (rng.standard_normal(500) + 1j * rng.standard_normal(500)).astype(np.complex64)   # no lattice: peak / 127
    info = M.write_samples(p, z, "ci8")
    y = M.read_samples(p, {"core:datatype": "ci8", "excerpt:scale": info["scale"], "excerpt:offset": info["offset"]})
    assert np.max(np.abs(y - z)) <= info["scale"] * 0.75


def test_plan_window_cuts_in_gaps():
    from sounder import frame_v1 as F
    L, gap = int(0.05 * F.FS), int(0.0214 * F.FS)
    rows = [{"start": 5000 + k * (L + gap), "L": L} for k in range(10)]
    lo, hi, a, b = M.grow(rows, 4)
    assert (b - a) / F.FS >= M.MIN_S and (b - a) / F.FS <= M.MAX_S
    assert a < rows[lo]["start"] and a > rows[lo - 1]["start"] + L          # inside the gap before
    assert b > rows[hi]["start"] + L and b < rows[hi + 1]["start"]


def test_compare_detects_differences():
    ref = [{"start": 100, "hdr_ok": True, "seq": 1, "sinr_pay_db": 10.0, "snr_db": 12.0, "pay_ok": True, "payload_sha256": "x"}]
    ok = [dict(ref[0], start=101, sinr_pay_db=10.02)]
    assert M.compare(ref, ok)[0] == []
    assert M.compare(ref, [dict(ref[0], sinr_pay_db=10.2)])[0]
    assert M.compare(ref, [dict(ref[0], payload_sha256="y")])[0]
    assert M.compare(ref, ref + ref)[0]


def test_ladder_pick_and_metadata():
    """add-ladder (task 0054 item 10): pick rule on synthetic rows; the written ladder excerpts carry the known level."""
    from modem import fec
    from sounder import frame_v1 as F
    rows = []
    for k in range(127):
        m, r = fec.MODES[k % 11]["name"], F.RATE_LABELS[(k // 11) % 3]
        rows.append({"mode": m, "rate": r, "seq": k, "L": 1000, "pay_ok": not (m.startswith("64-QAM") and r == "28.3k")})
    p0 = M.ladder_pick({0: rows})
    assert any(not rows[i]["pay_ok"] for _, i, _, _ in p0) and any(rows[i]["pay_ok"] for _, i, _, _ in p0)
    assert all(0 < i < 126 for _, i, _, _ in p0)
    p20 = M.ladder_pick({20: rows})
    assert 1 <= len(p20) <= 3 and all(rows[i]["pay_ok"] for _, i, _, _ in p20)
    for m in DATA.glob("ladder_hackrf_*.sigmf-meta"):
        g = json.loads(m.read_text())["global"]
        assert g["excerpt:category"] == "ladder_hackrf" and g["excerpt:receiver"]["device"] == "hackrf"
        k = g["excerpt:known_level"]
        for key in ("lime_tx_dbm", "at_input_dbm", "hackrf_rx_gain", "gain_step"):
            assert key in k
