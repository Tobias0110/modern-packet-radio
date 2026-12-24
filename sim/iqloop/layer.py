# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""The two-modem loop on the BurstTransceiver layer (task 0096 D): `LayerServer` has the interface the loop used with the old `modem_server` process
(`tx_burst`, `rx_feed`, `up`, `down`, `device_rate`, `block`, `scan_ms`, `close`), but is one step-mode `modem_native.BurstTransceiver` (cpp/python/modem_native.cpp):
the TX burst is submitted to the layer's TX path and read back from its TX ring, the RX stream is pushed in and the layer's events are polled.

    srv = LayerServer(device_rate=150000, block=1024, scan_ms=10.0)
    iq, peak, n_core = srv.tx_burst(header_fields, user, has_payload=True)
    events = srv.rx_feed(samples_complex64)

The extension is looked for in $MODEM_NATIVE_DIR, else in cpp/build/native-release-vext/lib (built by `python3 cpp/build.py release`).
The environment switches MODEM_V3B / MODEM_DC / MODEM_DC_STAGE / MODEM_DC_FIT of the old server are read HERE (the library reads none) and passed in.
"""
import importlib.util
import glob
import os
import sys

import numpy as np

from .server import Event, STATUS_NAMES

EXCHANGE_STATUS = ("ACKED", "SENT", "GAVE_UP_MISSING", "GAVE_UP_NO_ACK", "GAVE_UP_ACK_LATE", "UNREACHABLE_NO_ACK", "UNREACHABLE_ACK_LATE", "CANCELLED")   # ExchangeStatus order

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_DIR = os.path.join(REPO, "cpp", "build", "native-release-vext", "lib")
_native = None


def native():
    """The imported `modem_native` module."""
    global _native
    if _native is None:
        d = os.environ.get("MODEM_NATIVE_DIR", DEFAULT_DIR)
        found = glob.glob(os.path.join(d, "modem_native*.so"))
        if not found:
            raise FileNotFoundError(f"modem_native missing in {d}: python3 cpp/build.py release --jobs 1")
        spec = importlib.util.spec_from_file_location("modem_native", found[0])
        mod = importlib.util.module_from_spec(spec)
        sys.modules["modem_native"] = mod
        spec.loader.exec_module(mod)
        _native = mod
    return _native


def available():
    """True when a modem_native*.so is present (tests skip without it)."""
    return bool(glob.glob(os.path.join(os.environ.get("MODEM_NATIVE_DIR", DEFAULT_DIR), "modem_native*.so")))


def _flag(name):
    v = os.environ.get(name)
    return None if v is None or v == "" else v not in ("0", "false", "False")


def env_config():
    """RxConfig overrides from the environment (tools/rx_env.h in Python)."""
    kw = {}
    v3b = _flag("MODEM_V3B")
    if v3b is not None:
        kw["v3b"] = v3b
    dc = _flag("MODEM_DC")
    stage = _flag("MODEM_DC_STAGE")
    fit = _flag("MODEM_DC_FIT")
    if dc is not None:
        kw["dc_remove"] = dc
        kw["dc_fit"] = dc
    if stage is not None:
        kw["dc_remove"] = stage
    if fit is not None:
        kw["dc_fit"] = fit
    return kw


class LayerServer:
    def __init__(self, binary=None, device_rate=150000, block=1024, scan_ms=10.0, **config):
        # task 0097 D.5: the loop blinds each station's own transmission itself (RxStream.blind), so the layer's own-transmission marks (library default since D.3: skipped edges,
        # DC estimate without the own bursts) stay OFF: with them on the digits of every later burst change and the published tables (0095, 0096) are not reproduced
        kw = dict(env_config(), mark_own_tx=False, **config)
        self.t = native().BurstTransceiver(mode="step", device_rate=device_rate, block=block, scan_ms=float(scan_ms), **kw)
        self.device_rate, self.block, self.scan_ms = device_rate, block, scan_ms
        self.up, self.down = self.t.up, self.t.down
        self.events_lost = 0
        self.exchanges = []         # EXCHANGE_DONE events of the layer (task 0097 D.5): dicts, in the order they were posted
        self.tx_log_next = 0        # the number of the next exchange transmission to read from the layer's transmission log
        self.acks = []              # ACK_SENT events of the layer (task 0096 D): dicts with the decision, the header fields and the samples
        self.settings_key = None

    # the old interface ---------------------------------------------------
    def tx_burst(self, h, user=b"", has_payload=True, output="device"):
        """Builds the burst through the layer's TX path (submit_burst at the TX position, read back from the TX ring). Returns (device-rate samples, 0, core length)."""
        if output != "device":
            raise ValueError("the layer returns device-rate samples only")
        src = h["source"].encode("ascii")[:8]
        user = bytes(user) if has_payload else b""
        status, _, n_core, n_dev = self.t.submit_burst(h.get("type", 0), src, h.get("dest", 0xFFFF), h.get("seq", 0), h.get("ack", 0), h.get("sinr", 255),
                                                       h.get("src_ssid", 0), bool(has_payload), h.get("mode", 0) if has_payload else 0,
                                                       h.get("rate", 0) if has_payload else 0, user, self.t.tx_position())
        if status != "QUEUED":
            raise RuntimeError(f"submit_burst: {status}")
        iq = np.frombuffer(self.t.step_pull_tx(n_dev), dtype=np.complex64).copy()
        return iq, 0, n_core

    def submit_exchange(self, h, user, has_payload, start, sender_hash, ack_requested, retry_max, codeword_bytes, probe_slack=0, after_id=0, max_lateness=0):
        """The first transmission of an exchange (task 0097 D.5): the sender's side of the exchange (first transmission, ACK slot, time-out, repeats, outcome) runs in the
        layer from here. Returns (status, id, core samples, device samples). The transmissions are read with `new_transmissions()`, the outcome with `exchanges`."""
        src = h["source"].encode("ascii")[:8]
        user = bytes(user) if has_payload else b""
        return self.t.submit_exchange(h.get("type", 0), src, h.get("dest", 0xFFFF), h.get("seq", 0), h.get("ack", 0), h.get("sinr", 255), h.get("src_ssid", 0), bool(has_payload),
                                      h.get("mode", 0) if has_payload else 0, h.get("rate", 0) if has_payload else 0, user, int(start), int(sender_hash), bool(ack_requested),
                                      int(retry_max), tuple(codeword_bytes), int(probe_slack), int(after_id), int(max_lateness))

    def new_transmissions(self):
        """The exchange transmissions placed since the last call: [(start, end, job_id, codeword_mask, n_user)]."""
        got = self.t.transmission_log(self.tx_log_next)
        self.tx_log_next += len(got)
        return got

    def next_tx_event(self):
        """The next device sample at which the layer's TX path has something to do (an exchange's ACK slot end, a queued job's start), else -1 (task 0098 F.1; stays
        beyond every sample when there is none, so `fed < next_tx_event() < b` is false)."""
        n = self.t.next_tx_event()
        return n if n >= 0 else 1 << 62

    def pull_burst(self, start, end):
        """The device-rate samples of a burst placed at [start, end) of the TX stream (moves the TX read position past it)."""
        self.t.step_skip_tx(start)
        return np.frombuffer(self.t.step_pull_tx(end - start), dtype=np.complex64).copy()

    def rx_feed(self, x):
        x = np.ascontiguousarray(x, dtype=np.complex64)
        # a large feed pushed at once loses the user bytes of later events (found by tests/test_iqloop_0086.py::test_ii, 33 bursts in one feed): push in
        # chunks of 16 blocks and poll after each, as the old server's pipe did (FEED_MAX)
        out, n = [], 16 * self.block
        for a in range(0, len(x), n):
            self.t.step_push_rx(x[a:a + n])
            out += self.poll()
        return out

    # events ---------------------------------------------------------------
    def poll(self):
        out = []
        for ev in self.t.poll_events(4096):
            k = ev[0]
            if k == "burst":
                (_, _p, done, status, ok, typ, mode, rate, sinr, ssid, ncw, dest, seq, ack, length, source, cwb, start, end, sp, sh, spl, cfo, sfo, ner, user) = ev
                out.append(Event(STATUS_NAMES[status], bool(ok), typ, mode, rate, sinr, ssid, ncw, dest, seq, ack, length, source.rstrip(b" \0").decode("ascii", "replace"),
                                 cwb, start, end, done, 0, sp, sh, spl, cfo, sfo, ner, user))
            elif k == "ack":
                (_, _p, start, decision, dest, seq, bitmap, sinr_code, burst_end, end, late, planned, moved, ready, decided) = ev
                self.t.step_skip_tx(start)                      # the ACK is placed in the TX stream at `start`: take it out (the harness carries it through the chip)
                iq = np.frombuffer(self.t.step_pull_tx(end - start), dtype=np.complex64).copy()
                self.acks.append(dict(start=start, end=end, decision=decision, dest=dest, seq=seq, bitmap=bitmap, sinr_code=sinr_code, burst_end=burst_end, late=late, planned_start=planned, moved_late=moved, ready=ready, decided=decided, iq=iq))
            elif k == "exchange":
                (_, _p, sample, job, status, cancel, ntx, mask, sinr_code, late_acks, first_start, last_end, free_at) = ev
                self.exchanges.append(dict(sample=sample, job=job, status=EXCHANGE_STATUS[status], cancel=cancel, transmissions=ntx, confirmed_mask=mask, sinr_code=sinr_code,
                                           late_acks=late_acks, first_start=first_start, last_end=last_end, free_at=free_at))
            elif k == "lost":
                self.events_lost += ev[4]
        return out

    def configure(self, local_calls, ta, ack_duration, min_ack_delay, answer_expiry, decode=None):
        """The operating state of step 1 (design note, task 0096): the station's calls ((address_hash, base, ssid_code), the primary first), acks on, header-only
        answers on, the exchange times in device samples; decode: the decode model of the sender's rule (dict of set_hardware_profile's c0, c1, c2, streaming, k, margin;
        task 0097 D.5, only for the C++ exchange). Published only when it changed."""
        key = (tuple(local_calls), ta, ack_duration, min_ack_delay, answer_expiry, repr(decode))
        if key == self.settings_key:
            return
        self.settings_key = key
        self.t.set_local_calls(local_calls[0], list(local_calls[1:]))
        self.t.set_acks_enabled(True)
        self.t.set_answer_header_only(True)
        self.t.set_min_ack_delay(min_ack_delay)
        self.t.set_hardware_profile(ta, ack_duration, answer_expiry, **(decode or {}))

    def close(self):
        self.t = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
