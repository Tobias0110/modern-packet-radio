#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""PA control of the SX1255 HAT on the Raspberry Pi (task 0087 item D.1, the rule of task 0084 option (b)).

The HAT's U3 (74LVC1G74) switches the chip's TX amplifier supply VBAT3 (docs/hardware/hat-datasheet-notes.md section 4):
GPIO22 = ALLOW_TX = /RD (pin 15), GPIO23 = ALLOW_RX = /SD (pin 16), both with 1 Mohm pull-downs on the HAT and input
pull-down in image/raspi.  Option (b): GPIO23 is held low and GPIO22 alone switches the supply (row 1 <-> row 2 of the
truth table, both defined).  The flop's output is undefined only after both asynchronous inputs are released together
(row 1 -> row 4), so:

  * GPIO23 is driven low and read back low BEFORE anything else; it is never driven high (no method does it).
  * GPIO22 goes high only while GPIO23 is driven low and was read back low just before.
  * GPIO22 goes low first, and is read back low, before GPIO23 is released (to its input with pull-down), on every way
    out: normal end, an error, SIGTERM / SIGINT / SIGHUP (the `run` command) and the `safe` command of a shell trap.
  * The two lines are requested and released one by one, never together.

Each line has its own gpiod request so that it can be released alone.  A freed line of the BCM2711 KEEPS its last
direction and level (read on the board 2026-12-07), so every release first switches the line to an input (its pull-down
then holds it low).  Consequence: a process killed with SIGKILL (no handler runs) leaves the lines as they were, GPIO22
possibly driven high; `hat_pa.py safe` (the `end` step and the traps of the group scripts) drives GPIO23 low, then
GPIO22 low, and releases them in order.  GPIO23 is only ever driven low, so it can never be left high.

Every transition is logged as one JSON line (stderr, and --log FILE).

  hat_pa.py status                      the two levels (read through input requests; refuses while another process holds a line)
  hat_pa.py safe                        GPIO23 low (read back), GPIO22 low (read back), release 22, then 23: the end state of every script
  hat_pa.py run [--tx] -- CMD ARGS...   hold GPIO23 low (and GPIO22 high with --tx) while CMD runs; then GPIO22 low first, then release.
                                        SIGTERM / SIGINT / SIGHUP are passed to CMD and end the hold the same way.  Exit: CMD's code, 3 on a
                                        GPIO error (CMD is not started, or is terminated), 2 usage.

