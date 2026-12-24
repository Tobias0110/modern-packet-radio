# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Native-interface profile of pmft (task 0050): the same protocol messages (OFFER / ACCEPT / DATA / REPORT ...), carried as native messages of
`tnc.native` instead of AX.25 UI frames, and a sender that lets the modem do the acknowledging.

    node = NativeNode("OE3TEC", quarantine, out, clock, rx_info, Config())
    node.on_message(source_call, data)        every RX_MESSAGE
    node.on_result(msg_id, result)            every TX_RESULT (result.name: delivered / failed / expired / refused / cancelled / sent; .reason; .mode; .rate; .snr_db)
    node.tick()                               timers and the block pipeline

`out` is what the node needs of the modem (`NativeOut` in station.py over TCP, `nativesim.LinkOut` in process):
    out.send(dest, data, priority, max_retries=3) -> msg_id or None   queue one reliable message (priority 1: served before the data blocks)
    out.cancel(msg_id)                                  drop a message that is still queued
    out.max_message(fresh=False) -> bytes               longest message the modem takes now (QUERY_LIMITS; changes with the mode and the burst limits)
    out.burst_bytes() -> bytes                          max_burst_bytes of the modem
    out.room() -> bytes                                 bytes that may still be queued before the server's back-pressure (4 x max_burst_bytes) starts

What differs from the UI profile (`engine.Node`, which this class extends; offer / accept / quarantine rules and the receiver are unchanged):
* a block is one message of up to `max_message - 11` bytes (no AX.25 header; 7891 B at a fixed 64-QAM mode), in automatic mode the burst-filling size of
  `tnc.fillplan` (task 0052, `block_size`: 1963 B = 4 messages per burst instead of 2403 B = 3, a burst 92 % full);
* DATA messages carry no POLL flag and there are no rounds: the sender keeps `window_bursts` x max_burst_bytes of blocks in flight (queued in the modem or
  on the air), so the aggregator builds full bursts, and a block counts as received when the modem reports `delivered` (all codewords acknowledged);
* a block reported failed / expired is sent again by the program (the modem has already tried `msg_retries` times); blocks the modem lost track of
  (disconnect) are sent again too;
* the receiver's final REPORT (DONE_OK / DONE_FAIL) closes the transfer and carries the end-to-end CRC-32 / SHA-256 check; when all blocks are delivered and it
  does not come, the sender polls (`final_wait_s`); no block delivered for `native_lost_s` while blocks are outstanding = link lost, the partial file is kept for resume;
