# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""bench.rx_phase_noise against the software bench (no hardware)."""
import pytest

from bench import rx_phase_noise as R
from bench.operating_point import load_table


def run(tmp_path, skirt, loss=59.8, **kw):
    a = type("A", (), dict(chain_loss_db=loss, offsets=[40e3, 80e3], tx_gains=R.parse_range("0:64:16"), tuner_gains=[28.0],
                           seconds=1.0, fake=True))
    b = R.FakeBench(load_table(), loss, skirt_dbc_hz=skirt, **kw)
    return R.run(a, b, tmp_path, log=lambda *x: None), b


def test_skirt_recovered_and_scales(tmp_path):
    res, b = run(tmp_path, -95.0)
    for s in res["summary"]:
        assert s["skirt_dbc_hz"] == pytest.approx(-95.0, abs=1.0)
        assert s["slope"] == pytest.approx(1.0, abs=0.1)
        assert s["verdict"] == "receiver skirt measured"
    assert b.max_input <= R.MAX_RX_INPUT_DBM
    assert (tmp_path / "points.csv").exists()


def test_source_dominated_gives_bound(tmp_path):
    res, _ = run(tmp_path, -101.6)
    s = [s for s in res["summary"] if s["offset_hz"] == 40e3][0]
    assert "upper bound" in s["verdict"]


def test_refuses_missing_attenuators_and_high_input(tmp_path):
    with pytest.raises(SystemExit):
        run(tmp_path, -100.0, loss=30.0)
    res, b = run(tmp_path, -100.0, loss=46.0)     # top gains predicted above -40 dBm are skipped
    assert b.max_input <= R.MAX_RX_INPUT_DBM


def test_needs_conducted():
    with pytest.raises(SystemExit):
        R.main(["--chain-loss-db", "60", "--fake"])


def test_predicted_input_monotonic():
    t = load_table()
    p = [R.predicted_input_dbm(t, g, 60) for g in (0, 32, 64)]
    assert p[0] < p[1] < p[2] < -40


def test_realistic_floor_gives_range_bound(tmp_path):
    res, _ = run(tmp_path, -101.6, floor_dbm_hz=-151.0)     # RTL-SDR floor at TUNER=28: -106 dBm in 34 kHz (task 0016)
    s = res["summary"][0]
    assert s["skirt_dbc_hz"] is None and "dynamic range" in s["verdict"] and s["range_bound_dbc_hz"] > -101.6
