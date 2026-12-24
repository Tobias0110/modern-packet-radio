# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""SSIDs and local callsigns (task 0051 item 2, docs/native-interface.md section 8): callsign syntax, local callsign list and receive filter, the
sender per burst, SEND source / RX_MESSAGE dest / LOCAL_CALLS on the wire, KISS and native mixed. Virtual clock, lossless link.
Task 0093 (the SSID is part of the on-air address; kind 3 removed): the tests of kind 3 and of the base-call key are rewritten to the new rule
(each marked "task 0093"); the three-station test and the pure functions of the address are in tests/test_address_0093.py."""
import socket

import pytest

from tests.test_tnc_native import FR, client, wait_for
from tests.test_tnc_native_core import VClock
from tnc import ax25, callsign as cs, kiss, pack, radiolink, server
from tnc import native_wire as W
from sounder import frame_v1 as F
from tnc.aggregator import Aggregator, base_call, hop_hash
from tnc.native import NativeServer, NativeService
from tnc.native_client import NativeClient


# ------------------------------------------------------------------ syntax
@pytest.mark.parametrize("text,expect", [
    ("OE3TEC", ("OE3TEC", 0)), ("OE3TEC-0", ("OE3TEC", 0)), ("OE3TEC-1", ("OE3TEC", 1)), ("OE3TEC-15", ("OE3TEC", 15)), ("OE3TEC-A", ("OE3TEC", 16)),
    ("OE3TEC-Z", ("OE3TEC", 41)), ("ABC", ("ABC", 0)), ("ABCDEFG-B", ("ABCDEFG", 17)), ("W1AW-5", ("W1AW", 5))])
def test_callsign_syntax_accepted(text, expect):
    assert cs.parse(text) == expect and cs.valid(text) and W.valid_call(text)


@pytest.mark.parametrize("text", ["", "AB", "ABCDEFGH", "oe3tec", "OE3TEC-", "OE3TEC-16", "OE3TEC-00", "OE3TEC-01", "OE3TEC-AB", "OE3TEC-a", "OE3TEC-100",
                                  "OE 3TEC", "OE3TEC\n", "OE3-TEC", "-1", "OE3TEC--1"])
def test_callsign_syntax_refused(text):
    assert not cs.valid(text) and not W.valid_call(text)
    with pytest.raises(ValueError):
        cs.parse(text)


def test_ssid_codes_numeric_one_and_letter_a_differ():
    assert cs.ssid_code("1") == 1 and cs.ssid_code("A") == 16 and cs.ssid_code("1") != cs.ssid_code("A")
    assert [cs.ssid_text(c) for c in (0, 1, 15, 16, 41)] == ["", "1", "15", "A", "Z"]
    assert cs.format_call("OE3XYZ", 16) == "OE3XYZ-A" and cs.format_call("OE3XYZ", 1) == "OE3XYZ-1" and cs.normalize("OE3XYZ-0") == "OE3XYZ"
    with pytest.raises(ValueError):
        cs.ssid_text(42)
    assert base_call("oe3xyz-b") == "OE3XYZ" and base_call("OE3XYZ-12") == "OE3XYZ" and base_call("OE3XYZ") == "OE3XYZ" and base_call("") == ""


def test_kind_3_is_reserved_and_the_pack_layer_still_delivers_it():
    """Task 0093 (replaces `kind3_item_codec` and `pack_round_trip_of_kind_3`): the kind-3 SSID item is gone, kind 3 is reserved for good; the pack
    layer delivers any kind (the TNC drops the reserved ones)."""
    assert not hasattr(cs, "encode_item") and not hasattr(cs, "decode_item") and not hasattr(pack, "KIND_NATIVE_SSID")
    assert pack.KIND_RETIRED_SSID == 3 and pack.NATIVE_KINDS == (pack.KIND_NATIVE,) and 3 not in pack.RELIABLE_KINDS
    items = [(3, bytes([1, 15]) + b"abc"), (1, b"plain"), (0, b"ax25")]
    assert pack.unpack(pack.pack(items)) == items and pack.header(3, 5) == bytes([0x60, 5])


# ------------------------------------------------------------------ aggregator
def test_native_items_are_kind_1_with_or_without_ssid_and_keyed_by_the_full_call():
    """Task 0093 (rewritten from `kind_is_3_only_when_an_ssid_is_used_and_costs_two_bytes`): no SSID bytes in the item; the queue key and the
    destination hash are the full call; OE3BBB-1 is another station than OE3BBB (no aggregation across SSIDs)."""
    agg = Aggregator()
    t1 = agg.add_native(b"x" * 100, "OE3BBB", 0.0, source="OE3AAA")
    t2 = agg.add_native(b"x" * 100, "OE3BBB-1", 0.1, source="OE3AAA")
    t3 = agg.add_native(b"x" * 100, "OE3BBB", 0.2, source="OE3AAA-B")
    t4 = agg.add_native(b"x" * 100, "OE3BBB-0", 0.3, source="OE3AAA-0")
    assert [t.kind for t in (t1, t2, t3, t4)] == [1] * 4 and [t.n for t in (t1, t2, t3, t4)] == [100] * 4
    assert (t1.key, t2.key, t3.key, t4.key) == ("OE3BBB", "OE3BBB-1", "OE3BBB", "OE3BBB") and (t3.src, t4.src) == ("OE3AAA-B", "OE3AAA")
    bursts = [agg.build(1.0) for _ in range(3)]
    assert [(b.key, b.src, len(b.frames)) for b in bursts] == [("OE3BBB", "OE3AAA", 1), ("OE3BBB-1", "OE3AAA", 1), ("OE3BBB", "OE3AAA-B", 1)]
    assert bursts[0].dest_hash == F.callsign_hash("OE3BBB") != bursts[1].dest_hash == F.callsign_hash("OE3BBB-1")
    assert [len(b.frames) for b in [agg.build(1.0)]] == [1] and agg.build(1.0) is None       # t4 (OE3AAA after OE3AAA-B): its own burst, order kept
    agg.add_native(b"x" * 7902, "OE3BBB-1", 0.0)                                                # no SSID bytes: 7902 fits with an SSID too
    with pytest.raises(ValueError):
        agg.add_native(b"x" * 7903, "OE3BBB-1", 0.0)


def test_one_burst_never_mixes_sending_calls():
    """Task 0093 (rewritten from `one_burst_never_mixes_sender_bases`): one burst has one (sending local call, destination call) pair, so
    OE3AAA and OE3AAA-1 no longer share a burst."""
    agg = Aggregator()
    agg.add_native(b"a" * 50, "OE3BBB", 0.0, source="OE3AAA")
    agg.add_native(b"b" * 50, "OE3BBB", 0.1, source="OE3AAA-1")                                # same base, other SSID: its own burst
    agg.add_native(b"c" * 50, "OE3BBB", 0.2, source="OE3CLB")                                  # other base: next burst
    agg.add_native(b"d" * 50, "OE3BBB", 0.3, source="OE3AAA")
    agg.add_native(b"e" * 50, "OE3BBB", 0.4, source="OE3AAA")                                  # same pair as d: shares its burst
    bs = [agg.build(1.0) for _ in range(4)]
    assert [len(b.frames) for b in bs] == [1, 1, 1, 2] and [b.src for b in bs] == ["OE3AAA", "OE3AAA-1", "OE3CLB", "OE3AAA"]     # order kept
    assert {b.key for b in bs} == {"OE3BBB"} and agg.build(1.0) is None


# ------------------------------------------------------------------ link
@pytest.fixture
def pair():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    return vc, a, b


def deliver(vc, a, b, t=1000.0):
    vc.t = t
    a.poll()
    return b.poll()


def test_ssid_round_trips_numeric_letter_none(pair):
    vc, a, b = pair
    assert b.set_local_calls(["OE3BBB", "OE3BBB-1", "OE3BBB-B", "OE3BBB-15"])
    assert a.set_local_calls(["OE3AAA", "OE3AAA-7", "OE3AAA-C"])
    for i, dst in enumerate(["OE3BBB", "OE3BBB-1", "OE3BBB-B", "OE3BBB-15"]):
        a.send_native(dst, bytes([i]) * 10, no_aggregate=True)
    a.send_native("OE3BBB", b"from letter", source="OE3AAA-C")
    a.send_native("OE3BBB-1", b"both", source="OE3AAA-7")
    got = [(d, m["source"], m["dest"], m["kind"]) for d, m in deliver(vc, a, b)]
    # task 0093: `dest` is the local call whose hash matched (also without an SSID: before, '' = "the station as a whole")
    assert got == [(b"\x00" * 10, "OE3AAA", "OE3BBB", 1), (b"\x01" * 10, "OE3AAA", "OE3BBB-1", 1), (b"\x02" * 10, "OE3AAA", "OE3BBB-B", 1),
                   (b"\x03" * 10, "OE3AAA", "OE3BBB-15", 1), (b"from letter", "OE3AAA-C", "OE3BBB", 1), (b"both", "OE3AAA-7", "OE3BBB-1", 1)]
    assert b.rx_counts["rx_invalid_ssid"] == 0 and b.rx_counts["rx_foreign"] == 0


def test_letter_and_number_ssid_are_different_destinations(pair):
    """Task 0093: the other SSIDs are other stations (filtered with the filter on; before: dropped as `rx_ssid_mismatch`)."""
    vc, a, b = pair
    assert b.set_local_calls(["OE3BBB-1"]) and b.set_rx_filter(True)
    a.send_native("OE3BBB-A", b"letter A", no_aggregate=True)                                 # code 16, we are code 1: not ours
    a.send_native("OE3BBB-1", b"number 1", no_aggregate=True)
    a.send_native("OE3BBB-2", b"number 2", no_aggregate=True)
    got = deliver(vc, a, b)
    assert [d for d, _ in got] == [b"number 1"] and got[0][1]["dest"] == "OE3BBB-1" and b.rx_counts["rx_filtered"] == 2
    assert b.set_local_calls(["OE3BBB-A"])
    a.send_native("OE3BBB-1", b"number 1 again", no_aggregate=True)
    a.send_native("OE3BBB-A", b"letter A again", no_aggregate=True)
    assert [d for d, _ in deliver(vc, a, b, 2000.0)] == [b"letter A again"] and b.rx_counts["rx_filtered"] == 3


def test_a_burst_is_for_one_full_call(pair):
    """Task 0093 (rewritten from `kind_1_items_are_always_delivered_but_kind_3_to_a_foreign_ssid_is_dropped_and_counted`): there is no "station as a
    whole" any more; a burst to the base call is for the station OE3BBB, not for OE3BBB-3."""
    vc, a, b = pair
    b.set_local_calls(["OE3BBB-3"])
    a.send_native("OE3BBB", b"to the base call")                                              # another station than OE3BBB-3: foreign at b
    a.send_native("OE3BBB-4", b"foreign ssid")
    assert a.set_local_calls(["OE3AAA", "OE3AAA-2"])
    a.send_native("OE3BBB-3", b"ours", source="OE3AAA-2")
    got = deliver(vc, a, b)
    assert [(d, m.get("foreign", False), m["dest"]) for d, m in got] == [(b"to the base call", True, ""), (b"foreign ssid", True, ""), (b"ours", False, "OE3BBB-3")]
    assert got[2][1]["source"] == "OE3AAA-2" and b.rx_counts["rx_foreign"] == 2


