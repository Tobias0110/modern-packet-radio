#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""HAT group 5 (task 0089 C.1): the TX stream of the delay step and the analysis of one capture per start. Runs on the board (numpy only) after
every batch of `txcal.sh delay`, and on the PC (bench/hat_group5.py, tests/test_hat_group5.py).

    python3 g5_delay.py stream --out FILE [--dbfs -12] [--tone-hz 10000]            the play file (prints "#g5_stream {json}")
    python3 g5_delay.py analyse --stream FILE --state STATE --dir DIR --first K --n N [--keep M]
                                                                                    one "#g5 {json}" line per capture DIR/cap_KKK.i2sf (+ .json)

The stream (150 kS/s, s32msb, slot 0 = I; one file played at every start):
  0 .. 20 ms zeros (the start), then N_MARKERS markers every 100 ms (each a QPSK burst of two degree-9 m-sequences, 37.5 ksym/s, raised-cosine
  shaped, 13.9 ms, peak scaled to --dbfs), zeros (the detector-1 window: the TX LO leakage line alone, DET_N = 16384 samples = 109 ms plus
  guards), a tone at +f0 (--tone-hz, peak --dbfs; the detector-2 window, 16384 samples plus guards), zeros to the end.
The TX LO sits DELTA above the RX LO (txcal.sh setup --tx-offset-hz 20000: 546 carrier words = 19 995.1 Hz, f_cyc = words x 256 / 2^20 exactly,
the two PLLs share the TCXO): everything the TX sends appears DELTA higher in the RX baseband.

Analysis of one capture (cap_KKK.i2sf from i2s_duplex --play-file, cap_KKK.json its summary):
  delay: the capture mixed down by DELTA, cross-correlated with the marker as played (read from the play file); per marker the integer peak in
    a window [play position - 1 ms, play position + MAX_DELAY_S], refined by evaluating the band-limited correlation on a 1/64-sample grid
    around it (frequency-domain phase ramp) and a parabola through the three best grid points; the delay of a start = the median of its
    markers (their spread is reported: one start has one delay, the markers must agree). Delay = capture index - play index of the marker
    start, i.e. TX stream -> chip (interpolator, DAC, mixer, the RF path, mixer, ADC, decimator) -> RX stream plus the SoC side's FIFO / DMA
    alignment of the linked start (see i2s_duplex.cpp run_file).
  slot phase: the marker peak against the peaks of the mirrored templates (a TX-side slot shift: conj marker at +DELTA; an RX-side shift: conj
    marker at -DELTA; the marker's I and Q are two different m-sequences, so its conjugate stays 21 dB below it); "0" if the direct peak is
    DECIDE_DB above both, "shifted" if a mirror is MIRROR_WIN_DB above it, else "undecided".
  detector 1 (slotphase-detector-notes.md (b)): the zeros window, mean removed, matched single-bin DFT at +DELTA and -DELTA (coherent, N =
    16384); noise = mean power of eight bins near +-30 kHz; RX in place if |b(+)| > |b(-)|; "undecided" if the larger bin is less than
    DECIDE_DB above the noise. TNR in 100 Hz = P_line / (bin noise power x N x 100 / fs).
  detector 2 ((c)): the tone window, the LO line at +DELTA projected out, bins at DELTA + f0 (TX in place) and DELTA - f0 (TX shifted); noise =
    eight bins at DELTA +- 13, 14, 16, 17 kHz; the same decision and undecided rule; run on the capture if detector 1 says "in place", on its
    complex conjugate if detector 1 says "shifted" (the RX mirror undone), undecided otherwise.
  level: the loop gain = |correlation peak| / marker energy (RX amplitude over the stream amplitude, dB): it tells the paths apart (RF loopback,
    cable through 40 dB, on-board leakage), which all share the chip's digital filters and differ by nanoseconds of analogue delay.
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parents[1]))                 # tools/ (i2s_file.py)
import i2s_file as F  # noqa: E402

