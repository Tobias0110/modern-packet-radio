# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""RX-only recorder for the sounder signal with an RTL-SDR or HackRF (task 0002); no TX is ever configured.

    python3 -m analysis.record --duration 60                          RTL-SDR, 144.925 MHz, 250 kS/s, gain 20.7 dB
    python3 -m analysis.record --device hackrf --gain 30 --duration 60
    python3 -m analysis.record --rate 1.024e6 --format cu8 --ppm 20 --gps track.gpx

The receiver is tuned to --freq + --offset (default +75 kHz) so the DC spike stays away from the 34 kHz channel; the
signal then sits at -offset in the recording (sounder:signal_offset_hz). Manual gain only. Writes <out>.cf32 (or raw
.cu8) and <out>.sigmf-meta (recordings/rec_<device>_<UTC> by default). --gps FILE is stored as a path only.
The GPS tracker datagrams (task 0015) are logged by default on UDP port 5005 (task 0022; --gps-udp PORT another port, --no-gps
off): tools/gps/gps_log.py runs for the duration of the recording, waits up to 5 s for the tracker at the start (30 s more when it
has no fix yet; a missing tracker only gives a warning) and writes <out>.gps.jsonl; its name and summary (fixes, gaps, clock
offset, warning) go into the metadata as sounder:gps.
When analysis/rx_calibration.json (task 0014 part 1; rx_calibration_<device>.json for the RTL-SDR) exists, the metadata gets
sounder:calibration {file, key, offset_db, dbm_per_dbfs, measured} for the recorded gain setting, or a note that it is not calibrated.
"""
import argparse
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C
from sounder.sigmf import utc_now, write_meta
from sounder.soapy import open_device, rx_dc_state

from . import gps, rx_calibration

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools" / "gps"))
DRIVERS = {"rtlsdr": "rtlsdr", "hackrf": "hackrf"}
# Default frequency correction per receiver, ppm (task 0016): the RTL-SDR (no TCXO) reads +30.2 ppm against the Lime,
# which is the transmitter on air (+29.2 against the FSU), so 30 leaves about -100 Hz at 144.9 MHz; the HackRF has a TCXO.
DEFAULT_PPM = {"rtlsdr": 30.0, "hackrf": 0.0}


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="python -m analysis.record", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--freq", type=float, default=C.CENTER_FREQ, help="signal centre frequency, Hz")
    p.add_argument("--offset", type=float, default=75e3, help="receiver tuned to freq + offset")
    p.add_argument("--rate", type=float, default=250e3, help="sample rate after decimation (250e3 or 1.024e6)")
    p.add_argument("--gain", type=float, default=20.7, help="overall gain, dB (manual, no AGC)")
    p.add_argument("--ppm", type=float, default=None,
                   help="frequency correction, ppm (default: 30 for the RTL-SDR, 0 for the HackRF; 0 disables)")
    p.add_argument("--duration", type=float, default=60.0, help="seconds")
    p.add_argument("--device", choices=list(DRIVERS), default="rtlsdr")
    p.add_argument("--out", type=Path, help="output base path without extension")
    p.add_argument("--format", choices=["cf32", "cu8"], default="cf32")
    p.add_argument("--gps", help="GPS/speed log, stored as a path in the metadata only")
    p.add_argument("--gps-udp", type=int, metavar="PORT",
                   help=f"UDP port of the GPS tracker datagrams, logged to <out>.gps.jsonl (default {gps.DEFAULT_PORT})")
    p.add_argument("--no-gps", action="store_true", help="do not log GPS tracker datagrams")
    p.add_argument("--gain-elements", help="per-element gains instead of --gain, e.g. LNA=16,VGA=20 (HackRF) or TUNER=29.7")
    p.add_argument("--amp", action="store_true", help="HackRF: enable the 14 dB RF amplifier (off by default, also with --gain)")
    a = p.parse_args(argv)
    if a.no_gps and a.gps_udp is not None:
        p.error("--no-gps and --gps-udp exclude each other")
    if a.ppm is None:
        a.ppm = DEFAULT_PPM[a.device]
    return a


# Lowest device rate per receiver: the HackRF offers 1 MS/s, but below 2 MS/s noise outside its baseband filter aliases into the
# channel (task 0020: noise in 34 kHz 3-5 dB higher at 1 MS/s than at 2 MS/s, same gains)
MIN_DEVICE_RATE = {"hackrf": 2e6}
# The HackRF driver lists whole-MHz points (1-20 MS/s) but sets any rate in between exactly (fractional clock divider; 2.0376 MS/s
# read back exactly, 2026-10-31): treat its list as one continuous range
CONTINUOUS_RATE = {"hackrf"}


def pick_rate(ranges, rate, min_rate=0.0):
    """Lowest device rate that is an integer multiple of `rate`, at least `min_rate` and inside a supported range: (device rate,
    factor)."""
    lo = max(min(r.minimum() for r in ranges), min_rate)
    k = max(1, math.ceil(lo / rate - 1e-9))
    for _ in range(64):
        if any(r.minimum() - 1e-6 <= k * rate <= r.maximum() + 1e-6 for r in ranges):
            return k * rate, k
        k += 1
    raise SystemExit(f"no supported device rate that is an integer multiple of {rate:g} S/s")


CLIP = 0.99  # |I| or |Q| at or above this (full scale 1) counts as clipped; 8-bit receivers reach about 0.992


class Decimator:
    """Stateful FIR decimator: the same output as lfilter(taps, 1, x, zi) followed by keeping every decim-th sample (phase carried over
    chunks), but polyphase (scipy upfirdn computes only the kept samples): about 8 % instead of 85 % of one core for the HackRF at
    2.0376 MS/s -> 226.4 kS/s. Bench 2026-11-04 (task 0053 item 2d): with lfilter in the read loop and the Lime transmitter running in a
    second process the HackRF lost samples without any overflow report (65 % header and 38 % payload decode instead of 100 %).
    Even at 8 % a few bursts were still lost under that load; bench.latency_ladder therefore records at the device rate and decimates afterwards.
    sounder.two_station._Decimator uses the same filter with a different output alignment; it is not reused here so that the samples of
    analysis.record stay identical to the earlier recordings (tests/test_record_decimator.py)."""

    def __init__(self, taps, decim):
        self.h, self.d = np.asarray(taps, float), int(decim)
        self.hist = np.zeros(len(self.h) - 1 + self.d, np.complex128)   # history: L - 1 for the filter + d for the phase alignment
        self.phase = 0                                                     # index in the next chunk of the next kept sample

    def __call__(self, x):
        from scipy.signal import upfirdn
        x = np.asarray(x)
        n = len(x)
        H = len(self.hist)
        buf = np.concatenate([self.hist, x.astype(np.complex128)])
        count = 0 if n <= self.phase else (n - self.phase + self.d - 1) // self.d
        o = (self.phase + H) % self.d
        m0 = (self.phase + H - o) // self.d
        y = upfirdn(self.h, buf[o:], 1, self.d)[m0:m0 + count] if count else np.zeros(0, np.complex128)
        self.phase = (self.phase - n) % self.d
        self.hist = buf[-H:]
        return y.astype(np.complex64)


def stream_to_file(dev, st, n, fmt, decim, path, soapy, chunk=1 << 18):
    """Stream n device samples to `path` in chunks (no whole-run buffer: a laptop can record for minutes). CF32 with
    decim > 1: anti-alias FIR with carried state, every decim-th sample kept. Returns level figures of the input."""
    from scipy.signal import firwin
    from .listen import stream_chunks
    dec = Decimator(firwin(24 * decim + 1, 0.8 / decim), decim) if decim > 1 else None
    stats = {"overflows": 0}
    acc = {"p": 0.0, "peak": 0.0, "clip": 0, "n": 0, "out": 0}
    with open(path, "wb") as fh:
        for buf in stream_chunks(dev, st, n, fmt.upper(), soapy, stats, chunk):
            if fmt == "cu8":
                buf.tofile(fh)
                x = (buf[0::2].astype(np.float32) - 127.5 + 1j * (buf[1::2].astype(np.float32) - 127.5)) / 127.5
                y_len = len(x)
            else:
                x = buf
                if decim > 1:
                    y = dec(x)
                else:
                    y = x
                y.tofile(fh)
                y_len = len(y)
            acc["p"] += float(np.sum(np.abs(x) ** 2))
            acc["peak"] = max(acc["peak"], float(np.max(np.abs(x))) if len(x) else 0.0)
            acc["clip"] += int(np.sum((np.abs(x.real) >= CLIP) | (np.abs(x.imag) >= CLIP)))
            acc["n"] += len(x)
            acc["out"] += y_len
    db = lambda v: float(10 * np.log10(v)) if v > 0 else float("-inf")  # noqa: E731
    return {"rms_dbfs": db(acc["p"] / max(acc["n"], 1)), "peak_dbfs": 2 * db(acc["peak"]) if acc["peak"] else float("-inf"),
            "clip_fraction": acc["clip"] / max(acc["n"], 1), "samples": acc["out"], "overflows": stats["overflows"]}


def main(argv=None):
    a = parse_args(argv)
    import SoapySDR  # imported here so tests can substitute a fake module
    RX = SoapySDR.SOAPY_SDR_RX
    driver = DRIVERS[a.device]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = a.out or REPO / "recordings" / f"rec_{a.device}_{stamp}"
    base.parent.mkdir(parents=True, exist_ok=True)

    gps_log = None
    gps_info = None
    if not a.no_gps:
        port = a.gps_udp if a.gps_udp is not None else gps.DEFAULT_PORT
        gps_log = gps.start_logging(port, base.with_suffix(".gps.jsonl"))   # never raises, never stops the run
        if gps_log is None:
            gps_info = {"file": None, "warning": f"GPS logger not started on port {port}", "fixes": 0}
    try:
        dev = open_device(SoapySDR, {"driver": driver})
    except BaseException:
        if gps_log is not None:
            gps_log.stop()
        raise
    st = None
    try:
        fmt = a.format
        if fmt == "cu8" and "CU8" not in dev.getStreamFormats(RX, 0):
            sys.exit(f"{driver} does not offer CU8: use --format cf32")
        # HackRF: lowest rate is 2 MS/s, so a request below that is recorded at an integer multiple and decimated
        ranges = dev.getSampleRateRange(RX, 0)
        if a.device in CONTINUOUS_RATE:
            lo, hi = min(r.minimum() for r in ranges), max(r.maximum() for r in ranges)
            ranges = [type("Span", (), {"minimum": lambda s: lo, "maximum": lambda s: hi})()]
        dev_rate, decim = pick_rate(ranges, a.rate, MIN_DEVICE_RATE.get(a.device, 0.0))
        if decim > 1 and fmt == "cu8":
            sys.exit("decimation needs --format cf32")
        tuned = a.freq + a.offset
        dev.setSampleRate(RX, 0, dev_rate)
        if abs(dev.getSampleRate(RX, 0) / dev_rate - 1) > 1e-6:
            sys.exit(f"{driver} runs at {dev.getSampleRate(RX, 0):g} S/s instead of {dev_rate:g} S/s")
        dev.setFrequency(RX, 0, tuned)
        if a.ppm:
            dev.setFrequencyCorrection(RX, 0, a.ppm)
        dev.setGainMode(RX, 0, False)  # manual gain, never AGC
        elements = {k.strip(): float(v) for k, v in (kv.split("=") for kv in a.gain_elements.split(","))} if a.gain_elements else {}
        for k, v in elements.items():
            dev.setGain(RX, 0, k, v)
        if not elements:
            dev.setGain(RX, 0, a.gain)
        if a.device == "hackrf" and "AMP" in dev.listGains(RX, 0):
            # the overall gain distribution switches the RF amplifier on above about 40 dB: keep it off unless asked
            # (--amp or AMP=14 in --gain-elements)
            dev.setGain(RX, 0, "AMP", 14.0 if a.amp or elements.get("AMP", 0) > 0 else 0.0)
        gains = {n: dev.getGain(RX, 0, n) for n in dev.listGains(RX, 0)}
        gain = dev.getGain(RX, 0)
        print(f"{a.device}: tuned {dev.getFrequency(RX, 0) / 1e6:.6f} MHz, device rate {dev.getSampleRate(RX, 0):g} S/s, "
              f"decimation {decim}, gain set {gain:.1f} dB {gains}, ppm {a.ppm:g}")
        st = dev.setupStream(RX, SoapySDR.SOAPY_SDR_CU8 if fmt == "cu8" else SoapySDR.SOAPY_SDR_CF32, [0])
        n = int(round(a.duration * a.rate)) * decim
        start = utc_now()
        data = base.with_suffix(f".{fmt}")
        try:
            lev = stream_to_file(dev, st, n, fmt, decim, data, SoapySDR, chunk=max(int(dev_rate // 4), 4096))
        finally:
            if gps_log is not None:
                gps_info, gps_log = gps_log.stop(), None
        over = lev["overflows"]
        info = {"hardware_info": {str(k): str(v) for k, v in dict(dev.getHardwareInfo()).items()},
                "driver_key": dev.getDriverKey(), "hardware_key": dev.getHardwareKey(),
                "device_rate": dev.getSampleRate(RX, 0), "frequency": dev.getFrequency(RX, 0), "rx_dc": rx_dc_state(dev, RX)}
    finally:
        if gps_log is not None:  # an error before the stream ended
            gps_log.stop()
        if st is not None:
            dev.closeStream(st)
        if hasattr(dev, "close"):  # older SoapySDR bindings only release the device on garbage collection
            dev.close()
        del dev

    rms, peak, clip = lev["rms_dbfs"], lev["peak_dbfs"], lev["clip_fraction"]
    print(f"RX {lev['samples'] / a.rate:.1f} s, RMS {rms:.1f} dBFS, peak {peak:.1f} dBFS, clipped {clip:.2e} of the "
          f"samples{' (lower the gain)' if clip > 1e-5 else ''}, overflows {over}")

    if gps_info:
        print(f"GPS log: {gps_info.get('fixes', 0)} fixes, {gps_info.get('gaps', 0)} gaps, clock offset "
              f"{gps_info.get('offset_s')} s" + (f"; WARNING: {gps_info['warning']}" if gps_info.get("warning") else ""))
        if gps_info.get("warning"):
            print("WARNING:", gps_info["warning"], file=sys.stderr)
    params = {"device": a.device, "driver": driver, **info, "gain_db": gain, "gain_elements": gains,
              "ppm": a.ppm, "agc": False, "decimation": decim, "signal_offset_hz": -a.offset,
              "nominal_offset_hz": -a.offset, "rx_offset_hz": a.offset, "overflows": over,
              "rx_level": {"rms_dbfs": rms, "peak_dbfs": peak, "clip_fraction": clip}, "duration_s": lev["samples"] / a.rate,
              "format": fmt, "gps_file": a.gps, **({"gps": gps_info} if gps_info else {})}
    cal = rx_calibration.lookup(a.device, gains, a.freq, a.rate)  # analysis/rx_calibration.json, task 0014 part 1
    if cal is not None:
        params["calibration"] = cal
        print("calibration:", cal.get("note") or (f"{cal['key']}: offset_db {cal['offset_db']:.2f} (dBm = power_db + offset_db)"
                                                  if cal["offset_db"] is not None else
                                                  f"{cal['key']}: dbm_per_dbfs {cal['dbm_per_dbfs']:.2f} (dBm = band dBFS + dbm_per_dbfs)"))
    meta = base.with_suffix(".sigmf-meta")
    write_meta(meta, sample_rate=a.rate, center_freq=info["frequency"], start_time=start,
               description=f"analysis.record {a.device}", sounder=params, dataset=data.name,
               hw=f"{a.device} ({info['hardware_key']})")
    if fmt == "cu8":  # write_meta labels cf32_le
        import json
        m = json.loads(meta.read_text())
        m["global"]["core:datatype"] = "cu8"
        meta.write_text(json.dumps(m, indent=2) + "\n")
    print(f"wrote {data} and .sigmf-meta")
    return base


if __name__ == "__main__":
    main()
