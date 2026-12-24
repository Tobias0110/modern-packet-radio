# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Group-delay tolerance of the v1 receiver (planning update 47; draft written by the planning assistant, to be re-run and tested by Claude Code).

A static all-pass channel with a chosen group-delay profile is applied to the transmitted burst stream (before the noise), the burst
stream is decoded by `analysis.rx_v1.receive`. Profiles (u = f / fb, fb = 0.6 x symbol rate = half the occupied bandwidth, GD constant outside):
  par   GD = D u^2        (rise towards the band edges, peak-to-peak D)
  tilt  GD = D u          (linear slope, peak-to-peak 2 D)
  rip   GD = D sin(pi u)  (one ripple cycle over the band, peak-to-peak 2 D)
  const GD = D            (pure delay)
Commands:
  python3 -m analysis.group_delay_0057 sinr   [--rate 28300]       payload SINR at Es/N0 45 dB against D/T (ISI floor)
  python3 -m analysis.group_delay_0057 thr    [--esn0 19.0 --n 300 --seeds 31,41]   payload pass rate near the 64-QAM 5/6 threshold
The loss in dB is read from the pass rate with the local slope of the baseline curve (about 38 percentage points per dB at 19 dB,
64-QAM 5/6, 28.3 ksym/s, 256 B): accuracy about +-0.1 dB.
"""
import argparse
import json

import numpy as np

from sounder import frame_v1 as F

from . import rx_v1, synth_v1

FS = F.FS


class GroupDelay:
    def __init__(self, profile, d_s, fb_hz):
        self.profile, self.d, self.fb = profile, d_s, fb_hz

    def process(self, x):
        n = len(x)
        nfft = 1 << int(np.ceil(np.log2(n + 8192)))
        f = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / FS))
        u = np.clip(f / self.fb, -1.0, 1.0)
        g = {"par": self.d * u ** 2, "tilt": self.d * u, "rip": self.d * np.sin(np.pi * u), "const": self.d + 0 * u}[self.profile]
        ph = -2 * np.pi * np.cumsum(g) * (FS / nfft)
        ph -= ph[np.argmin(np.abs(f))]
        h = np.fft.ifftshift(np.exp(1j * ph))
        return np.fft.ifft(np.fft.fft(x, nfft) * h)[:n]


def run(profile, d_s, mode, rate, esn0, n=8, nbytes=256, seed=3):
    """Returns (headers ok, payloads ok, median payload SINR dB)."""
    bursts = [F.build_burst(F.Header(source="OE3TEC", seq=seed + i), F.test_payload(seed + i, nbytes), mode, rate) for i in range(n)]
    emu = GroupDelay(profile, d_s, 0.6 * rate)          # always present, also for d = 0 (same random draws as the other cases)
    y, _ = synth_v1.recording(bursts, esn0, seed=seed, emu=emu)
    r = [b for b in rx_v1.receive(y) if b["hdr_ok"]]
    pk = [b for b in r if b.get("pay_ok")]
    s = [b["sinr_pay_db"] for b in pk]
    return len(r), len(pk), float(np.median(s)) if s else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("sinr", "thr"))
    ap.add_argument("--rate", type=int, default=28300)
    ap.add_argument("--esn0", type=float, default=19.0)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--seeds", default="31,41")
    ap.add_argument("--mode", default="64-QAM 5/6")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    t_sym = 1.0 / a.rate
    out = {}
    if a.cmd == "sinr":
        for profile in ("par", "tilt", "rip"):
            for dt in (0, 0.1, 0.25, 0.5, 1, 2):
                row = [(m,) + run(profile, dt * t_sym, m, a.rate, 45.0, n=6) for m in ("QPSK 1/2", "64-QAM 5/6")]
                print(a.rate, profile, "D/T=%.2f" % dt, row, flush=True)
                out["%s|%s" % (profile, dt)] = row
    else:
        seeds = [int(s) for s in a.seeds.split(",")]
        for profile, dts in (("par", (1e-6, 0.1, 0.25, 0.5, 1, 2)), ("tilt", (0.1, 0.25, 0.5, 1, 2)), ("rip", (0.1, 0.25, 0.5, 1, 1.5)), ("const", (0.0, 0.5, 1.0))):
            for dt in dts:
                d = dt / FS if profile == "const" else dt * t_sym          # const: dt in samples
                p = [run(profile, d, a.mode, a.rate, a.esn0, n=a.n, seed=s)[1] for s in seeds]
                print(profile, dt, p, "of", a.n, flush=True)
                out["%s|%s" % (profile, dt)] = p
    if a.out:
        json.dump(out, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
