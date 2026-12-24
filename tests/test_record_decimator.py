# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis.record.Decimator: identical to the former lfilter + every decim-th sample path, over arbitrary chunking (task 0053 item 2d)."""
import numpy as np
import pytest
from scipy.signal import firwin, lfilter

from analysis.record import Decimator


def reference(x, taps, decim, chunks):
    zi, phase, out = np.zeros(len(taps) - 1, complex), 0, []
    for c in chunks:
        y, zi = lfilter(taps, 1.0, c, zi=zi)
        out.append(y[phase::decim].astype(np.complex64))
        phase = (phase - len(c)) % decim
    return np.concatenate(out)


@pytest.mark.parametrize("decim", [2, 4, 9])
def test_decimator_matches_lfilter_path(decim):
    rng = np.random.default_rng(decim)
    x = (rng.standard_normal(40000) + 1j * rng.standard_normal(40000)).astype(np.complex64)
    taps = firwin(24 * decim + 1, 0.8 / decim)
    cuts = np.sort(rng.choice(np.arange(1, len(x)), 25, replace=False))
    cuts = np.r_[cuts, cuts[3] + 1, cuts[3] + 2]                       # also chunks of 1 sample and shorter than decim
    chunks = np.split(x, np.unique(cuts))
    dec = Decimator(taps, decim)
    got = np.concatenate([dec(c) for c in chunks])
    ref = reference(x, taps, decim, chunks)
    assert len(got) == len(ref) == -(-len(x) // decim)
    np.testing.assert_allclose(got, ref, rtol=0, atol=2e-6)
