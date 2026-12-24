# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Chip model and receive stream of one station of the IQ loop (task 0086 items D.3 / D.4): the device boundary of the SX1255 HAT.

TX: the C++ TX build at the core rate -> the TX rate adapter PROXY of the tools (cpp/tools/rx_chain.h `make_resampler`, core -> device rate; the
library has no TX adapter yet) inside the BurstTransceiver layer -> the burst starts at the next I2S period boundary (128 frames) of the station's device clock at or
after its scheduled time, plus the chip turn-around and the TX filter delay. RX: the RX filter / decimator delay, the station's device clock (sample-clock
offset in ppm against the true time) and its carrier offset, continuous AWGN, delivered to the C++ RX chain of the layer (whose first stage is the
library's real RX rate adapter). Half duplex: while a station transmits its receive stream carries noise only (no leakage of its own TX is modelled).

Every number that is not known from the repository or a measurement is a parameter with a default and a note (`ChipParams.notes()`, printed in
the table header). Radio link per burst (`apply_link`): sim/cmp.py draw_channel / apply_channel paths (ALPINE, STRESS; AWGN = one path) as
analysis/loopback_0075.py, the carrier offset of the two stations, the two sample clocks (cubic spline resampling, analysis/synth_v1.py method).
Time-varying channel (task 0088 B.3, `VaryingPaths`): one `sounder.channel_emu.Emulator` realisation per transfer (ALPINE / STRESS taps, each a Jakes
Rayleigh process of Doppler fd), evaluated at the true air time of every sample of every burst (data and ACK alike), so the channel evolves over the
whole transfer and inside a burst; `normalise` keeps the total tap power at 1 at every instant (only the shape varies, as the per-attempt draw).
"""
import math
from dataclasses import dataclass, field

import numpy as np
from scipy.interpolate import CubicSpline

from sounder import frame_v1 as F

ES_RATE0 = 0.5          # payload Es of a 28.3 ksym/s burst at the natural scale of build_burst (sounder.frame_v1; constant TX power: 14.15 / 7.08 ksym/s
#                         payloads have 1.0 / 2.0, i.e. +3 / +6 dB Es/N0 at the same noise)


@dataclass
class ChipParams:
    device_rate: int = 150_000              # HAT as built: 38.4 MHz TCXO, 32-bit slots (CLAUDE.md, owner 2026-11-15); 192000 = the si5351 variant
    period_frames: int = 128                # I2S period (frames) of the TX / RX DMA (docs/hardware/sx1255-interface.md, threading-model.md)
    rx_filter_delay_s: float = 0.007        # SX1255 decimation filter: the H3-era 7 ms of tnc/hwprofile.py, UNTIL HAT GROUP 5 (task 0084) MEASURES IT
    tx_filter_delay_s: float = 0.0          # SX1255 interpolation filter: not known (0) until group 5; the 7 ms of the repo is one number, put on the RX side
    turnaround_s: float = 0.0               # RX -> TX switch of the chip before RF out: not known (0) until group 4/5; the link layer's TA/2 floor stays
    cfo_max_hz: float = 2500.0              # per station carrier offset drawn uniform +-this (two TCXOs: the receiver sees the difference, +-5 kHz at most,
    #                                         the receive-chain range of CLAUDE.md)
    sco_max_ppm: float = 25.0               # per station sample-clock offset uniform +-this (difference +-50 ppm at most)
    tx_lo_dbc: float = None                 # task 0089 B.1: a constant complex offset (the residual TX LO line) added to every burst of this station after the TX
    #                                         adapter, at the device rate, dB relative to the mean power of the burst's samples; None = off (bit-identical)
    tx_lo_phase_deg: float = 0.0            # its phase in the TX baseband (relative to the real axis of the constellation); with a carrier offset the line
    #                                         sits at that offset in the raw RX stream and is back at DC after the receiver's correction
    zero_offsets: bool = False              # pass-through / known-answer checks: no carrier or clock offset, no chip delays

    def notes(self):
        return [f"device rate {self.device_rate} S/s, I2S period {self.period_frames} frames",
                f"RX filter delay {1e3 * self.rx_filter_delay_s:g} ms (H3-era assumption of tnc/hwprofile.py, until HAT group 5 measures it)",
                f"TX filter delay {1e3 * self.tx_filter_delay_s:g} ms, chip turn-around {1e3 * self.turnaround_s:g} ms (not known: parameters, 0 by default)",
                *([f"TX LO line {self.tx_lo_dbc:g} dBc to the burst mean power, phase {self.tx_lo_phase_deg:g} deg"] if self.tx_lo_dbc is not None else []),
                f"per station carrier offset uniform +-{self.cfo_max_hz:g} Hz, sample clock +-{self.sco_max_ppm:g} ppm, fixed per run"
                + (" (zero: pass-through)" if self.zero_offsets else "")]


@dataclass
class StationClock:
    cfo_hz: float
    sco_ppm: float

    @staticmethod
    def draw(rng, p):
        if p.zero_offsets:
            return StationClock(0.0, 0.0)
        return StationClock(float(rng.uniform(-p.cfo_max_hz, p.cfo_max_hz)), float(rng.uniform(-p.sco_max_ppm, p.sco_max_ppm)))

    def fs(self, p):
        return p.device_rate * (1.0 + 1e-6 * self.sco_ppm)


def tx_start(t_sched, clk, p):
    """True time at which a burst scheduled at t_sched leaves the antenna: the next I2S period boundary of the station's device clock, the chip
    turn-around and the TX filter delay."""
    fs = clk.fs(p)
    n = math.ceil(t_sched * fs / p.period_frames - 1e-9) * p.period_frames
    return n / fs + (0.0 if p.zero_offsets else p.turnaround_s + p.tx_filter_delay_s)


def add_tx_lo(x, dbc, phase_deg):
    """The residual TX LO line: x + c, |c|^2 = mean(|x|^2) 10^(dbc / 10), angle phase_deg (task 0089 B.1)."""
    x = np.asarray(x, complex)
    a = math.sqrt(float(np.mean(np.abs(x) ** 2)) * 10 ** (dbc / 10))
    return x + a * np.exp(1j * math.radians(phase_deg))


def apply_link(iq_dev, paths, tx_clk, rx_clk, t_air, p, rng):
    """The burst iq_dev (device rate of the sender, starting at true time t_air on the air) as the receiver's samples: multipath (paths: list of
    (delay s, complex gain), unit power; None = one path), the RX filter delay, the two sample clocks and the carrier difference. Returns (first receiver
    sample index, samples)."""
    x = np.asarray(iq_dev, complex)
    if p.tx_lo_dbc is not None:
        x = add_tx_lo(x, p.tx_lo_dbc, p.tx_lo_phase_deg)
    fs_tx = tx_clk.fs(p)
    if isinstance(paths, VaryingPaths):
        x = paths.apply(x, fs_tx, t_air)
    elif paths:
        d = np.array([a for a, _ in paths]) * fs_tx
        g = np.array([b for _, b in paths], complex)
        g = g / np.sqrt(np.sum(np.abs(g) ** 2))
        n = len(x) + int(np.ceil(d.max())) + 8
        X = np.fft.fft(x, n)
        f = np.fft.fftfreq(n)
        x = np.fft.ifft(X * sum(gi * np.exp(-2j * np.pi * f * di) for di, gi in zip(d, g)))
    t0 = t_air + (0.0 if p.zero_offsets else p.rx_filter_delay_s)
    fs_rx = rx_clk.fs(p)
    first = int(math.ceil(t0 * fs_rx - 1e-9))
    if tx_clk.sco_ppm == rx_clk.sco_ppm and abs(first - t0 * fs_rx) < 1e-6:
        y = x                                            # same clock, on the grid: no interpolation (pass-through and known-answer checks)
    else:
        u = (np.arange(first, first + int(len(x) * fs_rx / fs_tx) - 1) / fs_rx - t0) * fs_tx      # positions in sender samples
        u = u[(u >= 0) & (u <= len(x) - 1)]
        k = np.arange(len(x))
        y = CubicSpline(k, x.real)(u) + 1j * CubicSpline(k, x.imag)(u)
    dcfo = tx_clk.cfo_hz - rx_clk.cfo_hz
    if dcfo:
        y = y * np.exp(2j * np.pi * (dcfo * (first + np.arange(len(y))) / fs_rx + rng.uniform()))
    return first, y


class VaryingPaths:
    """A channel that evolves over the whole transfer (task 0088 B.3): the taps of `profile` with their Jakes processes (sounder.channel_emu, Doppler
    fd_hz, seeded), read at the true air time t of each sample. normalise: total tap power 1 at every instant (no flat fading, only the frequency
    selectivity varies, as the per-attempt draw of sim/cmp.py with its unit-power normalisation in apply_link); else the Rayleigh power fades (unit mean)."""

    def __init__(self, profile, fd_hz, seed, normalise, fs):
        from sounder.channel_emu import Emulator
        self.emu = Emulator(fs, fd_hz, seed, profile)
        self.normalise = bool(normalise)
        self.delays_s = self.emu.delays_us * 1e-6

    def apply(self, x, fs_tx, t_air):
        n = len(x) + int(np.ceil(self.delays_s.max() * fs_tx)) + 8
        X = np.fft.fft(x, n)
        f = np.fft.fftfreq(n)
        g = self.emu.gains(t_air * self.emu.fs + np.arange(n) * (self.emu.fs / fs_tx))       # (n, taps): the channel at the true time of each output sample
        if self.normalise:
            g = g / np.sqrt(np.sum(np.abs(g) ** 2, axis=1, keepdims=True))
        y = np.zeros(n, complex)
        for i, di in enumerate(self.delays_s * fs_tx):
            y += g[:, i] * np.fft.ifft(X * np.exp(-2j * np.pi * f * di))
        return y

    def power_db_at(self, t):
        """Total tap power (dB) at the times t (s): the log's fade state of a burst."""
        g = self.emu.gain_at(np.atleast_1d(t))
        return 10 * np.log10(np.sum(np.abs(g) ** 2, axis=-1))


