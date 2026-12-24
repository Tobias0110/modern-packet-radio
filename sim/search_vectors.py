# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Test vectors for the C++ port of burst search v2 (task 0039 item 5, docs/cpp-handoff.md section "Burst search v2").
    python3 sim/search_vectors.py [--out sim/vectors/search] [--set plain|kaiser|both]
Two sets (task 0047): plain = TX pulse F.PLAIN (plain RRC, the reference of the earlier vectors), in --out; kaiser = TX default
F.Shaping() (RRC with Kaiser window beta 6, ADR 0024 addendum), in the subfolder --out/kaiser. Same seeds, bursts and noise.
Per case NAME: NAME.cf32 (interleaved float32 I/Q, little endian, 226.4 kS/s, the input of analysis.rx_v1_search.detect) and NAME.json
(what the input contains, and the output of detect() with default options: candidates with cells n0 / cfo_hz / rho, edge, stage; plus
the power edges of window_edges on the decimated stream). Fixed seeds. Burst = frame v1 header-only (ACK) burst at the base rate
(8832 samples, 39 ms), unit noise power per sample, burst scaled to the SNR over 34 kHz.
tests/test_search_vectors.py regenerates everything with `build()` and compares it with the files."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from analysis import rx_v1_search as V  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

OUT = REPO / "sim" / "vectors" / "search"
SETS = {"plain": (F.PLAIN, ""), "kaiser": (F.Shaping(), "kaiser")}     # set: (shaping, subfolder of the output folder)
# name: (seed, n_samples, [(start sample, cfo_hz, snr_db over 34 kHz, seq), ...])
CASES = {
    "clean": (20261101, 18000, [(6000, 800.0, 20.0, 11)]),
    "noise_only": (20261107, 12000, []),
    "two_bursts": (20261103, 27000, [(6000, 1500.0, 15.0, 12), (17832, -2500.0, 12.0, 13)]),     # 3000 samples (13 ms) between them
    "cfo_pos13k": (20261104, 18000, [(6000, 12900.0, 15.0, 14)]),
    "low_snr": (20261105, 18000, [(6000, -4000.0, 3.0, 15)]),
}


def burst(seq, shaping):
    h = F.Header(type=F.TYPE_ACK, source=F.CALLSIGN, dest=F.BROADCAST, seq=seq)
    s, _ = F.build_burst(h, None, None, F.BASE_RATE, None, 4, shaping=shaping)
    return s / np.sqrt(np.mean(np.abs(s) ** 2))


def make_input(name, shaping):
    seed, n, bursts = CASES[name]
    rng = np.random.default_rng(seed)
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    for at, cfo, snr, seq in bursts:
        s = burst(seq, shaping) * np.sqrt(10 ** (snr / 10) * 34e3 / F.FS)
        x[at:at + len(s)] += s * np.exp(2j * np.pi * cfo * np.arange(len(s)) / F.FS)
    return x.astype(np.complex64)


def build(name, shaping=F.PLAIN):
    """Returns (input complex64, json dict). The detector runs on the complex128 version of the stored float32 input."""
    x = make_input(name, shaping)
    y = x.astype(np.complex128)
    z = V.decimate(y)
    edges = V.window_edges(z)
    cands = V.detect(y)
    seed, n, bursts = CASES[name]
    js = {"fs": F.FS, "n_samples": n, "format": "interleaved float32 I/Q, little endian, <name>.cf32", "seed": seed,
          "noise": "complex Gaussian, unit power per sample",
          "bursts": [{"start_sample": at, "cfo_hz": cfo, "snr_db": snr, "seq": seq, "length": 8832,
                      "true_n0": at + V.RRC_DELAY} for at, cfo, snr, seq in bursts],
          "shaping": "plain RRC (F.PLAIN)" if shaping == F.PLAIN else f"F.Shaping(): RRC alpha 0.2 span 16, Kaiser window beta {F.KAISER_BETA:g}, unit energy",
          "burst": "frame v1 ACK burst at the base rate (build_burst(header, None, None, BASE_RATE, None, 4, shaping=<shaping>)), scaled to unit RMS then "
                   "sqrt(10^(snr/10) * 34e3 / 226400); n0 of preamble symbol 0 = start + 256",
          "options": "default (ratio 1.15, win_ms 8, coh_threshold 0.3, top_k 2, nfft 128, n_fine 3, rank_after 2048, rank_before 1024, no progressive)",
          "decimated_length": int(len(z)), "edges": [int(e) for e in edges],
          "candidates": [{"edge": int(c["edge"]), "stage": c["stage"],
                          "cells": [{"n0": int(q["n0"]), "cfo_hz": float(q["cfo_hz"]), "rho": float(q["rho"])} for q in c["cells"]]}
                         for c in cands]}
    return x, js


def write(out=OUT, which="both"):
    for key, (shaping, sub) in SETS.items():
        if which in (key, "both"):
            write_set(out / sub, shaping)


def write_set(out, shaping):
    out.mkdir(parents=True, exist_ok=True)
    for name in CASES:
        x, js = build(name, shaping)
        x.tofile(out / f"{name}.cf32")
        (out / f"{name}.json").write_text(json.dumps(js, indent=1) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--set", choices=["plain", "kaiser", "both"], default="both")
    a = ap.parse_args()
    write(a.out, a.set)
