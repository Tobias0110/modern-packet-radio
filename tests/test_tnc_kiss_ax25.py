# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""KISS decoder / encoder and AX.25 parser (task 0037): known frames, partial reads, malformed input."""
import os
import random

import pytest

from tnc import ax25, kiss


def test_kiss_roundtrip_and_escapes():
    data = bytes(range(256)) * 2
    wire = kiss.encode(data, port=3, cmd=0)
    assert wire[0] == wire[-1] == kiss.FEND and wire[1] == 0x30
    assert kiss.FEND not in wire[1:-1]
    assert kiss.Decoder().feed(wire) == [kiss.Frame(3, 0, data)]
    assert kiss.encode(b"\xc0", 0) == bytes([0xC0, 0x00, 0xDB, 0xDC, 0xC0])
    assert kiss.encode(b"\xdb", 0) == bytes([0xC0, 0x00, 0xDB, 0xDD, 0xC0])
    assert kiss.encode(cmd=0xFF) == b"\xc0\xff\xc0"
    assert kiss.unescape(b"a\xdb\xdcb") == b"a\xc0b" and kiss.unescape(b"\xdbx") is None and kiss.unescape(b"\xdb") is None


def test_commands_and_ports():
    d = kiss.Decoder()
    for cmd in (0, 1, 2, 3, 4, 5, 6):
        for port in (0, 7, 15):
            (f,) = d.feed(kiss.encode(b"\x01", port, cmd))
            assert (f.port, f.cmd, f.data) == (port, cmd, b"\x01") and kiss.known(f)
    (f,) = d.feed(b"\xc0\xff\xc0")
    assert f.cmd == kiss.CMD_RETURN and kiss.known(f)
    (f,) = d.feed(b"\xc0\x0a\x01\xc0")
    assert f.cmd == 10 and not kiss.known(f)
    with pytest.raises(ValueError):
        kiss.encode(b"", 16, 0)


def test_any_split_gives_the_same_frames():
    rnd = random.Random(1)
    frames = [kiss.Frame(rnd.randrange(3), rnd.randrange(7), bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 80)))) for _ in range(40)]
    frames = [f for f in frames if f.data or f.cmd]
    wire = b"".join(kiss.encode(f.data, f.port, f.cmd) for f in frames)
    for step in (1, 2, 3, 7, 50):
        d, got = kiss.Decoder(), []
        for i in range(0, len(wire), step):
            got += d.feed(wire[i:i + step])
        assert got == frames


def test_garbage_and_errors():
    d = kiss.Decoder(max_len=20)
    good = kiss.encode(b"ok")
    assert d.feed(b"junk bytes" + good) == [kiss.Frame(0, 0, b"ok")] and d.stats["garbage_bytes"] == 10
    assert d.feed(b"\xc0\xc0\xc0\xc0") == []                                   # empty frames
    assert d.feed(b"\xc0\x00a\xdbxb\xc0" + good) == [kiss.Frame(0, 0, b"ok")] and d.stats["bad_escape"] == 1
    assert d.feed(b"\xc0\x00a\xdb\xc0" + good) == [kiss.Frame(0, 0, b"ok")] and d.stats["bad_escape"] == 2
    assert d.feed(b"\xc0\x00" + b"x" * 500 + b"\xc0" + good) == [kiss.Frame(0, 0, b"ok")] and d.stats["too_long"] == 1
    assert d.feed(b"\xc0\x00" + b"x" * 19 + b"\xc0")[0].data == b"x" * 19              # exactly max_len with byte0
    assert d.feed(b"\xc0\x00" + b"x" * 20 + b"\xc0") == []


def test_decoder_random_bytes_never_crash_and_stay_bounded():
    rnd = random.Random(5)
    d = kiss.Decoder(max_len=100)
    for _ in range(200):
        for f in d.feed(bytes(rnd.choice((0xC0, 0xDB, 0xDC, 0xDD, 0, 1, 255)) for _ in range(300))):
            assert len(f.data) < 100
        assert len(d.buf) <= 100
    d.feed(os.urandom(100_000))
    assert len(d.buf) <= 100


# ---------------------------------------------------------------- AX.25
def test_ui_frame_and_fields():
    raw = ax25.ui("APRS", "OE3TEC-7", b"!4800.00N/01600.00E>", digis=["WIDE1-1*", "WIDE2-2"])
    f = ax25.parse(raw)
    assert (f.dest.text, f.src.text, f.kind, f.subtype, f.pid, f.info_len) == ("APRS", "OE3TEC-7", "U", "UI", 0xF0, 20)
    assert f.path == ["WIDE1-1*", "WIDE2-2"] and f.n_digis_unused == 1 and f.command is True
    assert ax25.next_hop(raw) == "WIDE2-2"
    assert ax25.is_broadcast(raw)


def test_next_hop_rules():
    assert ax25.next_hop(ax25.i_frame("OE3GAS-1", "OE3TEC", 0, 0, b"x")) == "OE3GAS-1"
    assert ax25.next_hop(ax25.i_frame("OE3GAS-1", "OE3TEC", 0, 0, b"x", digis=["A1A*", "B2B*"])) == "OE3GAS-1"
    assert ax25.next_hop(ax25.i_frame("OE3GAS-1", "OE3TEC", 0, 0, b"x", digis=["A1A*", "B2B", "C3C"])) == "B2B"
    assert ax25.next_hop(ax25.i_frame("OE3GAS-1", "OE3TEC", 0, 0, b"x", digis=["A1A-0", "B2B*"])) == "A1A"
    assert ax25.next_hop(b"\x00" * 5) is None