def test_invalid_ssid_code_is_dropped_and_counted(pair):
    """Task 0093 (rewritten: the code is header byte 19, not a kind-3 byte): a sender code above 41 is an invalid header: never packed by a sender,
    not delivered and counted by the receiver, never acknowledged (rx_v1.ack_for_burst gives None)."""
    import heapq
    from analysis import rx_v1
    vc, a, b = pair
    with pytest.raises(ValueError):
        F.Header(source="OE3AAA", src_ssid=42).pack()
    bad = F.Header(source="OE3AAA", src_ssid=42, dest="OE3BBB")
    assert not bad.address_ok and rx_v1.ack_for_burst({"header": bad}, "OE3BBB") is None
    meta = {"sinr_db": 20.0, "mode": 10, "rate": 0, "seq": 1, "dest_hash": F.address_hash("OE3BBB"), "source": "OE3AAA", "src_ssid": 42, "t": 0.0,
            "kind": pack.KIND_NATIVE}
    heapq.heappush(b.inbox, (0.0, next(b.counter), b"bad", meta))
    a.send_native("OE3BBB", b"good", no_aggregate=True, reliable=False)
    got = deliver(vc, a, b)
    assert [d for d, _ in got] == [b"good"] and b.rx_counts["rx_invalid_ssid"] == 1


