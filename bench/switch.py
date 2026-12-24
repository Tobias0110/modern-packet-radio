# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Bench RF switch: Mini-Circuits ZSWA4-63DR+ SP4T driven by relays 1-3 of a USB-RLY08B (ADR 0012).

    python3 -m bench.switch --state              print relay byte and selected port
    python3 -m bench.switch --select term        (only with the Lime TX idle)
    python3 -m bench.switch --select antenna --on-air    (radiating path, see below)

Paths (cabling of 2026-10-21, docs/hardware/bench-switch-setup.md): fsu = RF1 (new cable to the analyzer), loopback = RF2
(50 dB attenuator to the Lime RX since 2026-10-30, before about 48 dB), term = RF4 (50 ohm, also the power-up default), antenna = RF3 (Homemade1
filter and antenna, ADR 0013). Until 2026-10-20 RF1 was the loopback and RF2 the analyzer; bench results before that
date name the old ports. The "all off" states (0x05-0x07) are never written. Paths in UNCABLED are refused: since 2026-10-30
the FSU is connected to the HackRF (task 0038), so RF1 does not end in the analyzer.
Every change: TX muted by the caller's hook, one atomic "set relay states" write, 20 ms settling, read-back
verification. The switch returns to `term` on close, on exceptions and at interpreter exit. Relays 4-8 are not part
of the switch and keep their state.

