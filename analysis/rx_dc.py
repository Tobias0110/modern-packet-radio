# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Receiver DC removal, stage (a) of task 0092 A (the reference of cpp/src/rx/dc_remover.h): a slow estimate of the constant at 0 Hz of the core-rate
stream, taken only over the samples that no burst covers, subtracted before the detectors. No high-pass filter: the single carrier sits at the LO and has
energy at DC (owner's decision, 2026-12-13).

The stream is cut into chunks of DC_CHUNK samples (absolute index // DC_CHUNK). Per chunk the stage keeps the sum of the samples after the blanker (the
blanker zeroes impulse windows: such a sample then counts as "equal to the estimate", it neither pulls nor pushes) and the sum of the estimate that was
subtracted from them; their sum over DC_CHUNK is the chunk's raw mean. The caller marks ranges that a burst covers (exclude) and moves a frontier behind
which nothing new can be learned (commit): a chunk wholly before the frontier is folded into the estimate when no range covers it, else skipped.

  estimate after the k-th folded chunk m_k:  est += w (m_k - est),  w = max(1 / k, 1 / DC_TAU_CHUNKS)
  (the plain mean of the first chunks, then the exponential average with the time constant DC_TAU_S)
  start-up (no chunk folded yet): the raw mean of the quietest complete chunk so far (smallest raw variance: sum |x|^2 / N - |mean|^2, the first on a tie),
  updated at each chunk end until the first fold. A burst raises a chunk's variance, a constant line does not, so the start-up estimate is not pulled by a
  burst at the stream start (the ungated mean of the first chunks was: task 0092, the header SINR of short recordings).

Arithmetic (the C++ port follows it): the estimate and the sums are complex double, the subtraction is complex64 (x - complex64(est)), the subtracted sum of a
piece is complex(complex64(est)) x its length. Operations per sample: 2 subtractions, 2 additions (the post-blanker sum), a few per chunk; until the first fold
(start-up, about 0.12 s) also the raw sum and power (2 multiplications, 4 additions).

    r = DcRemover()
    y_seg = r.subtract(x_seg, first)     # in order, contiguous
    r.accumulate(y_after_blanker, first) # in order, contiguous, never ahead of subtract
    r.exclude(lo, hi); r.commit(frontier)
"""
import numpy as np

FS = 226400.0
DC_CHUNK = 1024                       # samples per chunk (4.5 ms)
DC_RING = 2048                        # chunks kept (9.3 s): a frontier held longer than this drops the oldest chunk unfolded
DC_TAU_S = 2.0                        # time constant (owner 2026-12-13: "a few seconds"; the reason and the data in analysis/results/update80_0092/dc_removal.md)
DC_TAU_CHUNKS = int(round(DC_TAU_S * FS / DC_CHUNK))   # 442
DC_GUARD = 4096                       # samples kept out on each side of a known burst range (edge position uncertainty, filter reach)
DC_EDGE_HOLD = 260 * 32               # samples after an edge that no candidate explains: preamble + header (the part the chain knows nothing else of)
DC_BATCH_LAG = 26 * DC_CHUNK          # batch use (rx_v1 DC_REMOVE): the frontier lag of the streaming chain at scan 10 ms (4 (S + 2 W + LOOK_Z) + DC_GUARD, rounded up)


class DcRemover:
    def __init__(self):
        self.est = 0j
        self.good = 0                  # chunks folded
        self.start_sum = 0j            # start-up: raw sum and raw power of the current chunk
        self.start_pow = 0.0
        self.start_var = None          # raw variance of the quietest complete chunk so far
        self.sum_y = np.zeros(DC_RING, complex)
        self.sum_applied = np.zeros(DC_RING, complex)
        self.n_y = np.zeros(DC_RING, np.int64)
        self.excl = np.zeros(DC_RING, bool)
        self.created = 0               # chunks touched by subtract()
        self.next_commit = 0           # oldest chunk not yet folded or skipped
        self.sub_pos = 0
        self.acc_pos = 0
        self.future_hi = 0             # exclusion beyond the chunks created so far: a new chunk that starts before it is excluded
        self.stats = dict(folded=0, skipped=0, dropped=0, late=0)

    def estimate(self):
        return self.est

    def _create(self, c):
        while c - self.next_commit >= DC_RING:   # the frontier is held too long: the oldest chunk leaves unfolded
            self.next_commit += 1
            self.stats["dropped"] += 1
        s = c % DC_RING
        self.sum_y[s] = 0j
        self.sum_applied[s] = 0j
        self.n_y[s] = 0
        self.excl[s] = c * DC_CHUNK < self.future_hi
        self.created = c + 1
        self.start_sum, self.start_pow = 0j, 0.0

    def subtract(self, x, first):
        """x - estimate (complex64), x of the absolute samples first .. first + len(x) - 1 (contiguous with the previous call)."""
        assert first == self.sub_pos, "subtract: not contiguous"
        x = np.asarray(x, np.complex64)
        out = np.empty_like(x)
        i = 0
        while i < len(x):
            pos = first + i
            c = pos // DC_CHUNK
            if c >= self.created:
                self._create(c)
            n = min(len(x) - i, (c + 1) * DC_CHUNK - pos)
            e = np.complex64(self.est)
            seg = x[i:i + n]
            out[i:i + n] = seg - e
            self.sum_applied[c % DC_RING] += complex(e) * n
            if self.good == 0:   # start-up: the quietest complete chunk's raw mean
                sd = seg.astype(complex)
                self.start_sum += complex(np.sum(sd))
                self.start_pow += float(np.sum(sd.real ** 2 + sd.imag ** 2))
                if pos + n == (c + 1) * DC_CHUNK:   # the chunk is complete (its sums began at its first sample: the stream starts at 0)
                    m = self.start_sum / DC_CHUNK
                    v = self.start_pow / DC_CHUNK - (m.real ** 2 + m.imag ** 2)
                    if self.start_var is None or v < self.start_var:
                        self.start_var = v
                        self.est = m
            i += n
        self.sub_pos = first + len(x)
        return out

    def accumulate(self, y, first):
        """The same samples after the blanker (output i = input i), in order; never ahead of subtract()."""
        assert first == self.acc_pos and first + len(y) <= self.sub_pos, "accumulate: not contiguous or ahead of subtract"
        y = np.asarray(y, np.complex64)
        i = 0
        while i < len(y):
            pos = first + i
            c = pos // DC_CHUNK
            n = min(len(y) - i, (c + 1) * DC_CHUNK - pos)
            if c >= self.next_commit:
                self.sum_y[c % DC_RING] += complex(np.sum(y[i:i + n].astype(complex)))
                self.n_y[c % DC_RING] += n
            i += n
        self.acc_pos = first + len(y)

    def exclude(self, lo, hi):
        """No chunk that overlaps [lo, hi) is folded (chunks not created yet: those that start before hi)."""
        if hi <= lo:
            return
        c0, c1 = lo // DC_CHUNK, (hi - 1) // DC_CHUNK
        if c0 < self.next_commit:
            self.stats["late"] += 1    # a part of the range was folded already (the frontier was too far ahead)
        for c in range(max(c0, self.next_commit), min(c1, self.created - 1) + 1):
            self.excl[c % DC_RING] = True
        self.future_hi = max(self.future_hi, hi)

    def commit(self, frontier):
        """Folds or skips every complete chunk that ends at or before `frontier`."""
        while self.next_commit < self.created and (self.next_commit + 1) * DC_CHUNK <= frontier:
            s = self.next_commit % DC_RING
            if self.n_y[s] < DC_CHUNK:
                break
            if self.excl[s]:
                self.stats["skipped"] += 1
            else:
                m = (self.sum_y[s] + self.sum_applied[s]) / DC_CHUNK
                self.good += 1
                w = max(1.0 / self.good, 1.0 / DC_TAU_CHUNKS)
                self.est += w * (m - self.est)
                self.stats["folded"] += 1
            self.next_commit += 1


def startup_estimate(y, chunks=DC_BATCH_LAG // DC_CHUNK):
    """The start-up estimate alone, as the stage has it before its first fold: the raw mean of the quietest of the first `chunks` complete chunks of y
    (the frontier lag of the batch form; the mean of y when y is shorter than one chunk)."""
    y = np.asarray(y, complex)
    k = min(len(y) // DC_CHUNK, chunks)
    if k == 0:
        return complex(np.mean(y)) if len(y) else 0j
    b = y[:k * DC_CHUNK].reshape(k, DC_CHUNK)
    m = b.mean(axis=1)
    v = np.sum(b.real ** 2 + b.imag ** 2, axis=1) / DC_CHUNK - (m.real ** 2 + m.imag ** 2)
    return complex(m[int(np.argmin(v))])


def remove_batch(y, exclusions, lag=DC_BATCH_LAG, block=DC_CHUNK):
    """Batch form for the reference receiver: the stage run over y in blocks with the frontier `lag` samples behind the block start, every range of
    `exclusions` (lo, hi) registered when its start is reached (the chain registers a range when it learns of it, before the frontier passes it), no
    blanker (accumulate gets the subtracted samples). Returns (the corrected stream as complex64, the stage)."""
    r = DcRemover()
    ex = sorted((int(lo), int(hi)) for lo, hi in exclusions if hi > lo)
    out = np.empty(len(y), np.complex64)
    k = 0
    for a in range(0, len(y), block):
        b = min(len(y), a + block)
        while k < len(ex) and ex[k][0] < b:
            r.exclude(*ex[k])
            k += 1
        r.commit(a - lag)
        out[a:b] = r.subtract(y[a:b], a)
        r.accumulate(out[a:b], a)
    return out, r
