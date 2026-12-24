# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Native profile on `tnc.radiolink` in one process with a virtual clock (task 0050): the same NativeNode as over TCP, no sockets and no threads.

  LinkOut(link)            the node's `out` for a RadioLink: send_native + the results (held until the exchange that produced them has ended, as the
                           TCP server would deliver them) + the server's back-pressure limit (4 x max_burst_bytes)
  native_pair(workdir, ...)  two NativeNodes on `tnc.radiolink.radio_pair` -> (clock, a, b), each with .link .out .node and .pump()
  run_events(stations, clk, done, max_s)   step the virtual clock from event to event (exchange starts, arrivals, results), at most 50 ms at a time
The UI profile counterpart is `simchannel.virtual_radio_pair` + `simchannel.run_virtual`.
"""
import heapq
import itertools
import os
from types import SimpleNamespace

from tnc import native_wire as W
from tnc import pack, radiolink

from .engine import Config
from .native import NativeNode
from .simchannel import VirtualClock, rx_info_of
from .store import Quarantine

STEP_MAX_S = 0.05


class LinkOut:
    def __init__(self, link):
        self.link, self._ids, self._h, self._res = link, itertools.count(1), {}, []

    def send(self, dest, data, priority=0, max_retries=3):
        mid = next(self._ids)

        def done(r):
            reason = W.R_UNREACHABLE if getattr(r, "reason", "") == "unreachable" else 0
            heapq.heappush(self._res, (r.t_end, mid, SimpleNamespace(name=r.status, reason=reason, mode=r.mode, rate=r.rate, snr_db=r.snr34_db, retries=r.retries,
                                                                   air_s=r.air_s)))
        if len(data) > self.link.max_frame:
            heapq.heappush(self._res, (self.link.now(), mid, SimpleNamespace(name="refused", reason=W.R_TOO_LONG, mode=None, rate=None, snr_db=None, retries=0, air_s=0.0)))
            return mid
        self._h[mid] = self.link.send_native(dest, data, reliable=True, urgent=priority > 0, max_retries=max_retries, done=done)
        return mid

    def cancel(self, mid):
        h = self._h.pop(mid, None)
        return h is not None and self.link.cancel(h)

    def max_message(self, fresh=False):
        return self.link.max_frame

    def fill_plan(self, dest, overhead, unknown=None):
        """Same answer as `NativeClient.fill_plan` for the in-process link (limits and peer mode straight from the link)."""
        from tnc import fillplan
        info = self.link.peer_info(dest)
        mode, rate = (info[0], info[1]) if info else (unknown or (fillplan.BASE_MODE, fillplan.BASE_RATE))
        return fillplan.plan(self.link.max_frame, self.link.max_burst_bytes, self.link.max_burst_airtime_s, mode, rate, overhead)

    def burst_bytes(self):
        return self.link.max_burst_bytes

    def room(self):
        return 4 * self.link.max_burst_bytes - self.link.queued_bytes()

    def pump(self, node):
        """Messages that arrived and results that are known by now go to the node."""
        for data, meta in self.link.poll():
            if meta.get("kind") == pack.KIND_NATIVE:
                node.on_message(meta.get("source", ""), data)
        now = self.link.now()
        while self._res and self._res[0][0] <= now:
            _, mid, r = heapq.heappop(self._res)
            self._h.pop(mid, None)
            node.on_result(mid, r)

    def next_result_t(self):
        return self._res[0][0] if self._res else None


def link_next_event(link):
    """Link clock time of the next arrival or exchange start of a RadioLink (None if nothing is pending)."""
    ts = []
    if link.inbox:
        ts.append(link.inbox[0][0])
    q = link.agg.oldest_t()
    if q is not None:
        ts.append(max(link.medium.busy_until, q + link.medium.prep_s))
    return min(ts) if ts else None


class SimStation(SimpleNamespace):
    """A NativeNode on a RadioLink with its LinkOut."""

    def pump(self):
        self.out.pump(self.node)
        self.node.tick()

    def next_event(self):
        ts = [t for t in (link_next_event(self.link), self.out.next_result_t()) if t is not None]
        return min(ts) if ts else None


class KissStation(SimpleNamespace):
    """A UI-profile `engine.Node` on a RadioLink (`simchannel.virtual_radio_pair`) driven by the same event loop (the KISS reference of the measurements)."""

    def pump(self):
        for f, meta in self.link.poll():
            self.node.on_frame(f, meta)
        self.node.tick()

    def next_event(self):
        return link_next_event(self.link)


def native_pair(workdir, cfg_a=None, cfg_b=None, calls=("OE3AAA", "OE3BBB"), **radio_kw):
    """radio_kw go to `radiolink.radio_pair` (snr_db, fd_hz, mode, rate, seed, rate_start, burst limits ...). Returns (clock, a, b)."""
    clk = VirtualClock()
    la, lb = radiolink.radio_pair(clock=clk, calls=calls, **radio_kw)
    out = []
    for call, peer, link, cfg, sub in ((calls[0], calls[1], la, cfg_a, "a"), (calls[1], calls[0], lb, cfg_b, "b")):
        cfg = cfg or Config(auto_accept={peer}, limit_s=1e9)
        o = LinkOut(link)
        node = NativeNode(call, Quarantine(os.path.join(workdir, sub)), o, clk, (lambda l: lambda: rx_info_of(l))(link), cfg)
        out.append(SimStation(link=link, out=o, node=node))
    return clk, out[0], out[1]


def run_events(stations, clk, done, max_s=7200.0):
    """Virtual time used. The clock jumps to the next event but never by more than STEP_MAX_S (timers of the nodes)."""
    t_end = clk() + max_s
    while clk() < t_end:
        for s in stations:
            s.pump()
        if done():
            break
        nxt = [t + s.link.medium.t0 for s in stations if (t := s.next_event()) is not None]
        step = STEP_MAX_S if not nxt else min(STEP_MAX_S, max(1e-4, min(nxt) - clk()))
        clk.advance(step)
    return clk()
