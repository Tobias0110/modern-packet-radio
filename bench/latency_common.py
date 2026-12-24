# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Shared parts of the RF-level latency tools of task 0053 item 2 (`bench/latency_*.py`; plan: docs/bench-latency-plan.md).

Nothing here opens a radio (the hardware set-up helpers import their drivers lazily). Contents:
- `Detector` / `StreamDetector`: the ONE energy detector of all tools (block power against a threshold above the measured floor, hold time,
  sub-block edge refinement at half level); no decode anywhere.
- stats / result files (`results.json` with a `metrics` table that `bench/latency_analyze.py` turns into one table).
- burst builders: CW probe burst, marker train (seeded random gaps, matched by its interval pattern), frame v1 echo burst (callsign in the header).
- levels: dBm at every port of the Wilkinson bench from `bench/combiner_paths.json`, `bench/operating_point.json` and the C4 k factors.
- safety: `require_conducted` (anything that transmits needs --transmit --conducted), `build_pair` (Lime + HackRF stations, lowest gain first,
  closed together by `StationPair.close`).
"""
import argparse
import json
import statistics
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder import frame_v1 as V1

REPO = Path(__file__).resolve().parent.parent
FS = V1.FS                    # 226.4 kS/s, the rate of the whole processing chain (owner rule: nothing here needs more)
CW_OFF = 10e3                 # tone offset of the probe / marker bursts from the centre frequency
PATHS = json.loads((REPO / "bench" / "combiner_paths.json").read_text())["paths"]
LOSS_HACKRF_TO_LIME_TX = PATHS["hackrf_to_lime_tx"]["loss_db"]     # 32.72 dB (common -> output 1 -> pad A), reciprocal
LOSS_HACKRF_TO_LIME_RX = PATHS["hackrf_to_lime_rx"]["loss_db"]     # 32.80 dB (common -> output 2 -> pad B)
LOSS_LIME_COUPLING_DB = 66.2   # measured in C4: the Lime hears itself through its own board, not through the splitter (85.9 dB computed)
HACKRF_INPUT_LIMIT_DBM = -5.0
# Receiver calibration of step C4 (dBm = dBFS + k) and the noise floor in 34 kHz, docs/hardware/bench-combiner-setup.md
LIME_RX_K = {30.0: (-31.9, -108.9), 50.0: (-51.4, -120.9)}
HACKRF_RX_K = {"16/16": (-19.3, -84.2), "32/20": (-35.5, -99.7), "40/30": (-53.2, -105.8)}
PAPR_MAX_DB = 7.3             # 64-QAM peak-to-mean
LADDER_MAX_RMS_DBFS = -16.0   # ladder: burst RMS at the HackRF ADC at most this (64-QAM peak 8.7 dB below full scale)


# ---------------------------------------------------------------------------------------------------------------- statistics / files
def pct(v, q):
    v = sorted(v)
    return v[min(len(v) - 1, int(np.ceil(q * len(v))) - 1)] if v else None


def stats(values):
    """n / median / p90 / max / min of the finite values (seconds or any unit); {"n": 0} when empty."""
    v = [float(x) for x in values if x is not None and np.isfinite(x)]
    if not v:
        return {"n": 0}
    return {"n": len(v), "median": statistics.median(v), "p90": pct(v, 0.9), "max": max(v), "min": min(v)}


def utc_date():
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def default_out(step):
    return REPO / "bench" / "results" / f"latency_{step}_{utc_date()}"


def write_results(out, tool, step, args, metrics, **extra):
    """results.json: {tool, step, created, args, metrics: {name: {values_s, unit, description, stats}}, ...}. Small by construction (one number per
    repetition); `metrics` is what bench.latency_analyze tabulates."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    m = {}
    for name, d in metrics.items():
        vals = [None if v is None else float(v) for v in d["values"]]
        m[name] = {"unit": d.get("unit", "s"), "description": d.get("description", ""), "values": vals, "stats": stats(vals)}
    res = {"tool": tool, "step": step, "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "args": {k: str(v) for k, v in vars(args).items()} if hasattr(args, "__dict__") else args, "metrics": m} | extra
    (out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    return res


def add_common_args(p, step):
    g = p.add_argument_group("safety / output")
    g.add_argument("--transmit", action="store_true", help="drive the radios (needs --conducted); without it: dry run, no device is opened")
    g.add_argument("--conducted", action="store_true", help="cabled bench (Wilkinson combiner), no antenna, no switch")
    g.add_argument("--out", type=Path, help=f"result folder (default bench/results/latency_{step}_<date>/)")
    g.add_argument("--raw", type=Path, help="scratch folder for raw I/Q windows (not committed)")
    g.add_argument("--reps", type=int, default=50, help="repetitions")
    g.add_argument("--freq", type=float, default=C.CENTER_FREQ)
    return g


def require_conducted(a):
    """Anything that transmits needs --transmit AND --conducted (cable, no antenna): error out otherwise."""
    if a.transmit and not a.conducted:
        raise SystemExit("--transmit needs --conducted: these tools run on the cabled combiner bench only (no antenna, no switch)")


# ---------------------------------------------------------------------------------------------------------------- energy detector
@dataclass(frozen=True)
class Detector:
    """Block power against a threshold above the floor. All times in seconds, at the rate `fs`.
    block_s    window of the coarse decision (a few ms; 0.5 ms for the marker trains)
    thr_db     threshold above the floor
    hold_s     quiet time that ends a burst (and merges a dip shorter than this)
    min_s      shortest run that counts as a burst
    smooth_s   moving average of the sub-block edge refinement (edge = half-level crossing of the forward average, corrected by half the window)"""
    block_s: float = 0.002
    thr_db: float = 12.0
    hold_s: float = 0.003
    min_s: float = 0.005
    smooth_s: float = 1e-4
    fs: float = FS

    @property
    def block(self):
        return max(1, int(round(self.block_s * self.fs)))

    def block_power(self, y):
        """Mean |y|^2 per block (the incomplete last block is dropped)."""
        y = np.asarray(y)
        n = len(y) // self.block
        return (np.abs(y[:n * self.block]) ** 2).reshape(n, self.block).mean(1) if n else np.zeros(0)

    def floor(self, y):
        """Noise floor (power per sample): median of the block powers of a window without a burst."""
        p = self.block_power(y)
        return float(np.median(p)) if len(p) else float("nan")

    def threshold(self, floor):
        return floor * 10 ** (self.thr_db / 10)

    def find(self, y, floor, offset=0):
        """Bursts of window y: list of dicts, sample indices (+offset): run_start / run_end (coarse, block resolution: everything above the
        threshold, e.g. the HackRF carrier leakage before its burst), start / end (burst proper: half-level crossings of the smoothed power),
        level (90th percentile of the smoothed power inside the run, per sample), duration_s."""
        y = np.asarray(y)
        p = self.block_power(y)
        thr = self.threshold(floor)
        on = p > thr
        hold = max(1, int(round(self.hold_s / self.block_s)))
        runs, i, n = [], 0, len(on)
        while i < n:
            if not on[i]:
                i += 1
                continue
            j, quiet = i, 0
            k = i
            while k < n and quiet < hold:
                if on[k]:
                    j, quiet = k, 0
                else:
                    quiet += 1
                k += 1
            runs.append((i, j + 1))
            i = k
        out = []
        m = max(1, int(round(self.smooth_s * self.fs)))
        pw = np.abs(y) ** 2
        fwd = np.convolve(pw, np.ones(m) / m, "full")[m - 1:]      # fwd[i] = mean(pw[i:i + m]) (shorter at the end)
        for b0, b1 in runs:
            s, e = b0 * self.block, b1 * self.block
            if (e - s) / self.fs < self.min_s:
                continue
            lo, hi = max(0, s - self.block), min(len(y), e + self.block)
            seg = fwd[lo:hi]
            level = float(np.percentile(seg, 90))
            mid = 0.5 * (level + floor)
            above = np.flatnonzero(seg >= mid)
            if not len(above):
                continue
            a0, a1 = int(above[0]), int(above[-1])
            start = lo + a0 + m / 2.0                                  # forward average reaches half level m/2 before the step
            end = lo + a1 + m / 2.0 + 1                                # falling edge: last index still above half level, + m/2
            out.append({"run_start": s + offset, "run_end": e + offset, "start": start + offset, "end": end + offset, "level": level,
                        "duration_s": (end - start) / self.fs, "run_start_s": (s + offset) / self.fs, "start_s": (start + offset) / self.fs,
                        "end_s": (end + offset) / self.fs})
        return out


class StreamDetector:
    """The same decision made block by block for a responder: push(block power) -> None, 'rise' or 'fall' ('fall' after hold_s of quiet)."""

    def __init__(self, det, floor):
        self.thr, self.hold = det.threshold(floor), max(1, int(round(det.hold_s / det.block_s)))
        self.on, self.quiet = False, 0

    def push(self, p):
        if p > self.thr:
            self.quiet = 0
            if not self.on:
                self.on = True
                return "rise"
            return None
        if self.on:
            self.quiet += 1
            if self.quiet >= self.hold:
                self.on, self.quiet = False, 0
                return "fall"
        return None


def db(x):
    return 10 * np.log10(np.maximum(x, 1e-30))


# ---------------------------------------------------------------------------------------------------------------- burst builders
def ramp_envelope(n, ramp):
    env = np.ones(n)
    r = min(ramp, n // 2)
    if r:
        w = 0.5 - 0.5 * np.cos(np.pi * (np.arange(r) + 0.5) / r)
        env[:r], env[-r:] = w, w[::-1]
    return env


def tone_burst(dur_s, rms_dbfs, tone_hz=CW_OFF, ramp_s=1e-4, fs=FS):
    """Constant-envelope tone burst with raised-cosine ramps (RMS level over the flat part). Conducted use only (no callsign)."""
    n = int(round(dur_s * fs))
    t = np.arange(n) / fs
    return (10 ** (rms_dbfs / 20) * ramp_envelope(n, int(round(ramp_s * fs))) * np.exp(2j * np.pi * tone_hz * t)).astype(np.complex64)


def marker_train(total_s, rms_dbfs, mark_s=0.002, gap_s=(0.002, 0.006), seed=7, tone_hz=CW_OFF, fs=FS):
    """Train of short tone markers with seeded random gaps: (samples, starts (sample index of each marker), mark_n). The gap pattern is
    aperiodic, so the intervals between any few consecutive markers identify their position in the train (see match_markers)."""
    rng = np.random.default_rng(seed)
    mn, total = int(round(mark_s * fs)), int(round(total_s * fs))
    one = tone_burst(mark_s, rms_dbfs, tone_hz, 5e-5, fs)
    x = np.zeros(total + mn, np.complex64)
    starts, pos = [], 0
    while pos + mn <= total:
        starts.append(pos)
        x[pos:pos + mn] = one                                  # every marker starts at phase 0 (only the power matters)
        pos += mn + int(round(rng.uniform(*gap_s) * fs))
    return x[:total], np.array(starts), mn


def match_markers(det_starts, starts, tol_s=0.0007, fs=FS, min_markers=4):
    """Which markers of the known train did a receiver (own clock) see? det_starts: marker start indices detected in its stream (the first one
    may be cut: pass only complete markers). Returns (k of the first detected marker, residual in s) matching the interval pattern, or None when
    there is no unique match within tol_s per interval."""
    d = np.diff(np.asarray(det_starts, float)) / fs
    k_iv = np.diff(np.asarray(starts, float)) / fs
    m = len(d)
    if m + 1 < min_markers or m > len(k_iv):
        return None
    best = []
    for k in range(0, len(k_iv) - m + 1):
        err = np.abs(k_iv[k:k + m] - d).max()
        if err <= tol_s:
            best.append((err, k))
    if len(best) != 1:
        return None
    return best[0][1], best[0][0]


def echo_burst(callsign="OE3TEC", nbytes=60, rms_dbfs=-12.0, seq=0):
    """Frame v1 burst at the base mode and the lowest symbol rate (as analysis.two_station_loop turn-around), callsign in the header.
    Only its energy is looked at here; nothing is decoded."""
    from modem.olla import design_options
    hdr = V1.Header(source=callsign, dest=V1.callsign_hash(callsign), seq=seq)
    base = min((o for o in design_options() if o.mode == 0), key=lambda o: o.symbol_rate)
    x, _ = V1.build_burst(hdr, V1.test_payload(seq, nbytes), base.mode, base.symbol_rate, rms_dbfs)
    return np.asarray(x, np.complex64)


def to_cf32(path, x):
    np.asarray(x, np.complex64).tofile(path)


# ---------------------------------------------------------------------------------------------------------------- levels
def lime_table_dbm(gain):
    rows = sorted((r["gain"], r["lime_dbm"]) for r in json.loads((REPO / "bench" / "operating_point.json").read_text())["rows"]
                  if r["modulation"] == "qpsk")
    g, p = zip(*rows)
    return float(np.interp(gain, g, p))


def port_levels(lime_dbm=None, hackrf_dbm=None):
    """dBm at every port of the Wilkinson bench for the two transmitters (None: that station does not transmit)."""
    out = {}
    if lime_dbm is not None:
        out["lime_tx_port_dbm"] = lime_dbm
        out["at_hackrf_input_dbm"] = lime_dbm - LOSS_HACKRF_TO_LIME_TX
        out["at_lime_rx_own_dbm"] = lime_dbm - LOSS_LIME_COUPLING_DB
        out["hackrf_input_margin_db"] = HACKRF_INPUT_LIMIT_DBM - out["at_hackrf_input_dbm"]
    if hackrf_dbm is not None:
        out["hackrf_tx_port_dbm"] = hackrf_dbm
        out["at_lime_rx_from_hackrf_dbm"] = hackrf_dbm - LOSS_HACKRF_TO_LIME_RX
    return out


def pick_hackrf_rx(level_dbm, max_rms_dbfs=LADDER_MAX_RMS_DBFS):
    """Most sensitive HackRF RX gain pair (C4 table) that keeps a burst of `level_dbm` (RMS) at most `max_rms_dbfs` (default -16 dBFS, i.e.
    the 64-QAM peak 8.7 dB below full scale): (name, k, floor_dbm, rms_dbfs) or None when even 16/16 is too hot."""
    best = None
    for name, (k, floor) in HACKRF_RX_K.items():
        rms = level_dbm - k
        if rms <= max_rms_dbfs and (best is None or floor < best[2]):
            best = (name, k, floor, rms)
    return best


# ---------------------------------------------------------------------------------------------------------------- hardware set-up
def station_settings(lime_dbm, hackrf_dbm, hackrf_amp=False, hackrf_max_vga=30.0):
    """(lime settings, hackrf settings) from the operating-point tables, with the conducted limits of analysis.two_station_loop.hw_settings."""
    from analysis import two_station_loop as TL
    ns = argparse.Namespace(lime_dbm=lime_dbm, hackrf_dbm=hackrf_dbm, hackrf_amp=hackrf_amp, hackrf_max_vga=hackrf_max_vga)
    return TL.hw_settings(ns)


def build_pair(a, lime_s, hrf_s, lime_rx_gain=50.0, hackrf_rx="32/20", data_from="a"):
    """Lime (LimeStation: TX + RX streams, no switch) and HackRF (HackRfStation) in a StationPair, started. Gains are lowest at open (LimeTx,
    HackRfTx). The caller closes with pair.close() (stop, mute, close both) in a finally block."""
    from sounder import two_station as TS
    lna, vga = (float(v) for v in hackrf_rx.split("/"))
    lime = TS.LimeStation(lime_s["gain"], lime_s["rms_dbfs"], lime_rx_gain, freq=a.freq)
    hrf = None
    try:
        hrf = TS.HackRfStation(hrf_s["vga"], hrf_s["amp"], hrf_s["rms_dbfs"], {"LNA": lna, "VGA": vga, "AMP": 0.0}, freq=a.freq)
        pair = TS.StationPair(lime, hrf, data_from, build_rms=lime_s["rms_dbfs"])
        pair.start()
    except BaseException:
        if hrf is not None:
            hrf.close()
        try:
            lime.mute()
        except Exception:  # noqa: BLE001
            pass
        lime.close()
        raise
    return pair


def station_floor(station, det, seconds=0.6):
    """Noise floor (power per sample) of a station's RX with nothing transmitting."""
    n0 = station.now()
    station.wait(n0 + int(seconds * FS))
    n1 = station.now()
    y = station.rx(n0, n1)
    station.release(n1)
    return det.floor(y)


def asdict_det(det):
    return asdict(det)
