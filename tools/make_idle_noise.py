# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Recorded noise at the core rate for the idle benchmark (task 0074 item 4e): tests/data/excerpts/noise_*.cs16 (RTL-SDR, 250 kS/s, the channel 75 kHz below
the centre, empty channel, 0.5 s each) converted to the processing rate 226.4 kS/s with the receiver's own to_baseband (DC removal, shift by the signal offset,
resample), concatenated and written as complex float32 (cpp/tools/idle_bench.cpp --noise-file). The source rate is 250 kS/s, not 226.4: the conversion is
done here (the C++ rate adapters are not ported); the file is NOT committed (1.8 MB per second), make it where it is needed:

    python3 tools/make_idle_noise.py --out /tmp/idle_noise_226k.cf32            # all noise excerpts, 3.5 s
    python3 tools/make_idle_noise.py --out FILE --names noise_rtlsdr_261101_1121,noise_rtlsdr_261101_1306,noise_rtlsdr_261101_1335

Prints the sample count, the mean power and the number of power edges per second that the Python fused front end + window_edges finds in the result (the
joints between excerpts may add an edge of their own).
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tools"))

import make_excerpts as ME  # noqa: E402
from analysis import idle_load_0054 as IL  # noqa: E402
from analysis import rx_v1_search as RS  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

EXCERPTS = os.path.join(REPO, "tests", "data", "excerpts")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--names", default=None, help="comma-separated excerpt names (default: every noise_*)")
    a = ap.parse_args(argv)
    names = a.names.split(",") if a.names else sorted(os.path.basename(p)[:-len(".sigmf-meta")] for p in glob.glob(os.path.join(EXCERPTS, "noise_*.sigmf-meta")))
    parts = []
    info = []
    for n in names:
        g = json.load(open(os.path.join(EXCERPTS, n + ".sigmf-meta")))["global"]
        x = ME.read_samples(os.path.join(EXCERPTS, n + ".cs16"), g)
        y = ME.to_baseband(x, g["core:sample_rate"], g["excerpt:signal_offset_hz"]).astype(np.complex64)
        parts.append(y)
        info.append({"name": n, "samples_in": len(x), "rate_in": g["core:sample_rate"], "offset_hz": g["excerpt:signal_offset_hz"], "samples_out": len(y)})
    y = np.concatenate(parts)
    y.astype("<c8").tofile(a.out)
    z = IL.FRONT_ENDS["fused"](y.astype(complex))
    edges = RS.window_edges(z)
    sec = len(y) / F.FS
    print(json.dumps({"out": a.out, "rate_out": F.FS, "samples": len(y), "seconds": round(sec, 3), "mean_power": float(np.mean(np.abs(y) ** 2)), "python_power_edges": len(edges),
                      "python_power_edges_per_s": round(len(edges) / sec, 2), "excerpts": info}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