`rf3_cal` is RF3 while it is cabled to at least 50 dB of attenuation and a receiver (receiver calibration, task 0009
part 4): it needs "rf3_attenuated_receiver_cal_confirmed": true and the antenna flag false.
`antenna` radiates and is therefore doubly guarded: the caller must pass `on_air=True` (CLI: `--on-air`), and the
owner must have set "rf3_antenna_path_confirmed": true after re-cabling RF3 to the filter and antenna, in the local file
bench/switch_config.local.json (not in git, overrides the committed bench/switch_config.json, which stays false; read at every selection). Without both, SwitchError and nothing is written.
"""
import argparse
import atexit
import json
import signal
import threading
import time
from pathlib import Path

PORT = "/dev/serial/by-id/usb-Devantech_Ltd._USB-RLY08._1002053-if00"
PATHS = {"fsu": 0x01, "loopback": 0x02, "term": 0x00, "antenna": 0x03, "rf3_cal": 0x03}
ON_AIR_PATHS = ("antenna",)  # radiating paths: need on_air=True and the confirmed flag in CONFIG_FILE
# RF3 before the re-cabling: Lime -> >= 50 dB attenuation -> receiver (task 0009 part 4); needs CAL_FLAG and not CONFIG_FLAG
CAL_PATHS = ("rf3_cal",)
CONFIG_FILE = Path(__file__).resolve().parent / "switch_config.json"
LOCAL_CONFIG_FILE = CONFIG_FILE.with_name("switch_config.local.json")  # owner's confirmations, untracked (.gitignore); wins over CONFIG_FILE
CONFIG_FLAG = "rf3_antenna_path_confirmed"
CAL_FLAG = "rf3_attenuated_receiver_cal_confirmed"
# paths whose port does not lead to the instrument the path is named after (results would be wrong): refused before mute and write
_COMBINER = ("since 2026-10-31 the Lime TX is on the Wilkinson combiner bench (task 0038 C4, docs/hardware/bench-combiner-setup.md), "
             "not on the switch common port, until the owner re-cables it")
UNCABLED = {"fsu": "RF1 ends in a 50 ohm load, not in the FSU (2026-10-30); " + _COMBINER,
            "loopback": _COMBINER, "antenna": _COMBINER}
FORBIDDEN_BYTES = (0x05, 0x06, 0x07)  # COM open / unsupported: never written
NAMES = {0x01: "fsu (RF1)", 0x02: "loopback (RF2)", 0x00: "term (RF4)", 0x04: "term (RF4, alt)",
         0x03: "antenna (RF3)", 0x05: "all off: COM OPEN", 0x06: "all off: COM OPEN", 0x07: "unsupported"}
SWITCH_MASK = 0x07  # relays 1-3 = V1-V3
CMD_VERSION, CMD_GET, CMD_SET = 0x5A, 0x5B, 0x5C
SETTLE_S = 0.02  # relay settling (the RF switch itself needs 320 ns)
# Insertion loss COM -> port in dB versus frequency, measured in task 0006 (docs/test-plan.md); empty = not measured yet
# loopback (RF2): switch port alone, CW through the switch versus the direct cable of the 2026-10-13 reference run, when RF2
# was the analyzer port (bench/results/switch_insertion_loss_20261014.json).
# fsu (RF1 + the new FSU cable of 2026-10-21): table Lime power minus the FSU channel power at gains 20-50, 0.6-1.3 dB, mean
# 0.94 dB (bench/results/fsu_path_rf1_20261021T194934Z); includes the Lime level reproducibility, not measured at 435/725 MHz.
INSERTION_LOSS_DB = {"fsu": {144.925e6: 0.94}, "loopback": {144.925e6: 1.32, 434.8e6: 1.51, 724.7e6: 2.59}, "antenna": {}}
# nominal attenuation between RF2 and the Lime RX: since 2026-10-30 50 dB in total (owner: attenuator and receiver cable; the
# 1.32 dB of the switch port are in INSERTION_LOSS_DB as before). 2026-10-21 to 2026-10-29: the chain of the receiver calibration (task 0016, 48.5 dB measured with Homemade1
# and the old FSU cable), owner's figure 48 dB.
LOOPBACK_ATTENUATOR_DB = 50.0


def loss_db(path, freq):
    """Insertion loss of `path` at `freq`, interpolated over the measured points; None if not measured."""
    pts = sorted(INSERTION_LOSS_DB.get(path, {}).items())
    if not pts:
        return None
    import numpy as np
    f, l = zip(*pts)
    return float(np.interp(freq, f, l))


class SwitchError(RuntimeError):
    pass


def _sigterm(signum, frame):
    raise SystemExit(128 + signum)  # runs the context managers and atexit, so the switch returns to term


class Switch:
    def __init__(self, port=PORT, serial_port=None, config_file=CONFIG_FILE):
        """serial_port: an open pyserial-like object (tests); otherwise the board at `port` is opened.
        config_file: JSON with the owner's setup confirmation (see CONFIG_FLAG), read at every on-air selection."""
        self.config_file = Path(config_file)
        if serial_port is None:
            import serial
            serial_port = serial.Serial(port, 9600, timeout=1)
        self.ser = serial_port
        self.closed = False
        atexit.register(self.close)
        if threading.current_thread() is threading.main_thread() and signal.getsignal(signal.SIGTERM) == signal.SIG_DFL:
            signal.signal(signal.SIGTERM, _sigterm)

    def _query(self, cmd, n):
        self.ser.reset_input_buffer()
        self.ser.write(bytes([cmd]))
        r = self.ser.read(n)
        if len(r) != n:
            raise SwitchError(f"relay board: no answer to 0x{cmd:02X}")
        return r

    def version(self):
        module, ver = self._query(CMD_VERSION, 2)
        return {"module_id": module, "software": ver}

    def relay_byte(self):
        return self._query(CMD_GET, 1)[0]

    def state(self):
        b = self.relay_byte() & SWITCH_MASK
        if b == 0x03:
            antenna = self.antenna_confirmed()
            return {"byte": b, "port": "antenna (RF3)" if antenna else "RF3 (receiver calibration)", "path": "antenna" if antenna else
                    "rf3_cal" if self._flag(CAL_FLAG) else None}
        return {"byte": b, "port": NAMES[b], "path": next((k for k, v in PATHS.items() if v == b), None)}

    def _config(self):
        """Committed config, overridden key by key by the local file (only for the default config file; tests pass their own)."""
        cfg = {}
        files = [self.config_file] + ([LOCAL_CONFIG_FILE] if self.config_file == CONFIG_FILE else [])
        for f in files:
            try:
                d = json.loads(f.read_text())
                if isinstance(d, dict):
                    cfg.update(d)
            except (OSError, ValueError):
                pass
        return cfg

    def _flag(self, name):
        return self._config().get(name) is True

    def antenna_confirmed(self):
        """True only if the (local) config has CONFIG_FLAG set to the JSON value true."""
        return self._flag(CONFIG_FLAG)

    def select(self, path, mute, on_air=False):
        """Route the Lime TX to `path`. `mute` is called first and must leave the TX silent (lowest gain and TX port
        NONE, or no configured TX at all); pass it explicitly so every caller states how the TX is muted.
        Radiating paths (ON_AIR_PATHS) are refused, before `mute` and before any write, unless `on_air` is True and
        the owner's setup flag is set in the config file."""
        if path not in PATHS:
            raise SwitchError(f"unknown path {path!r}; allowed: {list(PATHS)}")
        if path in UNCABLED:
            raise SwitchError(f"path {path!r} is not cabled: {UNCABLED[path]}")
        if path in ON_AIR_PATHS:
            if not on_air:
                raise SwitchError(f"path {path!r} radiates: needs an explicit on-air permission (on_air=True / --on-air)")
            if not self.antenna_confirmed():
                raise SwitchError(f"path {path!r}: {CONFIG_FLAG} is not true in {self.config_file} "
                                  "(the owner sets it after re-cabling RF3 to filter and antenna)")
        if path in CAL_PATHS and (not self._flag(CAL_FLAG) or self.antenna_confirmed()):
            raise SwitchError(f"path {path!r}: needs {CAL_FLAG} true and {CONFIG_FLAG} not true in {self.config_file} "
                              "(RF3 cabled to >= 50 dB attenuation and a receiver, not to the antenna)")
        mute()
        b = (self.relay_byte() & ~SWITCH_MASK & 0xFF) | PATHS[path]
        if b & SWITCH_MASK in FORBIDDEN_BYTES:
            raise SwitchError(f"refusing to write relay byte 0x{b:02X}")
        self.ser.write(bytes([CMD_SET, b]))  # one atomic write: never pass through other ports
        time.sleep(SETTLE_S)
        got = self.relay_byte()
        if got != b:
            raise SwitchError(f"relay read-back 0x{got:02X}, expected 0x{b:02X}")
        return self.state()

    def close(self, mute=lambda: None):
        """Back to the terminated port; returns the state read back. Called again by atexit; then nothing happens."""
        if self.closed:
            return None
        try:
            return self.select("term", mute)
        finally:
            self.closed = True
            self.ser.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--state", action="store_true")
    p.add_argument("--select", choices=list(PATHS), help="only while no program drives the Lime TX")
    p.add_argument("--on-air", action="store_true", help="permit the radiating path `antenna` (also needs the config flag)")
    p.add_argument("--port", default=PORT)
    a = p.parse_args(argv)
    sw = Switch(a.port)
    sw.closed = True  # the CLI never switches implicitly: --state only reads, --select keeps the requested path
    try:
        print("board", sw.version())
        if a.select:
            print("selected", sw.select(a.select, mute=lambda: None, on_air=a.on_air))
        print(f"relays 0x{sw.relay_byte():02X}", sw.state())
    finally:
        sw.ser.close()

if __name__ == "__main__":
    main()
