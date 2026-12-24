# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""IQ medium of the two-modem loop test (task 0086 item D.5): the loss and timing draws of `tnc.radio_ack.run_exchange` replaced by real IQ.

The link layer runs unchanged: `tnc.radiolink.RadioMedium` serialises the exchanges, the aggregator builds the bursts, `run_exchange` runs the ACK /
retry state machine. Each station's `env` (normally `radiolink.ChannelEnv`, which draws losses from the PER tables) is an `IqEnv` here: for every
transmission of `run_exchange` it has the sender's C++ modem build the burst, carries it through the chip model and the radio link into the other
station's receive stream, runs that station's C++ RX chain until the burst is decoded, and answers hdr_ok / cw_ok from the decode; ack_ok builds the
receiver's real ACK (frame_v1.ack_for: bitmap of the decoded codewords, its measured SINR) and decodes it at the sender. Hooks used (no behaviour change
for ChannelEnv, which has none of them): `env.on_transmission(...)` and `env.ack_detect_s()` in run_exchange, `env.ready_fn` passed by RadioMedium._exchange.

Timing ("real"): true time = the link layer's virtual time. The receiver's ACK is requested at max(its observed burst end + max(TA/2, min ACK delay),
decode complete + decode time + ACK build), where "decode complete" is the stream position the C++ chain reports (scan wait, look-ahead, hand-over,
block granularity) and the decode time is `timing.DecodeTime`. The value `ready_fn` hands to run_exchange is chosen so that run_exchange's ACK end
(burst end + max(TA/2, r) + ACK) is the end of the real ACK in the SENDER's receive stream: its late-ACK rule then is the time-out in stream time.
`ack_detect_s` adds the sender's own detection of the ACK (its scan, look-ahead, decode) after the ACK end + TA/2 that run_exchange counts. ack_rule
(the two readings of analysis/results/scan_wait_0081): "stream" (default, the time-out in stream time): an ACK whose end lies in the sender's stream
before the time-out counts, its detection only delays the sender's next step; "host": only an ACK the sender's chain has decoded (plus its decode time)
by the time-out counts (else lost: the retry path). On the time-out
path run_exchange continues at burst end + time-out (unchanged). "ideal": the decode outcome is real, every time is the model's (ready_fn returns the
model's r, ack_detect_s 0); bursts are placed in the streams with a guard gap after the previous decode (the stream positions are not the link times).
"""
import math
from dataclasses import dataclass, field

import numpy as np

from modem import olla
from sim import cmp as CMP
from sounder import frame_v1 as F
from tnc import airtime, callsign as cs
from tnc.aggregator import hop_hash
from tnc.radio_ack import ACKED, GAVE_UP, SENT, UNREACHABLE, BurstResult, Outcome, RxAssembly, TxExchange, attempt_airtime
from tnc.ratestart import HEADER_OFFSET_DB

from .chip import RxStream, StationClock, VaryingPaths, apply_link, noise_sigma2, tx_start

FIND_MAX_S = 0.6            # longest search for the decode of a burst after its end in the receive stream (the chain's worst case is about 0.17 s at scan 100 ms)
IDEAL_GUARD_S = 0.05        # ideal timing: stream gap between the end of the previous search and the next burst


class _Ch:
    """Stand-in for ChannelEnv.ch (RadioMedium._exchange reads snr34 for the frame meta): the nominal SNR in 34 kHz of the run."""

    def __init__(self, snr34):
        self.snr34_db = snr34

    def snr34(self, t):
        return np.full(np.atleast_1d(np.asarray(t, float)).shape, self.snr34_db)


@dataclass
class Station:
    name: str
    server: object
    clock: StationClock
    stream: RxStream
    callsign: str = ""


@dataclass
class World:
    """Both stations, the channel scenario and the run's counters and per-attempt log (the table's timing terms)."""
    a: Station
    b: Station
    chip: object
    scenario: str
    esn0_db: float
    decode: object
    timing: str = "real"
    ack_rule: str = "stream"
    rng: np.random.Generator = None
    log: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    ack_layer: bool = True          # step 1 on the layer (task 0096 D): the receiver's ACK decision, timing and samples come from its BurstTransceiver
    phantom_acks: bool = False      # reproduce the harness of tasks 0086-0095: an ACK on the air even where the layer's decision is not to answer
    exchange: str = "python"        # "python": tnc.radio_ack.run_exchange (the Python state machine); "cpp": the sender's side runs in the layer (task 0097 D.5)
    varying: object = None          # VaryingPaths of the transfer (channel "varying" / "varying_norm", task 0088 B.3), else None

    def count(self, k, n=1):
        self.counts[k] = self.counts.get(k, 0) + n

    def paths(self):
        """One channel draw (sim/cmp.py), applied to both directions of one attempt (reciprocity, as tnc.radiolink); with a time-varying channel the
        one realisation of the transfer (each burst sees it at its own air time, the ACK too)."""
        if self.scenario == "AWGN":
            return None
        if self.varying is not None:
            return self.varying
        d, a = CMP.draw_channel(self.rng, CMP.PROFILES[self.scenario])
        return [(float(di), complex(ai)) for di, ai in zip(d, a)]


def _dev_of_core(core, srv):
    return core * srv.down / srv.up


class IqEnv:
    """The `env` of run_exchange for the direction tx -> rx (see the module docstring)."""

    def __init__(self, world, tx, rx, link):
        self.w, self.tx, self.rx, self.link = world, tx, rx, link
        self.hw = link.hw
        self.ch = _Ch(world.esn0_db - 10 * math.log10(olla.REF_BW / F.PAYLOAD_RATES[0]))
        self.cur = None
        self.peer_link = None           # the receiving RadioLink (attach): its local calls give the ACK's source (task 0093)
        self.cpp = world.exchange == "cpp"
        if self.cpp:                    # the hook of RadioMedium._exchange (task 0097 D.5): the exchange of this station runs in its BurstTransceiver
            self.run_exchange = self._run_exchange_cpp

    # ------------------------------------------------------------ the transmission
    def on_transmission(self, burst, cws, t, d, probe):
        self.flush()
        w, p = self.w, self.w.chip
        if probe:
            user, has_payload = b"", False
        else:
            user, has_payload = b"".join(burst.codewords[c] for c in cws), True
            sizes = airtime.codeword_user_sizes(len(user))
            if sizes != [burst.sizes[c] for c in cws]:
                w.count("finding_codeword_split_differs")
        src_base, src_code = cs.split(burst.src or self.link.local_calls[0])        # task 0093: base in the source field, SSID code in byte 19
        h = dict(type=F.TYPE_DATA, source=src_base, dest=hop_hash(burst.key), seq=burst.seq & 0xFFFF, sinr=255, src_ssid=src_code,
                 mode=burst.opt.mode, rate=burst.opt.rate)
        iq, _, n_core = self.tx.server.tx_burst(h, user, has_payload)
        d_real = n_core / F.FS
        if abs(d_real - d) > 1e-9:
            w.count("finding_airtime_model_differs")
            w.counts["airtime_diff_max_s"] = max(w.counts.get("airtime_diff_max_s", 0.0), abs(d_real - d))
        t_air = tx_start(t, self.tx.clock, p)
        _blind(self.tx, t_air, d_real, p)
        self._on_air(burst, cws, t, d, probe, user, has_payload, h, src_code, iq, d_real, t_air)

    def _on_air(self, burst, cws, t, d, probe, user, has_payload, h, src_code, iq, d_real, t_air):
        """The burst `iq` (device rate) leaves the sender's antenna at true time t_air: through the radio link into the receiver's stream, the receiver's chain
        runs until the burst has a verdict. Shared by the Python exchange (on_transmission) and the C++ exchange (task 0097 D.5, `_cpp_transmission`)."""
        w, p = self.w, self.w.chip
        paths = w.paths()
        first, y = apply_link(iq, paths, self.tx.clock, self.rx.clock, t_air, p, w.rng)
        st = self.rx.stream
        if w.timing == "ideal":
            first = max(first, st.fed + int(IDEAL_GUARD_S * p.device_rate))
        first = st.add(first, y)
        fs_rx = self.rx.clock.fs(p)
        end_dev = first + len(y)
        n_send = len(user) if has_payload else 0
        t_out = (self.hw.probe_timeout_s(self.link.min_ack_delay_s) if probe else
                 self.hw.ack_timeout_for(burst, n_send, self.link.min_ack_delay_s))
        if w.timing == "ideal":
            limit = end_dev + int(FIND_MAX_S * fs_rx)
        else:   # the next signal on this stream cannot come before the sender's time-out (its retry) + its chip delays
            limit = min(end_dev + int(FIND_MAX_S * fs_rx), int((t + d + t_out + p.rx_filter_delay_s + p.tx_filter_delay_s) * fs_rx))
        if w.ack_layer and w.timing != "ideal":
            self._prepare_layer_ack(mode=burst.opt.mode, rate=burst.opt.rate, n_send=n_send, has_payload=has_payload, fs_rx=fs_rx)
        ev = self._find(self.rx, first, end_dev, limit, lambda e: e.type == F.TYPE_DATA)
        fade_db = None
        if isinstance(paths, VaryingPaths):
            w.count("varying_bursts")
            fade_db = round(float(paths.power_db_at(t_air + d / 2)[0]), 2)       # total tap power at the burst's middle
        c = dict(fade_db=fade_db, t=t, d=d, d_real=d_real, t_air=t_air, probe=probe, n_send=n_send, mode=burst.opt.mode, rate=burst.opt.rate, ncw=len(cws), paths=paths,
                 hdr=False, cw=[False] * len(cws), ev=ev, t_out=t_out, user=user, cws=list(cws), burst=burst, seq=burst.seq & 0xFFFF, src=h["source"], src_ssid=src_code,
                 tries=int(getattr(burst, "tries", 0) or 0))
        w.count("attempts")
        if ev is None:
            w.count("not_decoded_before_timeout" if limit < end_dev + int(FIND_MAX_S * fs_rx) else "not_decoded")
        else:
            ok = (ev.header_ok and ev.seq == h["seq"] and ev.source == h["source"].upper() and ev.src_ssid == h["src_ssid"] and ev.dest == h["dest"] and
                  (probe and ev.status == "HEADER_ONLY" or not probe and ev.status == "PAYLOAD_DECODED" and ev.mode == h["mode"] and ev.rate == h["rate"]))
            if ev.header_ok and not ok:
                w.count("finding_header_fields_differ")
            c["hdr"] = ok
            if ok and not probe:
                flags = ev.cw_ok[:len(cws)] + [False] * (len(cws) - len(ev.cw_ok))
                parts = _split(ev.user, airtime.codeword_user_sizes(len(user)))
                for j, cw in enumerate(cws):
                    if flags[j] and parts[j] != burst.codewords[cw]:
                        flags[j] = False
                        w.count("finding_crc_ok_bytes_differ")
                c["cw"] = flags
                w.count("cw_sent", len(cws))
                w.count("cw_lost", sum(not f for f in flags))
            c["t_end_rx"] = ev.end / (self.rx.server.up / self.rx.server.down) / fs_rx if ev.end >= 0 else None
            c["t_done"] = ev.done_dev / fs_rx
            c["t_decoded"] = c["t_done"] + w.decode.decode_s(c["mode"], c["rate"], max(1, n_send), has_payload)
        self.cur = c

    def _prepare_layer_ack(self, mode, rate, n_send, has_payload, fs_rx):
        """Step 1 on the layer (task 0096 D): the receiver's layer answers on its own. Its operating state (the calls, the times of the hardware profile) and the
        per-burst decode latency (decode time + ACK build, `timing.DecodeTime`; the layer adds it to the block end that finished the decode) are set before the
        burst is fed. The device-rate time base is the station's own clock (fs_rx)."""
        srv, w = self.rx.server, self.w
        calls = [(F.address_hash(x), cs.split(x)[0].encode("ascii"), cs.split(x)[1]) for x in (self.peer_link.local_calls if self.peer_link else [self.rx.callsign])]
        sm = lambda sec: int(round(sec * fs_rx))                                  # noqa: E731
        srv.configure(calls, sm(self.hw.ta_s), sm(self.hw.ack_s), sm(self.link.min_ack_delay_s), sm(1e4), self._decode_cfg(self.hw, fs_rx) if self.cpp else None)
        srv.t.step_set_decode_latency(int(math.ceil((w.decode.decode_s(mode, rate, max(1, n_send), has_payload) + w.decode.ack_build_s + self.hw.tx_output_latency_s) * fs_rx)))
        srv.acks.clear()

    def _find(self, stn, first, end, limit, want):
        """Feeds stn's stream until the burst placed at device samples [first, end) has a verdict, or the stream reaches `limit`; returns its event or None.

        Belongs to the burst (task 0091 H.1): an event of the wanted type whose start lies within 4096 device samples of `first` (the duplicate candidates of
        one burst start 15-770 core samples apart, the bursts of a run are far further apart). Verdict: the first event of the burst with header_ok (decoded)
        wins over every earlier failed one (HEADER_FAILED, NO_HEADER, ...; a header-ok event that fails later, e.g. PAYLOAD_TRUNCATED, is a verdict as
        before). The feed stops at the chunk where a decoded event of the burst appears (the same stop as before for a burst whose first event is decoded).
        After a failed event of the burst the feed goes on until a decoded one appears, `limit`, or `cutoff`: a duplicate candidate comes from the next scan
        window (at most one scan period after the failed candidate's scan; the effective window is below 2 scan periods) and is decoded in the block in
        which the stream has reached max(the failed event's block, the burst end), so no candidate of the burst can appear after
        max(done_dev of the failed event, end) + 2 scan periods + one block. If nothing decodes, the first failed event is returned."""
        srv = stn.server
        fs = srv.device_rate

        def mine(e):
            return abs(_dev_of_core(e.start, srv) - first) < 4096 and want(e)

        def won(n):
            return any(mine(e) and e.header_ok for e in n)
        evs = stn.stream.feed_until(limit, stop=lambda n: any(mine(e) for e in n))
        failed = [e for e in evs if mine(e) and not e.header_ok]
        if failed and not won(evs):
            cutoff = max(max(e.done_dev for e in failed), end) + int(2 * srv.scan_ms * 1e-3 * fs) + srv.block
            target = min(limit, cutoff)
            while stn.stream.fed < target and not won(evs):
                evs += stn.stream.feed_until(target, stop=won)
        hit = [e for e in evs if mine(e)]
        ok = [e for e in hit if e.header_ok]
        others = [e for e in evs if not mine(e)]
        if others:
            self.w.count("events_unattributed", len(others))
        if len(hit) > len(ok):
            self.w.count("events_failed_same_burst", len(hit) - len(ok))
        if len(ok) > 1:
            self.w.count("finding_burst_decoded_twice")
        return ok[0] if ok else (hit[0] if hit else None)

    # ------------------------------------------------------------ run_exchange's draws
    def hdr_ok(self, opt, t, d):
        return self.cur["hdr"]

    def cw_ok(self, opt, n, t, d):
        return list(self.cur["cw"][:n])

    def ack_ok(self, t, hdr_ok):
        """t = the end of the data burst on the link clock; hdr_ok = the receiver answers. Runs the real ACK (see the module docstring)."""
        c, w, p = self.cur, self.w, self.w.chip
        c.update(ack=False, r_ret=None, post=0.0)
        if not hdr_ok or not c["hdr"]:
            return False
        ev = c["ev"]
        if c["probe"]:
            sinr = ev.sinr_hdr_db
        else:
            sinr = next((v for v in (ev.sinr_pay_db, ev.sinr_pilot_db, ev.sinr_hdr_db) if np.isfinite(v)), None)
        # the ACK's source is the receiver's local call that was addressed (task 0093 A.3): the receiving link's call whose hash is the burst's destination
        me = next((x for x in self.peer_link.local_calls if F.address_hash(x) == c["burst"].dest_hash), None) if self.peer_link else None
        ah = F.ack_for(F.Header(source=c["src"], src_ssid=c["src_ssid"], seq=c["seq"]), c["cw"], source=me or self.rx.callsign or self.link.callsign,
                       sinr_db=sinr)
        floor = max(self.hw.ta_s / 2, self.link.min_ack_delay_s)
        acks = self.rx.server.acks
        # the ACK of THIS burst: (destination, sequence) of the answer and the end of the burst it answers (the event's end in device samples); the ACK of an
        # earlier attempt that the harness had given up on (decoded late by the chain's scan wait, same sequence number) is the layer's own late answer: counted,
        # not used (it left the TX ring with the others)
        end_dev = ev.end * self.rx.server.down / self.rx.server.up
        lay = next((k for k in acks if (k["dest"], k["seq"]) == (ah.dest, ah.seq) and abs(k["burst_end"] - end_dev) <= 256), None) if w.ack_layer and w.timing != "ideal" else None
        if w.ack_layer and w.timing != "ideal":
            w.count("layer_acks_other_burst", len(acks) - (lay is not None))
            if lay is None:
                # the harness of 0086-0095 put an ACK on the air for a burst whose only codeword was lost (RxAssembly.ack_wanted: a one-codeword burst without
                # codeword 0 is not answered); the layer's decision (rule 7 of design-note 4.2) does not answer it. Default: follow the layer (no ACK on the air);
                # phantom_acks=True reproduces the old harness (the Python ACK, counted as a finding).
                if not w.phantom_acks:
                    w.count("layer_no_ack")
                    return False
                w.count("finding_layer_no_ack")
        if lay is not None:
            if (lay["dest"], lay["seq"], lay["bitmap"], lay["sinr_code"]) != (ah.dest, ah.seq, ah.ack, ah.sinr):
                w.count("finding_layer_ack_header_differs")
            iq, n_core = lay["iq"], round(self.hw.ack_s * F.FS)
            t_req = lay["start"] / self.rx.clock.fs(p)
            w.count("layer_acks")
        else:
            hdr = dict(type=F.TYPE_ACK, source=ah.source.strip(), dest=ah.dest, seq=ah.seq, ack=ah.ack, sinr=ah.sinr, src_ssid=ah.src_ssid)
            iq, _, n_core = self.rx.server.tx_burst(hdr, b"", has_payload=False)
            if w.timing == "ideal":
                t_req = t + floor
            else:
                t_req = max(c["t_end_rx"] + floor, c["t_decoded"] + w.decode.ack_build_s)
        t_air = tx_start(t_req, self.rx.clock, p)
        ack_len = n_core / F.FS
        _blind(self.rx, t_air, ack_len, p)
        first, y = apply_link(iq, c["paths"], self.rx.clock, self.tx.clock, t_air, p, w.rng)
        st = self.tx.stream
        if w.timing == "ideal":
            first = max(first, st.fed + int(IDEAL_GUARD_S * p.device_rate))
        first = st.add(first, y)
        fs_tx = self.tx.clock.fs(p)
        c.update(t_req=t_req, t_ack_air=t_air, ack_len_s=ack_len)
        if abs(ack_len - self.hw.ack_s) > 1e-9:
            w.count("finding_ack_airtime_differs")
        # stream-time rule: the end of the ACK in the sender's receive stream (physical: on air + RX filter delay + its length) against the time-out
        t_end_phys = t_air + (0.0 if p.zero_offsets else p.rx_filter_delay_s) + ack_len
        if w.timing != "ideal":
            c["r_ret"] = t_end_phys - t - self.hw.ack_s
            late = (t_end_phys - t > c["t_out"] + 1e-12) if c["probe"] else \
                (self.hw.ta_s / 2 + self.hw.ack_delay_extra_s(self.link.min_ack_delay_s, c["r_ret"]) + self.hw.ack_s > c["t_out"] + 1e-12)
            if late and self.cpp:   # the C++ exchange judges the ACK itself (stream time, the chain's own end of the ACK): the ACK goes on to be decoded; this verdict is a diagnostic
                c["late_py"] = True
            elif late:          # the sender has given up before the ACK ended in its stream: it is not decoded (run_exchange's late rule fires for data)
                w.count("ack_late")
                c["late"] = True
                if c["probe"]:
                    return False
                c["ack"] = True
                return True
        limit = first + len(y) + int(FIND_MAX_S * fs_tx)
        if w.timing != "ideal" and w.ack_rule == "host":   # the sender's time-out in its stream: what its chain has not reported by then is not seen
            limit = min(limit, int((t + c["t_out"]) * fs_tx) + 1)
        # "stream": the ACK ended in time, so the sender waits for its detection (nothing else enters its stream before); if it is not decoded
        # at all the retry's ACK may land before the fed position (a conflict, counted; the table flags the row)
        ev2 = self._find(self.tx, first, first + len(y), limit, lambda e: e.type == F.TYPE_ACK)
        c["ev_ack"] = ev2
        if ev2 is None:
            w.count("ack_not_detected_by_timeout" if w.timing != "ideal" and w.ack_rule == "host" else "ack_not_found")
            return False
        exp_bits = F.ack_bitmap(c["cw"])
        ok = ev2.header_ok and ev2.status == "HEADER_ONLY" and ev2.seq == c["seq"] and ev2.dest == ah.dest
        if ok and ev2.ack != exp_bits:
            w.count("finding_ack_bitmap_differs")
            ok = False
        if not ok:
            w.count("ack_bad")
            return False
        c["ack_sinr_code"] = ev2.sinr
        t_det = ev2.done_dev / fs_tx + w.decode.decode_s(0, 0, 1, has_payload=False)
        c.update(t_ack_end_obs=t_end_phys, t_ack_det=t_det, t_ack_end_dec=ev2.end / (self.tx.server.up / self.tx.server.down) / fs_tx if ev2.end >= 0 else None)
        if w.timing != "ideal" and w.ack_rule == "host" and t_det > t + c["t_out"] + 1e-12:   # reported in time, but its header decode ends after the time-out
            w.count("ack_not_detected_by_timeout")
            return False
        c["ack"] = True
        if w.timing == "ideal":
            return True
        extra = self.hw.probe_ack_extra_s(self.link.min_ack_delay_s) if c["probe"] else self.hw.ack_delay_extra_s(self.link.min_ack_delay_s, c["r_ret"])
        c["post"] = max(0.0, t_det - (t + self.hw.ta_s + extra + self.hw.ack_s))
        return True

    # ------------------------------------------------------------ the C++ exchange (task 0097 D.5)
    @staticmethod
    def _decode_cfg(hw, fs):
        """The decode model and margin of the sender's rule (tnc/hwprofile.py `ack_timeout_for`) as the layer's `Settings.decode`, in device samples of the station's clock."""
        return dict(c0=hw.decode_c0_s * fs, c1=hw.decode_c1_s_per_bit * fs, c2=tuple(x * fs for x in hw.decode_c2_s_per_symbol), streaming=bool(hw.decode_streaming),
                    k=float(hw.ack_ready_k), margin=int(round(hw.ack_margin_total_s * fs)), tx_output_latency=int(round(hw.tx_output_latency_s * fs)))

    def _run_exchange_cpp(self, burst, t0, rates=None, retry_max=3, flag_rule=True, min_ack_delay_s=0.0, probe_answers=True, hw=None, no_answer=False, **_):
        """tnc.radio_ack.run_exchange with the SENDER's side in C++ (task 0097 D.5): the sender's BurstTransceiver carries out the exchange (first transmission, ACK slot,
        time-out, repeats, outcome; `submit_exchange`); this method is the medium around it: it takes every burst the layer places in its TX stream through the radio
        link into the receiver's stream (the receiver's side as in the Python loop: the receiver's own layer answers), feeds the sender's stream until its layer has
        decided, and hands back the same `Outcome` (per-attempt bookkeeping, rate book updates, the receiver's assembled frames) as run_exchange. Timing model: the
        first transmission starts at the sample tx_start() gives; a repeat starts where the layer places it (at or after the end of the ACK slot, and not before the
        sender's frontier has passed the time-out: the detection lag of the receiver is part of the exchange time). The next exchange starts at the layer's `free_at`,
        or later: when the sender's layer has told it (the event's counter) plus, after an ACK, the decode model of the ACK header (the old `post`)."""
        w, p, tx = self.w, self.w.chip, self.tx
        if w.timing == "ideal" or w.ack_rule != "stream":
            raise ValueError("the C++ exchange runs with timing 'real' and the 'stream' ACK rule only")
        srv = tx.server
        hw = hw or self.hw
        probe = bool(getattr(burst, "probe", False))
        if probe:
            retry_max = rates.policy.ping_tries - 1 if rates is not None and getattr(rates, "policy", None) is not None else 2
            if getattr(burst, "tries", 0):
                retry_max = burst.tries - 1
        ack_requested = bool(burst.ack_requested or probe)
        ncw = len(burst.codewords)
        fs = tx.clock.fs(p)
        sm = lambda sec: int(round(sec * fs))                                    # noqa: E731
        calls = [(F.address_hash(x), cs.split(x)[0].encode("ascii"), cs.split(x)[1]) for x in self.link.local_calls]
        srv.configure(calls, sm(hw.ta_s), sm(hw.ack_s), sm(min_ack_delay_s), sm(1e4), self._decode_cfg(hw, fs))
        src_full = burst.src or self.link.local_calls[0]
        src_base, src_code = cs.split(src_full)
        user = b"" if probe else b"".join(burst.codewords)
        h = dict(type=F.TYPE_DATA, source=src_base, dest=hop_hash(burst.key), seq=burst.seq & 0xFFFF, sinr=255, src_ssid=src_code, mode=burst.opt.mode, rate=burst.opt.rate)
        period = p.period_frames
        s0 = math.ceil(t0 * fs / period - 1e-9) * period                         # tx_start(): the next I2S period boundary of the station's clock
        if s0 < srv.t.tx_position():
            w.count("cpp_start_shifted")
            s0 = math.ceil(srv.t.tx_position() / period) * period
        status, jid, _, _ = srv.submit_exchange(h, user, not probe, s0, F.address_hash(src_full), ack_requested, retry_max, () if probe else [len(x) for x in burst.codewords],
                                                sm(hw.probe_slack_s) if probe else 0)
        if status != "QUEUED":
            raise RuntimeError(f"submit_exchange: {status} (start {s0}, counter {srv.t.device_counter()}, read position {srv.t.tx_position()})")
        out = Outcome(None, t0, t0, [])
        rx_as = RxAssembly(burst.sizes)
        shadow = TxExchange(ncw, ack_requested, retry_max)       # the Python state machine, fed with what the medium saw: a cross-check of the layer's decisions
        t_full, t_last, snr_rep, k, last_c = None, t0, None, 0, None
        pending, done, late_acks, pend_rates = [], None, 0, None
        horizon = srv.t.device_counter() + int(900 * fs)
        while True:
            pending += srv.new_transmissions()
            done = next((e for e in srv.exchanges if e["job"] == jid), None)
            if pending:
                start, end, _, mask, n_user = pending.pop(0)
                cws = [c for c in range(ncw) if (mask >> c) & 1]
                if cws != shadow.next_codewords():
                    w.count("finding_cpp_mask_differs")
                    shadow.sent = list(cws)
                # settle the rate-book update of the previous transmission now that its end time is known (run_exchange does it before the next transmission)
                if pend_rates is not None:
                    pend_rates(start / fs)
                    pend_rates = None
                self.flush()
                d = hw.ack_s if probe else attempt_airtime(burst, cws)
                t_link = t0 if k == 0 else start / fs
                t_air = start / fs + tx_start(0.0, tx.clock, p)               # tx_start(n / fs) = n / fs + the chip delays, n on the period grid (the first one is)
                sizes_ok = probe or airtime.codeword_user_sizes(n_user) == [burst.sizes[c] for c in cws]
                if not sizes_ok:
                    w.count("finding_codeword_split_differs")
                iq = srv.pull_burst(start, end)
                if abs((end - start) / p.device_rate - d) > 16.0 / p.device_rate:   # the adapter's output is about 9 samples longer than the core burst at the device rate (its filter tail)
                    w.count("finding_airtime_model_differs")
                    w.counts["airtime_diff_max_s"] = max(w.counts.get("airtime_diff_max_s", 0.0), abs((end - start) / p.device_rate - d))
                _blind(tx, t_air, d, p)
                ucw = b"" if probe else b"".join(burst.codewords[c] for c in cws)
                self._on_air(burst, cws, t_link, d, probe, ucw, not probe, h, src_code, iq, d, t_air)
                c = self.cur
                c.update(start_dev=start, end_dev=end, mask=mask)
                last_c = c
                hdr_ok = c["hdr"]
                cw_ok = [] if probe else list(c["cw"][:len(cws)])
                out.bursts += 1
                out.air_s += d
                out.cw_sent += len(cws)
                out.cw_lost += sum(not v for v in cw_ok)
                out.attempts.append((t_link, t_link + d, len(cws), hdr_ok))
                t_end_link = t_link + d
                t_last = t_end_link
                bitmap = None
                if hdr_ok:
                    bitmap = rx_as.on_attempt(cws, cw_ok, [burst.codewords[x] for x in cws])
                    if rx_as.complete and t_full is None:
                        t_full = t_end_link
                k += 1
                if not ack_requested:
                    shadow.on_sent_without_ack()
                    continue
                answers = hdr_ok
                if probe:
                    answers = hdr_ok and probe_answers and rx_as.ack_wanted(0, probe=True)
                elif flag_rule and hdr_ok and k == 1:
                    answers = rx_as.ack_wanted(len(cws), burst.codewords[0] if cw_ok[0] else None)
                got = False if no_answer else self.ack_ok(t_end_link, answers)
                counted = False
                if got:
                    ev2 = c["ev_ack"]
                    end_dec = ev2.end * srv.down / srv.up if ev2.end >= 0 else None
                    # the layer's verdict: an ACK whose END (as its chain decoded it) passes the end of the sender's burst + the bound of this transmission's header is late
                    late = end_dec is not None and end_dec > end + sm(c["t_out"])
                    if end_dec is not None:
                        c["late_margin_s"] = (end_dec - end - sm(c["t_out"])) / fs       # > 0: the ACK is late for the layer (diagnostic of the verdict flips)
                    if late:
                        w.count("ack_late")
                        late_acks += 1
                        c["late"] = True
                    if bool(c.get("late_py")) != late:
                        w.count("late_verdict_flips")              # the Python rule (run_exchange, physical end) and the layer's differ on this ACK
                    counted = not late
                c["ack"] = got
                if counted:
                    out.ack_bursts += 1
                    out.air_s += hw.ack_s
                    snr_rep = self.report_hdr(t_link + airtime.HEADER_S / 2) if probe else self.report(t_end_link)
                    c["post"] = max(0.0, c["t_ack_det"] - (c["t_ack_end_obs"] + hw.ta_s / 2))
                    shadow.on_ack(bitmap)
                    t_after = max(c["t_ack_end_obs"] + hw.ta_s / 2, c["t_ack_det"])
                else:
                    c["post"] = 0.0
                    shadow.on_timeout()
                    t_after = t_end_link + c["t_out"]
                c["counted"] = counted
                key, probe_f, bc = burst.key, probe, burst.bcast
                cwl = list(cw_ok)
                rep = snr_rep if counted else None

                def pend_rates(t_next, key=key, probe_f=probe_f, bc=bc, counted=counted, cwl=cwl, rep=rep, t_after=t_after):
                    if probe_f:
                        if rates is not None and counted:
                            rates.update_probe(key, True, rep, t_after)
                    elif rates is not None and not bc:
                        kw = {"now": t_after} if getattr(rates, "policy", None) is not None else {}
                        rates.update(key, counted, cwl if counted else (), rep, **kw)
                continue
            if done is not None:
                break
            st = tx.stream
            if st.fed > horizon:
                raise RuntimeError(f"the exchange of job {jid} did not end within 900 s of stream time (counter {srv.t.device_counter()})")
            st.feed_until(st.fed + st.chunk)
        if pend_rates is not None:
            pend_rates(None)
        self.flush()
        # ---- the outcome
        st_name = done["status"]
        if st_name != "SENT" and done["cancel"] != 0:
            raise RuntimeError(f"exchange cancelled: {done}")
        via_ack = st_name in ("ACKED", "GAVE_UP_MISSING")
        free_s = done["free_at"] / fs
        if via_ack and last_c is not None and last_c.get("t_ack_det") is not None:
            t_end = max(free_s, last_c["t_ack_det"])
        else:
            t_end = max(free_s, done["sample"] / fs)
        out.t_end = t_end if ack_requested else free_s
        out.late_acks = late_acks
        if done["late_acks"] != late_acks:
            w.count("finding_cpp_late_acks_differ")
        if done["transmissions"] != k:
            w.count("finding_cpp_transmissions_differ")
        if shadow.status is not None and {"ACKED": ACKED, "SENT": SENT}.get(st_name, UNREACHABLE if probe else GAVE_UP) != shadow.status and not (probe and shadow.status == GAVE_UP):
            w.count("finding_cpp_status_differs")
        confirmed = tuple(c for c in range(ncw) if (done["confirmed_mask"] >> c) & 1)
        if ack_requested and not probe and confirmed != tuple(sorted(set(range(ncw)) - set(shadow.pending))):
            w.count("finding_cpp_confirmed_differs")
        out.rx_cw = tuple(i for i, part in enumerate(rx_as.parts) if part is not None)
        status = {"ACKED": ACKED, "SENT": SENT}.get(st_name, UNREACHABLE if probe else GAVE_UP)
        if probe:
            if status == UNREACHABLE and rates is not None and not getattr(burst, "tries", 0):
                rates.probe_failed(burst.key)
            pol = getattr(rates, "policy", None)
            snr34 = None if snr_rep is None else snr_rep - HEADER_OFFSET_DB - (pol.report_bias() if pol is not None else 0.0)
            out.t_deliver, out.frames = t_last, []
            out.result = BurstResult(burst.seq, burst.key, 0, 0, status, done["transmissions"], snr34, t0, out.t_end, 0, 0, air_s=out.air_s, probe=True,
                                     reason="unreachable" if status == UNREACHABLE else "")
            return out
        out.t_deliver = t_full if t_full is not None else t_last
        out.frames = rx_as.frames()
        out.result = BurstResult(burst.seq, burst.key, len(burst.frames), ncw, status, done["transmissions"], snr_rep, t0, out.t_end, len(out.frames),
                                 len(burst.frames) - len(out.frames), confirmed if burst.ack_requested else (), out.air_s)
        return out

    def ready_fn(self, r_model, mode, rate, n_user):
        """run_exchange's ready time of the receiver: the model's (ideal) or the one that puts its ACK end on the real ACK end in the sender's stream."""
        c = self.cur
        # r_ret is the physical ready time of the ACK start, which already contains the stream's output latency L; run_exchange adds L itself to every ready time
        r = r_model if c.get("r_ret") is None else c["r_ret"] - self.hw.tx_output_latency_s
        c["r_used"] = r
        return r

    def ack_detect_s(self):
        return self.cur.get("post", 0.0)

    def report(self, t):
        c = self.cur
        code = c.get("ack_sinr_code", 255)
        es = F.sinr_from_code(code)
        if es is None:
            return None
        return float(olla.snr34_from_report(es, c["burst"].opt))

    def report_hdr(self, t):
        c = self.cur
        if c is None:
            return self.ch.snr34_db
        if c["probe"] and c.get("ack_sinr_code") is not None:
            v = F.sinr_from_code(c["ack_sinr_code"])
            if v is not None:
                return float(v)
        ev = c["ev"]
        return float(ev.sinr_hdr_db) if ev is not None and np.isfinite(ev.sinr_hdr_db) else self.ch.snr34_db

    def flush(self):
        """Writes the record of the last transmission to the world's log (once)."""
        c = self.cur
        if c is None or c.get("logged"):
            return
        c["logged"] = True
        rec = {k: c.get(k) for k in ("t", "d", "d_real", "t_air", "probe", "n_send", "mode", "rate", "ncw", "hdr", "t_end_rx", "t_done", "t_decoded", "t_req", "t_ack_air",
                                     "ack_len_s", "t_ack_end_obs", "t_ack_end_dec", "t_ack_det", "r_ret", "r_used", "post", "t_out", "fade_db", "seq", "tries", "late_margin_s", "late_py")}
        rec["cw_lost"] = sum(not f for f in c["cw"])
        rec["ack"] = bool(c.get("ack")) and not c.get("late")
        rec["late"] = bool(c.get("late"))
        rec["dir"] = self.tx.name
        self.w.log.append(rec)


