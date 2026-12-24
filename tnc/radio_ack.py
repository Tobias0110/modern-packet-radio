# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Radio-level burst ACK and retry below the aggregator (task 0040 item 2; design: docs/tnc-design.md sections 1, 5, 6, 11 item 1).

After every burst that asks for it the receiver answers with the header-only ACK of frame v1 (type 1, sequence = that of the data burst,
bytes 16-17 = bitmap of the codewords of the burst it just received whose CRC was correct, bit j = codeword j of THAT burst). The sender
  * repeats only the failed codewords at once (same sequence number, payload = the missing codewords in order; the equal split of frame
    v1 gives back the original codeword sizes, see `RxAssembly.infer_indices`), up to `retry_max` = 3 times;
  * repeats the same codewords when the header or the ACK is lost (no ACK within turn-around + ACK air time + margin, counted from the END
    of its burst: `airtime.ACK_TIMEOUT_S` for the protocol profile; since task 0071 `HwProfile.ack_timeout_for(burst)`, which adds the
    receiver's decode time f(burst) x (1 + k) when the profile has a decode model; an ACK that comes later is a lost ACK: the sender repeats
    and the receiver sees a duplicate, which `RxAssembly.on_attempt` and `tnc.pack.unpack` deliver once);
  * never mixes next hops (a burst is one group) and does not wait for a new LBT back-off inside the exchange: the ACK and the retries
    belong to the exchange that won the channel (ADR 0020, update of 2026-10-30; bounded by retry_max);
  * reports one `BurstResult` to the TNC: acknowledged / retries / gave up, with the SINR report.
The receiver delivers the frames of a burst in order when the burst is complete, or (partial delivery, offset rule of tnc.pack) the
frames wholly in good codewords when the sender gave up; in a real receiver that is a hold timer of the exchange or the next burst of the
same source; the emulator knows the end of the exchange.

**Specification role (task 0093, design note docs/cpp-port/design-note-receiver-ack-20261212.md):** `RxAssembly.ack_wanted` is the specification of the receiver's ACK rule (step 1, ported to the C++ `BurstTransceiver`); `TxExchange` is the specification of step 2 (the sender's side of the exchange).

