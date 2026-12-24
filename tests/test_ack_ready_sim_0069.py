# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0069 item 2: the copied exchange logic with policies S and F reproduces tnc.radio_ack.run_exchange and the 0047 numbers."""
import random

import pytest

from analysis import ack_ready_sim_0069 as A
from tnc import airtime, ax25, hwprofile
from tnc.aggregator import Aggregator, RateBook
from tnc.radio_ack import run_exchange


class Script:
    def __init__(self, hdr=(), cw=(), ack=()):
        self.hdr, self.cw, self.ack = list(hdr), list(cw), list(ack)

    def hdr_ok(self, opt, t, d):
        return self.hdr.pop(0) if self.hdr else True

    def cw_ok(self, opt, n, t, d):
        return list(self.cw.pop(0)) if self.cw else [True] * n

    def ack_ok(self, t, hdr_ok):
        return hdr_ok and (self.ack.pop(0) if self.ack else True)

    def report(self, t):
        return 17.0


def make_burst(n_frames=7):
    ag = Aggregator(rates=RateBook(force=(10, 0)), ack_policy="aggregated")
    for i in range(n_frames):
        ag.add(ax25.i_frame("OE3BBB-1", "OE3AAA-1", i % 8, 0, bytes([i + 1]) * 241), "OE3BBB-1", 0.0)
    return ag.build(0.0)


SCRIPTS = [dict(), dict(cw=[[True, False, True, True]]), dict(ack=[False]), dict(hdr=[False]),
           dict(cw=[[False, False, True, True], [True, False]], ack=[True, False])]


@pytest.fixture
def zero_decode(monkeypatch):
    monkeypatch.setattr(A, "ready_model_s", lambda *a, **k: 0.0)
    monkeypatch.setattr(A, "f_fit_s", lambda *a, **k: 0.0)


@pytest.mark.parametrize("sc", SCRIPTS)
@pytest.mark.parametrize("delay", [0.0, 0.045, 0.090])
def test_policy_reproduces_run_exchange(zero_decode, sc, delay):
    b = make_burst()
    ref = run_exchange(b, 0.0, Script(**sc), min_ack_delay_s=delay)
    pol = A.Policy("S") if delay == 0 else A.Policy("F", d=delay)
    e = A.exchange(b.n_user, b.opt, Script(**sc), pol, random.Random(1))
    assert e["t_prot"] == pytest.approx(ref.t_end, abs=1e-12)
    assert e["rounds"] == ref.bursts and e["acked"] == (ref.result.status == "acked") and e["spurious"] == 0


@pytest.mark.parametrize("n,delay", [(250, 0.0), (2048, 0.045), (7936, 0.0595)])
def test_conservative_column_is_the_0047_formula(zero_decode, n, delay):
    g = A.clean_goodput(10, 0, n, A.Policy("F", d=delay) if delay else A.Policy("S"), n_ex=1)
    ref = hwprofile.PROTOCOL.goodput_kbps(n, airtime.burst_s(n, 10, 0), min_ack_delay_s=delay)
    assert g["kbps_cons"] == pytest.approx(ref, rel=1e-12)


def test_late_ack_is_a_spurious_timeout(monkeypatch):
    monkeypatch.setattr(A, "ready_model_s", lambda *a, **k: 0.100)       # ready 100 ms after the end, sender expects nothing
    monkeypatch.setattr(A, "f_fit_s", lambda *a, **k: 0.0)
    e = A.exchange(2048, A.opt_of(10, 0), A.Lossless(), A.Policy("A", k=0.0, m=0.005), random.Random(1))
    assert e["spurious"] == 4 and not e["acked"] and e["rounds"] == 4      # retry_max 3: four transmissions, every ACK late


def test_p_late_matches_monte_carlo():
    rng = random.Random(3)
    r0, s, thr = 0.090, 0.25, 0.120
    mc = sum(A.draw_r(rng, r0, s) > thr for _ in range(200_000)) / 200_000
    assert A.p_late(r0, s, thr) == pytest.approx(mc, rel=0.05)
