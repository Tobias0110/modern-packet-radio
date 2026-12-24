# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""KISS server (task 0037): TCP clients on ephemeral ports, commands, SETHARDWARE, fan-out, pty, the three backends."""
import os
import socket
import time

import pytest

from tnc import airtime, ax25, kiss, links, server

FR = ax25.i_frame("OE3GAS-1", "OE3TEC", 1, 2, b"hello")


class Client:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.dec = kiss.Decoder()

    def send(self, data=b"", port=0, cmd=0):
        self.s.sendall(kiss.encode(data, port, cmd))

    def recv(self, n=1, timeout=3.0):
        got, end = [], time.time() + timeout
        while len(got) < n and time.time() < end:
            self.s.settimeout(0.1)
            try:
                d = self.s.recv(4096)
            except socket.timeout:
                continue
            if not d:
                break
            got += self.dec.feed(d)
        return got


@pytest.fixture
def srv():
    s = server.TncServer(links.LoopbackLink(), port=0, poll_s=0.002).start()
    yield s
    s.stop()


def wait_for(cond, t=3.0):
    end = time.time() + t
    while time.time() < end and not cond():
        time.sleep(0.01)
    return cond()


def test_echo_and_fanout_to_all_clients(srv):
    a, b = Client(srv.port), Client(srv.port)
    time.sleep(0.1)
    a.send(FR)
    for c in (a, b):
        (f,) = c.recv()
        assert f == kiss.Frame(0, 0, FR)
    assert srv.link.sent == [(FR, "OE3GAS-1")]
    # a frame with escapes and a non-AX.25 frame are carried unchanged
    raw = b"\xc0\xdb not ax25 \xc0"
    a.send(raw)
    assert b.recv()[0].data == raw and srv.stats["non_ax25"] == 1 and srv.link.sent[-1][1] == ""


def test_next_hop_goes_to_the_link(srv):
    c = Client(srv.port)
    c.send(ax25.i_frame("OE3GAS-1", "OE3TEC", 0, 0, b"x", digis=["OE3QQQ-5*", "OE3ABC-2"]))
    assert wait_for(lambda: srv.link.sent)
    assert srv.link.sent[0][1] == "OE3ABC-2"


def test_parameters_are_stored_per_port_and_reach_the_link(srv):
    c = Client(srv.port)
    for cmd, v in ((1, 30), (2, 127), (3, 5), (4, 2), (5, 1)):
        c.send(bytes([v]), 0, cmd)
    assert wait_for(lambda: srv.access[0].full_duplex)
    a = srv.access[0]
    assert (a.txdelay, a.persistence, a.slot_time, a.txtail, a.full_duplex) == (30, 127, 5, 2, True)
    assert srv.link.access is a and a.p == 0.5 and a.slot_s == 0.05 and a.extra_lead_s == 0.0 and a.lbt     # TXDELAY not honoured, LBT stays on
    c.send(b"\x01", 1, 1)                      # port 1 does not exist: counted, nothing changes
    c.send(b"", 0, 1)                          # missing parameter byte
    c.send(b"\x01", 0, 9)                      # unknown command
    c.send(b"", 0, 0xFF)
    assert wait_for(lambda: srv.stats["returns"] == 1)
    assert (srv.stats["bad_port"], srv.stats["short_cmd"], srv.stats["unknown_cmd"]) == (1, 1, 1) and srv.access[0].txdelay == 30


def test_oversize_frame_dropped(srv):
    c = Client(srv.port)
    c.send(b"x" * (srv.link.max_frame + 1))
    c.send(FR)
    assert c.recv()[0].data == FR and srv.stats["too_long"] == 1


def test_large_single_frames_up_to_the_burst_limits(srv):
    c = Client(srv.port)
    big = ax25.i_frame("OE3GAS-1", "OE3TEC", 1, 2, bytes(range(256)) * 6)          # 1552 bytes, was refused above 1024
    huge = ax25.i_frame("OE3GAS-1", "OE3TEC", 2, 2, b"\xc0\xdb" * 3000)            # 6016 bytes with KISS escapes on the wire
    top = bytes([0x55]) * srv.link.max_frame                                        # exactly the maximum (not AX.25: no hop)
    for f in (big, huge, top):
        c.send(f)
        assert c.recv(timeout=5)[0].data == f
    assert srv.stats["too_long"] == 0 and srv.link.max_frame == 7902
    srv.link.set_burst_limits(max_burst_bytes=2048)
    assert srv.link.max_frame == 2036
    c.send(huge)
    c.send(FR)
    assert c.recv()[0].data == FR and srv.stats["too_long"] == 1


