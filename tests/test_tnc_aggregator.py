# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tnc/aggregator.py (task 0040 item 1): next-hop keys and hash, classification, queues, caps, urgent first, mode at build time."""
import pytest

from modem import olla
from sounder import frame_v1 as F
from tnc import airtime, ax25, limits, pack
from tnc.aggregator import BASE, BCAST, Aggregator, RateBook, base_call, classify, hop_hash, hop_key

ME = "OE3AAA-1"


def fast(**kw):
    """Aggregator with a fixed fast mode (64-QAM 5/6 at 28.3 ksym/s); the automatic mode starts at the base mode."""
    return Aggregator(rates=RateBook(force=(10, 0)), **kw)


def iframe(dest, n=256, digis=(), src=ME, ns=0):
    return ax25.i_frame(dest, src, ns, 0, bytes(n), digis=digis)


def test_hop_key_and_hash_are_the_full_call():
    """Task 0093 (rewritten; until then the base call keyed and hashed a hop, `ignore_the_ssid`): each SSID is its own station."""
    assert base_call("oe3qqq-12") == "OE3QQQ" and hop_key("oe3qqq-1") == "OE3QQQ-1" != hop_key("OE3QQQ-2") == "OE3QQQ-2"
    assert hop_key("OE3QQQ-0") == hop_key("OE3QQQ") == "OE3QQQ"
    assert hop_hash("OE3QQQ") == F.callsign_hash("OE3QQQ") != F.BROADCAST
    assert hop_hash(hop_key("OE3QQQ-7")) == F.callsign_hash("OE3QQQ-7") != hop_hash(hop_key("OE3QQQ"))
    assert hop_hash(BCAST) == F.BROADCAST and hop_key("") == BCAST


def test_next_hop_is_the_first_unused_digipeater_via_the_server_text():
    f = ax25.i_frame("OE3BBB-1", ME, 0, 0, b"x", digis=["OE3DIG-2"])
    assert hop_key(ax25.next_hop(f)) == "OE3DIG-2"                   # with its SSID (task 0093)


def test_classify_urgent_and_broadcast():
    d, s = "OE3BBB-1", ME
    assert classify(ax25.s_frame(d, s, "RR", 3)) == (True, False)
    assert classify(ax25.s_frame(d, s, "REJ", 3)) == (True, False)
    for sub in ("SABM", "UA", "DISC", "DM"):
        assert classify(ax25.u_frame(d, s, sub)) == (True, False)
    assert classify(iframe(d)) == (False, False)
    assert classify(ax25.ui("APRS", s, b"!pos")) == (False, True)
    assert classify(ax25.ui("CQ", s, b"hello")) == (False, True)
    assert classify(ax25.ui("APDW17", s, b"x")) == (False, True)
    assert classify(ax25.ui("OE3BBB-1", s, b"to a station")) == (False, False)       # UI to a station callsign is link traffic
    assert classify(ax25.ui("MYLIST", s, b"x"), broadcast_dests=("MYLIST",)) == (False, True)
    assert classify(b"\x01\x02\x03") == (False, True)                                  # not AX.25: no radio-level partner


def test_one_hop_arrival_order_and_never_mixing_hops():
    ag = fast()
    fr = [iframe("OE3BBB-1", ns=i) for i in range(3)]
    other = iframe("OE3CCC-1")
    ag.add(fr[0], "OE3BBB-1", 0.0)
    ag.add(other, "OE3CCC-1", 0.0)
    ag.add(fr[1], "OE3BBB-1", 0.0)
    ag.add(iframe("OE3BBB-2"), "OE3BBB-2", 0.0)          # same base, other SSID: another station since task 0093, its own burst
    ag.add(fr[2], "OE3BBB-1", 0.001)
    b = ag.build(0.01)
    assert b.key == "OE3BBB-1" and [f.frame for f in b.frames] == fr
    b2 = ag.build(0.02)
    assert b2.key == "OE3CCC-1" and [f.frame for f in b2.frames] == [other]
    b3 = ag.build(0.025)
    assert b3.key == "OE3BBB-2" and len(b3.frames) == 1 and b3.dest_hash != b.dest_hash and len(ag) == 0
    assert ag.build(0.03) is None


