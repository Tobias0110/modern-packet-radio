# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Closed-loop link test and fake radio (task 0011 part 3): protocol logic with the software radio, no hardware."""
import json

import numpy as np
import pytest

from analysis import link_test as LT
from modem.olla import Olla, design_options
from sounder import frame_v1 as V1
from sounder.channel_emu import Emulator
from sounder.emu_radio import FakeLoop, noise_var


def make_link(snr34, fd=0.0, burst=512, latency_s=0.04, seed=3, ctrl=None, drop_acks=False):
    emu = Emulator(V1.FS, fd, seed, limit=None) if fd > 0 else None
    radio = FakeLoop(-20.0, snr34, emu, latency_s=latency_s, seed=seed)
    if drop_acks:
        tx = radio.tx
        radio.tx = lambda x, tag="tx": tx(np.zeros_like(x) if isinstance(tag, dict) and tag["kind"] == "ack" else x, tag)
    radio.start()
    return LT.Link(radio, ctrl or Olla(), burst, -20.0, emu), radio, emu


def test_fake_radio_noise_level_and_latency():
    r = FakeLoop(-20.0, 20.0, None, latency_s=0.05, seed=2)
    r.start()
    x = np.ones(2000, complex) * 10 ** (-20 / 20)
    c0 = r.tx(x, "t")
    r.wait(c0 + 30_000)
    y = r.rx(0, c0 + 30_000)
    on = np.flatnonzero(np.convolve(np.abs(y), np.ones(50) / 50, "same") > 0.05)
    assert abs(on[0] - c0 - 0.05 * V1.FS) < 100 and on[-1] - on[0] < 2200
    noise = np.delete(y, np.s_[on[0] - 5:on[-1] + 5])
    assert np.mean(np.abs(noise) ** 2) == pytest.approx(noise_var(-20.0, 20.0), rel=0.05)
    assert noise_var(-20.0, 20.0) == pytest.approx(10 ** -2 * (V1.FS / 34e3) / 100)
    assert np.array_equal(r.rx(100, 500), y[100:500])          # reading is repeatable


def test_static_link_climbs_and_accounts_time():
    link, radio, _ = make_link(40.0, burst=512)
    LT.calibrate(link)
    assert 0.03 < link.lat[-1] < 0.06
    rows = link.run(1e9, max_exchanges=5)
    assert all(r["header_rx"] and r["ack_rx"] and r["cw_ok"] == r["cw_total"] for r in rows)
    assert rows[0]["mode"].startswith("QPSK 1/2 @ 7.08") and rows[-1]["mode"] == "64-QAM 5/6 @ 28.30 k"
    assert [r["seq"] for r in rows] == [0, 1, 2, 3, 4] and all(r["new_bytes"] == 512 for r in rows)
    r = rows[-1]
    assert r["t_exchange_s"] == pytest.approx(r["t_data_s"] + r["t_ack_s"] + 3 * 0.005)
    assert r["t_ack_s"] == pytest.approx(260 / V1.BASE_RATE, abs=1e-3) and r["overhead_proto_s"] == pytest.approx(r["t_exchange_s"] - r["t_payload_s"])
    assert 0.07 < r["overhead_proto_s"] < 0.1                  # ADR 0019: about 85 ms with the 7.075 k header and ACK
    assert r["latency_s"] == pytest.approx(0.04, abs=0.003) and r["sinr_report_db"] > 25
    s = LT.summarize(rows)
    assert s["codeword_per"] == 0 and s["ack_loss"] == 0 and s["goodput_protocol_kbps"] > 0
    assert s["goodput_protocol_kbps"] == pytest.approx(5 * 512 * 8 / sum(r["t_exchange_s"] for r in rows) / 1e3)
    assert sum(s["modes"].values()) == 5 and s["assumed_overhead_ms"] == 45.0


def test_lost_ack_repeats_burst_and_goes_to_base():
    ctrl = Olla()
    ctrl.update(True, [True], snr34_db=40.0)                   # start in the top mode
    link, radio, _ = make_link(40.0, burst=512, ctrl=ctrl, drop_acks=True)
    rows = link.run(1e9, max_exchanges=3)
    assert [r["seq"] for r in rows] == [0, 0, 0]               # same sequence number repeated
    assert [r["ack_sent"] for r in rows] == [True] * 3 and not any(r["ack_rx"] for r in rows)
    assert [r["new_bytes"] for r in rows] == [512, 0, 0]       # delivered once
    assert rows[1]["margin_db"] == pytest.approx(rows[0]["margin_db"] + 1.0) and rows[2]["margin_db"] == pytest.approx(rows[0]["margin_db"] + 2.0)
    assert rows[0]["mode"] != rows[2]["mode"] and rows[2]["mode"].startswith("QPSK 1/2 @ 7.08")   # two lost ACKs: base mode
    assert LT.summarize(rows)["no_feedback_fraction"] == 1.0


def test_fading_link_uses_protocol_clock_and_logs_channel(tmp_path):
    link, radio, emu = make_link(35.0, fd=13.4, burst=512)
    rows = link.run(1e9, max_exchanges=4)
    ev = [e for e in emu.events if isinstance(e[0], dict) and e[0]["kind"] == "data"]
    assert len(ev) == 4
    for e, r in zip(ev, rows):
        assert e[1] == int(round(r["t_proto_start_s"] * V1.FS))        # burst placed at its protocol time
    ack = [e for e in emu.events if isinstance(e[0], dict) and e[0]["kind"] == "ack"]
    assert ack[0][1] == int(round((rows[0]["t_data_s"] + 0.005) * V1.FS))
    from sounder.channel_emu import write_gain_log
    z = np.load(write_gain_log(tmp_path / "g.npz", emu))
    assert len(z["event_tag"]) == len(emu.events) and z["gain"].shape[1] == 1


def test_sim_reference_and_main_fake(tmp_path):
    import sys
    paths = list(sys.path)
    ref = LT.sim_reference(30.0, 5.0, 2048, seconds=40.0, seeds=(1,))
    assert sys.path == paths                                    # sim_module restores sys.path
    assert 10 < ref["goodput_kbps"] < 100 and 0 <= ref["cw_per"] < 0.5
    with LT.sim_module() as rc:
        assert all(v == 0.0 for v in rc.PAPR.values()) and rc.BASE_RS == V1.BASE_RATE
    with LT.sim_module() as rc:
        assert rc.PAPR["16QAM"] == 0.0
    out = LT.main(["--fake", "--snr", "35", "--fd", "5", "--burst", "512", "--protocol-s", "1", "--max-exchanges", "3",
                   "--out", str(tmp_path), "--compare-sim"])
    assert len(out) == 1 and out[0]["sim"]["goodput_kbps"] > 0 and out[0]["exchanges"] == 3
    assert (tmp_path / "summary.json").exists() and list(tmp_path.glob("exchanges_*.csv")) and list(tmp_path.glob("gain_*.npz"))
    assert json.loads((tmp_path / "summary.json").read_text())[0]["burst_bytes"] == 512
    assert design_options()[0].mode == 0
