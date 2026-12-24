# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Synthetic I2S frame file for the dry run of the stage-B bench chain (task 0075 item 4c): complex white noise plus one v1 burst (the Python TX path,
sounder.frame_v1.build_burst) at the DEVICE rate: the burst is made at 226.4 kS/s, brought to the device rate by the TX rate adapter model
(analysis/rate_adapter_0063.py), the noise is added at the device rate, the result is quantised to the words of the file format (tools/i2s_file.py).

    python3 tools/make_stageb_synth.py --rate 150000 --out /tmp/x/synth150.i2sf [--seconds 2.0] [--burst-at 0.8] [--snr-db 20] [--no-burst] [--seed 1]
    (rates 192000, 150000, 200000; the file name is yours, nothing is committed)

Prints one JSON line: the burst start / end in seconds at the device rate (adapter delay included) and the noise and burst RMS (full scale 1.0).
"""
import argparse
import json
import os
import sys

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tools"))

import i2s_file as IF  # noqa: E402
from analysis import rate_adapter_0063 as RA  # noqa: E402


def synth(rate_hz, seconds=2.0, burst_at=0.8, snr_db=20.0, burst=True, seed=1, noise_rms=0.01, nbytes=120, mode="16-QAM 3/4"):
    """Returns (complex samples at rate_hz, info). SNR = burst mean power in its duration over the noise power in the whole device band."""
    from sounder import frame_v1 as F
    rt = RA.Rates(rate_hz, fc_hz={192000: 58e3, 150000: 52e3, 200000: 52e3}.get(rate_hz))   # the cut-offs of cpp/src/dsp/rate_adapter.h
    rng = np.random.default_rng(seed)
    n_dev = int(round(seconds * rate_hz))
    n_dev -= n_dev % rt.m_rx   # a multiple of M so that the RX adapter gives exactly n L / M samples
    x = np.zeros(n_dev, complex)
    info = {"rate_hz": rate_hz, "samples": n_dev, "noise_rms": noise_rms}
    if burst:
        b, binfo = F.build_burst(F.Header(source="OE3TEC", seq=3), F.test_payload(3, nbytes), mode, 28300)
        n_core = int(np.ceil((len(b) + int(0.02 * RA.FS_CORE)) / rt.l_rx)) * rt.l_rx       # core-rate input, multiple of L_rx for the TX adapter
        core = np.zeros(n_core, complex)
        core[:len(b)] = b
        dev = RA.adapter(core, "tx", rt=rt)
        delay = RA.delay_s("tx", rt=rt)
        p_burst = np.mean(np.abs(b) ** 2)
        amp = noise_rms * np.sqrt(2) * 10 ** (snr_db / 20) / np.sqrt(p_burst) 
        start = int(round(burst_at * rate_hz))
        m = min(len(dev), n_dev - start)
        x[start:start + m] = amp * dev[:m]
        info.update(burst_start_s=burst_at + delay, burst_end_s=burst_at + delay + len(b) / RA.FS_CORE, burst_samples_core=len(b), mode=mode)
    x += noise_rms * (rng.standard_normal(n_dev) + 1j * rng.standard_normal(n_dev))
    return x, info


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rate", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--burst-at", type=float, default=0.8)
    ap.add_argument("--snr-db", type=float, default=20.0)
    ap.add_argument("--no-burst", action="store_true")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--order", choices=["iq", "qi"], default="iq")
    ap.add_argument("--fmt", choices=["s32msb", "s24low"], default="s32msb")
    a = ap.parse_args(argv)
    x, info = synth(a.rate, a.seconds, a.burst_at, a.snr_db, not a.no_burst, a.seed)
    IF.write_frames(a.out, x, a.rate, a.order, a.fmt)
    print(json.dumps(info))


if __name__ == "__main__":
    main()
