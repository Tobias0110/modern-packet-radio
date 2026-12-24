# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Group-delay tolerance (task 0057 item 5, docs/hardware/group-delay-0057.md): a pure delay is free, a 0.5 T parabolic GD costs little."""
import numpy as np

from analysis import group_delay_0057 as G
from analysis import rx_v1, synth_v1
from sounder import frame_v1 as F

RATE = 28300


def _decode(profile, d_s, mode="64-QAM 5/6", n=4, esn0=45.0, seed=3):
    bursts = [F.build_burst(F.Header(source="OE3TEC", seq=seed + i), F.test_payload(seed + i, 256), mode, RATE) for i in range(n)]
    y, _ = synth_v1.recording(bursts, esn0, seed=seed, emu=G.GroupDelay(profile, d_s, 0.6 * RATE))
    return [b for b in rx_v1.receive(y) if b["hdr_ok"]]


def test_pure_delay_equals_zero_delay():
    ref = _decode("const", 0.0)
    for d in (0.5 / F.FS, 1.0 / F.FS):          # sub-sample and one-sample delay (the timing recovery absorbs it)
        r = _decode("const", d)
        assert len(r) == len(ref) == 4
        assert [b["pay_ok"] for b in r] == [b["pay_ok"] for b in ref] == [True] * 4
        assert [b["bit_errors"] for b in r] == [b["bit_errors"] for b in ref]
        assert abs(np.median([b["sinr_pay_db"] for b in r]) - np.median([b["sinr_pay_db"] for b in ref])) < 0.3


def test_parabolic_gd_half_symbol_costs_tenths_of_a_db():
    ref = _decode("par", 0.0)
    r = _decode("par", 0.5 / RATE)
    assert len(r) == 4 and all(b["pay_ok"] for b in r)
    loss = np.median([b["sinr_pay_db"] for b in ref]) - np.median([b["sinr_pay_db"] for b in r])
    assert loss < 0.8, loss                     # measured 0.4 dB (documented limit: a few tenths)
