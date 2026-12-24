# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft protocol engine (task 0041): sender and receiver state machines, no I/O, no threads of its own.

    node = Node("OE3TEC", quarantine, send_frame, clock=time.monotonic, rx_info=callable_or_None, config=Config())
    node.on_frame(ax25_bytes)          every frame the KISS port delivered
    node.tick()                        call every 10-50 ms (timers)
    node.send_file(path, "OE3XYZ")     -> SendJob; node.confirm(job_id, True/False), node.abort(job_id)
    node.accept(offer_id) / node.reject(offer_id)       user decision on an incoming offer
    node.snapshot()                    plain dict for the CLI / web UI

`send_frame(bytes)` gets complete AX.25 UI frames (PID 0xB7). `rx_info()` (optional) returns the latest SETHARDWARE QUERY_RX answer as
{"sinr_code", "sinr_db", "mode", "rate"} or None. All public methods are thread safe (one RLock).

Reliability model (it must work over a plain lossy KISS TNC): the sender sends a ROUND of N blocks, the last one flagged POLL, and waits for the
REPORT that answers that poll (cum count + bitmap of what the receiver has). Missing blocks are sent again in the next round (lowest first),
a lost POLL or REPORT is covered by a timer that re-sends the POLL, the receiver also reports on its own after a gap in the data. N doubles
after a loss-free round (up to round_max), shrinks by 30 % after a round with losses, and is capped by round_target_s at the measured
goodput. With the TNC's own radio ACK the rounds are loss free and N grows to round_max; the idle time per round is one report exchange.
"""
import hashlib
import os
import random
import re
import threading
import time
import zlib
from collections import OrderedDict, deque
from dataclasses import dataclass, field

from tnc import ax25

from . import linkrate
from . import protocol as P
from .store import MB, Quarantine, StoreError, sanitize_name


@dataclass
class Config:
    block: int = 256                 # payload bytes per DATA frame (16..7875); 256 = the AX.25-conforming profile (N1 = 256)
    max_rate: bool = False           # "max-rate" profile: the block is the largest frame the TNC accepts (ask the TNC) minus the headers;
                                     # `block` is the fallback when the TNC cannot tell (a plain KISS TNC)
    deflate: str = "auto"            # "auto" (use if it saves 5 %), "on", "off"
    limit_s: float = 60.0            # warn and ask when the estimated transfer time exceeds this
    auto_accept: frozenset = frozenset()   # callsigns (with or without SSID) whose offers are accepted without asking
    max_send: int = 16 * MB          # sender refuses larger files (the receiver default cap is 5 MB)
    round_start: int = 8
    round_min: int = 4
    round_max: int = 64              # at most P.MAX_BITS
    round_target_s: float = 8.0      # upper bound of one round at the measured goodput
    offer_retry_s: float = 8.0
    offer_timeout_s: float = 180.0   # waiting for the other station (and its user) to accept
    confirm_timeout_s: float = 900.0
    first_timeout_s: float = 20.0    # report timeout before any measurement
    max_timeouts: int = 12
    idle_report_s: float = 3.0       # receiver: report after this gap in the data
    stall_s: float = 900.0           # receiver forgets (keeps the partial file) a transfer silent this long
    pending_ttl_s: float = 300.0
    max_pending: int = 8
    max_active: int = 2
    efficiency: float = 0.85         # factor on the single-frame rate of the TNC mode for the first estimate
    assumed_bps: float = None        # first estimate for a TNC without SETHARDWARE (None: unknown, measure)
    # native profile (task 0050)
    window_bursts: float = 3.0       # blocks in flight (queued in the modem or on the air), in max_burst_bytes; the server's back-pressure starts at 4
    msg_retries: int = 3             # max_retries of a block message (the modem's own re-queues, tnc.native); a failed block is then repeated by the program
    native_lost_s: float = 60.0      # no block delivered for this long while blocks are outstanding: link lost (the partial file is kept)
    final_wait_s: float = 4.0        # all blocks delivered, no final report yet: poll after this

    def __post_init__(self):
        self.block = max(P.MIN_BLOCK, min(P.MAX_BLOCK, int(self.block)))
        self.round_max = max(1, min(P.MAX_BITS, int(self.round_max)))
        self.round_min = max(1, min(self.round_min, self.round_max))
        self.round_start = max(self.round_min, min(self.round_start, self.round_max))
        self.auto_accept = frozenset(norm_call(c) for c in self.auto_accept)


CALL_RE = re.compile(r"^[A-Z0-9]{3,6}(-([0-9]|1[0-5]))?$")


def norm_call(c):
    return str(c).strip().upper()


def base_call(c):
    return norm_call(c).partition("-")[0]


def fmt_bytes(n):
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} kB" if n < MB else f"{n / MB:.2f} MB"


def fmt_s(s):
    if s is None:
        return "unknown"
    s = int(round(s))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d} min"


ACTIVE_STATES = ("offering", "confirm", "sending")


class SendJob:
    def __init__(self, jid, dest, path, name, raw, stored, offer, now, cfg):
        self.id, self.dest, self.path, self.name = jid, dest, path, name
        self.raw, self.raw_size, self.stored_bytes, self.offer = raw, len(raw), stored, offer
        self.tid, self.block, self.nblocks = offer.tid, offer.block, offer.nblocks
        self.state, self.detail = "offering", "waiting for the other station to accept"
        self.t_create, self.t_active, self.t_end = now, None, None
        self.next_offer = now
        self.have = bytearray((self.nblocks + 7) // 8)
        self.sent_once = bytearray((self.nblocks + 7) // 8)
        self.cum = self.have_count = 0
        self.confirmed_bytes = self.resume_bytes = 0
        self.frames_sent = self.retx = self.rounds = self.lost_in_rounds = self.timeouts = self.timeouts_total = 0
        self.round = None                # dict(t0, blocks, poll, bytes0) while a report is awaited
        self.poll_id = 0
        self.deadline = 0.0
        self.n_round = cfg.round_start
        self.loss_ema = 0.0
        self.gp_bps = self.gp_init = self.last_round_s = self.per_block_s = None
        self.link = {}                   # latest mode / rate / sinr seen
        self.paused_s, self.confirm_since = 0.0, None
        self.confirmed_ok = False
        self.confirm_ceiling = cfg.limit_s
        self.warn = None                 # dict while state == "confirm"
        self.samples = []                # measurement rows, one per completed round
        self.events = []

    # --- block bookkeeping
    def has(self, i):
        return bool(self.have[i >> 3] >> (i & 7) & 1)

    def add(self, i):
        if 0 <= i < self.nblocks and not self.has(i):
            self.have[i >> 3] |= 1 << (i & 7)
            self.have_count += 1
            self.confirmed_bytes += self.block_len(i)
            return True
        return False

    def block_len(self, i):
        return self.block if i < self.nblocks - 1 else self.stored_bytes_len - (self.nblocks - 1) * self.block

    @property
    def stored_bytes_len(self):
        return len(self.stored_bytes)

    def missing(self, limit):
        out, i = [], self.cum
        while i < self.nblocks and len(out) < limit:
            if not self.has(i):
                out.append(i)
            i += 1
        return out

    @property
    def active(self):
        return self.state in ACTIVE_STATES

    def elapsed(self, now):
        if self.t_active is None:
            return 0.0
        end = self.t_end if self.t_end is not None else now
        paused = self.paused_s + (now - self.confirm_since if self.confirm_since is not None and self.t_end is None else 0.0)
        return max(0.0, end - self.t_active - paused)

    def goodput(self):
        return self.gp_bps if self.gp_bps else self.gp_init

    def remaining_s(self):
        gp = self.goodput()
        if not gp:
            return None
        return (self.stored_bytes_len - self.confirmed_bytes) * 8.0 / gp

    def estimate_total_s(self, now):
        r = self.remaining_s()
        return None if r is None else self.elapsed(now) + r


class RxTransfer:
    def __init__(self, src, offer, partial, now):
        self.src, self.offer, self.partial = src, offer, partial
        self.tid = offer.tid
        self.t_start = self.last_rx = now
        self.last_report = 0.0
        self.last_report_poll = -1
        self.poll_seen = 0
        self.dups = self.bad = self.blocks = 0
        self.gap_ema = 0.0
        self.state, self.detail = "receiving", ""
        self.start_bytes = None


class Node:
    HEADERS = P.UI_HEADER + P.DATA_HEADER      # bytes around a block in one frame (the native profile has no AX.25 header)

    def __init__(self, call, quarantine, send_frame, clock=time.monotonic, rx_info=None, config=None, on_event=None, rng=None, tnc_max_frame=None):
        self.call, self.quarantine, self._send, self.clock = norm_call(call), quarantine, send_frame, clock
        self.rx_info = rx_info or (lambda: None)
        self.tnc_max_frame = tnc_max_frame or (lambda: None)     # SETHARDWARE QUERY_LIMITS: largest frame in bytes, None if the TNC cannot tell
        self.cfg = config or Config()
        self.on_event = on_event
        self.rng = rng or random.Random()
        self.lock = threading.RLock()
        self.events = deque(maxlen=500)
        self.jobs = OrderedDict()                # tid -> SendJob (recent history kept, at most 50)
        self.pending = OrderedDict()             # offer id -> dict(offer, src, t, resend)
        self.active_rx = OrderedDict()           # (src, tid) -> RxTransfer
        self.done_rx = OrderedDict()             # (src, tid) -> (flags, t_last_answer), bounded
        self.finished_rx = deque(maxlen=50)      # dict summaries for the UI
        self._next_job = 1
        self._last_abort_reply = -1e9
        self.counters = dict(rx_frames=0, rx_pmft=0, rx_bad=0, rx_foreign=0, tx_frames=0, dup_blocks=0)

    # ------------------------------------------------------------------ helpers
    def block_size(self, dest=None):
        """Payload bytes per DATA frame for a new transfer: cfg.block, or in the max-rate profile the largest frame the TNC accepts minus
        the headers (UI header 16 + DATA header 11), clamped to P.MIN_BLOCK..P.MAX_BLOCK; cfg.block when the TNC does not say."""
        if self.cfg.max_rate:
            try:
                mf = self.tnc_max_frame()
            except Exception:
                mf = None
            if mf:
                return max(P.MIN_BLOCK, min(P.MAX_BLOCK, int(mf) - P.UI_HEADER - P.DATA_HEADER))
        return self.cfg.block

    def _now(self):
        return self.clock()

    def _ev(self, kind, **kw):
        e = dict(t=time.time(), kind=kind, **kw)
        self.events.append(e)
        if self.on_event:
            try:
                self.on_event(e)
            except Exception:
                pass

    def _tx(self, dest, info):
        self.counters["tx_frames"] += 1
        self._send(ax25.ui(dest, self.call, info, pid=P.PID))

    def _rxfields(self):
        try:
            i = self.rx_info() or {}
        except Exception:
            i = {}
        return (int(i.get("sinr_code", P.UNKNOWN)) & 255, _u8(i.get("mode")), _u8(i.get("rate")))

    # ------------------------------------------------------------------ input
    def on_frame(self, frame, meta=None):
        with self.lock:
            self.counters["rx_frames"] += 1
            fr = ax25.parse(frame)
            if fr is None or fr.subtype != "UI" or fr.pid != P.PID:
                return
            if norm_call(fr.dest.text) != self.call:
                self.counters["rx_foreign"] += 1
                return
            self._on_info(norm_call(fr.src.text), bytes(frame)[fr.header_len:])

    def _on_info(self, src, info):
        """A decoded-or-not pmft message from `src` (the info field of a UI frame, or a native message)."""
        with self.lock:
            msg = P.decode(info)
            if msg is None:
                self.counters["rx_bad"] += 1
                return
            self.counters["rx_pmft"] += 1
            t, m = msg
            now = self._now()
            if t == P.OFFER:
                self._rx_offer(src, m, now)
            elif t == P.DATA:
                self._rx_data(src, m, now)
            elif t == P.POLL:
                self._rx_poll(src, m, now)
            elif t in (P.REPORT, P.ACCEPT):
                self._tx_report_in(src, t, m, now)
            elif t == P.REJECT:
                self._tx_reject_in(src, m, now)
            elif t == P.ABORT:
                self._abort_in(src, m, now)

    # ================================================================== receiver
    def _offer_id(self, src, tid):
        return f"{src}/{tid:08x}"

    def _rx_offer(self, src, o, now):
        key = (src, o.tid)
        oid = self._offer_id(src, o.tid)
        if key in self.active_rx:                       # ACCEPT was lost: answer again
            self._send_accept(self.active_rx[key])
            return
        if key in self.done_rx:
            self._answer_done(src, o.tid, now)
            return
        if oid in self.pending:
            self.pending[oid]["t"] = now
            return
        if len(self.pending) >= self.cfg.max_pending:
            return                                       # silently ignored: bounded memory, the sender retries
        bad = self.quarantine.check_offer(o)
        if bad:
            self._tx(src, P.encode_reject(o.tid, bad[0], bad[1]))
            self._ev("offer_refused", src=src, name=o.name, reason=bad[1])
            return
        if len(self.active_rx) >= self.cfg.max_active:
            self._tx(src, P.encode_reject(o.tid, P.BUSY))
            return
        self.pending[oid] = dict(id=oid, offer=o, src=src, t=now, t0=now, name=sanitize_name(o.name))
        self._ev("offer", id=oid, src=src, name=o.name, safe_name=self.pending[oid]["name"], size=o.size, stored=o.stored, deflate=o.deflate)
        if norm_call(src) in self.cfg.auto_accept or base_call(src) in self.cfg.auto_accept:
            self._accept_pending(oid, now, auto=True)

    def accept(self, oid):
        with self.lock:
            return self._accept_pending(oid, self._now())

    def reject(self, oid):
        with self.lock:
            p = self.pending.pop(oid, None)
            if p:
                self._tx(p["src"], P.encode_reject(p["offer"].tid, P.USER))
                self._ev("offer_rejected", id=oid)
            return bool(p)

    def _accept_pending(self, oid, now, auto=False):
        p = self.pending.pop(oid, None)
        if not p:
            return False
        o, src = p["offer"], p["src"]
        bad = self.quarantine.check_offer(o)
        if bad:
            self._tx(src, P.encode_reject(o.tid, bad[0], bad[1]))
            self._ev("offer_refused", src=src, name=o.name, reason=bad[1])
            return False
        try:
            part = self.quarantine.open_partial(o, src)
        except StoreError as e:
            self._tx(src, P.encode_reject(o.tid, e.reason, str(e)))
            return False
        a = RxTransfer(src, o, part, now)
        a.start_bytes = part.count * o.block
        self.active_rx[(src, o.tid)] = a
        self._ev("rx_start", id=oid, src=src, name=part.meta["name"], size=o.size, resumed=part.count, auto=auto)
        if part.complete:                                # everything was there already
            self._finish_rx(a, now)
        else:
            self._send_accept(a)
        return True

    def _report_for(self, a, flags=0):
        s, m, r = self._rxfields()
        return P.Report(a.tid, a.partial.cum, flags, a.poll_seen, s, m, r, a.partial.received_beyond())

    def _send_accept(self, a):
        self._tx(a.src, P.encode_accept(self._report_for(a)))

    def _send_report(self, a, now, flags=0):
        a.last_report, a.last_report_poll = now, a.poll_seen
        self._tx(a.src, P.encode_report(self._report_for(a, flags)))

    def _rx_data(self, src, d, now):
        a = self.active_rx.get((src, d.tid))
        if a is None:
            if (src, d.tid) in self.done_rx:
                self._answer_done(src, d.tid, now)
            return
        gap = now - a.last_rx
        a.gap_ema = gap if a.gap_ema == 0 else 0.8 * a.gap_ema + 0.2 * min(gap, 30.0)
        a.last_rx = now
        if d.flags & P.F_POLL:
            a.poll_seen = d.poll
        try:
            new = a.partial.write_block(d.seq, d.payload)
        except ValueError:
            a.bad += 1
            self.counters["rx_bad"] += 1
            return
        except StoreError as e:
            self._fail_rx(a, e.reason, str(e), now)
            return
        if new:
            a.blocks += 1
        else:
            a.dups += 1
            self.counters["dup_blocks"] += 1
        if a.partial.complete:
            self._finish_rx(a, now)
        elif d.flags & P.F_POLL:
            if not new and a.last_report_poll == d.poll and now - a.last_report < 1.0:
                return                       # the sender repeats the last block of a lossy round: one report is enough
            self._send_report(a, now)

    def _rx_poll(self, src, p, now):
        a = self.active_rx.get((src, p.tid))
        if a is not None:
            a.poll_seen = p.poll
            a.last_rx = now
            if a.partial.complete:
                self._finish_rx(a, now)
            else:
                self._send_report(a, now)
        elif (src, p.tid) in self.done_rx:
            self._answer_done(src, p.tid, now)
        elif now - self._last_abort_reply > 1.0:         # unknown transfer (restart?): tell the sender once per second at most
            self._last_abort_reply = now
            self._tx(src, P.encode_abort(p.tid, P.TIMEOUT))

    def _finish_rx(self, a, now):
        try:
            path = a.partial.finish()
            flags, a.state, a.detail = P.R_DONE_OK, "done", os.path.basename(path)
            self._ev("rx_done", src=a.src, name=os.path.basename(path), size=a.offer.size, seconds=now - a.t_start, dups=a.dups)
        except StoreError as e:
            flags, a.state, a.detail = P.R_DONE_FAIL, "failed", str(e)
            self._ev("rx_failed", src=a.src, name=a.offer.name, reason=str(e))
        self._send_report(a, now, flags)
        self._remember_done(a, flags, now)

    def _remember_done(self, a, flags, now):
        self.done_rx[(a.src, a.tid)] = [flags, now]
        while len(self.done_rx) > 64:
            self.done_rx.popitem(last=False)
        self.active_rx.pop((a.src, a.tid), None)
        self.finished_rx.append(dict(src=a.src, name=a.detail if a.state == "done" else a.offer.name, state=a.state,
                                     detail=a.detail, size=a.offer.size, seconds=now - a.t_start, dups=a.dups))

    def _answer_done(self, src, tid, now):
        ent = self.done_rx.get((src, tid))
        if ent and now - ent[1] >= 1.0:
            ent[1] = now
            s, m, r = self._rxfields()
            self._tx(src, P.encode_report(P.Report(tid, 0, ent[0], 0, s, m, r)))

    def _fail_rx(self, a, reason, text, now):
        self._tx(a.src, P.encode_abort(a.tid, reason))
        a.partial.discard()
        a.state, a.detail = "failed", text
        self.active_rx.pop((a.src, a.tid), None)
        self.finished_rx.append(dict(src=a.src, name=a.offer.name, state="failed", detail=text, size=a.offer.size, seconds=now - a.t_start, dups=a.dups))
        self._ev("rx_failed", src=a.src, name=a.offer.name, reason=text)

    def abort_rx(self, src, tid):
        """User aborts a running reception: the partial file is deleted."""
        with self.lock:
            a = self.active_rx.get((src, tid))
            if a:
                self._fail_rx(a, P.RECEIVER_ABORT, "aborted by the user", self._now())
            return bool(a)

    def _rx_tick(self, now):
        for oid in [k for k, p in self.pending.items() if now - p["t"] > self.cfg.pending_ttl_s]:
            self.pending.pop(oid)
            self._ev("offer_expired", id=oid)
        for key, a in list(self.active_rx.items()):
            idle = max(self.cfg.idle_report_s, 3.0 * a.gap_ema)
            if now - a.last_rx > idle and a.last_rx > a.last_report and not a.partial.complete:
                a.partial.save()
                self._send_report(a, now)
            if now - a.last_rx > self.cfg.stall_s:
                a.partial.save()
                a.partial.close()
                self.active_rx.pop(key)
                self.finished_rx.append(dict(src=a.src, name=a.offer.name, state="stalled", detail="no data; the partial file is kept for resume",
                                             size=a.offer.size, seconds=now - a.t_start, dups=a.dups))
                self._ev("rx_stalled", src=a.src, name=a.offer.name)
            elif a.partial.dirty and now - a.last_rx > 1.0:
                a.partial.save()

    # ================================================================== sender
    def send_file(self, path, dest, deflate=None, name=None):
        """Create a send job (raises ValueError with a message for unusable files). Returns the SendJob."""
        with self.lock:
            size = os.path.getsize(path)
            if size == 0:
                raise ValueError("the file is empty")
            if size > self.cfg.max_send:
                raise ValueError(f"file larger than the sender limit of {fmt_bytes(self.cfg.max_send)}")
            with open(path, "rb") as f:
                raw = f.read(size + 1)
            if len(raw) != size:
                raise ValueError("file changed while reading")
            return self._create_job(raw, os.path.basename(path), dest, deflate, int(os.path.getmtime(path)), path)

    def send_bytes(self, raw, name, dest, deflate=None, mtime=0):
        with self.lock:
            if not raw:
                raise ValueError("the file is empty")
            return self._create_job(bytes(raw), name, norm_call(dest), deflate, mtime, None)

    def _create_job(self, raw, name, dest, deflate, mtime, path):
        if not CALL_RE.match(dest):
            raise ValueError("invalid destination callsign")
        mode = self.cfg.deflate if deflate is None else ("on" if deflate else "off")
        stored, flags = raw, 0
        if mode != "off":
            c = zlib.compress(raw, 9)
            if mode == "on" or len(c) < 0.95 * len(raw):
                stored, flags = c, P.FLAG_DEFLATE
        tid = self.rng.getrandbits(32)
        while tid in self.jobs:
            tid = self.rng.getrandbits(32)
        offer = P.Offer(tid, len(raw), len(stored), self.block_size(dest), mtime, flags, zlib.crc32(raw) & 0xFFFFFFFF, hashlib.sha256(raw).digest(),
                        name[:200], self.call)
        # the name on the wire must fit: cut at the byte limit on a character boundary
        offer.name = name.encode("utf-8")[:P.MAX_NAME].decode("utf-8", "ignore")
        if offer.nblocks > P.MAX_BLOCKS:
            raise ValueError("too many blocks")
        now = self._now()
        job = SendJob(self._next_job, dest, path, offer.name, raw, stored, offer, now, self.cfg)
        self._next_job += 1
        self.jobs[tid] = job
        while len(self.jobs) > 50:
            for k, j in self.jobs.items():
                if not j.active:
                    del self.jobs[k]
                    break
            else:
                break
        self._ev("tx_created", job=job.id, dest=dest, name=job.name, size=job.raw_size, stored=len(stored), deflate=bool(flags))
        self._tx(dest, P.encode_offer(offer))
        job.next_offer = now + self.cfg.offer_retry_s
        return job

    def job(self, jid):
        for j in self.jobs.values():
            if j.id == jid or j.tid == jid:
                return j
        return None

    def abort(self, jid):
        with self.lock:
            j = self.job(jid)
            if j and j.active:
                self._tx(j.dest, P.encode_abort(j.tid, P.SENDER_ABORT))
                self._end(j, "aborted", "aborted by the user")
                return True
            return False

    def confirm(self, jid, go):
        """Answer to the long-transfer warning: True continues (asked again only if the estimate grows 50 % more), False aborts."""
        with self.lock:
            j = self.job(jid)
            if not j or j.state != "confirm":
                return False
            now = self._now()
            if go:
                j.paused_s += now - j.confirm_since
                j.confirm_since, j.warn = None, None
                j.confirmed_ok = True
                est = j.estimate_total_s(now)
                j.confirm_ceiling = max(self.cfg.limit_s, (est or 0) * 1.5)
                j.state, j.detail = "sending", "transferring"
                self._ev("tx_continue", job=j.id)
            else:
                self.abort(jid)
            return True

    def _end(self, j, state, detail):
        now = self._now()
        if j.confirm_since is not None:
            j.paused_s += now - j.confirm_since
            j.confirm_since = None
        j.state, j.detail, j.t_end = state, detail, now
        j.round = None
        j.warn = None
        if j.t_active is None:
            j.t_active = j.t_end = now
        self._sample(j, now, "end")
        self._ev("tx_end", job=j.id, state=state, detail=detail, seconds=j.elapsed(now), size=j.raw_size)

    def _sample(self, j, now, what):
        if len(j.samples) < 200000:
            link = j.link
            j.samples.append(dict(t=j.elapsed(now), what=what, cum=j.cum, have=j.have_count, confirmed_bytes=j.confirmed_bytes,
                                  frames=j.frames_sent, retx=j.retx, rounds=j.rounds, n_round=j.n_round, goodput_bps=j.goodput(),
                                  mode=link.get("mode"), rate=link.get("rate"), sinr_db=link.get("sinr_db")))

    # --- incoming messages for sender jobs
    def _job_for(self, src, tid):
        j = self.jobs.get(tid)
        return j if j and j.dest == src and j.active else None

    def _tx_reject_in(self, src, m, now):
        j = self._job_for(src, m.tid)
        if j:
            self._end(j, "rejected", P.REASON_TEXT.get(m.reason, "rejected") + (f" ({m.text})" if m.text else ""))

    def _abort_in(self, src, m, now):
        j = self._job_for(src, m.tid)
        if j:
            self._end(j, "aborted", "aborted by the other station: " + P.REASON_TEXT.get(m.reason, str(m.reason)))
            return
        a = self.active_rx.get((src, m.tid))
        if a:
            a.partial.discard()
            self.active_rx.pop((src, m.tid))
            a.state = "aborted"
            self.finished_rx.append(dict(src=src, name=a.offer.name, state="aborted", detail="aborted by the sender", size=a.offer.size,
                                         seconds=now - a.t_start, dups=a.dups))
            self._ev("rx_aborted", src=src, name=a.offer.name)
        p = self.pending.pop(self._offer_id(src, m.tid), None)
        if p:
            self._ev("offer_withdrawn", id=p["id"])

    def _absorb(self, j, rep):
        if rep.cum > j.nblocks:
            return False
        i = j.cum
        while i < rep.cum:
            j.add(i)
            i += 1
        for b in rep.received:
            j.add(b)
        while j.cum < j.nblocks and j.has(j.cum):
            j.cum += 1
        return True

    def _note_link(self, j, rep):
        d = {}
        if rep.mode != P.UNKNOWN:
            d["mode"] = rep.mode
        if rep.rate != P.UNKNOWN:
            d["rate"] = rep.rate
        if rep.sinr != P.UNKNOWN:
            d["sinr_db"] = rep.sinr / 4.0 - 10.0
        j.link.update(d)

    def _tx_report_in(self, src, t, rep, now):
        j = self._job_for(src, rep.tid)
        if j is None:
            return
        if t == P.ACCEPT:
            if j.state != "offering":
                return
            if not self._absorb(j, rep):
                return
            j.resume_bytes = j.confirmed_bytes
            j.t_active = now
            self._note_link(j, rep)
            self._link_estimate(j)
            j.state, j.detail = "sending", "transferring"
            self._ev("tx_accepted", job=j.id, resumed=j.have_count, estimate_s=j.estimate_total_s(now))
            self._maybe_warn(j, now)
            return
        if j.state == "offering" and not rep.flags & (P.R_DONE_OK | P.R_DONE_FAIL):
            return
        if rep.flags & P.R_DONE_OK:
            self._absorb(j, P.Report(rep.tid, j.nblocks))
            self._note_link(j, rep)
            self._end(j, "done", "transfer complete and verified")
            return
        if rep.flags & P.R_DONE_FAIL:
            self._end(j, "failed", "the receiver found a checksum mismatch and discarded the file")
            return
        if not self._absorb(j, rep):
            return
        self._note_link(j, rep)
        j.timeouts = 0
        r = j.round
        if r is not None and rep.ack_poll == r["poll"]:
            self._close_round(j, r, now)
            self._maybe_warn(j, now)

    def rate_hint(self, mode=None, rate=None):
        """Goodput estimate in bit/s from the TNC's mode and rate (own QUERY_RX unless given), else cfg.assumed_bps, else None."""
        if mode is None or rate is None:
            try:
                info = self.rx_info() or {}
            except Exception:
                info = {}
            mode, rate = info.get("mode"), info.get("rate")
        g = None
        if isinstance(mode, int) and isinstance(rate, int):
            blk = self.block_size()
            g = linkrate.block_goodput_bps(mode, rate, blk, self.HEADERS + blk)
        return g * self.cfg.efficiency if g else self.cfg.assumed_bps

    def _link_estimate(self, j):
        """First goodput estimate: mode and rate of the OTHER station's report (it heard our offer, so this is our transmit direction),
        else our own QUERY_RX, else assumed_bps, else none (measured from the first rounds)."""
        info = {}
        try:
            info = self.rx_info() or {}
        except Exception:
            pass
        if info.get("sinr_db") is not None:
            j.link.setdefault("sinr_db", info["sinr_db"])
        g = self.rate_hint(j.link.get("mode"), j.link.get("rate")) if "mode" in j.link and "rate" in j.link else self.rate_hint()
        if g:
            j.gp_init = g
        for k in ("mode", "rate"):
            if info.get(k) is not None:
                j.link.setdefault(k, info[k])

    def _close_round(self, j, r, now):
        dur = max(1e-3, now - r["t0"])
        lost = sum(1 for b in r["blocks"] if not j.has(b))
        j.rounds += 1
        j.lost_in_rounds += lost
        if r["blocks"]:
            j.loss_ema = 0.6 * j.loss_ema + 0.4 * lost / len(r["blocks"])
        j.round = None
        new_bytes = j.confirmed_bytes - j.resume_bytes
        el = j.elapsed(now)
        if el > 0 and new_bytes > 0:
            sample = new_bytes * 8.0 / el
            j.gp_bps = sample
        j.last_round_s = dur
        if not r.get("retried"):             # a round that needed a timeout says nothing about the speed
            pb = dur / max(1, len(r["blocks"]))
            j.per_block_s = pb if j.per_block_s is None else 0.5 * (j.per_block_s + pb)
        n = j.n_round
        if lost == 0:
            n = min(self.cfg.round_max, n * 2)
        elif lost > 0.2 * max(1, len(r["blocks"])):
            n = max(self.cfg.round_min, int(n * 0.7))
        gp = j.goodput()
        if gp:
            n = min(n, max(self.cfg.round_min, int(gp * self.cfg.round_target_s / (8.0 * j.block))))
        j.n_round = max(1, n)
        self._sample(j, now, "round")

    def _maybe_warn(self, j, now):
        if j.state != "sending":
            return
        est = j.estimate_total_s(now)
        if est is None or est <= j.confirm_ceiling or (j.rounds < 1 and j.gp_bps is None and j.gp_init is None):
            return
        j.state, j.detail, j.confirm_since = "confirm", "waiting for your decision (long transfer)", now
        j.warn = dict(estimate_s=est, remaining_s=j.remaining_s(), limit_s=self.cfg.limit_s, goodput_bps=j.goodput())
        self._ev("tx_warning", job=j.id, estimate_s=est, limit_s=self.cfg.limit_s)

    # --- sender timers and rounds
    def _round_timeout(self, j):
        if j.per_block_s:                    # from rounds without timeouts only: a stalled link must not stretch the timer
            t = 1.5 * j.per_block_s * j.n_round + 2.0
        elif j.gp_init:
            t = 2.0 * j.n_round * j.block * 8.0 / j.gp_init + 3.0
        else:
            t = self.cfg.first_timeout_s
        return max(3.0, min(120.0, t))

    def _send_round(self, j, now):
        blocks = j.missing(j.n_round)
        j.poll_id = j.poll_id % 255 + 1
        if not blocks:
            self._tx(j.dest, P.encode_poll(j.tid, j.poll_id))
            j.round = dict(t0=now, blocks=[], poll=j.poll_id)
        else:
            raw = j.stored_bytes
            for k, b in enumerate(blocks):
                last = k == len(blocks) - 1
                self._tx(j.dest, P.encode_data(j.tid, b, raw[b * j.block:(b + 1) * j.block], last, j.poll_id if last else 0))
                j.frames_sent += 1
                if last and j.loss_ema > 0.08:               # lossy link: repeat the poll block so that one loss does not cost a timeout
                    self._tx(j.dest, P.encode_data(j.tid, b, raw[b * j.block:(b + 1) * j.block], True, j.poll_id))
                    j.frames_sent += 1
                    j.retx += 1
                if j.sent_once[b >> 3] >> (b & 7) & 1:
                    j.retx += 1
                else:
                    j.sent_once[b >> 3] |= 1 << (b & 7)
            j.round = dict(t0=now, blocks=blocks, poll=j.poll_id)
        j.deadline = now + self._round_timeout(j)

    def _tx_tick(self, now):
        for j in list(self.jobs.values()):
            if not j.active:
                continue
            if j.state == "offering":
                if now - j.t_create > self.cfg.offer_timeout_s:
                    self._end(j, "failed", "no answer from the other station")
                elif now >= j.next_offer:
                    self._tx(j.dest, P.encode_offer(j.offer))
                    j.next_offer = now + self.cfg.offer_retry_s
            elif j.state == "confirm":
                if now - j.confirm_since > self.cfg.confirm_timeout_s:
                    self.abort(j.id)
            elif j.state == "sending":
                self._tick_sending(j, now)

    def _tick_sending(self, j, now):
        """The sender's work in state "sending" (rounds with a poll and a report; the native profile overrides it)."""
        if j.round is None:
            self._send_round(j, now)
        elif now >= j.deadline:
            j.timeouts += 1
            j.timeouts_total += 1
            if j.timeouts > self.cfg.max_timeouts:
                self._end(j, "failed", "link lost: no report from the other station (resend the file to resume)")
                return
            j.round["retried"] = True
            self._tx(j.dest, P.encode_poll(j.tid, j.round["poll"]))
            j.deadline = now + self._round_timeout(j) * min(1.0 + 0.25 * j.timeouts, 2.0)
            j.n_round = max(self.cfg.round_min, j.n_round // 2)
            self._ev("tx_timeout", job=j.id, n=j.timeouts)

    def tick(self):
        with self.lock:
            now = self._now()
            self._rx_tick(now)
            self._tx_tick(now)

    # ================================================================== status
    def job_info(self, j, now=None):
        now = self._now() if now is None else now
        gp = j.goodput()
        est = j.estimate_total_s(now) if j.active else None
        return dict(id=j.id, kind="send", dest=j.dest, name=j.name, size=j.raw_size, stored=j.stored_bytes_len, deflate=j.offer.deflate,
                    state=j.state, detail=j.detail, progress=j.confirmed_bytes / max(1, j.stored_bytes_len), done_bytes=j.confirmed_bytes,
                    elapsed_s=j.elapsed(now), remaining_s=j.remaining_s() if j.active else 0.0, estimate_s=est, goodput_bps=gp,
                    measured=j.gp_bps is not None, frames=j.frames_sent, retx=j.retx, rounds=j.rounds, mode=j.link.get("mode"),
                    rate=j.link.get("rate"), sinr_db=j.link.get("sinr_db"), warn=j.warn, limit_s=self.cfg.limit_s, tid=f"{j.tid:08x}")

    def snapshot(self):
        with self.lock:
            now = self._now()
            rx = []
            for a in self.active_rx.values():
                n = a.offer.nblocks
                el = max(1e-3, now - a.t_start)
                got = (a.partial.count * a.offer.block - (a.start_bytes or 0))
                rx.append(dict(id=self._offer_id(a.src, a.tid), kind="receive", src=a.src, name=a.partial.meta["name"], size=a.offer.size,
                               state=a.state, progress=a.partial.count / n, elapsed_s=el, goodput_bps=max(0, got) * 8.0 / el, dups=a.dups,
                               blocks=a.partial.count, nblocks=n, tid=f"{a.tid:08x}"))
            return dict(call=self.call, now=time.time(), limit_s=self.cfg.limit_s, jobs=[self.job_info(j, now) for j in reversed(self.jobs.values())],
                        offers=[dict(id=p["id"], src=p["src"], name=p["name"], orig_name=p["offer"].name, size=p["offer"].size,
                                     stored=p["offer"].stored, deflate=p["offer"].deflate, age_s=now - p["t0"]) for p in self.pending.values()],
                        receiving=rx, finished=list(self.finished_rx)[::-1], files=self.quarantine.list_files(), hint_bps=self.rate_hint(),
                        counters=dict(self.counters), events=list(self.events)[-30:], auto_accept=sorted(self.cfg.auto_accept))


def _u8(v):
    return v if isinstance(v, int) and 0 <= v < 255 else P.UNKNOWN
