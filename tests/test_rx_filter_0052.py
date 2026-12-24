# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Receive filter (task 0052 item 2): off = monitor (default), on = only bursts for a local call / alias / broadcast. Foreign native items carry the
foreign flag and the destination hash, KISS gets foreign AX.25 with the filter off, the ARDOP profile ignores foreign session items, SETHARDWARE
0x11/0x12 and native SET key 8 round trip. Virtual clock, lossless link."""
import socket

import pytest

from sounder import frame_v1 as F
from tests.test_ardop_0049 import Duo
from tests.test_tnc_native import wait_for
from tests.test_tnc_native_core import VClock
from tnc import ax25, kiss, pack, radiolink, server, session_wire as SW
from tnc import native_wire as W
from tnc.native import NativeService
from tnc.native_client import NativeClient


FOREIGN = ax25.i_frame("OE3XXX", "OE3AAA", 1, 2, b"ax25 for somebody else")                    # next hop OE3XXX: not a local call of the receiver


@pytest.fixture
def pair():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    return vc, a, b


def deliver(vc, a, b, t=1000.0):
    vc.t = t
    a.poll()
    return b.poll()


def test_default_is_monitor_and_the_filter_on_drops_foreign_bursts(pair):
    vc, a, b = pair
    assert b.rx_filter is False                                                                   # default off (monitor)
    a.send_native("OE3XXX", b"for somebody else")
    got = deliver(vc, a, b)
    assert [d for d, _ in got] == [b"for somebody else"] and got[0][1]["foreign"] is True and got[0][1]["dest"] == ""
    assert got[0][1]["dest_hash"] == F.callsign_hash("OE3XXX") and b.rx_counts["rx_foreign"] == 1 and b.rx_counts["rx_filtered"] == 0
    assert b.set_rx_filter(True) and b.rx_filter
    a.send_native("OE3XXX", b"again")
    a.send_native("OE3BBB", b"for us")
    got = deliver(vc, a, b, 2000.0)
    assert [d for d, _ in got] == [b"for us"] and not got[0][1].get("foreign") and b.rx_counts["rx_filtered"] == 1


def test_broadcast_and_own_bursts_are_never_foreign(pair):
    vc, a, b = pair
    a.send_native("", b"broadcast", reliable=False)
    a.send_native("OE3BBB", b"mine")
    got = deliver(vc, a, b)
    assert [d for d, _ in got] == [b"broadcast", b"mine"] and not any(m.get("foreign") for _, m in got)


def test_foreign_burst_with_ssids_is_flagged_and_another_ssid_of_our_base_is_foreign(pair):
    """Task 0093 (rewritten from `foreign_kind3_item_skips_the_ssid_rules`: kind 3 and `rx_ssid_mismatch` are gone): the SSID is part of the address,
    so a burst for OE3BBB-4 is not ours when b is OE3BBB; with the filter off both arrive as foreign items with the sender's full call."""
    vc, a, b = pair
    assert a.set_local_calls(["OE3AAA-7"])
    a.send_native("OE3XXX-4", b"ssid to a stranger", no_aggregate=True)
    a.send_native("OE3BBB-4", b"another ssid of our base", no_aggregate=True)
    got = deliver(vc, a, b)
    assert [d for d, _ in got] == [b"ssid to a stranger", b"another ssid of our base"]
    for (_, m), call in zip(got, ("OE3XXX-4", "OE3BBB-4")):
        assert (m["foreign"], m["kind"], m["source"], m["dest"], m["dest_hash"]) == (True, pack.KIND_NATIVE, "OE3AAA-7", "", F.callsign_hash(call))
    assert b.rx_counts["rx_foreign"] == 2 and "rx_ssid_mismatch" not in b.rx_counts


def test_aliases_are_ordinary_aux_calls_accepted_with_the_filter_on(pair):
    vc, a, b = pair
    assert b.set_local_calls(["OE3BBB", "WIDE1-1", "RELAY"]) and b.callsign == "OE3BBB"           # an alias is never the primary, so never the frame v1 source
    b.set_rx_filter(True)
    a.send_native("WIDE1", b"to the base of the alias", no_aggregate=True)                        # task 0093: WIDE1 is not WIDE1-1, not ours
    a.send_native("WIDE1-1", b"alias with SSID", no_aggregate=True)                               # the hash of the full text "WIDE1-1"
    a.send_native("RELAY", b"relay", no_aggregate=True)
    a.send_native("WIDE2", b"not ours", no_aggregate=True)
    got = deliver(vc, a, b)
    assert [d for d, _ in got] == [b"alias with SSID", b"relay"] and b.rx_counts["rx_filtered"] == 2
    assert got[0][1]["dest"] == "WIDE1-1" and got[1][1]["dest"] == "RELAY" and not any(m.get("foreign") for _, m in got)
    assert not b.set_local_calls(["WIDE1", "WIDE1"])                                              # duplicates are refused as for every call


