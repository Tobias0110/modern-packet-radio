# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Check a recording of the sounder waveform frame by frame (task 0004 acceptance; first step towards task 0002).

    python3 -m sounder.rxcheck recording.cf32 [--offset HZ] [--modulation qpsk] [--pilot-spacing 16]

Assumes TX and RX share the sample clock (Lime loopback) and the frequency offset is known within a few hundred Hz:
shift by -offset, RRC matched filter, preamble correlation for frame timing (refined to the best of +-2 samples), residual carrier from the
pilots (phase per pilot, linear fit over the frame), header decode, and the SNR of all known symbols against the
regenerated frame (joint fit of gain and a constant offset at the channel centre, e.g. TX LO leakage; reported as dc_offset_db). Parameters are read from the .sigmf-meta next to the file when present.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from . import common as C
from .frame import decode_header, frame_symbols
from .pulse import rrc


def demodulate(x, fs, offset, cfg, sps=C.SPS):
    """Baseband, matched-filtered samples at sps per symbol; index k*sps + n0 is symbol k for some n0."""
    n = np.arange(len(x))
    y = x * np.exp(-2j * np.pi * offset * n / fs)
    h = rrc(sps=sps)
    return np.convolve(y, h)[len(h) // 2:len(h) // 2 + len(y)]


def find_frames(y, cfg, sps=C.SPS, threshold=0.5):
    """Sample indices of the first preamble symbol of each frame (correlation peaks with the shaped preamble)."""
    ref = np.zeros((C.PREAMBLE_LEN - 1) * sps + 1, complex)
    ref[::sps] = C.PREAMBLE_SYMBOLS  # symbol-spaced correlation on the matched-filter output
    c = np.abs(np.correlate(y, ref, "valid"))
    flen = C.frame_layout(cfg).length * sps
    peaks, i = [], 0
    level = threshold * c.max()
    while i < len(c):
        if c[i] >= level:
            j = i + np.argmax(c[i:i + sps * 4])
            peaks.append(j)
            i = j + flen - 8 * sps
        else:
            i += 1
    return peaks


def check_frame(y, start, cfg, sps=C.SPS):
    lay = C.frame_layout(cfg)
    idx = start + sps * np.arange(lay.length)
    if idx[-1] >= len(y):
        return None
    z = y[idx]
    # constant offset at the channel centre (TX LO leakage reaching the RX): the header and payload symbols are
    # zero-mean, so their mean is a first estimate; refined jointly with the gain once the frame is known
    data = (lay.kind == C.HEADER) | (lay.kind == C.PAYLOAD)
    z = z - z[data].mean()
    pre = lay.positions(C.PREAMBLE)
    g = np.vdot(C.PREAMBLE_SYMBOLS, z[pre]) / np.vdot(C.PREAMBLE_SYMBOLS, C.PREAMBLE_SYMBOLS)
    z = z / g
    # residual carrier: phase of preamble and pilots against their known values, linear fit
    pil = lay.positions(C.PILOT)
    known = frame_symbols(cfg, 0)  # pilots and preamble do not depend on the counter
    pos = np.r_[pre.mean(), pil]
    ph = np.unwrap(np.angle(np.r_[np.vdot(known[pre], z[pre]), z[pil] * known[pil].conj()]))
    a, b = np.polyfit(pos, ph, 1)
    rot = np.exp(1j * (a * np.arange(lay.length) + b))
    z = z / rot
    hdr = decode_header(cfg, z)
    ref = frame_symbols(cfg, hdr["counter"])
    # joint least squares on the raw samples: gain x (known frame with the carrier model) + constant offset
    raw = y[idx]
    A = np.stack([ref * rot, np.ones(lay.length)], 1)
    (gain, dc), *_ = np.linalg.lstsq(A, raw, rcond=None)
    err = raw - A @ np.array([gain, dc])
    snr = np.abs(gain) ** 2 * np.mean(np.abs(ref) ** 2) / np.mean(np.abs(err) ** 2)
    return {"start": int(start), **hdr, "snr_db": float(10 * np.log10(snr)),
            "residual_cfo_hz": float(a * cfg.symbol_rate / (2 * np.pi)),
            "dc_offset_db": float(20 * np.log10(np.abs(dc) / np.abs(gain) + 1e-12))}


def check(x, fs, offset, cfg, sps=C.SPS):
    y = demodulate(x, fs, offset, cfg, sps)
    frames = []
    for s in find_frames(y, cfg, sps):
        # fine timing: the Frank preamble's correlation peak moves with a residual carrier offset
        cand = [r for r in (check_frame(y, s + d, cfg, sps) for d in range(-2, 3) if s + d >= 0) if r]
        if cand:
            frames.append(max(cand, key=lambda r: r["snr_db"]))
    ok = [f for f in frames if f["crc_ok"]]
    counters = [f["counter"] for f in ok]
    return {"frames": len(frames), "crc_ok": len(ok),
            "callsigns": sorted({f["callsign"] for f in ok}),
            "counters_consecutive": bool(counters) and np.all(np.diff(counters) == 1).item(),
            "snr_db_median": float(np.median([f["snr_db"] for f in ok])) if ok else None,
            "residual_cfo_hz_median": float(np.median([f["residual_cfo_hz"] for f in ok])) if ok else None,
            "dc_offset_db_median": float(np.median([f["dc_offset_db"] for f in ok])) if ok else None,
            "per_frame": frames}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--offset", type=float, help="signal offset from the recording centre, Hz")
    p.add_argument("--modulation", choices=list(C.MODULATIONS))
    p.add_argument("--pilot-spacing", type=int, choices=C.PILOT_SPACINGS)
    p.add_argument("--payload-symbols", type=int)
    a = p.parse_args(argv)
    meta_path = a.file.with_suffix(".sigmf-meta")
    g = json.loads(meta_path.read_text())["global"] if meta_path.exists() else {}
    frame = g.get("sounder:frame") or g.get("sounder:tx", {}).get("frame", {})
    cfg = C.FrameConfig(modulation=a.modulation or frame.get("modulation", "qpsk"),
                        pilot_spacing=a.pilot_spacing or frame.get("pilot_spacing", C.PILOT_SPACING),
                        payload_symbols=a.payload_symbols or frame.get("payload_symbols", C.PAYLOAD_SYMBOLS),
                        crc32=frame.get("crc32", False), callsign=frame.get("callsign", C.CALLSIGN))
    # nominal offset (without an injected CFO) so the residual CFO shows what was injected
    offset = a.offset if a.offset is not None else g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0))
    fs = g.get("core:sample_rate", C.SYMBOL_RATE * C.SPS)
    x = np.fromfile(a.file, np.complex64)
    r = check(x, fs, offset, cfg, round(fs / cfg.symbol_rate))
    print(json.dumps({k: v for k, v in r.items() if k != "per_frame"}, indent=1))
    return r


if __name__ == "__main__":
    main()
