# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tnc/native_wire.py (task 0048): framing, round trips of every message, malformed and truncated payloads, the hex examples of docs/native-protocol.md."""
import pytest

from tnc import native_wire as W


def body(fr):
    assert int.from_bytes(fr[1:4], "big") == len(fr) - 4
    return fr[4:]


def test_framing_split_anywhere_and_several_frames_in_one_read():
    fr = [W.frame(W.BUFFER, b"\x00\x00\x01\x00"), W.frame(0x55, b""), W.frame(W.SUBSCRIBE, b"\x00\x06")]
    stream = b"".join(fr)
    for cut in range(len(stream) + 1):                                     # every split point of the byte stream
        r = W.Reader()
        r.feed(stream[:cut])
        got = []
        while (f := r.next()) is not None:
            got.append(f)
        r.feed(stream[cut:])
        while (f := r.next()) is not None:
            got.append(f)
        assert got == [(W.BUFFER, b"\x00\x00\x01\x00"), (0x55, b""), (W.SUBSCRIBE, b"\x00\x06")]
    r = W.Reader()
    r.feed(fr[0][:-1])
    assert r.next() is None                                                # truncated frame: nothing until the rest arrives


def test_reader_rejects_an_announced_length_above_the_limit():
    r = W.Reader(100)
    r.feed(bytes([W.SEND, 0, 0, 101]))
    with pytest.raises(W.ProtocolError):
        r.next()


def test_round_trips():
    s = W.unpack_send(body(W.pack_send(7, "OE3XYZ-5", b"hello", reliable=False, priority=1, deadline_ms=1500, no_aggregate=True, max_retries=9)))
    assert (s.msg_id, s.dest, s.data, s.reliable, s.no_aggregate, s.priority, s.max_retries, s.deadline_ms) == (7, "OE3XYZ-5", b"hello", False, True, 1, 9, 1500)
    assert W.unpack_send(body(W.pack_send(1, "", b"x"))).dest == ""                                  # broadcast
    assert W.unpack_hello(body(W.pack_hello("app", "tok"))) == (1, "app", b"tok")
    h = W.Hello(1, ("OE3TEC", "OE3TEC-1"))
    assert W.unpack_hello_reply(body(W.pack_hello_reply(h))) == h
    m = W.unpack_rx_message(body(W.pack_rx_message("OE3AAA", b"data", 21.34, 10, 0, 70000, 1.5, dest_hash=W.BROADCAST_HASH)))
    assert (m.source, m.data, m.broadcast, m.snr_db, m.mode, m.rate, m.seq, m.t) == ("OE3AAA", b"data", True, 21.3, 10, 0, 70000 & 0xFFFF, 1.5)
    r = W.unpack_tx_result(body(W.pack_tx_result(9, W.FAILED, 0, 3, -2.5, 4, 1, 0.1234, 2.0)))
    assert (r.msg_id, r.name, r.retries, r.snr_db, r.mode, r.rate, r.air_s, r.t) == (9, "failed", 3, -2.5, 4, 1, 0.123, 2.0)
    assert W.unpack_tx_result(body(W.pack_tx_result(9, W.SENT))).snr_db is None
    assert W.unpack_status(body(W.pack_status(W.EV_TX_END, 3, 0.25))) == (W.EV_TX_END, 3, 0.25)
    assert W.unpack_buffer(body(W.pack_buffer(12345))) == 12345
    assert W.unpack_setting(body(W.pack_setting(W.K_MODE, 0, b"\x0a\x00"))) == (W.K_MODE, 0, b"\x0a\x00")
    lim = W.Limits(7902, 7936, 3000, 0, 17, "hackrf")
    assert W.unpack_limits(body(W.pack_limits(lim))) == lim
    assert W.unpack_rx_info(body(W.pack_rx_info(W.S_NO_DATA))) is None
    assert W.unpack_rx_info(body(W.pack_rx_info(0, 12.0, 6, 1, 5, 2.0))) == {"snr_db": 12.0, "mode": 6, "rate": 1, "seq": 5, "t": 2.0}
    assert W.unpack_peer_info(body(W.pack_peer_info(0, 6, 0, 14.0, 13.5, 2500))) == {"mode": 6, "rate": 0, "snr_est_db": 14.0, "last_snr_db": 13.5, "age_s": 2.5}
    assert W.unpack_peer_info(body(W.pack_peer_info(0)))["age_s"] is None
    assert W.unpack_error(body(W.pack_error(W.E_BUSY, "busy"))) == (W.E_BUSY, "busy")
    assert W.unpack_cancel(body(W.pack_cancel(0xFFFFFFFF))) == 0xFFFFFFFF


@pytest.mark.parametrize("fn,payload", [
    (W.unpack_send, b""), (W.unpack_send, b"\x00" * 5), (W.unpack_send, b"\x00" * 5 + b"\x05AB"),       # no dest length / dest cut short
    (W.unpack_send, b"\x00" * 4 + b"\x10\x00"), (W.unpack_send, b"\x00" * 4 + b"\x20\x00\x01"),       # flag says max_retries / deadline follow, they do not
    (W.unpack_hello, b""), (W.unpack_hello, b"\x01\x05ab"), (W.unpack_cancel, b"\x00\x00"), (W.unpack_tx_result, b"\x00" * 22),
    (W.unpack_rx_message, b"\x00" * 15), (W.unpack_hello_reply, b""), (W.unpack_limits, b"\x00" * 12), (W.unpack_limits, b"\x00" * 12 + b"\x05ab"), (W.unpack_setting, b"\x01")])