def hw(c, *d):
    c.send(bytes(d), 0, 6)
    (f,) = c.recv()
    assert f.cmd == 6 and f.data[0] == d[0] | 0x80
    return f.data[1:]


def test_sethardware_burst_limits_set_get_range_and_query(srv):
    c = Client(srv.port)
    assert hw(c, 0) == bytes([0, 2, 11, 3]) and server.VERSION == 2                  # HELLO: version 2 since task 0044
    assert hw(c, server.GET_BURST_BYTES) == (7936).to_bytes(2, "big").rjust(3, b"\0")
    assert hw(c, server.GET_BURST_AIRTIME) == bytes([0]) + (3000).to_bytes(2, "big")
    assert hw(c, server.QUERY_LIMITS) == bytes([0]) + (7936).to_bytes(2, "big") + (3000).to_bytes(2, "big") + (7902).to_bytes(2, "big")
    assert hw(c, server.SET_BURST_BYTES, 0x08, 0x00) == bytes([0]) and srv.link.max_burst_bytes == 2048
    assert hw(c, server.GET_BURST_BYTES) == bytes([0, 8, 0])
    assert hw(c, server.SET_BURST_AIRTIME, 0x03, 0xE8) == bytes([0]) and srv.link.max_burst_airtime_s == 1.0
    assert hw(c, server.GET_BURST_AIRTIME) == bytes([0, 3, 0xE8])
    assert hw(c, server.QUERY_LIMITS) == bytes([0]) + (2048).to_bytes(2, "big") + (1000).to_bytes(2, "big") + (2036).to_bytes(2, "big")
    for sub, v, ok in ((server.SET_BURST_BYTES, 16, True), (server.SET_BURST_BYTES, 15, False), (server.SET_BURST_BYTES, 7937, False),
                       (server.SET_BURST_BYTES, 0, False), (server.SET_BURST_BYTES, 65535, False), (server.SET_BURST_BYTES, 7936, True),
                       (server.SET_BURST_AIRTIME, 200, True), (server.SET_BURST_AIRTIME, 199, False), (server.SET_BURST_AIRTIME, 10000, True),
                       (server.SET_BURST_AIRTIME, 10001, False), (server.SET_BURST_AIRTIME, 0, False)):
        before = (srv.link.max_burst_bytes, srv.link.max_burst_airtime_s)
        r = hw(c, sub, *v.to_bytes(2, "big"))
        assert r == bytes([0 if ok else 1]), (sub, v)
        if not ok:
            assert (srv.link.max_burst_bytes, srv.link.max_burst_airtime_s) == before         # out of range changes nothing
    assert hw(c, server.SET_BURST_BYTES, 1) == bytes([1]) and hw(c, server.SET_BURST_BYTES, 1, 2, 3) == bytes([1])    # wrong length
    assert hw(c, server.SET_BURST_AIRTIME) == bytes([1])


def test_sethardware_min_ack_delay_round_trip_and_range(srv):
    c = Client(srv.port)
    assert hw(c, server.GET_MIN_ACK_DELAY) == bytes([0, 0, 0]) and (server.SET_MIN_ACK_DELAY, server.GET_MIN_ACK_DELAY) == (0x0B, 0x0C)
    assert hw(c, server.SET_MIN_ACK_DELAY, 0, 45) == bytes([0]) and srv.link.min_ack_delay_s == pytest.approx(0.045)
    assert hw(c, server.GET_MIN_ACK_DELAY) == bytes([0, 0, 45])
    assert hw(c, server.SET_MIN_ACK_DELAY, 0x01, 0xF4) == bytes([0]) and hw(c, server.GET_MIN_ACK_DELAY) == bytes([0, 1, 0xF4])
    assert hw(c, server.SET_MIN_ACK_DELAY, 0x01, 0xF5) == bytes([1]) and hw(c, server.GET_MIN_ACK_DELAY) == bytes([0, 1, 0xF4])
    assert hw(c, server.SET_MIN_ACK_DELAY, 0xFF, 0xFF) == bytes([1]) and hw(c, server.SET_MIN_ACK_DELAY, 5) == bytes([1])
    assert hw(c, server.QUERY_LIMITS)[1:] == (7936).to_bytes(2, "big") + (3000).to_bytes(2, "big") + (7902).to_bytes(2, "big")   # layout unchanged