Nothing here writes the chip's registers: the MODE TX bits are tools/sx1255_ctl.py's (--allow-tx), and the scripts set them only inside
`run --tx`, after this tool has verified the lines.
"""
import argparse
import json
import signal
import subprocess
import sys
import time

CHIP = "/dev/gpiochip0"
ALLOW_TX = 22       # /RD of U3
ALLOW_RX = 23       # /SD of U3


class PaError(RuntimeError):
    """A refused transition or a read-back that does not match."""


class GpiodBackend:
    """libgpiod v2 (python3-gpiod 2.x): one request per line."""

    def __init__(self, chip=CHIP):
        import gpiod  # lazy: the tests use the fake backend
        from gpiod.line import Direction, Value
        self._gpiod, self._dir, self._val = gpiod, Direction, Value
        self.chip = chip
        self.req = {}

    def request_output_low(self, line):
        self.req[line] = self._gpiod.request_lines(
            self.chip, consumer="hat_pa",
            config={line: self._gpiod.LineSettings(direction=self._dir.OUTPUT, output_value=self._val.INACTIVE)})

    def set(self, line, high):
        self.req[line].set_value(line, self._val.ACTIVE if high else self._val.INACTIVE)

    def get(self, line):
        """The pin level (BCM2711: the level register, also for an output)."""
        if line in self.req:
            return self.req[line].get_value(line) == self._val.ACTIVE
        r = self._gpiod.request_lines(self.chip, consumer="hat_pa_read",
                                      config={line: self._gpiod.LineSettings(direction=self._dir.INPUT)})
        try:
            return r.get_value(line) == self._val.ACTIVE
        finally:
            r.release()

    def release(self, line):
        """Back to an input (its pull-down then holds it low) BEFORE the request is freed: on the Pi a freed line keeps its last
        direction and level (read on the board 2026-12-07: GPIO23 stayed an output after the release)."""
        req = self.req.pop(line)
        try:
            req.reconfigure_lines({line: self._gpiod.LineSettings(direction=self._dir.INPUT)})
        finally:
            req.release()


class FakeBackend:
    """Test backend: pins with pull-downs, a log of every hardware action, optional faults."""

    def __init__(self, stuck_high=(), busy=()):
        self.level = {ALLOW_TX: False, ALLOW_RX: False}
        self.driven = {}             # line -> driven value while requested
        self.actions = []
        self.stuck_high = set(stuck_high)
        self.busy = set(busy)

    def _update(self, line):
        v = self.driven.get(line, False)          # released: pull-down
        self.level[line] = True if line in self.stuck_high else v

    def request_output_low(self, line):
        if line in self.busy:
            raise OSError(16, "Device or resource busy")
        assert line not in self.driven, "double request"
        self.driven[line] = False
        self._update(line)
        self.actions.append(("request_low", line))

    def set(self, line, high):
        assert line in self.driven, "set on a line not requested"
        self.driven[line] = bool(high)
        self._update(line)
        self.actions.append(("set", line, bool(high)))

    def get(self, line):
        if line in self.busy:
            raise OSError(16, "Device or resource busy")
        return self.level[line]

    def release(self, line):
        self.driven.pop(line)
        self._update(line)
        self.actions.append(("release", line))

    def flop_row(self):
        """Truth-table row of hat-datasheet-notes section 4 from the pin levels (1: both low, 2: TX only, 3: RX only, 4: both high)."""
        tx, rx = self.level[ALLOW_TX], self.level[ALLOW_RX]
        return {(False, False): 1, (True, False): 2, (False, True): 3, (True, True): 4}[(tx, rx)]


class PaControl:
    """The state machine: idle -> rx_held (GPIO23 low verified, GPIO22 low verified) <-> tx_on (GPIO22 high); back to idle via rx_held only."""

    def __init__(self, backend, log=None):
        self.hw = backend
        self.state = "idle"
        self.log_file = log

    def _log(self, event, **kw):
        rec = dict(t=round(time.time(), 6), event=event, state=self.state, **kw)
        line = json.dumps(rec)
        # never let a log write break a transition: stderr may be a closed terminal (the PC's ssh hung up) when a signal arrives
        try:
            print(line, file=sys.stderr, flush=True)
        except (OSError, ValueError):
            pass
        if self.log_file:
            try:
                with open(self.log_file, "a") as f:
                    f.write(line + "\n")
            except OSError:
                pass

    def _refuse(self, why):
        self._log("refused", reason=why)
        raise PaError(why)

    def _verify(self, line, want_high):
        got = self.hw.get(line)
        self._log("read", line=line, level=int(got))
        if got != want_high:
            raise PaError("GPIO%d reads %s, expected %s" % (line, "high" if got else "low", "high" if want_high else "low"))

    # --- transitions -------------------------------------------------------------------------------------------------------------
    def hold_rx(self):
        """idle -> rx_held: GPIO23 driven low and read back FIRST, then GPIO22 driven low and read back."""
        if self.state != "idle":
            self._refuse("hold_rx from state %s" % self.state)
        self.hw.request_output_low(ALLOW_RX)
        self.state = "rx23"                      # GPIO23 requested (driven low), GPIO22 not yet ours
        self._log("drive", line=ALLOW_RX, value=0)
        self._verify(ALLOW_RX, False)
        self.hw.request_output_low(ALLOW_TX)
        self._log("drive", line=ALLOW_TX, value=0)
        self._verify(ALLOW_TX, False)
        self.state = "rx_held"
        self._log("state")

    def tx_on(self):
        """rx_held -> tx_on: GPIO23 is read back low again just before GPIO22 goes high."""
        if self.state != "rx_held":
            self._refuse("tx_on from state %s (GPIO23 must be held low first)" % self.state)
        self._verify(ALLOW_RX, False)
        self.hw.set(ALLOW_TX, True)
        self.state = "tx_on"
        self._log("drive", line=ALLOW_TX, value=1)
        self._verify(ALLOW_TX, True)
        self._log("state")

    def tx_off(self):
        """tx_on -> rx_held: GPIO22 low, read back."""
        if self.state != "tx_on":
            self._refuse("tx_off from state %s" % self.state)
        self.hw.set(ALLOW_TX, False)
        self._log("drive", line=ALLOW_TX, value=0)
        self._verify(ALLOW_TX, False)
        self.state = "rx_held"
        self._log("state")

    def release(self):
        """rx_held -> idle: GPIO22 released first (it is low), read back low, then GPIO23 released.  Refused from tx_on."""
        if self.state == "tx_on":
            self._refuse("release while GPIO22 is high (tx_off first)")
        if self.state not in ("rx_held", "rx23"):
            self._refuse("release from state %s" % self.state)
        if self.state == "rx_held":
            self._verify(ALLOW_TX, False)
            self.hw.release(ALLOW_TX)
            self._log("release", line=ALLOW_TX)
            self.state = "rx23"
        # GPIO22 must read low (now as an input with its pull-down) right before GPIO23 is let go; otherwise GPIO23 stays held low
        self._verify(ALLOW_TX, False)
        self.hw.release(ALLOW_RX)
        self._log("release", line=ALLOW_RX)
        self.state = "idle"
        self._log("state")

    def drive_rx_high(self):
        """Never allowed in option (b): GPIO23 high could release both asynchronous inputs together."""
        self._refuse("GPIO23 is never driven high (option (b): ALLOW_RX stays low)")

    def shutdown(self):
        """The way out from any state: GPIO22 low first (if it is ours and high), then release in order. Errors are logged, not raised,
        and the remaining steps still run; returns True when the lines end low and released."""
        ok = True
        if self.state == "tx_on":
            try:
                self.tx_off()
            except Exception as e:  # noqa: BLE001 - the shutdown must go on
                ok = False
                self._log("error", where="tx_off", error=str(e))
                if self.state == "tx_on":
                    # read-back failed after the write: GPIO22 is driven low; keep GPIO23 held and stop here (never release 23 while 22 may be high)
                    self._log("hold", reason="GPIO22 not verified low: GPIO23 stays held low; the process exit releases both to their pull-downs")
                    return False
        if self.state in ("rx_held", "rx23"):
            try:
                self.release()
            except Exception as e:  # noqa: BLE001
                ok = False
                self._log("error", where="release", error=str(e))
        return ok and self.state == "idle"


def cmd_status(hw):
    tx, rx = hw.get(ALLOW_TX), hw.get(ALLOW_RX)
    row = {(False, False): 1, (True, False): 2, (False, True): 3, (True, True): 4}[(tx, rx)]
    print(json.dumps(dict(gpio22_allow_tx=int(tx), gpio23_allow_rx=int(rx), row=row,
                          tx_supply="on" if row in (2, 4) else "off")))
    return 0 if row == 1 else 1


def cmd_safe(pa):
    try:
        pa.hold_rx()
    except Exception as e:  # noqa: BLE001
        pa._log("error", where="hold_rx", error=str(e))
        pa.shutdown()
        return 3
    return 0 if pa.shutdown() else 3


def cmd_run(pa, tx, argv, popen=subprocess.Popen):
    state = {"sig": None}
    child = {"p": None}

    def on_signal(signum, _frame):
        state["sig"] = signum
        pa._log("signal", signum=signum)
        if child["p"] is not None and child["p"].poll() is None:
            child["p"].send_signal(signum)

    old = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    rc = 3
    try:
        pa.hold_rx()
        if tx:
            pa.tx_on()
        if state["sig"] is None:
            pa._log("start", cmd=argv)
            child["p"] = popen(argv)
            while True:
                try:
                    rc = child["p"].wait()
                    break
                except InterruptedError:
                    continue
            pa._log("child_exit", rc=rc)
        else:
            rc = 128 + state["sig"]
    except PaError as e:
        pa._log("error", where="run", error=str(e))
        if child["p"] is not None and child["p"].poll() is None:
            child["p"].terminate()
            child["p"].wait()
        rc = 3
    finally:
        if not pa.shutdown():
            rc = 3
        for s, h in old.items():
            signal.signal(s, h)
    return rc


def build_parser():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--chip", default=CHIP)
    p.add_argument("--log", help="append the transition log (JSON lines) to this file too")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("safe")
    r = sub.add_parser("run")
    r.add_argument("--tx", action="store_true", help="GPIO22 high (chip TX supply on) while CMD runs")
    r.add_argument("argv", nargs=argparse.REMAINDER)
    return p


def main(argv=None, backend=None, popen=subprocess.Popen):
    args = build_parser().parse_args(argv)
    hw = backend if backend is not None else GpiodBackend(args.chip)
    if args.cmd == "status":
        return cmd_status(hw)
    pa = PaControl(hw, log=args.log)
    if args.cmd == "safe":
        return cmd_safe(pa)
    cmd = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not cmd:
        print("hat_pa.py run: no command", file=sys.stderr)
        return 2
    return cmd_run(pa, args.tx, cmd, popen=popen)


if __name__ == "__main__":
    sys.exit(main())