def test_aux_call_with_another_base_transmits_under_that_base_and_filter_uses_any_local_hash(pair):
    vc, a, b = pair
    assert b.set_local_calls(["OE3BBB", "OE3CLB-2"])
    assert b.callsign == "OE3BBB" and b.local_calls == ["OE3BBB", "OE3CLB-2"]
    b.set_rx_filter(True)                                                                         # task 0052: the default is off (monitor); this test is about the filter
    a.send_native("OE3CLB-2", b"to the club call")                                            # hash of the aux full call: accepted (task 0093: not its base)
    a.send_native("OE3XXX", b"to somebody else")                                              # hash of no local call: filtered
    got = deliver(vc, a, b)
    assert [d for d, _ in got] == [b"to the club call"] and b.rx_counts["rx_filtered"] == 1
    b.send_native("OE3AAA", b"as the club", source="OE3CLB-2")
    b.send_native("OE3AAA", b"as the primary")
    b.send_native("OE3AAA", b"club again", source="OE3CLB-2")
    vc.t = 2000.0
    b.poll()
    assert [m[3]["source"] for m in a.inbox] == ["OE3CLB-2", "OE3BBB", "OE3CLB-2"]              # the sending call (task 0093: base + byte 19)
    assert [(cs.split(m[3]["source"])[0], m[3]["src_ssid"]) for m in a.inbox] == [("OE3CLB", 2), ("OE3BBB", 0), ("OE3CLB", 2)]   # field and byte 19
    got = a.poll()
    assert [(d, m["source"]) for d, m in got] == [(b"as the club", "OE3CLB-2"), (b"as the primary", "OE3BBB"), (b"club again", "OE3CLB-2")]
    assert b.stats["data_bursts"] == 3                                                          # three bursts: the senders' bases alternate
    with pytest.raises(ValueError):
        b.send_native("OE3AAA", b"x", source="OE3ZZZ")                                           # not a local call


