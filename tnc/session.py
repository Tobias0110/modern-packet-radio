# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Session layer of the ARDOP-style host profile (task 0049, docs/native-interface.md section 5a, docs/ardop-profile.md): connect / disconnect, an ordered
byte stream over reliable session items (kind 2, layout in tnc.session_wire), FEC broadcast, ping. Pure logic, no sockets and no asyncio: `tnc.ardop_host`
gives it the commands of the host and writes what it emits. **Every method must run in the link's worker thread** (the one that also calls
link.poll; the done callbacks of the link only append to a queue that `tick` drains).

    s = Session(link, emit, deliver)       emit(line): notification for the command port ("NEWSTATE ISS", "CONNECTED OE3BBB 2000", ...), deliver(tag, data): d: frame
    s.on_rx(data, meta)                    every kind-2 item and every broadcast native message the poller got (meta as tnc.radiolink.poll)
    s.tick()                               after every link.poll(): results of the link, timers (connect wait, idle time-out), heard pings, BUFFER
    s.arqcall(target, count) / s.disconnect() / s.abort() / s.write(data) / s.purge() / s.restore() / s.fecsend(on) / s.ping(target, count) / s.send_id()

States (ARDOP names): DISC, ISS, IRS, FECSend. There is no turnover: both ends may send at any time (the radio link is acknowledged per burst), so the caller starts as
ISS and the called station as IRS, and a station that has data to send is ISS, one that received data with nothing to send is IRS. Rules (docs/native-interface.md 5a):
* the radio ACK is the acknowledgement of a DATA item; no extra exchange on the data path. Items to one station keep their order (a failed item is re-queued at the
  front), but a partially delivered burst can bring DATA 5 before DATA 4: the receiver holds out-of-order items (window 4096) and delivers in order; an item below the
  next expected number is a duplicate (the radio ACK was lost, the sender repeated it) and is dropped.
* a DATA item that fails (all radio retries of an exchange used, `PROBE_AFTER` exchanges in a row) does NOT go on as full bursts into a link that may be dead (task 0052 item 5):
  the session pauses (the other queued items are taken back, host bytes wait in `buf`) and sends a header-only probe (`link.ping`, one try, about 90 ms) about once a second;
  the held items are repeated, in order, when a probe is answered, one exchange each time; no answered probe for `link_lost_s` (default 20 s) or `MAX_TRANSMISSIONS` (16)
  exchanges of one item used = link lost: DISCONNECTED; a DISCONNECT is tried once more without ACK. `probe_after` = 0 gives the old behaviour (16 radio transmissions as full bursts).
* the host's bytes go out at once in items of up to `_item_payload` bytes (no Nagle): `max_frame - 4` in a fixed mode, the burst-filling size of `tnc.fillplan` in automatic mode; at most DEPTH bursts' worth of items are in the link's queue at a time so that the
  buffer stays purgeable (PURGEBUFFER takes back the newest queued items and the sequence numbers go back with them).
* DISCONNECT (host command) first lets all data go out and ends the session when the DISCONNECT item is delivered (or failed); the receiver delivers all data below its
  `seq` before it reports DISCONNECTED. ABORT: no wait.
