# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Sounder transmit tool.

    python -m sounder.tx [--dry-run] [options]             write <out>.cf32 + <out>.sigmf-meta (default)
    python -m sounder.tx --transmit --path direct --callsign OE3TEC [--power-dbm -10] ...
                                                           on air, direct (Lime TX -> Homemade1 -> antenna), see below
    python -m sounder.tx --transmit --path amplifier ...   on air through the ENI 406L + 2 m low-pass (ADR 0028; --power-dbm is the
                                                           true mean power at the amplifier output, capped by bench/amplifier_path.json:
                                                           +22.8 dBm, +24.8 dBm QPSK only; true scale since 2026-11-07)
    python -m sounder.tx --transmit --path antenna ...     on air through the bench switch (RF3), only with a switch in the setup
    python -m sounder.tx --transmit --conducted ...        bench test into the analyzer (cable + attenuator)

On air (ADR 0013): only with --path direct (Lime TX -> Homemade1 -> antenna; no switch, no relay board: bench.switch is never
imported; needs the owner's "direct_antenna_path_confirmed": true in bench/switch_config.local.json, read at every start and
checked before the Lime is opened) or, when a switch is in the setup again, --path antenna (switch RF3; needs
"rf3_antenna_path_confirmed"; refused while bench.switch.UNCABLED says there is no switch). Power is given at the antenna port (--power-dbm, default -10, above 0 only with
--allow-high-power) and mapped to TX gain and digital level by the operating-point table; --gain and --rms-dbfs are
refused. Sequence: typed confirmation, listen-before-talk only with --lbt (off by default: the owner makes sure the
frequency is free, and no receiver is needed at the transmitter PC; with --lbt: --lbt-seconds 30-60, sensitivity check of
the listening device, refused if the planned channel is occupied: power or peak occupancy above 1 % of the seconds, or
any second more than 10 dB above the channel floor), Lime opened and muted, (switch to antenna,) configure, transmit (at most --max-duration, default 600 s; up to 7200 s only with
--long-run, unattended), mute, Lime closed, (switch back to term) (also on errors, Ctrl-C and SIGTERM). One JSON line per
on-air run (also refused ones) is appended to --log, plus a heartbeat line every 60 s (time, bursts sent, mode, power).

Modes: sounder (frames back to back), packets (ramped bursts + gap), cw (carrier at --cw-offset,
transmit only with --conducted). Gain defaults to the lowest the driver reports. See sounder/README.md.

Frame v1 (--frame v1, packets mode only; docs/frame-v1.md): coded mixed-rate bursts at 226.4 kS/s with the callsign in
every header: --payload-mode "QPSK 1/2" --payload-rate 28300|14150|7080 --payload-bytes N (test payload of the sequence
number, --start-counter first) or --ack (header-only burst). Ladder scan: --payload-mode ladder sends --bursts-per-mode
(default 10) bursts of every mode from QPSK 1/2 to 64-QAM 5/6, at each of --ladder-rates (default: --payload-rate, which
is 28300 for the ladder) in turn, repeating; payload default 250 bytes, the counter keeps counting. The v0 options --modulation, --symbol-rate, --sps,
--pilot-spacing, --payload-symbols and --crc32 do not apply.

Field-day options (task 0033 item 3; without them nothing changes):
--alternate-rrc-window BETA (ladder only): every second ladder cycle (cycles 1, 3, ...) uses the Kaiser-windowed RRC of ADR 0024
  (Shaping kaiser_beta=BETA), the others the plain RRC. One log line per cycle: cycle, shaping (plain / kaiserBETA), counter range.
TX pulse (task 0047, ADR 0024 addendum): v1 bursts use the Kaiser-windowed RRC (beta 6) by default; --plain-rrc sends the plain
RRC (the default before 2026-11-01), --rrc-window BETA another beta. The run log records the shaping ("shaping": plain / kaiser6).
--power-schedule "-10:600,-15:600,-20:600" (dBm:seconds, repeated until --duration): steps the power down from --power-dbm by
  lowering the digital level (TX gain fixed at the --power-dbm operating point; exact at the burst boundaries); a step above
  --power-dbm is refused, a step below the operating point's level floor too. One log line per step (UTC), the heartbeat shows the
  current power. Off air (dry run, --conducted) the steps are relative to the digital level.

