# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Test vectors for the C++ port of the impulse blanker and the in-channel retry (task 0026 item 3, docs/cpp-handoff.md).
    python3 sim/blanker_vectors.py [--out sim/vectors/blanker] [--set plain|kaiser|both]
Two sets (task 0047): plain = TX pulse F.PLAIN (plain RRC, the reference of the earlier vectors), in --out; kaiser = TX default
F.Shaping() (RRC with Kaiser window beta 6, ADR 0024 addendum), in --out/kaiser. Decode outputs use the SFO grid of rx_v1.SFO_GRID (default "full").
Writes input.cf32, fir_taps.f32 / block_power.f32 / median.f32 (intermediate values), (interleaved float32 I/Q at 226.4 kS/s, channel at -75 kHz), input.json (what the input contains and the
parameters) and expected.json (outputs of the Python reference: analysis.impulse_blanker and analysis.rx_v1). Fixed seed.
tests/test_blanker_vectors.py regenerates everything with `build()` and compares it with the files."""
import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scipy import ndimage, signal  # noqa: E402

from analysis import impulse_blanker as B, rx_v1, sync  # noqa: E402
from modem import fec  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

SEED = 20261027
LAYOUT = "r226_o-75_n12"
OFFSET = -75e3
N = 100000                  # samples (0.44 s)
# bursts: (first sample, mode, seq, user bytes, SNR in dB over 34 kHz). Burst 1 carries the blanker case (16-QAM), burst 2 the
# in-channel case (QPSK: a hard-decision outlier detector sees impulses best on the outer points).
BURSTS = [(20000, "16-QAM 1/2", 77, 250, 14.0), (45000, "QPSK 1/2", 78, 250, 6.0)]
PULSE_AMP_NOISE, PULSE_AMP_BURST = 100.0, 300.0
PULSES_NOISE = [5000, 9000, 15000]          # sample index of the large sample of a broadband pulse, noise only
PULSES_BURST = [(24000, "burst 1 header"), (29000, "burst 1 payload"), (59000, "burst 2 payload")]
TONE = {"start": 85000, "stop": 89000, "freq_hz": -43.75e3, "amp": 10.0}   # narrow-band step in the side band, must not be detected
OUT = REPO / "sim" / "vectors" / "blanker"
SETS = {"plain": (F.PLAIN, ""), "kaiser": (F.Shaping(), "kaiser")}     # set: (shaping, subfolder of the output folder)


def pulse(amp):
    """One large sample followed by a short decaying tail (flat spectrum): amp * [1, 0.3, 0.15, 0.075, 0.0375, 0.01875]."""
    return amp * np.r_[1.0, 0.3 * 0.5 ** np.arange(5)]


def make_input(shaping):
    """Burst (baseband) shifted to the channel offset; noise, pulses and the tone are added at the device rate."""
    rng = np.random.default_rng(SEED)
    x = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / np.sqrt(2)
    for at, mode, seq, nb, snr in BURSTS:
        h = F.Header(type=F.TYPE_DATA, source=F.CALLSIGN, dest=F.BROADCAST, seq=seq)
        s, _ = F.build_burst(h, F.test_payload(seq, nb), fec.mode(mode)["id"], F.PAYLOAD_RATES[0], None, 4, shaping=shaping)
        s = s / np.sqrt(np.mean(np.abs(s) ** 2)) * np.sqrt(10 ** (snr / 10) * 34e3 / F.FS)
        n = np.arange(at, at + len(s))
        x[at:at + len(s)] += s * np.exp(2j * np.pi * OFFSET * n / F.FS)
    for k in PULSES_NOISE:
        x[k:k + 6] += pulse(PULSE_AMP_NOISE)
    for k, _ in PULSES_BURST:
        x[k:k + 6] += pulse(PULSE_AMP_BURST)
    t = np.arange(TONE["start"], TONE["stop"])
    x[TONE["start"]:TONE["stop"]] += TONE["amp"] * np.exp(2j * np.pi * TONE["freq_hz"] / F.FS * t)
    return x.astype(np.complex64)


def runs(m):
    """Boolean mask -> list of [start, stop) intervals."""
    d = np.diff(np.r_[0, m.astype(np.int8), 0])
    return [[int(a), int(b)] for a, b in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1))]


class _Rec:
    """Records the calls of rx_v1.erased_symbols and rx_v1.outlier_symbols (reference code stays unchanged)."""

    def __init__(self):
        self.erase, self.outl = [], []

    def __enter__(self):
        self.e0, self.o0 = rx_v1.erased_symbols, rx_v1.outlier_symbols

        def er(erase, pos, sps):
            r = self.e0(erase, pos, sps)
            self.erase.append({"kind": "header" if sps == F.BASE_SPS else "payload", "n_symbols": int(len(pos)),
                               "start_pos": float(pos[0]), "erased": np.flatnonzero(r).tolist()})
            return r

        def ou(z, nv, mask, ref, bps):
            r = self.o0(z, nv, mask, ref, bps)
            self.outl.append(np.flatnonzero(r).tolist())
            return r

        rx_v1.erased_symbols, rx_v1.outlier_symbols = er, ou
        return self

    def __exit__(self, *a):
        rx_v1.erased_symbols, rx_v1.outlier_symbols = self.e0, self.o0


def _res(b):
    return {"start_f": float(b["start_f"]), "hdr_ok": bool(b["hdr_ok"]), "seq": b["header"].seq if b["header"] is not None else None,
            "pay_ok": None if b["pay_ok"] is None else bool(b["pay_ok"]), "cw_ok": [bool(c) for c in b.get("cw_ok", [])],
            "bit_errors": b["bit_errors"], "erased_symbols": b.get("erased_symbols", 0), "ic_flagged": b.get("ic_flagged", 0),
            "ic_retry": bool(b.get("ic_retry", False))}


def build(shaping=F.PLAIN):
    """Returns (input complex64, input.json dict, expected.json dict, arrays). arrays (float32, written as .f32 files):
    fir_taps.f32 (the 65 real low-pass taps), block_power.f32 (mean |.|^2 per 9-sample block of the side-band filter output),
    median.f32 (5 ms running median of it, 125 blocks, mode nearest)."""
    x = make_input(shaping)
    p = B.layout_params(B.Params(), LAYOUT)
    xin = x.astype(np.complex128)
    ev, info = B.detect(xin, F.FS, OFFSET, p)
    xa, m = B.apply(xin, ev, "erase")
    y0, _ = sync.to_baseband(xin, F.FS, OFFSET, F.PAYLOAD_RATES[0], 8)
    ya, _ = sync.to_baseband(xa, F.FS, OFFSET, F.PAYLOAD_RATES[0], 8)
    assert len(y0) == len(x)    # same rate: baseband index = input index
    mask = np.zeros(len(ya), bool) if m is None else m
    with _Rec() as r_none:
        none = rx_v1.receive(y0)
    with _Rec() as r_er:
        erase = rx_v1.receive(ya, erase=mask)
    with _Rec() as r_ic:
        icr = rx_v1.receive(y0, inchannel="retry")
    band = info["bands_hz"][1]
    nblk = max(1, int(round(p.block_us * 1e-6 * F.FS)))
    pw = B.band_power(xin, F.FS, tuple(band), nblk)
    nmed = max(3, int(B.MED_MS * 1e-3 * F.FS / nblk)) | 1
    med = ndimage.median_filter(pw, size=nmed, mode="nearest")
    arrays = {"fir_taps": signal.firwin(B.NTAPS, (band[1] - band[0]) / 2, fs=F.FS).astype(np.float32),
              "block_power": pw.astype(np.float32), "median": med.astype(np.float32)}
    inp = {"fs": F.FS, "n_samples": N, "format": "interleaved float32 I/Q, little endian, input.cf32", "channel_offset_hz": OFFSET,
           "layout": LAYOUT, "params": asdict(p), "seed": SEED, "noise": "complex Gaussian, unit power per sample",
           "shaping": "plain RRC (F.PLAIN)" if shaping == F.PLAIN else f"F.Shaping(): RRC alpha 0.2 span 16, Kaiser window beta {F.KAISER_BETA:g}, unit energy",
           "sfo_grid": rx_v1.SFO_GRID,
           "bursts": [{"start_sample": at, "mode": mode, "seq": seq, "payload_bytes": nb, "snr_db": snr, "channel_offset_hz": OFFSET}
                      for at, mode, seq, nb, snr in BURSTS],
           "pulses_noise_only": [{"sample": k, "amp": PULSE_AMP_NOISE} for k in PULSES_NOISE],
           "pulses_in_burst": [{"sample": k, "amp": PULSE_AMP_BURST, "where": w} for k, w in PULSES_BURST],
           "pulse_shape": "amp * [1, 0.3, 0.15, 0.075, 0.0375, 0.01875], added to samples k .. k+5 (real, flat spectrum)",
           "narrow_band_step": TONE | {"note": "tone inside the side band for 4000 samples, after the last burst; must NOT be detected"}}
    exp = {
        "side_band_hz": info["bands_hz"], "n_blocks": int(len(pw)), "median_blocks": int(nmed),
        "floor_p10_of_median": float(np.percentile(med, 10)), "block_samples": max(1, int(round(p.block_us * 1e-6 * F.FS))),
        "events": [[int(a), int(b)] for a, b in ev], "events_dropped_by_limiter": info["events_dropped_by_limiter"],
        "occupied_fraction": info["occupied_fraction"],
        "blank_mask": {"samples": int(mask.sum()), "events": len(ev), "fraction": float(mask.mean())},
        "erase_mask_baseband_intervals": runs(mask), "baseband_length": int(len(ya)),
        "erased_symbols": {"none": r_none.erase, "erase": r_er.erase},
        "decode_no_blanker": [_res(b) for b in none],
        "decode_blank_and_erase": [_res(b) for b in erase],
        "inchannel_retry_without_blanker": {"result": [_res(b) for b in icr], "outlier_data_symbols_per_call": r_ic.outl},
        "constants": {"ERASE_NV": rx_v1.ERASE_NV, "ERASE_SPAN": rx_v1.ERASE_SPAN, "IC_THR": rx_v1.IC_THR, "IC_DILATE": rx_v1.IC_DILATE,
                      "IC_RUN_MAX": rx_v1.IC_RUN_MAX, "IC_MAX_FRAC": rx_v1.IC_MAX_FRAC},
    }
    return xin_f32(x), inp, exp, arrays


def xin_f32(x):
    return np.asarray(x, np.complex64)


def write(out=OUT, which="both"):
    for key, (shaping, sub) in SETS.items():
        if which in (key, "both"):
            write_set(out / sub, shaping)


def write_set(out, shaping):
    out.mkdir(parents=True, exist_ok=True)
    x, inp, exp, arrays = build(shaping)
    for k, v in arrays.items():
        v.tofile(out / f"{k}.f32")
    x.tofile(out / "input.cf32")
    (out / "input.json").write_text(json.dumps(inp, indent=1) + "\n")
    (out / "expected.json").write_text(json.dumps(exp, indent=1) + "\n")
    return x, inp, exp, arrays


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--set", choices=["plain", "kaiser", "both"], default="both")
    a = ap.parse_args()
    write(a.out, a.set)