def test_set_local_calls_rules(pair):
    _, a, _ = pair
    assert not a.set_local_calls([]) and not a.set_local_calls(["AB"]) and not a.set_local_calls(["OE3AAA", "OE3AAA"])
    assert not a.set_local_calls([f"OE3A{c}{d}" for c in "ABCD" for d in "ABC"])                 # 12 > 11
    assert a.set_local_calls(["OE3AAA-0", "OE3AAA-1"]) and a.local_calls == ["OE3AAA", "OE3AAA-1"]
    assert a.set_local_calls(["OE3AAA"] + [f"OE3X{c}{d}" for c in "ABCD" for d in "ABC"][:10]) and len(a.local_calls) == 11
    assert a.set_local_calls(["OE3NEW-A"]) and a.callsign == "OE3NEW" and a.local_calls == ["OE3NEW-A"]


def test_peer_info_is_per_full_call(pair):
    """Task 0093 (rewritten from `peer_info_is_per_base_callsign`): the rate book is per full call."""
    vc, a, b = pair
    assert b.set_local_calls(["OE3BBB", "OE3BBB-1"])
    a.send_native("OE3BBB-1", b"x" * 100)
    deliver(vc, a, b)
    assert a.peer_info("OE3BBB-1") is not None and a.peer_info("OE3BBB-A") is None and a.peer_info("OE3BBB-7") is None and a.peer_info("OE3BBB") is None


