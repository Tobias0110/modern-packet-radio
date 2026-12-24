# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0093 A: the SSID is part of the on-air address. Pure functions (callsign.address, the destination hash, frame_v1.ack_for with an SSID and
without, the ownership test, the keys) and the three-station exchange on one emulated medium (OE3TEC-1, -2, -3). Virtual clock, lossless link."""
import struct

import pytest

from sounder import frame_v1 as F
from sounder.coding import crc16_ccitt
from tests.test_tnc_native_core import VClock
from tnc import callsign as cs
from tnc.aggregator import Aggregator, RateBook, hop_hash, hop_key
from tnc.radiolink import Channel, RadioLink, RadioMedium


# ------------------------------------------------------------------ pure functions
@pytest.mark.parametrize("text,canon", [("OE3TEC", "OE3TEC"), ("oe3tec", "OE3TEC"), ("OE3TEC-0", "OE3TEC"), (" oe3tec-b ", "OE3TEC-B"),
                                        ("OE3TEC-15", "OE3TEC-15"), ("OE3TEC-A", "OE3TEC-A"), ("WIDE1-1", "WIDE1-1"), ("K1-00", "K1"),
                                        ("K1-05", "K1-5"), ("APRS", "APRS"), ("", "")])
def test_address_is_the_canonical_full_call(text, canon):
    assert cs.address(text) == canon


def test_split_gives_the_source_field_and_byte_19():
    assert cs.split("OE3TEC-1") == ("OE3TEC", 1) and cs.split("oe3tec-b") == ("OE3TEC", 17) and cs.split("OE3TEC-Z") == ("OE3TEC", 41)
    assert cs.split("OE3TEC") == ("OE3TEC", 0) and cs.split("A") == ("A", 0)          # not a callsign (test station name): no SSID


def test_destination_hash_is_the_crc_of_the_full_call():
    assert F.address_hash("OE3TEC-1") == crc16_ccitt(b"OE3TEC-1") and F.address_hash("oe3tec-0") == F.callsign_hash("OE3TEC")
    hashes = {F.address_hash(c) for c in ("OE3TEC", "OE3TEC-1", "OE3TEC-2", "OE3TEC-3", "OE3TEC-A")}
    assert len(hashes) == 5 and F.BROADCAST not in hashes
    assert F.Header(dest="OE3TEC-0").dest == F.callsign_hash("OE3TEC") and F.Header(dest="oe3tec-2").dest == F.callsign_hash("OE3TEC-2")


def test_header_byte_19_is_the_sender_ssid_and_no_ssid_is_the_old_bytes():
    h = F.Header(type=F.TYPE_DATA, source="OE3TEC", dest="OE3BBB", seq=7, src_ssid=0)
    raw = h.pack()
    body = struct.pack(">B8sHH", 0x01, b"OE3TEC  ", F.callsign_hash("OE3BBB"), 7) + struct.pack(">BHHBB", 15, 0, 0, 255, 0)
    assert raw == body + struct.pack(">H", crc16_ccitt(body))                          # no SSID: byte 19 = 0, the bytes of before task 0093
    g = F.Header.unpack(F.Header(source="OE3TEC", src_ssid=17).pack())
    assert g.src_ssid == 17 and g.source == "OE3TEC" and g.source_call == "OE3TEC-B" and g.address_ok
    for code in (42, 63, 64, 255, -1):
        with pytest.raises(ValueError):
            F.Header(source="OE3TEC", src_ssid=code).pack()
    bad = F.Header.unpack(F.Header(source="OE3TEC").pack()[:19] + bytes([42]) + b"\0\0")
    assert not bad.address_ok and bad.src_ssid == 42


def test_ack_for_addresses_the_full_sender_and_comes_from_the_addressed_call():
    data = F.Header(type=F.TYPE_DATA, source="OE3TEC", src_ssid=2, dest="OE3TEC-1", seq=300)
    a = F.ack_for(data, [True, False, True], "OE3TEC-1", sinr_db=12.0)
    assert (a.type, a.source, a.src_ssid, a.dest, a.seq, a.ack) == (F.TYPE_ACK, "OE3TEC", 1, F.callsign_hash("OE3TEC-2"), 300, 0b101)
    plain = F.ack_for(F.Header(source="OE3AAA", seq=4), [True], "OE3BBB")
    assert (plain.source, plain.src_ssid, plain.dest) == ("OE3BBB", 0, F.callsign_hash("OE3AAA"))   # without SSIDs: the ACK of before task 0093
    letter = F.ack_for(F.Header(source="OE3AAA", src_ssid=16, seq=4), [], "OE3BBB-Z")
    assert letter.dest == F.callsign_hash("OE3AAA-A") and letter.src_ssid == 41


def test_ownership_of_a_destination_hash():
    m = RadioMedium(clock=VClock())
    s = RadioLink(m, "S", Channel(30.0), lossless=True, callsign="OE3TEC-1")
    assert s.set_local_calls(["OE3TEC-1", "OE3TEC-A", "WIDE1-1"]) and s.callsign == "OE3TEC"
    assert s.addressed_call(F.address_hash("OE3TEC-1")) == "OE3TEC-1" and s.addressed_call(F.address_hash("WIDE1-1")) == "WIDE1-1"
    assert s.addressed_call(F.address_hash("OE3TEC")) is None and s.addressed_call(F.address_hash("OE3TEC-2")) is None
    assert s.addressed_call(F.address_hash("WIDE1")) is None and s.addressed_call(F.BROADCAST) is None
    assert s._is_ours(F.BROADCAST) and s._is_ours(F.address_hash("OE3TEC-A")) and not s._is_ours(F.address_hash("OE3TEC-B"))
    assert m.owner(None, F.address_hash("OE3TEC-A")) is s and m.owner(s, F.address_hash("OE3TEC-A")) is None and m.owner(None, F.BROADCAST) is None


def test_keys_are_the_full_call():
    assert hop_key("OE3TEC-1") == "OE3TEC-1" and hop_key("oe3tec-0") == "OE3TEC" and hop_hash(hop_key("OE3TEC-2")) == F.address_hash("OE3TEC-2")
    agg = Aggregator(rates=RateBook())
    agg.add_native(b"x", "OE3TEC-1", 0.0)
    agg.add_native(b"y", "OE3TEC-2", 0.0)
    agg.add(b"\x01\x02", "", 0.0)
    assert set(agg.queue) == {"OE3TEC-1", "OE3TEC-2", "*broadcast"}
    for _ in range(3):
        b = agg.build(0.0)
        agg.rates.choose(b.key)
    assert set(agg.rates.olla) == {"OE3TEC-1", "OE3TEC-2"}                               # one rate controller per full call, none for broadcast


# ------------------------------------------------------------------ three stations on one medium
class Rec:
    def __init__(self):
        self.r = []

    def __call__(self, r):
        self.r.append(r)


def three():
    vc = VClock()
    m = RadioMedium(clock=vc)
    m.log = []
    st = {k: RadioLink(m, k, Channel(30.0), seed=i, lossless=True, callsign=f"OE3TEC-{k}") for i, k in enumerate("123", 1)}
    return vc, m, st


def run(vc, st, t):
    vc.t = t
    return {k: s.poll() for k, s in st.items()}


def test_three_stations_one_medium():
    vc, m, st = three()
    assert [s.local_calls for s in st.values()] == [["OE3TEC-1"], ["OE3TEC-2"], ["OE3TEC-3"]] and {s.callsign for s in st.values()} == {"OE3TEC"}
    st["3"].set_rx_filter(True)

    # (1) a burst of -2 for -1: acknowledged only by -1 and delivered only there (-3: filtered; with the filter off it would be foreign)
    r = Rec()
    st["2"].send_native("OE3TEC-1", b"for one", done=r)
    got = run(vc, st, 100.0)
    assert [r_.status for r_ in r.r] == ["delivered"]
    assert [(d, mm["source"], mm["dest"], mm.get("foreign", False)) for d, mm in got["1"]] == [(b"for one", "OE3TEC-2", "OE3TEC-1", False)]
    assert got["2"] == [] and got["3"] == [] and st["3"].rx_counts["rx_filtered"] == 1
    ex = [e for e in m.log if e["station"] == "2"]
    assert ex and all(e["peer"] == "1" and e["addressed"] == "OE3TEC-1" for e in ex)
    answered = [e for e in ex if e["acks"]]
    assert answered and all(e["header"].dest == F.address_hash("OE3TEC-1") and (e["header"].source, e["header"].src_ssid) == ("OE3TEC", 2) for e in ex)
    for e in answered:                                                                  # the ACK: to the full sender call, from the addressed call
        a = e["ack"]
        assert (a.type, a.dest, a.source, a.src_ssid) == (F.TYPE_ACK, F.address_hash("OE3TEC-2"), "OE3TEC", 1)

    # (2) the other directions: three rate books, each keyed by the full call of its partner
    st["1"].send_native("OE3TEC-2", b"one to two")
    st["3"].send_native("OE3TEC-1", b"three to one")
    got = run(vc, st, 200.0)
    assert [(d, mm.get("foreign", False)) for d, mm in got["2"]] == [(b"one to two", False), (b"three to one", True)]     # -2 monitors -3 -> -1
    assert [(d, mm["source"]) for d, mm in got["1"]] == [(b"three to one", "OE3TEC-3")] and got["3"] == []
    # every station keeps one entry per OTHER full call it sent to or heard (heard bursts are keyed by source field + byte 19); never the base
    for k, s_ in st.items():
        assert set(s_.agg.rates.olla) <= {f"OE3TEC-{j}" for j in "123" if j != k}, (k, set(s_.agg.rates.olla))
    assert "OE3TEC-2" in st["1"].agg.rates.olla and "OE3TEC-1" in st["2"].agg.rates.olla and "OE3TEC-1" in st["3"].agg.rates.olla
    assert st["1"].agg.rates.olla["OE3TEC-2"] is not st["2"].agg.rates.olla["OE3TEC-1"] is not st["3"].agg.rates.olla["OE3TEC-1"]
    assert st["1"].peer_info("OE3TEC-2") is not None and st["1"].peer_info("OE3TEC") is None

    # (3) a header-only probe (ARDOP PING) to -2: answered only by -2
    n_log = len(m.log)
    p = Rec()
    st["1"].ping("OE3TEC-2", tries=2, done=p)
    run(vc, st, 300.0)
    assert [x.status for x in p.r] == ["delivered"] and p.r[0].snr34_db is not None
    assert [(e[1], e[2]) for e in st["2"].take_pings()] == [("OE3TEC-1", F.address_hash("OE3TEC-2"))]
    assert st["3"].take_pings() == [] and st["1"].take_pings() == []
    (e,) = m.log[n_log:]
    assert e["ping"] and e["peer"] == "2" and e["acks"] == 1 and (e["ack"].dest, e["ack"].src_ssid) == (F.address_hash("OE3TEC-1"), 2)

    # (4) a broadcast: answered by nobody, delivered to both others (also with the filter on)
    n_log = len(m.log)
    b = Rec()
    st["1"].send_native("", b"to all", reliable=False, done=b)
    got = run(vc, st, 400.0)
    assert [x.status for x in b.r] == ["sent"] and [(d, mm["dest"]) for d, mm in got["2"]] == [(b"to all", "")] == [(d, mm["dest"]) for d, mm in got["3"]]
    assert [(e["peer"], e["acks"], e["header"].dest) for e in m.log[n_log:]] == [(None, 0, F.BROADCAST)]

    # (5) a burst and a probe for nobody (OE3TEC without SSID is not on the air): no ACK, the sender gives up; -2 hears it as foreign traffic
    n_log = len(m.log)
    f, q = Rec(), Rec()
    st["1"].send_native("OE3TEC", b"for nobody", done=f)
    st["1"].ping("OE3TEC-9", tries=2, done=q)
    got = run(vc, st, 600.0)
    assert [x.status for x in f.r] == ["failed"] and [(x.status, x.reason) for x in q.r] == [("failed", "unreachable")]
    assert all(e["peer"] is None and e["acks"] == 0 for e in m.log[n_log:])
    assert st["2"].take_pings() == [] and st["3"].take_pings() == []
    assert all(mm.get("foreign") for _, mm in got["2"]) and got["3"] == []


def test_two_stations_are_unchanged_by_the_peer_choice():
    """The pair API keeps its peer: radio_pair stations answer each other as before; only a burst for a call the peer does not have is no longer
    acknowledged (task 0093)."""
    from tnc import radiolink
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    a.medium.log = []
    ok, nobody = Rec(), Rec()
    a.send_native("OE3BBB", b"x", done=ok)
    a.send_native("OE3BBB-1", b"y", done=nobody)
    vc.t = 100.0
    a.poll()
    got = b.poll()
    assert [x.status for x in ok.r] == ["delivered"] and [x.status for x in nobody.r] == ["failed"]
    assert [(d, mm.get("foreign", False)) for d, mm in got] == [(b"x", False), (b"y", True)]
    assert [e["peer"] for e in a.medium.log if e["sender"] == "OE3AAA"][0] == "B"