def test_burst_payload_follows_the_offset_rule_and_survives_unpacking():
    ag = fast()
    fr = [iframe("OE3BBB-1", n=200 + i, ns=i) for i in range(5)]
    for f in fr:
        ag.add(f, "OE3BBB-1", 0.0)
    b = ag.build(0.0)
    assert pack.unpack(b.codewords) == [(pack.KIND_AX25, f) for f in fr]
    assert b.n_user == sum(len(c) for c in b.codewords) == pack.n_user_for([len(f) for f in fr])
    assert b.dest_hash == F.callsign_hash("OE3BBB-1")


def test_byte_cap_2048_including_offsets():
    ag = fast(max_burst_bytes=2048, max_burst_airtime_s=10.0)      # the former default (setting, no longer the default)
    for i in range(12):
        ag.add(iframe("OE3BBB-1", n=256 - 15 + 0, ns=i % 8), "OE3BBB-1", 0.0)      # 256-byte frames
    n = len(iframe("OE3BBB-1", n=241))
    b = ag.build(0.0)
    assert b.n_user <= 2048 < pack.n_user_for([n] * (len(b.frames) + 1))
    assert len(b.frames) + len(ag) == 12 and len(ag) > 0
    ag2 = fast(max_burst_bytes=2048)
    ag2.add(ax25.i_frame("OE3BBB-1", ME, 0, 0, bytes(900)), "OE3BBB-1", 0.0)      # one frame always goes, even above the cap
    ag2.add(ax25.i_frame("OE3BBB-1", ME, 1, 0, bytes(900)), "OE3BBB-1", 0.0)
    ag2.add(ax25.i_frame("OE3BBB-1", ME, 2, 0, bytes(900)), "OE3BBB-1", 0.0)
    assert len(ag2.build(0.0).frames) == 2


def test_air_time_cap_half_a_second():
    ag = Aggregator(rates=RateBook(force=(0, 2)), max_burst_airtime_s=0.5)        # QPSK 1/2 at 7.075 ksym/s: 274-byte frame about 0.37 s
    for i in range(8):
        ag.add(iframe("OE3BBB-1", n=241, ns=i), "OE3BBB-1", 0.0)
    b = ag.build(0.0)
    assert len(b.frames) == 1 and b.air_s > 0.3
    assert airtime.burst_s(pack.n_user_for([len(b.frames[0].frame)] * 2), 0, 2) > 0.5
    ag = Aggregator(rates=RateBook(force=(10, 0)), max_burst_airtime_s=0.5, max_burst_bytes=2048)       # 64-QAM 5/6 at 28.3 ksym/s: the whole 2 kB fit in 0.5 s
    for i in range(8):
        ag.add(iframe("OE3BBB-1", n=241, ns=i), "OE3BBB-1", 0.0)
    b = ag.build(0.0)
    assert b.air_s <= 0.5 and len(b.frames) == 7


def test_defaults_are_the_proposed_pair_in_one_place():
    ag = Aggregator()
    assert (ag.max_burst_bytes, ag.max_burst_airtime_s) == (limits.DEFAULT_MAX_BURST_BYTES, limits.DEFAULT_MAX_BURST_AIRTIME_S) == (7936, 3.0)


def test_limits_are_the_frame_v1_maximum_and_validated():
    assert limits.BYTES_RANGE == (16, F.MAX_CODEWORDS * (F.MAX_CW_BYTES - F.CRC_BYTES)) and limits.BYTES_RANGE[1] == 7936
    assert limits.CW_USER == airtime.CW_USER and limits.OFFSET_BYTES == pack.OFFSET_BYTES
    for bad in ((15, 3.0), (7937, 3.0), (7936, 0.19), (7936, 10.01)):
        with pytest.raises(ValueError):
            Aggregator(max_burst_bytes=bad[0], max_burst_airtime_s=bad[1])
    ag = Aggregator()
    with pytest.raises(ValueError):
        ag.set_limits(max_burst_bytes=20000)
    assert ag.max_burst_bytes == 7936                       # nothing changed
    ag.set_limits(max_burst_airtime_s=0.2)
    assert ag.max_burst_airtime_s == 0.2 and ag.max_burst_bytes == 7936


def n_user_or_inf(lens):
    try:
        return pack.n_user_for(lens)
    except ValueError:                                      # more than 16 codewords
        return float("inf")


