# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Hardware profile (task 0053 item 3): the timing parameters of the radio chain as one table of settings, not constants in the code.

Presets: `protocol` (the ideal chain of the protocol: exactly the constants of tnc.airtime, ADR 0016; the default everywhere), `sdr-dev`
(the development chain, SDR + Python host: alias of `sdr-dev-stream`; the three measured variants `sdr-dev-stamped`, `sdr-dev-burststart`,
`sdr-dev-stream` are derived from the bench run of task 0053 item 2, see the comment above them; `measured` lists what is still a placeholder),
`hackrf` (half-duplex HackRF partner: 59.5 ms minimum ACK delay, blind time 49.5 ms measured, tasks 0047 / 0054 item 8). `custom`:
a JSON file with any of the field names (missing fields keep the protocol values; `name` defaults to the file name).

    hw = hwprofile.load("hackrf")            # or a path to a JSON file
    hw.ack_timeout_s, hw.exchange_time_s(burst_airtime_s)

The profile is passed explicitly (constructor argument `hw=` with the protocol default), there is no mutable global. The module-level constants
of tnc.airtime (TA_S, ACK_TIMEOUT_S, EXCHANGE_OVERHEAD_S ...) stay as aliases of the protocol preset (tests/test_hwprofile_0053.py checks that
both agree. No modem imports at module level (no numpy): the KISS server uses it.

ACK as soon as ready (task 0071, policy A of task 0069, `analysis/results/ack_ready_0069/report.md`): the receiver starts its ACK at
a = max(TA/2, min_ack_delay_s, r), r = its decode-ready time f(burst) after the end of the burst, f = c0 + c1 x info bits + c2 x symbols
(`decode_c0_s`, `decode_c1_s_per_bit`, `decode_c2_s_per_symbol`, one c2 per symbol rate; c0 includes the 4.04 ms rest of the ACK chain D1);
the sender waits `ack_timeout_for(burst)` = TA + ACK + m + max(0, g - TA/2) with g = max(TA/2, min_ack_delay_s, f x (1 + k)). With all
coefficients zero f = 0 and everything reduces bit for bit to the old constants (`ack_timeout_s`, `ack_delay_extra_s`, `exchange_time_s`).
What each preset IS (one guide: `docs/hardware/hw-profiles.md`; owner 2026-12-16: **the product is `pi4_hat150`**, `PRODUCT_PRESET`): `pi4_hat150` = the Raspberry Pi 4 with the SX1255 HAT as built (150 kS/s device rate, V3b receiver, the measured chain); `pi4_batch_neon` = the Pi before the HAT (task 0080: a Pi 4 peer with the batch decoder, NEON build, 192 kS/s chain, no V3b), kept for the old measurements, not the product; `pi4_batch_scalar` = a Pi peer with a scalar build; `pi4_unknown_peer` = a peer of unknown type; `h3_*` = the frozen NanoPi reference.
Presets `pi4_batch_neon`, `pi4_batch_scalar`, `pi4_unknown_peer` (Raspberry Pi 4, task 0080; Pi CHAIN_S 21.11 ms in c0) and the frozen H3 presets `h3_batch_neon`, `h3_batch_scalar` (a peer with a scalar build), `h3_streaming`, `h3_unknown_peer`; the peer of unknown type is assumed `pi4_unknown_peer` = `pi4_batch_neon` with k 1.5 (`UNKNOWN_PEER_PRESET`, task 0080; `h3_unknown_peer` in tasks 0072-0079): since task 0076 item 7 (route C, 2026-11-21) the fits of the pinned board runs of the C++ demodulator
(`analysis.decode_model_0076`, tests/test_decode_model_0076.py recomputes them; the spike-proxy fits of `analysis.decode_model_0069` are the history, `decode_model_0076.OLD_*`). The model is the PEER's (the receiver's): one static setting for all peers for now.
"""
import json
import os
from dataclasses import asdict, dataclass, fields, replace
from functools import lru_cache

from . import limits


@dataclass(frozen=True)
class HwProfile:
    name: str = "protocol"
    ta_s: float = 0.014201766784452292      # s: all turn-arounds of one exchange (airtime.TA_S, ADR 0016)
    ack_s: float = 0.03901060070671378      # s: air time of the header-only ACK burst: header + 16 / 7075 s tails (airtime.ACK_S, the C++ ACK to the sample)
    ack_margin_s: float = 0.005             # s: the sender waits ta + ack + this after the END of its burst before it calls the ACK lost
    min_ack_delay_s: float = 0.0            # s: default of the minimum-ACK-delay setting (end of the received burst to start of our ACK)
    tx_latency_s: float = 0.0               # s: host command to RF out (driver queue, FIFO); not modelled by the emulator yet, bench value
    rx_latency_s: float = 0.050             # s: end of burst on air to the frame at the TNC (docs/tnc-design.md section 5; the emulator delays by it)
    blind_s: float = 0.0                    # s: time after the end of own TX during which the station cannot receive (half-duplex SDR); informational
    prep_s: float = 0.010                   # s: LBT sensing and burst build before an exchange may start (emulator RadioMedium.prep_s)
    probe_slack_s: float = 0.0              # s: extra wait added to every header-only probe exchange on a slow chain (0 = same as a data exchange)
    measured: tuple = ()                    # fields that are placeholders to be replaced by bench values (task 0053 item 2)
    # --- ACK as soon as ready (task 0071). All zero = the old behaviour exactly (protocol preset). The decode model is the one of the PEER (the receiver of our bursts).
    decode_c0_s: float = 0.0                # s: constant part of the decode-ready time after the end of the burst (incl. the 4.04 ms ACK chain)
    decode_c1_s_per_bit: float = 0.0        # s per information bit (CRC-32 of each codeword included, as the decode model counts)
    decode_c2_s_per_symbol: tuple = (0.0, 0.0, 0.0)     # s per symbol (training + payload with pilots) for 28.3 / 14.15 / 7.08 ksym/s (payload rate index 0 / 1 / 2)
    decode_streaming: bool = False          # the model counts the TAIL codeword only (streaming decoder: the other codewords are decoded during the burst)
    tx_output_latency_s: float = 0.0        # s: task 0098 C.3: the receiver's ACK cannot be on the air earlier than its decode-ready time + this (the playback buffer + one period of the I2S stream, measured); 0 = none
    ack_ready_k: float = 0.0                # relative margin of the sender's expectation g = f x (1 + k) (policy A: 1.0)
    ack_ready_margin_s: object = None       # absolute margin m of the sender's time-out; None = ack_margin_s (5 ms, the protocol value); policy A: 10 ms
    # --- TX build model (task 0075, owner 2026-11-20: "similar to the decode"). The sender's own build of the burst before it starts: build_s = t0 + t1 x info bits +
    # t2 x symbols. Host side only (no wire byte, no native key). All zero = no build term (protocol, sdr-dev, hackrf: bit-identical to before).
    build_t0_s: float = 0.0                 # s: constant part of the burst build
    build_t1_s_per_bit: float = 0.0         # s per information bit (CRC-32 of each codeword included, as the decode model counts)
    build_t2_s_per_symbol: tuple = (0.0, 0.0, 0.0)      # s per symbol (training + payload with pilots) for 28.3 / 14.15 / 7.08 ksym/s (the RRC shaping is per sample)

    @property
    def exchange_overhead_s(self):
        """Time per exchange on top of the EXACT burst (task 0088 A.1, the one definition): ta_s + ack_s (53.2 ms in the protocol preset). Derived,
        not a setting. The former stored 90 ms was the protocol time without the payload symbols: added to a burst time it counted the data burst's
        preamble and header twice (36.75 ms per exchange); it is never added to a burst."""
        return self.ta_s + self.ack_s

    @property
    def ack_margin_total_s(self):
        """The margin m of the sender's time-out: `ack_ready_margin_s` if set, else `ack_margin_s`."""
        return self.ack_margin_s if self.ack_ready_margin_s is None else self.ack_ready_margin_s

    @property
    def has_build_model(self):
        return bool(self.build_t0_s or self.build_t1_s_per_bit or any(self.build_t2_s_per_symbol))

    @property
    def ack_floor(self):
        """Earliest ACK start counted from the end of the received burst: TA/2 (the turn-around already inside the overhead). An internal constant,
        not a setting; the user-visible floor is `min_ack_delay_s` (the sender's radio turn-around, key 5)."""
        return self.ta_s / 2

    @property
    def has_decode_model(self):
        return bool(self.decode_c0_s or self.decode_c1_s_per_bit or any(self.decode_c2_s_per_symbol))

    @property
    def ack_timeout_s(self):
        """Sender's ACK time-out counted from the END of its burst for a decode time of zero (the minimum-ACK-delay extra comes on top, see
        ack_delay_extra_s; with a decode model the time-out of a burst is `ack_timeout_for`)."""
        return self.ta_s + self.ack_s + self.ack_margin_total_s

    def ack_delay_extra_s(self, min_ack_delay_s=None, ready_s=0.0):
        """Extra exchange time of the ACK slot: half of ta_s is inside the overhead already, only the rest is added. The slot starts at
        max(TA/2, min ACK delay (default: the profile's), `ready_s` = the receiver's decode-ready time after the end of the burst)."""
        d = self.min_ack_delay_s if min_ack_delay_s is None else float(min_ack_delay_s)
        return max(0.0, max(d, self.ack_floor, ready_s) - self.ta_s / 2)

    # ------------------------------------------------------------ decode model
    def decode_ready_s(self, mode, rate, n_user):
        """f(burst): decode-ready time of the receiver after the end of a burst of `n_user` user bytes in (mode, rate) = c0 + c1 x info bits +
        c2 x symbols (counts of analysis.decode_model_0069.work; `decode_streaming`: those of the tail codeword). 0 without a model."""
        if not self.has_decode_model:
            return 0.0
        w = _work(int(mode), int(n_user))
        bits, syms = (w[2], w[3]) if self.decode_streaming else (w[0], w[1])
        return self.decode_c0_s + self.decode_c1_s_per_bit * bits + self.decode_c2_s_per_symbol[int(rate)] * syms

    # ------------------------------------------------------------ TX build model
    def build_s(self, mode, rate, n_user):
        """Build time of the sender's burst of `n_user` user bytes in (mode, rate) = t0 + t1 x info bits + t2 x symbols (counts of the decode model, batch).
        0 without a model. Not part of the ACK path: the time-out of rule A counts from the END of the sender's burst."""
        if not self.has_build_model:
            return 0.0
        w = _work(int(mode), int(n_user))
        return self.build_t0_s + self.build_t1_s_per_bit * w[0] + self.build_t2_s_per_symbol[int(rate)] * w[1]

    def start_delay_s(self, mode, rate, n_user):
        """Start delay of a data burst after the exchange may start: `prep_s` (LBT sensing) + `build_s` (the batch build of the burst)."""
        return self.prep_s + self.build_s(mode, rate, n_user)

    def ack_expect_s(self, mode, rate, n_user, min_ack_delay_s=None):
        """g: the ACK start the sender expects = max(TA/2, min ACK delay, f x (1 + k) + tx_output_latency_s)."""
        d = self.min_ack_delay_s if min_ack_delay_s is None else float(min_ack_delay_s)
        return max(d, self.ack_floor, self.decode_ready_s(mode, rate, n_user) * (1.0 + self.ack_ready_k) + self.tx_output_latency_s)

    def ack_timeout_for(self, burst, n_user=None, min_ack_delay_s=None):
        """Sender's ACK time-out counted from the END of its burst: TA + ACK + m + max(0, g - TA/2) (policy A of task 0069). `burst`: object with
        `opt.mode`, `opt.rate`, `n_user` (a repeat of some codewords passes the user bytes it carries as `n_user`); None = no model (decode time 0).
        With zero coefficients the old `ack_timeout_s + ack_delay_extra_s(min_ack_delay_s)`, bit for bit."""
        if burst is None or not self.has_decode_model:
            g = max(self.min_ack_delay_s if min_ack_delay_s is None else float(min_ack_delay_s), self.ack_floor, self.tx_output_latency_s)
        else:
            g = self.ack_expect_s(burst.opt.mode, burst.opt.rate, burst.n_user if n_user is None else n_user, min_ack_delay_s)
        return self.ta_s + self.ack_s + self.ack_margin_total_s + max(0.0, g - self.ta_s / 2)

    def probe_ack_extra_s(self, min_ack_delay_s=None):
        """The ACK slot extra of a header-only probe (no decode time): the ACK starts at max(TA/2, min ACK delay, tx_output_latency_s)."""
        return self.ack_delay_extra_s(min_ack_delay_s, self.tx_output_latency_s)

    def probe_timeout_s(self, min_ack_delay_s=None):
        """The sender's time-out of a header-only probe: `ack_timeout_s` + the slot extra of `probe_ack_extra_s`."""
        return self.ack_timeout_s + self.probe_ack_extra_s(min_ack_delay_s)

    def exchange_time_s(self, burst_s, min_ack_delay_s=None, ready_s=0.0, start_s=0.0):
        """Time of one data exchange for a burst of `burst_s` air time (the exact burst, `airtime.burst_s`) = burst + ta_s + ack_s + extra of the
        ACK slot + start delay (task 0088 A.1, the one definition): the exchange-model formula and
        the hook for a 'measured' column, e.g. `load('sdr-dev').exchange_time_s(burst_s)`. `ready_s`: the receiver's decode-ready time (f), 0 = ready at once.
        `start_s`: the start delay of the burst (`start_delay_s`, task 0075; 0 = not counted, as before)."""
        return float(burst_s) + self.exchange_overhead_s + self.ack_delay_extra_s(min_ack_delay_s, ready_s) + float(start_s)

    def goodput_kbps(self, user_bytes, burst_s, per=0.0, min_ack_delay_s=None, ready_s=0.0, start_s=0.0):
        return 8 * user_bytes * (1.0 - per) / self.exchange_time_s(burst_s, min_ack_delay_s, ready_s, start_s) / 1e3

    def to_dict(self):
        d = asdict(self)
        d["measured"] = list(self.measured)
        d["decode_c2_s_per_symbol"] = list(self.decode_c2_s_per_symbol)
        d["build_t2_s_per_symbol"] = list(self.build_t2_s_per_symbol)
        return d

    def to_json(self):
        return json.dumps(self.to_dict(), indent=2) + "\n"

    def validate(self):
        for f in fields(self):
            if f.name in ("name", "measured", "decode_streaming") or f.name in _MODEL_FIELDS:
                continue
            v = getattr(self, f.name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.0 <= v <= 1.0:
                raise ValueError(f"hardware profile field {f.name} must be a number of seconds in 0..1, got {v!r}")
        if self.ta_s < 0.005 or self.ack_s <= 0.0:
            raise ValueError("hardware profile: ta_s must be at least 5 ms and ack_s positive")
        if not isinstance(self.decode_streaming, bool):
            raise ValueError("hardware profile field decode_streaming must be true or false")
        _num(self.decode_c0_s, "decode_c0_s", limits.DECODE_C0_RANGE_S)
        _num(self.decode_c1_s_per_bit, "decode_c1_s_per_bit", limits.DECODE_C1_RANGE_S)
        if not isinstance(self.decode_c2_s_per_symbol, (tuple, list)) or len(self.decode_c2_s_per_symbol) != 3:
            raise ValueError("hardware profile field decode_c2_s_per_symbol needs 3 values (28.3 / 14.15 / 7.08 ksym/s)")
        for v in self.decode_c2_s_per_symbol:
            _num(v, "decode_c2_s_per_symbol", limits.DECODE_C2_RANGE_S)
        _num(self.build_t0_s, "build_t0_s", limits.BUILD_T0_RANGE_S)
        _num(self.build_t1_s_per_bit, "build_t1_s_per_bit", limits.BUILD_T1_RANGE_S)
        if not isinstance(self.build_t2_s_per_symbol, (tuple, list)) or len(self.build_t2_s_per_symbol) != 3:
            raise ValueError("hardware profile field build_t2_s_per_symbol needs 3 values (28.3 / 14.15 / 7.08 ksym/s)")
        for v in self.build_t2_s_per_symbol:
            _num(v, "build_t2_s_per_symbol", limits.BUILD_T2_RANGE_S)
        _num(self.ack_ready_k, "ack_ready_k", limits.ACK_READY_K_RANGE)
        if self.ack_ready_margin_s is not None:
            _num(self.ack_ready_margin_s, "ack_ready_margin_s", limits.ACK_READY_MARGIN_RANGE_S)
        return self


_MODEL_FIELDS = ("decode_c0_s", "decode_c1_s_per_bit", "decode_c2_s_per_symbol", "ack_ready_k", "ack_ready_margin_s",
                 "build_t0_s", "build_t1_s_per_bit", "build_t2_s_per_symbol")


def _num(v, name, rng):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not rng[0] <= v <= rng[1]:
        raise ValueError(f"hardware profile field {name} must be a number in {rng[0]}..{rng[1]}, got {v!r}")


@lru_cache(maxsize=None)
def _work(mode, n_user):
    """(info bits, symbols, tail info bits, tail symbols) of a burst: the counts of analysis.decode_model_0069.work (info_bits = 8 x bytes on air,
    CRC-32 of each codeword included; symbols = training + payload with pilots; tail = the last codeword). Lazy import: numpy and the frame."""
    from sounder import frame_v1 as F
    md = F.fec.mode(mode)
    lay = F.payload_layout(F.payload_length(n_user), md)
    sizes = lay["bytes"]
    return (8 * sum(sizes), F.TRAIN_LEN + len(F.pilot_mask(lay["n_data"])), 8 * sizes[-1], lay["symbols"][-1])


PROTOCOL = HwProfile()
# Development chain, three radio designs (task 0054 item 8, bench run of task 0053 item 2, bench/results/latency_summary_20261104/summary.md).
# Derivation. Each exchange has two turn-arounds (data -> ACK and ACK -> next data) and every one starts a transmission, so it adds the TX latency
# of the station that transmits (both stations use the same radio design: 2 * tx_latency_s per exchange). Therefore
#     ta_s = protocol ta_s + 2 * tx_latency_s     (ack_timeout_s grows with ta_s; exchange_overhead_s = ta_s + ack_s follows, task 0088)
# tx_latency_s = command (stamp or submit) to first RF sample, measured on the Lime: hardware time stamp 0.49 ms (spread 4 us), per-burst
# stream start 10.1 ms, continuous silence-filled stream (sounder.two_station.LimeStation) 189.5 ms (189 ms measured, echo turn-around 198 ms).
# rx_latency_s = 5 ms: Lime RX delivery lag (end of burst on air to the samples at the host; the 50 ms of the protocol preset includes the decoder).
# Not measured, kept at the protocol value: prep_s (LBT + burst build, listed in `measured`). blind_s = 0: the Lime RX hears its own TX path
# (no blind time seen); the HackRF blind time is in the `hackrf` preset.
# Goodput, 2 kB at 64-QAM 5/6 (rate index 0): stream 25.3, per-burst start 58.7, time stamp 63.1 kbit/s, protocol 63.4.
_SDR_DEV_COMMON = dict(rx_latency_s=0.005, measured=("prep_s",))


def _sdr_dev(name, tx_latency_s):
    return replace(PROTOCOL, name=name, tx_latency_s=tx_latency_s, ta_s=PROTOCOL.ta_s + 2 * tx_latency_s, **_SDR_DEV_COMMON)


SDR_DEV_STAMPED = _sdr_dev("sdr-dev-stamped", 0.0005)           # TX bursts at a hardware time stamp: what the radio interface requirements ask for
SDR_DEV_BURSTSTART = _sdr_dev("sdr-dev-burststart", 0.0101)     # stream started per burst
SDR_DEV_STREAM = _sdr_dev("sdr-dev-stream", 0.1895)             # continuous silence-filled stream, the present two-station Python host
# `sdr-dev` = alias of sdr-dev-stream (the chain the Python dev stations really run today); the other two columns are explicit names.
SDR_DEV = replace(SDR_DEV_STREAM, name="sdr-dev")
# HackRF as data sender: RX blind 49.5 ms median after its own burst (max 52.3, bench 2026-11-04; the 35 ms of task 0038 item 3 was too low);
# minimum ACK delay 59.5 ms = median + 10 ms (tnc.limits.HACKRF_MIN_ACK_DELAY_S). Goodput, dev radio only: 2 kB 64-QAM 5/6 55.1 -> 52.5 kbit/s, QPSK 1/2 20.6 -> 20.2.
HACKRF = replace(PROTOCOL, name="hackrf", min_ack_delay_s=0.0595, blind_s=0.0495)
# ACK as soon as ready (task 0071; owner 2026-11-17: policy A of task 0069, k = 1.0, m = 10 ms, ACK start floor TA/2, static configuration of the peer).
# Fits of analysis/decode_model_0069.py `fit_coeffs(variant, payload, (rate,))`, one fit per symbol rate (c2 differs per rate; c0 and c1 of rate 0 are
# used for all three, the rates differ by < 10 us in c0 and < 0.3 % in c1); c0 = fit c0 + CHAIN_S = 4.04 ms (rest of the ACK chain D1, board-spike
# addendum 5 U5, analysis/ack_ready_sim_0069.py). Residual of the fit <= 0.41 ms (batch), 0.02 ms (streaming). Goodput effect of the presets
# (clean, 64-QAM 5/6, 7936 B, spread 0.10, chip delay 7 ms): NEON 90.36 kbit/s, scalar 82.43, streaming 103.31 (report section 2; run_exchange alone, no start delay;
# with the start delay prep_s + build_s of task 0075 see analysis/results/tx_build_model_0075/report.md).
_POLICY_A = dict(ack_ready_k=limits.DEFAULT_ACK_READY_K, ack_ready_margin_s=limits.DEFAULT_ACK_READY_MARGIN_S)
# TX build model (task 0075, owner 2026-11-20; analysis/tx_build_model_0075.py, analysis/results/tx_build_model_0075/report.md): the sender's batch build of the burst is
# build_s = t0 + t1 x info bits + t2 x symbols, fitted (unweighted least squares, both passes together, 264 rows) to the board medians of tx_board_0075: 11 modes x payloads
# 7936 / 2048 / 512 / 64 B x the three symbol rates, NanoPi NEO, idle, governor performance, no throttling. rms relative error 2.7 %, largest 8.8 % (see the report for the
# residual table per size and rate; the largest absolute error at 64 B is about 0.1-0.2 ms). t0 and t1 are separated by the sizes; t2 per symbol rate is measured (the RRC
# shaping is per sample). One build kernel (scalar float32, no NEON): the same coefficients for every h3 preset, the TX build is the sender's whatever the peer decodes.
# `prep_s` is LBT sensing only (0.010, the value of the other presets); start delay = prep_s + build_s (`start_delay_s`). protocol / sdr-dev / hackrf have no build term.
# This replaces the fixed prep_s 0.045 of task 0074 (and the first fit of item 1 from one payload size, t0 = 0).
_H3_BUILD = dict(build_t0_s=1.5241e-3, build_t1_s_per_bit=8.4625e-8, build_t2_s_per_symbol=(1.7881e-6, 3.4061e-6, 6.6553e-6))
# h3_streaming: TODO first-block term (task 0073 item 3b, `render_block`): when the TX path streams, the start is after the bits / symbols part plus the first block of
# shaping and gives back 62-90 % of the batch build (analysis/results/tx_start_0073/report.md). Not added now (owner 2026-11-20): the batch coefficients are used, and
# tests/test_tx_build_model_0075.py marks it (FIRST_BLOCK_TERM_PENDING).
# Batch decode, test configuration: not an accepted goodput; the product needs streaming (owner 2026-11-21, task 0077 item 1). The h3_batch_* presets
# model the batch decoder as a test configuration; h3_batch_neon stays the image default only until a streaming profile exists.
# Decode model of the h3_batch_* presets, task 0076 item 7, step 1 (owner decision route C, 2026-11-21): fitted to the PINNED board runs of the C++ demodulator core in the
# product configuration (pinned_0076: core 3, SCHED_FIFO 70, isolcpus 2-3; `demodulate()` median of 5, 198 cells x 2 passes, NanoPi NEO, governor performance), nnls weighted by
# 1 / y (relative error), `analysis/decode_model_0076.py`, `analysis/results/decode_model_0076/report.md`. c0 = fitted c0 + the 4.04 ms rest of the ACK chain (not in the measured
# time). NEON: fitted c0 13.73 ms, rms 7.4 %, largest -23.3 % (the model is short there; k covers it); scalar (`--simd scalar`): fitted c0 13.35 ms, rms 7.2 %, largest -21.9 %.
# The values of tasks 0069-0075 (spike proxy: c0 5.7644 ms, c1 0.37439 us, c2 4.3046 / 7.1023 / 12.6915 us; scalar 6.0270 ms, 1.4260 us) are `analysis.decode_model_0076.OLD_*`.
# Step 2 (adopted 2026-11-21, after item 2: PFFFT for the 8192..131072-point ramp search, |X|^2 argmax): pinned run B (board_runB0076.log, demod_neon / demod_none),
# NEON fitted c0 17.36 ms, rms 6.0 %, largest -20.7 %; scalar fitted c0 17.25 ms, rms 5.5 %, largest -18.0 %; rule A 0 of 198 cells short. Step 1 values: c0 17.769 /
# 17.392 ms, c1 0.24394 / 1.3224 us, c2 21.068 / 24.050 / 29.365 and 21.207 / 24.157 / 29.809 us. Refitted after each further speed-up: `python3 -m analysis.decode_model_0076 --step stepN ...`.
H3_BATCH_NEON = replace(PROTOCOL, name="h3_batch_neon", decode_c0_s=0.021396, decode_c1_s_per_bit=4.2555e-07,
                        decode_c2_s_per_symbol=(1.8227e-05, 2.095e-05, 2.6381e-05), **_POLICY_A, **_H3_BUILD)
H3_BATCH_SCALAR = replace(PROTOCOL, name="h3_batch_scalar", decode_c0_s=0.021291, decode_c1_s_per_bit=1.3995e-06,
                          decode_c2_s_per_symbol=(1.8387e-05, 2.1252e-05, 2.6949e-05), **_POLICY_A, **_H3_BUILD)      # a peer with a scalar build (the unknown-peer preset is h3_unknown_peer since task 0073)
H3_STREAMING = replace(PROTOCOL, name="h3_streaming", decode_c0_s=5.9028e-3, decode_c1_s_per_bit=3.7292e-7,
                       decode_c2_s_per_symbol=(0.28328e-6, 0.28329e-6, 0.28346e-6), decode_streaming=True, **_POLICY_A, **_H3_BUILD)    # tail codeword only
# Unknown-peer preset (task 0073, owner 2026-11-17; coefficients of task 0076 item 7 step 1 as h3_batch_neon): the h3_batch_neon coefficients with k 1.5 (m 10 ms): a scalar peer behind it loses nothing (k 1.0: -2.24 kbit/s),
# a NEON or streaming peer loses 0 kbit/s (analysis/results/ack_mismatch_0072/report.md, addendum of task 0073). h3_batch_neon (k 1.0) stays the matched preset and the image default.
H3_UNKNOWN_PEER = replace(H3_BATCH_NEON, name="h3_unknown_peer", ack_ready_k=1.5, **_H3_BUILD)
# Raspberry Pi 4 presets (task 0080, owner 2026-11-27: the Pi is the product host; the product receiver profile is pi4_hat150 since the owner's decision of 2026-12-16, the others are the Pi before the HAT; analysis/pi_profile_0080.py,
# analysis/results/pi_profile_0080/report.md). Decode: the Pi fit of task 0079 item 4 (analysis.decode_model_pi_0079: pinned board run of task 0078, demodulate()
# on core 3 SCHED_FIFO 70, 198 cells x 2 passes, nnls weighted by 1 / y; NEON fitted c0 4.608 ms, rms 2.2 %, largest -9.3 %; scalar 4.796 ms, rms 2.1 %, largest -6.5 %).
# c0 = fitted c0 + the Pi CHAIN_S 21.11 ms (the ACK chain outside demodulate(), measured on the Pi 2026-11-27): I2S RX period 0.667 + I/O wake-up lateness p99.99
# 0.311 (task 0079 loopback) + I2S FIFO / DMA round trip 0.276 (loopback, 53 frames) + hand-over to the decode worker 18.31 (a1_bench: burst end + RX_PAD + 2048
# samples, block granularity, copy, queue; 15.5 - 23.0 over the 20 cases found while on air) + ACK build and TX adapter proxy 0.80 (a1_bench) + adapter group delays
# 0.08 (design) + I2S TX period 0.667. The H3 CHAIN_S (4.04 ms) has no hand-over term: the h3_* presets are unchanged (frozen reference).
# H3-era assumptions inherited, to confirm with the HAT: the SX1255 filter / decimator delay (7 ms in the simulations, not in c0), rx_latency_s 0.050 and tx_latency_s 0.0
# (from PROTOCOL; the Pi bench decodes an ACK 63 - 114 ms after its end with the 100 ms search scan, see the report). Rule A: 0 of 198 cells short for all three.
# TX build (Pi, task 0080 item 1): run_board_tx.sh, tx_bench on core 2 SCHED_FIFO 70 alone, 11 modes x 7936 / 2048 / 512 / 64 B x 3 rates, two passes, the fit of task 0075:
# rms 3.9 %, largest -10.4 % (64 B), largest absolute 0.59 ms; scalar float32 build code (no hand-written NEON; GCC may auto-vectorise on AArch64 as on armhf).
# Batch decode, test configuration (owner 2026-11-21): not an accepted goodput; streaming paused until the first on-air two-modem tests (owner 2026-11-27).
# pi4_batch_neon below is NOT the product (owner 2026-12-16): the Pi before the HAT (192 kS/s chain, batch decoder without V3b), kept for the measurements of tasks 0080-0091.
# ACK-ready margin of the Pi presets (policy A): 12.5 ms (owner decision 2026-12-16, task 0094 B), the H3 presets keep 10 ms (frozen). Basis: the full published table
# (60 rows, 8 seeds, pi4_hat150, scan 10/1024, analysis/results/update82_0094/margin.md): no row loses beyond the seed scatter (worst median -0.196 kbit/s, STRESS 25 fixed
# 10 kB, scatter 21.6), the fixed 1 kB rows go from 4.9 to 7.4-7.6 kbit/s (late ACKs removed), 10 kB fixed up to +6.7. A lost ACK is detected 2.5 ms later.
PI4_ACK_READY_MARGIN_S = 0.0125
_PI4_POLICY_A = dict(_POLICY_A, ack_ready_margin_s=PI4_ACK_READY_MARGIN_S)
_PI4_BUILD = dict(build_t0_s=3.3351e-4, build_t1_s_per_bit=3.2498e-8, build_t2_s_per_symbol=(3.8685e-7, 7.3644e-7, 1.439e-6))
PI4_BATCH_NEON = replace(PROTOCOL, name="pi4_batch_neon", decode_c0_s=0.014812, decode_c1_s_per_bit=1.395e-07,
                         decode_c2_s_per_symbol=(3.1902e-06, 3.6916e-06, 4.7319e-06), **_PI4_POLICY_A, **_PI4_BUILD)
PI4_BATCH_SCALAR = replace(PROTOCOL, name="pi4_batch_scalar", decode_c0_s=0.015000, decode_c1_s_per_bit=7.7408e-07,
                           decode_c2_s_per_symbol=(3.5425e-06, 4.116e-06, 5.3515e-06), **_PI4_POLICY_A, **_PI4_BUILD)      # a Pi peer with a scalar build
# Unknown-peer preset of the Pi (task 0080, built as h3_unknown_peer from h3_batch_neon): the pi4_batch_neon coefficients with k 1.5 (m 10 ms). Against a Pi peer it costs
# 0 kbit/s (0 spurious time-outs); against an H3 peer (5 x slower decode) neither k covers it (about 4 time-outs per exchange: report, mismatch table).
PI4_UNKNOWN_PEER = replace(PI4_BATCH_NEON, name="pi4_unknown_peer", ack_ready_k=1.5)
# THE PRODUCT PROFILE (owner 2026-12-16, `PRODUCT_PRESET`): the Pi with the SX1255 HAT as built, 150 kS/s device rate, V3b receiver, the measured chain.
# ACK-ready margin 12.5 ms (owner decision 2026-12-16, `_PI4_POLICY_A`; 10 ms before).
# HAT preset (task 0089 C.1, HAT group 5 on hat-4206e123, 2026-12-09; analysis/results/hat_bringup_0084/group5/summary.json): the Pi with the SX1255 HAT at
# its measured device rate 150 kS/s. Only measured values change against pi4_batch_neon: the two I2S periods of CHAIN_S at 150 kS/s (128 frames = 0.853 ms
# each instead of 0.667 at 192 kS/s: c0 + 0.373 ms). Measured but not a profile field: the TX stream -> RX stream delay 0.031 ms (4.59 samples, spread
# 0.44, 100 linked starts; the H3-era 7 ms of the simulations is sim/iqloop ChipParams.rx_filter_delay_s), the static slot phase (100 / 100). Not
# measured, kept: the FIFO / DMA term 0.276 ms (ALSA pointer estimate 48 frames, not a wire measurement), I/O lateness, the decode fit, rx_latency_s.
# Task 0091 H.4 (analysis/results/pi_checks_0091, Pi board logs, product placement): the hand-over term of CHAIN_S measured again at scan 10 ms / 4096-sample blocks without the
# 2048-sample margin: 8.34 ms (mean over the bursts found while on air, air >= 100 ms) instead of 18.31 ms (task 0080: scan 100 ms, margin 2048): -9.97 ms in c0 of the three
# pi4_batch_* presets (the Pi CHAIN_S is now 21.11 - 18.31 + 8.34 = 11.14 ms; their decode fits, the receiver without V3b, are unchanged: 0.025718 -> 0.015748, 0.025906 -> 0.015936).
# pi4_hat150 is the product receiver, which runs V3b (default in the C++ receiver since task 0091 V.1): the V3b-on fit of analysis/results/pi_checks_0091 (same nnls fit, 198 cells:
# c0_fit 4.054 ms, c1 133.9 ns per info bit, c2 3.947 / 4.360 / 5.544 us per symbol; the V3b-off fit of the same run, c0 4.558 ms, matches the pi4_batch_* fit) + the new CHAIN_S 11.14 ms
# + the two I2S periods at 150 kS/s (as in task 0089 C.1). rx_latency_s stays 0.050: only the tnc emulator (RadioMedium, sim/tnc_aggregate) uses it; no loop row of the IQ loop does.
# Task 0092 B (analysis/results/update80_0092/pi_checks, Pi board logs, product placement, the update-80 receiver with the DC removal): the hand-over term at the product's
# scan 10 ms / 1024-sample blocks is 7.404 ms (mean, air >= 100 ms, n 24; 7.41 at task 0091's 1024 check) instead of 8.34 ms at 4096: -0.936 ms in c0 of pi4_batch_neon
# (0.015748 -> 0.014812), pi4_batch_scalar (0.015936 -> 0.015000) and pi4_hat150 (0.015194 -> 0.014258); the decode fits are unchanged (the DC regressor adds 2 % to the
# mean decode fraction, inside the fit's rms 3.5 %).
PI4_HAT150 = replace(PI4_BATCH_NEON, name="pi4_hat150", decode_c0_s=0.014258 + 2 * (128 / 150000 - 128 / 192000), decode_c1_s_per_bit=1.3388e-07,
                     decode_c2_s_per_symbol=(3.9473e-06, 4.3605e-06, 5.5444e-06),
                     tx_output_latency_s=0.005)    # task 0098 C.3: 4 periods of 128 frames (3.41 ms) passed the 1 h criterion; measured start - decision 5.000 ms (min = median = max, 10 802 ACKs) = the front end's PA lead, which is larger than buffer + one period (4.27 ms)
PRESETS = {"protocol": PROTOCOL, "sdr-dev": SDR_DEV, "hackrf": HACKRF,
           "sdr-dev-stamped": SDR_DEV_STAMPED, "sdr-dev-burststart": SDR_DEV_BURSTSTART, "sdr-dev-stream": SDR_DEV_STREAM,
           "h3_batch_neon": H3_BATCH_NEON, "h3_batch_scalar": H3_BATCH_SCALAR, "h3_streaming": H3_STREAMING,
           "h3_unknown_peer": H3_UNKNOWN_PEER,
           "pi4_batch_neon": PI4_BATCH_NEON, "pi4_batch_scalar": PI4_BATCH_SCALAR, "pi4_unknown_peer": PI4_UNKNOWN_PEER, "pi4_hat150": PI4_HAT150}     # append only
# Three defaults (docs/tnc-design.md section 17, "Defaults"): Python / PC stack = PROTOCOL (everywhere in Python); a peer without a configuration = UNKNOWN_PEER_PRESET;
# the product = the image configuration (MODEM_HW_PROFILE in image/raspi/files/etc/default/modem since task 0080; image/nanopi is the frozen H3 reference), not a code default.
# PRODUCT_PRESET is that image value and the one source of it (tests/test_hw_profiles_0094.py compares the image file, verify.sh and docs/hardware/hw-profiles.md with it).
PRODUCT_PRESET = "pi4_hat150"        # owner 2026-12-16 (task 0094): the Pi with the SX1255 HAT; pi4_batch_neon was the default before the HAT
UNKNOWN_PEER_PRESET = "pi4_unknown_peer"    # owner 2026-11-27 (task 0080): the Pi NEON coefficients with k 1.5; before: h3_unknown_peer (tasks 0072, 0073). A scalar peer is configured as pi4_batch_scalar
PRESET_NAMES = tuple(PRESETS)


def from_dict(d, name="custom"):
    known = {f.name for f in fields(HwProfile)}
    if "exchange_overhead_s" in d:
        raise ValueError("hardware profile field exchange_overhead_s is derived (ta_s + ack_s, task 0088): give ta_s / ack_s instead")
    bad = set(d) - known
    if bad:
        raise ValueError(f"unknown hardware profile field(s): {sorted(bad)}")
    kw = dict(d)
    kw.setdefault("name", name)
    if "measured" in kw:
        kw["measured"] = tuple(kw["measured"])
    if "decode_c2_s_per_symbol" in kw:
        kw["decode_c2_s_per_symbol"] = tuple(kw["decode_c2_s_per_symbol"])
    if "build_t2_s_per_symbol" in kw:
        kw["build_t2_s_per_symbol"] = tuple(kw["build_t2_s_per_symbol"])
    return replace(PROTOCOL, **kw).validate()


def load(name_or_path=None):
    """A preset by name ('protocol', 'sdr-dev', 'hackrf', 'sdr-dev-stamped', ...), a HwProfile as is, None = protocol, else the JSON file of a custom profile."""
    if name_or_path is None:
        return PROTOCOL
    if isinstance(name_or_path, HwProfile):
        return name_or_path
    s = str(name_or_path)
    if s in PRESETS:
        return PRESETS[s]
    if os.path.isfile(s):
        with open(s) as f:
            return from_dict(json.load(f), name=os.path.splitext(os.path.basename(s))[0])
    raise ValueError(f"unknown hardware profile {s!r} (presets: {', '.join(PRESET_NAMES)}, or the path of a JSON file)")


def preset_name(hw):
    """Name of a profile for reports (a modified profile reports its own name)."""
    return hw.name