def test_min_ack_delay_flag_of_the_server_command_line():
    with pytest.raises(SystemExit):
        server.main(["--min-ack-delay-ms", "501"])
    with pytest.raises(SystemExit):
        server.main(["--min-ack-delay-ms", "-1"])
    assert server.limits.check_ack_delay(45 / 1000.0) == 0.045            # accepted value (the server itself is not started here)


def test_burst_limit_flags_of_the_server_command_line():
    import argparse
    with pytest.raises(SystemExit):
        server.main(["--max-burst-bytes", "9000"])
    with pytest.raises(SystemExit):
        server.main(["--max-burst-airtime", "0.1"])


def test_sethardware(srv):
    c = Client(srv.port)

    def ask(*d):
        c.send(bytes(d), 0, 6)
        (f,) = c.recv()
        assert f.cmd == 6 and f.data[0] == d[0] | 0x80
        return f.data[1:]
    assert ask(0) == bytes([0, 2, 11, 3])
    assert ask(5) == bytes([3])                                       # nothing received yet
    assert ask(1, 6, 0) == bytes([0]) and ask(2) == bytes([0, 6, 0])
    assert (srv.link.mode, srv.link.rate) == (6, 0)
    assert ask(1, 11, 0) == bytes([1]) and ask(1, 1) == bytes([1])     # bad arguments
    assert ask(1, 255, 255) == bytes([0]) and ask(2) == bytes([0, 255, 255])
    assert ask(3, 0xF6) == bytes([0]) and srv.link.power_dbm == -10 and ask(4) == bytes([0, 0xF6])
    assert ask(3, 0x7F) == bytes([0]) and ask(4) == bytes([0, 0x7F])
    assert ask(0x20) == bytes([2])
    c.send(FR)
    assert c.recv()[0].data == FR                                      # echo with sinr 30 dB
    assert ask(5) == bytes([0, 160, 255, 255, 0, 0])                    # (30 + 10) x 4; mode / rate auto
    c.send(b"", 0, 6)
    c.send(FR)
    assert c.recv()[0].data == FR                                      # empty SETHARDWARE gets no reply


def test_garbage_and_split_writes(srv):
    c = Client(srv.port)
    w = kiss.encode(FR)
    c.s.sendall(b"garbage\x00" + w[:5])
    time.sleep(0.05)
    c.s.sendall(w[5:] + b"\xc0\xdb\x00\xc0")                           # bad escape frame
    assert c.recv()[0].data == FR


def test_client_disconnect_is_harmless(srv):
    a, b = Client(srv.port), Client(srv.port)
    a.s.close()
    time.sleep(0.05)
    b.send(FR)
    assert b.recv()[0].data == FR


def test_pty(tmp_path):
    s = server.TncServer(links.LoopbackLink(), port=0, pty=True, poll_s=0.002).start()
    try:
        fd = os.open(s.pty_path, os.O_RDWR | os.O_NOCTTY)
        os.write(fd, kiss.encode(FR))
        dec, got, end = kiss.Decoder(), [], time.time() + 3
        os.set_blocking(fd, False)
        while not got and time.time() < end:
            try:
                got += dec.feed(os.read(fd, 4096))
            except BlockingIOError:
                time.sleep(0.01)
        assert got and got[0].data == FR
        os.close(fd)
    finally:
        s.stop()