def test_whichever_limit_is_reached_first():
    def burst(force, **kw):
        ag = Aggregator(rates=RateBook(force=force), **kw)
        for i in range(60):
            ag.add(iframe("OE3BBB-1", n=241, ns=i % 8), "OE3BBB-1", 0.0)
        return ag.build(0.0)
    b = burst((10, 0))                                      # 64-QAM 5/6 28.3k: 7936 B = 0.52 s, the byte limit binds
    assert b.n_user <= 7936 and b.air_s < 3.0 and n_user_or_inf([len(b.frames[0].frame)] * (len(b.frames) + 1)) > 7936
    b = burst((0, 2))                                       # QPSK 1/2 7.08k: the 3 s air time binds, about 2.2 kB
    assert b.air_s <= 3.0 and b.n_user < 2500
    assert airtime.burst_s(n_user_or_inf([len(b.frames[0].frame)] * (len(b.frames) + 1)), 0, 2) > 3.0
    b = burst((10, 0), max_burst_bytes=1000)
    assert b.n_user <= 1000 and len(b.frames) == 3
    b = burst((10, 0), max_burst_airtime_s=0.2)
    assert b.air_s <= 0.2


def test_max_frame_rule():
    ag = Aggregator(rates=RateBook(force=(10, 0)))
    assert ag.max_frame() == limits.ABSOLUTE_MAX_FRAME == 7902     # byte limit binds at 64-QAM 5/6 (air time 0.52 s)
    big = ag.max_frame()
    fr = ax25.i_frame("OE3BBB-1", ME, 0, 0, bytes(big - 16))
    assert len(fr) == big
    ag.add(fr, "OE3BBB-1", 0.0)                                 # a frame of exactly `big` bytes goes alone
    b = ag.build(0.0)
    assert len(b.frames) == 1 and b.n_user <= 7936 and len(b.codewords) == 16
    with pytest.raises(ValueError):
        ag.add(bytes(7903), "OE3BBB-1", 0.0)
    # at the base mode the air time binds: the frame fits 3 s and one byte more does not (above the 330-byte floor)
    ag = Aggregator()
    mf = ag.max_frame()
    assert 2000 < mf < 2500
    assert airtime.burst_s(limits.n_user_single(mf), BASE.mode, BASE.rate) <= 3.0 < airtime.burst_s(limits.n_user_single(mf + 1), BASE.mode, BASE.rate)
    assert pack.n_user_for([mf]) == limits.n_user_single(mf)
    assert Aggregator(max_burst_bytes=2048).max_frame() == limits.frame_limit_bytes(2048) == 2036
    assert Aggregator(max_burst_airtime_s=0.2).max_frame() == limits.MIN_ACCEPT_FRAME             # floor for air time alone
    assert Aggregator(max_burst_bytes=100).max_frame() == limits.frame_limit_bytes(100)             # the byte limit still applies
    assert Aggregator(rates=RateBook(force=(10, 0)), max_burst_airtime_s=0.2).max_frame() > 1500   # fixed fast mode: larger


def test_urgent_hop_goes_first_but_order_inside_a_hop_is_kept():
    ag = Aggregator(rates=RateBook(force=(10, 0)))
    d1 = [iframe("OE3BBB-1", ns=i) for i in range(3)]
    for f in d1:
        ag.add(f, "OE3BBB-1", 0.0)
    rr = ax25.s_frame("OE3CCC-1", ME, "RR", 2)
    ag.add(rr, "OE3CCC-1", 0.05)
    b = ag.build(0.06)
    assert b.key == "OE3CCC-1" and b.frames[0].urgent
    b = ag.build(0.07)
    assert [f.frame for f in b.frames] == d1
    # an urgent frame behind data of the same hop: the burst takes them in queue order
    ag.add(d1[0], "OE3BBB-1", 0.1)
    rr2 = ax25.s_frame("OE3BBB-1", ME, "RR", 2)
    ag.add(rr2, "OE3BBB-1", 0.11)
    assert [f.frame for f in ag.build(0.2).frames] == [d1[0], rr2]


def test_without_urgent_frames_the_oldest_frame_decides():
    ag = fast()
    ag.add(iframe("OE3CCC-1"), "OE3CCC-1", 0.0)
    ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.1)
    assert ag.build(0.2).key == "OE3CCC-1"


