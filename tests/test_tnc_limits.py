# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Burst limits as user settings and large single frames (task 0044 item 2): tnc.limits, links, radio link, KISS decoder."""
import pytest

from sounder import frame_v1 as F
from tnc import airtime, ax25, kiss, limits, links, pack, radiolink

FR = ax25.i_frame("OE3GAS-1", "OE3TEC", 1, 2, b"hello")


def ax(frames):
    """AX.25 frames -> items of kind 0 (tnc.pack)."""
    return [(pack.KIND_AX25, f) for f in frames]


def frames_of(items):
    """Items -> frames; every item must be of kind 0."""
    assert all(k == pack.KIND_AX25 for k, _ in items)
    return [f for _, f in items]


def test_ranges_and_defaults():
    assert limits.BYTES_RANGE == (16, 7936) and limits.AIRTIME_RANGE_S == (0.2, 10.0)
    assert limits.BYTES_RANGE[1] == F.MAX_CODEWORDS * (F.MAX_CW_BYTES - F.CRC_BYTES)       # 16 codewords x 496 user bytes
    assert (limits.DEFAULT_MAX_BURST_BYTES, limits.DEFAULT_MAX_BURST_AIRTIME_S) == (7936, 3.0)
    assert limits.CW_USER == airtime.CW_USER and limits.OFFSET_BYTES == pack.OFFSET_BYTES
    for ok in (16, 7936, 2048):
        assert limits.check_bytes(ok) == ok
    for bad in (15, 7937, 0, -1, 2048.5, True):
        with pytest.raises(ValueError):
            limits.check_bytes(bad)
    for ok in (0.2, 10, 3):
        assert limits.check_airtime(ok) == float(ok)
    for bad in (0.19, 10.01, 0, -3, True):
        with pytest.raises(ValueError):
            limits.check_airtime(bad)


def test_pure_arithmetic_equals_pack_and_the_largest_frame_fills_16_codewords():
    for n in (1, 14, 100, 330, 491, 492, 493, 494, 1000, 2036, 4000, 7000, 7902):
        assert limits.n_user_single(n) == pack.n_user_for([n]), n
    assert limits.ABSOLUTE_MAX_FRAME == 7902 and limits.n_user_single(7902) <= 7936 < limits.n_user_single(7903)
    cws = pack.pack(ax([bytes(7902)]))
    assert len(cws) == 16 and sum(len(c) for c in cws) <= 7936 and frames_of(pack.unpack(cws)) == [bytes(7902)]
    with pytest.raises(ValueError):
        pack.pack(ax([bytes(7903)]))
    for b in (16, 100, 2048, 5000, 7936):
        m = limits.frame_limit_bytes(b)
        assert limits.n_user_single(m) <= b < limits.n_user_single(m + 1)


def test_simple_links_set_and_report_limits():
    for link in (links.LoopbackLink(), links.emulated_pair()[0]):
        assert (link.max_burst_bytes, link.max_burst_airtime_s, link.max_frame) == (7936, 3.0, 7902)
        assert link.set_burst_limits(max_burst_bytes=2048) and link.max_frame == 2036 and link.max_burst_airtime_s == 3.0
        assert link.set_burst_limits(max_burst_airtime_s=1.5) and link.max_burst_airtime_s == 1.5
        assert not link.set_burst_limits(max_burst_bytes=9000) and link.max_burst_bytes == 2048
        assert not link.set_burst_limits(max_burst_airtime_s=11) and link.max_burst_airtime_s == 1.5


def test_kiss_decoder_default_takes_the_largest_frame():
    assert kiss.MAX_LEN >= 1 + limits.ABSOLUTE_MAX_FRAME
    big = bytes([0xC0, 0xDB]) * 3951                                       # 7902 bytes, every byte escaped on the wire
    (f,) = kiss.Decoder().feed(kiss.encode(big))
    assert f.data == big
    assert kiss.Decoder().feed(kiss.encode(b"x" * 9000)) == []             # beyond the decoder bound: dropped as a whole


def test_radio_link_limits_max_frame_and_a_large_frame_end_to_end():
    clk = [0.0]
    a, b = radiolink.radio_pair(snr_db=40.0, fd_hz=0, mode=10, rate=0, clock=lambda: clk[0], lossless=True)
    assert (a.max_burst_bytes, a.max_burst_airtime_s, a.max_frame) == (7936, 3.0, 7902)
    big = ax25.i_frame("OE3GAS-1", "OE3TEC", 1, 2, bytes(range(256)) * 28)          # 7184 bytes, one frame, 15 codewords
    a.send(big, "OE3BBB")                                                           # hop = b's full call (task 0093 A)
    clk[0] = 2.0
    assert [f for f, _ in b.poll()] == [big]
    assert a.stats["data_bursts"] == 1 and a.stats["cw_sent"] == len(pack.pack(ax([big])))
    # the setting changes the frame limit and the burst size
    assert a.set_burst_limits(max_burst_bytes=1000) and a.max_frame == limits.frame_limit_bytes(1000)
    assert not a.set_burst_limits(max_burst_bytes=17000) and a.max_burst_bytes == 1000
    a.set_burst_limits(max_burst_bytes=7936, max_burst_airtime_s=0.2)
    assert a.max_frame > 1500 and a.agg.max_burst_airtime_s == 0.2         # 64-QAM 5/6 28.3k: 0.2 s carry about 1.8 kB


def test_radio_link_max_frame_by_mode_automatic_uses_the_base_mode():
    a, _ = radiolink.radio_pair(snr_db=40.0, fd_hz=0)                      # automatic: the rate controller may start at the base mode
    base = a.max_frame
    assert 2000 < base < 2500                                               # 3 s at QPSK 1/2 7.075 ksym/s
    a.set_mode(10, 0)
    assert a.max_frame == 7902
    a.set_mode(None, None)
    assert a.max_frame == base
    a.set_burst_limits(max_burst_airtime_s=10.0)
    assert a.max_frame > 7000                                               # 10 s at the base mode carry the 7.9 kB


def test_min_ack_delay_setting_range_default_and_extra_time():
    """Task 0047: minimum time from the end of a received burst to the start of the ACK."""
    assert limits.DEFAULT_MIN_ACK_DELAY_S == 0.0 and limits.ACK_DELAY_RANGE_S == (0.0, 0.5)
    assert limits.HACKRF_MIN_ACK_DELAY_S == pytest.approx(0.0595) and 0.0495 < limits.HACKRF_MIN_ACK_DELAY_S < 0.5
    for ok in (0, 0.045, 0.5):
        assert limits.check_ack_delay(ok) == float(ok)
    for bad in (-0.001, 0.501, True):
        with pytest.raises(ValueError):
            limits.check_ack_delay(bad)
    assert airtime.ack_delay_extra_s(0.0) == 0.0 and airtime.ack_delay_extra_s(airtime.TA_S / 2) == 0.0
    assert airtime.ack_delay_extra_s(0.045) == pytest.approx(0.045 - airtime.TA_S / 2)
    for link in (links.LoopbackLink(), links.emulated_pair()[0], radiolink.radio_pair(snr_db=22.0, fd_hz=0)[0]):
        assert link.min_ack_delay_s == 0.0
        assert link.set_min_ack_delay(0.045) and link.min_ack_delay_s == 0.045
        assert not link.set_min_ack_delay(0.6) and link.min_ack_delay_s == 0.045
        assert not link.set_min_ack_delay(-1) and link.min_ack_delay_s == 0.045
    with pytest.raises(ValueError):
        radiolink.radio_pair(snr_db=22.0, fd_hz=0, min_ack_delay_s=1.0)