def test_short_payloads_raise_protocol_error(fn, payload):
    with pytest.raises(W.ProtocolError):
        fn(payload)


def test_field_limits_and_call_signs():
    with pytest.raises(W.ProtocolError):
        W.pack_hello("x" * 300)
    assert W.valid_call("OE3TEC") and W.valid_call("OE3TEC-15") and W.valid_call("DL1ABC-1")
    assert not any(map(W.valid_call, ["", "oe3tec", "OE3TEC-", "OE3TEC-123", "TOOLONGCALL", "OE 3TEC", "OE3TEC\n"]))
    # task 0051: ARDOP syntax (base 3-7 characters, SSID 0-15 or A-Z); the old rule `[A-Z0-9]{1,6}` + `-0..99` accepted 1-2 character calls and SSIDs up to 99
    assert W.valid_call("OE3TEC-B") and W.valid_call("ABCDEFG") and W.valid_call("OE3TEC-0") and not any(map(W.valid_call, ["AB", "A", "OE3TEC-16", "OE3TEC-99", "ABCDEFGH", "OE3TEC-AB"]))


def test_hex_examples_of_the_protocol_document():
    # docs/native-protocol.md "Worked examples": keep both in step (protocol version 1, task 0073)
    assert W.VERSION == 1 and W.pack_hello("demo").hex() == "01000007" + "01" + "04" + "64656d6f" + "00"     # the client says the highest version it speaks
    assert W.pack_send(1, "OE3XYZ", b"hi").hex() == "02" + "00000e" + "00000001" + "01" + "06" + "4f453358595a" + "6869"          # defaults (3 retries, no deadline) are not sent
    assert W.pack_send(1, "OE3XYZ", b"hi", priority=1, max_retries=5, deadline_ms=1500).hex() == (
        "02" + "000013" + "00000001" + "39" + "06" + "4f453358595a" + "05" + "000005dc" + "6869")                                 # urgent, retries and deadline present
    assert W.pack_tx_result(1, W.DELIVERED, 0, 0, 20.5, 10, 0, 0.1, 1.0).hex() == "83000017" + "00000001" + "00" + "00" + "00" + "00cd" + "0a" + "00" + "00000064" + "00000000000f4240"
    # task 0051: SEND with a source callsign (flag bit 2, str8 after dest)
    assert W.pack_send(1, "OE3XYZ-1", b"hi", source="OE3TEC-B").hex() == ("02" + "000019" + "00000001" + "05" + "08" + "4f453358595a2d31" +
                                                                         "08" + "4f4533544543" + "2d42" + "6869")
    assert W.pack_set(W.K_LOCAL_CALLS, W.pack_calls(["OE3TEC", "OE3TEC-1"])).hex() == "04" + "000011" + "07" + "06" + "4f4533544543" + "08" + "4f4533544543" + "2d31"
    assert W.pack_subscribe(1 << W.EV_TX_START | 1 << W.EV_TX_END).hex() == "09" + "000001" + "06"
    assert W.pack_hello_reply(W.Hello(1, ("OE3TEC", "OE3TEC-1"))).hex() == "81" + "000011" + "01" + "06" + "4f4533544543" + "08" + "4f4533544543" + "2d31"
    assert W.pack_limits(W.Limits(7902, 7936, 3000, 45, 0, "protocol")).hex() == "87" + "000015" + "1ede" + "1f00" + "0bb8" + "002d" + "00000000" + "08" + "70726f746f636f6c"
    assert W.pack_rx_message("OE3AAA-B", b"hi", 20.5, 10, 0, 7, 1.0, dest="OE3BBB-1", dest_hash=0x54ec).hex() == (        # task 0052: dest_hash u16 after t_end
        "82" + "000025" + "00" + "00cd" + "0a" + "00" + "0007" + "00000000000f4240" + "54ec" + "08" + "4f45334141412d42" + "08" + "4f4533424242" + "2d31" + "6869")
    # task 0052: foreign flag (bit 0) and the receive filter setting (key 8); broadcast = dest_hash 0xFFFF (N5)
    assert W.pack_rx_message("OE3AAA", b"yo", 20.5, 10, 0, 8, 2.0, foreign=True, dest_hash=0x40cc).hex() == (
        "82" + "00001b" + "01" + "00cd" + "0a" + "00" + "0008" + "00000000001e8480" + "40cc" + "06" + "4f4533414141" + "00" + "796f")
    assert W.pack_set(W.K_RX_FILTER, b"\x01").hex() == "04" + "000002" + "08" + "01"
    m = W.unpack_rx_message(W.pack_rx_message("OE3AAA", b"yo", 20.5, 10, 0, 8, 2.0, foreign=True, dest_hash=0x40cc)[4:])
    assert (m.foreign, m.dest_hash, m.dest, m.broadcast, m.data) == (True, 0x40cc, "", False, b"yo")