CW identification beacon (task 0058, docs/beacon.md; off by default, without --beacon nothing changes): --beacon keys the callsign
(--beacon-text, default the base callsign) in Morse at --beacon-cpm (100: dit 60 ms, OE3TEC 3.3 s) as a keyed carrier at the channel
centre + --beacon-offset-hz, at the mean power of the data bursts, between two bursts every --beacon-interval-s (30-3600, default 600),
plus one at the start and one at the end (--no-beacon-start, --no-beacon-end). --duration includes the beacon time; the burst counter
does not advance. Events beacon_start / beacon_end, heartbeat field beacon_next_in_s. Not with --mode cw; allowed with --conducted.
"""
import argparse
import contextlib
import dataclasses
import itertools
import json
import signal
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from bench import operating_point as OP
from modem import fec

from . import common as C
from .measure import dbfs, occupied_bw
from . import frame_v1 as V1
from . import hackrf as HR
from . import lbt as LBT
from . import morse
from .pulse import cw_blocks, packet_blocks, sounder_blocks
from .sigmf import utc_now, write_meta

REPO = Path(__file__).resolve().parent.parent
DIRECT_FLAG = "direct_antenna_path_confirmed"
DIRECT_NAME = "direct (Lime TX -> Homemade1 -> antenna)"
AMPLIFIER_FLAG = "amplifier_path_confirmed"
AMPLIFIER_NAME = "amplifier (Lime TX -> Homemade1 -> ENI 406L -> 2 m low-pass -> antenna)"
AMPLIFIER_TABLE = None  # tests: an in-memory amplifier block instead of bench/amplifier_path.json
# the owner's confirmation files, read at every start; the local file (untracked) wins key by key. Read here, not through
# bench.switch: the direct path must never import the relay-board module.
CONFIG_FILES = (REPO / "bench" / "switch_config.json", REPO / "bench" / "switch_config.local.json")
DIRECT_TABLE = None      # tests: an in-memory table for --path direct; None = bench/operating_point_direct.json if it exists
DIRECT_TABLE_FILE = None  # tests: another file instead of bench/operating_point_direct.json
ONAIR_LOG = REPO / "logs" / "onair.jsonl"
OPERATING_TABLE = None  # tests: an in-memory table; None = bench/operating_point.json
HACKRF_TABLE = None     # tests: an in-memory table; None = bench/hackrf_operating_point.json
LBT_SECONDS_RANGE = (30.0, 60.0)
MAX_DURATION_S = 600.0
MAX_LONG_RUN_S = 7200.0
HEARTBEAT_S = 60.0


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="python -m sounder.tx", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_argument_group("waveform")
    g.add_argument("--mode", choices=["sounder", "packets", "cw"], default="sounder")
    g.add_argument("--modulation", choices=list(C.MODULATIONS), default="qpsk")
    g.add_argument("--pilot-spacing", type=int, choices=C.PILOT_SPACINGS, default=C.PILOT_SPACING)
    g.add_argument("--payload-symbols", type=int, default=C.PAYLOAD_SYMBOLS)
    g.add_argument("--symbol-rate", type=float, choices=C.SYMBOL_RATES, default=C.SYMBOL_RATE)
    g.add_argument("--crc32", action=argparse.BooleanOptionalAction, default=None,
                   help="CRC-32 over the payload (default: on in packets mode, off otherwise)")
    g.add_argument("--callsign", help=f"header callsign (default {C.CALLSIGN}); required for on-air --transmit")
    g.add_argument("--sps", type=int, default=C.SPS, help="samples per symbol at the device")
    g.add_argument("--rms-dbfs", type=float, help=f"digital RMS level (burst level in packets mode; default {C.RMS_DBFS}); "
                                                   "refused on air: the operating-point table sets it")
    g.add_argument("--gap-ms", type=float, default=20.0, help="packets mode: gap between bursts")
    g.add_argument("--ramp-symbols", type=int, default=4, help="packets mode: raised-cosine ramp length")
    g.add_argument("--ramp-shape", choices=V1.RAMP_SHAPES, default="rc", help="v1: burst ramp shape (rc = today; task 0031)")
    g.add_argument("--ramp-mode", choices=("extend", "taper"), default="extend",
                   help="v1: a ramp longer than the RRC tail either adds lead-in / lead-out symbols (extend, costs airtime) or tapers real symbols (taper)")
    g.add_argument("--rrc-span", type=int, default=V1.RRC_SPAN, help="v1: RRC length in symbols (16 today)")
    g.add_argument("--rrc-window", type=float, metavar="BETA",
                   help=f"v1: Kaiser window (beta, e.g. 4-8) on the RRC taps (default {V1.KAISER_BETA:g}, ADR 0024)")
    g.add_argument("--plain-rrc", action="store_true", help="v1: plain RRC taps without the Kaiser window (the default before task 0047)")
    g.add_argument("--preamble-ramp", type=int, default=0, help="v1: raised-cosine amplitude ramp over the first n preamble symbols")
    g.add_argument("--cw-offset", type=float, default=10e3, help="cw mode: carrier offset from centre, Hz")
    g.add_argument("--start-counter", type=int, default=0)
    g.add_argument("--frame", choices=["v0", "v1"], default="v0", help="frame version (v1: ADR 0014/0015, packets mode)")
    g.add_argument("--payload-mode", default="QPSK 1/2", help="v1: payload mode of the ladder, e.g. 'QPSK 1/2', '16-QAM 3/4', "
                                                               "or 'ladder' (scan all modes)")
    g.add_argument("--payload-rate", type=float, choices=[28300, 14150, 7080],
                   help="v1: payload symbol rate (default 14150; 28300 for the ladder)")
    g.add_argument("--payload-bytes", type=int, help="v1: user payload bytes, CRC-32 is added (default 20; 250 for the ladder)")
    g.add_argument("--bursts-per-mode", type=int, default=10, help="v1 ladder: bursts per mode and rate")
    g.add_argument("--ladder-rates", help="v1 ladder: comma-separated payload rates scanned in turn, e.g. 28300,14150,7080 "
                                          "(default: --payload-rate)")
    g.add_argument("--ack", action="store_true", help="v1: header-only ACK bursts")
    g.add_argument("--dest", help="v1: destination callsign (default broadcast)")

    g = p.add_argument_group("run")
    m = g.add_mutually_exclusive_group()
    m.add_argument("--dry-run", action="store_true", default=True, help="write I/Q file only (default)")
    m.add_argument("--transmit", action="store_true", help="radiate / drive the LimeSDR")
    g.add_argument("--conducted", action="store_true", help="cable + attenuator into the analyzer, no antenna")
    g.add_argument("--frames", type=int, default=50, help="dry run: number of frames / bursts")
    g.add_argument("--duration", type=float, help="seconds (transmit default 10; cw dry run default 1)")
    g.add_argument("--out", type=Path, help="output base path (default recordings/sounder_<mode>_<UTC>)")
    g.add_argument("--yes", action="store_true", help="skip the on-air confirmation prompt")

    g = p.add_argument_group("radio")
    g.add_argument("--device", choices=["lime", "hackrf"], default="lime",
                   help="TX device (default lime). hackrf: SoapySDR driver 'hackrf', interpolation x13 from 226.4 kS/s inside; "
                        "--gain is the TX VGA (0-47 dB, default 0), --hackrf-amp the 14 dB amplifier (off); on air the VGA, "
                        "amplifier and digital level come from bench/hackrf_operating_point.json via --power-dbm")
    g.add_argument("--hackrf-amp", action="store_true", help="hackrf, conducted runs: switch the 14 dB TX amplifier on (refused on air)")
    g.add_argument("--freq", type=float, default=C.CENTER_FREQ, help="centre frequency, Hz")
    g.add_argument("--gain", type=float, help="overall TX gain, dB (default: lowest); refused on air")
    g.add_argument("--antenna", help="TX port, e.g. BAND1 / BAND2 (default: driver choice)")
    g.add_argument("--bandwidth", type=float, help="analog TX filter bandwidth, Hz (default: driver)")
    g.add_argument("--clock-source", choices=["internal", "external"], help="reference clock")
    g.add_argument("--calibration", choices=["stored", "driver", "explicit", "off"], default="stored",
                   help="TX DC/LO correction: stored (bench-nulled DC offset, default), driver (automatic at stream "
                        "start, fails below gain 32), explicit (CALIBRATE_TX at gain 40, emits ~0.4 s carrier), off")
    g.add_argument("--serial", help="device serial (default: first device found)")
    g.add_argument("--path", choices=["fsu", "loopback", "antenna", "rf3_cal", "direct", "amplifier"],
                   help="fsu / loopback / rf3_cal: bench switch paths for conducted runs (back to term at the end); "
                        "direct: on air, Lime TX -> Homemade1 -> antenna, no switch (needs --transmit and the owner's "
                        f"{DIRECT_FLAG} flag); amplifier: on air through the ENI 406L and its low-pass (needs {AMPLIFIER_FLAG}, "
                        "true mean power at the amplifier output, capped by bench/amplifier_path.json: +22.8 dBm, +24.8 dBm QPSK only); antenna: on air through switch RF3, "
                        "only with a switch in the setup")

    g = p.add_argument_group("on air (--transmit --path direct)")
    g.add_argument("--power-dbm", type=float, default=OP.DEFAULT_ANTENNA_DBM,
                   help="output power at the antenna port, dBm (default %(default)g)")
    g.add_argument("--allow-high-power", action="store_true", help=f"permit more than {OP.MAX_ANTENNA_DBM:g} dBm")
    g.add_argument("--max-duration", type=float, default=MAX_DURATION_S,
                   help=f"hard limit of the transmit time per run, s (above {MAX_DURATION_S:g} only with --long-run)")
    g.add_argument("--long-run", action="store_true",
                   help=f"unattended run: --max-duration and --duration up to {MAX_LONG_RUN_S:g} s")
    g.add_argument("--lbt", action="store_true", help="listen before talk (off by default; needs a receiver or --lbt-device manual)")
    g.add_argument("--lbt-seconds", type=float, default=45.0, help="listen-before-talk time, 30-60 s")
    g.add_argument("--lbt-device", choices=["rtlsdr", "hackrf", "manual"], default="rtlsdr",
                   help="listening device; manual = the operator listens (needs --lbt-manual-confirmed)")
    g.add_argument("--lbt-gain", type=float, default=49.6, help="receiver gain for listen-before-talk, dB (49.6: the RTL-SDR setting that meets the sensitivity limit, task 0016)")
    g.add_argument("--lbt-max-threshold-dbm", type=float, default=LBT.DEFAULT_MAX_THRESHOLD_DBM,
                   help="refuse when the detection threshold of the listening device (calibrated noise floor of the gain "
                        "setting + %g dB) in 34 kHz is above this (default %%(default)g dBm)" % LBT.DETECTION_MARGIN_DB)
    g.add_argument("--lbt-allow-uncalibrated", action="store_true",
                   help="owner override: listen even if the device/setting has no calibration (threshold unknown; logged)")
    g.add_argument("--lbt-calibration", type=Path, help="calibration file of the listening device (default: its "
                                                         "analysis/rx_calibration*.json)")
    g.add_argument("--lbt-manual-confirmed", metavar="TEXT",
                   help="--lbt-device manual: what the operator heard on the channel (logged with the UTC time); the "
                        "wait starts inside the running tool and the sensitivity check is skipped")
    g.add_argument("--lbt-manual-wait", type=float, default=LBT.MANUAL_MIN_WAIT_S,
                   help="manual: seconds between the confirmation and the start (at least %(default)g)")
    g.add_argument("--log", type=Path, default=ONAIR_LOG, help="run log, one JSON line per on-air run (default %(default)s)")
    g.add_argument("--power-schedule", metavar="DBM:S,...", help="power steps, repeated (see above); never above --power-dbm")
    g.add_argument("--alternate-rrc-window", type=float, metavar="BETA",
                   help="v1 ladder: Kaiser-windowed RRC (ADR 0024) in every second ladder cycle")
    g = p.add_argument_group("CW beacon (task 0058, docs/beacon.md; off by default)")
    g.add_argument("--beacon", action="store_true", help="key the callsign in Morse between two bursts, at the start and at the end of the run")
    g.add_argument("--beacon-interval-s", type=float, help=f"seconds between beacons, {morse.INTERVAL_RANGE[0]:g}-{morse.INTERVAL_RANGE[1]:g} (default {morse.DEFAULT_INTERVAL_S:g})")
    g.add_argument("--beacon-text", help="A-Z 0-9 / (default: the base callsign without SSID)")
    g.add_argument("--beacon-cpm", type=float, help=f"characters per minute, {morse.CPM_RANGE[0]:g}-{morse.CPM_RANGE[1]:g} (default {morse.DEFAULT_CPM:g}: dit 60 ms)")
    g.add_argument("--beacon-offset-hz", type=float, help=f"carrier offset from the channel centre, +-{morse.OFFSET_MAX_HZ:g} Hz (default 0)")
    g.add_argument("--no-beacon-start", action="store_true", help="no beacon before the first burst")
    g.add_argument("--no-beacon-end", action="store_true", help="no beacon after the last burst")
    a = p.parse_args(argv)
    a.rms_dbfs_given, a.gain_given = a.rms_dbfs is not None, a.gain is not None
    if a.rms_dbfs is None:
        a.rms_dbfs = C.RMS_DBFS
    if a.device != "hackrf" and a.hackrf_amp:
        p.error("--hackrf-amp needs --device hackrf")
    if a.device == "hackrf" and (a.antenna or a.bandwidth or a.clock_source):
        p.error("--antenna, --bandwidth and --clock-source do not apply to --device hackrf")
    if a.device == "hackrf" and a.gain is not None and not 0 <= a.gain <= 47:
        p.error("--gain with --device hackrf is the TX VGA: 0-47 dB")
    if a.crc32 is None:
        a.crc32 = a.mode == "packets"
    a.ladder = a.frame == "v1" and a.payload_mode.strip().lower() == "ladder"
    if a.payload_rate is None:
        a.payload_rate = 28300 if a.ladder else 14150
    if a.payload_bytes is None:
        a.payload_bytes = 250 if a.ladder else 20
    if a.ladder:
        if a.ack:
            p.error("--payload-mode ladder sends payload bursts: not with --ack")
        try:
            a.ladder_rates = [float(r) for r in (a.ladder_rates or str(a.payload_rate)).split(",")]
        except ValueError:
            p.error("--ladder-rates: comma-separated numbers")
        if any(r not in (28300, 14150, 7080) for r in a.ladder_rates):
            p.error("--ladder-rates: each one of 28300, 14150, 7080")
        if a.bursts_per_mode < 1:
            p.error("--bursts-per-mode must be at least 1")
        a.payload_mode = fec.MODES[-1]["name"]  # highest constellation: operating point and PAPR check
    elif a.ladder_rates:
        p.error("--ladder-rates only with --payload-mode ladder")
    if a.plain_rrc and a.rrc_window is not None:
        p.error("--plain-rrc and --rrc-window exclude each other")
    if a.alternate_rrc_window is not None:
        if not a.ladder:
            p.error("--alternate-rrc-window only with --payload-mode ladder")
        if a.rrc_window is not None or a.plain_rrc:
            p.error("--alternate-rrc-window excludes --rrc-window and --plain-rrc (it alternates plain and Kaiser)")
        if a.alternate_rrc_window <= 0:
            p.error("--alternate-rrc-window: a positive Kaiser beta, e.g. 6")
    try:
        a.power_schedule = parse_power_schedule(a.power_schedule)
    except ValueError as e:
        p.error(f"--power-schedule: {e}")
    if a.power_schedule and max(d for d, _ in a.power_schedule) > a.power_dbm:
        p.error(f"--power-schedule: a step above --power-dbm {a.power_dbm:g} dBm")
    if a.frame == "v1":
        if a.mode != "packets":
            p.error("--frame v1 needs --mode packets")
        if a.sps != C.SPS:
            p.error("--frame v1 runs at 226.4 kS/s: --sps must stay 8")
        try:
            a.modulation = V1.V1Config(None if a.ack else a.payload_mode).modulation
        except KeyError:
            p.error(f"unknown --payload-mode {a.payload_mode!r}")
    check_beacon_args(p, a)
    return a


def check_beacon_args(p, a):
    """Resolve and validate the beacon options (a.beacon False: any beacon option is an error, nothing else changes)."""
    given = [n for n in ("beacon_interval_s", "beacon_text", "beacon_cpm", "beacon_offset_hz") if getattr(a, n) is not None]
    if not a.beacon:
        if given or a.no_beacon_start or a.no_beacon_end:
            p.error("the --beacon-* and --no-beacon-* options need --beacon")
        return
    if a.mode == "cw":
        p.error("--beacon does not apply to --mode cw")
    a.beacon_interval_s = morse.DEFAULT_INTERVAL_S if a.beacon_interval_s is None else a.beacon_interval_s
    a.beacon_cpm = morse.DEFAULT_CPM if a.beacon_cpm is None else a.beacon_cpm
    a.beacon_offset_hz = 0.0 if a.beacon_offset_hz is None else a.beacon_offset_hz
    a.beacon_text = (a.callsign or C.CALLSIGN).split("-")[0] if a.beacon_text is None else a.beacon_text
    try:
        morse.check_params(a.beacon_interval_s, a.beacon_cpm, a.beacon_offset_hz)
        a.beacon_text = morse.check_text(a.beacon_text)
        a.beacon_s = morse.duration_s(a.beacon_text, a.beacon_cpm)
    except ValueError as e:
        p.error(str(e))


def beacon_params(a):
    """Beacon block of the run record / metadata."""
    return {"text": a.beacon_text, "cpm": a.beacon_cpm, "offset_hz": a.beacon_offset_hz, "interval_s": a.beacon_interval_s,
            "duration_s": round(a.beacon_s, 3), "start": not a.no_beacon_start, "end": not a.no_beacon_end,
            "level": "RMS of the data bursts"}


def beacon_line(a):
    return (f"beacon: {a.beacon_text} at {a.beacon_cpm:g} cpm, offset {a.beacon_offset_hz:g} Hz: {a.beacon_s:.2f} s, every "
            f"{a.beacon_interval_s:g} s, at the start: {'no' if a.no_beacon_start else 'yes'}, at the end: {'no' if a.no_beacon_end else 'yes'}, "
            "level = RMS of the data bursts")


def parse_power_schedule(text):
    """'-10:600,-15:600' -> [(-10.0, 600.0), (-15.0, 600.0)]; None for no schedule."""
    if not text:
        return None
    steps = []
    for item in text.split(","):
        dbm, sep, sec = item.partition(":")
        try:
            step = (float(dbm), float(sec))
        except ValueError:
            raise ValueError(f"{item!r} is not dBm:seconds") from None
        if not sep or step[1] <= 0:
            raise ValueError(f"{item!r}: seconds must be positive")
        steps.append(step)
    return steps


def power_at(schedule, t):
    """Power step (dBm) of the schedule at t seconds into the run (the schedule repeats)."""
    t %= sum(s for _, s in schedule)
    for dbm, s in schedule:
        if t < s:
            return dbm
        t -= s
    return schedule[-1][0]


def owner_flag(name):
    """True only if the owner's config files (committed, then the local one) have `name` set to the JSON value true."""
    cfg = {}
    for f in CONFIG_FILES:
        try:
            d = json.loads(Path(f).read_text())
            if isinstance(d, dict):
                cfg.update(d)
        except (OSError, ValueError):
            pass
    return cfg.get(name) is True