# ------------------------------------------------------------------ KISS and native mixed
def test_kiss_and_native_ssids_mixed_in_one_burst(pair):
    vc, a, b = pair
    b.set_local_calls(["OE3BBB-5"])                                                            # task 0093: the KISS next hop is the full AX.25 address
    assert a.set_local_calls(["OE3AAA-B"])
    a.send(FR, "OE3BBB-5")                                                                     # the next hop text the KISS server gives for an AX.25 frame to OE3BBB-5
    a.send_native("OE3BBB-5", b"native with ssid")
    a.send(FR, "OE3BBB-5")
    a.send(FR, "OE3BBB-1")                                                                     # another station: its own queue
    assert len(a.agg) == 4 and list(a.agg.queue) == ["OE3BBB-5", "OE3BBB-1"]
    got = deliver(vc, a, b)
    assert [(m["kind"], d) for d, m in got[:3]] == [(0, FR), (1, b"native with ssid"), (0, FR)] and got[1][1]["source"] == "OE3AAA-B"
    assert got[3][1].get("foreign") and a.stats["data_bursts"] == 2


def test_kiss_and_native_clients_with_ssids_on_one_link():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    b.set_local_calls(["OE3BBB", "OE3BBB-B"])
    ka = server.TncServer(a, port=0, poll_s=0.002, native=NativeService(a, port=0, poll_s=0.002)).start()
    kb = server.TncServer(b, port=0, poll_s=0.002, native=NativeService(b, port=0, poll_s=0.002)).start()
    try:
        with socket.create_connection(("127.0.0.1", ka.port), timeout=3) as sk_a, socket.create_connection(("127.0.0.1", kb.port), timeout=3) as sk_b, \
                NativeClient.connect("127.0.0.1", ka.native.port, "a", timeout=3) as na, NativeClient.connect("127.0.0.1", kb.native.port, "b", timeout=3) as nb:
            sk_a.sendall(kiss.encode(FR, 0, kiss.CMD_DATA))
            mid = na.send_nowait("OE3BBB-B", b"native part")
            assert wait_for(lambda: len(a.agg) == 2)
            vc.t = 10.0
            assert na.wait_result(mid, 3).name == "delivered"
            m = nb.recv(3)
            dec, frames = kiss.Decoder(), []
            sk_b.settimeout(3)
            while not frames:
                frames += dec.feed(sk_b.recv(4096))
            assert (m.data, m.source, m.dest) == (b"native part", "OE3AAA", "OE3BBB-B") and [f.data for f in frames] == [FR]
    finally:
        ka.stop()
        kb.stop()


