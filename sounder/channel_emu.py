# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Time-continuous channel emulator for the transmit side of the loopback and for receiver self-tests (task 0011).

Flat Rayleigh fading with Doppler (sum of sinusoids), optionally followed by the multipath tap profiles of ADR 0005
(ALPINE / STRESS, as sim/cmp.py PROFILES), a static scale, and a short windowed-sinc interpolator for fractional delays.

    emu = Emulator(226_400.0, fd_hz=13.4, seed=1)             flat Rayleigh, unit mean power
    emu = Emulator(226_400.0, 5.0, 1, profile="ALPINE")        3 taps, each faded independently with the same fd
    y = emu.process(x)                                         block by block; any split gives the same output
    emu.gain_at(t)                                             complex gain of every tap at the times t (s)

The channel is a deterministic function of the absolute sample index (counted from the first sample processed, or
from skip()): the tap gain is g(t) = sqrt(w) * sum_n exp(j (2 pi fd cos(a_n) t + phi_n)) / sqrt(N) with N = 64 arrival
angles a_n spread evenly over (0, pi) with a seeded jitter (all Doppler shifts differ, so the time average of |g|^2 is
exactly w and the spectrum has the Jakes shape with a fixed seed) and seeded random phases. The gain is evaluated on a
grid of 128 samples (1.77 kHz) and interpolated linearly (error below -50 dB for fd <= 20 Hz; the grid step shrinks
for larger fd). The multipath part is y[n] = sum_i g_i[n] (h_i * x)[n] with static FIR filters h_i (Kaiser-windowed
sinc, half width 8 samples) and a fixed bulk latency of `latency` samples (8: output is the input delayed by 8 samples
plus the tap delay). Mean power over all taps is 1 (tap powers normalised as sim/cmp.py draw_channel), so the AVERAGE
Es/N0 of a link is not changed by the emulator; gain_db scales it. Output stays complex128.
"""
import numpy as np
from scipy.signal import lfilter

PROFILES = {  # delay us, power dB (ADR 0005, identical to sim/cmp.py)
    "ALPINE": [(0, 0), (8, -6), (20, -10)],
    "STRESS": [(0, 0), (12, -4), (30, -7), (60, -12)],
}
N_SIN = 64
GRID = 128
HALF = 8                     # interpolation filter half width, samples


def frac_delay_fir(delay, latency=HALF, half=HALF, beta=8.0):
    """FIR whose response is a delay of latency + delay samples (delay >= 0, may be fractional): Kaiser-windowed sinc,
    unit DC gain. For delay = 0 it is a pure delay of `latency` samples."""
    k = np.arange(latency + int(np.ceil(delay)) + half + 1)
    n = k - latency - delay
    h = np.sinc(n) * np.where(np.abs(n) < half + 1, np.i0(beta * np.sqrt(np.clip(1 - (n / (half + 1)) ** 2, 0, None))) / np.i0(beta), 0.0)
    return h / h.sum()


class Emulator:
    """Fading channel applied to consecutive blocks of baseband samples at fs.

    fd_hz: maximum Doppler shift (0: static complex gain). profile: None (flat) or "ALPINE" / "STRESS" or a list of
    (delay us, power dB). gain_db: static scale. limit: optional hard limit of |output| (DAC full scale), counted in
    `n_clipped`. Attributes: n (absolute index of the next sample), events (tag, start sample, length) from
    emulate_blocks, peak (largest |output|), latency (samples, 0 for the flat channel)."""

    def __init__(self, fs, fd_hz, seed=1, profile=None, gain_db=0.0, limit=None, latency=HALF):
        self.fs, self.fd, self.seed, self.gain_db, self.limit = float(fs), float(fd_hz), seed, float(gain_db), limit
        self.profile_name = profile if isinstance(profile, str) else ("custom" if profile else None)
        prof = PROFILES[profile] if isinstance(profile, str) else (list(profile) if profile else [(0, 0)])
        self.delays_us = np.array([p[0] for p in prof], float)
        w = 10 ** (np.array([p[1] for p in prof], float) / 10)
        self.power = w / w.sum()
        self.ntaps = len(prof)
        self.flat = profile is None
        self.latency = 0 if self.flat else latency
        rng = np.random.default_rng([seed, 0x0F4D])
        n = np.arange(N_SIN)
        ang = np.pi * (n + 0.5 + rng.uniform(-0.25, 0.25, (self.ntaps, N_SIN))) / N_SIN
        self.freq = self.fd * np.cos(ang)                                 # (taps, N) Doppler shifts, Hz
        self.phase = rng.uniform(0, 2 * np.pi, (self.ntaps, N_SIN))
        self.amp = np.sqrt(self.power) * 10 ** (self.gain_db / 20)
        self.step = int(np.clip(self.fs / (max(self.fd, 1.0) * 128), 1, GRID))
        self.fir = [None if self.flat else frac_delay_fir(d * 1e-6 * self.fs, self.latency) for d in self.delays_us]
        self.reset()

    def reset(self, n=0):
        """Back to absolute sample n with empty filter memory."""
        self.n = self.n_max = int(n)
        self._zi = [None if f is None else np.zeros(len(f) - 1, complex) for f in self.fir]
        self.events, self.peak, self.n_clipped = [], 0.0, 0

    def seek(self, n):
        """Set the channel time to absolute sample n (filter memory cleared): the next samples see the channel as it is at
        n, whatever was processed before. The channel is a function of absolute time, so this is only a choice of where to look."""
        self.n = int(n)
        self.n_max = max(self.n_max, self.n)
        self._zi = [None if f is None else np.zeros(len(f) - 1, complex) for f in self.fir]

    def skip(self, n):
        """Advance the channel time by n samples of silence without processing them."""
        self.seek(self.n + int(n))

    def _grid(self, k):
        """Complex tap gains (without amp) at grid points k (integer array): shape (taps, len(k))."""
        t = k * self.step / self.fs
        arg = 2 * np.pi * self.freq[:, :, None] * t[None, None, :] + self.phase[:, :, None]
        return np.exp(1j * arg).sum(1) / np.sqrt(N_SIN)

    def gains(self, idx):
        """Complex gain of every tap at (fractional) sample positions idx: shape (len(idx), taps), amplitude and static scale included."""
        u = np.asarray(idx, float) / self.step
        k0 = np.floor(u).astype(np.int64)
        need = np.unique(np.r_[k0, k0 + 1])                   # grid points actually used (sparse for logs)
        g = self._grid(need)
        f = u - k0
        i0 = np.searchsorted(need, k0)
        out = g[:, i0] * (1 - f) + g[:, i0 + 1] * f
        return (out * self.amp[:, None]).T

    def gain_at(self, t):
        """Complex gain of every tap at times t (seconds from sample 0), shape t.shape + (taps,)."""
        t = np.asarray(t, float)
        return self.gains(np.atleast_1d(t).ravel() * self.fs).reshape(t.shape + (self.ntaps,))

    def process(self, block):
        """Apply the channel to the next len(block) samples; state carries over to the next call."""
        x = np.asarray(block, complex)
        m = len(x)
        if m == 0:
            return x.copy()
        g = self.gains(self.n + np.arange(m))
        if self.flat:
            y = g[:, 0] * x
        else:
            y = np.zeros(m, complex)
            for i, f in enumerate(self.fir):
                u, self._zi[i] = lfilter(f, 1.0, x, zi=self._zi[i])
                y += g[:, i] * u
        self.n += m
        self.n_max = max(self.n_max, self.n)
        a = np.abs(y)
        self.peak = max(self.peak, float(a.max()))
        if self.limit is not None:
            over = a > self.limit
            if over.any():
                self.n_clipped += int(over.sum())
                y[over] *= self.limit / a[over]
        return y


def from_spec(spec, fs, limit=0.98):
    """Emulator from a command-line string 'fd_hz[,PROFILE[,seed[,gain_db]]]', e.g. '13.4' or '5,ALPINE,7,-3' ('-' or '' = flat)."""
    f = [x.strip() for x in str(spec).split(",")] + [""] * 4
    return Emulator(fs, float(f[0]), int(f[2] or 1), None if f[1] in ("", "-", "flat") else f[1], float(f[3] or 0.0), limit)


def emulate_blocks(blocks, emu, skip_s=0.0):
    """Pass a generator of (tag, samples) through the emulator. Blocks with a tag other than None are logged in
    emu.events as (tag, start sample, length). A tag that is a dict with the key "channel_n" first moves the channel time to that
    sample (Emulator.seek): the closed-loop test places every burst at its protocol time instead of the wall-clock time of the
    host software. skip_s (simulation only): after every tagged block the channel time
    jumps by skip_s seconds without any samples, so that successive bursts of a synthetic recording see independent fades."""
    for tag, x in blocks:
        if isinstance(tag, dict) and "channel_n" in tag:
            emu.seek(tag["channel_n"])
        if tag is not None:
            emu.events.append((tag, emu.n, len(x)))
        yield tag, emu.process(x)
        if tag is not None and skip_s:
            emu.skip(int(round(skip_s * emu.fs)))


def write_gain_log(path, emu, t0=0.0, t1=None, rate=1000.0, **meta):
    """Gain time series of the emulator (default: from 0 to the end of the last logged block) at `rate` Hz to an .npz file:
    t (s), gain (complex64, [time, tap], with tap amplitude and static scale), tap delays / powers, parameters and the
    logged blocks (event_tag, event_start_s, event_len_s). Meta keywords are stored as extra arrays."""
    t1 = (max((e[1] + e[2] for e in emu.events), default=emu.n_max) / emu.fs) if t1 is None else t1
    t = t0 + np.arange(int(round((t1 - t0) * rate))) / rate
    ev = emu.events
    np.savez_compressed(
        path, t=t, gain=emu.gain_at(t).astype(np.complex64) if len(t) else np.zeros((0, emu.ntaps), np.complex64),
        fs=emu.fs, fd_hz=emu.fd, seed=emu.seed, gain_db=emu.gain_db, profile=str(emu.profile_name),
        delays_us=emu.delays_us, tap_power=emu.power, latency=emu.latency,
        event_tag=np.array([str(e[0]) for e in ev], str), event_start_s=np.array([e[1] / emu.fs for e in ev]),
        event_len_s=np.array([e[2] / emu.fs for e in ev]), **meta)
    return path