def check_safety(a, cfg):
    """Rules from CLAUDE.md / ADR 0008. Raises SystemExit with the reason."""
    if not a.transmit:
        return
    if a.mode == "cw" and not a.conducted:
        sys.exit("cw mode is only allowed with --conducted")
    if a.path in ("antenna", "direct", "amplifier") and a.conducted:
        sys.exit(f"--path {a.path} is for on-air runs, not with --conducted (bench runs: --path fsu, loopback or rf3_cal)")
    if a.conducted and a.path not in (None, "fsu", "loopback", "rf3_cal"):
        sys.exit("--conducted runs only use --path fsu, loopback or rf3_cal")
    if not a.conducted:
        if not a.callsign:
            sys.exit("--transmit on air requires --callsign (callsign in every frame, ADR 0008)")
        half = (1 + C.RRC_ALPHA) * cfg.symbol_rate / 2
        lo, hi = C.DATA_SEGMENT_2M
        if not (lo <= a.freq - half and a.freq + half <= hi):
            sys.exit(f"on-air frequency {a.freq / 1e6:.4f} MHz +- {half / 1e3:.1f} kHz is outside the 2 m data segment")
        if a.path == "antenna":
            from bench import switch as _sw  # only the switch path imports the relay-board module (no port is opened here)
            if "antenna" in _sw.UNCABLED:
                sys.exit(f"--path antenna is refused: {_sw.UNCABLED['antenna']}. There is no switch in the setup: "
                         f"use --path direct ({DIRECT_NAME})")
        elif a.path not in ("direct", "amplifier"):
            sys.exit(f"on-air --transmit needs --path direct ({DIRECT_NAME}); --path antenna only with a switch in the setup; "
                     "bench runs use --conducted")
        if a.path in ("direct", "amplifier") and owner_flag(DIRECT_FLAG) and owner_flag(AMPLIFIER_FLAG):
            sys.exit(f"{DIRECT_FLAG} and {AMPLIFIER_FLAG} are both true in bench/switch_config.local.json: only one cabling can be "
                     "true (with the amplifier cabled, the direct operating points would overdrive it); nothing was opened")
        if a.path == "amplifier":
            if not owner_flag(AMPLIFIER_FLAG):
                sys.exit(f"--path amplifier: {AMPLIFIER_FLAG} is not true in bench/switch_config.local.json (the owner sets it after "
                         "cabling Lime TX -> Homemade1 -> ENI 406L -> 2 m low-pass -> antenna, and sets "
                         f"{DIRECT_FLAG} to false); nothing was opened")
            if a.device != "lime":
                sys.exit("--path amplifier is measured with the Lime only (task 0055)")
        if a.path == "direct" and not owner_flag(DIRECT_FLAG):
            sys.exit(f"--path direct: {DIRECT_FLAG} is not true in bench/switch_config.local.json (the owner sets it after "
                     "cabling Lime TX -> Homemade1 -> antenna); nothing was opened")
        if a.gain_given or a.rms_dbfs_given or a.hackrf_amp:
            sys.exit("on air the TX gain and digital level come from the operating-point table: use --power-dbm, "
                     "not --gain / --rms-dbfs / --hackrf-amp")
        limit = MAX_LONG_RUN_S if a.long_run else MAX_DURATION_S
        if a.max_duration > limit:
            sys.exit(f"--max-duration {a.max_duration:g} s: at most {MAX_DURATION_S:g} s, or {MAX_LONG_RUN_S:g} s with --long-run")
        if a.lbt and not LBT_SECONDS_RANGE[0] <= a.lbt_seconds <= LBT_SECONDS_RANGE[1]:
            sys.exit(f"--lbt-seconds must be {LBT_SECONDS_RANGE[0]:g}-{LBT_SECONDS_RANGE[1]:g}")
        if a.lbt and a.lbt_device == "manual":
            if a.lbt_manual_wait < LBT.MANUAL_MIN_WAIT_S:
                sys.exit(f"--lbt-manual-wait must be at least {LBT.MANUAL_MIN_WAIT_S:g} s")
            if not (a.lbt_manual_confirmed or "").strip() and a.yes:
                sys.exit("--lbt-device manual needs --lbt-manual-confirmed TEXT (or run without --yes to be asked)")
        elif a.lbt_manual_confirmed is not None:
            sys.exit("--lbt-manual-confirmed only goes with --lbt --lbt-device manual")
        if (a.duration or 10.0) > a.max_duration:
            sys.exit(f"--duration {a.duration or 10.0:g} s is above --max-duration {a.max_duration:g} s")
        if a.max_duration <= 0:
            sys.exit("--max-duration must be positive")
        try:
            if a.device == "hackrf":
                a.settings = HR.settings_for(a.power_dbm, HACKRF_TABLE, freq=a.freq, allow_high_power=a.allow_high_power)
                a.gain, a.hackrf_amp = a.settings["vga"], a.settings["amp"]
            else:
                if a.path == "amplifier":
                    table, source = OP.table_for_path("amplifier", None, DIRECT_TABLE, DIRECT_TABLE_FILE, AMPLIFIER_TABLE)
                else:
                    table, source = OP.table_for_path(a.path, OPERATING_TABLE, DIRECT_TABLE, DIRECT_TABLE_FILE)
                a.settings = OP.settings_for(a.power_dbm, table, modulation=a.modulation, freq=a.freq,
                                             allow_high_power=a.allow_high_power, path=a.path,
                                             qpsk_only=qpsk_only(a)) | {"table_source": source}
                a.gain = a.settings["gain"]
            a.rms_dbfs = a.settings["rms_dbfs"]
        except (OP.PowerLimitError, HR.PowerLimitError, ValueError, OSError) as e:
            sys.exit(f"operating point: {e}")


