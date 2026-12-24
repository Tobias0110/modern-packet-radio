# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst-filling message size (task 0052 item 3a/b): tnc.fillplan against the real aggregator, every mode and rate, both caps."""
import pytest

from tnc import aggregator as A
from tnc import fillplan, limits, pack

CAPS = [(7936, 3.0), (7936, 10.0), (4000, 3.0), (2000, 10.0), (7936, 1.0), (7936, 0.5), (7936, 2.0), (1500, 0.7)]
MODES = [(o.mode, o.rate) for o in A.DESIGN]


def _burst(agg, mode, rate, length, n, overhead=0, ssid=False, extra=1):
    src = "OE3TEC-1" if ssid else ""
    for _ in range(n + extra):                                  # one more than the plan: the burst must stop at n
        agg.add_native(bytes(length + overhead), "OE3XYZ", 0.0, source=src)
    return agg.build(0.0)


@pytest.mark.parametrize("mb,air", CAPS)
@pytest.mark.parametrize("mode,rate", MODES)
def test_plan_fills_burst_fixed_mode(mb, air, mode, rate):
    agg = A.Aggregator(mb, air, rates=A.RateBook(force=(mode, rate)))
    mf = agg.max_frame()
    length, n, u = fillplan.plan(mf, mb, air, mode, rate)
    full = fillplan.full_burst_bytes(mb, air, mode, rate)
    b = _burst(agg, mode, rate, length, n)
    assert len(b.frames) == n and b.n_user == u
    assert length <= mf
    # the aggregator's burst is full: 99 % of the largest burst the two caps allow (a cap smaller than one minimum frame always sends the frame alone)
    if full >= limits.n_user_single(limits.MIN_ACCEPT_FRAME):
        assert b.n_user <= mb and b.air_s <= air + 1e-9
        assert b.n_user >= 0.99 * full, (length, n, b.n_user, full)


@pytest.mark.parametrize("mb,air", CAPS)
@pytest.mark.parametrize("mode,rate", [(0, 2), (3, 1), (5, 0), (10, 0), (10, 1), (7, 2)])
def test_plan_automatic_max_frame_is_base_mode(mb, air, mode, rate):
    """Automatic mode: max_frame follows the base mode, the burst goes in the peer's mode; never above max_frame, fill >= 99 %."""
    agg = A.Aggregator(mb, air, rates=A.RateBook(force=(mode, rate)))
    mf = A.Aggregator(mb, air).max_frame()
    length, n, u = fillplan.plan(mf, mb, air, mode, rate)
    assert length <= mf
    full = fillplan.full_burst_bytes(mb, air, mode, rate)
    if n > 1 or full >= 0.99 * u:                              # n == 1 below max_frame: the burst is one message, fill is what the caps allow at max_frame
        b = _burst(agg, mode, rate, length, n)
        assert len(b.frames) == n and b.n_user == u
        if n > 1:
            assert u >= 0.99 * full


@pytest.mark.parametrize("overhead,ssid", [(0, False), (8, False), (0, True), (12, True)])
def test_plan_overhead_and_ssid(overhead, ssid):
    agg = A.Aggregator(rates=A.RateBook(force=(8, 0)))
    mf = agg.max_frame()
    length, n, u = fillplan.plan(mf, 7936, 3.0, 8, 0, overhead)
    assert length + overhead <= mf                                # task 0093: an SSID costs no item bytes (task 0051's kind 3 cost 2)
    b = _burst(agg, 8, 0, length, n, overhead, ssid)
    assert len(b.frames) == n and b.n_user == u and u >= 0.99 * fillplan.full_burst_bytes(7936, 3.0, 8, 0)


def test_plan_never_exceeds_max_frame_and_is_exact():
    for mf in (330, 1000, 2414, 5000, 7902):
        for mode, rate in MODES[::5]:
            length, n, u = fillplan.plan(mf, 7936, 3.0, mode, rate, overhead=4)
            assert length + 4 <= mf and u == pack.n_user_for([length + 4] * n) and u <= 7936
            # one byte longer would not fit n items (the plan is the largest)
            try:
                bigger = pack.n_user_for([length + 5] * n)
            except ValueError:
                bigger = 1 << 30
            assert bigger > 7936 or length + 5 > mf or fillplan.airtime.burst_s(bigger, mode, rate) > 3.0


def test_task_example_7936_bytes_four_messages_of_1974():
    assert fillplan.plan(2414, 7936, 3.0, 10, 0) == (1974, 4, 7936)           # 64-QAM 5/6 at 28.3 ksym/s: byte cap reached first
    assert fillplan.plan(7902, 7936, 10.0, 10, 0) == (7902, 1, 7936)          # fixed mode, one message per burst


def test_client_fill_plan_follows_the_mode():
    """NativeClient.fill_plan over the socket: base mode without an estimate, a fixed mode after the KISS side set one, back to automatic."""
    import socket
    from tests.test_tnc_native_core import VClock
    from tnc import kiss, radiolink, server
    from tnc.native import NativeService
    from tnc.native_client import NativeClient
    vc = VClock()
    a, _ = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc)
    ks = server.TncServer(a, port=0, poll_s=0.002, native=NativeService(a, port=0, poll_s=0.002)).start()
    try:
        with socket.create_connection(("127.0.0.1", ks.port), timeout=3), NativeClient.connect("127.0.0.1", ks.native.port, "t", timeout=3) as c:
            lim = c.query_limits()
            assert c.fill_plan("OE3BBB") == fillplan.plan(lim.max_frame, lim.max_burst_bytes, lim.max_burst_airtime_ms / 1000, 0, 2)
            assert c.set_mode(10, 0)
            assert c.fill_plan("OE3BBB") == (7902, 1, 7936)                  # fixed mode: max_frame 7902, one message fills the burst
            assert c.fill_plan("OE3BBB", overhead=6)[0] == 7896 and c.fill_plan("OE3BBB-1")[0] == 7902      # no SSID cost since task 0093
    finally:
        ks.stop()


def test_session_streams_full_bursts_in_automatic_mode():
    """ARDOP session layer (task 0052 item 3d): DATA items of the burst-filling size, 4 per burst (not 3 x 2410 B = 92 %) in automatic mode."""
    from analysis.ardop_goodput_0049 import Rig
    rig = Rig(None, 28.0, 1, True)
    rig.connect()
    rec, orig = [], rig.a.agg.build

    def build(now, until=None):
        b = orig(now, until)
        if b is not None and not b.probe:
            rec.append((b.n_user, len(b.frames)))
        return b
    rig.a.agg.build = build
    rig.sa.write(bytes(range(256)) * 200)                                                  # 51 200 B
    rig.until(lambda: rig.sa.buffer_bytes() == 0 and rig.rx["b"] == 51200)
    assert rec[0][0] == 7936 and all(n == 7936 and f == 4 for n, f in rec[:-1]), rec        # every burst but the last is exactly full
    assert rig.a.max_frame == 2414                                                         # (the limit that made 3 x 2410 B the old cut)
