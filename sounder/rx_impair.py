# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Receive-side impairments for the conducted two-station bench (task 0038 item 3): dropouts and digital noise.

The cabled bench has an SNR of 40 dB and more, far above the thresholds of the ladder, and no step attenuator. Both are therefore
done in software on the received window before it is decoded:

1. dropout schedule: a gain profile (steps with optional ramps, e.g. 3 s at -30 dB every 30 s, task 0033), evaluated at the protocol
   time of the burst (the clock of analysis.link_test, not wall time). The receiver's own noise is not faded: the noise that the gain
   removes is put back, so that a fade lowers the SNR (a gain on the recorded stream would scale signal and noise together).
2. white complex noise of known variance such that the SNR in 34 kHz equals a target. The native SNR is the measured burst power over the
   measured in-band noise floor of the receiver (sigma2, from sounder.two_station.measure_noise, nothing transmitting); the added
   variance is  P_ref * FS / 34 kHz / SNR_target - sigma2  (nothing is added when the target is above the native SNR). The effective SNR
   that is logged is computed from both noise powers. Convention as analysis.link_test: SNR = mean burst power / noise power in 34 kHz.
"""
import numpy as np

REF_BW = 34e3
FS = 226.4e3


class Dropouts:
    """Gain profile: `depth_db` down for `duration_s` once per `period_s`, the first one starting at `start_s`; linear (in dB) ramps of
    `ramp_s` at both edges (inside the duration)."""

    def __init__(self, period_s=30.0, duration_s=3.0, depth_db=30.0, start_s=10.0, ramp_s=0.0):
        self.period, self.duration, self.depth, self.start, self.ramp = period_s, duration_s, depth_db, start_s, ramp_s

    def gain_db(self, t):
        if t < self.start:
            return 0.0
        ph = (t - self.start) % self.period
        if ph >= self.duration:
            return 0.0
        if self.ramp > 0:
            return -self.depth * min(1.0, ph / self.ramp, (self.duration - ph) / self.ramp)
        return -self.depth

    def describe(self):
        return {"period_s": self.period, "duration_s": self.duration, "depth_db": self.depth, "start_s": self.start, "ramp_s": self.ramp}


def burst_power(y, floor_var=None, smooth=113):
    """Mean power per sample of the strongest burst in window y (None if there is none): the samples whose smoothed power (about 0.5 ms)
    is above a quarter of the 90th percentile and at least 20 dB above the noise `floor_var` (full-band variance per sample, if known)."""
    if len(y) < 4 * smooth:
        return None
    p = np.abs(y) ** 2
    sm = np.convolve(p, np.ones(smooth) / smooth, "same")
    top = np.percentile(sm, 99)
    if top <= 0 or (floor_var is not None and top < 100 * floor_var):
        return None
    sel = sm > 0.25 * top
    sel[:smooth] = sel[-smooth:] = False
    return float(p[sel].mean()) if sel.sum() > 4 * smooth else None


class RxImpair:
    def __init__(self, target_snr_db=None, dropouts=None, seed=1, fs=FS):
        self.target, self.drop, self.seed, self.fs = target_snr_db, dropouts, seed, fs
        self.p_ref = {}      # per receiver: last measured burst power (un-faded)
        self.count = 0

    def apply(self, y, sigma2, t_s=0.0, key="rx", floor_var=None):
        """(y', stats): y' = g * y + noise. sigma2: white-equivalent in-band noise variance per sample of this receiver."""
        y = np.asarray(y, complex)
        g_db = self.drop.gain_db(t_s) if self.drop is not None else 0.0
        p = burst_power(y, floor_var)
        if p is not None:       # measured on the raw window, before the gain: the un-faded reference power
            self.p_ref[key] = p
        p_ref = self.p_ref.get(key)
        stats = {"gain_db": g_db, "p_ref_dbfs": None if p_ref is None else 10 * np.log10(p_ref), "sigma2_dbfs": 10 * np.log10(sigma2),
                 "target_snr_db": self.target, "native_snr_db": None, "added_noise_var": 0.0, "eff_snr_db": None, "burst_found": p is not None}
        if p_ref is None:
            return y, stats
        bw = REF_BW / self.fs
        native = p_ref / (sigma2 * bw)
        g2 = 10 ** (g_db / 10)
        add = 0.0
        if self.target is not None:
            add = max(0.0, p_ref / bw / 10 ** (self.target / 10) - sigma2)
        extra = add + (1.0 - g2) * sigma2            # the noise the gain removed is put back
        if g_db != 0.0:
            y = y * np.sqrt(g2)
        if extra > 0:
            self.count += 1
            r = np.random.default_rng([self.seed, self.count])
            y = y + np.sqrt(extra / 2) * (r.standard_normal(len(y)) + 1j * r.standard_normal(len(y)))
        stats |= {"native_snr_db": float(10 * np.log10(native)), "added_noise_var": float(add),
                  "eff_snr_db": float(10 * np.log10(p_ref * g2 / ((sigma2 + add) * bw)))}
        return y, stats