def check_schedule(a):
    """The lowest --power-schedule step must stay above the digital level floor of the operating-point table."""
    if a.power_schedule:
        low = a.rms_dbfs + min(d for d, _ in a.power_schedule) - a.power_dbm
        if low < OP.MIN_RMS_DBFS:
            sys.exit(f"--power-schedule: the lowest step needs {low:.1f} dBFS, below {OP.MIN_RMS_DBFS:g} dBFS")


def frame_config(a):
    if a.frame == "v1":
        rate = V1.BASE_RATE if a.ack else V1.PAYLOAD_RATES[V1.rate_index(a.payload_rate)]
        return V1.V1Config(None if a.ack else a.payload_mode, rate, a.payload_bytes, a.callsign or C.CALLSIGN)
    return C.FrameConfig(modulation=a.modulation, pilot_spacing=a.pilot_spacing,
                         payload_symbols=a.payload_symbols, symbol_rate=a.symbol_rate,
                         crc32=a.crc32, callsign=a.callsign or C.CALLSIGN)


def sample_rate(a, cfg):
    return V1.FS if a.frame == "v1" else cfg.symbol_rate * a.sps


def shaping_of(a):
    """V1.Shaping of the command line (None when everything is at the default, Kaiser beta 6). The even ladder cycles of
    --alternate-rrc-window and --plain-rrc use the plain RRC."""
    plain = a.plain_rrc or a.alternate_rrc_window is not None
    beta = None if plain else V1.KAISER_BETA if a.rrc_window is None else a.rrc_window
    sh = V1.Shaping(None, a.ramp_shape, a.ramp_mode, a.rrc_span, beta, a.preamble_ramp)
    return None if sh == V1.Shaping() else sh


