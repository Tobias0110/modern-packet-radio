# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Synthetic KISS traffic (task 0037 item 3), a stand-in for real captures until they exist (docs/kiss-test-data.md).

    items = connected_transfer(total_bytes=4096, paclen=256, window=4, loss=0.0, seed=1)      -> [(t, 'tx'|'rx', kiss.Frame)]
    events = trace.events_from_frames(items)                                                    the same trace format as kiss_analyze
    write_pcap(path, items, port=8001)                                                          the same traffic as a classic pcap

Everything is seen from the host application (the KISS client): 'tx' frames are written to the TNC, 'rx' frames come back. Frames are real
AX.25 frames (zero-filled information field of the stated length), so the analysis code runs unchanged on them. The sizes of the
information fields are the only content that matters.

Model (assumptions the real captures must confirm; every number is a parameter):
- One conventional TNC with a half-duplex radio of `bitrate` bit/s (default 9600) behind the KISS port. One keyed transmission
  carries all frames the host had queued at that moment (as Direwolf sends a queued window): TXDELAY `txdelay_s` (0.3 s) plus the
  airtime of every frame (8 x (frame length + 4) / bitrate: FCS and flags, no bit stuffing). The channel is free (no CSMA waiting).
- The host writes a window of frames at once (all frames of a run have the same time; a real client may spread them by milliseconds).
  A frame sent by the peer reaches the host when its airtime has ended, one by one.
- Connected mode, modulo 8, the sender uses go-back-N: a window of `window` I frames of at most `paclen` bytes; the receiver answers after
  T2 (`t2_s`, delayed acknowledgement) with one RR for the whole window, or REJ(first missing) if a frame was lost and later ones arrived,
  or RR(nr = first missing) if only the last frames were lost; if nothing is heard the sender polls (RR with P=1, answered with F=1) after
  T1 (`t1_s`, 3 s) and resumes from the answered N(R). Frame loss is independent per frame and also applies to the answers (`loss`).
  Connect (SABM P / UA F) and disconnect (DISC P / UA F) frames are included. No other traffic and no window adaptation.
- BBS dialogue: the user (host) sends a command (an I frame of 8-40 bytes), the BBS answers after a think time (0.3-2.5 s) with 1-6 I frames
  (last one shorter, paclen 128 or 256), the first one piggybacks the acknowledgement of the command (no RR), the host acknowledges the
  response group with RR after T2 unless it sends the next command first (user pause 2-12 s). Window 4, no loss unless `loss` > 0 (a lost
  response frame is repeated after T1 by the same go-back-N rule).
- APRS beacons: the host sends a UI frame (to APRS, path WIDE1-1,WIDE2-1, 30-70 bytes of information) every `interval_s` +- 10 %; the
  channel delivers other stations' UI frames as a Poisson process (`rx_rate_hz`), a share `digi_share` of them with a digipeated path
  (first digipeater H bit set), and sometimes our own beacon digipeated back (`echo_share`).
- Mixed: a transfer to station A, a BBS dialogue with station B and beacons run at the same time (frames merged in time order), so that
  consecutive frames in the stream go to different next hops.