NOISE_BLOCK = 4096          # samples per counter-based noise block (task 0098 F.2)


@dataclass
class RxStream:
    """The device-rate receive stream of one station: continuous AWGN (sigma2 per sample) plus the bursts placed into it, fed to the station's
    the layer in order. `fed` = samples given to the server so far; a burst that would start before `fed` is shifted to `fed` and counted
    (`conflicts`: the simulation order could not follow the true order; the table flags rows with any)."""
    server: object
    sigma2: float
    rng: np.random.Generator
    fed: int = 0
    parts: list = field(default_factory=list)       # (first, samples)
    blinds: list = field(default_factory=list)      # own transmissions (first, end) in device samples
    conflicts: int = 0
    conflict_log: list = field(default_factory=list)     # (first wanted, fed, length) of each conflict
    events: list = field(default_factory=list)      # every event of the server, in order, with the index of the feed call
    chunk: int = 4096
    noise_key: object = None        # task 0098 F.2: an int = the noise of sample n is drawn from (key, n // NOISE_BLOCK), independent of how the stream is cut into feeds; None = per-feed draws of `rng` (the published tables)
    split_at_tx_event: bool = False   # task 0098 F.1: a feed ends at the next sample at which the server's TX path has something to do (server.next_tx_event())
    _nb: tuple = None               # the last noise block drawn: (index, samples)

    def add(self, first, y, allow_shift=True):
        if first < self.fed:
            if not allow_shift:
                raise RuntimeError("burst before the fed position")
            self.conflicts += 1
            self.conflict_log.append((int(first), int(self.fed), len(y)))
            first = self.fed
        self.parts.append((first, np.asarray(y, np.complex64)))
        return first

    def blind(self, a, b):
        """The station transmits during device samples [a, b) of its own clock: what arrives then is not received (half duplex; the chip's RX path
        gives noise only, its own TX leakage is not modelled)."""
        self.blinds.append((int(a), int(b)))

    def noise(self, a, b):
        """The receiver noise of absolute device samples [a, b) (task 0098 F.2): complex Gaussian, variance sigma2 per sample, drawn per block of NOISE_BLOCK samples from a
        counter-based generator keyed by (noise_key, block index): the same samples however the stream is cut into feeds."""
        out = np.zeros(b - a, complex)
        if self.sigma2 <= 0:
            return out
        s = math.sqrt(self.sigma2 / 2)
        for k in range(a // NOISE_BLOCK, (b - 1) // NOISE_BLOCK + 1):
            if self._nb is None or self._nb[0] != k:
                g = np.random.Generator(np.random.Philox(np.random.SeedSequence([int(self.noise_key), int(k)])))
                self._nb = (k, (g.standard_normal(NOISE_BLOCK) + 1j * g.standard_normal(NOISE_BLOCK)) * s)
            lo, hi = max(a, k * NOISE_BLOCK), min(b, (k + 1) * NOISE_BLOCK)
            out[lo - a:hi - a] = self._nb[1][lo - k * NOISE_BLOCK:hi - k * NOISE_BLOCK]
        return out

    def _segment(self, a, b):
        n = b - a
        s = math.sqrt(self.sigma2 / 2)
        if self.noise_key is not None:
            x = self.noise(a, b)
        else:
            x = (self.rng.standard_normal(n) + 1j * self.rng.standard_normal(n)) * s if self.sigma2 > 0 else np.zeros(n, complex)
        sig = np.zeros(n, complex)
        keep = []
        for first, y in self.parts:
            lo, hi = max(a, first), min(b, first + len(y))
            if lo < hi:
                sig[lo - a:hi - a] += y[lo - first:hi - first]
            if first + len(y) > b:
                keep.append((first, y))
        self.parts = keep
        for lo, hi in self.blinds:
            lo, hi = max(a, lo), min(b, hi)
            if lo < hi:
                sig[lo - a:hi - a] = 0.0
        self.blinds = [(lo, hi) for lo, hi in self.blinds if hi > b]
        return (x + sig).astype(np.complex64)

    def feed_until(self, n_target, stop=None):
        """Feeds the server up to device sample n_target (in chunks of `chunk`); stops early after the chunk in which stop(events of this call) is true.
        Returns the new events."""
        new = []
        while self.fed < n_target:
            b = min(n_target, (self.fed // self.chunk + 1) * self.chunk)     # chunk ends on block boundaries: fed = the result position after a hit
            if self.split_at_tx_event:
                ev_at = self.server.next_tx_event()
                if self.fed < ev_at < b:
                    b = ev_at
            ev = self.server.rx_feed(self._segment(self.fed, b))
            self.fed = b
            new += ev
            self.events += ev
            if stop is not None and ev and stop(new):
                break
        return new


def noise_sigma2(esn0_db, device_rate):
    """AWGN variance per device sample for the Es/N0 of a 28.3 ksym/s payload (analysis/synth_v1.py: es x fs_out / FS / 10^(Es/N0 / 10)); None = no noise."""
    if esn0_db is None:
        return 0.0
    return ES_RATE0 * device_rate / F.FS / 10 ** (esn0_db / 10)