RATE = 150000
LEAD_S = 0.020
MARKER_SPACING_S = 0.100
N_MARKERS = 3
SPS = 4                       # 37.5 ksym/s
PN_DEGREE = 9                 # 511 symbols
PN_TAPS = ((9, 5), (9, 4))    # I: x^9 + x^5 + 1, Q: x^9 + x^4 + 1 (both primitive; two different m-sequences, so that the conjugate marker of a
#                               slot shift does not correlate with the marker: one sequence and a shift of it for Q would peak at that shift)
PN_SEED = 1
RC_BETA = 0.25
RC_SPAN = 8                   # symbols
DET_N = 16384
GUARD_S = 0.005
DEFAULT_DBFS = -12.0
DEFAULT_TONE_HZ = 10000.0
TAIL_MS = 60.0                # the capture's tail (i2s_duplex --tail-ms): covers a delay up to MAX_DELAY_S after the last segment
MAX_DELAY_S = 0.040
DECIDE_DB = 10.0
MIRROR_WIN_DB = 3.0           # a slot shift leaves an unmirrored residual of |sin(w/2)| (notes (a)): up to -8 dB at 40 kHz, so a shifted chain shows the
#                               mirror only 5-15 dB above the direct peak (simulated); "shifted" from +3 dB on
CLIP_FS = 0.98
FINE_GRID = 64
XOSC_HZ = 38.4e6
DECIMATION = 256


# ---- the stream -------------------------------------------------------------------------------------------------------------------------------
def mseq(degree=PN_DEGREE, taps=PN_TAPS[0], seed=PN_SEED):
    """One period of the m-sequence of the Fibonacci LFSR (taps as exponents), as +-1."""
    state = seed & ((1 << degree) - 1)
    if not state:
        raise ValueError("LFSR seed 0")
    out = []
    for _ in range((1 << degree) - 1):
        out.append(1.0 if state & 1 else -1.0)
        fb = 0
        for t in taps:
            fb ^= (state >> (degree - t)) & 1
        state = (state >> 1) | (fb << (degree - 1))
    return np.array(out)


