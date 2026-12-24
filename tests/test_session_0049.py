# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Session layer of the ARDOP profile (task 0049) without sockets: two Sessions on a radio_pair, driven step by step on a virtual clock (fully deterministic).
Handshake, ordering and duplicate suppression (also with injected items), heavy loss, link lost, idle time-out, PURGEBUFFER, SSIDs and aux calls, ping numbers."""
import os

import pytest

from tests.test_tnc_native_core import VClock
from tnc import pack, radiolink
from tnc import session_wire as W
from tnc.session import Conn, Session, SessionError, ping_numbers
from sounder import frame_v1 as F


class Pair:
    def __init__(self, calls=("OE3AAA", "OE3BBB"), **kw):
        self.vc = VClock()
        kw.setdefault("lossless", True)
        kw.setdefault("mode", 10)
        kw.setdefault("rate", 0)
        self.a, self.b = radiolink.radio_pair(snr_db=kw.pop("snr_db", 30), fd_hz=0, clock=self.vc, calls=calls, **kw)
        self.ev, self.rx, self.frames = {"a": [], "b": []}, {"a": bytearray(), "b": bytearray()}, {"a": [], "b": []}
        self.sa, self.sb = (Session(l, self._emit(k), self._deliver(k)) for l, k in ((self.a, "a"), (self.b, "b")))

    def _emit(self, k):
        return lambda line: self.ev[k].append(line)

    def _deliver(self, k):
        def f(tag, data):
            self.frames[k].append((tag, bytes(data)))
            if tag == "ARQ":
                self.rx[k].extend(data)
        return f

    def step(self, dt=0.02, n=1):
        for _ in range(n):
            self.vc.t += dt
            for l, s in ((self.a, self.sa), (self.b, self.sb)):
                for d, m in l.poll():
                    s.on_rx(d, m)
                s.tick()

    def until(self, cond, limit=3000, dt=0.02):
        for _ in range(limit):
            if cond():
                return True
            self.step(dt)
        return cond()

    def connect(self, target="OE3BBB"):
        self.sa.arqcall(target, 3)
        assert self.until(lambda: any(e.startswith("CONNECTED") for e in self.ev["a"]) and any(e.startswith("CONNECTED") for e in self.ev["b"]))


def test_handshake_notifications_and_states():
    p = Pair()
    p.connect()
    assert p.ev["a"][:1] == ["NEWSTATE ISS"] and "TARGET OE3BBB" in p.ev["a"] and "CONNECTED OE3BBB 2000" in p.ev["a"]
    assert p.ev["b"] == ["PENDING", "NEWSTATE IRS", "TARGET OE3BBB", "CONNECTED OE3AAA 2000"]
    assert (p.sa.state, p.sb.state) == ("ISS", "IRS")


def test_stream_is_ordered_and_complete_and_data_direction_sets_the_state():
    p = Pair()
    p.connect()
    data = os.urandom(40_000)
    p.sa.write(data)
    assert p.until(lambda: len(p.rx["b"]) == len(data))
    assert bytes(p.rx["b"]) == data
    back = os.urandom(5000)
    p.sb.write(back)                                 # the called station may send at any time, no turnover
    assert p.sb.state == "ISS"
    assert p.until(lambda: len(p.rx["a"]) == len(back)) and bytes(p.rx["a"]) == back and p.sa.state == "IRS"
    assert p.until(lambda: p.sa.buffer_bytes() == 0 and p.sb.buffer_bytes() == 0)


def test_small_writes_go_out_at_once_without_waiting_for_more_data():
    p = Pair()
    p.connect()
    p.sa.write(b"x")                                 # no Nagle: one byte, one item, in the link's queue now
    assert p.a.agg.queued_bytes() == 5 and p.sa.stats["data_tx"] == 1
    assert p.until(lambda: bytes(p.rx["b"]) == b"x")


def test_duplicates_are_dropped_and_out_of_order_items_are_held():
    p = Pair()
    p.connect()
    sid = p.sa.conn.sid
    meta = {"kind": pack.KIND_SESSION, "source": "OE3AAA", "dest_hash": F.callsign_hash("OE3BBB")}
    items = [W.data(sid, s, bytes([65 + s]) * 3) for s in range(5)]
    for i in (0, 0, 2, 1, 1, 4, 3, 3, 2):            # repeated, reordered
        p.sb.on_rx(items[i], meta)
    assert bytes(p.rx["b"]) == b"".join(bytes([65 + s]) * 3 for s in range(5))
    assert p.sb.stats["dup"] == 4 and p.sb.stats["reordered"] == 2
    p.sb.on_rx(items[0], dict(meta, source="OE3CCC"))   # another station's item for our session: dropped
    p.sb.on_rx(W.data(sid + 1 if sid < 255 else 1, 9, b"zz"), meta)   # another session id: dropped
    assert p.sb.stats["ignored"] == 2 and len(p.rx["b"]) == 15


def test_sequence_number_wraps_at_65536():
    p = Pair()
    p.connect()
    c = p.sb.conn
    c.rx_next = 65534
    p.sa.conn.tx_seq = 65534
    p.sa.write(b"1")
    p.sa.write(b"2")
    p.sa.write(b"3")
    assert p.until(lambda: bytes(p.rx["b"]) == b"123") and p.sb.conn.rx_next == 1


def test_stream_survives_heavy_loss_and_partial_bursts():
    p = Pair(lossless=False, snr_db=17.4)           # 64-QAM 5/6 at about 30 % codeword PER: many lost codewords, retries, partial delivery
    p.connect()
    data = os.urandom(60_000)
    p.sa.write(data)
    assert p.until(lambda: len(p.rx["b"]) >= len(data), limit=20000)
    assert bytes(p.rx["b"]) == data
    assert p.a.stats["retries"] > 0 and p.sa.stats["lost"] == 0


def test_link_lost_when_the_radio_gives_up():
    p = Pair(lossless=False, snr_db=30.0)
    p.connect()
    for l in (p.a, p.b):
        l.env.ch.snr_db = -10.0                      # the channel collapses after the connect
    p.sa.write(b"y" * 3000)
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"], limit=20000)
    assert "STATUS LINK LOST (no acknowledgement)" in p.ev["a"] and p.sa.state == "DISC" and p.sa.stats["lost"] == 1
    assert p.sa.buffer_bytes() == 0 and p.rx["b"] == b""


def test_idle_timeout_ends_the_session_on_both_sides():
    p = Pair()
    p.sa.arq_timeout = p.sb.arq_timeout = 30
    p.connect()
    t0 = p.vc.t
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"] and "DISCONNECTED" in p.ev["b"], limit=5000, dt=0.1)
    assert 30 <= p.vc.t - t0 <= 40 and p.sa.stats["timeouts"] + p.sb.stats["timeouts"] >= 1
    p.sa.arqcall("OE3BBB", 2)                          # and a new session works
    assert p.until(lambda: p.ev["a"].count("CONNECTED OE3BBB 2000") == 1)


def test_disconnect_delivers_all_data_first_then_both_sides_report():
    p = Pair()
    p.connect()
    data = os.urandom(30_000)
    p.sa.write(data)
    p.sa.disconnect()
    assert p.until(lambda: "DISCONNECTED" in p.ev["b"], limit=5000)
    assert bytes(p.rx["b"]) == data                    # DISCONNECTED never overtakes data
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"])
    with pytest.raises(SessionError):
        p.sa.write(b"late")


def test_abort_is_immediate_and_the_peer_follows():
    p = Pair()
    p.connect()
    p.sa.write(b"z" * 20_000)
    p.sa.abort()
    assert p.ev["a"][-2:] == ["NEWSTATE DISC", "DISCONNECTED"] and p.sa.buffer_bytes() == 0
    assert p.until(lambda: "DISCONNECTED" in p.ev["b"])


def test_purge_takes_back_queued_items_and_restore_continues_the_stream():
    p = Pair()
    p.connect()
    data = os.urandom(90_000)
    p.sa.write(data)
    p.vc.t += 0.0
    n0 = p.sa.buffer_bytes()
    assert n0 == len(data)
    p.sa.purge()
    kept = p.sa.buffer_bytes()                          # what was already in a burst cannot be taken back
    assert kept < len(data) and len(p.sa.purged) == len(data) - kept
    p.sa.restore()
    assert p.until(lambda: len(p.rx["b"]) == len(data), limit=8000)
    assert bytes(p.rx["b"]) == data                     # no gap in the sequence numbers, no byte lost or doubled


def test_connect_to_a_busy_station_is_rejected_and_to_a_deaf_one_times_out():
    p = Pair()
    p.sb.listen = False
    p.sa.arqcall("OE3BBB", 2)
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"], limit=3000)
    assert "STATUS CONNECT TO OE3BBB FAILED!" in p.ev["a"] and p.ev["b"] == ["PENDING", "CANCELPENDING"] * 2
    p2 = Pair()
    p2.connect()                                         # now b is busy with a; a third station is not simulated: b rejects a second request from a different sid
    meta = {"kind": pack.KIND_SESSION, "source": "OE3CCC", "dest_hash": F.callsign_hash("OE3BBB")}
    p2.sb.on_rx(W.connect_req(77), meta)
    assert p2.ev["b"][-2:] == ["PENDING", "CANCELPENDING"] and p2.sb.stats["ignored"] == 1


def test_connect_reject_busy_reaches_the_caller():
    p = Pair()
    busy = p.sb.conn = Conn(5, "called", "OE3BBB", "OE3CCC", 0.0)          # b is busy with another station
    busy.connected = True
    p.sb.arq_timeout = 10_000
    p.sa.arqcall("OE3BBB", 2)
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"])
    assert "REJECTEDBUSY OE3BBB" in p.ev["a"] and p.sa.stats["rejected"] == 1


def test_requests_in_a_wrong_state_raise():
    p = Pair()
    with pytest.raises(SessionError):
        p.sa.write(b"x")
    p.connect()
    with pytest.raises(SessionError):
        p.sa.arqcall("OE3BBB", 2)
    with pytest.raises(SessionError):
        p.sa.ping("OE3BBB", 3)
    p.sa.proto = "FEC"
    with pytest.raises(SessionError):
        p.sa.fecsend(True)


def test_ssids_numeric_and_letter_in_connect_and_notifications():
    p = Pair(calls=("OE3AAA-1", "OE3BBB"))
    p.sb.link.set_local_calls(["OE3BBB", "OE3BBB-5", "OE3BBB-B"])
    p.sa.arqcall("OE3BBB-B", 2)                          # letter SSID: in the burst address (hash and byte 19), not in the item
    assert p.until(lambda: any(e.startswith("CONNECTED") for e in p.ev["b"]))
    assert p.ev["b"][1:] == ["NEWSTATE IRS", "TARGET OE3BBB-B", "CONNECTED OE3AAA-1 2000"]
    assert "CONNECTED OE3BBB-B 2000" in p.ev["a"] or p.until(lambda: "CONNECTED OE3BBB-B 2000" in p.ev["a"])
    p.sa.write(b"hello with ssids")
    assert p.until(lambda: bytes(p.rx["b"]) == b"hello with ssids")


def test_a_call_with_an_ssid_that_is_not_ours_is_cancelled():
    p = Pair()
    p.sa.arqcall("OE3BBB-7", 2)                          # b only has OE3BBB (no SSID): same base, wrong SSID
    assert p.until(lambda: "DISCONNECTED" in p.ev["a"], limit=3000)
    # task 0093: OE3BBB-7 is another station (its own hash), so the CONNECT_REQ is foreign at b: ignored without PENDING (before: PENDING,
    # CANCELPENDING per attempt after the kind-2 SSID check)
    assert p.ev["b"] == [] and p.sb.stats["accepted"] == 0


def test_aux_call_with_another_base_answers_and_transmits_under_that_base():
    p = Pair()
    p.b.set_local_calls(["OE3BBB", "OE3CLB-A"])          # a club call as MYAUX
    seen = []
    p.a.tx_listeners.append(lambda t0, t1: None)
    orig = p.b.medium._exchange

    def spy(stn, t0):
        orig(stn, t0)
        seen.append((stn.name, [b for b in stn.agg.queue]))
    p.sa.arqcall("OE3CLB-A", 2)
    assert p.until(lambda: any(e.startswith("CONNECTED") for e in p.ev["a"]))
    assert p.ev["b"][2:] == ["TARGET OE3CLB-A", "CONNECTED OE3AAA 2000"]
    p.sb.write(b"from the club call")
    assert p.until(lambda: bytes(p.rx["a"]) == b"from the club call")
    # the burst carried the aux call's base as its frame v1 source and its SSID in byte 19: the caller's session matched the full call (task 0093)
    assert p.sa.conn.remote_key == "OE3CLB-A" and p.sa.stats["ignored"] == 0


def test_ping_numbers_follow_the_documented_mapping():
    from tnc.ratestart import HEADER_OFFSET_DB
    sn, q = ping_numbers(30.0 - HEADER_OFFSET_DB + HEADER_OFFSET_DB)
    assert (sn, q) == (21, 100)                          # far above 20 dB: 21 = "more than 20 dB", quality capped at 100
    sn, q = ping_numbers(3.0 - HEADER_OFFSET_DB)          # header Es/N0 3 dB (header PER about 10 %)
    assert q == 30 and sn == round(3.0 + 10 * __import__("math").log10(7075 / 3000))
    assert ping_numbers(-20.0)[1] == 30 and ping_numbers(-20.0)[0] < 0


def test_ping_reply_and_pingack_with_header_snr():
    p = Pair(snr_db=20.0, lossless=False)
    p.sa.ping("OE3BBB", 4)
    assert p.until(lambda: any(e.startswith("PINGACK") for e in p.ev["a"]))
    sn, q = map(int, [e for e in p.ev["a"] if e.startswith("PINGACK")][0].split()[1:])
    assert 14 <= sn <= 21 and 80 <= q <= 100            # 20 dB in 34 kHz = header Es/N0 26.8 dB: S:N in 3 kHz above 20 dB, quality 100 (1 dB noise of the report)
    ping = [e for e in p.ev["b"] if e.startswith("PING ")]
    assert ping and ping[0].startswith("PING OE3AAA>OE3BBB ") and "PINGREPLY" in p.ev["b"] and p.ev["b"][0] == "PENDING"


def test_ping_without_reply_when_pingack_is_off_or_not_listening():
    for attr in ("ping_ack", "listen"):
        p = Pair()
        setattr(p.sb, attr, False)
        p.sa.ping("OE3BBB", 2)
        assert p.until(lambda: any(e.startswith("STATUS PING") for e in p.ev["a"]))
        assert not any(e.startswith("PINGACK") for e in p.ev["a"])
        assert ("PINGREPLY" in p.ev["b"]) is False
        assert any(e.startswith("PING OE3AAA") for e in p.ev["b"]) is (attr == "ping_ack")       # heard but not answered / not even decoded


def test_ping_is_a_header_only_exchange_and_refreshes_the_rate_estimate():
    p = Pair(mode=None, rate=None, lossless=False, snr_db=25.0)
    before = p.a.stats["data_bursts"]
    p.sa.ping("OE3BBB", 3)
    assert p.until(lambda: any(e.startswith("PINGACK") for e in p.ev["a"]))
    assert p.a.stats["exchanges"] == 1 and p.a.stats["data_bursts"] - before == 1 and p.a.stats["frames"] == 0   # one probe burst, nothing else
    assert p.a.agg.rates.olla["OE3BBB"].est is not None                                               # the probe's header SINR is the first estimate


def test_fec_send_broadcast_and_receive():
    p = Pair()
    p.sa.proto = p.sb.proto = "FEC"
    p.sa.write(b"queued before FECSEND")
    assert p.sa.buffer_bytes() == 21
    p.sa.fecsend(True)
    assert p.sa.state == "FECSend"
    assert p.until(lambda: p.sa.state == "DISC" and p.frames["b"])            # buffer sent: back to DISC
    assert ("FEC", b"queued before FECSEND") in p.frames["b"] and ("IDF", b"OE3AAA") in p.frames["b"]
    assert not any(t == "ERR" for t, _ in p.frames["b"] + p.frames["a"])
    assert p.a.stats["ack_bursts"] == 0                                        # no ACK for broadcasts


def test_fecsend_false_aborts_and_clears_the_buffer():
    p = Pair()
    p.sa.proto = "FEC"
    p.sa.write(b"x" * 5000)
    p.sa.fecsend(True)
    p.sa.write(b"y" * 5000)
    p.sa.fecsend(False)
    assert p.sa.state == "DISC" and p.sa.buffer_bytes() == 0
    p.sa.fecsend(True)                                  # nothing left
    assert p.until(lambda: p.sa.state == "DISC")