def alt_shaping_of(a):
    """Shaping of the odd ladder cycles with --alternate-rrc-window (None without it)."""
    if a.alternate_rrc_window is None:
        return None
    return dataclasses.replace(shaping_of(a) or V1.Shaping(), kaiser_beta=a.alternate_rrc_window)


def shaping_label(sh):
    """plain / kaiser6 / custom (before task 0047 the plain cycles were logged as "default")."""
    return (sh or V1.Shaping()).label


def make_blocks(a, cfg, fs, state=None, beacon=True, source=None):
    """Block generator of the command line, with --power-schedule and the cycle tracking of --alternate-rrc-window applied.
    state (dict): current power_dbm / cycle / shaping, and "events" (one dict per power step, ladder cycle and beacon) that the
    caller logs when the block has been sent; with --beacon also limit_samples / max_bursts (end of the run) and the beacon
    counters. beacon=False: the data stream alone (level preview); source: another block generator instead of the mode's own."""
    blocks = _make_blocks(a, cfg, fs) if source is None else source
    if a.beacon and beacon:
        state = {"events": []} if state is None else state
        blocks = beacon_blocks(a, blocks, fs, state)
    if not (a.power_schedule or a.alternate_rrc_window is not None):
        return blocks
    return _scheduled(a, blocks, fs, {"events": []} if state is None else state)


def beacon_blocks(a, blocks, fs, state):
    """The data blocks with the CW beacon inserted between two blocks (never inside one; a block is a burst plus its gap), stream time
    counted from the samples. One beacon at the start and one at the end unless switched off; in between one whenever
    --beacon-interval-s has passed since the previous one. After a beacon the usual gap. The level is the RMS of the first data
    burst (the digital level of the run), so power schedule, table and cap stay valid. The end of the run is state["limit_samples"]
    (transmit: the end beacon must fit into it) or state["max_bursts"] (dry run); the stream ends with zeros."""
    text, cpm, off = a.beacon_text, a.beacon_cpm, a.beacon_offset_hz
    gap_n = int(round(a.gap_ms / 1e3 * fs)) if a.mode == "packets" else 0
    nb = morse.n_samples(text, cpm, fs)
    cell = nb + gap_n
    interval_n = a.beacon_interval_s * fs
    chunk = int(0.1 * fs)
    it = iter(blocks)
    pending = next(it, None)
    if pending is None:
        return
    nz = pending[1][np.abs(pending[1]) > 0]
    amp = float(np.sqrt(np.mean(np.abs(nz) ** 2))) if len(nz) else 0.0
    state.setdefault("beacons", 0)
    pos = {"n": 0, "last_end": 0}

    def emit(kind):
        x = np.r_[morse.keyed_carrier(text, cpm, fs, amp, off), np.zeros(gap_n)]
        n0 = pos["n"]
        state["beacons"] += 1
        state["events"].append({"event": "beacon_start", "kind": kind, "t_s": round(n0 / fs, 3), "text": text, "cpm": cpm,
                                "offset_hz": off, "duration_s": round(nb / fs, 3),
                                "power_target_dbm": state.get("power_dbm", a.power_dbm)})
        for i in range(0, len(x), chunk):
            if i + chunk >= len(x):
                state["events"].append({"event": "beacon_end", "kind": kind, "t_s": round((n0 + nb) / fs, 3), "text": text})
            yield None, x[i:i + chunk]
            pos["n"] += min(chunk, len(x) - i)
        pos["last_end"] = pos["n"]

    if not a.no_beacon_start:
        state["beacon_next_in_s"] = 0.0
        yield from emit("start")
    end_n = cell if not a.no_beacon_end else 0
    bursts = 0
    while pending is not None:
        tag, x = pending
        lim, mb = state.get("limit_samples"), state.get("max_bursts")
        if pos["n"] - pos["last_end"] >= interval_n and (lim is None or pos["n"] + cell + len(x) + end_n <= lim):
            yield from emit("interval")
        if (mb is not None and bursts >= mb) or (not a.no_beacon_end and lim is not None and pos["n"] + len(x) + end_n > lim):
            break
        state["beacon_next_in_s"] = max(0.0, (pos["last_end"] + interval_n - pos["n"]) / fs)
        yield tag, x
        pos["n"] += len(x)
        bursts += tag is not None
        pending = next(it, None)
    if not a.no_beacon_end:
        state["beacon_next_in_s"] = 0.0
        yield from emit("end")


