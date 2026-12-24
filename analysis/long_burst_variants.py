# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Receiver variants of the long-burst study (task 0013): flags of analysis.rx_v1 (plain names), analysis.rx_v1_eq (prefix EQ.) and
study options (prefix _).

before   receiver of the repository before task 0013 (phase of the tracked gain interpolated without unwrapping)
after    receiver as it is now (all fixes of task 0013 at their defaults)
oracle   true emulator gain (times one complex constant and a phase ramp fitted on the pilots) instead of the pilot estimate
nosfo / sfo50 / sfom50   sample-clock search off / receiver clock +-50 ppm (resampled recording, search on)
simrx*   receiver of sim/fading_coded.py (W = 3 for fd 13.4 Hz, 5 for 5 Hz as in sim/fading_run.py) on the equalizer outputs of `after`
"""
VARIANTS = {
    "before": {"EQ.PHASE_UNWRAP": False},
    "after": {},
    "oracle": {"_oracle": True},
    "nosfo": {"SFO_TRACK": False},
    "sfo50": {"_sfo_ppm": 50.0},
    "sfo50_nosfo": {"_sfo_ppm": 50.0, "SFO_TRACK": False},
    "sfom50": {"_sfo_ppm": -50.0},
    "sfoh3": {"SFO_HALF": 3},
    "sfoh5": {"SFO_HALF": 5},
    "sfo50_h3": {"_sfo_ppm": 50.0, "SFO_HALF": 3},
    "sfo50_h5": {"_sfo_ppm": 50.0, "SFO_HALF": 5},
    "simrx3": {"_simrx": 3},
    "simrx5": {"_simrx": 5},
}
