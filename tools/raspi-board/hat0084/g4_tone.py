#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""TX stream files of group 4 of task 0084 / 0087 (runs on the board with numpy, and on the PC in the tests).

    python3 g4_tone.py --dbfs -30 --seconds 3 --out FILE          a complex tone at +OFFSET_HZ (default 10 kHz) at the given level
    python3 g4_tone.py --zeros --seconds 3 --out FILE             all-zero frames

Output: an I2S frame file (docs/hardware/i2s-file-format.md, tools/i2s_file.py) at 150 kS/s, header order "iq", format s32msb.
Assumptions (the same as the RX format of the capture side, to be confirmed by the first tone seen at J2): slot 0 = I, slot 1 = Q, the sample in the
top bits of the 32-bit word (MSB aligned, signed, full scale 2^31); the complex exponential exp(+j 2 pi f t) therefore is a tone ABOVE the chip's TX LO
(a swapped slot phase would put it at -f: the PC driver stops on that, and `--swap-slots` of group4.sh is the remedy).
Level: dBFS = 20 log10 of the peak of the complex exponential (|x| = A, so I and Q each peak at A) relative to full scale; 0 dBFS is I and Q
at +-(2^31 - 1)/2^31 (never clipped). The tone starts at phase 0 and has no ramp; the file length is exactly seconds * rate frames.
"""
import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # tools/ (i2s_file.py)
import i2s_file as F  # noqa: E402

RATE = 150000
OFFSET_HZ = 10e3
A_MAX = (2.0 ** 31 - 1) / 2.0 ** 31


def make_tone(dbfs, seconds, rate=RATE, offset_hz=OFFSET_HZ):
    """Complex samples (peak |x| = 10^(dbfs/20)); refuses a level above 0 dBFS."""
    if not dbfs <= 0.0:
        raise ValueError("level above 0 dBFS: %r" % dbfs)
    n = int(round(seconds * rate))
    t = np.arange(n) / rate
    return min(10 ** (dbfs / 20.0), A_MAX) * np.exp(2j * np.pi * offset_hz * t)


def write_tone_file(path, dbfs, seconds, rate=RATE, offset_hz=OFFSET_HZ, zeros=False):
    n = int(round(seconds * rate))
    iq = np.zeros(n, complex) if zeros else make_tone(dbfs, seconds, rate, offset_hz)
    F.write_frames(path, iq, rate, order="iq", fmt="s32msb")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dbfs", type=float)
    ap.add_argument("--zeros", action="store_true")
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--rate", type=int, default=RATE)
    ap.add_argument("--offset-hz", type=float, default=OFFSET_HZ)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.zeros == (a.dbfs is not None):
        ap.error("give exactly one of --dbfs and --zeros")
    if not 0 < a.seconds <= 10:
        ap.error("--seconds must be in (0, 10]")
    n = write_tone_file(a.out, a.dbfs, a.seconds, a.rate, a.offset_hz, a.zeros)
    print("%d frames %s" % (n, "zeros" if a.zeros else "tone %+.1f Hz at %.1f dBFS" % (a.offset_hz, a.dbfs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
