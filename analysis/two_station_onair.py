# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""On-air gating for analysis.two_station_loop (task 0044 item 5; prepared, never run on air).

Nothing here opens a radio. `check_gates` refuses (SystemExit, before any device is opened) unless every rule of ADR 0013 / 0008 / 0020 is met;
`OnAir` is the context manager that wraps a run: typed confirmation, listen-before-talk, SIGTERM as Ctrl-C, heartbeat, mute and close of
BOTH radios on every exit (also errors, Ctrl-C and SIGTERM) and one JSON line per run in logs/onair.jsonl (same file and format family as
sounder.tx; the lines carry "tool": "analysis.two_station_loop").

Rules (the same limits as `sounder.tx --transmit --path direct`, applied to both stations):
* callsign in every frame: the headers of data and ACK bursts carry --callsign (checked by a pack / unpack round trip of a header);
* power at the antenna port at most 0 dBm (default -10 dBm), no override; Lime from the direct-chain table
  (bench/operating_point_direct.json via bench.operating_point.table_for_path), HackRF from bench/hackrf_operating_point.json
  (AMP off unless --hackrf-amp, then still at most 0 dBm; the table reaches only -12.3 dBm with AMP off);
* every symbol rate of the run inside the 2 m data segment around --freq;
* owner flags in bench/switch_config.local.json (committed defaults false): direct_antenna_path_confirmed (Lime TX -> Homemade1 ->
  antenna, as sounder.tx) and hackrf_onair_confirmed (owner decision 2026-10-31, planning update 37: the HackRF may transmit
  WITHOUT a band-pass filter for short tests, at most -10 dBm and 600 s; the owner accepts the missing filter with the margins of
  task 0038 item 1: harmonics 27-29 dB below the limit at the measured points, skirt -40 dBc at 40 kHz);