# ------------------------------------------------------------------ wire and server
def test_wire_layouts_of_the_ssid_changes():
    s = W.unpack_send(W.pack_send(1, "OE3XYZ-B", b"hi", source="OE3TEC-1")[4:])
    assert (s.dest, s.source, s.data) == ("OE3XYZ-B", "OE3TEC-1", b"hi")
    assert W.pack_send(1, "OE3XYZ", b"hi", source="").hex().startswith("0200000e")                  # no source: flag bit 2 clear, no field
    assert W.pack_send(1, "OE3XYZ", b"hi", reliable=True, source="OE3TEC").hex() == \
        "02" + "000015" + "00000001" + "05" + "06" + "4f453358595a" + "06" + "4f4533544543" + "6869"
    m = W.unpack_rx_message(W.pack_rx_message("OE3AAA-B", b"d", 10.0, 1, 0, 5, 1.0, dest="OE3BBB-1")[4:])
    assert (m.source, m.dest, m.data) == ("OE3AAA-B", "OE3BBB-1", b"d")
    assert W.unpack_rx_message(W.pack_rx_message("OE3AAA", b"d", 10.0, 1, 0, 5, 1.0)[4:]).dest == ""
    h = W.Hello(1, ("OE3TEC", "OE3TEC-1", "OE3CLB"))
    assert W.unpack_hello_reply(W.pack_hello_reply(h)[4:]) == h
    assert W.pack_calls(["OE3TEC", "OE3TEC-1"]).hex() == "06" + "4f4533544543" + "08" + "4f4533544543" + "2d31"
    assert W.unpack_calls(W.pack_calls(["OE3TEC", "OE3TEC-1"])) == ("OE3TEC", "OE3TEC-1")
    assert h.callsign == "OE3TEC" and W.Hello(1, ("OE3TEC-B",)).callsign == "OE3TEC"                   # N3: the base of the first entry; N11: the list runs to the end
    assert W.unpack_calls(b"") == () and W.pack_calls([]) == b""


def test_native_send_source_local_calls_and_rx_dest_over_the_socket():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    sa, sb = NativeServer(a, port=0, poll_s=0.002).start(), NativeServer(b, port=0, poll_s=0.002).start()
    try:
        with client(sa, name="alice") as ca, client(sb, name="bob") as cb:
            assert ca.info.local_calls == ("OE3AAA",) and ca.get_local_calls() == ("OE3AAA",)
            assert ca.set_local_calls(["OE3AAA-1", "OE3AAA-B", "OE3CLB"]) and ca.get_local_calls() == ("OE3AAA-1", "OE3AAA-B", "OE3CLB") and a.callsign == "OE3AAA"
            assert not ca.set_local_calls(["bad"]) and not ca.set_local_calls([]) and not ca.set_local_calls(["OE3AAA"] * 2)
            assert not ca.set_local_calls([f"OE3A{c}{d}" for c in "ABCD" for d in "ABC"]) and ca.get_local_calls() == ("OE3AAA-1", "OE3AAA-B", "OE3CLB")
            assert cb.set_local_calls(["OE3BBB", "OE3BBB-C"])
            ids = {"plain": ca.send_nowait("OE3BBB", b"plain"),                                        # source = primary OE3AAA-1 (byte 19 = 1)
                   "ssid": ca.send_nowait("OE3BBB-C", b"to C", source="OE3AAA-B"),
                   "club": ca.send_nowait("OE3BBB", b"as club", source="OE3CLB"),
                   "foreign": ca.send_nowait("OE3BBB", b"x", source="OE3ZZZ"),                         # not a local call
                   "bad": ca.send_nowait("OE3BBB", b"x", source="bad"),
                   "short": ca.send_nowait("OB", b"x")}                                               # 2 characters: bad destination
            assert ca.wait_result(ids["foreign"], 3).reason == W.R_BAD_SOURCE and ca.wait_result(ids["bad"], 3).reason == W.R_BAD_SOURCE
            assert ca.wait_result(ids["short"], 3).reason == W.R_BAD_DEST
            assert wait_for(lambda: a.queued_bytes() == 5 + 4 + 7)                                     # task 0093: no SSID bytes in the items
            vc.t = 10.0
            assert [ca.wait_result(ids[k], 3).name for k in ("plain", "ssid", "club")] == ["delivered"] * 3
            msgs = [cb.recv(3) for _ in range(3)]
            # task 0093: dest = the local call whose hash matched (before: '' for a destination without SSID)
            assert [(m.data, m.source, m.dest) for m in msgs] == [(b"plain", "OE3AAA-1", "OE3BBB"), (b"to C", "OE3AAA-B", "OE3BBB-C"), (b"as club", "OE3CLB", "OE3BBB")]
            assert wait_for(lambda: sa.stats["rx_invalid_ssid"] == 0) and sb.stats["rx_foreign"] == 0
            cb.set_local_calls(["OE3BBB-D"])                                                           # now the message to ...-C is for a station that is not on the air
            mid = ca.send_nowait("OE3BBB-C", b"to C again", source="OE3AAA-B")
            assert wait_for(lambda: a.queued_bytes() == 10)
            vc.t = 20.0
            assert ca.wait_result(mid, 3).name == "failed"                                             # task 0093: nobody has OE3BBB-C, nobody acknowledges
            m = cb.recv(3)                                                                             # monitor (filter off): b sees it as another station's
            assert (m.data, m.foreign, m.dest) == (b"to C again", True, "")
            assert wait_for(lambda: sb.stats["rx_foreign"] >= 1)                                       # the service stats mirror the link's counter
    finally:
        sa.stop()
        sb.stop()