def _scheduled(a, blocks, fs, state):
    n = i = 0
    cycle_len = a.bursts_per_mode * len(V1.ladder_schedule(a.ladder_rates)) if a.ladder else None
    for tag, x in blocks:
        if a.power_schedule:
            p = power_at(a.power_schedule, n / fs)
            if p != state.get("power_dbm"):
                state["power_dbm"] = p
                state["events"].append({"event": "power_step", "power_target_dbm": p, "rms_dbfs": round(a.rms_dbfs + p - a.power_dbm, 2),
                                        "t_s": round(n / fs, 3), "next_counter": tag})
            if p != a.power_dbm:
                x = x * 10 ** ((p - a.power_dbm) / 20)
        if tag is not None and a.alternate_rrc_window is not None:
            c = V1.ladder_cycle(i, a.bursts_per_mode, a.ladder_rates)
            if c != state.get("cycle"):
                state["cycle"], state["shaping"] = c, shaping_label(alt_shaping_of(a) if c % 2 else shaping_of(a))
                state["events"].append({"event": "ladder_cycle", "cycle": c, "shaping": state["shaping"], "t_s": round(n / fs, 3),
                                        "first_counter": tag, "last_counter": (tag + cycle_len - 1) & 0xFFFF, "bursts": cycle_len})
        if tag is not None:
            i += 1
        n += len(x)
        yield tag, x


def _make_blocks(a, cfg, fs):
    if a.ladder:
        return V1.ladder_blocks_v1(a.rms_dbfs, a.gap_ms / 1e3, cfg.callsign, cfg.payload_bytes, a.ladder_rates,
                                   a.bursts_per_mode, a.dest if a.dest else V1.BROADCAST, a.start_counter, a.ramp_symbols, shaping_of(a),
                                   alt_shaping_of(a))
    if a.frame == "v1":
        return V1.packet_blocks_v1(a.rms_dbfs, a.gap_ms / 1e3, cfg.callsign, cfg.payload_bytes, cfg.mode, cfg.symbol_rate,
                                   a.ack, a.dest if a.dest else V1.BROADCAST, a.start_counter, a.ramp_symbols, shaping_of(a))
    if a.mode == "sounder":
        return sounder_blocks(cfg, a.rms_dbfs, a.sps, a.start_counter)
    if a.mode == "packets":
        return packet_blocks(cfg, a.rms_dbfs, a.gap_ms / 1e3, a.ramp_symbols, a.sps, a.start_counter)
    return cw_blocks(fs, a.cw_offset, a.rms_dbfs)


def preview(a, cfg, fs, seconds=1.0):
    """Generate about `seconds` of signal and measure it before anything is written or sent."""
    blocks, x, n = make_blocks(a, cfg, fs, beacon=False), [], 0
    while n < seconds * fs:
        x.append(next(blocks)[1])
        n += len(x[-1])
    x = np.concatenate(x)
    rms, peak = dbfs(x[np.abs(x) > 0] if a.mode == "packets" else x)
    return {"rms_dbfs": rms, "peak_dbfs": peak, "papr_db": peak - rms,
            "occupied_bw_99_hz": occupied_bw(x, fs) if a.mode != "cw" else 0.0}


def run_params(a, cfg, fs, level):
    d = _run_params(a, cfg, fs, level)
    d["device"] = a.device
    if a.device == "hackrf":
        d["hackrf"] = {"interpolation": HR.INTERP, "device_rate": fs * HR.INTERP,
                       "vga_db": a.gain if a.gain is not None else 0.0, "amp": a.hackrf_amp,
                       **({"operating_point": a.settings} if getattr(a, "settings", None) else {})}
    return d


def _run_params(a, cfg, fs, level):
    if a.frame == "v1":
        v1 = V1.v1_params(cfg.callsign, cfg.payload_bytes, cfg.mode, cfg.symbol_rate, a.ack, a.gap_ms / 1e3, a.ramp_symbols,
                          a.start_counter, a.rms_dbfs, shaping_of(a))
        if a.ladder:
            v1 |= {"payload_mode": "ladder", "payload_rate": None, "ladder": {
                "rates": a.ladder_rates, "bursts_per_mode": a.bursts_per_mode,
                "schedule": [[fec.MODES[m]["name"], r] for m, r in V1.ladder_schedule(a.ladder_rates)]}}
            if a.alternate_rrc_window is not None:
                v1["ladder"]["alternate_shaping"] = dataclasses.asdict(alt_shaping_of(a)) | {"cycles": "odd"}
        if a.power_schedule:
            v1["power_schedule"] = {"steps": a.power_schedule, "power_dbm": a.power_dbm, "rms_dbfs": a.rms_dbfs}
        return {"mode": a.mode, "frame_version": 1, "frame_v1": v1, "sps": a.sps, "target_rms_dbfs": a.rms_dbfs,
                "measured": level, "nominal_papr_db": C.PAPR_DB[cfg.modulation], "transmit": a.transmit,
                "conducted": a.conducted, "gap_s": a.gap_ms / 1e3, "ramp_symbols": a.ramp_symbols}
    d = {"mode": a.mode, "frame": cfg.as_dict(), "frame_symbols": C.frame_layout(cfg).length,
         "frame_duration_s": C.frame_duration(cfg), "sps": a.sps, "rrc_alpha": C.RRC_ALPHA,
         "rrc_span": C.RRC_SPAN, "filter_delay_samples": C.RRC_SPAN * a.sps // 2,
         "target_rms_dbfs": a.rms_dbfs, "measured": level,
         "nominal_papr_db": C.PAPR_DB[cfg.modulation], "transmit": a.transmit, "conducted": a.conducted}
    if a.mode == "packets":
        d |= {"gap_s": a.gap_ms / 1e3, "ramp_symbols": a.ramp_symbols}
    if a.mode == "cw":
        d |= {"cw_offset_hz": a.cw_offset}
    return d


def dry_run(a, cfg, fs, base, params):
    state = {"events": []}
    if a.beacon:  # finite run: the end beacon follows the last of --frames bursts (a sounder run ends with its filter tail)
        if a.mode != "sounder":
            state["max_bursts"] = a.frames
        blocks = make_blocks(a, cfg, fs, state, source=sounder_blocks(cfg, a.rms_dbfs, a.sps, a.start_counter, frames=a.frames)
                             if a.mode == "sounder" else None)
    else:
        blocks = make_blocks(a, cfg, fs, state)
    start = utc_now()
    chunks, ann, n = [], [], 0
    if a.mode == "cw":
        total = int((a.duration or 1.0) * fs)
        while n < total:
            chunks.append(next(blocks)[1])
            n += len(chunks[-1])
        x = np.concatenate(chunks)[:total]
    else:
        if a.mode == "sounder" and not a.beacon:  # finite run: ends with the filter tail
            blocks = sounder_blocks(cfg, a.rms_dbfs, a.sps, a.start_counter, frames=a.frames)
        v1 = a.frame == "v1"
        nsym = None if v1 else C.frame_layout(cfg).length
        for counter, blk in (blocks if a.beacon else itertools.islice(blocks, a.frames + (a.mode == "sounder"))):
            if counter is not None:
                ann.append({"core:sample_start": n + (0 if v1 else params["filter_delay_samples"]),
                            "core:sample_count": params["frame_v1"]["burst"]["length"] if v1 else nsym * a.sps,
                            "core:label": f"{'burst' if v1 else 'frame'} {counter}", "sounder:counter": counter})
            chunks.append(blk)
            n += len(blk)
        x = np.concatenate(chunks)
    x.astype(np.complex64).tofile(base.with_suffix(".cf32"))
    if a.beacon:
        params["beacon"] = beacon_params(a) | {"count": state["beacons"]}
    if state["events"]:
        params["events"] = state["events"]
    params["measured_file"] = dict(zip(("rms_dbfs", "peak_dbfs"), dbfs(x)))
    write_meta(base.with_suffix(".sigmf-meta"), sample_rate=fs, center_freq=a.freq, start_time=start,
               description=f"sounder.tx dry run, {a.mode}", sounder=params, dataset=base.with_suffix(".cf32").name,
               annotations=ann)
    print(f"wrote {base.with_suffix('.cf32')} ({len(x)} samples, {len(x) / fs:.2f} s) and {base.with_suffix('.sigmf-meta')}")


