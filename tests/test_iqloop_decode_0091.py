# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0091 H.4: decode-time model `pi_v3b` of the IQ loop (the V3b-on fit of pi_checks_0091, the I/O and ACK parts of `pi`) and the --decode option of the loop tools."""
import json

import pytest

from analysis import v3b_loop_0091 as V
from sim.iqloop import timing


def test_pi_v3b_uses_the_v3b_on_fit_and_the_pi_io_parts():
    p, v = timing.load("pi"), timing.load("pi_v3b")
    f = json.load(open(timing.PI_CHECKS))["fit"]["v3b_on"]
    assert v.name == "pi_v3b" and v.c0_s == f["c0_fit"] and v.c1_s_per_bit == f["c1"] and v.c2_s_per_symbol == tuple(f["c2"])
    assert (v.io_s, v.ack_build_s) == (p.io_s, p.ack_build_s) and v.c2_s_per_symbol != p.c2_s_per_symbol
    assert v.decode_s(9, 0, 7936) > p.decode_s(9, 0, 7936)          # c2 is 17 .. 24 % higher (task 0091 V.3b on the Pi)
    with pytest.raises(ValueError):
        timing.load("nope")


def test_decode_option_reaches_the_cases():
    cs = V.make_cases([1], 900.0, "x", {"v3b off": "pi", "v3b on": "pi_v3b"})
    assert {c["variant"]: c["decode"] for c in cs} == {"v3b off": "pi", "v3b on": "pi_v3b"}
    assert {c["decode"] for c in V.make_cases([1], 900.0, "x")} == {"pi"}        # default = the V.5 run