def _blind(stn, t_air, length_s, p):
    """The station's receive stream is blind while its own burst is on the air (from the TX start to its end plus the turn-around)."""
    fs = stn.clock.fs(p)
    stn.stream.blind(math.floor(t_air * fs), math.ceil((t_air + length_s + (0.0 if p.zero_offsets else p.turnaround_s)) * fs))


def _split(data, sizes):
    out, i = [], 0
    for s in sizes:
        out.append(bytes(data[i:i + s]))
        i += s
    return out


def make_world(server_factory, chip, scenario, esn0_db, decode, seed, timing="real", calls=("OE3AAA", "OE3BBB"), ack_rule="stream", channel="attempt",
               fd_hz=0.0, phantom_acks=False, exchange="python", noise="feed", feed_split=False):
    """Two stations with their servers, clocks and receive streams; seeded (station clocks, noise, channel draws). channel: "attempt" (one sim/cmp.py
    draw per attempt, the default of tasks 0086 / 0087), "varying" / "varying_norm" (one channel_emu realisation over the transfer, Doppler fd_hz; its
    seed comes from a separate seed sequence, so the other draws of the run are those of the "attempt" run). noise: "feed" (the receiver noise is drawn per feed
    segment from one generator: the published tables) or "per_sample" (task 0098 F.2: drawn per absolute device-sample block from the seed, independent of the feeds);
    feed_split: task 0098 F.1, a feed ends at the server's next TX event."""
    rng = np.random.default_rng(seed)
    sig2 = noise_sigma2(esn0_db, chip.device_rate)
    st = []
    for i, name in enumerate(("A", "B")):
        clk = StationClock.draw(rng, chip)
        srv = server_factory()
        nseed = int(rng.integers(2 ** 63))      # the same draw in both noise modes: every other draw of the run is unchanged
        st.append(Station(name, srv, clk, RxStream(srv, sig2, np.random.default_rng(nseed), chunk=srv.block, noise_key=nseed if noise == "per_sample" else None,
                                                   split_at_tx_event=bool(feed_split)), calls[i]))
    w = World(st[0], st[1], chip, scenario, esn0_db, decode, timing, ack_rule, np.random.default_rng(rng.integers(2 ** 63)))
    w.phantom_acks = phantom_acks
    if exchange not in ("python", "cpp"):
        raise ValueError(f"exchange {exchange!r}")
    w.exchange = exchange
    if channel != "attempt" and scenario != "AWGN":
        if channel not in ("varying", "varying_norm"):
            raise ValueError(f"channel {channel!r}")
        ch_seed = int(np.random.SeedSequence([int(seed), 0x0088]).generate_state(1)[0])
        w.varying = VaryingPaths(scenario, fd_hz, ch_seed, channel == "varying_norm", chip.device_rate)
    return w


def attach(world, link_a, link_b):
    """Replaces the ChannelEnv of both RadioLinks by IqEnv (A -> B and B -> A)."""
    link_a.env = IqEnv(world, world.a, world.b, link_a)
    link_b.env = IqEnv(world, world.b, world.a, link_b)
    link_a.env.peer_link, link_b.env.peer_link = link_b, link_a
    world.a.callsign, world.b.callsign = link_a.callsign, link_b.callsign
