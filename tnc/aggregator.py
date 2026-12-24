# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""TX side of the TNC: queues per next hop, burst building, rate book (task 0040 item 1; design: docs/tnc-design.md sections 1 and 11).

* Next hop: `hop_key()` = canonical full call (`tnc.callsign.address`, SSID included, task 0093) of the first unused digipeater, else of the
  destination (the KISS server passes that 'CALL-SSID' text); `hop_hash()` is the 16-bit value of the burst header for it (CRC-16 of the full
  call: OE3QQQ-1 and OE3QQQ-2 are two stations with their own queue and rate book; until task 0093 the base call keyed both, superseded). Broadcast frames (UI to APRS, CQ, BEACON ... or an APxxxx tocall; a UI frame to a station callsign is
  link traffic) form their own group, are sent in the base mode, never mixed with link traffic, and have the hash 0xFFFF.
* A burst takes the queued frames of ONE group in arrival order (order inside a hop is never changed), without waiting for more
  frames, until `max_burst_bytes` user bytes (offset fields included; default 7936) or `max_burst_airtime_s` of air time (default 3 s)
  would be exceeded: the two user settings of task 0044, defaults in `tnc.limits` (a single frame always goes). The group
  with an urgent S/U frame (RR, REJ, UA, DISC, SABM ...) is served first, otherwise the group of the oldest frame.
* Native messages (task 0048, tnc.native): kind-1 items, next hop = destination callsign (same hash, no AX.25 parsing), empty destination = the
  broadcast group (base mode, no ACK). They share bursts with AX.25 frames of the same hop. Per item: `noack` (reliable=false: a burst of
  such items alone asks for no ACK; they never share a burst with ACK-requesting items, except in the broadcast group), `alone`
  (no_aggregate), `deadline` (queued past it -> `expire`), `done` (callback with an `ItemResult` when the exchange of its burst ended).
