# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Half-duplex shared channel for tests and the measurement mode (task 0041).

The frame-level emulator of `tnc/links.py` delays every frame by its own air time but lets all frames fly at once, so a sender that
writes 1000 frames sees them arrive after 0.2 s: no capacity. `SharedMedium` adds what a radio channel has: one transmission at a
time. Frames of both stations wait in one FIFO; each occupies the channel for its burst air time plus TA + ACK (53.2 ms; task 0088, the
former 90 ms counted the header twice; `linkrate.frame_airtime_s`; no aggregation, no radio ACK: that is task 0040). Two ways to use it:

  ShapedLink(medium, inner=None)          own delivery: loss / duplication / reordering / truncation are drawn here, delivery at the end of
                                          the slot. With a virtual clock the whole run needs no real time (tests, --simulate).
  ShapedLink(medium, inner=EmulatedLink)  the frame is released to the existing emulator link when it gets its slot; the emulator does
                                          loss and delay (real-time or scaled clock, for runs through tnc.server.TncServer).

Standard library plus tnc.links (only through linkrate, optional numpy).
"""
import heapq
import itertools
import random
from collections import deque

from tnc import links

from . import linkrate


class VirtualClock:
    def __init__(self, t=0.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class SharedMedium:
    def __init__(self, clock, mode=0, rate=0, loss=0.0, dup=0.0, reorder=0.0, truncate=0.0, jitter_s=0.0, seed=1, sinr_db=20.0):
        self.clock, self.mode, self.rate = clock, mode, rate
        self.loss, self.dup, self.reorder, self.truncate, self.jitter_s, self.sinr_db = loss, dup, reorder, truncate, jitter_s, sinr_db
        self.rng = random.Random(seed)
        self.q = deque()
        self.busy_until = -1e9
        self.stats = dict(frames=0, lost=0, dup=0, air_s=0.0, bytes=0)
        self._airs = {}

    def airtime(self, n):
        key = (n, self.mode, self.rate)
        if key not in self._airs:
            t = linkrate.frame_airtime_s(n, self.mode, self.rate)
            self._airs[key] = t if t is not None else (n + 2) * 8 / 4000.0 + 0.16
        return self._airs[key]

    def enqueue(self, link, frame, hop):
        self.q.append((self.clock(), link, bytes(frame), hop))
        self.pump()

    def pump(self):
        now = self.clock()
        while self.q:
            t_enq, link, frame, hop = self.q[0]
            start = max(self.busy_until, t_enq)
            if start > now:
                break
            self.q.popleft()
            air = self.airtime(len(frame))
            self.busy_until = start + air
            self.stats["frames"] += 1
            self.stats["air_s"] += air
            self.stats["bytes"] += len(frame)
            link._release(frame, hop, start + air)


class ShapedLink(links.ModemLink):
    max_frame = 1024

    def __init__(self, medium, inner=None):
        super().__init__()
        self.medium, self.inner, self.peer = medium, inner, None
        self._inbox, self._ids = [], itertools.count()
        self.sent = []

    @classmethod
    def pair(cls, medium, inner_pair=None):
        a, b = cls(medium, inner_pair[0] if inner_pair else None), cls(medium, inner_pair[1] if inner_pair else None)
        a.peer, b.peer = b, a
        return a, b

    def send(self, frame, next_hop=""):
        self.sent.append(bytes(frame))
        self.medium.enqueue(self, frame, next_hop)

    def _release(self, frame, hop, t_end):
        m = self.medium
        if self.inner is not None:
            self.inner.send(frame, hop)
            return
        if m.rng.random() < m.loss:
            m.stats["lost"] += 1
            return
        copies = 1 + (m.rng.random() < m.dup)
        m.stats["dup"] += copies - 1
        for _ in range(copies):
            f = frame
            if m.rng.random() < m.truncate:
                f = frame[:m.rng.randrange(1, len(frame))]
            t = t_end + (m.rng.random() * m.jitter_s if m.jitter_s else 0.0)
            if m.rng.random() < m.reorder:
                t += m.airtime(len(frame)) * (1 + 2 * m.rng.random())        # arrives behind later frames
            heapq.heappush(self.peer._inbox, (t, next(self.peer._ids), f))

    def poll(self):
        self.medium.pump()
        out = []
        if self.inner is not None:
            out = self.inner.poll()
            for _, meta in out:
                meta["mode"], meta["rate"] = self.medium.mode, self.medium.rate
            if out:
                self._note(out[-1][1])
            return out
        now = self.medium.clock()
        while self._inbox and self._inbox[0][0] <= now:
            _, i, f = heapq.heappop(self._inbox)
            meta = {"sinr_db": self.medium.sinr_db, "mode": self.medium.mode, "rate": self.medium.rate, "seq": i & 0xFFFF}
            self._note(meta)
            out.append((f, meta))
        return out

    def set_mode(self, mode, rate):
        return True


def rx_info_of(link):
    """SETHARDWARE QUERY_RX style dict of a ModemLink's last received frame, or None."""
    from tnc.server import sinr_code
    m = link.last_rx()
    if not m:
        return None
    return {"sinr_code": sinr_code(m.get("sinr_db")), "sinr_db": m.get("sinr_db"), "mode": m.get("mode"), "rate": m.get("rate")}


