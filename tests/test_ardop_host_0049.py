# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""ARDOP host interface (task 0049), part 2: echo rules, error replies, every command of the spec, SSIDs and aux calls, link lost, FEC, ping, buffer, KISS beside
the stream. Infrastructure (two stations, virtual clock thread, mock host from the spec) in test_ardop_0049.py."""
import os
import socket
import time

from tests.test_ardop_0049 import Duo, connect, duo  # noqa: F401  (duo is a fixture)
from tnc import ax25, callsign as cs, kiss, radiolink
from tnc.ardop_host import ArdopService


def notes(m, name):
    return [ln for ln in m.lines if ln.split(" ")[0] == name]


# ------------------------------------------------------------------ echo rules and error replies (spec Appendix E)
def test_echo_rules_query_set_and_action_forms(duo):
    m = duo.client(0)
    assert m.cmd("ARQBW") == "ARQBW 2000MAX"                     # query: the current value
    assert m.cmd("ARQBW 1000MAX") == "ARQBW NOW 1000MAX"         # set: NOW + the new value
    assert m.cmd("ARQBW") == "ARQBW 1000MAX"
    assert m.cmd("ABORT") == "ABORT"                              # action without value: the command alone
    assert m.cmd("LISTEN") == "LISTEN TRUE" and m.cmd("LISTEN false") == "LISTEN NOW FALSE"
    assert m.cmd("PROTOCOLMODE") == "PROTOCOLMODE ARQ" and m.cmd("protocolmode fec") == "PROTOCOLMODE NOW FEC"   # names and values are case-insensitive
    assert m.cmd("BUFFER") == "BUFFER 0" and m.cmd("STATE") == "STATE DISC"
    assert m.cmd("MYAUX") == "MYAUX " and m.cmd("ENABLEPINGACK") == "ENABLEPINGACK TRUE"
    assert m.cmd("LEADER 250") == "LEADER NOW 240" and m.cmd("LEADER 270") == "LEADER NOW 280" and m.cmd("TRAILER 30") == "TRAILER NOW 40"     # rounded to 20 ms
    assert m.cmd("VERSION").startswith("VERSION ")


def test_prefix_is_optional_and_crlf_is_tolerated(duo):
    m = duo.client(0)
    assert m.cmd("STATE") == "STATE DISC"                         # the first line (with C:) fixes the dialect (task 0052: a first line without it = Pat's plain dialect)
    m.raw(b"MYCALL OE3AAA\r\n")
    assert m.wait_line(lambda ln: ln.startswith("MYCALL")) == "MYCALL NOW OE3AAA"
    m.raw(b"c:STATE\r")                                           # lower-case prefix
    assert m.wait_line(lambda ln: ln == "STATE DISC") == "STATE DISC"


def test_error_replies_carry_a_description_and_the_echoed_command(duo):
    m = duo.client(0)
    cases = {
        "FROBNICATE 1": "Unknown command", "ARQBW 7XYZ": "Value not in the list", "MYCALL XX": "Not a valid callsign", "MYCALL OE3AAA-16": "Not a valid callsign",
        "MYCALL OE3AAA-": "Not a valid callsign", "LISTEN maybe": "Syntax error", "ARQCALL OE3BBB": "Syntax error", "ARQCALL OE3BBB 1": "Repeat count must be 2-15",
        "ARQCALL OE3BBB 16": "Repeat count must be 2-15", "ARQCALL CQ 5": "CQ calls are not supported", "ARQCALL 12 5": "Syntax error", "PING OE3BBB x": "Syntax error",
        "ARQTIMEOUT 5": "Value out of range 30-600", "BUSYDET 11": "Value out of range 0-10", "DRIVELEVEL 101": "Value out of range 0-100", "GRIDSQUARE JN8": "Improper grid square",
        "FECMODE 9FSK": "Value not in the list", "PROTOCOLMODE X": "Syntax error", "DATATOSEND 5": "Syntax error", "RADIOCTRL true": "Not applicable",
    }
    for text, why in cases.items():
        r = m.cmd(text)
        assert r.startswith("FAULT ") and why in r and r.endswith(": " + text), (text, r)
    assert m.cmd("MYCALL").startswith("MYCALL ")                  # still answers after all the faults
    m.raw(b"\xff\xfe\r")                                          # not 7 bit ASCII
    assert m.wait_line(lambda ln: ln.startswith("FAULT Not 7 bit ASCII"))
    m.raw(b"A" * 5000 + b"\r")
    assert m.wait_line(lambda ln: ln.startswith("FAULT Command line too long"))
    assert m.cmd("STATE") == "STATE DISC"                         # and the interface goes on


def test_wrong_state_is_a_fault_not_silence(duo):
    ma, mb = connect(duo)
    for text in ("ARQCALL OE3BBB 3", "PING OE3BBB 3", "PROTOCOLMODE FEC", "MYCALL OE3AAA", "ARQBW 500MAX", "SENDID", "MYAUX OE3CCC"):
        r = ma.cmd(text)
        assert r.startswith("FAULT "), (text, r)
    assert ma.cmd("FECSEND TRUE").startswith("FAULT Not in FEC protocol mode")
    ma.cmd("DISCONNECT")
    ma.wait_notification("DISCONNECTED")
    assert ma.cmd("DISCONNECT") == "DISCONNECT"                   # "If not connected the command is ignored": answered, no effect


SPEC_COMMANDS = """ABORT ARQBW ARQCALL ARQTIMEOUT AUTOBREAK BREAK BUFFER BUSYBLOCK BUSYDET CAPTURE CAPTUREDEVICES CMDTRACE CODEC CWID DATATOSEND DEBUGLOG DISCONNECT
DISPLAY DRIVELEVEL ENABLEPINGACK FECID FECMODE FECREPEATS FECSEND GRIDSQUARE INITIALIZE LEADER LISTEN MONITOR MYAUX MYCALL PING PLAYBACK PLAYBACKDEVICES PROTOCOLMODE
PURGEBUFFER RADIOANT RADIOCTRL RADIOCTRLBAUD RADIOCTRLDTR RADIOCTRLPORT RADIOCTRLRTS RADIOFILTERBW RADIOFREQ RADIOICOMADD RADIOISC RADIOMENU RADIOMODE RADIOMODEL
RADIOMODELS RADIOPTT RADIOPTTDTR RADIOPTTRTS RADIOTUNER RESTOREBUFFER RESTORBUFFER SENDID SETUPMENU SLOWCPU SQUELCH STATE TRAILER TUNERANGE TWOTONETEST VERSION CRCFAULT""".split()


def test_every_command_of_the_spec_gets_a_reply_with_and_without_a_parameter(duo):
    m = duo.client(0)
    for name in SPEC_COMMANDS:
        for text in (name, name + " 1"):
            r = m.cmd(text, timeout=3)
            assert r.split(" ")[0] == name or r.startswith("FAULT ") and r.endswith(text), (text, r)
    assert m.cmd("CLOSE") == "CLOSE"                              # last: it closes the connection


def test_not_applicable_commands_fault_with_the_reason(duo):
    m = duo.client(0)
    for name in ("CAPTURE", "PLAYBACKDEVICES", "RADIOFREQ", "RADIOPTT", "TWOTONETEST", "DISPLAY"):
        r = m.cmd(name)
        assert r.startswith("FAULT Not applicable (") and r.endswith(": " + name)
    assert m.cmd("RADIOCTRL") == "RADIOCTRL FALSE"                # queryable: radio control is off


def test_one_client_at_a_time_and_data_port_needs_the_command_client(duo):
    m = duo.client(0)
    s = socket.create_connection(("127.0.0.1", duo.svc[0].port), timeout=3)         # a second host program: closed at once
    s.settimeout(3)
    assert s.recv(10) == b""
    d2 = socket.create_connection(("127.0.0.1", duo.svc[0].port + 1), timeout=3)    # a second data connection: closed too
    d2.settimeout(3)
    assert d2.recv(10) == b""
    assert m.cmd("STATE") == "STATE DISC" and duo.svc[0].stats["refused_clients"] == 1
    srv_b = socket.create_connection(("127.0.0.1", duo.svc[1].port + 1), timeout=3)  # data port with no command client on station b
    srv_b.settimeout(3)
    assert srv_b.recv(10) == b""
    m.close()
    time.sleep(0.3)
    m2 = duo.client(0)                                              # after the first left, a new one is served
    assert m2.cmd("STATE") == "STATE DISC"


def test_data_frames_outside_a_session_are_faulted_and_framing_resyncs(duo):
    m = duo.client(0)
    m.send(b"nobody listens")
    assert m.wait_line(lambda ln: ln.startswith("FAULT Not connected")) == "FAULT Not connected: D:"
    m.ds.sendall(b"junk" + b"D:" + (0).to_bytes(2, "big"))
    assert m.wait_line(lambda ln: ln.startswith("FAULT Bad data frame header"))
    assert m.wait_line(lambda ln: ln.startswith("FAULT Bad data frame length 0"))
    start = len(m.lines)
    m.ds.sendall(b"D:\x00\x03ab")                                    # a frame split over two segments is reassembled
    time.sleep(0.1)
    m.ds.sendall(b"c")
    assert m.wait_line(lambda ln: ln == "FAULT Not connected: D:", start=start)


# ------------------------------------------------------------------ calls, MYAUX, SSIDs
def test_mycall_and_myaux_rules(duo):
    m = duo.client(0)
    assert m.cmd("MYCALL oe3aaa-0") == "MYCALL NOW OE3AAA"          # -0 = no SSID, lower case accepted
    assert m.cmd("MYCALL OE3AAA-B") == "MYCALL NOW OE3AAA-B" and m.cmd("MYCALL") == "MYCALL OE3AAA-B"
    assert m.cmd("MYAUX OE3AAA-1,OE3CLB, OE3XYZ-15 OE3XYZ-C") == "MYAUX NOW OE3AAA-1,OE3CLB,OE3XYZ-15,OE3XYZ-C"
    assert m.cmd("MYAUX") == "MYAUX OE3AAA-1,OE3CLB,OE3XYZ-15,OE3XYZ-C"
    assert duo.a.local_calls == ["OE3AAA-B", "OE3AAA-1", "OE3CLB", "OE3XYZ-15", "OE3XYZ-C"]       # the core's list: KISS and native see it too
    r = m.cmd("MYAUX OE3AAA-2,x")                                     # an illegal call clears the list and gives FAULT
    assert r.startswith("FAULT Illegal MYAUX call sign, list cleared") and m.cmd("MYAUX") == "MYAUX "
    assert duo.a.local_calls == ["OE3AAA-B"]
    assert m.cmd("MYAUX OE3AAA-B").startswith("FAULT")                # the same as MYCALL: refused
    assert m.cmd("MYAUX " + ",".join(f"OE3C{c}A" for c in "ABCDEFGHIJK")).startswith("FAULT")          # eleven aux calls: too many
    assert m.cmd("MYAUX " + ",".join(f"OE3C{c}A" for c in "ABCDEFGHIJ")).startswith("MYAUX NOW")     # ten are fine


def test_connect_to_an_aux_call_with_ssid_letter_and_numeric(duo):
    ma, mb = duo.client(0), duo.client(1)
    ma.cmd("MYCALL OE3AAA-A")
    mb.cmd("MYCALL OE3BBB")
    mb.cmd("MYAUX OE3BBB-5,OE3BBB-B")
    assert ma.cmd("ARQCALL OE3BBB-B 3") == "ARQCALL OE3BBB-B 3"
    assert ma.wait_notification("CONNECTED") == "CONNECTED OE3BBB-B 2000"
    assert mb.wait_line(lambda ln: ln.startswith("CONNECTED")) == "CONNECTED OE3AAA-A 2000"
    assert notes(mb, "TARGET") == ["TARGET OE3BBB-B"] and notes(ma, "TARGET") == ["TARGET OE3BBB-B"]
    ma.send(b"to the letter SSID")
    assert mb.wait_bytes(18) == b"to the letter SSID"
    ma.cmd("DISCONNECT")
    ma.wait_notification("DISCONNECTED")
    mb.wait_line(lambda ln: ln == "DISCONNECTED")
    ma.cmd("ARQCALL OE3BBB-5 3")                                      # numeric SSID: a different value than the letter
    ma.wait_notification("CONNECTED")
    mb.wait_line(lambda ln: ln == "TARGET OE3BBB-5")
    assert notes(mb, "TARGET")[-1] == "TARGET OE3BBB-5"


def test_aux_call_with_another_base_callsign_transmits_under_that_base(duo):
    ma, mb = duo.client(0), duo.client(1)
    ma.cmd("MYCALL OE3AAA")
    mb.cmd("MYCALL OE3BBB")
    mb.cmd("MYAUX OE3CLB-1")                                           # a club call: another base
    sent = []
    orig = duo.b.agg.build

    def spy(now, until=None):
        b = orig(now, until)
        if b is not None:
            sent.append(b.src or duo.b.callsign)
        return b
    duo.b.agg.build = spy
    ma.cmd("ARQCALL OE3CLB-1 3")
    assert ma.wait_notification("CONNECTED") == "CONNECTED OE3CLB-1 2000"
    assert notes(mb, "TARGET") == ["TARGET OE3CLB-1"]
    mb.send(b"answer from the club call")
    assert ma.wait_bytes(25) == b"answer from the club call"
    assert set(sent) == {"OE3CLB-1"}                                   # task 0093: b's bursts are sent under the full call that was called
    assert {cs.split(x) for x in sent} == {("OE3CLB", 1)}              # frame v1 source = its base, header byte 19 = its SSID code


# ------------------------------------------------------------------ link lost, FEC, ping, buffer
def test_link_lost_under_heavy_loss_gives_disconnected():
    d = Duo(lossless=False, snr_db=30.0)
    try:
        ma, mb = connect(d)
        for link in (d.a, d.b):
            link.env.ch.snr_db = -10.0
        mb.cmd("ARQTIMEOUT 30")
        ma.send(b"q" * 20_000)
        assert ma.wait_notification("DISCONNECTED", 20)
        assert any(ln.startswith("STATUS LINK LOST") for ln in ma.lines) and ma.cmd("STATE") == "STATE DISC"
        assert mb.wait_notification("DISCONNECTED", 30)            # the other side follows by its idle time-out
        assert notes(ma, "BUFFER")[-1] == "BUFFER 0"
    finally:
        d.stop()


def test_fec_broadcast_between_two_hosts(duo):
    ma, mb = duo.client(0), duo.client(1)
    assert ma.cmd("PROTOCOLMODE FEC") == "PROTOCOLMODE NOW FEC" and mb.cmd("PROTOCOLMODE FEC") == "PROTOCOLMODE NOW FEC"
    ma.send(b"CQ CQ de OE3AAA, broadcast without ACK")
    ma.wait_line(lambda ln: ln == "BUFFER 38")
    assert ma.cmd("FECSEND TRUE") == "FECSEND TRUE"
    assert ma.wait_line(lambda ln: ln == "NEWSTATE FECSend") and ma.wait_line(lambda ln: ln == "NEWSTATE DISC")
    assert mb.wait_frame("FEC")[1] == b"CQ CQ de OE3AAA, broadcast without ACK"
    assert mb.wait_frame("IDF")[1] == b"OE3AAA"                        # FECID: the sender's ID ahead of the data
    assert not [f for f in mb.frames if f[0] == "ERR"] and duo.a.stats["ack_bursts"] == 0
    assert ma.cmd("FECSEND FALSE") == "FECSEND FALSE"


def test_ping_pingack_and_pingreply(duo):
    ma, mb = duo.client(0), duo.client(1)
    mb.cmd("MYCALL OE3BBB-3")                                          # task 0093: the SSID is part of the address, the target must be b's full call
    assert ma.cmd("PING OE3BBB-3 4") == "PING OE3BBB-3 4"
    line = ma.wait_line(lambda ln: ln.startswith("PINGACK"))
    sn, q = map(int, line.split()[1:])
    assert sn <= 21 and 30 <= q <= 100
    assert mb.wait_line(lambda ln: ln.startswith("PING OE3AAA>OE3BBB-3 ")) and mb.wait_line(lambda ln: ln == "PINGREPLY") and "PENDING" in mb.lines
    mb.cmd("ENABLEPINGACK FALSE")
    n = len(notes(ma, "PINGACK"))
    ma.cmd("PING OE3BBB-3 2")
    assert ma.wait_line(lambda ln: ln.startswith("STATUS PING OE3BBB-3 FAILED"))
    assert len(notes(ma, "PINGACK")) == n and notes(mb, "PINGREPLY") == ["PINGREPLY"]


def test_buffer_notifications_purge_and_restore(duo):
    ma, mb = connect(duo)
    data = os.urandom(120_000)
    ma.send(data)
    ma.wait_line(lambda ln: ln.startswith("BUFFER") and int(ln.split()[1]) > 0)
    assert ma.cmd("PURGEBUFFER") == "PURGEBUFFER"
    assert int(ma.cmd("BUFFER").split()[1]) < len(data)               # what was in a burst already stays
    assert ma.cmd("RESTOREBUFFER") == "RESTOREBUFFER"
    assert mb.wait_bytes(len(data), 40) == data
    assert ma.wait_line(lambda ln: ln == "BUFFER 0", start=len(ma.lines) - 4 if len(ma.lines) > 4 else 0) == "BUFFER 0"
    assert ma.cmd("DATATOSEND") == "DATATOSEND 0"


def test_close_disconnects_and_closes_the_host_connection(duo):
    ma, mb = connect(duo)
    assert ma.cmd("CLOSE") == "CLOSE"
    ma.wait_notification("DISCONNECTED")
    mb.wait_notification("DISCONNECTED")
    end = time.time() + 5
    while time.time() < end and not ma._closed:
        time.sleep(0.02)
    assert ma._closed


def test_a_host_that_vanishes_ends_the_session(duo):
    ma, mb = connect(duo)
    ma.close()
    mb.wait_notification("DISCONNECTED", 20)


# ------------------------------------------------------------------ mixed with KISS on the same core
def test_kiss_client_and_ardop_client_share_one_core(duo):
    ma, mb = connect(duo)
    ka = socket.create_connection(("127.0.0.1", duo.srv[0].port), timeout=3)
    kb = socket.create_connection(("127.0.0.1", duo.srv[1].port), timeout=3)
    kb.settimeout(0.05)
    frame = ax25.i_frame("OE3BBB-1", "OE3AAA", 1, 2, b"ax25 beside the stream")
    data = os.urandom(30_000)
    ma.send(data)
    ka.sendall(kiss.encode(frame, 0, kiss.CMD_DATA))
    dec, got, end = kiss.Decoder(), [], time.time() + 20
    while time.time() < end and not got:
        try:
            got += [f for f in dec.feed(kb.recv(65536)) if f.cmd == 0]
        except socket.timeout:
            pass
    assert got and got[0].data == frame                               # the KISS frame arrived at the KISS client of b
    assert mb.wait_bytes(len(data), 30) == data                       # and the stream is intact
    assert not [f for f in mb.frames if f[0] != "ARQ"]                # the AX.25 frame did not leak into the ARDOP data port
    ka.close()
    kb.close()


def test_goodput_through_the_tcp_front_end_stays_at_the_native_level(duo):
    """300 kB written in one go through the data port, measured on the virtual clock from the write to the last byte at the peer's host (the clock runs 10 x
    faster than real time; its 0.05 s steps are 0.2 % of the span): fixed 64-QAM 5/6, lossless; the analysis script gives 109.4 kbit/s without the sockets."""
    ma, mb = connect(duo)
    time.sleep(0.2)
    data = os.urandom(300_000)
    t0 = duo.vc.t
    ma.send(data)
    assert mb.wait_bytes(len(data), 60) == data
    kbps = len(data) * 8 / (duo.vc.t - t0) / 1e3
    assert kbps > 100.0, kbps


def test_ardop_port_flag_needs_the_radio_backend_and_binds_localhost_only():
    import pytest
    from tnc import server
    with pytest.raises(SystemExit):
        server.main(["--backend", "loopback", "--ardop-port", "8999"])
    a, _ = radiolink.radio_pair()
    with pytest.raises(ValueError):
        ArdopService(a, host="0.0.0.0")
