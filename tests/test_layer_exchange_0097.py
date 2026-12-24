# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0097 D.5: the sender's side of the exchange in the layer (modem_native.BurstTransceiver.submit_exchange) and the two-modem loop that uses it (`exchange="cpp"`).

(i)   a value Python must not send is a ValueError before C++ is called (codeword sizes, sender, probe with bytes, the knobs of step 2);
(ii)  the transmission log of the layer: where each burst of an exchange is in the TX stream, which codewords it carries, the burst's samples in the TX ring;
(iii) one exchange end to end through the loop (first transmission, ACK slot, outcome) is the same as tnc.radio_ack.run_exchange on the same seed and channel;
(iv)  a lost-codeword retry (repeat of the missing codewords after the ACK) and a spurious time-out: the transfer completes, the layer's decisions agree with the
      Python state machine that is fed with what the medium saw (no `finding_cpp_*`), and a repeat after a time-out starts at or after the bound.
Needs the release build ($MODEM_NATIVE_DIR); skipped without it. The loop cases are small (about a second each).
"""
import glob
import os

import pytest

from sim.iqloop import layer as L
from sim.iqloop.run import run_transfer
from sounder import frame_v1 as F

_DIR = os.environ.get("MODEM_NATIVE_DIR", L.DEFAULT_DIR)
pytestmark = pytest.mark.skipif(not glob.glob(os.path.join(_DIR, "modem_native*.so")), reason="modem_native not built (python3 cpp/build.py release)")

RATE = 150000
HDR = dict(type=F.TYPE_DATA, source="OE3AAA", dest=0x1234, seq=9, sinr=255, src_ssid=0, mode=2, rate=0)
SENDER = F.address_hash("OE3AAA")


def _layer(**kw):
    return L.LayerServer(None, RATE, 1024, 10.0, **kw)


def test_i_value_errors():
    s = _layer()
    user = bytes(range(200)) * 2
    with pytest.raises(ValueError):
        s.submit_exchange(HDR, user, True, 0, SENDER, True, 2, [100, 100])             # the sizes do not add up to the user bytes
    with pytest.raises(ValueError):
        s.submit_exchange(HDR, user, True, 0, SENDER, True, 2, [])                     # a payload needs codewords
    with pytest.raises(ValueError):
        s.submit_exchange(HDR, b"", False, 0, SENDER, True, 2, [10])                   # a probe has none
    with pytest.raises(ValueError):
        s.submit_exchange(HDR, user, True, 0, 0xFFFF, True, 2, [400])                  # no such sender hash
    with pytest.raises(ValueError):
        s.submit_exchange(HDR, user, True, 0, SENDER, True, -1, [400])                 # a negative retry limit
    with pytest.raises(ValueError):
        s.submit_exchange(HDR, user, True, 0, SENDER, True, 2, [400] * 17)             # more codewords than the burst can carry
    with pytest.raises(ValueError):
        s.submit_exchange(dict(HDR, dest=0xFFFF), user, True, 0, SENDER, True, 2, [400])   # nobody answers a broadcast
    N = L.native()
    for bad in (dict(own_mark_depth=0), dict(received_ack_depth=5000), dict(driver_lead=-1), dict(tail=2 ** 31), dict(mark_own_tx=1)):
        with pytest.raises(ValueError):
            N.BurstTransceiver(mode="step", **bad)
    with pytest.raises(ValueError):
        s.t.transmission_log(5)                                                       # not logged yet
    N.BurstTransceiver(mode="step", mark_own_tx=False, own_tx_dc_exclude=False, own_mark_depth=4, received_ack_depth=4, driver_lead=300, pa_lead=100, tail=60, pa_fitted=True)


def test_ii_transmission_log():
    s = _layer()
    user = bytes((i * 7) & 0xFF for i in range(800))
    status, jid, n_core, n_dev = s.submit_exchange(HDR, user, True, 2048, SENDER, True, 2, [400, 400])
    assert status == "QUEUED"
    log = s.new_transmissions()
    assert log == [(2048, 2048 + n_dev, jid, 0x3, 800)]
    assert s.new_transmissions() == []
    iq = s.pull_burst(2048, 2048 + n_dev)                                              # the burst is in the TX ring where the log says
    assert len(iq) == n_dev and abs(iq).max() > 0.1
    assert abs(iq[:16]).max() < abs(iq).max()                                          # and starts with the ramp, not at full scale


def _case(ex, **kw):
    c = dict(scenario="AWGN", esn0_db=30.0, policy="auto", size=1000, seed=1, scan_ms=10.0, block=1024, chip=dict(rx_filter_delay_s=0.031e-3, tx_filter_delay_s=0.0),
             hw="pi4_hat150", ack_margin_ms=12.5, decode="pi_v3b", exchange=ex)
    c.update(kw)
    return c


def _findings(r):
    return {k: v for k, v in r["iq"]["counts"].items() if k.startswith("finding")}


@pytest.fixture(autouse=True)
def _rx_env(monkeypatch):
    monkeypatch.setenv("MODEM_V3B", "1")
    monkeypatch.setenv("MODEM_DC", "1")


def test_iii_one_exchange_end_to_end_equals_the_python_exchange():
    py, cp = run_transfer(_case("python")), run_transfer(_case("cpp"))
    assert py["ok"] and cp["ok"]
    assert (cp["seconds"], cp["goodput_kbps"], cp["retx_blocks"]) == (py["seconds"], py["goodput_kbps"], py["retx_blocks"])
    assert [(r["dir"], r["seq"], r["mode"], r["ncw"], r["hdr"], r["ack"], r["late"], r["cw_lost"]) for r in sorted(cp["iq"]["log"], key=lambda r: r["t_air"])] == \
           [(r["dir"], r["seq"], r["mode"], r["ncw"], r["hdr"], r["ack"], r["late"], r["cw_lost"]) for r in sorted(py["iq"]["log"], key=lambda r: r["t_air"])]
    assert _findings(cp) == {} and cp["iq"]["conflicts"] == 0


def test_iv_lost_codewords_repeat_after_the_ack():
    """ALPINE 20 dB seed 1 (10 kB): the second burst of the transfer loses codewords; the repeat carries the missing ones and the exchange ends ACKED; the same as run_exchange."""
    py, cp = run_transfer(_case("python", scenario="ALPINE", esn0_db=20.0, size=10000)), run_transfer(_case("cpp", scenario="ALPINE", esn0_db=20.0, size=10000))
    assert py["ok"] and cp["ok"]
    assert cp["iq"]["counts"].get("cw_lost", 0) > 0 and cp["link_a"]["retries"] + cp["link_b"]["retries"] >= 1
    assert (cp["seconds"], cp["goodput_kbps"]) == (py["seconds"], py["goodput_kbps"])
    assert _findings(cp) == {}


def test_v_time_out_repeat_is_not_before_the_bound():
    """ALPINE 30 dB, fixed 64-QAM, seed 2 (10 kB): ACKs that end after the sender's bound (the time-out path) and repeats after it. The layer's decisions agree with the
    Python state machine fed with what the medium saw; every repeat after a time-out starts at or after the bound of the transmission before it."""
    cp = run_transfer(_case("cpp", scenario="ALPINE", esn0_db=30.0, policy="fixed", mode=9, rate=0, size=10000, seed=2))
    assert cp["ok"]
    assert _findings(cp) == {}
    log = sorted(cp["iq"]["log"], key=lambda r: r["t_air"])
    assert cp["iq"]["counts"].get("ack_late", 0) >= 1
    for a, b in zip(log, log[1:]):
        if a["dir"] == b["dir"] and a["seq"] == b["seq"] and not (a["ack"] and not a["late"]):    # the same sender repeats its burst after a lost / late ACK or no ACK
            assert b["t_air"] >= a["t_air"] + a["d"] + a["t_out"] - 1e-3, (a, b)                  # not before the end of the ACK slot (one I2S period of slack)
