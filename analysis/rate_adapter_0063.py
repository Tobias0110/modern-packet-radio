# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0063 item 3b: RX (192 -> 226.4 kS/s) and TX (226.4 -> 192 kS/s) polyphase rate adapters of the spike, modelled in Python, with ripple,
stopband, group delay, EVM floor (direct and through the v1 receiver), TX spectrum and a taps-per-phase sweep.
Task 0067 item 2: the I/O rate is a parameter (`--io-rate`, `Rates(fs_io)`; 144 kS/s: 283/180, 250 kS/s: 566/625). Every function takes
`rt=` (default: 192 kS/s, which reproduces the task 0063 results exactly); the cut-off rule is the middle of 20 kHz ... min(fs_io, fs_core)/2
(58 kHz at 192 k), unless given.

Prototype (as cpp-spike/src/tx_proxy.h namespace rs): Kaiser-windowed sinc at the up rate 54.336 MS/s, N = taps_per_phase * L taps,
beta 9, cut-off 58 kHz (middle of the transition 20 ... 96 kHz), gain L. RX: L/M = 283/240, TX: L/M = 240/283, same cut-off.
Run: python3 -m analysis.rate_adapter_0063 [--jobs N] [--out DIR] [--io-rate 144000 --out analysis/results/rate_adapter_0067/io144]
"""
import argparse
import json
import os
from fractions import Fraction

import numpy as np
from scipy.signal import resample, upfirdn

FS_CORE, FS_IO, FS_UP = 226_400.0, 192_000.0, 54_336_000.0
BETA, FC_HZ = 9.0, 58e3
CH = 17e3                      # half of the 34 kHz channel
CAP_DB = 40.0                  # upper end of the SINR cap 35-40 dB (bench: test-plan.md; ADR 0011 transmitter ceiling about 37 dB)
THR_64QAM56_DB = 20.8          # ADR 0014 design threshold (measured PER 10 % / 1 %: 19.2 / 20.4 dB, test-plan.md)


class Rates:
    """I/O rate fs_io against the core rate 226.4 kS/s: RX L/M = core/io in lowest terms, TX the inverse; up rate fs_io * L_rx."""

    def __init__(self, fs_io=FS_IO, fc_hz=None, beta=BETA):
        r = Fraction(int(FS_CORE), int(fs_io))
        self.fs_io, self.l_rx, self.m_rx = float(fs_io), r.numerator, r.denominator
        self.fs_up = self.fs_io * self.l_rx
        self.fc_hz = fc_hz if fc_hz is not None else (20e3 + min(self.fs_io, FS_CORE) / 2) / 2
        self.beta = beta

    def lm(self, direction):
        return (self.l_rx, self.m_rx) if direction == "rx" else (self.m_rx, self.l_rx)

    def fs_in(self, direction):
        return self.fs_io if direction == "rx" else FS_CORE

    def fs_out(self, direction):
        return FS_CORE if direction == "rx" else self.fs_io


R192 = Rates()
assert R192.fs_up == FS_UP and R192.fc_hz == FC_HZ


def prototype(taps_per_phase, L, beta=BETA, fc_hz=FC_HZ, fs_up=FS_UP):
    """h[i] = 2 fc sinc(2 fc n) kaiser(i) L, fc in cycles per up-rate sample (tx_proxy.h rs::init)."""
    N = taps_per_phase * L
    fc = fc_hz / fs_up
    n = np.arange(N) - (N - 1) / 2.0
    return 2 * fc * np.sinc(2 * fc * n) * np.kaiser(N, beta) * L


def _bf(rt, beta, fc_hz):
    return (rt.beta if beta is None else beta), (rt.fc_hz if fc_hz is None else fc_hz)


def adapter(x, direction, taps=16, beta=None, fc_hz=None, rt=R192):
    """direction 'rx': io -> 226.4 (192 k: 283/240); 'tx': 226.4 -> io (240/283). Returns upfirdn output (delay D_up / M samples included)."""
    beta, fc_hz = _bf(rt, beta, fc_hz)
    L, M = rt.lm(direction)
    y = upfirdn(prototype(taps, L, beta, fc_hz, rt.fs_up), x, up=L, down=M)
    return y[:len(x) * L // M]          # exactly the rate ratio (upfirdn appends the filter tail); len(x) a multiple of M


def delay_s(direction, taps=16, rt=R192):
    """Constant group delay (N - 1) / 2 up-rate samples -> seconds."""
    L = rt.lm(direction)[0]
    return (taps * L - 1) / 2.0 / rt.fs_up


def freq_response(taps, L, beta=BETA, fc_hz=FC_HZ, nfft=1 << 21, fs_up=FS_UP):
    h = prototype(taps, L, beta, fc_hz, fs_up)
    nfft = max(nfft, 1 << int(np.ceil(np.log2(len(h) * 8))))      # resolution: at 250 k the prototype is 9056 taps at 141.5 MS/s
    H = np.fft.rfft(h, nfft) / L
    return np.arange(len(H)) * fs_up / nfft, np.abs(H)


def _bands(centre_step, lo_f, f, margin=CH, kmax=100):
    m = np.zeros(len(f), bool)
    for k in range(1, kmax):
        m |= np.abs(f - k * centre_step) < margin
    return m & (f > lo_f)


def metrics(direction, taps=16, beta=None, fc_hz=None, rt=R192):
    """Ripple over +-17 kHz (peak-to-peak dB), stopband worst case, group delay."""
    beta, fc_hz = _bf(rt, beta, fc_hz)
    L = rt.lm(direction)[0]
    f, a = freq_response(taps, L, beta, fc_hz, fs_up=rt.fs_up)
    db = 20 * np.log10(np.maximum(a, 1e-12))
    pb = f <= CH
    ripple_pp = float(db[pb].max() - db[pb].min())
    # images of the channel and of its neighbours that fold INTO the +-17 kHz channel of the output:
    #   RX (output grid 226.4 k): |f' - m 226.4k| < 17 k, m >= 1;  TX (output grid fs_io): |f' - n fs_io| < 17 k, n >= 1.
    # kmax: 100 at 192 k (task 0063, kept so its numbers reproduce); other rates: every band up to fs_up / 2
    grid = FS_CORE if direction == "rx" else rt.fs_io
    kmax = 100 if rt is R192 else int(rt.fs_up / 2 / grid) + 1
    st = _bands(grid, 0, f, kmax=kmax)
    # the part that matters for the channel's OWN image (what lands next to the channel): from 226.4 - 17 kHz upwards
    own = _bands(FS_CORE, 0, f, kmax=100 if rt is R192 else int(rt.fs_up / 2 / FS_CORE) + 1)
    nyq = min(rt.fs_io, FS_CORE) / 2
    out = dict(ripple_pp_db=ripple_pp, stop_worst_db=float(-db[st].max()), stop_from_209k_db=float(-db[own].max()),
               at_96k_db=float(-db[np.argmin(np.abs(f - 96e3))]), at_113k_db=float(-db[np.argmin(np.abs(f - 113.2e3))]),
               at_nyq_db=float(-db[np.argmin(np.abs(f - nyq))]), nyq_hz=nyq,
               at_17k_db=float(db[np.argmin(np.abs(f - CH))]), delay_s=delay_s(direction, taps, rt))
    out["delay_samples_core"] = out["delay_s"] * FS_CORE
    out["delay_samples_io"] = out["delay_s"] * rt.fs_io
    return out


# ------------------------------------------------------------------ test signals
def test_burst(nbytes=250, mode="64-QAM 5/6", seed=3):
    from sounder import frame_v1 as F
    b, info = F.build_burst(F.Header(source="OE3TEC", seq=seed), F.test_payload(seed, nbytes), mode, 28300)
    return b, info


def ideal_resample(x, n_out):
    return resample(x, n_out)


def frac_shift(x, d):
    """Ideal fractional delay by d samples (FFT phase ramp; x must be zero-padded at both ends)."""
    X = np.fft.fft(x)
    return np.fft.ifft(X * np.exp(-2j * np.pi * np.fft.fftfreq(len(x)) * d))


def _pad(x, pre=2000, post=4000, mult=283):
    n = pre + len(x) + post
    n += (-n) % mult
    y = np.zeros(n, complex)
    y[pre:pre + len(x)] = x
    return y


def _to_io(x, rt):
    return ideal_resample(x, len(x) * rt.m_rx // rt.l_rx)


def direct_evm(x, chain, taps=16, beta=None, fc_hz=None, rt=R192):
    """Noise-free in-band error of an adapter chain against an ideal (FFT) resampler.
    chain 'rx': x226 -> ideal io -> RX adapter -> 226.4;  'tx': x226 -> TX adapter -> io, against ideal io + group delay;
    'both': x226 -> TX -> RX -> 226.4. Error is measured in |f| < 17 kHz after a best-fit complex gain (the receiver equalizer removes it),
    and in the whole signal band (|f| < 34 kHz). Returns SINR-equivalent in dB (signal power / error power)."""
    x = _pad(x, mult=rt.l_rx)
    if chain == "rx":
        y = adapter(_to_io(x, rt), "rx", taps, beta, fc_hz, rt)
        d, fs, ref = delay_s("rx", taps, rt), FS_CORE, x
    elif chain == "tx":
        y = adapter(x, "tx", taps, beta, fc_hz, rt)
        ref = _to_io(x, rt)
        d, fs = delay_s("tx", taps, rt), rt.fs_io
    else:
        y = adapter(adapter(x, "tx", taps, beta, fc_hz, rt), "rx", taps, beta, fc_hz, rt)
        d, fs, ref = delay_s("tx", taps, rt) + delay_s("rx", taps, rt), FS_CORE, x
    m = min(len(y), len(ref))
    y, ref = y[:m], ref[:m]
    ref = frac_shift(ref, d * fs)                      # ideal reference delayed by the constant group delay
    return _inband_sinr(ref, y, fs)


def _inband_sinr(ref, y, fs, half=CH, fit_gain=True):
    sl = slice(300, len(ref) - 300)
    R, Y = np.fft.fft(ref[sl]), np.fft.fft(y[sl])
    f = np.fft.fftfreq(len(R), 1 / fs)
    res = {}
    for name, w in (("inband_17k", half), ("band_34k", 2 * half)):
        s = np.abs(f) < w
        g = np.vdot(R[s], Y[s]) / np.vdot(R[s], R[s]) if fit_gain else 1.0
        e = Y[s] - g * R[s]
        res[name] = float(10 * np.log10(np.sum(np.abs(g * R[s]) ** 2) / np.sum(np.abs(e) ** 2)))
    return res


def receiver_sinr(esn0=None, taps=16, chains=("ref", "rx", "tx", "both"), nbytes=250, seed=3, nbursts=2, rt=R192, beta=None, fc_hz=None):
    """Decode noise-free bursts through the real v1 receiver (analysis.rx_v1) after each adapter chain; median payload SINR (dB)."""
    from analysis import rx_v1, synth_v1
    from sounder import frame_v1 as F
    bursts = [F.build_burst(F.Header(source="OE3TEC", seq=seed + i), F.test_payload(seed + i, nbytes), "64-QAM 5/6", 28300)
              for i in range(nbursts)]
    y, _ = synth_v1.recording(bursts, esn0, seed=seed)
    y = _pad(y, 0, 100, mult=rt.l_rx)
    out = {}
    for ch in chains:
        if ch == "ref":
            z = y
        elif ch == "rx":
            z = adapter(_to_io(y, rt), "rx", taps, beta, fc_hz, rt)
        elif ch == "tx":
            t = adapter(y, "tx", taps, beta, fc_hz, rt)
            z = ideal_resample(t, len(t) * rt.l_rx // rt.m_rx)
        else:
            z = adapter(adapter(y, "tx", taps, beta, fc_hz, rt), "rx", taps, beta, fc_hz, rt)
        got = [b for b in rx_v1.receive(z) if b.get("hdr_ok")]
        ok = [b for b in got if b.get("pay_ok")]
        out[ch] = dict(n_hdr=len(got), n_ok=len(ok),
                       sinr_pay_db=float(np.median([b["sinr_pay_db"] for b in ok])) if ok else None,
                       sinr_hdr_db=float(np.median([b["sinr_hdr_db"] for b in got])) if got else None)
    return out


def added_floor(s_ref, s_chain):
    """SINR-equivalent of the error added by the adapter: 1/S_added = 1/S_chain - 1/S_ref."""
    if s_chain is None or s_ref is None:
        return None
    d = 10 ** (-s_chain / 10) - 10 ** (-s_ref / 10)
    return float(-10 * np.log10(d)) if d > 0 else float("inf")


# ------------------------------------------------------------------ TX spectrum
def tx_spectrum(taps=16, nbytes=1000, rt=R192, beta=None, fc_hz=None):
    """Power in 34 kHz channels at offsets 40, 60 and 80 kHz (truncated at the output Nyquist fs_io / 2; an offset whose channel starts
    beyond it is left out), in dBc of the channel power, for the TX adapter output and for the ideal resampler (the waveform's own skirt)."""
    b, _ = test_burst(nbytes)
    x = _pad(b, 2000, 4000, mult=rt.l_rx)
    fs, nyq = rt.fs_io, rt.fs_io / 2
    y = adapter(x, "tx", taps, beta, fc_hz, rt)
    ref = _to_io(x, rt)
    res = {}
    err = y[:len(ref)] - frac_shift(ref, delay_s("tx", taps, rt) * fs)       # adapter minus ideal resampler with the same delay
    for name, s in (("adapter", y), ("ideal", ref), ("added", err)):
        w = np.kaiser(len(s), 16)
        P = np.abs(np.fft.fftshift(np.fft.fft(s * w))) ** 2
        f = np.fft.fftshift(np.fft.fftfreq(len(s), 1 / fs))
        pc = P[np.abs(f) < CH].sum() if name != "added" else pc
        row = {}
        for off in (40e3, 60e3, 80e3):
            if off - CH >= nyq:
                continue
            for sign in (1, -1):
                sel = np.abs(f - sign * off) < CH
                if sign * off + sign * CH > nyq or sign * off - CH < -nyq:
                    sel &= np.abs(f) < nyq
                row[f"{int(sign * off / 1e3):+d}k"] = float(10 * np.log10(P[sel].sum() / pc))
        row["worst_beyond_23k_per_34k"] = float(10 * np.log10(max(P[(np.abs(f) > 23e3) & (np.abs(f) < nyq)].max() * 34e3 / (fs / len(s)) / pc, 1e-30)))
        res[name] = row
        if name == "adapter":
            res["_psd"] = (f, 10 * np.log10(np.maximum(P / pc, 1e-30)))
    return res


def taps_sweep(lengths=(8, 12, 16, 20, 24, 32), rt=R192, beta=None, fc_hz=None):
    x, _ = test_burst(250)
    rows = []
    for T in lengths:
        r = {"taps": T}
        for d in ("rx", "tx"):
            m = metrics(d, T, beta, fc_hz, rt)
            r[d] = {k: m[k] for k in ("ripple_pp_db", "stop_from_209k_db", "stop_worst_db", "at_96k_db", "at_17k_db")}
            r[d]["evm_sinr_inband_db"] = direct_evm(x, d, T, beta, fc_hz, rt)["inband_17k"]
        r["both_evm_sinr_inband_db"] = direct_evm(x, "both", T, beta, fc_hz, rt)["inband_17k"]
        rows.append(r)
    return rows


def _mc_job(a):
    seed, esn0, fs_io, fc_hz, beta, taps = a
    return receiver_sinr(esn0, taps=taps, seed=seed, nbursts=2, rt=Rates(fs_io, fc_hz, beta))


def paired_mc(esn0=38.0, n_seeds=8, jobs=None, rt=R192, taps=16):
    """Same noisy recording through ref / RX / TX / both, payload SINR per burst: mean paired change (dB) and its standard error."""
    from modem.parallel import pmap
    rows = pmap(_mc_job, [(10 + i, esn0, rt.fs_io, rt.fc_hz, rt.beta, taps) for i in range(n_seeds)], jobs=jobs)
    out = {}
    for ch in ("rx", "tx", "both"):
        d = [r[ch]["sinr_pay_db"] - r["ref"]["sinr_pay_db"] for r in rows if r[ch]["sinr_pay_db"] and r["ref"]["sinr_pay_db"]]
        out[ch] = dict(mean_change_db=float(np.mean(d)), sem_db=float(np.std(d, ddof=1) / np.sqrt(len(d))), n=len(d))
    out["ref_sinr_db"] = float(np.mean([r["ref"]["sinr_pay_db"] for r in rows]))
    out["all_decoded"] = all(r[c]["n_ok"] == r[c]["n_hdr"] == 2 for r in rows for c in r)
    return out


def main(argv=None):
    from modem.parallel import add_jobs_argument
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=None, help="default analysis/results/rate_adapter_0063 (192 k), else rate_adapter_0067/io<k>")
    ap.add_argument("--io-rate", type=float, default=FS_IO)
    ap.add_argument("--fc-hz", type=float, default=None, help="prototype cut-off (default: middle of 20 kHz ... min(io, core) / 2)")
    ap.add_argument("--beta", type=float, default=BETA)
    ap.add_argument("--taps", type=int, default=16, help="taps per phase of the design under test")
    ap.add_argument("--sweep", default="8,12,16,20,24,32")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    rt = R192 if (a.io_rate == FS_IO and a.fc_hz is None and a.beta == BETA) else Rates(a.io_rate, a.fc_hz, a.beta)
    out_dir = a.out or ("analysis/results/rate_adapter_0063" if rt is R192 else f"analysis/results/rate_adapter_0067/io{int(a.io_rate / 1000)}")
    os.makedirs(out_dir, exist_ok=True)
    T = a.taps
    res = {"fs_io": rt.fs_io, "l_m_rx": [rt.l_rx, rt.m_rx], "fs_up": rt.fs_up, "taps": T} if rt is not R192 else {}
    res.update({"fc_hz": rt.fc_hz, "beta": rt.beta, "metrics": {d: metrics(d, T, rt=rt) for d in ("rx", "tx")}})
    x, _ = test_burst(250)
    res["direct_evm"] = {c: direct_evm(x, c, T, rt=rt) for c in ("rx", "tx", "both")}
    res["receiver"] = receiver_sinr(None, taps=T, rt=rt)
    res["paired_mc_esn0_38"] = paired_mc(38.0, 8, a.jobs, rt=rt, taps=T)
    res["taps_sweep"] = taps_sweep(tuple(int(v) for v in a.sweep.split(",")), rt=rt)
    sp = tx_spectrum(T, rt=rt)
    f, p = sp.pop("_psd")
    res["tx_spectrum"] = sp
    res["delays"] = {d: {k: v for k, v in metrics(d, T, rt=rt).items() if k.startswith("delay")} for d in ("rx", "tx")}
    json.dump(res, open(os.path.join(out_dir, "results.json"), "w"), indent=1)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(1, 2, figsize=(11, 4))
        for d, c in (("rx", "C0"), ("tx", "C1")):
            ff, aa = freq_response(T, rt.lm(d)[0], rt.beta, rt.fc_hz, fs_up=rt.fs_up)
            s = ff < 400e3
            ax[0].plot(ff[s] / 1e3, 20 * np.log10(np.maximum(aa[s], 1e-12)), c, label=d.upper())
        ax[0].set(xlabel="kHz", ylabel="dB", ylim=(-130, 5), title=f"Prototype response, {T} taps per phase")
        for v in (17, min(rt.fs_io, FS_CORE) / 2e3, 209.4):
            ax[0].axvline(v, color="k", lw=.5, ls=":")
        ax[0].legend()
        ax[1].plot(f / 1e3, p, lw=.5)
        ax[1].set(xlabel="kHz", ylabel="dB per FFT bin rel. in-channel power", ylim=(-130, 10),
                  title=f"TX adapter output PSD ({rt.fs_io / 1e3:g} kS/s)")
        fig.tight_layout()
        fig.savefig(os.path.join(out_dir, "response_and_psd.png"), dpi=80)
    except ImportError:
        pass
    print(json.dumps({k: res[k] for k in ("metrics", "direct_evm", "receiver", "tx_spectrum")}, indent=1))


if __name__ == "__main__":
    main()