def run_lbt(a):
    """Listen-before-talk: sensitivity check of the listening device (threshold = calibrated noise floor + margin, against
    --lbt-max-threshold-dbm), planned-channel statistics (analysis.listen) plus the verdict; or the manual listen.
    A refusal comes back as clear False with "refused" set. Replaced in tests."""
    if a.lbt_device == "manual":
        text = a.lbt_manual_confirmed
        if not (text or "").strip():
            text = input("Manual listen-before-talk: type what you heard on the channel (the "
                         f"{a.lbt_manual_wait:g} s wait starts when you press Enter): ")
        return LBT.manual(text, a.lbt_manual_wait)
    from analysis import listen
    sens = {}

    def check(elements):
        sens.update(LBT.sensitivity(a.lbt_device, elements, a.freq, a.lbt_max_threshold_dbm, a.lbt_allow_uncalibrated,
                                    a.lbt_calibration))
        print(f"listen-before-talk device {a.lbt_device} ({sens['setting_key']}): detection threshold "
              + (f"{sens['threshold_dbm']:.1f} dBm in 34 kHz (limit {a.lbt_max_threshold_dbm:g})"
                 if sens["threshold_dbm"] is not None else "UNKNOWN (uncalibrated, owner override)"))
    try:
        st = listen.listen_channel(a.lbt_seconds, a.freq, a.lbt_gain, a.lbt_device, gain_check=check)
    except LBT.SensitivityRefused as e:
        return e.info | {"clear": False, "refused": str(e)}
    return st | sens | {"clear": not listen.channel_occupied(st)}


def make_switch():
    from bench.switch import Switch
    return Switch()


def make_radio(a):
    if a.device == "hackrf":
        return HR.HackRfTx(a.serial)
    from .lime import LimeTx
    return LimeTx(a.serial, calibration=a.calibration)


