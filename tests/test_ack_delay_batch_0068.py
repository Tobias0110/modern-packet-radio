# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0068 item 5: the batch ACK-delay table reproduces the answers page (section 4) and the 0047 model."""
import pytest

from analysis import ack_delay_batch_0068 as B

# Task 0088 (one exchange definition): streaming, batch NEON, batch scalar, fixed 90 ms ACK delay. Before (header counted twice):
# {250: (13.72, 13.72, 13.72, 8.75), 1024: (42.44, 41.41, 39.66, 29.69), 2048: (64.16, 60.48, 56.81, 48.44), 4096: (86.21, 78.56, 72.48, 70.77), 7936: (103.40, 91.83, 83.63, 91.10)}
ANSWERS = {250: (18.50, 18.50, 18.50, 10.47), 1024: (52.73, 51.15, 48.50, 34.38), 2048: (75.26, 70.25, 65.34, 54.50),
           4096: (95.69, 86.35, 79.06, 77.04), 7936: (110.15, 97.12, 87.99, 96.30)}


def test_answers_table_reproduced():
    for r in B.answers_table():
        exp = ANSWERS[r["bytes"]]
        got = (r["streaming"], r["batch_neon"], r["batch_scalar"], r["fixed90"])
        assert got == pytest.approx(exp, abs=0.015)


def test_proportional_assumption_against_the_model():
    rows, per_cw = B.check_assumption()
    big = [r for r in rows if r["bytes"] >= 1024]
    assert all(abs(r["prop_neon_ms"] - r["model_neon_ms"]) < 0.6 for r in big)
    assert per_cw["neon"]["prop_500B_ms"] > 2 * per_cw["neon"]["tail_codeword_ms"]      # per codeword the assumption does not hold
