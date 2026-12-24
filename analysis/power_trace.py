# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Power trace for the laptop in the field (task 0047 item 3): received burst power and noise in the 34 kHz channel, once per second.

    python3 -m analysis.power_trace --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 [--duration 120] [--out trace.json]
    python3 -m analysis.power_trace --device hackrf --freq 144.880e6 --gain-elements LNA=16,VGA=20 --duration 120
    python3 -m analysis.power_trace recording.cf32 [--out trace.json]      (recording + .sigmf-meta from recordings/)

Purposes: (a) connector test (flex the antenna cable and connector while the transmitter runs, note the warnings), (b) reference
check at every site (median burst power against the site card). Receive only; nothing transmits.
Per second (2 ms blocks, power in +-17 kHz of the signal offset, as field_check): noise = median of the quiet blocks of that second
(the lowest cluster, within 3 dB of the 2nd percentile); burst power = median of the blocks more than 6 dB above the noise, noise
subtracted (at least 10 such blocks = 20 ms, else "-"; the ladder's gaps, different rates and the long bursts all give valid
seconds, the burst mean power is the same for every mode). dBm with sounder:calibration dbm_per_dbfs of the metadata (live: of
analysis/rx_calibration_<device>.json for the gain setting), else dBFS. A second without quiet blocks (long bursts without gap) has
no noise value of its own and uses the running reference; below about 8 dB SNR no block counts as burst.
Warnings (valid seconds only, so a gap in the traffic does not matter):
  STEP     median of the last 3 burst-power seconds differs by more than 3 dB from the median of the 8 before them, both windows
           settled (spread of the last 3 within 3 dB, of the 8 within 6 dB: a flutter is not a step); one warning per step (the
           baseline restarts after it); flagged about 3 s after the jump (a step is seen when 3 seconds are on the new level);
  NOISE    the same rule on the noise, more than 2 dB;
  FLUTTER  max - min of the last 10 burst-power seconds above 4 dB without a STEP (contact that comes and goes; at most one warning
           per 10 s; also one dipping second). Steady LOS links show 0.5-1.5 dB, +-1 dB jitter does not warn.
