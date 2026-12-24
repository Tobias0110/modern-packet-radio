# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""RRC pulse shaping and the waveform generators for the three modes (sounder, packets, cw).

Generators yield complex baseband blocks at sps * symbol_rate, scaled so that full scale is |x| = 1.
"""
import itertools

import numpy as np

from .common import RRC_ALPHA, RRC_SPAN, SPS, FrameConfig
from .frame import frame_symbols


def rrc(alpha=RRC_ALPHA, sps=SPS, span=RRC_SPAN):
    """Root-raised-cosine taps, span*sps+1 long, unit energy; same definition as sim/cmp.py:rrc."""
    t = np.arange(-(span * sps // 2), span * sps // 2 + 1) / sps
    h = np.empty_like(t)
    zero = np.abs(t) < 1e-9
    sing = np.abs(np.abs(4 * alpha * t) - 1) < 1e-9
    reg = ~(zero | sing)
    tr = t[reg]
    h[reg] = ((np.sin(np.pi * tr * (1 - alpha)) + 4 * alpha * tr * np.cos(np.pi * tr * (1 + alpha)))
              / (np.pi * tr * (1 - (4 * alpha * tr) ** 2)))
    h[zero] = 1 - alpha + 4 * alpha / np.pi
    h[sing] = alpha / np.sqrt(2) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * alpha))
                                    + (1 - 2 / np.pi) * np.cos(np.pi / (4 * alpha)))
    return h / np.sqrt(np.sum(h ** 2))


def shape(symbols, sps=SPS, h=None):
    """Full linear convolution (with both filter tails): len(symbols)*sps + len(h) - 1 samples."""
    h = rrc(sps=sps) if h is None else h
    up = np.zeros(len(symbols) * sps, complex)
    up[::sps] = symbols
    return np.convolve(up, h)


class ContinuousShaper:
    """Pulse shaping of an unbounded symbol stream, block by block, without seams.

    Each call returns len(symbols)*sps samples. Symbol k of the stream peaks at output sample
    k*sps + delay, delay = span*sps/2.
    """

    def __init__(self, sps=SPS, span=RRC_SPAN):
        self.sps, self.span = sps, span
        self.h = rrc(sps=sps, span=span)
        self.tail = np.zeros(span, complex)
        self.delay = span * sps // 2

    def __call__(self, symbols):
        ext = np.r_[self.tail, symbols]
        y = shape(ext, self.sps, self.h)
        self.tail = ext[-self.span:]
        n0 = self.span * self.sps
        return y[n0:n0 + len(symbols) * self.sps]

    def flush(self):
        """Remaining filter tail (span*sps samples) after the last symbol."""
        return self(np.zeros(self.span, complex))


def reference_scale(cfg: FrameConfig, sps=SPS, frames=8):
    """Mean power of the shaped frame stream (unscaled), from a few consecutive frames."""
    sh = ContinuousShaper(sps)
    sh(frame_symbols(cfg, 0))  # fill the filter
    x = np.concatenate([sh(frame_symbols(cfg, c)) for c in range(1, frames + 1)])
    return np.mean(np.abs(x) ** 2)


def sounder_blocks(cfg: FrameConfig, rms_dbfs, sps=SPS, start_counter=0, frames=None):
    """Frames back to back. Yields (counter, samples); the block for frame n starts where its first
    symbol enters the filter, so the first preamble symbol peaks ContinuousShaper.delay samples later.
    With a finite number of frames the last block is (None, filter tail)."""
    sh = ContinuousShaper(sps)
    g = 10 ** (rms_dbfs / 20) / np.sqrt(reference_scale(cfg, sps))
    for counter in itertools.count(start_counter) if frames is None else range(start_counter, start_counter + frames):
        yield counter, g * sh(frame_symbols(cfg, counter))
    yield None, g * sh.flush()


def rc_ramp(n):
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def packet_blocks(cfg: FrameConfig, rms_dbfs, gap_s, ramp_symbols=4, sps=SPS, start_counter=0):
    """Bursts (full RRC tails, raised-cosine ramp over the outer ramp_symbols of each tail) plus a gap of
    zeros. rms_dbfs refers to the burst itself. The first preamble symbol peaks at sample RRC_SPAN*sps/2."""
    h = rrc(sps=sps)
    g = 10 ** (rms_dbfs / 20) / np.sqrt(reference_scale(cfg, sps))
    nr = ramp_symbols * sps
    if nr > RRC_SPAN * sps // 2:
        raise ValueError("ramp longer than the filter tail")
    win = rc_ramp(nr)
    gap = np.zeros(int(round(gap_s * cfg.symbol_rate * sps)), complex)
    counter = start_counter
    while True:
        x = g * shape(frame_symbols(cfg, counter), sps, h)
        x[:nr] *= win
        x[-nr:] *= win[::-1]
        yield counter, np.r_[x, gap]
        counter += 1


def cw_blocks(fs, offset_hz, rms_dbfs, block=8192):
    """Unmodulated carrier at offset_hz from the centre, phase continuous across blocks."""
    a = 10 ** (rms_dbfs / 20)
    n0 = 0
    while True:
        n = n0 + np.arange(block)
        yield None, a * np.exp(2j * np.pi * offset_hz * n / fs)
        n0 += block
