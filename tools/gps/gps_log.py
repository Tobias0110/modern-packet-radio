#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""UDP JSON-lines logger for the datagrams of gps_tracker.py (task 0015).

    python3 tools/gps/gps_log.py --port 5005 --out run.gps.jsonl [--duration 60]

Every datagram becomes one line: the tracker's JSON fields plus the host receive time (`rx_utc`, POSIX seconds from
time.time(); `rx_mono`, time.monotonic()). A datagram that is not JSON is stored as {"rx_utc", "rx_mono", "raw"}.
stop() returns a summary dict (datagram and fix counts, gaps from the module's own iTOW, GPS-UTC minus host-clock
offset, warning text). A tracker that is not running only gives a warning: the logger keeps going and the summary says
that there are no fixes. Format and use: tools/gps/README.md.
"""
import argparse
import json
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

WEEK_MS = 7 * 24 * 3600 * 1000
FLUSH_S = 1.0
OFFSET_WARN_S = 1.0     # host clock further than this from GPS UTC: use the GPS time for matching


def parse_utc(s):
    """ISO string of the tracker ('2026-10-18T10:00:00.040+00:00') -> POSIX seconds, None if missing or malformed."""
    if not s:
        return None
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def is_fix(m):
    """2D/3D/GNSS+DR fix flagged valid by the module."""
    return bool(m.get("fix_ok")) and m.get("fix_type") in (2, 3, 4)


def summarize(msgs, port=None):
    """Summary of a list of decoded datagram dicts, each with rx_utc: counts, gaps (iTOW), clock offset, warning."""
    pvt = [m for m in msgs if "itow_ms" in m]
    fixes = [m for m in pvt if is_fix(m)]
    out = {"port": port, "datagrams": len(msgs), "pvt": len(pvt), "fixes": len(fixes), "gaps": 0,
           "missing_datagrams": 0, "max_gap_s": 0.0, "interval_s": None, "offset_s": None, "offset_n": 0,
           "offset_scatter_s": None, "first_rx_utc": msgs[0]["rx_utc"] if msgs else None,
           "last_rx_utc": msgs[-1]["rx_utc"] if msgs else None, "warning": None}
    warn = []
    if len(pvt) >= 2:
        itow = np.array([m["itow_ms"] for m in pvt], float)
        d = np.diff(itow) % WEEK_MS
        pos = d[d > 0]
        if len(pos):
            step = float(np.median(pos))
            big = d > 1.5 * step
            out["interval_s"] = step / 1000.0
            out["gaps"] = int(big.sum())
            out["missing_datagrams"] = int(np.sum(np.round(d[big] / step) - 1))
            out["max_gap_s"] = float(d.max() / 1000.0) if big.any() else 0.0
    off = [m["rx_utc"] - u for m in pvt if m.get("valid_time") and (u := parse_utc(m.get("utc"))) is not None]
    if off:  # GPS minus host: negative when the host clock is ahead; includes serial / UDP latency (tens of ms)
        o = -np.array(off)
        out["offset_s"] = float(np.median(o))
        out["offset_n"] = len(o)
        out["offset_scatter_s"] = float(np.percentile(o, 95) - np.percentile(o, 5))
        if abs(out["offset_s"]) > OFFSET_WARN_S:
            warn.append(f"host clock differs from GPS UTC by {out['offset_s']:+.2f} s (GPS time is the reference)")
    if not msgs:
        warn.append(f"no datagrams received on UDP port {port}: tracker not running, wrong port or host")
    elif not fixes:
        warn.append("tracker datagrams received but no valid fix (no position or speed in this log)")
    elif out["gaps"]:
        warn.append(f"{out['gaps']} gaps in the datagram sequence ({out['missing_datagrams']} datagrams missing, longest {out['max_gap_s']:.2f} s)")
    out["warning"] = "; ".join(warn) or None
    return out


class GpsLogger:
    """Receives the tracker's UDP datagrams on `port` (0: pick a free one, see .port) and appends them to `path`."""

    def __init__(self, port, path, host="0.0.0.0"):
        self.port, self.path, self.host = port, Path(path), host
        self._sock = self._fh = self._thread = None
        self._stop = threading.Event()
        self.msgs = []

    def start(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self.port = self._sock.getsockname()[1]
        self._sock.settimeout(0.1)
        self._fh = open(self.path, "w")
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="gps-log")
        self._thread.start()
        return self

    def _run(self):
        last_flush = time.monotonic()
        while not self._stop.is_set():
            try:
                data, _ = self._sock.recvfrom(65535)
            except socket.timeout:
                data = None
            except OSError:
                break
            if data is not None:
                self._handle(data, time.time(), time.monotonic())
            if time.monotonic() - last_flush > FLUSH_S:
                self._fh.flush()
                last_flush = time.monotonic()

    def _handle(self, data, rx_utc, rx_mono):
        head = {"rx_utc": round(rx_utc, 4), "rx_mono": round(rx_mono, 4)}
        try:
            d = json.loads(data.decode())
            if not isinstance(d, dict):
                raise ValueError
            line = head | d
        except ValueError:  # includes UnicodeDecodeError
            line = head | {"raw": data.decode(errors="replace")}
        self._fh.write(json.dumps(line, separators=(",", ":")) + "\n")
        self.msgs.append(line)

    def stop(self):
        """Stop, close the file and return the summary dict (see summarize)."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)
        if self._sock is not None:
            self._sock.close()
        if self._fh is not None:
            self._fh.close()
        s = summarize(self.msgs, self.port)
        s["file"] = self.path.name
        return s


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=5005)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--duration", type=float, help="seconds (default: until Ctrl-C)")
    a = p.parse_args(argv)
    lg = GpsLogger(a.port, a.out, a.host).start()
    t_end = time.monotonic() + a.duration if a.duration else None
    try:
        while t_end is None or time.monotonic() < t_end:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    s = lg.stop()
    print(json.dumps(s, indent=1))
    if s["warning"]:
        print("WARNING:", s["warning"], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