Summary at the end or Ctrl-C: median, 5th and 95th percentile of the per-second burst power, noise median, steps, flutter warnings;
--out writes it as JSON. Live: analysis.record runs as a child (the recorder's 250 kS/s, as for field_check; nothing here needs more)
and writes recordings/rec_<device>_<UTC>.cf32 (not committed); Ctrl-C stops it, that file then has no .sigmf-meta.
"""
import argparse
import json
import os
import signal as sig
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import field_check as FC
from . import rx_calibration

REPO = Path(__file__).resolve().parent.parent
BLOCK_S, BAND_HZ = 0.002, 34e3
BURST_DB, QUIET_DB, MIN_BURST_BLOCKS, MIN_QUIET_BLOCKS = 6.0, 3.0, 10, 5
RECENT, BASE, STEP_DB, NOISE_STEP_DB = 3, 8, 3.0, 2.0
FLUTTER_N, FLUTTER_DB = 10, 4.0


def db(v):
    return 10 * np.log10(np.maximum(v, 1e-30))


def second_powers(x, fs, offset):
    """2 ms block powers (linear, complex tone of amplitude 1 = 1) in +-17 kHz around `offset` for one second of input x."""
    n = int(round(BLOCK_S * fs))
    m = len(x) // n
    sel = np.abs(np.fft.fftfreq(n, 1 / fs) - offset) <= BAND_HZ / 2
    X = np.fft.fft(x[:m * n].reshape(m, n), axis=1)[:, sel]
    return np.sum(np.abs(X) ** 2, axis=1) / n ** 2 # Parseval: sum |X|^2 / n^2 = mean |x|^2 in the band


def second_values(p, ref):
    """(noise, burst power, burst blocks) of one second's block powers; None where not available. ref: running noise reference."""
    low = np.percentile(p, 2)
    quiet = p[p <= low * 10 ** (QUIET_DB / 10)]
    q = float(np.median(quiet)) if len(quiet) >= MIN_QUIET_BLOCKS else None
    gap = q is not None and np.percentile(p, 90) > q * 10 ** (BURST_DB / 10)   # quiet blocks and burst blocks in the same second
    if q is not None and not gap and (ref is None or q > ref * 10 ** (QUIET_DB / 10)):
        q = None                       # all-burst second: the lowest cluster is signal
    n0 = q if q is not None else ref
    if n0 is None:
        return None, None, 0
    blk = p[p > n0 * 10 ** (BURST_DB / 10)]
    pw = max(float(np.median(blk)) - n0, 1e-30) if len(blk) >= MIN_BURST_BLOCKS else None
    return q, pw, len(blk)


class Detector:
    """Step / flutter / noise warnings on the series of valid per-second values (dB)."""

    def __init__(self):
        self.pw, self.nz, self.fl_last = [], [], -FLUTTER_N

    @staticmethod
    def _step(hist, v, limit):
        """Appends v; returns the signed change in dB (recent median - base median) when it exceeds limit, and restarts the baseline."""
        hist.append(v)
        if len(hist) < RECENT + 4:
            return None
        new, old = np.array(hist[-RECENT:]), np.array(hist[-RECENT - BASE:-RECENT])
        d = float(np.median(new) - np.median(old))
        if abs(d) > limit and np.ptp(new) <= limit and np.ptp(old) <= 2 * limit:   # both windows settled: a step, not a flutter
            del hist[:-RECENT]
            return d
        del hist[:-(RECENT + BASE)]
        return None

    def feed(self, t, pw_db, nz_db):
        """Warnings (list of (kind, text)) after second t with the burst power and noise in dB (None = not valid)."""
        w = []
        if pw_db is not None:
            d = self._step(self.pw, pw_db, STEP_DB)
            if d is not None:
                w.append(("STEP", f"burst power steps {d:+.1f} dB at t={t - RECENT + 1} s (check cable and connectors)"))
            elif len(self.pw) >= FLUTTER_N and t - self.fl_last >= FLUTTER_N and np.ptp(self.pw[-FLUTTER_N:]) > FLUTTER_DB:
                self.fl_last = t
                w.append(("FLUTTER", f"burst power varies {np.ptp(self.pw[-FLUTTER_N:]):.1f} dB within {FLUTTER_N} valid seconds"))
        if nz_db is not None:
            d = self._step(self.nz, nz_db, NOISE_STEP_DB)
            if d is not None:
                w.append(("NOISE", f"noise changes {d:+.1f} dB at t={t - RECENT + 1} s"))
        return w


def trace(info, offset, cal, rows, warns, emit=print, more=lambda k: False, wait=lambda: None):
    """Per-second loop over the recording (info of field_check.file_info; the file may still grow when `more(k)` says so).
    Appends to rows (t, noise_db, burst_db, blocks) and warns (t, kind, text), so an interrupt keeps what is done."""
    fs, det = info["fs"], Detector()
    sec, ref, k = int(round(fs)), None, 0
    unit = "dBm" if cal is not None else "dBFS"
    while True:
        info["n"] = Path(info["path"]).stat().st_size // (8 if info["cf32"] else 2)
        if (k + 1) * sec > info["n"]:
            if more(k):
                wait()
                continue
            break
        p = second_powers(FC.read_window(info, k * sec, (k + 1) * sec), fs, offset)
        q, pw, nb = second_values(p, ref)
        if q is not None:
            ref = q if ref is None else ref * 0.8 + q * 0.2
        nzd = float(db(q)) if q is not None else None
        pwd = float(db(pw)) if pw is not None else None
        rows.append((k, nzd, pwd, nb))
        c = cal or 0.0
        txt = f"t={k + 1:5d} s  burst {pwd + c:8.1f} {unit}" if pwd is not None else f"t={k + 1:5d} s  burst        -    "
        txt += f"  noise {nzd + c:8.1f} {unit}" if nzd is not None else "  noise        -    "
        if pwd is not None and nzd is not None:
            txt += f"  SNR {pwd - nzd:5.1f} dB"
        emit(txt)
        for kind, text in det.feed(k + 1, pwd, nzd):
            warns.append((k + 1, kind, text))
            emit(f"   *** {kind}: {text}")
        k += 1


def summary(rows, warns, cal, name=None):
    pw = np.array([r[2] for r in rows if r[2] is not None])
    nz = np.array([r[1] for r in rows if r[1] is not None])
    c, unit = cal or 0.0, "dBm" if cal is not None else "dBFS"
    s = {"recording": name, "unit": unit, "seconds": len(rows), "valid_burst_seconds": int(len(pw)), "steps": sum(w[1] == "STEP" for w in warns),
         "noise_warnings": sum(w[1] == "NOISE" for w in warns), "flutter_warnings": sum(w[1] == "FLUTTER" for w in warns),
         "warnings": [{"t_s": t, "kind": k, "text": x} for t, k, x in warns]}
    if len(pw):
        s |= {"burst_median": float(np.median(pw) + c), "burst_p5": float(np.percentile(pw, 5) + c), "burst_p95": float(np.percentile(pw, 95) + c)}
    if len(nz):
        s["noise_median"] = float(np.median(nz) + c)
    return s


def print_summary(s):
    u = s["unit"]
    if "burst_median" in s:
        print(f"burst power median {s['burst_median']:.1f} {u}, 5th percentile {s['burst_p5']:.1f}, 95th {s['burst_p95']:.1f} "
              f"({s['valid_burst_seconds']} of {s['seconds']} s with bursts)")
    else:
        print(f"no burst power found in {s['seconds']} s (no signal, or less than 8 dB above the noise)")
    if "noise_median" in s:
        print(f"noise median {s['noise_median']:.1f} {u}")
    print(f"steps {s['steps']}, noise warnings {s['noise_warnings']}, flutter warnings {s['flutter_warnings']}")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("file", type=Path, nargs="?", help="recording (.cf32/.cu8 with .sigmf-meta); omit with --device")
    p.add_argument("--device", choices=["hackrf", "rtlsdr"])
    p.add_argument("--freq", type=float, default=144.88e6)
    p.add_argument("--duration", type=float, default=120.0, help="live: seconds to run (default 120)")
    p.add_argument("--gain-elements", help="live: e.g. TUNER=49.6 (RTL-SDR) or LNA=16,VGA=20 (HackRF)")
    p.add_argument("--offset", type=float, help="signal offset from the recording centre, Hz (default: metadata)")
    p.add_argument("--out", type=Path, help="write the summary as JSON")
    a = p.parse_args(argv)
    if bool(a.file) == bool(a.device):
        p.error("give a recording or --device")
    return a


def live(a):
    """Start analysis.record as a child (no GPS), return (path of the growing .cf32, child, calibration dbm_per_dbfs or None)."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = REPO / "recordings" / f"rec_{a.device}_{stamp}"
    cmd = [sys.executable, "-m", "analysis.record", "--device", a.device, "--freq", str(a.freq), "--duration", str(a.duration + 2),
           "--no-gps", "--out", str(base)] + (["--gain-elements", a.gain_elements] if a.gain_elements else [])
    child = subprocess.Popen(cmd, cwd=REPO, start_new_session=True)
    gains = {k.strip(): float(v) for k, v in (kv.split("=") for kv in a.gain_elements.split(","))} if a.gain_elements else {}
    cal = rx_calibration.lookup(a.device, gains, a.freq, 250e3) or {}
    return base.with_suffix(".cf32"), child, cal.get("dbm_per_dbfs")


def main(argv=None):
    a = parse_args(argv)
    child = None
    if a.device:
        path, child, cal = live(a)
        for _ in range(100):               # the file appears once the device is open
            if path.exists() or child.poll() is not None:
                break
            time.sleep(0.2)
        if not path.exists():
            sys.exit("the recorder did not start (see its message above)")
        g = {"core:sample_rate": 250e3, "sounder:signal_offset_hz": -75e3, "sounder:device": a.device}
    else:
        path = a.file
        g = FC.meta_global(path)["global"]
        cal = (g.get("sounder:calibration") or {}).get("dbm_per_dbfs")
    off = a.offset if a.offset is not None else g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0))
    info = FC.file_info(path, g, off)
    print(f"{path.name}: {info['fs']:g} S/s, signal offset {off:g} Hz, " + (f"calibration {cal:.2f} dBm per dBFS" if cal is not None else "no calibration (dBFS)"))
    rows, warns = [], []
    try:
        trace(info, off, cal, rows, warns, more=lambda k: child is not None and child.poll() is None, wait=lambda: time.sleep(0.2))
    except KeyboardInterrupt:
        print("\ninterrupted")
        if child is not None:
            os.killpg(child.pid, sig.SIGTERM)
    if child is not None:
        child.wait()
    s = summary(rows, warns, cal, path.name)
    print_summary(s)
    if a.out:
        a.out.write_text(json.dumps(s, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