* The mode and rate are chosen when the burst is built (`RateBook`: one modem.olla.Olla per next hop, base mode for broadcast).
"""
from dataclasses import dataclass, field

from modem import olla
from sounder import frame_v1 as F

from . import airtime, ax25, callsign, limits, pack
from .ratestart import header_estimate

BCAST = "*broadcast"
DESIGN = olla.design_options()
BASE = [o for o in DESIGN if o.mode == 0][-1]                  # QPSK 1/2 at 7.075 ksym/s
assert limits.CW_USER == airtime.CW_USER and limits.BYTES_RANGE[1] == F.MAX_CODEWORDS * airtime.CW_USER      # frame v1 maximum, 7936


def base_call(text):
    """'oe3qqq-1' -> 'OE3QQQ' (SSID removed, upper case): the legal identification only, never a key since task 0093."""
    return callsign.base_call(text)


def hop_key(next_hop):
    """Queue key of a next hop text: its canonical full call (task 0093); '' (non-AX.25 data) goes to the broadcast group."""
    return callsign.address(next_hop) or BCAST


def hop_hash(key):
    """16-bit destination hash of the burst header: CRC-16 of the full call (the key), 0xFFFF for the broadcast group."""
    return F.BROADCAST if key == BCAST else F.callsign_hash(key)


def classify(frame, broadcast_dests=()):
    """(urgent, broadcast) of an AX.25 frame. urgent: S frames and U frames other than UI; broadcast: UI to a broadcast destination
    (ax25.BROADCAST_DESTS, APRS tocalls, `broadcast_dests`), or bytes that are not AX.25."""
    fr = ax25.parse(frame)
    if fr is None:
        return False, True
    if fr.kind == "S" or (fr.kind == "U" and fr.subtype != "UI"):
        return True, False
    bc = fr.subtype == "UI" and (ax25.is_broadcast(fr, ui_is_broadcast=False) or fr.dest.call in broadcast_dests)
    return False, bc


@dataclass
class TxFrame:
    frame: bytes
    key: str                  # queue key: full call of the next hop (task 0093), or BCAST
    t: float                  # time the TNC got it
    urgent: bool = False
    bcast: bool = False
    meta: object = None
    hop: str = ""             # next hop text as given (with SSID)
    kind: int = pack.KIND_AX25  # item kind of tnc.pack (task 0048)
    noack: bool = False         # native, reliable=false
    alone: bool = False         # native, no_aggregate
    deadline: float = None      # absolute time (s on the link clock) after which a queued item is dropped
    max_retries: int = None     # native: total retransmissions allowed (the radio retries of a burst are capped by it, the rest are re-queues)
    done: object = None         # callback(ItemResult) of the item's final result
    src: str = ""               # full call of the local call that sends it ("" = the link's primary): one burst never mixes senders (task 0051; full call: task 0093)
    tx_total: int = 0           # transmissions so far over all attempts (retries = tx_total - 1)
    air_total: float = 0.0
    ping: int = 0               # > 0: not an item but an explicit header-only ping (ARDOP PING, task 0049) with this many tries; `frame` is empty

    @property
    def n(self):
        return len(self.frame)


@dataclass
class ItemResult:
    """Final result of a native item. status: 'delivered' (all codewords it touches acknowledged), 'sent' (no ACK requested), 'failed'
    (retries exhausted), 'expired' (deadline passed before it could be (re-)sent)."""
    status: str
    retries: int = 0
    snr34_db: float = None
    mode: int = None
    rate: int = None
    air_s: float = 0.0
    t_end: float = 0.0
    reason: str = ""            # 'unreachable' when a ping found the station silent (tnc.ratestart)


@dataclass
class Burst:
    seq: int
    key: str
    frames: list
    opt: object               # modem.olla.Option (mode id, rate index ...)
    codewords: list           # user bytes of every codeword (offset field included)
    n_user: int
    air_s: float
    bcast: bool = False
    ack_requested: bool = False
    t_build: float = 0.0
    src: str = ""             # full local call the burst is sent under (base: frame v1 source, SSID: byte 19; task 0093), "" = the link's primary
    probe: bool = False       # header-only ping (task 0048, tnc.ratestart): no codewords, always acknowledged, answered with the header SINR
    ping: object = None       # the TxFrame of an explicit ping (task 0049): `tries` transmissions, never fails the queue of the hop
    tries: int = 0

    @property
    def sizes(self):
        return [len(c) for c in self.codewords]

    @property
    def dest_hash(self):
        return hop_hash(self.key)

    def delivered_flags(self, acked_cw):
        """Per frame: were all codewords it touches acknowledged (`BurstResult.acked_cw`)?"""
        acked = set(acked_cw)
        return [all(c in acked for c in range(a, b + 1)) for a, b in pack.item_codewords([f.n for f in self.frames])]


class RateBook:
    """Mode and rate per next hop. Automatic: one Olla per hop (base mode until the first ACK report); `force=(mode, rate)` fixes it;
    broadcast is always the base mode. `factory(key)` makes the Olla (studies preset its estimate). An ACK is wanted for single-frame
    bursts too when a hop has no estimate or none for `probe_every` bursts, otherwise the rate controller would never learn.
    `policy` (tnc.ratestart.RateStart, task 0048; None = the behaviour above, bit-identical): first-contact start, age of the estimate,
    probe pings, profiles. The `now` arguments only matter with a policy."""

    def __init__(self, force=None, factory=None, probe_every=8, policy=None):
        self.force, self.probe_every, self.policy = force, probe_every, policy
        self.factory = factory or (lambda key: olla.Olla(DESIGN, margin=1.0))
        self.olla, self.since_ack = {}, {}

    def set_force(self, force):
        self.force = force

    def _o(self, key):
        o = self.olla.get(key)
        if o is None:
            o = self.olla[key] = self.factory(key)
        return o

    def choose(self, key, now=None):
        if key == BCAST:
            return BASE
        if self.force is not None:
            return [o for o in DESIGN if (o.mode, o.rate) == tuple(self.force)][0]
        if self.policy is None or now is None:
            return self._o(key).choose()
        o = self._o(key)
        self.policy.sync(key, o)
        return o.choose(self.policy.extra_margin(key, now) if o.est is not None else 0.0)

    def update(self, key, ack, cw_ok=(), snr34_db=None, now=None):
        if key == BCAST:
            return
        self.since_ack[key] = 0 if ack else self.since_ack.get(key, 0)
        if self.force is None:
            self._o(key).update(ack, cw_ok, snr34_db=snr34_db)
            if self.policy is not None and now is not None and ack:
                self.policy.note_report(key, now, snr34_db)

    def sent_without_feedback(self, key):
        self.since_ack[key] = self.since_ack.get(key, 0) + 1

    def needs_feedback(self, key, now=None):
        if key == BCAST or self.force is not None:
            return False
        o = self._o(key)
        if self.policy is None:
            return o.est is None or self.since_ack.get(key, 0) >= self.probe_every
        return (o.est is None or self.since_ack.get(key, 0) >= self.policy.probe_every(key, self.probe_every)
                or (now is not None and self.policy.wants_feedback(key, now)))

    # ------------------------------------------------------------ policy hooks (tnc.ratestart); all no-ops without a policy
    def has_est(self, key):
        return self._o(key).est is not None

    def first_cap(self, key):
        """User-byte cap of the next burst to `key` (first-contact variant b), or None."""
        if self.policy is None or key == BCAST or self.force is not None:
            return None
        return self.policy.first_cap(key, self.has_est(key))

    def wants_ping(self, key, now, air_s):
        if self.policy is None or key == BCAST or self.force is not None:
            return False
        return self.policy.wants_ping(key, now, air_s, self.has_est(key))

    def update_probe(self, key, ack, hdr_sinr_db, now):
        """Result of a ping: the ACK's header SINR replaces the estimate (profile ping_weight < 1: blended with the old one); None / unanswered: see probe_failed."""
        if self.force is not None or key == BCAST or self.policy is None:
            return
        if ack and hdr_sinr_db is not None:
            o, w = self._o(key), self.policy.params(key).ping_weight
            x = header_estimate(hdr_sinr_db, o, self.policy.hdr_bias_db)
            o.est, o.lost = x if o.est is None or w >= 1.0 else (1 - w) * o.est + w * x, 0
            self.since_ack[key] = 0
            self.policy.note_report(key, now, o.est)
            self.policy.ping_answered(key, now)

    def probe_failed(self, key):
        """Ping unanswered (3 tries): unreachable; the estimate is dropped, the next burst starts in the base mode."""
        if self.policy is not None and self.force is None and key != BCAST:
            o = self._o(key)
            o.est, o.lost = None, 0
            self.policy.probe_failed(key)

    def heard(self, key, now, hdr_sinr_db):
        """A burst of station `key` was heard (header SINR at the base rate): first estimate (variants c, d: header SNR minus the margin),
        otherwise a passive refresh of the age (and, `passive='blend'`, of the estimate with the filter constant of the controller)."""
        pol = self.policy
        if pol is None or key == BCAST or self.force is not None or hdr_sinr_db is None:
            return
        o = self._o(key)
        x = header_estimate(hdr_sinr_db, o, pol.hdr_bias_db)
        if o.est is None:
            if pol.first_contact in ("c", "d"):
                o.est = x - pol.c_margin_db
                pol.note_report(key, now, x)
            return
        pol.note_report(key, now, x)
        if pol.passive == "blend":
            o.est = (1 - o.alpha) * o.est + o.alpha * x