def test_two_stations_over_a_loopback_pair():
    la, lb = links.LoopbackLink.pair(delay_s=0.01)
    sa, sb = (server.TncServer(l, port=0, poll_s=0.002).start() for l in (la, lb))
    try:
        ca, cb = Client(sa.port), Client(sb.port)
        ca.send(FR)
        assert cb.recv()[0].data == FR and ca.recv(1, 0.2) == []
    finally:
        sa.stop()
        sb.stop()


# ---------------------------------------------------------------- backends
def test_emulated_pair_loss_and_delay():
    clock = [0.0]
    a, b = links.emulated_pair(snr_db=40.0, fd_hz=1.0, clock=lambda: clock[0])
    a.send(FR, "X")
    assert b.poll() == []                                              # exact burst + TA + ACK not elapsed
    clock[0] = 0.5
    ((f, m),) = b.poll()
    assert f == FR and m["sinr_db"] == 40.0 and m["mode"] == 0 and b.last_rx() == m
    assert links.burst_airtime_s(len(FR) + 2) + links.EXCHANGE_OVERHEAD_S == pytest.approx(airtime.burst_s(len(FR) + 2, 0, 0) + airtime.TA_S + airtime.ACK_S, abs=1e-12)
    assert 0.09 < links.burst_airtime_s(len(FR) + 2) + links.EXCHANGE_OVERHEAD_S < 0.3     # task 0088: 101 ms (0.12 bound with the former 90 ms)
    # low SNR: most frames are lost
    a, b = links.emulated_pair(snr_db=0.0, fd_hz=5.0, clock=lambda: clock[0], seed=3)
    for i in range(200):
        clock[0] = i * 0.3
        a.send(FR, "X")
    assert 0.5 < a.stats["lost"] / 200 < 1.0
    assert a.loss_probability(300, 0.0) > a.loss_probability(20, 0.0) * 0.99


def test_server_with_emulated_channel():
    la, lb = links.emulated_pair(snr_db=40.0, fd_hz=1.0)
    sa, sb = (server.TncServer(l, port=0, poll_s=0.005).start() for l in (la, lb))
    try:
        ca, cb = Client(sa.port), Client(sb.port)
        ca.send(FR)
        assert cb.recv()[0].data == FR
    finally:
        sa.stop()
        sb.stop()


def test_sample_file_backend_through_the_real_receiver(tmp_path):
    link = links.SampleFileLink(tmp_path, esn0_db=20.0)
    f2 = ax25.ui("APRS", "OE3TEC", b"beacon")
    link.send(FR, "OE3GAS-1")
    link.send(f2, "")
    got = link.poll()
    assert [f for f, _ in got] == [FR, f2] and all(m["sinr_db"] > 10 for _, m in got)
    assert link.files and link.files[0].stat().st_size > 1000 and link.last_rx()["source"] == "OE3TEC"
    link.aggregate = True
    big = ax25.i_frame("OE3GAS-1", "OE3TEC", 2, 3, bytes(range(256)))            # 256-byte paclen frame, 275 bytes
    link.send(FR, "OE3GAS-1")
    link.send(big, "OE3GAS-1")
    got = link.poll()
    assert [f for f, _ in got] == [FR, big] and got[0][1]["seq"] == got[1][1]["seq"]     # one burst, two frames in order
    with pytest.raises(ValueError):
        link.send(b"x" * 600, "A")


def test_server_with_sample_file_backend(tmp_path):
    s = server.TncServer(links.SampleFileLink(tmp_path), port=0, poll_s=0.01).start()
    try:
        c = Client(s.port)
        c.send(FR)
        assert c.recv(1, 20)[0].data == FR
        c.send(bytes([5]), 0, 6)
        r = c.recv(1)[0]
        assert r.data[:2] == bytes([0x85, 0]) and r.data[2] > 100
    finally:
        s.stop()


def test_taps_see_both_directions(srv):
    seen = []
    srv.taps.append(lambda t, d, f: seen.append((d, f.cmd, f.data)))
    c = Client(srv.port)
    c.send(b"\x20", 0, 1)
    c.send(FR)
    c.recv()
    assert ("tx", 1, b"\x20") in seen and ("tx", 0, FR) in seen and ("rx", 0, FR) in seen