Not modelled: collisions, hidden stations, CSMA waiting (persistence / slot time), SREJ and modulo 128, clients with window 1, keep-alive
polling (T3), XID negotiation, frames longer than paclen, the application's own latency. Real captures decide which of these matter.
"""
import random
import socket
import struct

from . import ax25, kiss

BIT_OVERHEAD = 4


class Station:
    def __init__(self, call):
        self.call = call


def air_s(nbytes, bitrate):
    return 8.0 * (nbytes + BIT_OVERHEAD) / bitrate


class Sim:
    """Collects (t, dir, Frame) triples."""

    def __init__(self, seed=1, bitrate=9600.0, txdelay_s=0.3, t1_s=3.0, t2_s=1.5, loss=0.0, host="OE3HST", digis=()):
        self.rng = random.Random(seed)
        self.items = []
        self.bitrate, self.txdelay, self.t1, self.t2, self.loss, self.host, self.digis = bitrate, txdelay_s, t1_s, t2_s, loss, host, list(digis)

    def lost(self):
        return self.rng.random() < self.loss

    def frame(self, kind, src, dst, **kw):
        digis = self.digis if dst != "*" else []
        mk = {"I": lambda: ax25.i_frame(dst, src, kw["ns"], kw["nr"], bytes(kw["n"]), digis=digis, pf=kw.get("pf", False)),
              "S": lambda: ax25.s_frame(dst, src, kw["sub"], kw["nr"], digis=digis, pf=kw.get("pf", False), command=kw.get("command", True)),
              "U": lambda: ax25.u_frame(dst, src, kw["sub"], digis=digis, pf=kw.get("pf", False), command=kw.get("command", True))}[kind]
        return mk()

    def host_write(self, t, frames):
        for fr in frames:
            self.items.append((t, "tx", kiss.Frame(0, 0, fr)))

    def host_hear(self, t, fr):
        self.items.append((t, "rx", kiss.Frame(0, 0, fr)))


def _ns(sim, role_host, frames, t, bit):
    """One keyed transmission of `frames`: returns (list of arrival times at the far end, end of transmission)."""
    ts, tt = [], t + sim.txdelay
    for f in frames:
        tt += air_s(len(f), bit)
        ts.append(tt)
    return ts, tt


def connected_transfer(total_bytes=4096, paclen=256, window=4, loss=0.0, direction="up", t0=0.0, seed=1, peer="OE3PRA-1", host="OE3HST",
                       digis=(), bitrate=9600.0, txdelay_s=0.3, t1_s=3.0, t2_s=1.5, sim=None):
    """Connect, move total_bytes in I frames of at most paclen bytes ('up': host sends, 'down': peer sends), disconnect.
    Returns the items (t, dir, Frame). Pass sim to add the frames to an existing Sim (mixed traffic)."""
    s = sim or Sim(seed, bitrate, txdelay_s, t1_s, t2_s, loss, host, digis)
    up = direction == "up"
    sender, recv = (host, peer) if up else (peer, host)
    first = len(s.items)
    t = t0

    def send(src_host, t, frames):
        """Frames sent by the host (written at t) or by the peer (air start t); returns arrival times at the other side and the end time."""
        if src_host:
            s.host_write(t, frames)
        arr, end = _ns(s, src_host, frames, t, s.bitrate)
        if not src_host:
            for a, f in zip(arr, frames):
                s.host_hear(a, f)
        return arr, end

    def mk(kind, src, dst, **kw):
        return s.frame(kind, src, dst, **kw)

    def one(src_host, t, f):
        arr, end = send(src_host, t, [f])
        return arr[0], end

    # connect: SABM(P) host -> peer, UA(F) back
    a, e = one(True, t, mk("U", host, peer, sub="SABM", pf=True))
    a, _ = one(False, a, mk("U", peer, host, sub="UA", pf=True, command=False))   # peer answers at once after hearing the SABM
    t = a + 0.01
    nfr = max(1, -(-total_bytes // paclen))
    sizes = [paclen] * (nfr - 1) + [total_bytes - paclen * (nfr - 1)]
    base = 0                        # first unacknowledged frame index
    guard = 0
    while base < nfr and guard < 10000:
        guard += 1
        w = list(range(base, min(nfr, base + window)))
        frames = [mk("I", sender, recv, ns=i % 8, nr=0, n=sizes[i], pf=False) for i in w]
        arr, end = send(up, t, frames)
        ok = [not s.lost() for _ in w]
        got = 0
        while got < len(w) and ok[got]:
            got += 1
        later = any(ok[got + 1:]) if got < len(w) else False
        # receiver reaction after T2 measured from the last frame that was heard
        last_heard = max([arr[i] for i in range(len(w)) if ok[i]], default=None)
        resp = None
        if got > 0 or later:
            resp = ("REJ" if later else "RR", (base + got) % 8)
        if resp is None:                                    # nothing heard: poll after T1
            tp = end + s.t1
            fr = mk("S", sender, recv, sub="RR", nr=0, pf=True)
            pa, pe = send(up, tp, [fr])
            if s.lost():
                t = pe + s.t1
                continue
            frr = mk("S", recv, sender, sub="RR", nr=base % 8, pf=True, command=False)
            ra, re_ = send(not up, pa[0] + s.t2 / 3, [frr])
            t = ra[0] if not s.lost() else re_ + s.t1
            continue
        resp_t = last_heard + s.t2
        fr = mk("S", recv, sender, sub=resp[0], nr=resp[1], command=False)
        # the host acts as receiver on 'down': its answer is written to the TNC at resp_t
        ra, re_ = send(not up, resp_t, [fr])
        if s.lost():                                        # answer lost: T1 expiry at the sender, poll, answer
            tp = end + s.t1
            fr2 = mk("S", sender, recv, sub="RR", nr=0, pf=True)
            pa, pe = send(up, tp, [fr2])
            frr = mk("S", recv, sender, sub="RR", nr=(base + got) % 8, pf=True, command=False)
            ra, re_ = send(not up, pa[0] + s.t2 / 3, [frr])
            base += got
            t = ra[0] + 0.005
            continue
        base += got
        t = ra[0] + 0.005
    a, e = one(up, t, mk("U", sender, recv, sub="DISC", pf=True))
    one(not up, a, mk("U", recv, sender, sub="UA", pf=True, command=False))
    return s.items[first:] if sim else s.items


def bbs_dialogue(n_commands=8, paclen=128, loss=0.0, t0=0.0, seed=2, peer="OE3BBS-1", host="OE3HST", sim=None, bitrate=9600.0, txdelay_s=0.3,
                 t1_s=3.0, t2_s=1.5, digis=()):
    """User dialogue with a BBS (see the module docstring)."""
    s = sim or Sim(seed, bitrate, txdelay_s, t1_s, t2_s, loss, host, digis)
    first, rng = len(s.items), s.rng
    t = t0
    mk = s.frame
    s.host_write(t, [mk("U", host, peer, sub="SABM", pf=True)])
    a = t + s.txdelay + air_s(15, s.bitrate)
    ua = mk("U", peer, host, sub="UA", pf=True, command=False)
    a += air_s(len(ua), s.bitrate) + s.txdelay
    s.host_hear(a, ua)
    t = a + 0.5
    vs, vr = 0, 0                    # our V(S) and V(R)
    for _ in range(n_commands):
        n = rng.randint(8, 40)
        s.host_write(t, [mk("I", host, peer, ns=vs % 8, nr=vr % 8, n=n)])
        vs += 1
        t_hear = t + s.txdelay + air_s(n + 17, s.bitrate)
        t_resp = t_hear + rng.uniform(0.3, 2.5)
        k = rng.randint(1, 6)
        sizes = [paclen] * (k - 1) + [rng.randint(10, paclen)]
        tt = t_resp
        for j in range(0, len(sizes), 4):                       # the BBS sends its window of up to 4 frames in one keyed transmission
            tt += s.txdelay
            for m in sizes[j:j + 4]:
                tt += air_s(m + 17, s.bitrate)
                while s.lost():                                 # a lost frame is repeated after T1 (go-back-N collapsed to one frame)
                    tt += s.t1 + s.txdelay + air_s(m + 17, s.bitrate)
                s.host_hear(tt, mk("I", peer, host, ns=vr % 8, nr=vs % 8, n=m))
                vr += 1
            tt += 0.2
        grp_end = tt - 0.2
        pause = rng.uniform(2, 12)
        s.host_write(grp_end + s.t2, [mk("S", host, peer, sub="RR", nr=vr % 8, command=False)])
        t = grp_end + s.t2 + pause
    s.host_write(t, [mk("U", host, peer, sub="DISC", pf=True)])
    a = t + s.txdelay + air_s(15, s.bitrate) + 0.1
    s.host_hear(a + s.txdelay + air_s(15, s.bitrate), mk("U", peer, host, sub="UA", pf=True, command=False))
    return s.items[first:] if sim else s.items


def aprs_beacons(n=20, interval_s=600.0, rx_rate_hz=1 / 40, digi_share=0.4, echo_share=0.3, t0=0.0, seed=3, host="OE3HST", sim=None):
    """Own UI beacons and heard UI frames (see the module docstring)."""
    s = sim or Sim(seed, host=host)
    first, rng = len(s.items), s.rng
    path = ["WIDE1-1", "WIDE2-1"]
    t = t0
    end = t0 + n * interval_s
    for _ in range(n):
        s.host_write(t, [ax25.ui("APRS", host, bytes(rng.randint(30, 70)), digis=path)])
        if rng.random() < echo_share:
            s.host_hear(t + rng.uniform(1.0, 4.0), ax25.ui("APRS", host, bytes(rng.randint(30, 70)), digis=["WIDE1-1*", "WIDE2-1"]))
        t += interval_s * rng.uniform(0.9, 1.1)
    t = t0
    while True:
        t += rng.expovariate(rx_rate_hz)
        if t > end:
            break
        src = f"OE{rng.randint(1, 9)}A{chr(65 + rng.randrange(26))}{chr(65 + rng.randrange(26))}-{rng.choice([0, 0, 7, 9])}".replace("-0", "")
        dig = ["WIDE1-1*", "WIDE2-1"] if rng.random() < digi_share else []
        s.host_hear(t, ax25.ui(rng.choice(["APRS", "APDW17", "APRX28", "APT314"]), src, bytes(rng.randint(20, 80)), digis=dig))
    return s.items[first:] if sim else s.items


def mixed(duration_s=600.0, seed=4, **kw):
    """Transfer to station A, BBS dialogue with station B and beacons at the same time."""
    s = Sim(seed, **kw)
    connected_transfer(total_bytes=20000, paclen=256, window=4, t0=5.0, peer="OE3AAA-1", sim=s)
    bbs_dialogue(n_commands=12, t0=20.0, peer="OE3BBB-1", sim=s)
    aprs_beacons(n=max(1, int(duration_s / 120)), interval_s=120.0, t0=0.0, sim=s)
    s.items.sort(key=lambda x: x[0])
    return s.items


def scenarios():
    """The standard set: name -> items (used by tools/kiss_synth.py and the committed example traces)."""
    out = {}
    for paclen in (128, 256):
        for window in (2, 4, 7):
            for loss in (0.0, 0.1):
                out[f"transfer_p{paclen}_w{window}_loss{int(loss * 100)}"] = connected_transfer(20000, paclen, window, loss, seed=window + paclen)
    out["transfer_down_p256_w4"] = connected_transfer(20000, 256, 4, 0.0, direction="down", seed=11)
    out["transfer_digi_p128_w4"] = connected_transfer(8000, 128, 4, 0.0, digis=["OE3QQQ-5"], seed=12)
    out["bbs_dialogue"] = bbs_dialogue(20, 128, seed=13)
    out["bbs_dialogue_loss5"] = bbs_dialogue(20, 128, loss=0.05, seed=14)
    out["aprs_beacons"] = aprs_beacons(30, seed=15)
    out["mixed_two_stations"] = mixed(600.0, seed=16)
    return out


# ---------------------------------------------------------------- pcap writer (tests, kiss_analyze self-test)
def write_pcap(path, items, port=8001, client_port=40000, link=1, mss=16384, t_base=1_700_000_000.0):
    """Classic pcap (little endian, microseconds, link type EN10MB or RAW) of the KISS TCP stream of `items`: one TCP segment per direction
    and timestamp (frames with the same time share a segment), loopback addresses, a SYN exchange first. Returns the bytes if path is None."""
    seq = {"tx": 1000, "rx": 5000}
    pkts = [(0.0, "tx", 0x02, b"", 999), (0.0, "rx", 0x12, b"", 4999)]
    groups = []
    for t, d, fr in sorted(items, key=lambda x: x[0]):
        wire = kiss.encode(fr.data, fr.port, fr.cmd)
        if groups and groups[-1][0] == t and groups[-1][1] == d:
            groups[-1][2].append(wire)
        else:
            groups.append((t, d, [wire]))
    for t, d, ws in groups:
        blob = b"".join(ws)
        for i in range(0, len(blob), mss):
            part = blob[i:i + mss]
            pkts.append((t, d, 0x18, part, seq[d]))
            seq[d] += len(part)
    out = b"\xd4\xc3\xb2\xa1" + struct.pack("<HHiIII", 2, 4, 0, 0, 262144, link)
    for t, d, flags, data, sq in pkts:
        sp, dp = (client_port, port) if d == "tx" else (port, client_port)
        tcp = struct.pack(">HHIIBBHHH", sp, dp, sq, 0, 5 << 4, flags, 65535, 0, 0) + data
        ip = struct.pack(">BBHHHBBH", 0x45, 0, 20 + len(tcp), 1, 0, 64, 6, 0) + socket.inet_aton("127.0.0.1") * 2 + tcp
        rec = (b"\x00" * 12 + b"\x08\x00" + ip) if link == 1 else ip
        ts = t_base + t
        out += struct.pack("<IIII", int(ts), int(round((ts - int(ts)) * 1e6)), len(rec), len(rec)) + rec
    if path is None:
        return out
    with open(path, "wb") as fh:
        fh.write(out)
    return out
