# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tools/hat_pa.py (task 0087 item D.1): the PA-control rule of option (b) on a fake backend.

Every forbidden transition is refused, every way out drives GPIO22 low before GPIO23 is released, GPIO23 is never driven high,
and the flop never sees both asynchronous inputs high (row 4 of hat-datasheet-notes.md section 4) in any sequence.
"""
import itertools
import os
import signal
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import hat_pa  # noqa: E402
from hat_pa import ALLOW_RX, ALLOW_TX, FakeBackend, PaControl, PaError  # noqa: E402


class Watched(FakeBackend):
    """Fake that checks the invariants after every hardware action."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.rows = [self.flop_row()]

    def _check(self):
        row = self.flop_row()
        self.rows.append(row)
        assert row != 4, "both asynchronous inputs high"
        if self.level[ALLOW_TX]:
            assert self.driven.get(ALLOW_RX) is False, "GPIO22 high while GPIO23 is not driven low"

    def request_output_low(self, line):
        super().request_output_low(line)
        self._check()

    def set(self, line, high):
        assert not (line == ALLOW_RX and high), "GPIO23 driven high"
        if line == ALLOW_TX and high:
            assert self.driven.get(ALLOW_RX) is False and not self.level[ALLOW_RX]
        super().set(line, high)
        self._check()

    def release(self, line):
        if line == ALLOW_RX:
            assert not self.level[ALLOW_TX], "GPIO23 released while GPIO22 is high"
            assert ALLOW_TX not in self.driven or self.driven[ALLOW_TX] is False
        super().release(line)
        self._check()


def pa():
    hw = Watched()
    return hw, PaControl(hw)


def test_hold_rx_drives_gpio23_low_first():
    hw, p = pa()
    p.hold_rx()
    assert hw.actions[0] == ("request_low", ALLOW_RX)
    assert hw.actions[1] == ("request_low", ALLOW_TX)
    assert p.state == "rx_held" and hw.flop_row() == 1


def test_normal_cycle_order_and_rows():
    hw, p = pa()
    p.hold_rx()
    p.tx_on()
    assert hw.flop_row() == 2 and p.state == "tx_on"
    p.tx_off()
    p.release()
    assert hw.actions == [("request_low", ALLOW_RX), ("request_low", ALLOW_TX), ("set", ALLOW_TX, True),
                          ("set", ALLOW_TX, False), ("release", ALLOW_TX), ("release", ALLOW_RX)]
    assert p.state == "idle" and hw.flop_row() == 1 and not hw.driven
    assert 4 not in hw.rows and 3 not in hw.rows


@pytest.mark.parametrize("setup,action", [
    ([], "tx_on"),                       # GPIO22 high without GPIO23 held low
    ([], "tx_off"),
    ([], "release"),
    (["hold_rx"], "hold_rx"),            # double request
    (["hold_rx"], "tx_off"),
    (["hold_rx", "tx_on"], "tx_on"),
    (["hold_rx", "tx_on"], "release"),   # GPIO23 released while GPIO22 is high
    (["hold_rx", "tx_on"], "hold_rx"),
    ([], "drive_rx_high"),
    (["hold_rx"], "drive_rx_high"),
    (["hold_rx", "tx_on"], "drive_rx_high"),
])
def test_forbidden_transition_refused(setup, action):
    hw, p = pa()
    for a in setup:
        getattr(p, a)()
    before = (dict(hw.level), dict(hw.driven), len(hw.actions), p.state)
    with pytest.raises(PaError):
        getattr(p, action)()
    assert (dict(hw.level), dict(hw.driven), len(hw.actions), p.state) == before, "a refused transition changed something"


def test_every_sequence_keeps_the_rule():
    """All sequences of up to 6 calls: allowed calls keep the invariants (Watched asserts), refused ones change nothing; shutdown always ends idle."""
    calls = ["hold_rx", "tx_on", "tx_off", "release", "drive_rx_high", "shutdown"]
    n = 0
    for k in range(1, 7):
        for seq in itertools.product(calls, repeat=k):
            hw, p = pa()
            for c in seq:
                try:
                    getattr(p, c)()
                except PaError:
                    pass
                n += 1
            assert p.shutdown() and p.state == "idle" and not hw.driven and hw.flop_row() == 1
            assert 4 not in hw.rows
    assert n > 50000


def test_shutdown_from_tx_on_drives_gpio22_low_first():
    hw, p = pa()
    p.hold_rx()
    p.tx_on()
    n = len(hw.actions)
    assert p.shutdown()
    assert hw.actions[n:] == [("set", ALLOW_TX, False), ("release", ALLOW_TX), ("release", ALLOW_RX)]


def test_gpio22_stuck_high_keeps_gpio23_held():
    """GPIO22 reads high after it was driven low (a fault): GPIO23 is never released by the tool."""
    hw = FakeBackend()
    p = PaControl(hw)
    p.hold_rx()
    p.tx_on()
    hw.stuck_high.add(ALLOW_TX)
    assert not p.shutdown()
    assert ALLOW_RX in hw.driven and hw.driven[ALLOW_RX] is False
    assert ("release", ALLOW_RX) not in hw.actions