* idle time-out (ARQTIMEOUT, default 120 s): no DATA in either direction for that long ends the session on this side (DISCONNECT tried once, DISCONNECTED).
"""
import math
import random
from collections import deque

from sounder import frame_v1 as F

from . import callsign as cs
from . import fillplan, pack
from . import session_wire as W
from .ratestart import HEADER_OFFSET_DB

DEPTH = 3                                  # DATA bytes in the link's queue, in max_burst_bytes
DATA_RETRIES = 15                          # max_retries of a DATA item without the probe fallback (probe_after = 0): 16 radio transmissions in all, each exchange makes up to 3 radio retries of the missing codewords first (tnc.radio_ack);
                                           # 3 (the native default) lost a 1 MB stream at 10 % codeword PER in about every second run (analysis/results/ardop_0049)
EXCHANGE_TX = 4                            # radio transmissions of one exchange at most: the burst and 3 retries of the missing codewords (tnc.radio_ack retry_max)
PROBE_AFTER = 3                            # failed exchanges of a DATA item (full bursts, each with its radio retries) before the session switches to probes (analysis/results/ping_fallback_0052)
PROBE_INTERVAL_S = 1.0                     # one header-only probe (a channel access with listen-before-talk like any burst) about every second while paused
LINK_LOST_S = 20.0                         # no probe answered for this long (counted from the end of the failed exchanges / the last answered probe) = link lost; the ARDOP spec has no command for it: server flag --link-lost-s
MAX_TRANSMISSIONS = 16                     # exchanges of one DATA item (the first one and the repeats after answered probes) at most
CONNECT_WAIT_S = 1.5                       # default of Session.connect_wait_s (task 0053 item 1a, was 4 s): after the CONNECT_REQ was acknowledged on the radio, wait this long for CONNECT_ACK before the next attempt;
                                           # a request without radio ACK ends its attempt at once. Server flag --connect-wait-s; an unanswered ARQCALL with count 10 (Pat) now ends after about 15 s instead of 40 s
REORDER_WINDOW = 4096
TOP_MODE = (10, 0)                         # plan of the DATA item size for a peer the link knows nothing about yet: 64-QAM 5/6 at 28.3 ksym/s (byte-capped, like every 28.3 ksym/s mode)
DEFAULT_ARQ_TIMEOUT_S = 120
QUALITY_LOW_DB, QUALITY_HIGH_DB = 3.0, 15.0     # header Es/N0 of quality 30 (header PER about 10 %) and of quality 100 (PER below 1e-5): see docs/ardop-profile.md
BW_3K_DB = 10 * math.log10(F.BASE_RATE / 3000.0)   # Es/N0 of the header (noise bandwidth = symbol rate) to SNR in 3 kHz: + 3.7 dB


class SessionError(Exception):
    """A request that the current state does not allow (the host layer answers FAULT with this text)."""


def ping_numbers(snr34_db):
    """(S:N in dB relative to 3 kHz, quality 30..100) of a header-only ping from the SNR in 34 kHz that the radio layer derived from the header SINR.
    S:N: the header's Es/N0 plus 10 log10(7075 / 3000), integer, 21 = 'above 20 dB' as in the spec. Quality: our own mapping (the spec gives only the range):
    linear in the header Es/N0 from 30 at 3 dB to 100 at 15 dB."""
    es = snr34_db + HEADER_OFFSET_DB
    q = 30 + 70 * (es - QUALITY_LOW_DB) / (QUALITY_HIGH_DB - QUALITY_LOW_DB)
    return min(21, round(es + BW_3K_DB)), int(min(100, max(30, round(q))))


class Conn:
    """One ARQ session as seen from this station."""

    def __init__(self, sid, role, local, remote, now):
        self.sid, self.role, self.local, self.remote = sid, role, local, remote
        self.remote_key = cs.address(remote)          # the partner's full call: next hop, and the source of its items (task 0093; was the base)
        self.connected, self.closing, self.disc_sent = False, False, False
        self.tx_seq = self.rx_next = 0
        self.buf = bytearray()                 # host bytes not yet handed to the link
        self.sent = {}                         # seq -> (handle, payload) of the DATA items in the link and not yet delivered, in sequence order
        self.inflight = 0                      # their payload bytes
        self.hold = {}                         # out-of-order DATA: seq -> payload
        self.disc_seq = None                   # DISCONNECT received: deliver everything below this, then end
        self.last_act = now
        self.probing, self.resumed, self.ref, self.next_probe = False, False, 0.0, 0.0     # probe fallback: paused, repeated since the last answer, time of the last evidence of life, next probe
        self.probe_pending, self.probe_handle, self.disc_handle = False, None, None
        self.xmit = {}                         # seq -> exchanges used by that DATA item
        self.attempts, self.deadline, self.req_pending, self.req_handle = 0, None, False, None


class Session:
    def __init__(self, link, emit, deliver, rng=None):
        self.link, self.emit, self.deliver, self.rng = link, emit, deliver, rng or random.Random()
        self.state, self.proto = "DISC", "ARQ"
        self.listen, self.ping_ack, self.monitor, self.fec_id, self.grid = True, True, True, True, ""
        self.probe_after, self.link_lost_s = PROBE_AFTER, LINK_LOST_S      # probe fallback (0 = off) and the link-lost time (s)
        self.connect_wait_s = CONNECT_WAIT_S                               # wait for CONNECT_ACK after the radio ACK of the CONNECT_REQ, per attempt (s)
        self.arq_timeout, self.bw, self.bw_text = DEFAULT_ARQ_TIMEOUT_S, "2000", "2000MAX"      # bw: the number CONNECTED reports (nominal, see docs/ardop-profile.md)
        self.conn = None
        self.fec_buf, self.fec_inflight, self.fec_active, self._fec_handles = bytearray(), 0, False, {}
        self.purged = b""
        self._results = deque()                # done callbacks of the link: (kind, tag, ItemResult)
        self._last_buf = 0                     # BUFFER is announced when it changes from 0
        self._ping = None                      # (target, count) while an explicit ping is out
        self.last_ack_t = 0.0                  # link time at which the radio ACK of the latest DATA item ended (goodput measurements)
        self._fec_src = None
        self.stats = dict(connects=0, accepted=0, rejected=0, ignored=0, data_tx=0, data_rx=0, dup=0, reordered=0, bad_items=0, lost=0, timeouts=0, pings=0,
                          pings_heard=0, probes=0, probes_answered=0, resumes=0, fec_rx=0, fec_tx=0)
        link.ping_policy = self._ping_policy

    # ------------------------------------------------------------ helpers
    def _now(self):
        return self.link.now()

    def _set_state(self, s):
        if s != self.state:
            self.state = s
            self.emit(f"NEWSTATE {s}")

    def _ping_policy(self):
        """(hear, answer) for explicit pings: LISTEN and ENABLEPINGACK in DISC as in ARDOP; in a connected session the partner's probes (task 0052 item 5) are always answered."""
        if self.conn is not None and self.conn.connected:
            return True, True
        return self.listen and self.state == "DISC", self.ping_ack

    def next_deadline(self):
        """Time of the next timer of the session (connect wait, probe, link-lost time), None if there is none: for drivers that jump from event to event."""
        c = self.conn
        if c is None:
            return None
        if not c.connected:
            return c.deadline
        if c.probing:
            return min(c.ref + self.link_lost_s, float("inf") if c.probe_pending else c.next_probe)
        return None

    def _primary(self):
        return self.link.local_calls[0]

    def _send(self, c, item, reliable=True, max_retries=0, done=None, local=None):
        return self.link.send_native(c.remote_key if c else "", item, reliable=reliable, max_retries=max_retries, done=done,
                                     source=local or (c.local if c else self._primary()), kind=pack.KIND_SESSION)

    def _cb(self, kind, tag):
        return lambda r: self._results.append((kind, tag, r))

    def buffer_bytes(self):
        """BUFFER: bytes the host gave us that are not yet acknowledged (queued here, in the link's queue and in flight)."""
        c = self.conn
        n = len(self.fec_buf) + self.fec_inflight
        return n + (len(c.buf) + c.inflight if c and c.connected else 0)

    # ------------------------------------------------------------ host requests
    def arqcall(self, target, count):
        if self.proto != "ARQ" or self.state != "DISC" or self.conn is not None:
            raise SessionError(f"Not from state {self.state}")
        base, ssid = cs.parse(target)
        me = self._primary()
        c = self.conn = Conn(self.rng.randrange(1, 256), "caller", me, cs.format_call(base, ssid), self._now())
        c.attempts = count
        self.stats["connects"] += 1
        self._set_state("ISS")
        self._request(c)

    def _request(self, c):
        """Next CONNECT_REQ attempt (or give up)."""
        if c.attempts <= 0:
            return self._end(c, f"STATUS CONNECT TO {c.remote} FAILED!")
        c.attempts -= 1
        c.req_pending, c.deadline = True, None
        c.req_handle = self._send(c, W.connect_req(c.sid), done=self._cb("req", c.sid))

    def disconnect(self):
        c = self.conn
        if c is None or not c.connected or c.closing:
            return                                 # "If not connected the command is ignored"
        c.closing = True
        self._pump()

    def abort(self):
        c = self.conn
        if self.fec_active or self.state == "FECSend":
            self._fec_stop(purge=True)
        if c is not None:
            if c.connected:
                self._best_effort_disc(c)
            self._end(c, None)

    def write(self, data):
        """Host data (D: frame). ARQ: queued on the session, goes out at once. FEC: queued, sent while FECSend."""
        if self.proto == "FEC":
            self.fec_buf += data
            if self.state == "FECSend":
                self._pump_fec()
            return
        c = self.conn
        if c is None or not c.connected or c.closing:
            raise SessionError("Not connected")
        c.buf += data
        if self.state != "ISS":
            self._set_state("ISS")
        self._pump()

    def purge(self):
        """PURGEBUFFER / DATATOSEND 0: drop the bytes not yet sent and take back the newest queued items; RESTOREBUFFER gives them back."""
        got = b""
        c = self.conn
        if self.proto == "FEC" or self.state == "FECSend":
            got = bytes(self.fec_buf)
            self.fec_buf.clear()
        elif c is not None and c.connected:
            tail = []
            for seq in reversed(list(c.sent)):
                h, payload = c.sent[seq]
                if h is not None and not self.link.cancel(h):      # h None: held for the probes, not in the link
                    break                          # already in a burst: stays (and the ones before it)
                del c.sent[seq]
                c.inflight -= len(payload)
                c.tx_seq = seq
                tail.append(payload)
            got = b"".join(reversed(tail)) + bytes(c.buf)
            c.buf.clear()
        self.purged = got + self.purged if got else self.purged

    def restore(self):
        data, self.purged = self.purged, b""
        if not data:
            return
        c = self.conn
        if self.proto == "FEC":
            self.fec_buf[:0] = data
            if self.state == "FECSend":
                self._pump_fec()
        elif c is not None and c.connected and not c.closing:
            c.buf[:0] = data
            self._pump()

    def fecsend(self, on):
        if not on:
            if self.state == "FECSend" or self.fec_active:
                self._fec_stop(purge=True)
            return
        if self.proto != "FEC" or self.state != "DISC":
            raise SessionError(f"Not from state {self.state}" if self.proto == "FEC" else "Not in FEC protocol mode")
        self.fec_active = True
        self._set_state("FECSend")
        if self.fec_id:
            self.send_id(force=True)
        self._pump_fec()

    def send_id(self, force=False):
        if not force and self.state != "DISC":
            raise SessionError(f"Not from state {self.state}")
        text = self._primary() + (f" {self.grid}" if self.grid else "")
        self._send(None, W.ident(text), reliable=False)

    def ping(self, target, count):
        if self.state != "DISC" or self.conn is not None:
            raise SessionError(f"Not from state {self.state}")
        if self._ping is not None:
            raise SessionError("PING already in progress")
        cs.parse(target)                           # syntax check (ValueError)
        self._ping = (target, count)
        self.stats["pings"] += 1
        self.link.ping(cs.address(target), count, self._cb("ping", target))     # the full call is the address (task 0093)

    # ------------------------------------------------------------ session ends
    def _best_effort_disc(self, c):
        try:
            self._send(c, W.disconnect(c.sid, c.tx_seq, immediate=True), reliable=False)
        except ValueError:
            pass

    def _end(self, c, status):
        """Close session `c` on this side: STATUS (if any), buffers dropped, DISCONNECTED, state DISC."""
        if self.conn is not c:
            return
        for h, _ in list(c.sent.values()):
            if h is not None:
                self.link.cancel(h)
        if c.probe_handle is not None:
            self.link.cancel(c.probe_handle)
        if c.req_handle is not None and not c.connected:
            self.link.cancel(c.req_handle)                 # a CONNECT_REQ still queued must not go out after ABORT
        self.conn = None
        if self._last_buf:                                 # task 0052 (Pat): BUFFER 0 BEFORE the end, Pat waits 30 s for it when the TNC ends a session with data unflushed
            self._last_buf = 0
            self.emit("BUFFER 0")
        if status:
            self.emit(status)
        self._set_state("DISC")
        self.emit("DISCONNECTED")

    def _lost(self, c, why):
        self.stats["lost"] += 1
        if c.connected:
            self._best_effort_disc(c)
        self._end(c, f"STATUS {why}")

    # ------------------------------------------------------------ DATA path
    def _pump(self):
        c = self.conn
        if c is None or not c.connected or c.probing:
            return
        limit, maxp = DEPTH * self.link.max_burst_bytes, self._item_payload(c)
        while c.buf and c.inflight < limit:
            payload = bytes(c.buf[:maxp])
            del c.buf[:len(payload)]
            seq = c.tx_seq
            c.tx_seq = (c.tx_seq + 1) % W.SEQ_MOD
            h = self._send(c, W.data(c.sid, seq, payload), max_retries=self._data_retries(), done=self._cb("data", (c.sid, seq)))
            c.sent[seq] = (h, payload)
            c.inflight += len(payload)
            c.last_act = self._now()
            self.stats["data_tx"] += 1
        if c.closing and not c.buf and not c.disc_sent:
            c.disc_sent = True
            c.disc_handle = self._send(c, W.disconnect(c.sid, c.tx_seq), max_retries=1, done=self._cb("disc", c.sid))

    def _data_retries(self):
        """max_retries of a first DATA item: `probe_after` exchanges (each the burst and its radio retries) as full bursts; 0 = no fallback, 16 radio transmissions."""
        return EXCHANGE_TX * self.probe_after - 1 if self.probe_after > 0 else DATA_RETRIES

    # ------------------------------------------------------------ probe fallback (task 0052 item 5)
    def _item_failed(self, c, seq, r):
        """A DATA item's exchanges failed. Without fallback, or with its 16 exchanges used: link lost. Else: pause, hold it (and the queued rest) for the probes."""
        ent = c.sent.get(seq)
        if ent is None:
            return
        n = c.xmit[seq] = c.xmit.get(seq, 0) + max(1, -(-(r.retries + 1) // EXCHANGE_TX))
        if self.probe_after <= 0 or n >= MAX_TRANSMISSIONS:
            return self._lost(c, "LINK LOST (no acknowledgement)")
        c.sent[seq] = (None, ent[1])
        if not c.probing:
            c.probing, c.next_probe = True, r.t_end
            if not c.resumed:
                c.ref = r.t_end
            for s2, (h, payload) in c.sent.items():                  # what is still queued must not go out as full bursts into the dead link
                if h is not None and self.link.cancel(h):
                    c.sent[s2] = (None, payload)
            if c.disc_sent and c.disc_handle is not None and self.link.cancel(c.disc_handle):
                c.disc_sent = False

    def _probe_tick(self, c, now):
        if now - c.ref > self.link_lost_s:
            return self._lost(c, "LINK LOST (no acknowledgement)")
        if not c.probe_pending and now >= c.next_probe:
            c.probe_pending, c.next_probe = True, now + PROBE_INTERVAL_S
            self.stats["probes"] += 1
            c.probe_handle = self.link.ping(c.remote_key, 1, self._cb("probe", c.sid))

    def _resume(self, c):
        """A probe was answered: repeat the held items, in order, one exchange each (a failure pauses again)."""
        c.probing, c.resumed = False, True
        self.stats["resumes"] += 1
        for seq, (h, payload) in list(c.sent.items()):
            if h is None:
                c.sent[seq] = (self._send(c, W.data(c.sid, seq, payload), max_retries=EXCHANGE_TX - 1, done=self._cb("data", (c.sid, seq))), payload)
        self._pump()

    def _item_payload(self, c):
        """Payload bytes of a full DATA item to the peer: the burst-filling size of `tnc.fillplan` (task 0052) for the mode and rate of the next burst
        to that station (the top mode while the link knows nothing about it), so that `n` full items fill one burst exactly; in a fixed mode that is
        one item of max_frame - 4 bytes, in automatic mode (max_frame 2414) 4 items of 1970 B instead of 3 of 2410 B (92 % full). Asked at every
        pump, so it follows the mode; items already queued keep their size (a short last item or a short write is cut as before)."""
        mf = self.link.max_frame
        info = self.link.peer_info(c.remote_key) if hasattr(self.link, "peer_info") else None
        mode, rate = info[:2] if info else TOP_MODE
        try:
            return fillplan.plan(mf, self.link.max_burst_bytes, self.link.max_burst_airtime_s, mode, rate, W.DATA_HEADER)[0]
        except ValueError:
            return mf - W.DATA_HEADER

    def _on_data(self, c, seq, payload):
        ahead = (seq - c.rx_next) % W.SEQ_MOD
        if ahead >= W.SEQ_MOD // 2:
            self.stats["dup"] += 1                 # below the next expected number: a repeated item
            return
        if ahead > 0:
            if ahead <= REORDER_WINDOW and seq not in c.hold:
                c.hold[seq] = payload
                self.stats["reordered"] += 1
            else:
                self.stats["dup"] += 1
            return
        self._deliver_in_order(c, payload)
        while c.rx_next in c.hold:
            self._deliver_in_order(c, c.hold.pop(c.rx_next))
        self._check_remote_disc(c)

    def _deliver_in_order(self, c, payload):
        c.rx_next = (c.rx_next + 1) % W.SEQ_MOD
        c.last_act = self._now()
        self.stats["data_rx"] += 1
        self.deliver("ARQ", payload)
        if self.state == "ISS" and not c.buf and not c.sent:
            self._set_state("IRS")

    def _check_remote_disc(self, c):
        if c.disc_seq is not None and c.rx_next == c.disc_seq:
            self._end(c, None)

    # ------------------------------------------------------------ FEC
    def _pump_fec(self):
        maxp = self.link.max_frame
        while self.fec_buf:
            chunk = bytes(self.fec_buf[:maxp])
            del self.fec_buf[:len(chunk)]
            self.fec_inflight += len(chunk)
            self.stats["fec_tx"] += 1
            key = object()
            self._fec_handles[key] = (self.link.send_native("", chunk, reliable=False, done=self._cb("fec", (key, len(chunk)))), len(chunk))
        self._fec_done_check()

    def _fec_done_check(self):
        if self.state == "FECSend" and not self.fec_buf and not self.fec_inflight:
            self.fec_active = False
            self._set_state("DISC")

    def _fec_stop(self, purge):
        if purge:
            self.fec_buf.clear()
            for key, (h, n) in list(self._fec_handles.items()):
                if self.link.cancel(h):                    # still queued: never sent
                    del self._fec_handles[key]
                    self.fec_inflight -= n
        self.fec_active = False
        if self.state == "FECSend":
            self._set_state("DISC")

    # ------------------------------------------------------------ receive
    def on_rx(self, data, meta):
        """One received kind-2 item or broadcast native message (FEC data)."""
        if meta.get("kind") != pack.KIND_SESSION:
            return self._on_fec(data, meta)
        try:
            t, sid, f = W.parse(data)
        except ValueError:
            self.stats["bad_items"] += 1
            return
        src = meta.get("source", "")
        if t == W.ID:
            if self.monitor and self.state == "DISC":
                self.deliver("IDF", f["text"].encode("ascii", "replace"))
            return
        c = self.conn
        if t == W.CONNECT_REQ:
            return self._on_connect_req(sid, f, src, meta.get("dest_hash"))
        if c is None or c.sid != sid or c.remote_key != src:
            self.stats["ignored"] += 1             # an item of a session we do not have (ended, other station): dropped
            return
        if t == W.CONNECT_ACK and c.role == "caller" and not c.connected:
            c.connected, c.last_act, c.req_pending, c.deadline = True, self._now(), False, None
            self.emit(f"TARGET {c.remote}")
            self.emit(f"CONNECTED {c.remote} {self.bw}")
            self._pump()
        elif t == W.CONNECT_REJECT and c.role == "caller" and not c.connected:
            self.stats["rejected"] += 1
            self.emit(f"REJECTEDBUSY {c.remote}")
            self._end(c, f"STATUS CONNECT TO {c.remote} REJECTED (BUSY)")
        elif t == W.DATA and c.connected:
            self._on_data(c, f["seq"], f["payload"])
        elif t == W.DISCONNECT and c.connected:
            c.disc_seq = f["seq"]
            if f["immediate"]:
                return self._end(c, None)
            self._check_remote_disc(c)
        else:
            self.stats["ignored"] += 1

    def _on_connect_req(self, sid, f, src, dest_hash):
        # the called local call is the one whose full-call hash is the burst's destination (task 0093); the item carries no SSID (task 0094)
        local = next((x for x in self.link.local_calls if F.address_hash(x) == dest_hash), None)
        if local is None:                          # not one of our calls (another SSID is another station): not ours, no PENDING
            self.stats["ignored"] += 1
            return None
        self.emit("PENDING")
        remote = cs.address(src)
        c = self.conn
        if c is not None:
            if c.role == "called" and c.sid == sid and c.remote == remote:     # the caller repeats: our ACK was lost or is late
                self._send(c, W.connect_ack(sid))
                return self.emit("CANCELPENDING")
            self._send(Conn(sid, "called", local, remote, 0), W.connect_reject(sid))
            self.stats["ignored"] += 1
            return self.emit("CANCELPENDING")
        if not self.listen or self.proto != "ARQ":
            self.stats["ignored"] += 1
            return self.emit("CANCELPENDING")
        c = self.conn = Conn(sid, "called", local, remote, self._now())
        c.connected = True
        self.stats["accepted"] += 1
        self._send(c, W.connect_ack(sid))
        self._set_state("IRS")
        self.emit(f"TARGET {local}")
        self.emit(f"CONNECTED {remote} {self.bw}")

    def _on_fec(self, data, meta):
        if self.monitor and self.state == "DISC" and meta.get("dest_hash") == 0xFFFF:
            self.stats["fec_rx"] += 1
            self.deliver("FEC", data)

    # ------------------------------------------------------------ periodic
    def tick(self):
        while self._results:
            self._on_result(*self._results.popleft())
        now, c = self._now(), self.conn
        if c is not None:
            if not c.connected and c.role == "caller" and c.deadline is not None and now >= c.deadline:
                self._request(c)
            elif c.connected and now - c.last_act > self.arq_timeout:
                self.stats["timeouts"] += 1
                self._best_effort_disc(c)
                self._end(c, "STATUS ARQ TIMEOUT")
            elif c.connected:
                if c.probing:
                    self._probe_tick(c, now)
                self._pump()
        for t, src, dest_hash, es_hdr, answered in self.link.take_pings():
            if self.conn is not None and self.conn.connected and src == self.conn.remote_key:
                continue                           # the partner's probe (task 0052 item 5): not a host-visible PING
            self._heard_ping(src, dest_hash, es_hdr, answered)
        n = self.buffer_bytes()
        if n != self._last_buf:
            self._last_buf = n
            self.emit(f"BUFFER {n}")

    def _on_result(self, kind, tag, r):
        c = self.conn
        if kind == "ping":
            self._ping = None
            if r.status == "delivered":
                sn, q = ping_numbers(r.snr34_db)
                self.emit(f"PINGACK {sn} {q}")
            else:
                self.emit(f"STATUS PING {tag} FAILED")
        elif kind == "fec":
            if self._fec_handles.pop(tag[0], None) is not None:
                self.fec_inflight -= tag[1]
            self._fec_done_check()
        elif kind == "req":
            if c is None or c.sid != tag or c.connected:
                return
            c.req_pending = False
            if r.status == "delivered":
                c.deadline = self._now() + self.connect_wait_s            # the peer has it: wait for CONNECT_ACK / REJECT
            else:
                self._request(c)                                     # the radio gave up: next attempt (or the end)
        elif kind == "data":
            sid, seq = tag
            if c is None or c.sid != sid:
                return
            self.last_ack_t = max(self.last_ack_t, r.t_end) if r.status == "delivered" else self.last_ack_t
            if r.status != "delivered":
                return self._item_failed(c, seq, r)
            ent = c.sent.pop(seq, None)
            c.xmit.pop(seq, None)
            c.resumed = False
            if ent is not None:
                c.inflight -= len(ent[1])
        elif kind == "probe":
            if c is None or c.sid != tag:
                return
            c.probe_pending, c.probe_handle = False, None
            if r.status == "delivered" and c.probing:
                self.stats["probes_answered"] += 1
                c.ref = r.t_end
                self._resume(c)
        elif kind == "disc":
            if c is not None and c.sid == tag:
                self._end(c, None)

    def _heard_ping(self, src, dest_hash, es_hdr, answered):
        local = next((x for x in self.link.local_calls if F.address_hash(x) == dest_hash), self._primary())
        self.stats["pings_heard"] += 1
        sn, q = ping_numbers(es_hdr - HEADER_OFFSET_DB)
        self.emit("PENDING")
        self.emit(f"PING {src}>{local} {sn} {q}")
        if answered:
            self.emit("PINGREPLY")