def test_kiss_client_gets_foreign_ax25_with_the_filter_off_and_not_with_it_on():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    ka = server.TncServer(a, port=0, poll_s=0.002).start()
    kb = server.TncServer(b, port=0, poll_s=0.002).start()
    try:
        with socket.create_connection(("127.0.0.1", ka.port), timeout=3) as sk_a, socket.create_connection(("127.0.0.1", kb.port), timeout=3) as sk_b:
            sk_a.sendall(kiss.encode(FOREIGN, 0, kiss.CMD_DATA))
            assert wait_for(lambda: len(a.agg) == 1)
            vc.t = 10.0
            dec, frames = kiss.Decoder(), []
            sk_b.settimeout(3)
            while not frames:
                frames += dec.feed(sk_b.recv(4096))
            assert [f.data for f in frames] == [FOREIGN] and b.rx_counts["rx_foreign"] == 1
            sk_b.sendall(kiss.encode(bytes([server.SET_RX_FILTER, 1]), 0, kiss.CMD_SETHARDWARE))   # filter on: the next foreign frame is dropped
            assert wait_for(lambda: b.rx_filter)
            sk_a.sendall(kiss.encode(FOREIGN, 0, kiss.CMD_DATA))
            assert wait_for(lambda: len(a.agg) == 1)
            vc.t = 20.0
            assert wait_for(lambda: b.rx_counts["rx_filtered"] == 1)
    finally:
        ka.stop()
        kb.stop()


def test_native_client_gets_foreign_flag_and_dest_hash():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    ka = server.TncServer(a, port=0, poll_s=0.002, native=NativeService(a, port=0, poll_s=0.002)).start()
    kb = server.TncServer(b, port=0, poll_s=0.002, native=NativeService(b, port=0, poll_s=0.002)).start()
    try:
        with NativeClient.connect("127.0.0.1", ka.native.port, "a", timeout=3) as na, NativeClient.connect("127.0.0.1", kb.native.port, "b", timeout=3) as nb:
            na.send_nowait("OE3XXX", b"overheard")
            assert wait_for(lambda: len(a.agg) == 1)
            vc.t = 10.0
            m = nb.recv(3)
            assert (m.data, m.foreign, m.dest_hash, m.dest, m.broadcast) == (b"overheard", True, F.callsign_hash("OE3XXX"), "", False)
            na.send_nowait("OE3BBB", b"mine")
            assert wait_for(lambda: len(a.agg) == 1)
            vc.t = 20.0
            m = nb.recv(3)
            assert (m.data, m.foreign, m.dest_hash) == (b"mine", False, F.callsign_hash("OE3BBB"))
            assert kb.native.stats["rx_foreign"] == 1
    finally:
        ka.stop()
        kb.stop()


def test_set_and_get_round_trip_by_sethardware_and_native_set():
    vc = VClock()
    a, _ = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    srv = server.TncServer(a, port=0, poll_s=0.002, native=NativeService(a, port=0, poll_s=0.002)).start()
    try:
        ok = lambda sub, *v: bytes([sub | 0x80, server.OK, *v])      # noqa: E731
        assert srv._hardware(bytes([server.GET_RX_FILTER])) == ok(server.GET_RX_FILTER, 0)
        assert srv._hardware(bytes([server.SET_RX_FILTER, 1])) == ok(server.SET_RX_FILTER) and a.rx_filter
        assert srv._hardware(bytes([server.GET_RX_FILTER])) == ok(server.GET_RX_FILTER, 1)
        assert srv._hardware(bytes([server.SET_RX_FILTER, 2]))[1] == server.BAD_ARGS and srv._hardware(bytes([server.SET_RX_FILTER]))[1] == server.BAD_ARGS
        assert srv._hardware(bytes([server.SET_RX_FILTER, 0])) == ok(server.SET_RX_FILTER) and not a.rx_filter
        with NativeClient.connect("127.0.0.1", srv.native.port, "a", timeout=3):
            assert srv.native._setting(W.K_RX_FILTER) == (W.S_OK, b"\x00")
            assert srv.native._setting(W.K_RX_FILTER, b"\x01") == (W.S_OK, b"\x01") and a.rx_filter
            assert srv.native._setting(W.K_RX_FILTER, b"\x05") == (W.S_BAD_ARGS, b"\x01")
            assert srv.native._setting(W.K_RX_FILTER, b"")[0] == W.S_BAD_ARGS and a.rx_filter
            assert srv.native._setting(W.K_RX_FILTER, b"\x00") == (W.S_OK, b"\x00") and not a.rx_filter
    finally:
        srv.stop()


def test_command_line_flag_exists_and_defaults_to_off():
    import inspect
    src = inspect.getsource(server.main)
    assert '"--rx-filter"' in src and 'default="off"' in src


def test_ardop_ignores_foreign_session_items_with_the_filter_off():
    d = Duo()
    try:
        ma, mb = d.client(0), d.client(1)
        assert mb.cmd("MYCALL OE3BBB") == "MYCALL NOW OE3BBB" and ma.cmd("MYCALL OE3AAA") == "MYCALL NOW OE3AAA"
        assert d.b.rx_filter is False
        # a CONNECT_REQ and a DATA item for another station (OE3XXX): without the fix the host would see PENDING / CANCELPENDING
        d.a.send_native("OE3XXX", SW.connect_req(5), kind=pack.KIND_SESSION, reliable=False, no_aggregate=True)
        d.a.send_native("OE3XXX", SW.data(5, 0, b"payload"), kind=pack.KIND_SESSION, reliable=False, no_aggregate=True)
        assert wait_for(lambda: d.svc[1].stats["rx_foreign"] == 2, 10)
        assert mb.cmd("STATE") == "STATE DISC"
        assert not any(l.startswith(("PENDING", "CANCELPENDING", "CONNECTED")) for l in mb.lines)
        ma.cmd("ARQCALL OE3BBB 3")                                                                # a connect for us still works
        assert ma.wait_notification("CONNECTED") == "CONNECTED OE3BBB 2000"
    finally:
        d.stop()