def test_gpio22_reads_high_after_release_keeps_gpio23_held():
    hw = FakeBackend()
    p = PaControl(hw)
    p.hold_rx()
    hw.stuck_high.add(ALLOW_TX)
    hw._update(ALLOW_TX)
    assert not p.shutdown()
    assert ("release", ALLOW_RX) not in hw.actions and ALLOW_RX in hw.driven


def test_gpio23_stuck_high_no_tx():
    """GPIO23 does not read low: GPIO22 is never requested or driven high; run does not start the command."""
    hw = FakeBackend(stuck_high=(ALLOW_RX,))
    started = []
    rc = hat_pa.main(["run", "--tx", "--", "true"], backend=hw, popen=lambda a: started.append(a))
    assert rc == 3 and not started
    assert ("set", ALLOW_TX, True) not in hw.actions and ("request_low", ALLOW_TX) not in hw.actions


def test_safe_on_busy_lines_fails_without_driving():
    hw = FakeBackend(busy=(ALLOW_RX, ALLOW_TX))
    assert hat_pa.main(["safe"], backend=hw) == 3
    assert hw.actions == []


def test_safe_and_status():
    hw = Watched()
    assert hat_pa.main(["safe"], backend=hw) == 0
    assert hw.actions == [("request_low", ALLOW_RX), ("request_low", ALLOW_TX), ("release", ALLOW_TX), ("release", ALLOW_RX)]
    assert hat_pa.main(["status"], backend=hw) == 0


class FakeChild:
    def __init__(self, rc=0, on_wait=None):
        self.rc, self.on_wait, self.signals, self.done = rc, on_wait, [], False

    def wait(self):
        if self.on_wait:
            self.on_wait(self)
        self.done = True
        return self.rc

    def poll(self):
        return self.rc if self.done else None

    def send_signal(self, s):
        self.signals.append(s)
        self.rc = -s

    def terminate(self):
        self.send_signal(signal.SIGTERM)


def test_run_tx_holds_while_child_runs_and_ends_low():
    hw = Watched()
    seen = {}

    def on_wait(child):
        seen["row"] = hw.flop_row()

    child = FakeChild(rc=0, on_wait=on_wait)
    rc = hat_pa.main(["run", "--tx", "--", "i2s_play", "x"], backend=hw, popen=lambda a: child)
    assert rc == 0 and seen["row"] == 2
    assert hw.flop_row() == 1 and not hw.driven
    assert hw.actions[-3:] == [("set", ALLOW_TX, False), ("release", ALLOW_TX), ("release", ALLOW_RX)]


def test_run_without_tx_never_raises_gpio22():
    hw = Watched()
    rc = hat_pa.main(["run", "--", "true"], backend=hw, popen=lambda a: FakeChild(rc=5))
    assert rc == 5 and ("set", ALLOW_TX, True) not in hw.actions


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_run_signal_passes_to_child_and_ends_low(sig):
    hw = Watched()

    def on_wait(child):
        os.kill(os.getpid(), sig)          # arrives while the child runs; the handler forwards it

    child = FakeChild(rc=0, on_wait=on_wait)
    old = signal.getsignal(sig)
    rc = hat_pa.main(["run", "--tx", "--", "sleep", "9"], backend=hw, popen=lambda a: child)
    assert child.signals == [sig] and rc == -sig
    assert hw.flop_row() == 1 and not hw.driven
    assert hw.actions[-3:] == [("set", ALLOW_TX, False), ("release", ALLOW_TX), ("release", ALLOW_RX)]
    assert signal.getsignal(sig) == old


def test_run_error_in_child_start_ends_low():
    hw = Watched()

    def boom(argv):
        raise FileNotFoundError(argv[0])

    with pytest.raises(FileNotFoundError):
        hat_pa.main(["run", "--tx", "--", "missing"], backend=hw, popen=boom)
    assert hw.flop_row() == 1 and not hw.driven and hw.actions[-3] == ("set", ALLOW_TX, False)


def test_run_needs_a_command():
    assert hat_pa.main(["run", "--tx"], backend=Watched()) == 2


def test_run_signal_with_a_closed_stderr_still_forwards_and_ends_low(monkeypatch):
    """The PC's ssh hangs up: stderr raises on write. The signal still reaches the child and GPIO22 still goes low first."""
    class Broken:
        def write(self, _):
            raise OSError(5, "Input/output error")

        def flush(self):
            raise OSError(5, "Input/output error")

    hw = Watched()

    def on_wait(child):
        monkeypatch.setattr(sys, "stderr", Broken())
        os.kill(os.getpid(), signal.SIGHUP)

    child = FakeChild(rc=0, on_wait=on_wait)
    rc = hat_pa.main(["run", "--tx", "--", "sleep", "9"], backend=hw, popen=lambda a: child)
    assert child.signals == [signal.SIGHUP] and rc == -signal.SIGHUP
    assert hw.actions[-3:] == [("set", ALLOW_TX, False), ("release", ALLOW_TX), ("release", ALLOW_RX)]
