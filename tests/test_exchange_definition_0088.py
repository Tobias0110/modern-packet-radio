# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""The one exchange definition (task 0088 A.1 / A.3): exchange = exact burst + ta_s + ack_s (+ ACK-slot extra, + start delay).

A test that fails on a double count: the five reference cases of analysis/results/exchange_accounting_0087 (section 3) run through the two-modem
loop (sim/iqloop, real C++ data burst and real C++ ACK, ideal timing, no offsets) with run_exchange for EVERY preset of tnc.hwprofile, and
  - the model burst (`airtime.burst_s`) equals the real C++ burst to 1e-9 s (the loop's finding_airtime_model_differs stays 0), every rate;
  - the real ACK equals `ack_s` to 1e-9 s;
  - run_exchange's exchange equals `hw.exchange_time_s(real burst, ...)` to 1e-6 s, and the physical exchange (real burst + ta_s + real ACK +
    the ACK-slot extra) equals it too. The former definition (burst + 90 ms) is 36.75 ms longer and fails every case.
Needs the release build of modem_native (skipped without it), as tests/test_iqloop_0086.py.
"""
import os
import types

import pytest

from modem import olla
from sim.iqloop import medium, timing
from sim.iqloop import layer as L
from sim.iqloop.chip import ChipParams
from sim.iqloop.layer import LayerServer
from sounder import frame_v1 as F
from tnc import aggregator, airtime, hwprofile, links
from tnc.radio_ack import run_exchange

BIN = None
pytestmark = pytest.mark.skipif(not L.available(), reason="modem_native not built (python3 cpp/build.py release)")
CASES = [(0, 1000), (6, 1000), (10, 1000), (0, 1), (10, 2048)]      # the five reference cases of the accounting report (mode id, user bytes)


def test_definition_constants():
    for name in hwprofile.PRESET_NAMES:
        p = hwprofile.load(name)
        assert p.exchange_overhead_s == p.ta_s + p.ack_s
        assert p.exchange_time_s(0.25) == pytest.approx(0.25 + p.ta_s + p.ack_s + p.ack_delay_extra_s(), abs=1e-12)
    assert airtime.EXCHANGE_OVERHEAD_S == hwprofile.PROTOCOL.exchange_overhead_s == links.EXCHANGE_OVERHEAD_S
    assert airtime.ACK_S == pytest.approx((F.PREAMBLE_LEN + airtime.HDR_SYMS + 16) / F.BASE_RATE, abs=1e-15)
    for rate in (0, 1, 2):
        assert airtime.tail_s(rate) == pytest.approx(8 / F.BASE_RATE + 8 / F.PAYLOAD_RATES[rate], abs=1e-15)
    for mode, n in CASES:
        assert links.burst_airtime_s(n, mode, 0) == airtime.burst_s(n, mode, 0)


@pytest.fixture(scope="module")
def world():
    chip = ChipParams(zero_offsets=True, rx_filter_delay_s=0.0)
    w = medium.make_world(lambda: LayerServer(BIN, chip.device_rate, 4096, 100.0), chip, "AWGN", 40.0, timing.load("zero"), 1, "ideal")
    w.a.callsign, w.b.callsign = "OE3AAA", "OE3BBB"
    w.t_next = 0.0          # the link clock continues over the cases (the receive streams are fed up to it)
    yield w
    for s in (w.a, w.b):
        s.server.close()


def test_model_burst_equals_the_cpp_burst_every_mode_and_rate(world):
    for mode in range(11):
        for rate in (0, 1, 2):
            for n in (1, 1000, 2048):
                h = dict(type=F.TYPE_DATA, source="OE3AAA", dest=1, seq=1, sinr=0, src_ssid=0, mode=mode, rate=rate)
                real = world.a.server.tx_burst(h, bytes(n))[2] / F.FS
                assert abs(real - airtime.burst_s(n, mode, rate)) < 1e-9, (mode, rate, n)
    hdr = dict(type=F.TYPE_ACK, source="OE3BBB", dest=1, seq=1, ack=1, sinr=0, src_ssid=0)
    assert abs(world.b.server.tx_burst(hdr, b"", has_payload=False)[2] / F.FS - airtime.ACK_S) < 1e-9


@pytest.mark.parametrize("preset", hwprofile.PRESET_NAMES)
def test_reference_cases_through_the_loop(world, preset):
    hw = hwprofile.load(preset)
    link = types.SimpleNamespace(hw=hw, min_ack_delay_s=hw.min_ack_delay_s, callsign="OE3AAA")
    env = medium.IqEnv(world, world.a, world.b, link)
    opts = olla.design_options()
    t = world.t_next
    for mode, n in CASES:
        opt = next(o for o in opts if o.mode == mode and o.rate == 0)
        cws = [bytes(s) for s in airtime.codeword_user_sizes(n)]
        b = aggregator.Burst(1, "OE3BBB", [], opt, cws, n, airtime.burst_s(n, mode, 0), False, True, 0.0, src="OE3AAA")
        world.counts.clear()
        o = run_exchange(b, t, env, min_ack_delay_s=hw.min_ack_delay_s, hw=hw, ready_fn=env.ready_fn)
        env.flush()
        r = world.log[-1]
        assert o.result.status == "acked" and r["ack"], (preset, mode, n)
        assert world.counts.get("finding_airtime_model_differs", 0) == 0 and world.counts.get("finding_ack_airtime_differs", 0) == 0
        ex = o.t_end - r["t"]
        ready = r["r_used"]                       # the receiver's decode-ready time run_exchange used (the model's: ideal timing)
        assert ready == hw.decode_ready_s(mode, 0, n)
        want = hw.exchange_time_s(r["d_real"], hw.min_ack_delay_s, ready_s=ready + hw.tx_output_latency_s)   # the ACK cannot start before the decode-ready time + the stream's output latency (task 0098 C.3)
        assert abs(ex - want) < 1e-6, (preset, mode, n, ex, want)
        physical = r["d_real"] + hw.ta_s + r["ack_len_s"] + hw.ack_delay_extra_s(hw.min_ack_delay_s, ready + hw.tx_output_latency_s)
        assert abs(physical - want) < 1e-6
        former = r["d_real"] + airtime.HEADER_S + hw.ta_s + hw.ack_s + hw.ack_delay_extra_s(hw.min_ack_delay_s, ready)   # burst + 90 ms (+ 2 x TX latency)
        assert abs(ex - former) > 0.03                                                       # the former double count fails
        t = o.t_end + 0.05
    world.t_next = t
