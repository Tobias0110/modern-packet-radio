# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Native message server and client library (task 0048): HELLO / version / token rules, one client, malformed and unknown frames, back-pressure,
result codes, settings and queries, broadcast, KISS and native on one link, two stations. Virtual clock: nothing moves until the test advances it."""
import socket
import threading
import time

import pytest

from tests.test_tnc_native_core import Env, VClock
from tnc import ax25, kiss, radiolink, server
from tnc import native_wire as W
from tnc.native import NativeServer, NativeService
from tnc.native_client import NativeClient, NativeError

FR = ax25.i_frame("OE3BBB", "OE3AAA", 1, 2, b"ax25 payload")        # to radio_pair's b (task 0093 A: the next hop is the full call; "OE3BBB-1" before)


def wait_for(cond, t=3.0):
    end = time.time() + t
    while time.time() < end and not cond():
        time.sleep(0.005)
    return cond()


class Raw:
    """A socket speaking the frames by hand (for malformed input)."""

    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.rd = W.Reader()

    def send(self, data):
        self.s.sendall(data)

    def frames(self, n=1, timeout=3.0):
        out, end = [], time.time() + timeout
        while len(out) < n and time.time() < end:
            while len(out) < n and (f := self.rd.next()) is not None:
                out.append(f)
            if len(out) >= n:
                break
            self.s.settimeout(0.05)
            try:
                d = self.s.recv(65536)
            except socket.timeout:
                continue
            if not d:
                break
            self.rd.feed(d)
        return out

    def closed(self, timeout=2.0):
        end = time.time() + timeout
        while time.time() < end:
            self.s.settimeout(0.05)
            try:
                if not self.s.recv(65536):
                    return True
            except socket.timeout:
                continue
            except OSError:
                return True
        return False


@pytest.fixture
def stn():
    """Station A with a native server on a virtual clock, station B plain (a.peer)."""
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    srv = NativeServer(a, port=0, poll_s=0.002).start()
    yield vc, a, b, srv
    srv.stop()


def client(srv, **kw):
    return NativeClient.connect("127.0.0.1", srv.port, kw.pop("name", "test"), timeout=3, **kw)


# ------------------------------------------------------------------ HELLO, version, token, one client
def test_hello_reply_carries_version_and_calls_limits_follow(stn):
    vc, a, b, srv = stn
    with client(srv) as c:
        h, lim = c.info, c.limits                                                   # N1: HELLO_REPLY = version + calls, LIMITS right after it
        assert (h.version, h.callsign, h.local_calls) == (1, "OE3AAA", ("OE3AAA",))
        assert (lim.max_frame, lim.max_burst_bytes, lim.max_burst_airtime_ms) == (7902, 7936, 3000) and lim == c.query_limits()


def test_first_frame_must_be_hello(stn):
    r = Raw(stn[3].port)
    r.send(W.pack_get(W.K_MODE))
    (t, p), = r.frames()
    assert t == W.ERROR and W.unpack_error(p)[0] == W.E_NO_HELLO and r.closed()


def test_version_rules(stn):
    r = Raw(stn[3].port)
    r.send(W.pack_hello("old", version=0))
    assert W.unpack_error(r.frames()[0][1])[0] == W.E_VERSION and r.closed()
    r = Raw(stn[3].port)
    r.send(W.pack_hello("future", version=9))                                     # a newer client: the server answers with what it speaks
    fr = r.frames(2)
    assert [t for t, _ in fr] == [W.HELLO_REPLY, W.LIMITS] and W.unpack_hello_reply(fr[0][1]).version == W.VERSION == 1      # reply, then the limits snapshot


@pytest.mark.parametrize("wire_version", W.DEV_WIRE_VERSIONS)
def test_development_protocol_is_refused(stn, wire_version):
    """Task 0073: 2-dev (wire byte 2) is retired; 1-dev has the byte of the released version 1 and cannot be told apart."""
    r = Raw(stn[3].port)
    r.send(W.pack_hello("dev", version=wire_version))
    code, text = W.unpack_error(r.frames()[0][1])
    assert code == W.E_VERSION == 3 and "development protocol, retired" in text and r.closed()
    with pytest.raises(NativeError, match="development protocol, retired"):
        client(stn[3], version=wire_version)


def test_hello_timeout_closes_a_silent_connection():
    vc = VClock()
    a, _ = radiolink.radio_pair(clock=vc, lossless=True)
    svc = NativeServer(a, port=0, poll_s=0.002)
    svc.svc.hello_timeout_s = 0.1
    svc.start()
    try:
        r = Raw(svc.port)
        assert W.unpack_error(r.frames()[0][1])[0] == W.E_HELLO_TIMEOUT and r.closed()
    finally:
        svc.stop()


def test_token_rule():
    a, _ = radiolink.radio_pair(clock=VClock(), lossless=True)
    with pytest.raises(ValueError):
        NativeService(a, host="0.0.0.0")                                          # any other address needs a token
    NativeService(a, host="0.0.0.0", token="secret")
    NativeService(a, host="127.0.0.1")                                            # localhost without token is fine
    srv = NativeServer(a, port=0, token="secret", poll_s=0.002).start()           # a token set on localhost is enforced as well
    try:
        for bad in ("", "wrong", "secre", "secret2"):
            r = Raw(srv.port)
            r.send(W.pack_hello("x", bad))
            assert W.unpack_error(r.frames()[0][1])[0] == W.E_AUTH and r.closed()
        with pytest.raises(NativeError):
            NativeClient.connect("127.0.0.1", srv.port, "x", token="nope", timeout=2)
        with NativeClient.connect("127.0.0.1", srv.port, "x", token="secret", timeout=2) as c:
            assert c.info.callsign == "OE3AAA"
    finally:
        srv.stop()


def test_only_one_client_the_second_gets_a_reason(stn):
    vc, a, b, srv = stn
    c1 = client(srv)
    r = Raw(srv.port)
    (t, p), = r.frames()
    assert t == W.ERROR and W.unpack_error(p)[0] == W.E_BUSY and "another client" in W.unpack_error(p)[1] and r.closed()
    with pytest.raises(NativeError):
        client(srv)
    assert c1.query_limits().max_frame == 7902                                    # the first client is not disturbed
    c1.close()
    assert wait_for(lambda: srv.svc._w is None)
    with client(srv) as c2:
        assert c2.query_limits().max_frame == 7902


# ------------------------------------------------------------------ malformed, unknown, truncated
def test_unknown_types_are_ignored_and_bad_payloads_get_an_error_but_keep_the_connection(stn):
    srv = stn[3]
    r = Raw(srv.port)
    r.send(W.pack_hello("raw"))
    r.frames(2)                                                                                      # HELLO_REPLY, LIMITS
    r.send(W.frame(0x55, b"whatever") + W.frame(0x7E) + W.pack_get(W.K_BURST_BYTES))             # unknown types: no reply at all
    (t, p), = r.frames()
    assert t == W.SETTING and W.unpack_setting(p) == (W.K_BURST_BYTES, 0, (7936).to_bytes(2, "big")) and srv.stats["unknown_types"] == 2
    r.send(W.frame(W.SEND, b"\x00\x00\x00\x01"))                                                     # SEND with a short payload
    r.send(W.frame(W.CANCEL, b"\x01"))
    r.send(W.frame(W.QUERY_PEER, b"\x09AB"))
    r.send(W.frame(W.HELLO, W.pack_hello("again")[4:]) + W.pack_get(W.K_POWER))                      # a second HELLO is ignored
    got = r.frames(4)
    assert [t for t, _ in got] == [W.ERROR, W.ERROR, W.ERROR, W.SETTING] and srv.stats["bad_frames"] == 3


def test_no_spontaneous_buffer_event_after_hello(stn):
    """Task 0052 item 1: BUFFER only when the queued bytes change; an idle client gets nothing after HELLO_REPLY (the first tick used to
    send BUFFER 0, which raced with the reply to the client's first request)."""
    srv = stn[3]
    r = Raw(srv.port)
    r.send(W.pack_hello("raw"))
    assert [t for t, _ in r.frames(2)] == [W.HELLO_REPLY, W.LIMITS]
    assert r.frames(timeout=0.3) == []


def test_oversized_frame_closes_the_connection_and_a_truncated_one_is_dropped(stn):
    vc, a, b, srv = stn
    r = Raw(srv.port)
    r.send(W.pack_hello("raw"))
    r.frames(2)                                                                                      # HELLO_REPLY, LIMITS
    r.send(bytes([W.SEND, 0xFF, 0xFF, 0xFF]))
    assert W.unpack_error(r.frames()[0][1])[0] == W.E_TOO_LONG and r.closed()
    r = Raw(srv.port)                                                                                # half a frame, then the peer vanishes
    r.send(W.pack_hello("raw") + W.pack_send(1, "OE3BBB", b"x" * 100)[:30])
    r.frames(2)
    r.s.close()
    assert wait_for(lambda: srv.svc._w is None) and a.queued_bytes() == 0
    with client(srv) as c:                                                                            # the server is still serving
        assert c.query_limits().queued == 0


# ------------------------------------------------------------------ results
def test_result_codes(stn):
    vc, a, b, srv = stn
    with client(srv) as c:
        ids = {}
        ids["long"] = c.send_nowait("OE3BBB", b"x" * 7903)
        ids["empty"] = c.send_nowait("OE3BBB", b"")
        ids["bad"] = c.send_nowait("oe3bbb", b"hi")
        ids["ok"] = c.send_nowait("OE3BBB", b"first")
        ids["sent"] = c.send_nowait("OE3BBB", b"fire", reliable=False)
        ids["bcast"] = c.send_nowait("", b"CQ")
        ids["late"] = c.send_nowait("OE3BBB", b"late", deadline_ms=1)
        ids["cancel"] = c.send_nowait("OE3BBB", b"never")
        assert wait_for(lambda: a.queued_bytes() == 5 + 4 + 2 + 4 + 5)        # ok, fire, CQ, late, never
        c.cancel(ids["cancel"])
        r = c.wait_result(ids["cancel"], 3)
        assert r.name == "cancelled"
        vc.t = 5.0
        res = {k: c.wait_result(i, 3) for k, i in ids.items() if k != "cancel"}
    assert [(k, res[k].name, res[k].reason) for k in ("long", "empty", "bad")] == [("long", "refused", W.R_TOO_LONG), ("empty", "refused", W.R_EMPTY), ("bad", "refused", W.R_BAD_DEST)]
    assert res["ok"].name == "delivered" and res["sent"].name == "sent" and res["bcast"].name == "sent" and res["late"].name == "expired"
    assert res["sent"].snr_db is None and res["sent"].retries == 0 and res["sent"].t > 0


def test_duplicate_id_is_refused_and_delivered_for_the_first(stn):
    vc, a, b, srv = stn
    with client(srv) as c:
        c._write(W.pack_send(77, "OE3BBB", b"first") + W.pack_send(77, "OE3BBB", b"second"))
        assert c.wait_result(77, 3).reason == W.R_DUPLICATE
        vc.t = 5.0
        r = c.wait_result(77, 3)
        assert r.name == "delivered" and r.snr_db is not None and (r.mode, r.rate) == (10, 0) and r.retries == 0


def test_failed_after_retries_and_the_blocking_send(stn):
    vc, a, b, srv = stn
    a.env = Env(cw=lambda k, n: [False] * n)
    threading.Timer(0.1, lambda: setattr(vc, "t", 50.0)).start()
    with client(srv) as c:
        r = c.send("OE3BBB", b"x" * 500, max_retries=3, timeout=5)                      # blocks until the virtual clock is moved
    assert (r.name, r.reason, r.retries) == ("failed", 0, 3)


def test_deadline_cancel_and_priority_fields_reach_the_core(stn):
    vc, a, b, srv = stn
    with client(srv) as c:
        m1 = c.send_nowait("OE3BBB", b"a" * 2000, no_aggregate=True)
        m2 = c.send_nowait("OE3BBB", b"b" * 2000, no_aggregate=True, priority=1)
        assert wait_for(lambda: a.queued_bytes() == 4000)
        assert a.agg.queue["OE3BBB"][1].urgent and not a.agg.queue["OE3BBB"][0].urgent and a.agg.queue["OE3BBB"][0].alone
        vc.t = 9.0
        assert c.wait_result(m1, 3).name == "delivered" and c.wait_result(m2, 3).name == "delivered"


def test_disconnect_cancels_the_queued_messages(stn):
    vc, a, b, srv = stn
    c = client(srv)
    for _ in range(3):
        c.send_nowait("OE3BBB", b"q" * 1000)
    assert wait_for(lambda: a.queued_bytes() == 3000)
    c.close()
    assert wait_for(lambda: a.queued_bytes() == 0)
    vc.t = 10
    assert b.poll() == []


# ------------------------------------------------------------------ back-pressure
def test_back_pressure_stops_reading_while_the_queue_is_over_four_bursts(stn):
    vc, a, b, srv = stn
    r = Raw(srv.port)
    r.send(W.pack_hello("bp"))
    r.frames()
    for i in range(10):
        r.send(W.pack_send(i + 1, "OE3BBB", bytes([i]) * 7000, no_aggregate=True))
    limit = 4 * 7936
    assert wait_for(lambda: a.queued_bytes() > limit)
    time.sleep(0.2)
    assert a.queued_bytes() == 5 * 7000                                              # the 5th was accepted at 28000 <= 31744, then reading stopped
    assert srv.stats["sends"] == 6 and not [f for f in r.frames(1, 0.1) if f[0] == W.TX_RESULT]       # 6th read, waiting; no error, no refusal
    vc.t = 500.0                                                                     # the queue drains, the rest is read
    got = {}
    end = time.time() + 5
    while len(got) < 10 and time.time() < end:
        vc.t += 5.0                                                                  # time goes on: the late messages are sent as they are read
        for t, p in r.frames(1, 0.2):
            if t == W.TX_RESULT:
                x = W.unpack_tx_result(p)
                got[x.msg_id] = x.name
    assert got == {i + 1: "delivered" for i in range(10)}
    assert [d[0] for d, _ in b.poll()] == list(range(10))                            # order kept


# ------------------------------------------------------------------ settings, queries, events
def test_settings_get_set_and_errors(stn):
    vc, a, b, srv = stn
    with client(srv) as c:
        assert c.get_mode() == (10, 0)
        assert c.set_mode(6, 1) and c.get_mode() == (6, 1) and a.mode == 6 and a.rate == 1
        assert c.set_mode(None, None) and c.get_mode() == (None, None) and a.agg.rates.force is None
        assert not c.set_mode(11, 0) and not c.set_mode(0, 3) and c.get_mode() == (None, None)           # outside the ladder: status 1, unchanged
        assert c.get(W.K_POWER) == (0, bytes([0x7F])) and c.set_power(-10) and c.get(W.K_POWER)[1] == bytes([246]) and a.power_dbm == -10
        assert c.set_power(None) and a.power_dbm is None
        assert c.set_burst_bytes(2048) and a.max_burst_bytes == 2048 and not c.set_burst_bytes(15) and not c.set_burst_bytes(8000)
        assert c.set_burst_airtime(1.5) and a.max_burst_airtime_s == 1.5 and not c.set_burst_airtime(0.1) and not c.set_burst_airtime(11)
        assert c.set_min_ack_delay(0.045) and a.min_ack_delay_s == pytest.approx(0.045) and not c.set_min_ack_delay(0.6)
        assert c.get(W.K_MIN_ACK_DELAY) == (0, (45).to_bytes(2, "big"))
        assert c.set(99, b"\x00")[0] == W.S_UNSUPPORTED and c.get(99)[0] == W.S_UNSUPPORTED
        assert c.set(W.K_MODE, b"\x01")[0] == W.S_BAD_ARGS
        lim = c.query_limits()
        assert (lim.max_burst_bytes, lim.max_burst_airtime_ms, lim.min_ack_delay_ms) == (2048, 1500, 45) and lim.max_frame <= 2048 - 4


def test_query_rx_query_peer_buffer_and_status_events(stn):
    vc, a, b, srv = stn
    with client(srv) as c:
        assert c.query_rx() is None and c.query_peer("OE3BBB") is None
        c.subscribe(1 << W.EV_TX_START | 1 << W.EV_TX_END)
        mid = c.send_nowait("OE3BBB", b"x" * 1000)
        assert wait_for(lambda: c.buffer == 1000)                                    # BUFFER follows the queue
        vc.t = 3.0
        assert c.wait_result(mid, 3).name == "delivered" and wait_for(lambda: c.buffer == 0)
        ev = [c.events.get(timeout=2) for _ in range(2)]
        assert [e[0] for e in ev] == [W.EV_TX_START, W.EV_TX_END] and 0 < ev[0][2] < ev[1][2] < 1.0
        p = c.query_peer("OE3BBB")                                                   # per full call since task 0093 A ("OE3BBB-3" = the base before)
        assert (p["mode"], p["rate"]) == (10, 0) and p["last_snr_db"] is not None and p["age_s"] == pytest.approx(3.0 - ev[1][2], abs=0.1)


# ------------------------------------------------------------------ two stations, broadcast
def test_two_stations_with_native_servers_broadcast_and_receive_info():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    sa, sb = NativeServer(a, port=0, poll_s=0.002).start(), NativeServer(b, port=0, poll_s=0.002).start()
    try:
        with client(sa, name="alice") as ca, client(sb, name="bob") as cb:
            ids = [ca.send_nowait("OE3BBB", b"hello bob"), ca.send_nowait("", b"CQ de OE3AAA"), ca.send_nowait("OE3BBB", b"x" * 3000, no_aggregate=True)]
            assert wait_for(lambda: a.queued_bytes() == 9 + 12 + 3000)
            vc.t = 20.0
            assert [ca.wait_result(i, 3).name for i in ids] == ["delivered", "sent", "delivered"]
            msgs = [cb.recv(3) for _ in range(3)]
            assert [(m.data[:9], m.source, m.broadcast) for m in msgs] == [(b"hello bob", "OE3AAA", False), (b"CQ de OE3", "OE3AAA", True), (b"xxxxxxxxx", "OE3AAA", False)]
            assert msgs[0].snr_db > 20 and (msgs[0].mode, msgs[0].rate) == (10, 0) and msgs[1].mode == 0 and msgs[0].t > 0           # broadcast: base mode
            rx = cb.query_rx()
            assert rx["seq"] == msgs[2].seq and rx["mode"] == 10
            got = []
            ca.on_message = got.append                                                        # callback instead of the queue
            cb.send_nowait("OE3AAA", b"reply")
            assert wait_for(lambda: b.queued_bytes() == 5)
            vc.t = 40.0
            assert wait_for(lambda: len(got) == 1) and got[0].data == b"reply" and got[0].source == "OE3BBB"
    finally:
        sa.stop()
        sb.stop()


# ------------------------------------------------------------------ KISS and native together
def test_kiss_and_native_clients_share_the_link_and_the_burst():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    ka = server.TncServer(a, port=0, poll_s=0.002, native=NativeService(a, port=0, poll_s=0.002)).start()
    kb = server.TncServer(b, port=0, poll_s=0.002, native=NativeService(b, port=0, poll_s=0.002)).start()
    try:
        with socket.create_connection(("127.0.0.1", ka.port), timeout=3) as sk_a, socket.create_connection(("127.0.0.1", kb.port), timeout=3) as sk_b, \
                NativeClient.connect("127.0.0.1", ka.native.port, "a", timeout=3) as na, NativeClient.connect("127.0.0.1", kb.native.port, "b", timeout=3) as nb:
            na.subscribe(1 << W.EV_SETTING_CHANGED)
            sk_a.sendall(kiss.encode(FR, 0, kiss.CMD_DATA))
            mid = na.send_nowait("OE3BBB", b"native part")
            sk_a.sendall(kiss.encode(FR, 0, kiss.CMD_DATA))
            assert wait_for(lambda: a.queued_bytes() == 11 and len(a.agg) == 3)
            vc.t = 10.0
            assert na.wait_result(mid, 3).name == "delivered"
            m = nb.recv(3)
            dec, frames = kiss.Decoder(), []
            sk_b.settimeout(3)
            while len(frames) < 2:
                frames += dec.feed(sk_b.recv(4096))
            assert m.data == b"native part" and [f.data for f in frames] == [FR, FR]                 # told apart on receive: kind 0 to KISS, kind 1 to native
            assert a.stats["data_bursts"] == 1 and a.stats["exchanges"] == 1
            sk_a.sendall(kiss.encode(bytes([server.SET_MODE, 6, 0]), 0, kiss.CMD_SETHARDWARE))       # last SET wins, the native client is told
            ev = na.events.get(timeout=3)
            assert ev[:2] == (W.EV_SETTING_CHANGED, W.K_MODE) and na.get_mode() == (6, 0)
    finally:
        ka.stop()
        kb.stop()


def test_command_line_rules(capsys):
    with pytest.raises(SystemExit):
        server.main(["--backend", "radio", "--native-port", "0", "--native-host", "0.0.0.0"])          # any other address needs a token
    with pytest.raises(SystemExit):
        server.main(["--backend", "loopback", "--native-port", "0"])                                      # the native interface needs the radio link
    assert "--native-token" in capsys.readouterr().err


def test_kind_one_items_are_not_given_to_kiss_clients_without_a_native_service():
    vc = VClock()
    a, b = radiolink.radio_pair(snr_db=30, fd_hz=0, lossless=True, clock=vc, mode=10, rate=0)
    kb = server.TncServer(b, port=0, poll_s=0.002).start()
    try:
        a.send_native("OE3BBB", b"native only")
        vc.t = 5.0
        assert wait_for(lambda: kb.stats["rx_other_kind"] == 1) and kb.stats["rx_frames"] == 0
    finally:
        kb.stop()


def test_goodput_script_cell_matches_the_emulator_model():
    from analysis import native_goodput_0048 as g
    r = g.cell((10, 1024, None, 12, 1, False))
    ref = g.refs("64-QAM 5/6", 10, 1024)
    assert r["delivered"] == 12 and r["kbps"] == pytest.approx(ref["emu_model"], rel=0.01)       # nothing lost in client, server, queue and result path