def run_virtual(stations, clock, done, max_s=7200.0, dt=0.01):
    """Step `stations` (objects with .link and .node) in virtual time until done() or max_s. Returns the virtual time used."""
    t_end = clock() + max_s
    while clock() < t_end and not done():
        clock.advance(dt)
        for s in stations:
            for f, meta in s.link.poll():
                s.node.on_frame(f, meta)
        for s in stations:
            s.node.tick()
    return clock()


def virtual_pair(workdir, cfg_a=None, cfg_b=None, hints=True, calls=("OE3AAA", "OE3BBB"), **medium_kw):
    """Two Nodes (A, B) on a SharedMedium with a virtual clock. Returns (clock, medium, a, b); a / b have .link and .node.
    hints=False: the stations get no SETHARDWARE information (a plain KISS TNC)."""
    from types import SimpleNamespace
    import os
    from .engine import Config, Node
    from .store import Quarantine
    clk = VirtualClock()
    medium_kw.setdefault("seed", 1)
    mode, rate = medium_kw.pop("mode", 0), medium_kw.pop("rate", 0)
    med = SharedMedium(clk, mode, rate, **medium_kw)
    la, lb = ShapedLink.pair(med)
    out = []
    for call, peer, link, cfg, sub in ((calls[0], calls[1], la, cfg_a, "a"), (calls[1], calls[0], lb, cfg_b, "b")):
        cfg = cfg or Config(auto_accept={peer}, limit_s=1e9)
        node = Node(call, Quarantine(os.path.join(workdir, sub)), (lambda l: lambda f: l.send(f))(link), clk,
                    (lambda l: lambda: rx_info_of(l))(link) if hints else None, cfg)
        out.append(SimpleNamespace(link=link, node=node))
    return clk, med, out[0], out[1]


def virtual_radio_pair(workdir, cfg_a=None, cfg_b=None, calls=("OE3AAA", "OE3BBB"), snr_db=30.0, fd_hz=0.0, mode=10, rate=0, seed=1,
                       burst_bytes=None, burst_airtime=None, aggregate=True):
    """Two Nodes on tnc.radiolink.radio_pair with a virtual clock: aggregation, radio ACK and retries, measured PER tables, the TNC's burst
    limits (`burst_bytes`, `burst_airtime`; default tnc.limits), fixed mode / symbol rate. snr_db is the SNR in 34 kHz (olla convention).
    The nodes learn the largest frame from link.max_frame (what SETHARDWARE QUERY_LIMITS reports). Returns (clock, medium, a, b)."""
    import os
    from types import SimpleNamespace
    from tnc import ax25, radiolink
    from .engine import Config, Node
    from .store import Quarantine
    clk = VirtualClock()
    kw = {}
    if burst_bytes is not None:
        kw["max_burst_bytes"] = burst_bytes
    if burst_airtime is not None:
        kw["max_burst_airtime_s"] = burst_airtime
    if not aggregate:
        kw.update(aggregate=False, ack_policy="all")
    la, lb = radiolink.radio_pair(snr_db=snr_db, fd_hz=fd_hz, seed=seed, mode=mode, rate=rate, clock=clk, **kw)
    out = []
    for call, peer, link, cfg, sub in ((calls[0], calls[1], la, cfg_a, "a"), (calls[1], calls[0], lb, cfg_b, "b")):
        cfg = cfg or Config(auto_accept={peer}, limit_s=1e9)
        node = Node(call, Quarantine(os.path.join(workdir, sub)), (lambda l: lambda f: l.send(f, ax25.next_hop(f) or ""))(link), clk,
                    (lambda l: lambda: rx_info_of(l))(link), cfg, tnc_max_frame=(lambda l: lambda: l.max_frame)(link))
        out.append(SimpleNamespace(link=link, node=node))
    return clk, la.medium, out[0], out[1]
