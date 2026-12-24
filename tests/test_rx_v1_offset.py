# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Constant offset term of the frame v1 receiver (task 0019): a TX LO line at the signal centre is estimated and removed."""
import numpy as np
import pytest

from analysis import rx_v1, synth_v1
from sounder import frame_v1 as F


def run(line_db, esn0=32.0, term=True, n=4, seed=3, line_at="tx", mode="64-QAM 5/6"):
    old = rx_v1.OFFSET_LS, rx_v1.OFFSET_POST
    rx_v1.OFFSET_LS = rx_v1.OFFSET_POST = term
    try:
        bursts = [F.build_burst(F.Header(source="OE3TEC", seq=seed + i), F.test_payload(seed + i, 250), mode, 28300) for i in range(n)]
        y, _ = synth_v1.recording(bursts, esn0, seed=seed, line_db=line_db, line_at=line_at)
        got = [b for b in rx_v1.receive(y) if b["hdr_ok"]]
    finally:
        rx_v1.OFFSET_LS, rx_v1.OFFSET_POST = old
    return got


def sinr(got):
    return float(np.median([b["sinr_pay_db"] for b in got if b["pay_ok"]]))


@pytest.mark.parametrize("line_at", ["tx", "rx"])
def test_line_at_minus_12_db_is_removed(line_at):
    clean, line = run(None), run(-12.0, line_at=line_at)
    assert len(line) == 4 and all(b["pay_ok"] and b.get("is_test") for b in line)   # 64-QAM 5/6 decodes
    assert sinr(line) > sinr(clean) - 1.0
    assert min(b["sinr_hdr_db"] for b in line) > 25.0
    off = run(-12.0, term=False, line_at=line_at)           # without the term the same recording is lost (PER 1 at this level)
    assert not any(b["pay_ok"] for b in off)


def test_clean_case_unchanged_by_the_term():
    on, off = run(None, esn0=19.2, n=6), run(None, esn0=19.2, term=False, n=6)
    assert [b["pay_ok"] for b in on] == [b["pay_ok"] for b in off]
    assert abs(sinr(on) - sinr(off)) < 0.1
    on, off = run(None, esn0=6.0, mode="QPSK 1/2", n=6), run(None, esn0=6.0, term=False, mode="QPSK 1/2", n=6)
    assert abs(np.median([b["sinr_pay_db"] for b in on]) - np.median([b["sinr_pay_db"] for b in off])) < 0.1