`TxExchange` and `RxAssembly` are the pure state machines the native module needs; `run_exchange` plays one exchange against an
environment `env` that draws the losses (the emulator link, the study oracle): env.hdr_ok(opt, t, d), env.cw_ok(opt, n, t, d),
env.ack_ok(t, hdr_ok), env.report(t); t = start of the burst, d = its duration. Optional hooks of an env (task 0086, the IQ loop of sim/iqloop; ChannelEnv has
none, so nothing changes for it): env.on_transmission(burst, codewords, t, d, probe) before the draws of a transmission, env.ack_detect_s() after a received ACK.
"""
from dataclasses import dataclass, field

from . import airtime, pack
from .hwprofile import PROTOCOL
from .ratestart import HEADER_OFFSET_DB

ACKED, GAVE_UP, SENT, UNREACHABLE = "acked", "gave_up", "sent", "unreachable"


@dataclass
class BurstResult:
    """Per-burst report to the TNC."""
    seq: int
    key: str
    n_frames: int
    n_codewords: int
    status: str                     # 'acked' (all codewords confirmed), 'gave_up' (retries exhausted), 'sent' (no ACK requested)
    transmissions: int              # number of times the burst (or part of it) was sent
    snr34_db: float = None          # SINR report of the last ACK received (SNR in 34 kHz), None if no ACK
    t_start: float = 0.0
    t_end: float = 0.0
    delivered: int = 0              # frames that reached the receiving TNC
    lost_frames: int = 0
    acked_cw: tuple = ()            # codewords of the burst the sender knows to be received (all of them when 'acked'); a native message is
    air_s: float = 0.0              # delivered iff all codewords it touches are in here (tnc.pack.item_codewords); air time of the exchange
    probe: bool = False             # header-only ping (tnc.ratestart); status 'acked' or 'unreachable' (no ACK in the ping's tries)
    reason: str = ""                # 'unreachable' for a failed ping
    failed_frames: list = field(default_factory=list)   # TxFrames failed fast by an unreachable ping (filled by the exchange's owner)

    @property
    def retries(self):
        return max(0, self.transmissions - 1)


class TxExchange:
    """Sender side of one burst: which codewords to send next and what an ACK, a timeout or the end of the tries means.

    The specification of step 2 of the design note (the sender's side of the exchange in the `BurstTransceiver`)."""

    def __init__(self, n_codewords, ack_requested, retry_max=3):
        self.n_cw, self.ack_requested, self.retry_max = n_codewords, ack_requested, retry_max
        self.pending, self.sent, self.attempts, self.status = list(range(n_codewords)), [], 0, None
        self.transmissions = 0

    def next_codewords(self):
        """Codewords (indices into the original burst) for the next transmission."""
        self.sent = list(self.pending)
        self.transmissions += 1
        return list(self.sent)

    def on_sent_without_ack(self):
        self.status = SENT
        return self.status

    def on_ack(self, bitmap):
        """ACK received. bitmap: bit j = codeword j of the burst just sent (the j-th entry of `sent`) was correct. -> status or None (retry)."""
        self.pending = [c for j, c in enumerate(self.sent) if not (bitmap >> j) & 1]
        if not self.pending:
            self.status = ACKED
            return self.status
        return self._failed()

    def on_timeout(self):
        """No ACK in the ACK slot (header or ACK lost): the same codewords are sent again."""
        return self._failed()

    def _failed(self):
        self.attempts += 1
        if self.attempts > self.retry_max:
            self.status = GAVE_UP
            return self.status
        return None


class RxAssembly:
    """Receiver side of one burst: collects codewords over the attempts, builds the ACK bitmaps, delivers frames.

    `ack_wanted` is the specification of the receiver's ACK rule (step 1 of the design note, ported to the `BurstTransceiver`)."""

    def __init__(self, sizes):
        self.sizes, self.parts = list(sizes), [None] * len(sizes)
        self.last_set = list(range(len(sizes)))        # codewords of the last attempt whose header was seen

    @property
    def missing(self):
        return [i for i, p in enumerate(self.parts) if p is None]

    @property
    def complete(self):
        return not self.missing

    def infer_indices(self, sizes_in_burst):
        """Original codeword indices carried by a repeat burst whose equal split gave `sizes_in_burst` (user bytes): the set of the
        last attempt (ACK lost, the sender repeats it) or the set still missing here (ACK received). None if neither fits."""
        for cand in (self.last_set, self.missing):
            if cand and [self.sizes[i] for i in cand] == list(sizes_in_burst):
                return list(cand)
        return None

    def on_attempt(self, indices, ok_flags, codewords=None):
        """A burst with header decoded carrying codewords `indices` arrived; ok_flags[j] = CRC of its j-th codeword. Returns the ACK
        bitmap (bit j = j-th codeword of this burst)."""
        self.last_set = list(indices)
        bitmap = 0
        for j, (c, ok) in enumerate(zip(indices, ok_flags)):
            if ok:
                bitmap |= 1 << j
                self.parts[c] = codewords[j] if codewords is not None else b""
        return bitmap

    def ack_wanted(self, n_codewords_in_burst, codeword0=None, probe=False):
        """Does the receiver answer this transmission? The flag in codeword 0 when it was decoded, else: yes for a burst of more than one
        codeword. (Repeats carry no codeword 0 unless it is among the missing ones: the receiver acknowledges every repeat it sees.)
        probe (task 0048): a header-only data burst (type 0, payload mode id 15) has no codeword 0 and is always acknowledged."""
        if probe:
            return True
        return pack.ack_requested(codeword0) if codeword0 is not None else n_codewords_in_burst > 1

    def frames(self):
        return pack.unpack(self.parts)


def attempt_airtime(burst, codewords):
    n = burst.n_user if len(codewords) == len(burst.codewords) else max(1, sum(burst.sizes[c] for c in codewords))
    return airtime.burst_s(n, burst.opt.mode, burst.opt.rate)


@dataclass
class Outcome:
    result: BurstResult
    t_end: float                    # the channel is free again
    t_deliver: float                # frames reach the receiving KISS port (before the receive latency)
    frames: list                    # items delivered (kind, bytes of tnc.pack), in order
    air_s: float = 0.0
    bursts: int = 0                 # data bursts on the air (attempts)
    ack_bursts: int = 0
    cw_sent: int = 0
    cw_lost: int = 0
    attempts: list = field(default_factory=list)   # (t_start, t_end, n_codewords, hdr_ok) per transmission
    late_acks: int = 0              # ACKs that were sent but started after the sender's time-out (task 0071: spurious time-outs, the receiver then holds a duplicate)
    rx_cw: tuple = ()               # codewords the receiver holds at the end (received with a good CRC in some attempt)


def run_exchange(burst, t0, env, rates=None, retry_max=3, flag_rule=True, min_ack_delay_s=0.0, probe_answers=True, hw=PROTOCOL, peer_hw=None,
                 ready_fn=None):
    """One burst with ACK and retries starting at time t0 against env; see the module docstring. `rates` gets the ACK feedback.
    flag_rule: the receiver decides whether to answer from the ACK flag in codeword 0 (tnc.pack); False: it answers whenever the header was
    decoded (the study of task 0037 assumed that). min_ack_delay_s: the setting of tnc.limits, both stations use it: the ACK starts at least that
    long after the end of the burst, the ACK time-out grows by the same extra wait (`airtime.ack_delay_extra_s`). An explicit ping (`burst.tries` > 0,
    task 0049) makes that many transmissions; `probe_answers` False: the partner hears it but does not answer (ARDOP ENABLEPINGACK false).
    ACK as soon as ready (task 0071): the receiver starts its ACK at a = max(TA/2, min_ack_delay_s, r), r = its decode-ready time after the end of the
    burst = `peer_hw.decode_ready_s(burst)` (peer_hw = the receiver's profile, default `hw`; in the real system the device-time event decode_ready of
    the receive module), `ready_fn(r_model, mode, rate, n_user)` -> r replaces it (spread, chip delay, the true decode time against the fitted one);
    the sender waits `hw.ack_timeout_for(burst)` (its static belief about the peer; ONE setting for all peers, a per-callsign table would pass the
    peer's profile as `hw` here, see RadioLink.hw_for_peer). a + ACK later than the time-out = lost ACK (the existing time-out path). Header-only
    probes have no decode time (r = 0). With zero coefficients (protocol) the numbers are those of before."""
    rx_hw = hw if peer_hw is None else peer_hw
    extra = rx_hw.probe_ack_extra_s(min_ack_delay_s)       # the receiver's ACK slot of a header-only probe (tnc.hwprofile: turn-around, ACK slot, time-out; the output latency of its stream)
    slack = hw.probe_slack_s if getattr(burst, "probe", False) else 0.0
    probe = getattr(burst, "probe", False)
    if probe:
        retry_max = rates.policy.ping_tries - 1 if rates is not None and getattr(rates, "policy", None) is not None else 2
        if getattr(burst, "tries", 0):
            retry_max = burst.tries - 1
    ex = TxExchange(len(burst.codewords), burst.ack_requested or probe, retry_max)
    rx = RxAssembly(burst.sizes)
    out = Outcome(None, t0, t0, [])
    t, t_full, t_last, snr_rep = t0, None, t0, None
    while True:
        cws = ex.next_codewords()
        d = hw.ack_s if probe else attempt_airtime(burst, cws)
        t_att = t
        if hasattr(env, "on_transmission"):                        # hook (task 0086, IQ loop test): the env sees what is sent; ChannelEnv has none
            env.on_transmission(burst, cws, t, d, probe)
        out.bursts += 1
        out.air_s += d
        out.cw_sent += len(cws)
        hdr_ok = env.hdr_ok(burst.opt, t, d)
        cw_ok = [] if probe else env.cw_ok(burst.opt, len(cws), t, d)
        out.cw_lost += sum(not v for v in cw_ok)
        out.attempts.append((t, t + d, len(cws), hdr_ok))
        t += d
        t_last = t
        bitmap = None
        if hdr_ok:
            bitmap = rx.on_attempt(cws, cw_ok, [burst.codewords[c] for c in cws])
            if rx.complete and t_full is None:
                t_full = t
        if not ex.ack_requested:
            ex.on_sent_without_ack()
            break
        answers = hdr_ok
        if probe:
            answers = hdr_ok and probe_answers and rx.ack_wanted(0, probe=True)
        elif flag_rule and hdr_ok and ex.transmissions == 1:         # first transmission: the receiver reads the ACK flag of codeword 0
            answers = rx.ack_wanted(len(cws), burst.codewords[0] if cw_ok[0] else None)
        ack_ok = env.ack_ok(t, answers)
        if probe:
            ack_extra, t_out = extra, hw.probe_timeout_s(min_ack_delay_s)     # header-only probe: no decode, the old slot and time-out (plus the output latency)
        else:
            n_send = burst.n_user if len(cws) == len(burst.codewords) else max(1, sum(burst.sizes[c] for c in cws))
            r = rx_hw.decode_ready_s(burst.opt.mode, burst.opt.rate, n_send)
            if ready_fn is not None:
                r = ready_fn(r, burst.opt.mode, burst.opt.rate, n_send)
            ack_extra = rx_hw.ack_delay_extra_s(min_ack_delay_s, r + rx_hw.tx_output_latency_s)   # a = max(TA/2, min_ack_delay_s, r + L) = TA/2 + ack_extra
            t_out = hw.ack_timeout_for(burst, n_send, min_ack_delay_s)
            if ack_ok and hw.ta_s / 2 + ack_extra + hw.ack_s > t_out + 1e-12:
                ack_ok = False
                out.late_acks += 1                                 # the ACK starts after the sender gave up (spurious time-out): lost, the receiver sees a duplicate
        if ack_ok:
            out.ack_bursts += 1
            out.air_s += hw.ack_s
            t += hw.ta_s + ack_extra + hw.ack_s + slack
            if hasattr(env, "ack_detect_s"):                       # hook (task 0086): the sender's own detection of the ACK; ChannelEnv has none
                t += env.ack_detect_s()
        else:
            t += t_out + slack                                     # timeout counted from the end of the burst: the ACK slot passed
        if ack_ok:
            snr_rep = env.report_hdr(t_att + airtime.HEADER_S / 2) if probe else env.report(t)      # a probe's report: header SINR (Es/N0 at the base rate), measured when the header arrived
        if probe:
            if rates is not None and ack_ok:
                rates.update_probe(burst.key, True, snr_rep, t)
        elif rates is not None and not burst.bcast:
            kw = {"now": t} if getattr(rates, "policy", None) is not None else {}
            rates.update(burst.key, ack_ok, cw_ok if ack_ok else (), snr_rep if ack_ok else None, **kw)
        if ack_ok:
            if ex.on_ack(bitmap) is not None:
                break
        elif ex.on_timeout() is not None:
            break
    out.rx_cw = tuple(i for i, p in enumerate(rx.parts) if p is not None)
    out.t_end = t if ex.ack_requested else t + hw.ta_s / 2
    if probe:
        res_status = UNREACHABLE if ex.status == GAVE_UP else ex.status
        if res_status == UNREACHABLE and rates is not None and not getattr(burst, "tries", 0):         # an explicit ping that stays unanswered says nothing about the estimate
            rates.probe_failed(burst.key)
        pol = getattr(rates, "policy", None)
        snr34 = None if snr_rep is None else snr_rep - HEADER_OFFSET_DB - (pol.report_bias() if pol is not None else 0.0)
        out.t_deliver, out.frames = t, []
        out.result = BurstResult(burst.seq, burst.key, 0, 0, res_status, ex.transmissions, snr34, t0, out.t_end, 0, 0, air_s=out.air_s, probe=True,
                                 reason="unreachable" if res_status == UNREACHABLE else "")
        return out
    out.t_deliver = t_full if t_full is not None else t_last
    out.frames = rx.frames()
    out.result = BurstResult(burst.seq, burst.key, len(burst.frames), len(burst.codewords), ex.status, ex.transmissions, snr_rep,
                             t0, out.t_end, len(out.frames), len(burst.frames) - len(out.frames),
                             tuple(sorted(set(range(len(burst.codewords))) - set(ex.pending))) if burst.ack_requested else (), out.air_s)
    return out