@dataclass
class Aggregator:
    """Queues and burst building. `aggregate=False` sends one frame per burst (the unaggregated reference).
    ack_policy: 'aggregated' (radio ACK for bursts of more than one frame or codeword, and as a probe, see RateBook), 'all' (every burst
    incl. single frames and broadcast: what the study of task 0037 simulated), 'urgent' (as 'aggregated', and also bursts that carry an
    urgent S/U frame: a lost RR or REJ costs the client a T1 time-out), 'none'."""
    max_burst_bytes: int = limits.DEFAULT_MAX_BURST_BYTES
    max_burst_airtime_s: float = limits.DEFAULT_MAX_BURST_AIRTIME_S
    aggregate: bool = True
    prio: bool = True
    ack_policy: str = "urgent"  # default since planning update 34 (docs/tnc-design.md section 11 item 7)
    broadcast_dests: tuple = ()
    rates: RateBook = field(default_factory=RateBook)
    queue: dict = field(default_factory=dict)       # key -> [TxFrame] in arrival order
    _arrival: int = 0
    _seq: int = 0

    def __post_init__(self):
        self.set_limits(self.max_burst_bytes, self.max_burst_airtime_s)
        self._frame_cache = {}

    def set_limits(self, max_burst_bytes=None, max_burst_airtime_s=None):
        """Change one or both burst limits (ValueError outside the ranges of `tnc.limits`; nothing changes then). Frames already queued
        stay queued; a queued frame that no longer fits goes alone."""
        b = self.max_burst_bytes if max_burst_bytes is None else max_burst_bytes
        a = self.max_burst_airtime_s if max_burst_airtime_s is None else max_burst_airtime_s
        self.max_burst_bytes, self.max_burst_airtime_s = limits.check_bytes(b), limits.check_airtime(a)

    def max_frame(self, opt=None):
        """Largest single frame (bytes) the TNC accepts: the burst of that frame alone fits `max_burst_bytes` (offset field and length
        prefix included) and `max_burst_airtime_s` **in the mode `opt`**; default the fixed mode when one is forced, else the base mode
        (QPSK 1/2 at 7.075 ksym/s, the slowest, so the frame fits in every mode the rate controller can pick). Never below
        `limits.MIN_ACCEPT_FRAME` for air time alone (a byte limit smaller than that still applies)."""
        if opt is None:
            f = self.rates.force
            opt = BASE if f is None else [o for o in DESIGN if (o.mode, o.rate) == tuple(f)][0]
        key = (self.max_burst_bytes, self.max_burst_airtime_s, opt.mode, opt.rate)
        hit = self._frame_cache.get(key)
        if hit is None:
            by_bytes = limits.frame_limit_bytes(self.max_burst_bytes)
            lo, hi = 0, by_bytes
            while lo < hi:                                  # air time is monotone in the frame length
                mid = (lo + hi + 1) // 2
                if airtime.burst_s(limits.n_user_single(mid), opt.mode, opt.rate) <= self.max_burst_airtime_s:
                    lo = mid
                else:
                    hi = mid - 1
            hit = self._frame_cache[key] = min(by_bytes, max(lo, limits.MIN_ACCEPT_FRAME))
        return hit

    # ------------------------------------------------------------ queues
    def add(self, frame, next_hop, t, meta=None):
        if len(frame) > limits.ABSOLUTE_MAX_FRAME:
            raise ValueError(f"frame of {len(frame)} bytes does not fit one burst (maximum {limits.ABSOLUTE_MAX_FRAME})")
        urgent, bcast = classify(frame, self.broadcast_dests)
        key = BCAST if bcast else hop_key(next_hop)
        return self.add_tx(TxFrame(bytes(frame), key, t, urgent, bcast, meta, next_hop))

    def add_ping(self, dest, t, tries, done=None):
        """Queue an explicit header-only ping to the station `dest` (ARDOP PING, task 0049): sent as its own exchange when it is at the head of
        its queue, `tries` transmissions, result to `done(ItemResult)` ('delivered' with the header SINR in `snr34_db`, or 'failed')."""
        key = hop_key(dest)
        return self.add_tx(TxFrame(b"", key, t, False, False, None, dest, pack.KIND_SESSION, ping=int(tries), done=done))

    def add_native(self, data, dest, t, *, reliable=True, no_aggregate=False, urgent=False, deadline=None, max_retries=None, done=None,
                   meta=None, source="", kind=None):
        """Queue a native message for the station `dest` ('' = broadcast group: base mode, never acknowledged). `source`: the local call that
        sends it ('' = the link's primary; its base goes to the burst's frame v1 source, its SSID code to header byte 19, task 0093). A kind-1 item
        (the kind-3 SSID prefix of task 0051 is removed: the SSIDs are in the burst's address). ValueError if longer than one burst can carry.
        `kind` = pack.KIND_SESSION (task 0049): the data is the finished session item (tnc.session_wire); the source selects the burst's sender call.
        A burst has one (sending local call, destination call) pair: items of other pairs go to other bursts."""
        kind = pack.KIND_SESSION if kind == pack.KIND_SESSION else pack.KIND_NATIVE
        frame = bytes(data)
        if not data or len(frame) > limits.ABSOLUTE_MAX_FRAME:
            raise ValueError(f"native message of {len(data)} bytes (1..{limits.ABSOLUTE_MAX_FRAME} fit one burst)")
        key = hop_key(dest)
        return self.add_tx(TxFrame(frame, key, t, urgent, key == BCAST, meta, dest, kind, noack=not reliable or key == BCAST,
                                   alone=no_aggregate, deadline=deadline, max_retries=max_retries, done=done,
                                   src=callsign.address(source)))

    def requeue(self, tf):
        """Put an item whose burst failed back at the FRONT of its queue (order inside a hop is kept)."""
        self.queue.setdefault(tf.key, []).insert(0, tf)

    def cancel(self, tf):
        """Remove a still queued item; False if it is not queued (already in a burst)."""
        q = self.queue.get(tf.key, [])
        if tf not in q:
            return False
        q.remove(tf)
        if not q:
            del self.queue[tf.key]
        return True

    def expire(self, t):
        """Remove and return the queued items whose deadline is at or before `t`."""
        gone = [f for q in self.queue.values() for f in q if f.deadline is not None and f.deadline <= t]
        for f in gone:
            self.cancel(f)
        return gone

    def queued_bytes(self, kind=None):
        """Bytes of the queued items (of one kind, a tuple of kinds, or all)."""
        kinds = (kind,) if isinstance(kind, int) else kind
        return sum(f.n for q in self.queue.values() for f in q if kinds is None or f.kind in kinds)

    def add_tx(self, tf):
        self._arrival += 1
        tf._order = self._arrival
        self.queue.setdefault(tf.key, []).append(tf)
        return tf

    def __len__(self):
        return sum(len(q) for q in self.queue.values())

    def oldest_t(self):
        """Time of the oldest queued frame (None when empty)."""
        ts = [q[0].t for q in self.queue.values() if q]
        return min(ts) if ts else None

    def fail_queue(self, key, until=None):
        """Remove and return the queued frames of one hop (queued at or before `until`): they fail fast after an unreachable ping."""
        gone = [f for f in self.queue.get(key, []) if until is None or f.t <= until]
        for f in gone:
            self.queue[key].remove(f)
        if key in self.queue and not self.queue[key]:
            del self.queue[key]
        return gone

    def _pick_key(self, until):
        best = None
        for key, q in self.queue.items():
            elig = [f for f in q if until is None or f.t <= until]
            if not elig:
                continue
            u = next((f._order for f in elig if f.urgent), None) if self.prio else None
            rank = (0, u) if u is not None else (1, elig[0]._order)
            if best is None or rank < best[0]:
                best = (rank, key)
        return None if best is None else best[1]

    # ------------------------------------------------------------ burst building
    def build(self, now, until=None):
        """Burst for the group chosen now (frames queued at or before `until`), or None when nothing is queued. The mode is chosen here."""
        key = self._pick_key(until)
        if key is None:
            return None
        members = [f for f in self.queue[key] if until is None or f.t <= until]
        if members[0].ping:                                   # explicit ping (task 0049): its own header-only exchange, the frames behind it stay queued
            tf = members[0]
            self.queue[key].remove(tf)
            if not self.queue[key]:
                del self.queue[key]
            seq, self._seq = self._seq, (self._seq + 1) & 0xFFFF
            return Burst(seq, key, [], BASE, [], 0, airtime.ACK_S, False, True, now, probe=True, ping=tf, tries=tf.ping)
        pol = self.rates.policy is not None                  # RateBook subclasses of the studies keep their two-argument interface without a policy
        opt = self.rates.choose(key, now) if pol else self.rates.choose(key)
        take = members[:1]
        cap = self.rates.first_cap(key) if pol else None     # first-contact variant b: one codeword
        max_bytes = self.max_burst_bytes if cap is None else min(self.max_burst_bytes, cap)
        if self.aggregate and not take[0].alone:
            lens = [take[0].n]
            for f in members[1:]:
                if f.alone or f.ping or (f.noack != take[0].noack and key != BCAST) or f.src != take[0].src:    # native: no_aggregate, reliable and unreliable apart, one sending local call per burst (task 0051; full call since task 0093)
                    break
                try:
                    n_user = pack.n_user_for(lens + [f.n])
                except ValueError:                           # more than 16 codewords: does not fit one burst
                    break
                if n_user > max_bytes or airtime.burst_s(n_user, opt.mode, opt.rate) > self.max_burst_airtime_s:
                    break
                take.append(f)
                lens.append(f.n)
        if pol and key != BCAST:
            n_try = pack.n_user_for([f.n for f in take])
            if self.rates.wants_ping(key, now, airtime.burst_s(n_try, opt.mode, opt.rate)):
                seq, self._seq = self._seq, (self._seq + 1) & 0xFFFF       # the frames stay queued; the ping is its own exchange
                return Burst(seq, key, [], BASE, [], 0, airtime.ACK_S, False, True, now, src=take[0].src, probe=True)
        for f in take:
            self.queue[key].remove(f)
        if not self.queue[key]:
            del self.queue[key]
        cws = pack.pack([(f.kind, f.frame) for f in take])
        n_user = sum(len(c) for c in cws)
        bcast = key == BCAST
        seq, self._seq = self._seq, (self._seq + 1) & 0xFFFF
        b = Burst(seq, key, take, opt, cws, n_user, airtime.burst_s(n_user, opt.mode, opt.rate), bcast, False, now, src=take[0].src)
        b.ack_requested = self._wants_ack(b)
        if b.ack_requested:                                  # the flag travels in codeword 0 (tnc.pack): the receiver's ACK rule
            b.codewords[0] = (int.from_bytes(b.codewords[0][:2], "big") | pack.ACK_FLAG).to_bytes(2, "big") + b.codewords[0][2:]
        return b

    def _wants_ack(self, b):
        if all(f.noack for f in b.frames):                  # native reliable=false (or broadcast)
            return False
        if any(f.kind in pack.RELIABLE_KINDS and not f.noack for f in b.frames):      # native / session reliable: the radio ACK is its result
            return True
        if self.ack_policy == "none":
            return False
        if self.ack_policy == "all":
            return True
        if b.bcast:
            return False
        if len(b.frames) > 1 or len(b.codewords) > 1 or (self.ack_policy == "urgent" and b.frames[0].urgent):
            return True
        if self.rates.needs_feedback(b.key, b.t_build) if self.rates.policy is not None else self.rates.needs_feedback(b.key):
            return True
        self.rates.sent_without_feedback(b.key)
        return False
