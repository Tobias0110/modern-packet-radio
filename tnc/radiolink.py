# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Frame-level emulated radio link with aggregation, radio ACK/retry and measured PER tables (task 0040 items 1-3).

    a, b = radio_pair(snr_db=22.0, fd_hz=5.0)         two stations on one shared half-duplex medium (ideal channel access)
    a.send(frame, next_hop) ... b.poll()              the ModemLink interface of tnc.links; poll() also advances the medium

What is modelled
  * TX: tnc.aggregator.Aggregator (queues per next hop, caps, urgent first, mode chosen when the burst is built by a RateBook of
    modem.olla.Olla per hop) -> tnc.radio_ack.run_exchange (ACK with bitmap, retries) -> frames delivered to the peer's poll() after the
    exchange completed (or gave up) plus `rx_latency_s` (50 ms: the requirement of docs/tnc-design.md section 5, not measured).
  * An exchange starts at max(channel free, oldest queued frame + `prep_s` (10 ms: LBT sensing and burst build)); the time line is
    virtual (seconds since creation, the clock is injectable), so a late poll() delivers at once. No collisions, no LBT back-off.
  * `min_ack_delay_s` (tnc.limits, task 0047): the sender's setting is used for its exchanges (the model assumes the peer has the same);
    extra time per ACK slot = `airtime.ack_delay_extra_s`.
  * Loss: tnc.per_tables (measured curves per mode and rate, header and ACK from frame-v1 documentation). Es/N0 = SNR in 34 kHz + 10 log10(34
    kHz / symbol rate) (olla convention). Without fading the SNR is constant. With fading (fd_hz > 0) the Es/N0 follows the time-varying
    Rayleigh channel of sounder.channel_emu (|g|^2 of the taps at the time of the symbols of every codeword, header and ACK): neighbouring
    codewords, retries and consecutive bursts see correlated channel states (coherence time about 0.4 / fd). The same channel serves
    both directions of an exchange (reciprocity). The measured curves are for static AWGN; a codeword is judged at the Es/N0 of its mid time.
  * Native messages (task 0048): `send_native` queues a kind-1 item, `cancel` removes it while queued, a deadline expires it while queued, the
    final result of every native item is reported to its `done` callback (`aggregator.ItemResult`: delivered iff all codewords it touches
    were acknowledged, see `BurstResult.acked_cw`); a failed item with retries left goes back to the FRONT of its queue. All callbacks run
    inside `advance` (whichever thread called send/poll, under the medium lock, so they must not block).
  * SSIDs and local callsigns (task 0051; the SSID is part of the address since task 0093, tnc.callsign): `local_calls` = primary + up to 10 aux
    (canonical full calls); each SSID is an individual station. The frame v1 source of a burst is the BASE of the local call that sends its items, its
    SSID code goes to header byte 19 (one sending local call and one destination call per burst); the destination hash is the CRC-16 of the full
    destination call. A burst is ours when its destination hash equals the hash of ANY local full call (or broadcast); `meta["dest"]` of a native item
    is that local call (derived, not sent; '' for broadcast and foreign bursts), `meta["source"]` the sender's full call (base + byte 19). `poll` with
    `rx_filter` ON drops bursts that are not ours (`rx_counts["rx_filtered"]`); OFF (monitor, the default since task 0052) delivers them with
    `meta["foreign"] = True` (`rx_counts["rx_foreign"]`). A burst whose sender SSID code is above 41 is an invalid header: not delivered, counted
    (`rx_counts["rx_invalid_ssid"]`), never acknowledged. Aliases (WIDE1-1, RELAY) are ordinary aux entries of `local_calls`, hashed as their full
    text; they are never the primary, so never a sender by default. The kind-3 SSID item of task 0051 is removed (kind 3 stays reserved).
  * Stations on one medium (task 0093 A.8): an exchange's receiving peer is the station one of whose local full-call hashes equals the burst's
    destination hash; only it answers (ACK, probe, ping) and its ACK's source is the local call that was addressed (`RadioMedium.log`). A broadcast
    burst, or a burst for nobody on the medium, gets no ACK (the sender times out: retries, gave_up or unreachable as on an empty channel) and no
    peer exchange. Every other station gets the decoded items as monitor / filter traffic by its `rx_filter` (one loss draw per transmission,
    from the sender's channel: all receivers see the same decoded codewords). With two stations this is the behaviour of radio_pair before, except
    that a burst for a call the peer does not have is no longer acknowledged.
  * The SINR report of an ACK is the true SNR in 34 kHz plus 1 dB Gaussian measurement noise.
"""
import heapq
import itertools
import random
import threading
import time
from dataclasses import replace

import numpy as np

from sounder import frame_v1 as F

from . import airtime, callsign as cs, hwprofile, limits, per_tables
from . import pack
from .aggregator import Aggregator, ItemResult, RateBook, hop_hash, hop_key
from .links import ModemLink
from .native_wire import MAX_LOCAL_CALLS                    # primary + 10 aux (ARDOP MYAUX); the one definition (task 0094 F.2), the C++ constant is generated from it
from .ratestart import RateStart, make_policy, profile_label, STATION_PROFILES
from .radio_ack import SENT, run_exchange




class Channel:
    """SNR in 34 kHz of one direction as a function of time (s since the start of the link): constant `snr34_db`, or a function
    `snr_fn(t)`, plus optional Rayleigh fading from a sounder.channel_emu.Emulator (`emu`, `time_scale` > 1 runs the fading faster)."""

    def __init__(self, snr34_db=22.0, emu=None, time_scale=1.0, snr_fn=None):
        self.snr_db, self.emu, self.scale, self.snr_fn = snr34_db, emu, time_scale, snr_fn

    def snr34(self, t):
        t = np.atleast_1d(np.asarray(t, float))
        s = np.asarray(self.snr_fn(t), float) if self.snr_fn else np.full(t.shape, float(self.snr_db))
        if self.emu is not None:
            g = self.emu.gain_at(t * self.scale)
            s = s + 10 * np.log10(np.maximum(np.sum(np.abs(g) ** 2, axis=-1), 1e-9))
        return s


class ChannelEnv:
    """Loss draws of one link direction for tnc.radio_ack.run_exchange (see its docstring)."""

    def __init__(self, channel, rng, exact=False, lossless=False, report_noise_db=1.0, hdr_noise_db=1.2, hw=hwprofile.PROTOCOL):
        self.hw = hw             # tnc.hwprofile: turn-around and ACK slot of the ACK draw
        self.ch, self.rng, self.exact, self.lossless, self.noise = channel, rng, exact, lossless, report_noise_db
        self.hdr_noise = hdr_noise_db       # header SINR estimate (task 0048): about 100 symbols; field data: payload-minus-header spread 1.2 dB

    def _snr(self, t):
        return float(self.ch.snr34(t)[0])

    def hdr_ok(self, opt, t, d):
        if self.lossless:
            return True
        p = per_tables.header_per(per_tables.esn0_header(self._snr(t + airtime.HEADER_S / 2)))
        return self.rng.random() >= p

    def cw_ok(self, opt, n, t, d):
        if self.lossless:
            return [True] * n
        pay = max(d - airtime.HEADER_S - airtime.tail_s(opt.rate), 1e-6)
        times = t + airtime.HEADER_S + (np.arange(n) + 0.5) / n * pay
        snr = self.ch.snr34(times)
        return [self.rng.random() >= per_tables.payload_per(opt.mode, opt.rate, per_tables.esn0_payload(float(s), opt.symbol_rate), self.exact)
                for s in snr]

    def ack_ok(self, t, hdr_ok):
        if self.lossless:
            return hdr_ok
        return hdr_ok and self.rng.random() >= per_tables.header_per(per_tables.esn0_header(self._snr(t + self.hw.ta_s + self.hw.ack_s / 2)))

    def report(self, t):
        return self._snr(t) + self.rng.gauss(0.0, self.noise)

    def report_hdr(self, t):
        """SINR report of a header-only burst (probe ACK, heard burst): Es/N0 of the header at the base rate, noisier than a payload report."""
        return per_tables.esn0_header(self._snr(t)) + self.rng.gauss(0.0, self.hdr_noise)


class _NoAnswer:
    """The env of an exchange nobody on the medium answers (broadcast or a destination nobody has, task 0093): every draw as the sender's env,
    no ACK ever arrives."""

    def __init__(self, env):
        self._env = env

    def __getattr__(self, name):
        return getattr(self._env, name)

    def ack_ok(self, t, hdr_ok):
        return False


class RadioMedium:
    """The shared channel: serialises the exchanges of its stations and keeps the time line. Thread-safe."""

    def __init__(self, clock=time.monotonic, prep_s=None, rx_latency_s=None, retry_max=3, t0=None, hw=hwprofile.PROTOCOL):
        self.hw = hw                 # tnc.hwprofile: prep_s / rx_latency_s default to its values (protocol: 10 ms / 50 ms, as before)
        self.clock, self.retry_max = clock, retry_max
        self.prep_s = hw.prep_s if prep_s is None else prep_s
        self.rx_latency_s = hw.rx_latency_s if rx_latency_s is None else rx_latency_s
        self.t0 = clock() if t0 is None else t0
        self.stations, self.busy_until, self.lock = [], 0.0, threading.RLock()
        self.log = None              # set to a list to record every exchange (task 0093 tests): dict(sender, dest_hash, peer, acks, ack header ...)

    def now(self):
        return self.clock() - self.t0

    def advance(self, now):
        """Run every exchange that starts at or before `now`."""
        with self.lock:
            while True:
                cands = [s for s in self.stations if len(s.agg)]
                if not cands:
                    return
                stn = min(cands, key=lambda s: s.agg.oldest_t())
                start = max(self.busy_until, stn.agg.oldest_t() + self.prep_s)
                gone = stn.agg.expire(min(start, now))            # a queued item whose deadline passes before it can start
                if gone:
                    for tf in filter(lambda f: f.done, gone):
                        tf.done(ItemResult("expired", tf.tx_total - 1 if tf.tx_total else 0, air_s=tf.air_total, t_end=tf.deadline))
                    continue
                if start > now + 1e-12:
                    return
                self._exchange(stn, start)

    def hw_for_peer(self, peer_key):
        """The hardware profile (timing and decode model) that applies to the peer `peer_key` (next hop key of the burst). ONE setting for all
        peers today (task 0071, owner 2026-11-17: static configuration, one hardware); this is the single place where a per-callsign table
        (peer key -> HwProfile, set by the user application through `set_decode_model(..., peer=callsign)`) is added later: no wire change, the
        native key K_DECODE_MODEL would then get an optional trailing callsign field (new trailing fields need no version bump)."""
        return self.hw

    def owner(self, stn, dest_hash):
        """The station (other than `stn`) that a burst with destination hash `dest_hash` is addressed to, None for broadcast or nobody."""
        if dest_hash == F.BROADCAST:
            return None
        return next((s for s in self.stations if s is not stn and s.addressed_call(dest_hash) is not None), None)

    def _exchange(self, stn, t0):
        burst = stn.agg.build(t0, until=t0)
        hw = self.hw_for_peer(burst.key)
        # start delay (task 0075): the exchange may start at t0 (channel free + prep_s); the burst is built then and goes on air after the build time of the
        # profile (0 without a build model). The ACK time-out counts from the end of the burst, so the build is not part of the ACK path.
        if burst.ping is None and not getattr(burst, "probe", False):        # header-only bursts (ping, probe) have no payload to build
            t0 += self.hw.build_s(burst.opt.mode, burst.opt.rate, burst.n_user)       # the sender's own profile (the decode model is the peer's)
        caps = [f.max_retries - max(0, f.tx_total - 1) - (f.tx_total > 0) for f in burst.frames if f.max_retries is not None]   # retries left
        dest_hash = hop_hash(burst.key)
        sender = burst.src or stn.local_calls[0]                    # full call of the sending local call (task 0093)
        peer = self.owner(stn, dest_hash)                           # the addressed station; None: broadcast or nobody (no ACK, task 0093)
        others = [s for s in self.stations if s is not stn]
        if peer is None:
            hear, answer = False, False
        else:
            hear, answer = peer.ping_policy() if burst.ping is not None else (True, True)     # ARDOP LISTEN / ENABLEPINGACK of the partner (task 0049)
        env = stn.env if peer is not None else _NoAnswer(stn.env)
        retries = max(0, min(self.retry_max, *caps)) if caps else self.retry_max
        exchange_fn = getattr(stn.env, "run_exchange", None)      # hook (task 0097 D.5): the IQ loop with the sender's side of the exchange in C++; ChannelEnv has none
        if exchange_fn is not None:
            out = exchange_fn(burst, t0, stn.agg.rates, retries, min_ack_delay_s=stn.min_ack_delay_s, probe_answers=hear and answer, hw=hw, no_answer=peer is None)
        else:
            out = run_exchange(burst, t0, env, stn.agg.rates, retries,
                               min_ack_delay_s=stn.min_ack_delay_s, probe_answers=hear and answer, hw=hw,
                               ready_fn=getattr(stn.env, "ready_fn", None))        # hook (task 0086): the IQ loop's env gives the real ready time; ChannelEnv has none
        self.busy_until = out.t_end
        st = stn.stats
        st["bursts"] += out.bursts + out.ack_bursts
        st["data_bursts"] += out.bursts
        st["ack_bursts"] += out.ack_bursts
        st["air_s"] += out.air_s
        st["cw_sent"] += out.cw_sent
        st["cw_lost"] += out.cw_lost
        st["exchanges"] += 1
        st["retries"] += out.result.retries if out.result.status != "sent" else 0
        st["gave_up"] += out.result.status == "gave_up"
        st["frames"] += len(burst.frames)
        st["frames_delivered"] += len(out.frames)
        stn.results.append(out.result)
        if burst.ping is not None:                                  # explicit ping (ARDOP PING): the partner is told, the pinger gets the header SINR
            if hear and any(a[3] for a in out.attempts):
                peer.ping_events.append((t0, sender, dest_hash, stn.env.report_hdr(t0), answer))
            if burst.ping.done:
                ok = out.result.status == "acked"
                burst.ping.done(ItemResult("delivered" if ok else "failed", out.result.retries, out.result.snr34_db, None, None, out.air_s, out.t_end,
                                           "" if ok else "unreachable"))
        elif out.result.probe and out.result.status == "unreachable":
            out.result.failed_frames = stn.agg.fail_queue(burst.key, t0)       # fail fast instead of a full burst into nothing
            stn.failed.extend(out.result.failed_frames)
            st["unreachable"] += 1
            for tf in filter(lambda f: f.done, out.result.failed_frames):      # native messages: TX_RESULT failed, reason unreachable
                tf.done(ItemResult("failed", max(0, tf.tx_total - 1), air_s=tf.air_total, t_end=out.t_end, reason="unreachable"))
        for s in others:          # every station that heard this burst: passive refresh / first estimate under the sender's full call (peer_key: radio_pair's)
            key = s.peer_key or sender
            if s.agg.rates.policy is not None and s.agg.rates.policy.uses_heard() and any(a[3] for a in out.attempts):
                s.agg.rates.heard(key, t0, stn.env.report_hdr(t0))
        if out.result.snr34_db is not None:
            stn.peers[burst.key] = (out.result.snr34_db, out.t_end)
        for cb in stn.tx_listeners:
            cb(t0, out.t_end)
        self._finish_items(stn, burst, out)
        if self.log is not None:
            self._log(stn, burst, out, sender, dest_hash, peer)
        if out.frames:
            es = per_tables.esn0_payload(float(stn.env.ch.snr34(out.t_deliver)[0]), burst.opt.symbol_rate)
            meta = {"sinr_db": es, "mode": burst.opt.mode, "rate": burst.opt.rate, "seq": burst.seq, "dest_hash": dest_hash,
                    "source": sender, "src_ssid": cs.split(sender)[1], "t": out.t_deliver}
            for s in others:
                for kind, f in out.frames:
                    heapq.heappush(s.inbox, (out.t_deliver + self.rx_latency_s, next(s.counter), f, dict(meta, kind=kind)))
        if stn.on_result:
            stn.on_result(out.result)


    def _log(self, stn, burst, out, sender, dest_hash, peer):
        """One record of `log`: the data header the burst carries (frame_v1.Header: base + byte 19 + destination hash) and, when answered, the
        ACK header the peer sends (frame_v1.ack_for with the local call that was addressed)."""
        base, code = cs.split(sender)
        data = F.Header(type=F.TYPE_DATA, source=base, src_ssid=code, dest=dest_hash, seq=burst.seq & 0xFFFF)
        addressed = peer.addressed_call(dest_hash) if peer is not None else None
        ack = F.ack_for(data, [], addressed) if peer is not None and out.ack_bursts else None
        self.log.append(dict(t=out.result.t_start, sender=sender, station=stn.name, dest_hash=dest_hash, peer=peer.name if peer else None,
                              addressed=addressed, probe=bool(getattr(burst, "probe", False)), ping=burst.ping is not None, status=out.result.status,
                              acks=out.ack_bursts, header=data, ack=ack))

    def _finish_items(self, stn, burst, out):
        """Final result of the native items of a burst (see the module docstring)."""
        res = out.result
        flags = burst.delivered_flags(res.acked_cw)
        for tf, ok in zip(burst.frames, flags):
            if tf.done is None:
                continue
            tf.tx_total += res.transmissions
            tf.air_total += res.air_s
            status = "sent" if res.status == SENT else "delivered" if ok else "failed"
            if status == "failed" and tf.max_retries is not None and tf.tx_total < tf.max_retries + 1:      # retries left: back in the queue
                if tf.deadline is not None and res.t_end >= tf.deadline:
                    status = "expired"
                else:
                    tf.t = res.t_end - self.prep_s              # known at the end of the exchange; no extra preparation time
                    stn.agg.requeue(tf)
                    continue
            tf.done(ItemResult(status, tf.tx_total - 1, res.snr34_db, burst.opt.mode, burst.opt.rate, tf.air_total, res.t_end))


class RadioLink(ModemLink):
    """One station of a radio_pair; implements the ModemLink interface of tnc.links."""
    def __init__(self, medium, name, channel, seed=1, aggregate=True, ack_policy="urgent", exact=False, lossless=False,
                 max_burst_bytes=limits.DEFAULT_MAX_BURST_BYTES, max_burst_airtime_s=limits.DEFAULT_MAX_BURST_AIRTIME_S, force=None, on_result=None,
                 min_ack_delay_s=None, callsign=None, rate_start="default", peer_key=None, hw=None):
        super().__init__()
        self.hw = medium.hw if hw is None else hw                  # tnc.hwprofile (default: the medium's, protocol)
        primary = cs.address(callsign or name)              # task 0093: the canonical full call
        self.callsign = cs.split(primary)[0]                 # source callsign of our frames (frame v1 header, at most 8 characters): base of the primary local call
        self.local_calls, self.rx_filter = [primary], False      # primary + aux (task 0051); receive filter on the destination hash (task 0052: off = monitor, the default)
        self._hashes = [(F.address_hash(primary), primary)]      # (full-call hash, call) of every local call (task 0093)
        self.peers, self.tx_listeners = {}, []               # next hop key -> (last SNR report in 34 kHz, time); callbacks(t_start, t_end)
        self.min_ack_delay_s = limits.check_ack_delay(self.hw.min_ack_delay_s if min_ack_delay_s is None else min_ack_delay_s)
        self.medium, self.name, self.on_result = medium, name, on_result
        self.agg = Aggregator(max_burst_bytes=max_burst_bytes, max_burst_airtime_s=max_burst_airtime_s, aggregate=aggregate, ack_policy=ack_policy, rates=RateBook(force=force, policy=self._make_policy(rate_start)))
        self.env = ChannelEnv(channel, random.Random(seed), exact, lossless, hw=self.hw)
        self.peer_key, self.failed = peer_key, []      # peer_key: next-hop key under which this station knows its partner (heard bursts, task 0048)
        self.inbox, self.counter, self.results, self.sent = [], itertools.count(), [], []
        self.stats = dict(bursts=0, data_bursts=0, ack_bursts=0, air_s=0.0, cw_sent=0, cw_lost=0, exchanges=0, retries=0, gave_up=0,
                          frames=0, frames_delivered=0, unreachable=0)
        self.ping_policy = lambda: (True, True)              # () -> (hear explicit pings, answer them): the ARDOP layer's LISTEN / ENABLEPINGACK / state (task 0049)
        self.ping_events = []                                # (t, source full call, destination hash, header Es/N0 dB, answered) of explicit pings heard (take_pings)
        self.rx_counts = dict(rx_filtered=0, rx_invalid_ssid=0, rx_foreign=0)       # task 0051 / 0052 / 0093; apart from `stats` (the study digests hash that dict)
        medium.stations.append(self)

    def set_local_calls(self, calls):
        """Primary + up to 10 aux callsigns (valid syntax of tnc.callsign, no duplicates); the first entry is the primary, its base the frame v1
        source. False (nothing changed) otherwise."""
        try:
            calls = [cs.normalize(c) for c in calls]
        except ValueError:
            return False
        if not 1 <= len(calls) <= MAX_LOCAL_CALLS or len(set(calls)) != len(calls):
            return False
        with self.medium.lock:
            self.local_calls, self.callsign = calls, cs.parse(calls[0])[0]
            self._hashes = [(F.address_hash(c), c) for c in calls]
        return True

    def set_rx_filter(self, on):
        """Receive filter on (drop bursts addressed to other stations) or off (monitor, default; task 0052)."""
        with self.medium.lock:
            self.rx_filter = bool(on)
        return True

    def addressed_call(self, dest_hash):
        """The local call (full call, aliases included) whose hash is `dest_hash`, None when none is (task 0093; broadcast is no local call)."""
        return next((c for h, c in self._hashes if h == dest_hash), None)

    def _is_ours(self, dest_hash):
        """The burst is addressed to this station: broadcast group, or the hash of the full call of any local call (aliases included)."""
        return dest_hash == F.BROADCAST or self.addressed_call(dest_hash) is not None

    def _deliver(self, f, meta):
        """One received item -> (item, meta) for the caller of poll. A native item gets `dest` = the local call addressed ('' for broadcast and
        foreign bursts)."""
        if meta.get("kind") not in pack.NATIVE_KINDS:
            return f, meta
        dest = "" if meta.get("foreign") or meta["dest_hash"] == F.BROADCAST else self.addressed_call(meta["dest_hash"])
        return f, dict(meta, dest=dest)

    @staticmethod
    def _make_policy(rate_start):
        """`rate_start`: 'default' (task 0051: make_policy('auto')), None / 'legacy' (no policy: the behaviour before task 0048), a profile name or a dict of RateStart arguments."""
        if rate_start == "default":
            return make_policy("auto")
        if rate_start is None:
            return None
        if isinstance(rate_start, str):
            return make_policy(rate_start)
        return RateStart(**rate_start)

    @property
    def profile(self):
        """Station profile name from the policy: fixed / mobile / auto / legacy (task 0051)."""
        return profile_label(self.agg.rates.policy)

    def send(self, frame, next_hop):
        with self.medium.lock:
            now = self.medium.now()
            self.medium.advance(now)
            self.sent.append((bytes(frame), next_hop))
            self.agg.add(frame, next_hop, now)

    def now(self):
        """Time on the link clock (s since the link was created)."""
        return self.medium.now()

    def send_native(self, dest, data, *, reliable=True, no_aggregate=False, urgent=False, deadline_s=None, max_retries=3, done=None, source=None, kind=None):
        """Queue a native message for the station `dest` ('' = broadcast); returns the handle for `cancel`. `deadline_s`: seconds from now
        after which it is dropped if still queued; `max_retries`: retransmissions allowed in total (1 + max_retries transmissions): the radio
        retries of a burst (at most the medium's retry_max, 3) come first, a message that still failed goes back to the front of its queue. `done(ItemResult)` is called once with the final result (see the module docstring). ValueError if too long.
        `source`: the local call (one of `local_calls`, with SSID) that sends it, default the primary (task 0051); ValueError for another one.
        `kind` = pack.KIND_SESSION: `data` is a session item of the ARDOP profile (tnc.session_wire), sent as it is (task 0049)."""
        source = cs.address(source) if source else self.local_calls[0]
        if source not in self.local_calls:
            raise ValueError(f"{source!r} is not a local callsign")
        with self.medium.lock:
            now = self.medium.now()
            self.medium.advance(now)
            tf = self.agg.add_native(data, dest, now, reliable=reliable, no_aggregate=no_aggregate, urgent=urgent, max_retries=max_retries,
                                     deadline=None if not deadline_s else now + deadline_s, done=done, source=source, kind=kind)
            if tf.src == self.local_calls[0]:                 # the primary is the default sender: shares bursts with KISS frames
                tf.src = ""
            return tf

    def ping(self, dest, tries=3, done=None):
        """Explicit header-only ping to the station `dest` (task 0049, ARDOP PING): its own exchange of `tries` transmissions of the probe burst
        (frame v1 type 0, no payload), answered by the partner's header-only ACK whose SINR report is the header SINR. `done(ItemResult)`:
        status 'delivered' (`snr34_db` = SNR in 34 kHz derived from the header SINR, `retries`) or 'failed' (reason 'unreachable'). `dest` is a
        full call (task 0093): its hash with the SSID addresses the probe, only that station answers."""
        with self.medium.lock:
            now = self.medium.now()
            self.medium.advance(now)
            return self.agg.add_ping(dest, now, tries, done)

    def take_pings(self):
        """Explicit pings heard since the last call (see `ping_events`)."""
        with self.medium.lock:
            out, self.ping_events = self.ping_events, []
            return out

    def cancel(self, handle):
        """Cancel a native message that is still queued (True), False if it already went out."""
        with self.medium.lock:
            self.medium.advance(self.medium.now())
            return self.agg.cancel(handle)

    def queued_bytes(self):
        """Bytes of native messages still queued (back-pressure of the native server)."""
        with self.medium.lock:
            return self.agg.queued_bytes(pack.NATIVE_KINDS)

    def peer_info(self, call):
        """(mode, rate, filtered SNR estimate, last report, time of the last report) of a station, None if nothing was learned yet."""
        with self.medium.lock:
            key = hop_key(call)
            o, last = self.agg.rates.olla.get(key), self.peers.get(key)
            if o is None and last is None:
                return None
            opt = self.agg.rates.choose(key)
            return opt.mode, opt.rate, None if o is None else o.est, None if last is None else last[0], None if last is None else last[1]

    def poll(self):
        with self.medium.lock:
            now = self.medium.now()
            self.medium.advance(now)
            out = []
            while self.inbox and self.inbox[0][0] <= now:
                _, _, f, meta = heapq.heappop(self.inbox)
                if not 0 <= meta.get("src_ssid", 0) <= cs.MAX_SSID_CODE:      # invalid header (task 0093 A.2): not delivered, counted
                    self.rx_counts["rx_invalid_ssid"] += 1
                    continue
                ours = self._is_ours(meta["dest_hash"])
                if not ours and self.rx_filter:
                    self.rx_counts["rx_filtered"] += 1
                    continue
                if not ours:
                    self.rx_counts["rx_foreign"] += 1
                    meta = dict(meta, foreign=True)
                got = self._deliver(f, meta)
                if got is not None:
                    self._note(got[1])
                    out.append(got)
            return out

    @property
    def max_burst_bytes(self):
        return self.agg.max_burst_bytes

    @property
    def max_burst_airtime_s(self):
        return self.agg.max_burst_airtime_s

    @property
    def max_frame(self):
        """Largest single frame accepted: fits the burst limits in the current mode (Aggregator.max_frame)."""
        return self.agg.max_frame()

    def set_burst_limits(self, max_burst_bytes=None, max_burst_airtime_s=None):
        with self.medium.lock:
            try:
                self.agg.set_limits(max_burst_bytes, max_burst_airtime_s)
            except ValueError:
                return False
            return True

    def set_min_ack_delay(self, delay_s):
        with self.medium.lock:
            return super().set_min_ack_delay(delay_s)

    def set_hw_profile(self, hw):
        """Switch the timing profile of the whole medium (both stations share the radio chain model); also sets the minimum ACK delay to the
        profile's value (a later set_min_ack_delay overrides it)."""
        hw = hwprofile.load(hw)
        with self.medium.lock:
            self.medium.hw = hw
            self.medium.prep_s, self.medium.rx_latency_s = hw.prep_s, hw.rx_latency_s
            for s in self.medium.stations:
                s.hw, s.env.hw = hw, hw
                s.min_ack_delay_s = limits.check_ack_delay(hw.min_ack_delay_s)
        return True

    def set_decode_model(self, c0_s, c1_s_per_bit, c2_s_per_symbol, k, m_s, peer=None, streaming=None):
        """Static decode model of the peer for the ACK-ready rule (task 0071): replaces the model fields of the medium's profile (timing and the
        minimum ACK delay stay); the profile becomes 'custom'. Values as `tnc.limits.check_decode_model`; False (nothing changed) when out of range.
        `peer`: reserved for the per-callsign table of `hw_for_peer`; anything but None returns False today. `streaming`: None keeps the flag."""
        if peer is not None:
            return False
        try:
            c0, c1, c2, k, m = limits.check_decode_model(c0_s, c1_s_per_bit, c2_s_per_symbol, k, m_s)
        except ValueError:
            return False
        with self.medium.lock:
            old = self.medium.hw
            hw = replace(old, name="custom", decode_c0_s=c0, decode_c1_s_per_bit=c1, decode_c2_s_per_symbol=c2, ack_ready_k=k,
                         ack_ready_margin_s=m, decode_streaming=old.decode_streaming if streaming is None else bool(streaming))
            self.medium.hw = hw
            for s_ in self.medium.stations:
                s_.hw, s_.env.hw = hw, hw
        return True

    def _policy(self, create=False):
        pol = self.agg.rates.policy
        if pol is None and create:
            pol = self.agg.rates.policy = RateStart(expiry="cost")      # a per-peer override on a legacy station: ageing with the profile's T_valid
        return pol

    def set_profile(self, name):
        """fixed / mobile / auto / legacy (None = legacy). legacy removes the policy (behaviour before task 0048); the others keep first contact and
        expiry of an existing policy (a new one: b2, cost) and set the constants and the detector (auto: on)."""
        name = "legacy" if name is None else name
        if name not in STATION_PROFILES:
            return False
        with self.medium.lock:
            if name == "legacy":
                self.agg.rates.policy = None
                return True
            pol = self.agg.rates.policy or make_policy(name)
            pol.set_local("fixed" if name == "auto" else name)
            pol.detect = name == "auto"
            self.agg.rates.policy = pol
        return True

    def set_peer_profile(self, peer, name):
        if name not in (None, "fixed", "mobile"):
            return False
        with self.medium.lock:
            self._policy(create=True).set_peer(hop_key(peer), name)
        return True

    def peer_profile(self, peer):
        pol, key = self._policy(), hop_key(peer)
        if pol is None:
            return None
        h = pol._hop(key)
        src = "override" if h.override is not None else ("detector" if pol.effective(key) == "mobile" and pol.local != "mobile" else "local")
        age = pol.age(key, self.medium.now())
        return pol.effective(key), src, None if age == float("inf") else age

    def set_mode(self, mode, rate):
        """mode None: automatic (rate controller per next hop); a ladder index fixes mode and rate (rate None = 28.3 ksym/s)."""
        self.mode, self.rate = mode, rate
        self.agg.rates.set_force(None if mode is None else (mode, 0 if rate is None else rate))
        return True

    def idle(self):
        return not len(self.agg) and not self.inbox


def radio_pair(snr_db=22.0, fd_hz=5.0, seed=1, mode=None, rate=None, clock=time.monotonic, time_scale=1.0, profile=None, calls=("OE3AAA", "OE3BBB"), hw=None, **kw):
    """Two stations over one medium. snr_db: SNR in 34 kHz (the olla convention); fd_hz > 0: Rayleigh fading (independent per direction,
    `time_scale` > 1 runs it faster than real time), 0 or None: constant SNR. calls: the stations' callsigns (source of the burst header). mode/rate: fixed ladder index and rate index, None: automatic.
    **kw go to RadioLink (aggregate, ack_policy, exact, lossless, max_burst_bytes, max_burst_airtime_s, on_result) and RadioMedium (prep_s, rx_latency_s,
    retry_max via medium kwargs 'medium'). hw: tnc.hwprofile profile (name, file or HwProfile; default protocol)."""
    medium = RadioMedium(clock, hw=hwprofile.load(hw), **kw.pop("medium", {}))
    mk_emu = None
    if fd_hz:
        from sounder.channel_emu import Emulator
        mk_emu = lambda s: Emulator(226_400.0, fd_hz, s, profile)       # noqa: E731
    force = None if mode is None else (mode, 0 if rate is None else rate)
    a = RadioLink(medium, "A", Channel(snr_db, mk_emu(seed) if mk_emu else None, time_scale), seed, force=force, callsign=calls[0], **kw)
    b = RadioLink(medium, "B", Channel(snr_db, mk_emu(seed + 1000) if mk_emu else None, time_scale), seed + 1000, force=force, callsign=calls[1], **kw)
    a.mode, a.rate, b.mode, b.rate = mode, rate, mode, rate
    a.peer_key, b.peer_key = a.peer_key or hop_key(b.local_calls[0]), b.peer_key or hop_key(a.local_calls[0])     # heard bursts (tnc.ratestart, policies only)
    return a, b