@pytest.mark.parametrize("sub", ["SABM", "SABME", "DISC", "DM", "UA", "FRMR", "UI", "XID", "TEST"])
@pytest.mark.parametrize("pf", [False, True])
def test_u_frames(sub, pf):
    f = ax25.parse(ax25.u_frame("N0CALL", "OE3TEC", sub, pf=pf, info=b"zz" if sub in ("UI", "XID", "TEST", "FRMR") else b""))
    assert (f.kind, f.subtype, f.pf) == ("U", sub, pf)
    assert (f.pid == 0xF0) == (sub == "UI")


@pytest.mark.parametrize("modulo", [8, 128])
def test_i_and_s_frames(modulo):
    top = 8 if modulo == 8 else 128
    for ns, nr in ((0, 0), (3, 5), (top - 1, top - 1), (top - 2, 1)):
        for pf in (False, True):
            f = ax25.parse(ax25.i_frame("A1A", "B2B", ns, nr, b"data", pf=pf, modulo=modulo), modulo)
            assert (f.kind, f.ns, f.nr, f.pf, f.pid, f.info_len) == ("I", ns, nr, pf, 0xF0, 4)
            for sub in ("RR", "RNR", "REJ", "SREJ"):
                g = ax25.parse(ax25.s_frame("A1A", "B2B", sub, nr, pf=pf, modulo=modulo), modulo)
                assert (g.kind, g.subtype, g.nr, g.pf, g.pid, g.info_len) == ("S", sub, nr, pf, None, 0)


def test_command_response_bits():
    assert ax25.parse(ax25.s_frame("A1A", "B2B", "RR", 1, command=True)).command is True
    assert ax25.parse(ax25.s_frame("A1A", "B2B", "RR", 1, command=False)).command is False
    assert ax25.parse(ax25.s_frame("A1A", "B2B", "RR", 1, command=None)).command is None


def test_broadcast_list():
    for dest in ("CQ", "BEACON", "ID", "APRS", "APDW17", "GPSMV", "QST-1"):
        assert ax25.is_broadcast(ax25.i_frame(dest, "B2B", 0, 0, b"x")), dest
    assert not ax25.is_broadcast(ax25.i_frame("OE3GAS-1", "B2B", 0, 0, b"x"))
    assert not ax25.is_broadcast(ax25.s_frame("OE3GAS-1", "B2B", "RR", 0))
    assert ax25.is_broadcast(ax25.ui("OE3GAS-1", "B2B", b"x")) and not ax25.is_broadcast(ax25.ui("OE3GAS-1", "B2B", b"x"), ui_is_broadcast=False)
    assert not ax25.is_broadcast(b"junk")


def test_malformed_never_crash():
    good = ax25.i_frame("OE3GAS-1", "OE3TEC", 1, 2, b"hello", digis=["A1A"])
    assert ax25.parse(good) is not None
    for n in range(len(good)):
        r = ax25.parse(good[:n])
        assert r is None or n >= 23                                     # truncation inside addresses / control / PID fails
    assert ax25.check(good[:20]) is not None and ax25.check(good[:15]) is not None
    odd = good[:7 * 2 + 3]                                              # odd-length address field, end bit never set
    assert ax25.parse(odd) is None
    no_end = bytearray(ax25.ui("A1A", "B2B", b"x"))
    no_end[13] &= 0xFE                                                  # end bit cleared: runs into control / info
    assert ax25.parse(bytes(no_end)) is None or True
    assert ax25.check(bytes(no_end[:21])) is not None
    ten = b"".join(ax25.addr_bytes("A1A") for _ in range(12)) + b"\x03\xf0"
    assert ax25.check(ten) == "more than 8 digipeaters or end bit missing"
    assert ax25.check(ax25.i_frame("A1A", "B2B", 0, 0, b"")[:-1]) == "PID missing"
    assert ax25.check(ax25.ui("A1A", "B2B", b"")[:-1]) == "PID missing"
    bad_char = bytearray(good)
    bad_char[0] = 0x01
    assert ax25.check(bytes(bad_char)) == "invalid callsign character"
    assert ax25.check(good, modulo=5) == "modulo must be 8 or 128"
    m128 = ax25.s_frame("A1A", "B2B", "RR", 3, modulo=128)
    assert ax25.check(m128[:-1], 128) == "control field truncated (modulo 128)"
    assert ax25.next_hop(b"") is None and ax25.is_broadcast(b"") is False


def test_random_and_huge_inputs():
    rnd = random.Random(9)
    for _ in range(3000):
        raw = bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 60)))
        for mod in (8, 128):
            ax25.parse(raw, mod)
            ax25.next_hop(raw, mod)
            ax25.is_broadcast(raw, mod)
    huge = ax25.ui("A1A", "B2B", b"\x00" * 5_000_000)
    assert ax25.parse(huge).info_len == 5_000_000
    assert ax25.parse(os.urandom(5_000_000)) is None or True
    assert ax25.parse(b"\x00" * 5_000_000) is None                      # no end bit: stops after 10 address fields
