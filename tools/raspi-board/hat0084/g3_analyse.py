#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Analysis of the group 3 captures of task 0084 (runs on the board with numpy, and on the PC in the tests).

    python3 g3_analyse.py tone FILE [--offset-hz 10000]       one JSON line: tone position and level, image, floor, DC, peak
    python3 g3_analyse.py starts FILE... [--offset-hz 10000]  one JSON line: the phase of every start and the counts

Input: I2S frame files of cpp-spike/src/i2s_rec.cpp (docs/hardware/i2s-file-format.md: 64-byte header, two 32-bit slots per frame).
The complex sample is slot 0 + j slot 1 (channel_order 0) or slot 1 + j slot 0 (channel_order 1), scaled so that full scale is 1.0.
Levels in dBFS: a complex tone of amplitude 1 (full scale on I and Q) is 0 dBFS.
Tone sign and slot phase: the Lime puts a CW tone at f_LO + offset into J1. With I and Q in their slots the tone is at +offset; a one-slot
shift (I and Q swapped) mirrors the spectrum and puts it at -offset. Phase +1 = tone at +offset (the expected order), -1 = at -offset,
0 = undecided (the tone is less than DECIDE_DB above the level at its exact mirror frequency). The image is the level at the exact mirror
frequency of the tone (not the largest line near it: the chip has spurs of about -110 dBFS near +-10 kHz, seen with J1 terminated).
"""
import argparse
import json
import struct
import sys

import numpy as np

HEADER = 64
SKIP_FRAMES = 1024          # the start of a capture (stream start transient, the chip's settling after a retune) is not analysed
SEARCH_HZ = 3000.0          # the tone is searched within +-3 kHz of +-offset (TCXO errors of chip and Lime: about 1 kHz at 430 MHz)
DECIDE_DB = 10.0
NFFT_MAX = 1 << 16


def read_i2s(path):
    with open(path, "rb") as f:
        raw = f.read()
    magic, version, hdr, rate, slot_bits, order, fmt, flags = struct.unpack_from("<IHHIBBBB", raw, 0)
    if magic != 0x46533249:
        raise ValueError(f"{path}: not an I2S frame file")
    w = np.frombuffer(raw[hdr:hdr + (len(raw) - hdr) // 8 * 8], dtype="<i4").reshape(-1, 2).astype(np.float64)
    w /= 2.0 ** 31 if fmt == 0 else 2.0 ** 23
    i, q = (w[:, 0], w[:, 1]) if order == 0 else (w[:, 1], w[:, 0])
    return (i + 1j * q), {"rate": rate, "order": order, "format": fmt, "flags": flags, "frames": len(w)}


def spectrum(x, fs):
    """Power spectrum in dBFS per bin (window-corrected for a tone), the bin width and the frequencies (fftshifted)."""
    n = min(NFFT_MAX, 1 << int(np.floor(np.log2(len(x)))))
    x = x[:n]
    win = np.blackman(n)
    X = np.fft.fftshift(np.fft.fft((x - x.mean()) * win))
    p = np.abs(X) ** 2 / win.sum() ** 2          # a complex tone of amplitude A gives A^2 in its peak bin
    f = np.fft.fftshift(np.fft.fftfreq(n, 1 / fs))
    return 10 * np.log10(p + 1e-30), fs / n, f, win


def tone_metrics(x, fs, offset_hz=10e3):
    n_all = len(x)
    x = x[SKIP_FRAMES:] if len(x) > 4 * SKIP_FRAMES else x
    p, df, f, win = spectrum(x, fs)
    enbw = (win ** 2).sum() / win.sum() ** 2 * len(win)      # bins

    def level_at(k):
        lin = 10 ** (p[max(k - 3, 0):k + 4] / 10)               # the tone's power spread over the window's main lobe
        return float(10 * np.log10(lin.sum() / enbw))

    def peak_bin(center):
        sel = np.abs(f - center) <= SEARCH_HZ
        return int(np.flatnonzero(sel)[np.argmax(p[sel])])

    kp, kn = peak_bin(+offset_hz), peak_bin(-offset_hz)
    k = kp if p[kp] >= p[kn] else kn                            # the tone: the stronger of the two windows
    km = int(np.argmin(np.abs(f + f[k])))                       # its exact mirror frequency (the image of an I/Q imbalance)
    tone_l, img_l = level_at(k), level_at(km)
    sign = (1 if f[k] > 0 else -1) if tone_l - img_l >= DECIDE_DB else 0
    away = (np.abs(np.abs(f) - offset_hz) > 2 * SEARCH_HZ) & (np.abs(f) > 2 * SEARCH_HZ) & (np.abs(f) < 0.4 * fs)
    # dBFS/Hz; the median of the power of complex noise is ln 2 of its mean: + 1.59 dB (board.json of the first group 3 runs lacks it)
    floor = float(np.median(p[away]) - 10 * np.log10(df * enbw) - 10 * np.log10(np.log(2)))
    # the strongest other lines (chip / board spurs): local maxima 15 dB above the median, away from the tone, its mirror and DC
    keep = (np.abs(f - f[k]) > 200) & (np.abs(f - f[km]) > 200) & (np.abs(f) > 200) & (np.abs(f) < 0.45 * fs)
    loc = np.flatnonzero(keep[1:-1] & (p[1:-1] > p[:-2]) & (p[1:-1] >= p[2:]) & (p[1:-1] > np.median(p) + 15)) + 1
    spurs = [[round(float(f[j])), round(level_at(j), 1)] for j in loc[np.argsort(p[loc])[::-1][:5]]]
    return {"phase": sign, "tone_hz": float(f[k]), "tone_dbfs": tone_l, "image_dbfs": img_l, "image_db": tone_l - img_l,
            "level_plus_dbfs": level_at(kp), "level_minus_dbfs": level_at(kn), "floor_dbfs_hz": floor, "spurs": spurs,
            "dc_dbfs": float(20 * np.log10(abs(x.mean()) + 1e-30)), "peak_abs_fs": float(np.max(np.abs(np.r_[x.real, x.imag]))),
            "frames": int(n_all), "frames_analysed": int(len(x))}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("tone", "starts"))
    ap.add_argument("files", nargs="+")
    ap.add_argument("--offset-hz", type=float, default=10e3)
    a = ap.parse_args(argv)
    if a.what == "tone":
        x, h = read_i2s(a.files[0])
        print(json.dumps(tone_metrics(x, h["rate"], a.offset_hz) | {"rate": h["rate"], "flags": h["flags"]}))
        return 0
    phases, rows = [], []
    for fn in a.files:
        try:
            x, h = read_i2s(fn)
            m = tone_metrics(x, h["rate"], a.offset_hz)
            phases.append(m["phase"])
            rows.append([m["phase"], round(m["tone_hz"]), round(m["image_db"], 1)])
        except (ValueError, OSError) as e:
            phases.append(None)
            rows.append([None, str(e)[:80], None])
    out = {"starts": len(a.files), "phase_plus": phases.count(1), "phase_minus": phases.count(-1), "undecided": phases.count(0),
           "unreadable": phases.count(None), "per_start": rows}
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
