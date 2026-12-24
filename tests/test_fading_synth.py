# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Receiver self-test under emulated Rayleigh fading (task 0011 part 2): frame v1 bursts through the channel emulator + AWGN into
rx_v1.receive; PER against the detailed fading simulation sim/fading_*.json at the simulated average Es/N0 of its 10 % point.

The real receiver differs from the simulated one (training equalizer, Doppler-adaptive local-regression pilot tracking, sync and header
loss): PER given a decoded header within a factor 0.4 .. 1.9 of the simulated 10 % (measured 2026-10-18 with 600 bursts after the
Doppler changes: 0.08-0.14 at fd 0.5 Hz, 0.09-0.13 at 5 and 13.4 Hz; before: 0.19-0.22 at 13.4 Hz for 16/64-QAM, see
docs/channel-emulator.md and analysis/results/rx_doppler_check/). The simulation has no header loss: 0.3-5.5 % here, mostly
header outage in fades (QPSK at its low average Es/N0)."""
import numpy as np
import pytest

from analysis import fading_sweep as FS
from analysis import rx_v1
from sounder import frame_v1 as V1
from sounder.channel_emu import Emulator
from sounder.emu_radio import FakeLoop


def run(name, fd, esn0, n, seed=11, skip_s=None):
    emu = Emulator(V1.FS, fd, seed)
    loop = FakeLoop(-20.0, esn0 - 10 * np.log10(34e3 / 28300.0), emu, seed=seed, skip_s=(0.1 if fd > 1 else 1.5) if skip_s is None else skip_s)
    y = loop.record(FS.source(-20.0, 0.01, name, 250, 28300.0, "OE3TEC"), n * FS.burst_seconds(name, 250, 28300.0, 0.01))
    st = FS.stats(rx_v1.receive(y))
    return st, FS.burst_gain_db(emu, st["seq_first"], st["seq_last"])


def test_fading_per_follows_simulation_fast():
    """QPSK 1/2, fd 13.4 Hz, 3 dB above the simulated 10 % point (simulated PER about 3 %)."""
    esn0 = FS.sim_curve("QPSK 1/2", 13.4)[0] + 3.0
    st, g = run("QPSK 1/2", 13.4, esn0, 45)
    sim = FS.sim_per("QPSK 1/2", 13.4, esn0)
    assert 0.01 < sim < 0.06 and st["sent"] >= 40
    assert st["header_ok"] / st["sent"] > 0.85 and st["per_given_header"] < 0.2
    low, _ = run("QPSK 1/2", 13.4, esn0 - 7.0, 30)          # 7 dB lower: clearly worse, so the test cannot pass by accident
    assert low["per_all"] > st["per_all"] + 0.2


@pytest.mark.slow
@pytest.mark.parametrize("name", FS.MODES)
@pytest.mark.parametrize("fd", [13.4, 0.5])
def test_fading_per_at_simulated_10_percent_point(name, fd):
    esn0 = FS.sim_curve(name, fd)[0]
    st, g = run(name, fd, esn0, 150)
    sim = FS.sim_per(name, fd, esn0)
    assert sim == pytest.approx(0.1, abs=0.03) and st["sent"] >= 140
    assert 0.4 * sim <= max(st["per_given_header"], 1e-3) <= 1.9 * sim, (st, sim, g)
    assert st["header_ok"] / st["sent"] > (0.90 if fd > 1 else 0.95)