* the receiver reports on its own only after 15 s of silence (not 3 s: with bursts of 3 s at the base mode a 3 s idle report would be sent after every burst).
"""
import heapq
import time
from dataclasses import replace

from tnc import callsign as cs, native_wire as W

from . import protocol as P
from .engine import Node, norm_call

IDLE_REPORT_S = 15.0


class _State:
    """Native sender state of one job."""

    def __init__(self, now):
        self.inflight, self.inflight_bytes = {}, 0          # msg_id -> block, bytes of the messages in flight
        self.retry = []                                    # heap of blocks to send again
        self.next = 0                                      # next block never sent (below it: sent at least once or already held)
        self.t_progress = now                              # last delivered block (or start)
        self.final_deadline = None
        self.refused = 0
        self.delivered_msgs = self.failed_msgs = 0


class NativeNode(Node):
    HEADERS = P.DATA_HEADER
    TOP_MODE = (10, 0)                                      # 64-QAM 5/6 at 28.3 ksym/s: the plan for a station without an estimate

    def __init__(self, call, quarantine, out, clock=time.monotonic, rx_info=None, config=None, on_event=None, rng=None):
        super().__init__(call, quarantine, None, clock, rx_info, config, on_event, rng)
        self.cfg = replace(self.cfg, idle_report_s=max(self.cfg.idle_report_s, IDLE_REPORT_S))
        self.out = out
        self.mids = {}                                      # msg_id -> (job, block, bytes) of the block messages in flight

    # ------------------------------------------------------------------ helpers
    def block_size(self, dest=None):
        """Block of a new transfer (asked again for every transfer, so it follows the modem's mode and limits). With `max_rate` and a station `dest`:
        the burst-filling plan of `tnc.fillplan` (task 0052): the block that makes `n` DATA messages fill one burst of the mode the next burst to `dest`
        uses (QUERY_PEER; a station the modem knows nothing about: the top mode `TOP_MODE`, the link is expected to climb), e.g. 1963 B (4 messages of 1974 B
        with the header) in automatic mode instead of 2403 B (3 messages, a burst 92 % full). The block of a transfer stays fixed (it is in the OFFER):
        a later change of mode is only followed by the next transfer; in the byte-capped modes (every 28.3 ksym/s mode) the plan does not depend on the mode.
        Without `max_rate` (or a modem that has no plan): the largest block the modem takes (QUERY_LIMITS) minus the DATA header; cfg.block when the modem
        does not say, never above the limit."""
        if self.cfg.max_rate and dest and hasattr(self.out, "fill_plan"):
            try:
                length, _, _ = self.out.fill_plan(dest, P.DATA_HEADER, self.TOP_MODE)
                return max(P.MIN_BLOCK, min(P.NATIVE_MAX_BLOCK, length))
            except Exception:
                pass
        try:
            m = self.out.max_message(fresh=True)
        except Exception:
            m = None
        if not m:
            return self.cfg.block
        top = max(P.MIN_BLOCK, min(P.NATIVE_MAX_BLOCK, int(m) - P.DATA_HEADER))
        return top if self.cfg.max_rate else min(top, self.cfg.block)

    def _tx(self, dest, info):
        self.counters["tx_frames"] += 1
        return self.out.send(dest, bytes(info), 1)

    def on_message(self, source, data):
        """A native message arrived (source = the sender's callsign as the modem reports it)."""
        self.counters["rx_frames"] += 1
        self._on_info(norm_call(source), bytes(data))

    def _job_for(self, src, tid):
        j = self.jobs.get(tid)
        return j if j and cs.address(j.dest) == cs.address(src) and j.active else None       # the SSID is part of the address on the air (task 0093)

    # ------------------------------------------------------------------ sender
    def _create_job(self, raw, name, dest, deflate, mtime, path):
        j = super()._create_job(raw, name, dest, deflate, mtime, path)
        j.nat = _State(self._now())
        return j

    def _end(self, j, state, detail):
        super()._end(j, state, detail)
        st = getattr(j, "nat", None)
        if st:
            for mid in list(st.inflight):                   # blocks of an ended transfer must not go on the air
                self.mids.pop(mid, None)
                try:
                    self.out.cancel(mid)
                except Exception:
                    pass
            st.inflight.clear()
            st.inflight_bytes = 0

    def _next_block(self, j, st):
        while st.retry:
            b = heapq.heappop(st.retry)
            if not j.has(b) and b not in st.inflight.values():
                return b
        while st.next < j.nblocks:
            b = st.next
            st.next += 1
            if not j.has(b):
                return b
        return None

    def _tick_sending(self, j, now):
        st = j.nat
        done = j.have_count >= j.nblocks
        if not done and (st.inflight or st.retry) and now - st.t_progress > self.cfg.native_lost_s:
            self._end(j, "failed", "link lost: no block delivered (resend the file to resume)")
            return
        if done:                                            # everything delivered: the receiver's final report closes the transfer
            if st.inflight:
                return
            if st.final_deadline is None:
                st.final_deadline = now + self.cfg.final_wait_s
            elif now >= st.final_deadline:
                j.timeouts += 1
                j.timeouts_total += 1
                if j.timeouts > self.cfg.max_timeouts:
                    self._end(j, "failed", "no final report from the other station (resend the file to resume)")
                    return
                self._tx(j.dest, P.encode_poll(j.tid, 1))
                st.final_deadline = now + self.cfg.final_wait_s * min(1 + j.timeouts, 8)
                self._ev("tx_timeout", job=j.id, n=j.timeouts)
            return
        try:
            burst = max(1, int(self.out.burst_bytes()))
            room = min(self.cfg.window_bursts * burst - st.inflight_bytes, self.out.room())
        except Exception:
            return
        while True:
            b = self._next_block(j, st)
            if b is None:
                break
            msg = P.encode_data(j.tid, b, j.stored_bytes[b * j.block:(b + 1) * j.block])
            if st.inflight and len(msg) > room:
                heapq.heappush(st.retry, b)
                break
            mid = self.out.send(j.dest, msg, 0, self.cfg.msg_retries)
            if mid is None:                                 # not connected: try again at the next tick
                heapq.heappush(st.retry, b)
                break
            self.mids[mid] = (j, b, len(msg))
            st.inflight[mid] = b
            st.inflight_bytes += len(msg)
            room -= len(msg)
            j.frames_sent += 1
            if j.sent_once[b >> 3] >> (b & 7) & 1:
                j.retx += 1
            else:
                j.sent_once[b >> 3] |= 1 << (b & 7)

    def on_result(self, mid, r):
        """TX_RESULT of a message. Results of control messages (OFFER, REPORT ...) are not tracked: the program's own timers cover them."""
        with self.lock:
            ent = self.mids.pop(mid, None)
            if ent is None:
                return
            j, b, n = ent
            st = j.nat
            if st.inflight.pop(mid, None) is None:
                return
            st.inflight_bytes -= n
            if not j.active:
                return
            now = self._now()
            if r.name == "delivered":
                st.delivered_msgs += 1
                st.t_progress = now
                j.timeouts = 0
                j.add(b)
                while j.cum < j.nblocks and j.has(j.cum):
                    j.cum += 1
                d = {}
                if r.mode is not None and r.mode != W.AUTO:
                    d["mode"] = r.mode
                if r.rate is not None and r.rate != W.AUTO:
                    d["rate"] = r.rate
                if r.snr_db is not None:
                    d["sinr_db"] = r.snr_db
                j.link.update(d)
                el = j.elapsed(now)
                if el > 0 and j.confirmed_bytes > j.resume_bytes:
                    j.gp_bps = (j.confirmed_bytes - j.resume_bytes) * 8.0 / el
                self._sample(j, now, "block")
                self._maybe_warn(j, now)
                return
            st.failed_msgs += 1
            if r.name == "refused" and r.reason == W.R_TOO_LONG:
                self._limit_dropped(j, b)
                return
            heapq.heappush(st.retry, b)
            if r.name == "refused":
                st.refused += 1

    def _limit_dropped(self, j, b):
        """The modem's message limit fell below our block (a fixed mode with a lower air-time cap, a changed burst limit): the offer is made again with
        a block that fits (a new transfer id; the receiver's partial file of the old block size stays for 7 days)."""
        try:
            m = self.out.max_message(fresh=True)
        except Exception:
            m = None
        heapq.heappush(j.nat.retry, b)
        if not m or m - P.DATA_HEADER >= j.block:
            return                                          # the limit is back or unknown: a plain repeat
        self._tx(j.dest, P.encode_abort(j.tid, P.SENDER_ABORT))
        self._end(j, "restarted", f"the modem's message limit fell to {m} bytes: offered again with smaller blocks")
        nj = self._create_job(j.raw, j.name, j.dest, j.offer.deflate, j.offer.mtime, j.path)
        self._ev("tx_restart", job=j.id, new_job=nj.id, block=nj.block)

    def on_link_reset(self):
        """The connection to the modem was lost and made again: the results of the messages in flight are gone; they are sent again."""
        with self.lock:
            for mid, (j, b, n) in list(self.mids.items()):
                j.nat.inflight.pop(mid, None)
                j.nat.inflight_bytes -= n
                heapq.heappush(j.nat.retry, b)
            self.mids.clear()