def append_log(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as fh:
        fh.write(json.dumps(record, default=str) + "\n")


@contextlib.contextmanager
def sigterm_as_interrupt():
    """SIGTERM stops the run like Ctrl-C (LimeTx.transmit ends cleanly: mute, close, switch to term, log)."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def handler(signum, frame):
        raise KeyboardInterrupt(f"signal {signum}")
    old = signal.signal(signal.SIGTERM, handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, old)


def schedule_text(a):
    """Field-day options for the confirmation prompt ('' without them)."""
    t = ""
    if a.power_schedule:
        t += ", power schedule " + " / ".join(f"{d:g} dBm {s:g} s" for d, s in a.power_schedule) + " (repeated)"
    if a.alternate_rrc_window is not None:
        t += f", Kaiser RRC (beta {a.alternate_rrc_window:g}) in every second ladder cycle"
    if a.beacon:
        t += f", CW beacon {a.beacon_text} {a.beacon_cpm:g} cpm ({a.beacon_s:.1f} s) every {a.beacon_interval_s:g} s"
    return t


def burst_mode(a, i):
    """Payload mode name of the i-th burst (from 0) of the run."""
    if a.ladder:
        m, r = V1.ladder_step(i, a.bursts_per_mode, a.ladder_rates)
        return f"{fec.MODES[m]['name']} @{V1.RATE_LABELS[V1.rate_index(r)]}"
    return "ACK" if a.ack else a.payload_mode if a.frame == "v1" else a.modulation


def path_name(a):
    return {"direct": DIRECT_NAME, "amplifier": AMPLIFIER_NAME}.get(a.path, "antenna (switch RF3)")


def qpsk_only(a):
    """True when every burst of the run is QPSK (the amplifier path allows a higher mean power then, task 0055). parse_args sets
    a.modulation for v1 from the payload mode (a ladder counts as its highest mode, 64-QAM)."""
    return getattr(a, "modulation", None) == "qpsk"


def gain_text(a):
    return f"HackRF VGA {a.gain:g} dB, AMP {'on' if a.hackrf_amp else 'off'}" if a.device == "hackrf" else f"TX gain {a.gain:g} dB"


def transmit(a, cfg, fs, base, params):
    onair = not a.conducted
    max_s = a.max_duration if onair else float("inf")
    duration = min(a.duration or 10.0, max_s)
    if onair and not a.yes:
        print(f"ON AIR at {a.freq / 1e6:.4f} MHz as {cfg.callsign}: {a.power_dbm:g} dBm at the antenna port "
              f"({gain_text(a)}, {a.rms_dbfs:.1f} dBFS){schedule_text(a)}, path {path_name(a)}, {duration:g} s"
              + (f" = {duration / 60:.0f} min UNATTENDED LONG RUN (stop: Ctrl-C or SIGTERM)" if a.long_run else "")
              + (f". Listen-before-talk ({a.lbt_seconds:g} s) follows." if a.lbt else
                 ". No listen-before-talk (--lbt not given): make sure the frequency is free.")
              + (f" Power table: {a.settings['table_source']}." if a.settings.get("table_source") else ""))
        if input("Type the callsign to start: ").strip().upper() != cfg.callsign.upper():
            sys.exit("not confirmed")
    rec = {"start_utc": utc_now(), "freq_hz": a.freq, "callsign": cfg.callsign, "modulation": a.modulation,
           "mode": a.mode, "power_target_dbm": a.power_dbm, "gain": a.gain, "rms_dbfs": a.rms_dbfs, "device": a.device,
           **({"hackrf_amp": a.hackrf_amp} if a.device == "hackrf" else {}),
           "duration_requested_s": duration, "max_duration_s": a.max_duration, "lbt": None, "frames_sent": 0,
           "switch": [], "path": a.path if onair else None, "status": "started"}
    if a.power_schedule:
        rec["power_schedule"] = a.power_schedule
    if a.beacon:
        rec["beacon"] = beacon_params(a)
    if a.alternate_rrc_window is not None:
        rec["alternate_rrc_window"] = a.alternate_rrc_window
    if a.frame == "v1":
        rec["shaping"] = "alternating" if a.alternate_rrc_window is not None else shaping_label(shaping_of(a))
    try:
        if onair and not a.lbt:
            params["lbt"] = rec["lbt"] = {"enabled": False, "note": "LBT off (--lbt not given): frequency checked by the operator"}
        elif onair:
            params["lbt"] = rec["lbt"] = run_lbt(a)
            if rec["lbt"].get("refused"):
                rec["status"] = "refused: " + rec["lbt"]["refused"]
                sys.exit(rec["lbt"]["refused"] + ": not transmitting")
            if not rec["lbt"]["clear"]:
                rec["status"] = "refused: channel occupied"
                sys.exit(f"channel occupied (listen-before-talk, {rec['lbt'].get('seconds')} s: occupancy power "
                         f"{rec['lbt']['occupancy_power']:.3f}, peak {rec['lbt']['occupancy_peak']:.3f}, max "
                         f"{rec['lbt']['max_power_over_floor_db']:.1f} dB over floor): not transmitting")
        with sigterm_as_interrupt():
            stats = _run_switched(a, cfg, fs, params, rec, duration, max_s)
        rec["status"] = "interrupted" if stats["interrupted"] else "ok"
    except SystemExit:
        if rec["status"] == "started":
            rec["status"] = "aborted"
        raise
    except BaseException as e:
        rec["status"] = f"error: {type(e).__name__}: {e}"
        raise
    finally:
        rec["stop_utc"] = utc_now()
        if onair:
            append_log(a.log, rec)
    info = params["radio"]
    stats |= {"first_counter": rec["first_counter"], "last_counter": rec["last_counter"],
              "peak_dbfs": rec["peak_dbfs"], "stop_time": rec["stop_utc"]}
    params["stats"] = stats
    write_meta(base.with_suffix(".sigmf-meta"), sample_rate=fs, center_freq=a.freq, start_time=rec["tx_start_utc"],
               description=f"sounder.tx transmit, {a.mode}{' conducted' if a.conducted else ' on air'}",
               sounder=params, hw=(f"HackRF One {info['hardware_info'].get('serial_number', '')}".strip() if a.device == "hackrf" else
                   f"LimeSDR Mini v2 {info['hardware_info'].get('boardSerialNumber', '')}".strip()))
    print(f"sent {stats['samples']} samples, underflows {stats['underflows']}; metadata {base.with_suffix('.sigmf-meta')}")


def _run_switched(a, cfg, fs, params, rec, duration, max_s):
    """Radio open and muted -> switch -> configure -> transmit; finally radio muted and closed, then switch to term."""
    sw = radio = None
    params["switch"] = ({"path": path_name(a) + ", no switch"} if a.path in ("direct", "amplifier") else {"path": "not switched"})
    seen = {"first": None, "last": None, "peak": 0.0, "frames": 0}
    state = {"events": []}
    try:
        radio = make_radio(a)
        if a.path and a.path not in ("direct", "amplifier"):  # direct / amplifier: no relay board, bench.switch is not imported
            sw = make_switch()
            rec["switch"].append(sw.select(a.path, mute=radio.mute, on_air=a.path == "antenna"))
            params["switch"] = rec["switch"][-1]
        elif a.path in ("direct", "amplifier"):
            radio.mute()  # lowest gain, TX port NONE until configure(), as the switch hook does on the other paths
        if a.device == "hackrf":
            radio.configure(fs, a.freq, a.gain or 0.0, a.hackrf_amp)
            info = radio.info()
            print("radio:", {k: info[k] for k in ("device_rate", "block_rate", "bandwidth", "frequency", "gain_elements")})
        else:
            # amplifier: configured at the lowest gain and muted; LimeTx.transmit unmutes at a.gain once the stream runs
            radio.configure(fs, a.freq, None if a.path == "amplifier" else a.gain, a.antenna, a.bandwidth, a.clock_source)
            if a.path == "amplifier":
                radio.mute()
            info = radio.info()
            print("radio:", {k: info[k] for k in ("antenna", "gain", "gain_elements", "bandwidth", "frequency",
                                                  "clock_source", "lo_locked", "calibration_mode", "calibration")})

        def on_block(tag, buf):
            if tag is not None:
                seen["first"] = tag if seen["first"] is None else seen["first"]
                seen["last"] = tag
                seen["frames"] += 1
            seen["peak"] = max(seen["peak"], float(np.max(np.abs(buf))))
            for ev in state["events"]:
                ev = {"event_utc": utc_now(), "start_utc": rec["start_utc"], "callsign": rec["callsign"]} | ev
                params.setdefault("events", []).append(ev)
                if not a.conducted:
                    append_log(a.log, ev)
            state["events"].clear()
            if not a.conducted and time.monotonic() >= seen["heartbeat"]:
                seen["heartbeat"] += HEARTBEAT_S
                beat = {"heartbeat_utc": utc_now(), "start_utc": rec["start_utc"], "callsign": rec["callsign"],
                        "elapsed_s": round(time.monotonic() - t0, 1), "bursts_sent": seen["frames"],
                        "mode": burst_mode(a, max(seen["frames"] - 1, 0)), "power_target_dbm": state.get("power_dbm", a.power_dbm)}
                if "shaping" in state:
                    beat["shaping"] = state["shaping"]
                if a.beacon:
                    beat["beacon_next_in_s"] = round(state.get("beacon_next_in_s", 0.0), 1)
                append_log(a.log, beat)

        rec["tx_start_utc"] = utc_now()
        t0 = time.monotonic()
        seen["heartbeat"] = t0 + HEARTBEAT_S
        if a.beacon:
            state["limit_samples"] = int(duration * fs)
            print(beacon_line(a))
        print(f"transmitting {a.mode} for {duration:.1f} s (Ctrl-C stops)")
        stats = radio.transmit(make_blocks(a, cfg, fs, state), duration, on_block,
                               stop=lambda: time.monotonic() - t0 >= min(duration, max_s),
                               **({"unmute_gain": a.gain} if a.path == "amplifier" else {}))
        rec["duration_s"] = time.monotonic() - t0
    finally:
        try:
            if radio is not None:
                try:
                    radio.mute()  # silent before the switch moves
                finally:
                    radio.close()
        finally:
            if sw is not None:
                rec["switch"].append(sw.close())
    if a.beacon:
        rec["beacon"]["count"] = state.get("beacons", 0)
    rec |= {"first_counter": seen["first"], "last_counter": seen["last"], "frames_sent": seen["frames"],
            "peak_dbfs": 20 * np.log10(seen["peak"]) if seen["peak"] else None}
    params |= {"radio": info}
    return stats


def main(argv=None):
    a = parse_args(argv)
    cfg = frame_config(a)
    check_safety(a, cfg)
    check_schedule(a)
    fs = sample_rate(a, cfg)
    level = preview(a, cfg, fs)
    print(f"fs {fs / 1e3:.1f} kS/s, digital RMS {level['rms_dbfs']:.2f} dBFS, peak {level['peak_dbfs']:.2f} dBFS, "
          f"PAPR {level['papr_db']:.2f} dB, 99 % OBW {level['occupied_bw_99_hz'] / 1e3:.2f} kHz")
    if level["peak_dbfs"] > -0.5:
        sys.exit("peak within 0.5 dB of full scale: lower --rms-dbfs")
    if a.beacon:
        print(beacon_line(a))
    if a.mode != "cw" and a.rms_dbfs > -C.PAPR_DB[cfg.modulation]:
        print(f"warning: back-off {-a.rms_dbfs:.1f} dB is below the nominal PAPR {C.PAPR_DB[cfg.modulation]} dB")
    if level["occupied_bw_99_hz"] > C.MAX_OCCUPIED_BW:
        sys.exit("occupied bandwidth above 40 kHz")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = a.out or REPO / "recordings" / f"sounder_{a.mode}_{'v1_' if a.frame == 'v1' else ''}{a.modulation}_{stamp}"
    base.parent.mkdir(parents=True, exist_ok=True)
    params = run_params(a, cfg, fs, level)
    (transmit if a.transmit else dry_run)(a, cfg, fs, base, params)


if __name__ == "__main__":
    main()