def test_broadcast_own_group_base_mode_and_station_ui_is_link_traffic():
    rb = RateBook(force=(10, 0))
    ag = Aggregator(rates=rb)
    ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
    beacon = ax25.ui("APRS", ME, b"!4800.00N/01600.00E>test")
    ag.add(beacon, "APRS", 0.001)
    ag.add(beacon, "APRS", 0.002)
    ag.add(ax25.ui("OE3BBB-1", ME, b"file chunk"), "OE3BBB-1", 0.003)
    ag.add(iframe("OE3BBB-1", ns=1), "OE3BBB-1", 0.004)
    b = ag.build(0.01)
    assert b.key == "OE3BBB-1" and len(b.frames) == 3                   # I, UI to the station, I: link traffic, one burst
    b = ag.build(0.02)
    assert b.bcast and b.key == BCAST and len(b.frames) == 2 and (b.opt.mode, b.opt.rate) == (BASE.mode, BASE.rate)
    assert b.dest_hash == F.BROADCAST and not b.ack_requested


def test_mode_is_chosen_when_the_burst_is_built_per_hop():
    o1, o2 = olla.Olla(olla.design_options(), margin=1.0), olla.Olla(olla.design_options(), margin=1.0)
    o1.est, o2.est = 30.0, 4.0
    rb = RateBook(factory=lambda key: {"OE3BBB-1": o1, "OE3CCC-1": o2}[key])
    ag = Aggregator(rates=rb)
    ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
    ag.add(iframe("OE3CCC-1"), "OE3CCC-1", 0.0)
    ag.add(iframe("OE3CCC-1", ns=1), "OE3CCC-1", 0.0)
    fast = ag.build(0.1)
    o1.est = 3.0                                          # the estimate changes while frames wait: the next burst uses the new mode
    slow = ag.build(0.1)
    assert fast.opt.info_rate > slow.opt.info_rate
    ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.2)
    assert ag.build(0.2).opt.info_rate < fast.opt.info_rate


def test_ack_policy_single_frame_bursts_have_no_radio_ack():
    assert Aggregator().ack_policy == "urgent"            # default since planning update 34
    ag = Aggregator(ack_policy="aggregated")
    ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
    ag.rates.set_force((10, 0))
    assert not ag.build(0.0).ack_requested                # one frame, one codeword
    for i in range(2):
        ag.add(iframe("OE3BBB-1", ns=i), "OE3BBB-1", 1.0)
    assert ag.build(1.0).ack_requested                    # two frames
    ag.add(ax25.i_frame("OE3BBB-1", ME, 0, 0, bytes(700)), "OE3BBB-1", 2.0)
    assert ag.build(2.0).ack_requested                    # one frame in two codewords
    ag.add(ax25.s_frame("OE3BBB-1", ME, "RR", 1), "OE3BBB-1", 3.0)
    assert not ag.build(3.0).ack_requested
    ag_u = Aggregator(ack_policy="urgent", rates=RateBook(force=(10, 0)))
    ag_u.add(ax25.s_frame("OE3BBB-1", ME, "RR", 1), "OE3BBB-1", 3.0)
    assert ag_u.build(3.0).ack_requested
    ag_a = Aggregator(ack_policy="all", rates=RateBook(force=(10, 0)))
    ag_a.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
    assert ag_a.build(0.0).ack_requested
    ag_n = Aggregator(ack_policy="none", rates=RateBook(force=(10, 0)))
    ag_n.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
    ag_n.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
    assert not ag_n.build(0.0).ack_requested


def test_probe_ack_gives_the_rate_controller_feedback_for_single_frames():
    ag = Aggregator()                                     # automatic mode, no estimate yet
    ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
    assert ag.build(0.0).ack_requested                    # no estimate: probe
    ag.rates.update("OE3BBB-1", True, [True], 20.0)
    n = 0
    for _ in range(20):
        ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
        asked = ag.build(0.0).ack_requested
        if asked:
            ag.rates.update("OE3BBB-1", True, [True], 20.0)
        n += asked
    assert 1 <= n <= 3                                    # one probe in every 8 bursts


def test_no_aggregation_mode_sends_one_frame_per_burst():
    ag = Aggregator(aggregate=False)
    for i in range(3):
        ag.add(iframe("OE3BBB-1", ns=i), "OE3BBB-1", 0.0)
    assert [len(ag.build(0.0).frames) for _ in range(3)] == [1, 1, 1]


def test_build_ignores_frames_newer_than_until():
    ag = fast()
    ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
    ag.add(iframe("OE3BBB-1", ns=1), "OE3BBB-1", 0.5)
    assert len(ag.build(0.1, until=0.1).frames) == 1 and len(ag) == 1


def test_sequence_numbers_count_up():
    ag = fast()
    seqs = []
    for i in range(3):
        ag.add(iframe("OE3BBB-1"), "OE3BBB-1", 0.0)
        seqs.append(ag.build(0.0).seq)
    assert seqs == [0, 1, 2]
