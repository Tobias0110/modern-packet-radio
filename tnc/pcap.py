# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Classic libpcap reader and TCP stream reassembly (task 0037 item 3), standard library only.

    for pkt in read_pcap(path_or_bytes): ...                 (ts seconds, link type, raw record)
    flows = tcp_flows(packets, port)                          every TCP connection with `port` as source or destination port
    for ts, data in flow.pieces():                            contiguous reassembled byte stream pieces with the arrival time

Pcap: magic 0xa1b2c3d4 / 0xa1b23c4d (micro / nanosecond), both byte orders. Link types: 1 EN10MB (VLAN tags skipped), 113 LINUX_SLL,
276 LINUX_SLL2, 0 NULL and 108 LOOP (loopback), 101 / 12 RAW. IPv4 (fragments other than the first are skipped) and IPv6 (extension
headers walked). Reassembly per direction: sequence numbers (32-bit wrap handled), retransmissions and overlaps keep the first-arrived
bytes and their time, out-of-order segments are placed by sequence; a hole that is never filled ends a contiguous piece and is counted
(`gaps`, `gap_bytes`). A SYN on a known 4-tuple after data starts a new connection. A truncated or damaged file ends the read without
an exception (`stats['truncated']`).
"""
import bisect
import struct

MAGICS = {b"\xa1\xb2\xc3\xd4": (">", 1e-6), b"\xd4\xc3\xb2\xa1": ("<", 1e-6), b"\xa1\xb2\x3c\x4d": (">", 1e-9), b"\x4d\x3c\xb2\xa1": ("<", 1e-9)}
MAX_RECORD = 1 << 24


def read_pcap(src, stats=None):
    """Yield (timestamp s, link type, record bytes). src: path or bytes."""
    stats = {} if stats is None else stats
    data = src if isinstance(src, (bytes, bytearray)) else open(src, "rb").read()
    if len(data) < 24 or bytes(data[:4]) not in MAGICS:
        raise ValueError("not a classic pcap file")
    end, res = MAGICS[bytes(data[:4])]
    link = struct.unpack(end + "I", data[20:24])[0] & 0x0FFFFFFF
    i, n = 24, len(data)
    while i + 16 <= n:
        sec, frac, incl, _orig = struct.unpack(end + "IIII", data[i:i + 16])
        if incl > MAX_RECORD or i + 16 + incl > n:
            stats["truncated"] = True
            return
        yield sec + frac * res, link, bytes(data[i + 16:i + 16 + incl])
        i += 16 + incl
    if i < n:
        stats["truncated"] = True


def _ip_payload(link, rec):
    """(src ip, dst ip, protocol, payload) of an IP packet inside a link-layer record, else None."""
    if link == 1:
        if len(rec) < 14:
            return None
        et, off = rec[12:14], 14
        while et in (b"\x81\x00", b"\x88\xa8") and len(rec) >= off + 4:     # VLAN tags
            et, off = rec[off + 2:off + 4], off + 4
        ver = {b"\x08\x00": 4, b"\x86\xdd": 6}.get(et)
    elif link == 113:
        ver, off = {b"\x08\x00": 4, b"\x86\xdd": 6}.get(rec[14:16]), 16
    elif link == 276:
        ver, off = {b"\x08\x00": 4, b"\x86\xdd": 6}.get(rec[0:2]), 20
    elif link in (0, 108):
        if len(rec) < 4:
            return None
        fam = int.from_bytes(rec[:4], "big" if link == 108 else "little")
        if link == 0 and fam > 255:
            fam = int.from_bytes(rec[:4], "big")
        ver, off = {2: 4, 24: 6, 28: 6, 30: 6, 10: 6}.get(fam), 4
    elif link in (101, 12):
        off = 0
        ver = rec[0] >> 4 if rec else None
    else:
        return None
    if ver is None or len(rec) <= off:
        return None
    ip = rec[off:]
    if ver == 4:
        if len(ip) < 20 or ip[0] >> 4 != 4:
            return None
        ihl = (ip[0] & 15) * 4
        total = struct.unpack(">H", ip[2:4])[0]
        if ihl < 20 or ihl > len(ip) or struct.unpack(">H", ip[6:8])[0] & 0x1FFF:
            return None                                                     # bad header or non-first fragment
        end = min(len(ip), total) if total >= ihl else len(ip)
        return ip[12:16], ip[16:20], ip[9], ip[ihl:end]
    if ver == 6:
        if len(ip) < 40 or ip[0] >> 4 != 6:
            return None
        plen, nh, pos = struct.unpack(">H", ip[4:6])[0], ip[6], 40
        end = min(len(ip), 40 + plen)
        for _ in range(8):
            if nh in (0, 43, 60) and pos + 8 <= end:
                nh, pos = ip[pos], pos + 8 * (ip[pos + 1] + 1)
            elif nh == 44 and pos + 8 <= end:
                if struct.unpack(">H", ip[pos + 2:pos + 4])[0] & 0xFFF8:
                    return None
                nh, pos = ip[pos], pos + 8
            else:
                break
        return ip[8:24], ip[24:40], nh, ip[pos:end]
    return None


class Stream:
    """One direction of a TCP connection."""

    def __init__(self):
        self.isn = None
        self.segs = []          # (arrival order, ts, offset, data)
        self.starts, self.pieces_ = [], []   # non-overlapping coverage: sorted starts and (start, ts, data)
        self.retrans_bytes = 0
        self.first_ts = self.last_ts = None

    def add(self, ts, seq, syn, data):
        if syn:
            self.isn = seq + 1 & 0xFFFFFFFF
        if not data:
            return
        if self.isn is None:
            self.isn = seq                                                    # capture began mid-connection
        off = (seq - self.isn) & 0xFFFFFFFF
        if off > 0x7FFFFFFF:                                                  # before the first byte we know: old retransmission
            self.retrans_bytes += len(data)
            return
        self._insert(ts, off, data)
        self.first_ts = ts if self.first_ts is None else self.first_ts
        self.last_ts = ts

    def _insert(self, ts, a, data):
        b = a + len(data)
        new = []
        pos = a
        k = max(0, bisect.bisect_right(self.starts, a) - 1)
        for s, _t, d in self.pieces_[k:]:
            e = s + len(d)
            if e <= pos:
                continue
            if s >= b:
                break
            if s > pos:
                new.append((pos, data[pos - a:s - a]))
            self.retrans_bytes += min(e, b) - max(s, pos)
            pos = max(pos, e)
            if pos >= b:
                break
        if pos < b:
            new.append((pos, data[pos - a:]))
        for s, d in new:
            j = bisect.bisect_left(self.starts, s)
            self.starts.insert(j, s)
            self.pieces_.insert(j, (s, ts, d))

    def pieces(self):
        """(ts, data, gap_before) in stream order; gap_before is the number of missing bytes before this piece (0 if contiguous).
        Pieces are split per arrival so that each keeps its own time."""
        pos = 0 if self.pieces_ and self.pieces_[0][0] < 1 << 31 else None
        for s, ts, d in self.pieces_:
            gap = 0 if pos is None else s - pos
            yield ts, d, max(0, gap)
            pos = s + len(d)

    @property
    def total(self):
        return sum(len(d) for _, _, d in self.pieces_)


class Flow:
    def __init__(self, cid, client, server):
        self.id, self.client, self.server = cid, client, server    # (ip, port) tuples
        self.to_server, self.to_client = Stream(), Stream()
        self.syn_ts = None


def tcp_flows(packets, port, stats=None):
    """Group TCP packets with source or destination port `port` into Flow objects (list, in order of first packet).
    stats: dict receiving counters (packets, tcp_packets, other_link, fragments_or_bad_ip)."""
    stats = {} if stats is None else stats
    for k in ("packets", "tcp_packets", "unparsed"):
        stats.setdefault(k, 0)
    flows, active = [], {}
    for ts, link, rec in packets:
        stats["packets"] += 1
        ip = _ip_payload(link, rec)
        if ip is None or ip[2] != 6 or len(ip[3]) < 20:
            stats["unparsed"] += 1
            continue
        src, dst, _, tcp = ip
        sport, dport, seq, _ack = struct.unpack(">HHII", tcp[:12])
        off, flags = (tcp[12] >> 4) * 4, tcp[13]
        if off < 20 or off > len(tcp) or port not in (sport, dport):
            if port in (sport, dport):
                stats["unparsed"] += 1
            continue
        stats["tcp_packets"] += 1
        data, syn = tcp[off:], bool(flags & 2)
        to_server = dport == port
        a, b = (src, sport), (dst, dport)
        key = (a, b) if to_server else (b, a)
        fl = active.get(key)
        if fl is None or (syn and not flags & 16 and fl.to_server.pieces_ and to_server):
            fl = Flow(len(flows) + 1, key[0], key[1])
            flows.append(fl)
            active[key] = fl
        (fl.to_server if to_server else fl.to_client).add(ts, seq, syn, data)
    return flows
