# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Test vectors of the proposed channel-select filter (task 0027 item 5, analysis.channel_filter) for the C++ chat.
    python3 sim/channel_filter_vectors.py [--set plain|kaiser|both]   writes sim/vectors/channel_filter/ (plain RRC burst, F.PLAIN) and
    sim/vectors/channel_filter/kaiser/ (burst with the TX default F.Shaping(), Kaiser beta 6; task 0047), each with: taps.f64 (125 real taps, float64), taps.txt
    (the same as text), input.cf32 (20 000 complex samples at 226.4 kS/s: a 28.3 ksym/s v1 burst at 0 Hz plus a CW at +30 kHz,
    40 dB above it, plus noise; fixed seed), output.cf32 (analysis.channel_filter.apply, "same" alignment: output[n] = sum_k
    h[k] x[n + 62 - k], zero outside the input), vectors.json (fs, design parameters, measured passband ripple and stopband, the
    in-band / CW power before and after)."""
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from analysis import channel_filter as CF  # noqa: E402
from modem import fec  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

OUT = REPO / "sim" / "vectors" / "channel_filter"
SETS = {"plain": (F.PLAIN, ""), "kaiser": (F.Shaping(), "kaiser")}     # set: (shaping, subfolder of the output folder)
N, SEED = 20000, 20261027


def build(shaping=F.PLAIN):
    rng = np.random.default_rng(SEED)
    h = CF.taps()
    hd = F.Header(type=F.TYPE_DATA, source=F.CALLSIGN, dest=F.BROADCAST, seq=7)
    s, _ = F.build_burst(hd, F.test_payload(7, 50), fec.mode("16-QAM 3/4")["id"], F.PAYLOAD_RATES[0], None, 4, shaping=shaping)
    x = np.zeros(N, complex)
    m = min(len(s), N - 2000)
    x[1000:1000 + m] = s[:m] / np.sqrt(np.mean(np.abs(s) ** 2))
    x += 100.0 * np.exp(2j * np.pi * 30e3 / F.FS * np.arange(N)) + 0.01 * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
    x = x.astype(np.complex64)
    y = CF.apply(x.astype(complex), h).astype(np.complex64)
    f, g = CF.response(h)
    tone = lambda v: float(np.abs(np.vdot(np.exp(2j * np.pi * 30e3 / F.FS * np.arange(N)), v)) / N)   # noqa: E731
    meta = {"fs": F.FS, "taps": len(h), "pass_hz": CF.PASS_HZ, "stop_hz": CF.STOP_HZ, "att_db": CF.ATT_DB, "window": "kaiser",
            "passband_ripple_db": float(g[f <= CF.PASS_HZ].max() - g[f <= CF.PASS_HZ].min()), "stopband_db": float(-g[f >= CF.STOP_HZ].max()),
            "gain_db_at": {str(int(k)): float(g[np.searchsorted(f, k)]) for k in (17e3, 20e3, 21e3, 22.5e3, 25e3, 30e3)},
            "cw_amplitude_in": tone(x), "cw_amplitude_out": tone(y), "alignment": "same (centred, output[n] = sum_k h[k] x[n + 62 - k])",
            "input": "complex64 interleaved I/Q, 20000 samples", "seed": SEED,
            "shaping": "plain RRC (F.PLAIN)" if shaping == F.PLAIN else f"F.Shaping(): RRC alpha 0.2 span 16, Kaiser window beta {F.KAISER_BETA:g}, unit energy"}
    return h, x, y, meta


def main(which="both", out=OUT):
    for key, (shaping, sub) in SETS.items():
        if which in (key, "both"):
            write_set(out / sub, shaping)


def write_set(out, shaping):
    out.mkdir(parents=True, exist_ok=True)
    h, x, y, meta = build(shaping)
    h.astype(np.float64).tofile(out / "taps.f64")
    (out / "taps.txt").write_text("\n".join(f"{v:.17e}" for v in h) + "\n")
    x.tofile(out / "input.cf32")
    y.tofile(out / "output.cf32")
    (out / "vectors.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps({k: meta[k] for k in ("taps", "passband_ripple_db", "stopband_db", "cw_amplitude_in", "cw_amplitude_out")}))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--set", choices=["plain", "kaiser", "both"], default="both")
    main(ap.parse_args().set)