def rc_pulse(sps=SPS, beta=RC_BETA, span=RC_SPAN):
    t = np.arange(-span * sps // 2, span * sps // 2 + 1) / sps
    h = np.sinc(t)
    den = 1 - (2 * beta * t) ** 2
    with np.errstate(divide="ignore", invalid="ignore"):
        c = np.where(np.abs(den) < 1e-9, np.pi / 4, np.cos(np.pi * beta * t) / den)
    return h * c


def marker(dbfs=DEFAULT_DBFS):
    """The complex marker: QPSK of the two m-sequences, raised-cosine shaped, peak |x| = 10^(dbfs/20)."""
    sym = (mseq(taps=PN_TAPS[0]) + 1j * mseq(taps=PN_TAPS[1])) / math.sqrt(2)
    up = np.zeros(len(sym) * SPS, complex)
    up[::SPS] = sym
    x = np.convolve(up, rc_pulse())
    return x / np.max(np.abs(x)) * 10 ** (dbfs / 20.0)


def layout(rate=RATE):
    """Sample positions of the segments (fixed: the analysis uses the same numbers)."""
    m_len = len(marker())
    marks = [int(round((LEAD_S + k * MARKER_SPACING_S) * rate)) for k in range(N_MARKERS)]
    g = int(round(GUARD_S * rate))
    z0 = marks[-1] + m_len + g                  # the detector-1 window starts after a guard
    t0 = z0 + DET_N + 2 * g                     # the tone segment: guard, DET_N samples, guard
    end = t0 + DET_N + 2 * g
    return {"rate": rate, "marker_len": m_len, "markers": marks, "zeros": [z0, z0 + DET_N], "tone": [t0 + g, t0 + g + DET_N], "tone_seg": [t0, end],
            "frames": end + g, "guard": g}


def make_stream(dbfs=DEFAULT_DBFS, tone_hz=DEFAULT_TONE_HZ, rate=RATE):
    if not dbfs <= -1.0:
        raise ValueError("marker / tone peak above -1 dBFS: %r" % dbfs)
    if not 1000.0 <= abs(tone_hz) <= 30000.0:
        raise ValueError("tone frequency outside 1-30 kHz: %r" % tone_hz)
    lay = layout(rate)
    x = np.zeros(lay["frames"], complex)
    m = marker(dbfs)
    for s in lay["markers"]:
        x[s:s + len(m)] = m
    t0, t1 = lay["tone_seg"]
    n = np.arange(t1 - t0)
    x[t0:t1] = 10 ** (dbfs / 20.0) * np.exp(2j * np.pi * tone_hz / rate * n)
    if np.max(np.abs(np.r_[x.real, x.imag])) > CLIP_FS:
        raise ValueError("stream above %.2f FS" % CLIP_FS)
    return x, lay


def write_stream(path, dbfs=DEFAULT_DBFS, tone_hz=DEFAULT_TONE_HZ):
    x, lay = make_stream(dbfs, tone_hz)
    F.write_frames(path, x, RATE, order="iq", fmt="s32msb")
    return {"file": str(path), "frames": len(x), "seconds": len(x) / RATE, "dbfs": dbfs, "tone_hz": tone_hz, "layout": lay,
            "peak_fs": float(np.max(np.abs(x))), "marker_rms_dbfs": 10 * math.log10(float(np.mean(np.abs(marker(dbfs)) ** 2)))}


# ---- the analysis -----------------------------------------------------------------------------------------------------------------------------
def db(v):
    return 20 * math.log10(max(abs(v), 1e-15))


def f_cyc_of(delta_words, xosc_hz=XOSC_HZ, decimation=DECIMATION):
    """The beat of the two LOs in cycles per RX sample (exact: both PLLs from one TCXO)."""
    return delta_words * decimation / 2 ** 20


def read_state(path):
    st = {}
    for line in Path(path).read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            st[k.strip()] = v.strip()
    return st


def read_capture(path):
    hdr, w = F.read_file(path)
    return F.to_complex(w, hdr), hdr


def bin_phasor(x, f_cyc):
    n = np.arange(len(x))
    return complex(np.mean(x * np.exp(-2j * np.pi * f_cyc * n)))


def xcorr(y, m):
    """c[l] = sum_n y[n + l] conj(m[n]) for l = 0 .. len(y) - 1 (zero beyond the end of y)."""
    n = 1 << int(math.ceil(math.log2(len(y) + len(m))))
    return np.fft.ifft(np.fft.fft(y, n) * np.conj(np.fft.fft(m, n)))[:len(y)]


def fine_peak(y, m, lag, grid=FINE_GRID):
    """The correlation of y and m near the integer lag on a 1/grid-sample grid (band-limited: a phase ramp in the frequency domain of the
    segment), then a parabola through the best grid point and its neighbours. Returns (fractional lag, |c| at it)."""
    pad = 16
    a = max(lag - pad, 0)
    seg = y[a:lag + len(m) + pad]
    n = 1 << int(math.ceil(math.log2(len(seg) + len(m) + 2 * pad)))
    X = np.fft.fft(seg, n) * np.conj(np.fft.fft(m, n))
    k = np.fft.fftfreq(n) * n
    taus = (lag - a) + np.arange(-grid, grid + 1) / grid               # within +-1 sample of the integer peak
    c = np.abs(np.exp(2j * np.pi * np.outer(taus, k) / n) @ X) / n
    i = int(np.argmax(c))
    if 0 < i < len(c) - 1:
        y0, y1, y2 = c[i - 1] ** 2, c[i] ** 2, c[i + 1] ** 2
        den = y0 - 2 * y1 + y2
        d = 0.5 * (y0 - y2) / den if den < 0 else 0.0
    else:
        d = 0.0
    return a + taus[i] + d / grid, float(c[i])


def marker_delays(x, tmpl, lay, f_cyc, rate=RATE):
    """Per marker: the delay (samples), the peak SNR, the mirror ratios and the loop gain (see the module docstring)."""
    n = np.arange(len(x))
    y = x * np.exp(-2j * np.pi * f_cyc * n)                 # the marker back at baseband
    y_rx = x * np.exp(+2j * np.pi * f_cyc * n)              # an RX-side mirror: the beat at -DELTA
    c = xcorr(y, tmpl)
    c_tx = xcorr(y, np.conj(tmpl))
    c_rx = xcorr(y_rx, np.conj(tmpl))
    e = float(np.sum(np.abs(tmpl) ** 2))
    out = []
    for s in lay["markers"]:
        lo, hi = max(s - int(0.001 * rate), 0), min(s + int(MAX_DELAY_S * rate), len(x) - len(tmpl))
        if hi <= lo:
            out.append(None)
            continue
        w = np.abs(c[lo:hi])
        k = lo + int(np.argmax(w))
        frac, amp = fine_peak(y, tmpl, k)
        mask = np.ones(hi - lo, bool)
        mask[max(k - lo - 20, 0):k - lo + 21] = False
        noise = float(np.median(w[mask] ** 2)) if mask.any() else 0.0
        out.append({"lag": frac, "delay_samples": frac - s, "peak_snr_db": 10 * math.log10(max(amp ** 2, 1e-300) / max(noise, 1e-300)),
                    "gain_db": db(amp / e), "mirror_tx_db": db(np.max(np.abs(c_tx[lo:hi])) / amp), "mirror_rx_db": db(np.max(np.abs(c_rx[lo:hi])) / amp)})
    return out


def noise_power(x, fcs):
    return float(np.mean([abs(bin_phasor(x, f)) ** 2 for f in fcs]))


def decide(p_good, p_bad, p_noise):
    """'in place' / 'shifted' by the larger bin; 'undecided' if it is less than DECIDE_DB above the noise (notes (b))."""
    if max(p_good, p_bad) < p_noise * 10 ** (DECIDE_DB / 10):
        return "undecided"
    return "in place" if p_good > p_bad else "shifted"


def detector1(w, f_cyc, rate=RATE):
    w = w - w.mean()
    bp, bm = bin_phasor(w, f_cyc), bin_phasor(w, -f_cyc)
    nz = noise_power(w, [s * f / rate for s in (1, -1) for f in (28000, 29000, 31000, 32000)])
    pp, pm = abs(bp) ** 2, abs(bm) ** 2
    tnr = max(pp, pm) / max(nz * len(w) * 100.0 / rate, 1e-300)
    return {"plus_dbfs": db(bp), "minus_dbfs": db(bm), "noise_dbfs": 10 * math.log10(max(nz, 1e-300)), "tnr_100hz_db": 10 * math.log10(max(tnr, 1e-300)),
            "n": len(w), "decision": decide(pp, pm, nz)}


def detector2(w, f_cyc, tone_hz, rate=RATE):
    w = w - w.mean()
    n = np.arange(len(w))
    lo = bin_phasor(w, f_cyc)
    w = w - lo * np.exp(2j * np.pi * f_cyc * n)             # the LO line projected out
    g, b = f_cyc + tone_hz / rate, f_cyc - tone_hz / rate
    pg, pb = abs(bin_phasor(w, g)) ** 2, abs(bin_phasor(w, b)) ** 2
    nz = noise_power(w, [f_cyc + s * f / rate for s in (1, -1) for f in (13000, 14000, 16000, 17000)])
    return {"in_place_dbfs": 10 * math.log10(max(pg, 1e-300)), "shifted_dbfs": 10 * math.log10(max(pb, 1e-300)),
            "noise_dbfs": 10 * math.log10(max(nz, 1e-300)), "lo_dbfs": db(lo), "tnr_100hz_db": 10 * math.log10(max(max(pg, pb) / max(nz * len(w) * 100.0 / rate, 1e-300), 1e-300)),
            "decision": decide(pg, pb, nz)}


def analyse(x, play, lay, f_cyc, tone_hz, rate=RATE):
    """One capture x (complex FS units) against the play stream `play`: delays, slot phase, detectors 1 and 2, levels."""
    tmpl = play[lay["markers"][0]:lay["markers"][0] + lay["marker_len"]]
    mk = marker_delays(x, tmpl, lay, f_cyc, rate)
    good = [m for m in mk if m and m["peak_snr_db"] >= 20.0]
    res = {"frames": len(x), "peak_fs": float(np.max(np.abs(np.r_[x.real, x.imag]))) if len(x) else 0.0, "markers": mk}
    res["clipped"] = res["peak_fs"] >= CLIP_FS
    if good:
        d = np.array([m["delay_samples"] for m in good])
        res.update({"delay_samples": float(np.median(d)), "delay_ms": float(np.median(d)) / rate * 1e3, "marker_spread_samples": float(d.max() - d.min()),
                    "markers_found": len(good), "gain_db": float(np.median([m["gain_db"] for m in good])),
                    "peak_snr_db": float(min(m["peak_snr_db"] for m in good))})
        mt, mr = max(m["mirror_tx_db"] for m in good), max(m["mirror_rx_db"] for m in good)
        res["slot_phase"] = "0" if max(mt, mr) <= -DECIDE_DB else ("shifted" if max(mt, mr) >= MIRROR_WIN_DB else "undecided")
        shift = int(round(res["delay_samples"]))
    else:
        res.update({"delay_samples": None, "delay_ms": None, "markers_found": 0, "slot_phase": "no marker"})
        shift = 0
    z0, z1 = lay["zeros"]
    t0, t1 = lay["tone"]
    if z1 + shift <= len(x):
        res["det1"] = detector1(x[z0 + shift:z1 + shift], f_cyc, rate)
    if t1 + shift <= len(x):
        d1 = res.get("det1", {}).get("decision")
        w = x[t0 + shift:t1 + shift]
        if d1 == "in place":
            res["det2"] = detector2(w, f_cyc, tone_hz, rate)
        elif d1 == "shifted":
            res["det2"] = dict(detector2(np.conj(w), f_cyc, tone_hz, rate), rx_conjugated=True)
        else:
            res["det2"] = {"decision": "undecided", "why": "detector 1 undecided"}
    return res


def analyse_file(cap_path, play, lay, f_cyc, tone_hz):
    x, hdr = read_capture(cap_path)
    r = analyse(x, play, lay, f_cyc, tone_hz, hdr["rate_hz"])
    sp = Path(str(cap_path)[:-len(".i2sf")] + ".json") if str(cap_path).endswith(".i2sf") else None
    if sp and sp.exists():
        try:
            s = json.loads(sp.read_text().strip().splitlines()[-1])
            r["duplex"] = {k: s.get(k) for k in ("exit", "linked", "align", "xruns_capture", "xruns_playback", "captured_frames", "play_frames", "fifo_ok", "mlock",
                                                 "temp_c", "cpu_mhz", "start_time_ns")}
        except (ValueError, IndexError):
            r["duplex"] = {"error": "summary unreadable"}
    r["overruns"] = hdr["overruns"]
    return r


def stats(v):
    v = np.asarray([x for x in v if x is not None], float)
    if not len(v):
        return None
    return {"n": int(len(v)), "median": float(np.median(v)), "mean": float(v.mean()), "std": float(v.std(ddof=1)) if len(v) > 1 else 0.0,
            "min": float(v.min()), "max": float(v.max()), "p05": float(np.percentile(v, 5)), "p95": float(np.percentile(v, 95))}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stream")
    s.add_argument("--out", required=True)
    s.add_argument("--dbfs", type=float, default=DEFAULT_DBFS)
    s.add_argument("--tone-hz", type=float, default=DEFAULT_TONE_HZ)
    a_ = sub.add_parser("analyse")
    a_.add_argument("--stream", required=True)
    a_.add_argument("--state", required=True, help="txcal_state.env of the setup (DELTA_WORDS)")
    a_.add_argument("--dir", required=True)
    a_.add_argument("--first", type=int, default=0)
    a_.add_argument("--n", type=int, required=True)
    a_.add_argument("--tone-hz", type=float, default=DEFAULT_TONE_HZ)
    a_.add_argument("--keep", type=int, default=None, help="delete the captures with an index >= KEEP after the analysis")
    a = ap.parse_args(argv)
    if a.cmd == "stream":
        try:
            info = write_stream(a.out, a.dbfs, a.tone_hz)
        except ValueError as e:
            print("REFUSED: %s" % e)
            return 2
        print("#g5_stream " + json.dumps(info))
        return 0
    st = read_state(a.state)
    f_cyc = f_cyc_of(int(st["DELTA_WORDS"]))
    hdr, w = F.read_file(a.stream)
    play = F.to_complex(w, hdr)
    lay = layout(hdr["rate_hz"])
    rc = 0
    for i in range(a.first, a.first + a.n):
        p = Path(a.dir) / ("cap_%03d.i2sf" % i)
        if not p.exists():
            print("#g5 " + json.dumps({"start": i, "error": "no capture"}))
            rc = 1
            continue
        r = analyse_file(p, play, lay, f_cyc, a.tone_hz)
        r["start"] = i
        print("#g5 " + json.dumps(r), flush=True)
        if a.keep is not None and i >= a.keep:
            os.remove(p)
    return rc


if __name__ == "__main__":
    sys.exit(main())
