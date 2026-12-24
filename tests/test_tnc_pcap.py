# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pcap reader and TCP reassembly (task 0037): both endiannesses, link types, retransmissions, out-of-order, IPv6, damaged files."""
import random
import struct

import pytest

from tnc import pcap


def tcp_packet(sport, dport, seq, data=b"", flags=0x18, v6=False):
    tcp = struct.pack(">HHIIBBHHH", sport, dport, seq & 0xFFFFFFFF, 0, 5 << 4, flags, 65535, 0, 0) + data
    if v6:
        ip = struct.pack(">IHBB", 6 << 28, len(tcp), 6, 64) + b"\x00" * 15 + b"\x01" + b"\x00" * 15 + b"\x01" + tcp
    else:
        ip = struct.pack(">BBHHHBBH", 0x45, 0, 20 + len(tcp), 1, 0, 64, 6, 0) + bytes([127, 0, 0, 1]) + bytes([127, 0, 0, 1]) + tcp
    return ip


def link_wrap(ip, link, v6=False):
    if link == 1:
        return b"\x00" * 12 + (b"\x86\xdd" if v6 else b"\x08\x00") + ip + b"\x00" * 6        # padding after the IP packet
    if link == 113:
        return b"\x00" * 14 + (b"\x86\xdd" if v6 else b"\x08\x00") + ip
    if link == 0:
        return struct.pack("<I", 24 if v6 else 2) + ip
    if link == 108:
        return struct.pack(">I", 24 if v6 else 2) + ip
    return ip


def make_pcap(pkts, link=1, endian="<", nano=False, v6=False):
    magic = {("<", False): b"\xd4\xc3\xb2\xa1", (">", False): b"\xa1\xb2\xc3\xd4", ("<", True): b"\x4d\x3c\xb2\xa1", (">", True): b"\xa1\xb2\x3c\x4d"}[(endian, nano)]
    out = magic + struct.pack(endian + "HHiIII", 2, 4, 0, 0, 65535, link)
    for ts, ip in pkts:
        rec = link_wrap(ip, link, v6)
        sec = int(ts)
        frac = round((ts - sec) * (1e9 if nano else 1e6))
        out += struct.pack(endian + "IIII", sec, frac, len(rec), len(rec)) + rec
    return out


def streams(data, port=8001):
    fl = pcap.tcp_flows(pcap.read_pcap(data), port)
    return fl


@pytest.mark.parametrize("link", [1, 113, 0, 108, 101])
@pytest.mark.parametrize("endian,nano", [("<", False), (">", False), ("<", True), (">", True)])
def test_links_and_byte_orders(link, endian, nano):
    pk = [(10.5, tcp_packet(40000, 8001, 100, b"", 0x02)), (10.6, tcp_packet(40000, 8001, 101, b"abc")), (10.7, tcp_packet(8001, 40000, 5000, b"xyz"))]
    (fl,) = streams(make_pcap(pk, link, endian, nano))
    assert fl.client[1] == 40000 and fl.server[1] == 8001
    assert [(round(t, 3), d) for t, d, _ in fl.to_server.pieces()] == [(10.6, b"abc")]
    assert [d for _, d, _ in fl.to_client.pieces()] == [b"xyz"]


def test_ipv6():
    (fl,) = streams(make_pcap([(1.0, tcp_packet(1, 8001, 7, b"hello", v6=True))], 1, v6=True))
    assert fl.to_server.pieces_[0][2] == b"hello"


def test_retransmission_out_of_order_and_overlap_keep_first_arrival():
    pk = [(1.0, tcp_packet(5, 8001, 0, b"", 0x02)),
          (1.1, tcp_packet(5, 8001, 11, b"CCCC")),      # out of order: offset 10 missing
          (1.2, tcp_packet(5, 8001, 1, b"AAAAA")),
          (1.3, tcp_packet(5, 8001, 1, b"AAAAA")),      # retransmission
          (1.4, tcp_packet(5, 8001, 6, b"BBBBB")),
          (1.5, tcp_packet(5, 8001, 3, b"zzzzzzzzzzzzzz"))]   # covers offsets 2..15: 12 bytes already there, 2 new
    (fl,) = streams(make_pcap(pk))
    s = fl.to_server
    stream = b"".join(d for _, d, _ in s.pieces())
    assert stream == b"AAAAABBBBBCCCCzz" and s.retrans_bytes == 5 + 12


def test_gap_reported_and_32bit_wrap():
    pk = [(1.0, tcp_packet(5, 8001, 0xFFFFFFFE, b"", 0x02)), (1.1, tcp_packet(5, 8001, 0xFFFFFFFF, b"ab")), (1.2, tcp_packet(5, 8001, 1, b"cd")),
          (1.3, tcp_packet(5, 8001, 10, b"ef"))]
    (fl,) = streams(make_pcap(pk))
    got = [(d, g) for _, d, g in fl.to_server.pieces()]
    assert got == [(b"ab", 0), (b"cd", 0), (b"ef", 7)]


def test_new_syn_starts_new_connection_and_other_ports_ignored():
    pk = [(1.0, tcp_packet(5, 8001, 0, b"", 0x02)), (1.1, tcp_packet(5, 8001, 1, b"a")), (2.0, tcp_packet(5, 8001, 900, b"", 0x02)),
          (2.1, tcp_packet(5, 8001, 901, b"b")), (2.2, tcp_packet(5, 9999, 1, b"zz"))]
    fl = streams(make_pcap(pk))
    assert [f.to_server.pieces_[0][2] for f in fl] == [b"a", b"b"]


def test_damaged_files_do_not_raise():
    good = make_pcap([(1.0, tcp_packet(5, 8001, 1, b"abc")), (1.1, tcp_packet(5, 8001, 4, b"def"))])
    for n in range(0, len(good)):
        try:
            st = {}
            list(pcap.read_pcap(good[:n], st))
        except ValueError:
            assert n < 24
    st = {}
    assert len(list(pcap.read_pcap(good[:-5], st))) == 1 and st["truncated"]
    with pytest.raises(ValueError):
        list(pcap.read_pcap(b"GIF89a" + b"\x00" * 40))
    rnd = random.Random(2)
    junk = good[:24] + bytes(rnd.randrange(256) for _ in range(2000))
    pcap.tcp_flows(pcap.read_pcap(junk), 8001)
    bad = good[:24] + struct.pack("<IIII", 0, 0, 0x7FFFFFFF, 0) + b"x" * 50
    assert list(pcap.read_pcap(bad)) == []