* HackRF at most -10 dBm (HACKRF_MAX_DBM, no filter), Lime at most 0 dBm;
* typed confirmation naming both stations; no --yes;
* run duration (--session-max) at most 600 s;
* listen-before-talk before anything is opened, always on (no switch-off): sounder.tx.run_lbt (RTL-SDR, HackRF or manual, 30-60 s,
  sensitivity check, refused when the channel is occupied). One check at the start of the session, not before every burst: the
  station classes have no calibrated channel check of their own (the stations' RX gains are the loop's gains, not the LBT
  device's calibrated setting), and the half-duplex HackRF cannot listen while it answers.
bench.switch is never imported (no switch in this setup).
"""
import contextlib
import json
import re
import threading
import time
from pathlib import Path

from bench import operating_point as OP
from sounder import common as C
from sounder import frame_v1 as V1
from sounder import hackrf as HR
from sounder import lbt as LBT
from sounder import tx as TX
from sounder.sigmf import utc_now

REPO = Path(__file__).resolve().parent.parent
TOOL = "analysis.two_station_loop"
HACKRF_FLAG = "hackrf_onair_confirmed"
MAX_DBM = 0.0
HACKRF_MAX_DBM = -10.0   # owner 2026-10-31: no band-pass filter on the HackRF, short tests only
DEFAULT_DBM = -10.0
MAX_SESSION_S = 600.0
HEARTBEAT_S = 60.0
LBT_SECONDS_RANGE = TX.LBT_SECONDS_RANGE
ONAIR_LOG = TX.ONAIR_LOG
HACKRF_TABLE = None      # tests: an in-memory HackRF table
MAX_SYMBOL_RATE = 28.3e3


def callsign_in_header(callsign):
    """True if a header built with `callsign` carries it unchanged through pack / unpack (what every burst of the loop sends)."""
    try:
        h = V1.Header.unpack(V1.Header(type=V1.TYPE_DATA, source=callsign).pack())
    except (UnicodeEncodeError, ValueError, AssertionError):
        return False
    return h.crc_ok and h.source == callsign.upper()


def check_gates(a):
    """All on-air refusals, before any radio is opened. Returns {"lime": settings, "hackrf": settings, "table_source": str}."""
    if a.conducted or a.fake:
        raise SystemExit("--transmit (on air) cannot be combined with --conducted or --fake")
    cs = (a.callsign or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9/]{3,8}", cs):
        raise SystemExit("--transmit on air requires --callsign (1-8 characters, in every frame, ADR 0008)")
    if not callsign_in_header(cs):
        raise SystemExit(f"callsign {cs} does not survive the frame v1 header: not transmitting")
    half = (1 + C.RRC_ALPHA) * MAX_SYMBOL_RATE / 2
    lo, hi = C.DATA_SEGMENT_2M
    if not (lo <= a.freq - half and a.freq + half <= hi):
        raise SystemExit(f"on-air frequency {a.freq / 1e6:.4f} MHz +- {half / 1e3:.1f} kHz is outside the 2 m data segment")
    if a.path != "direct":
        raise SystemExit("on-air two-station runs use --path direct only (Lime TX -> Homemade1 -> antenna, no switch)")
    if not TX.owner_flag(TX.DIRECT_FLAG):
        raise SystemExit(f"{TX.DIRECT_FLAG} is not true in bench/switch_config.local.json (the owner sets it after cabling Lime TX -> "
                         "Homemade1 -> antenna); nothing was opened")
    if not TX.owner_flag(HACKRF_FLAG):
        raise SystemExit(f"{HACKRF_FLAG} is not true in bench/switch_config.local.json (the owner sets it to accept HackRF "
                         "transmissions without a band-pass filter for short tests, at most -10 dBm and 600 s: harmonics 27-29 dB "
                         "below the limit at the measured points, skirt -40 dBc at 40 kHz, task 0038 item 1); nothing was opened")
    if a.session_max <= 0 or a.session_max > MAX_SESSION_S:
        raise SystemExit(f"--session-max {a.session_max:g} s: at most {MAX_SESSION_S:g} s on air")
    if not LBT_SECONDS_RANGE[0] <= a.lbt_seconds <= LBT_SECONDS_RANGE[1]:
        raise SystemExit(f"--lbt-seconds must be {LBT_SECONDS_RANGE[0]:g}-{LBT_SECONDS_RANGE[1]:g}")
    if a.lbt_device == "manual":
        if a.lbt_manual_wait < LBT.MANUAL_MIN_WAIT_S:
            raise SystemExit(f"--lbt-manual-wait must be at least {LBT.MANUAL_MIN_WAIT_S:g} s")
    elif a.lbt_manual_confirmed is not None:
        raise SystemExit("--lbt-manual-confirmed only goes with --lbt-device manual")
    for name, dbm, lim in (("lime", a.lime_dbm, MAX_DBM), ("hackrf", a.hackrf_dbm, HACKRF_MAX_DBM)):
        if dbm > lim:
            raise SystemExit(f"--{name}-dbm {dbm:g}: at most {lim:g} dBm at the antenna port (ADR 0013"
                             f"{'; HackRF without band-pass filter, owner 2026-10-31' if name == 'hackrf' else ''}), no override for this run")
    try:
        table, source = OP.table_for_path("direct", TX.OPERATING_TABLE, TX.DIRECT_TABLE, TX.DIRECT_TABLE_FILE)
        lime = OP.settings_for(a.lime_dbm, table, modulation="64qam", freq=a.freq, path="direct") | {"table_source": source}
        ht = HACKRF_TABLE or HR.load_table()
        rows = [r for r in ht["rows"] if (a.hackrf_amp or not r["amp"]) and r["vga"] <= a.hackrf_max_vga]
        if not rows:
            raise ValueError("no HackRF table row with these --hackrf-max-vga / --hackrf-amp settings")
        hrf = HR.settings_for(a.hackrf_dbm, {**ht, "rows": rows}, freq=a.freq)
    except (OP.PowerLimitError, HR.PowerLimitError, ValueError, OSError) as e:
        raise SystemExit(f"operating point: {e}" + ("" if a.hackrf_amp else " (HackRF AMP is off; --hackrf-amp allows it, still "
                                                    f"at most {MAX_DBM:g} dBm)"))
    if lime["antenna_dbm"] > MAX_DBM or hrf["antenna_dbm"] > HACKRF_MAX_DBM:
        raise SystemExit("operating point above the power limit")
    return {"lime": lime, "hackrf": hrf, "table_source": source}


def confirm_text(a, st):
    h = st["hackrf"]
    return (f"ON AIR, two stations in this process (both antennas at THIS site), {a.freq / 1e6:.4f} MHz as {a.callsign}.\n"
            f"  station A: Lime, direct path (Lime TX -> Homemade1 -> antenna), {a.lime_dbm:g} dBm at the antenna port, "
            f"gain {st['lime']['gain']:g}, {st['lime']['rms_dbfs']:.1f} dBFS; power table: {st['table_source']}\n"
            f"  station B: HackRF, {a.hackrf_dbm:g} dBm at the HackRF connector (filter loss not included), VGA {h['vga']:g}, "
            f"AMP {'ON' if h['amp'] else 'off'}, {h['rms_dbfs']:.1f} dBFS\n"
            "  THE HACKRF TRANSMITS WITHOUT A BAND-PASS FILTER (owner decision 2026-10-31: short tests only, at most -10 dBm and "
            "600 s; harmonics 27-29 dB below the limit at the measured points, skirt -40 dBc at 40 kHz, task 0038 item 1).\n"
            f"  at most {a.session_max:g} s, listen-before-talk ({a.lbt_seconds:g} s, {a.lbt_device}) first; stop with Ctrl-C or SIGTERM.\n"
            f"Type the callsign once for each station ({a.callsign} {a.callsign}) to start: ")


def expected_confirmation(a):
    return f"{a.callsign} {a.callsign}".upper()


class OnAir:
    """Context manager around one on-air run. `with OnAir(a, settings) as run:` ... `run.attach(pair)` once the stations exist."""

    def __init__(self, a, settings, log=None, input_fn=None, lbt_fn=None, heartbeat_s=None):
        self.a, self.st = a, settings
        self.log = Path(log or a.log or ONAIR_LOG)
        self.input = input_fn or input
        self.lbt_fn = lbt_fn or TX.run_lbt
        self.heartbeat_s = HEARTBEAT_S if heartbeat_s is None else heartbeat_s
        self.pair, self.t0, self._hb, self._hb_stop, self._sig = None, None, None, threading.Event(), None
        self.rec = {"tool": TOOL, "start_utc": utc_now(), "freq_hz": a.freq, "callsign": a.callsign, "path": "direct",
                    "same_pc": True, "mode": [m for m in ("smoke", "turnaround", "loop") if getattr(a, m)],
                    "stations": {"a": {"device": "lime", "power_target_dbm": a.lime_dbm, "gain": self.st["lime"]["gain"],
                                       "rms_dbfs": self.st["lime"]["rms_dbfs"], "table_source": self.st["table_source"]},
                                 "b": {"device": "hackrf", "power_target_dbm": a.hackrf_dbm, "vga": self.st["hackrf"]["vga"],
                                       "amp": self.st["hackrf"]["amp"], "rms_dbfs": self.st["hackrf"]["rms_dbfs"]}},
                    "session_max_s": a.session_max, "lbt": None, "bursts_sent": 0, "status": "started"}

    def _append(self, rec):
        TX.append_log(self.log, rec)

    def attach(self, pair):
        self.pair = pair
        self.t0 = time.monotonic()
        self._hb = threading.Thread(target=self._beat, daemon=True)
        self._hb.start()

    def _beat(self):
        while not self._hb_stop.wait(self.heartbeat_s):
            self._append({"tool": TOOL, "heartbeat_utc": utc_now(), "start_utc": self.rec["start_utc"], "callsign": self.a.callsign,
                          "elapsed_s": round(time.monotonic() - self.t0, 1), "bursts_sent": len(self.pair.bursts),
                          "power_target_dbm": {"a": self.a.lime_dbm, "b": self.a.hackrf_dbm}})

    def __enter__(self):
        try:
            if self.input(confirm_text(self.a, self.st)).strip().upper() != expected_confirmation(self.a):
                self.rec["status"] = "aborted: not confirmed"
                raise SystemExit("not confirmed")
            self.rec["lbt"] = self.lbt_fn(self.a)
            if self.rec["lbt"].get("refused"):
                self.rec["status"] = "refused: " + self.rec["lbt"]["refused"]
                raise SystemExit(self.rec["lbt"]["refused"] + ": not transmitting")
            if not self.rec["lbt"].get("clear"):
                self.rec["status"] = "refused: channel occupied"
                raise SystemExit("channel occupied (listen-before-talk): not transmitting")
            self._sig = contextlib.ExitStack()
            self._sig.enter_context(TX.sigterm_as_interrupt())
        except BaseException:
            self._finish()
            raise
        return self

    def _finish(self):
        self._hb_stop.set()
        if self._sig is not None:
            self._sig.close()
        err = None
        if self.pair is not None:
            self.rec["bursts_sent"] = len(self.pair.bursts)
            try:
                self.pair.close()                    # stops, mutes and closes both radios; a no-op when the caller already did
            except BaseException as e:               # noqa: BLE001
                err = e
        self.rec["stop_utc"] = utc_now()
        if self.t0 is not None:
            self.rec["duration_s"] = round(time.monotonic() - self.t0, 1)
        if self.rec["status"] == "started":
            self.rec["status"] = "ok"
        self._append(self.rec)
        if err is not None:
            raise err

    def __exit__(self, et, ev, tb):
        if et is not None and self.rec["status"] == "started":
            if issubclass(et, KeyboardInterrupt):
                self.rec["status"] = "interrupted"
            elif issubclass(et, SystemExit):
                self.rec["status"] = "aborted"
            else:
                self.rec["status"] = f"error: {et.__name__}: {ev}"
        self._finish()
        return False