def test_max_frame_is_the_same_with_an_ssid():
    """Task 0093 (rewritten from `max_frame_counts_the_two_ssid_bytes`): an SSID costs no item bytes, max_frame holds for every destination."""
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    srv = NativeServer(a, port=0, poll_s=0.002).start()
    try:
        with client(srv) as c:
            n = c.max_message_length()
            assert n == 7902
            over = c.send_nowait("OE3BBB-1", b"x" * (n + 1))
            assert c.wait_result(over, 3).reason == W.R_TOO_LONG
            c.send_nowait("OE3BBB-1", b"x" * n)
            assert wait_for(lambda: a.queued_bytes() == n)
    finally:
        srv.stop()


def test_ack_for_burst_refuses_air_data_it_cannot_answer_without_raising():
    """Task 0094 F.1: the C++ `decide_ack` rule 2 causes (ssid_invalid, source_not_ascii, payload_over_capacity) are refusals in Python too:
    None, counted by cause in rx_v1.ACK_REFUSED, never an exception (before: UnicodeEncodeError / ValueError)."""
    from analysis import rx_v1
    rx_v1.ACK_REFUSED.clear()
    good = F.Header(source="OE3AAA", dest="OE3BBB", mode=10, length=F.payload_length(100), seq=5)
    rec = {"header": good, "cw_ok": [True], "sinr_pay_db": 20.0, "sinr_pay_pilot_db": float("nan"), "sinr_hdr_db": 20.0}
    assert rx_v1.ack_for_burst(rec, "OE3BBB").seq == 5 and not rx_v1.ACK_REFUSED
    non_ascii = F.Header.unpack(F.Header(source="OE3AAA", dest="OE3BBB", mode=10, length=F.payload_length(100)).pack()[:1] + b"OE3\xc3\xa4A  " + good.pack()[9:20] + b"\x00\x00")
    assert "�" in non_ascii.source
    big = F.Header(source="OE3AAA", dest="OE3BBB", mode=10, length=16 * 496 + 17 * F.CRC_BYTES + 10)
    assert len(F.codeword_sizes(big.length)) == 17 and big.has_payload
    for h, cause in ((non_ascii, "source_not_ascii"), (big, "payload_over_capacity"), (F.Header(source="OE3AAA", src_ssid=42), "ssid_invalid")):
        assert rx_v1.ack_refusal({"header": h}) == cause
        assert rx_v1.ack_for_burst({"header": h, "cw_ok": [True] * 17}, "OE3BBB") is None
    assert rx_v1.ack_for_burst({"header": None}, "OE3BBB") is None
    assert dict(rx_v1.ACK_REFUSED) == {"source_not_ascii": 1, "payload_over_capacity": 1, "ssid_invalid": 1, "no_header": 1}
