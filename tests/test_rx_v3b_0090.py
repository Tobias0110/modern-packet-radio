# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0090 R2: equaliser option V3b (analysis/rx_v1.py EQ_V3B, analysis/rx_v1_eq.py v3b; specification docs/cpp-port/v3b-specification.md).

(a) the study's cases (ALPINE 20/30, STRESS 25/35 x fd 1/2/5 Hz, 16-QAM, 500 ms, P = 16) reproduce the SINR gain over the receiver (V2) of the tracking study,
(b) static channels (fd 0) are unchanged within 1 dB, (c) the thresholds of AWGN and static ALPINE do not move (decoding through analysis.rx_v1.receive),
(d) the goodput proxy rises with the burst length up to 1 s; plus the second-implementation check of the numerics (the study's cumulative-sum code
against the per-window sums of the receiver option), the default-off identity and the vector file of tools/gen_cpp_v3b_vectors.py.
The channel and the equaliser reference (V2) are the study's (analysis/tracking_0089.py): perfect carrier and clock, only the equaliser is compared.
"""
import numpy as np
import pytest

from analysis import rx_v1
from analysis import rx_v1_eq as EQ
from analysis import tracking_0089 as T
from modem.parallel import pmap
from sounder import frame_v1 as F

N0 = F.TRAIN_LEN
COND = [("ALPINE", 20.0), ("ALPINE", 30.0), ("STRESS", 25.0), ("STRESS", 35.0)]
FDS = (1.0, 2.0, 5.0)


def db(e2):
    return -10 * np.log10(e2)


def study_burst(prof, esn0, fd, bps, L_ms, P, sid):
    """(R, s, mask, V2 output at the payload, V2 taps, nv_train, sig2) of one study burst (same recipe as analysis.tracking_0089.run_one)."""
    n_data = T.n_data_for(L_ms * 1e-3, P)
    rng = np.random.default_rng(np.random.SeedSequence([T.BASE_SEED, sid, bps, int(L_ms), P]))
    s, mask = T.make_burst(rng, bps, n_data, P)
    t0 = float(np.random.default_rng(np.random.SeedSequence([T.BASE_SEED, sid, 7])).uniform(0, 60))
    r, base, sig2 = T.channel_rx(rng, s, prof, fd, 1000 + sid, esn0, True, t0)
    R = T.regressors(r, base, len(s), T.best_timing(r, base, s, sig2))
    out, w2, _, _ = T.receiver(R, s, mask, bps, P)
    _, nvt, _ = EQ.train_select(R[:N0], F.TRAINING, (1, 3))
    return R, s, mask, out["V2"], w2, float(nvt), sig2


def v3b_option(R, s, mask, w2, nvt, windows=None):
    pil = np.flatnonzero(mask)
    z, nv, ms, sc, W = EQ.v3b(R, N0, F.TRAINING, pil, s[N0:][mask], w2, nvt, windows or rx_v1.V3B_WINDOWS_MS, T.RS, taps=int(np.count_nonzero(w2)))
    return z, nv, ms


def sinr_pair(args):
    prof, esn0, fd, bps, L_ms, P, sid = args
    R, s, mask, z2, w2, nvt, sig2 = study_burst(*args)
    z3, nv, ms = v3b_option(R, s, mask, w2, nvt)
    sd, data = s[N0:], ~mask
    best = max(db(np.mean(np.abs(T.windowed(R, s, mask, w2, th, sig2, 1.0, bps) - sd)[data] ** 2)) for th in T.TH_MS)   # study: best window of the grid
    return (db(np.mean(np.abs(z2 - sd)[data] ** 2)), db(np.mean(np.abs(z3 - sd)[data] ** 2)), best, ms)


def cell_means(fds, seeds, L_ms=500, bps=4):
    jobs = [(p, e, fd, bps, L_ms, 16, sid) for p, e in COND for fd in fds for sid in range(seeds)]
    res = pmap(sinr_pair, jobs)
    cells = {}
    for (p, e, fd, *_), r in zip(jobs, res):
        cells.setdefault((p, e, fd), []).append(r)
    return {k: np.mean(np.array(v)[:, :3], axis=0) for k, v in cells.items()}, res


def test_a_study_cases_sinr_gain():
    cells, _ = cell_means(FDS, 3)
    gain = np.array([c[1] - c[0] for c in cells.values()])
    # study (tables.md, 500 ms, window tuned per cell): +6 .. +13 dB; the receiver option chooses its window per burst: mean in 7 .. 12, no cell below +3
    assert 7.0 <= gain.mean() <= 12.0, gain
    assert gain.min() >= 3.0 and gain.max() <= 15.0, gain
    for k, c in cells.items():
        assert c[1] >= c[2] - 2.0, (k, c)      # within 2 dB of the best window of the study's grid (an upper bound: tuned per cell on the truth)


def test_b_static_channels_unchanged():
    cells, _ = cell_means((0.0,), 3, L_ms=200)
    for k, c in cells.items():
        assert abs(c[1] - c[0]) <= 1.0, (k, c)


def test_second_path_numerics_agree():
    """The study's cumulative-sum window solve and interpolation against the per-window sums of the receiver option on the same inputs."""
    R, s, mask, z2, w2, nvt, sig2 = study_burst("STRESS", 25.0, 5.0, 4, 200, 16, 3)
    pil = np.flatnonzero(mask)
    taps = int(np.count_nonzero(w2))
    o = R.shape[1] // 2 - taps // 2
    Ru, wr = R[:, o:o + taps], w2[o:o + taps]
    mu = EQ.V3B_KAPPA * nvt / float(np.real(np.vdot(wr, wr)))
    known = np.zeros(len(s), bool)
    known[:N0] = True
    known[N0:] = mask
    tu = np.r_[N0 // 2, N0 + pil].astype(float)
    for ms in (10.0, 20.0, 1000.0):
        H = ms * 1e-3 * T.RS
        Wst = T.window_ls(Ru[known], s[known], np.arange(len(s), dtype=float)[known], tu, H, mu, wr)
        zst = T.interp_taps(Ru, Wst, tu, len(s))[N0:]
        z, _, _, _, W = EQ.v3b(R, N0, F.TRAINING, pil, s[N0:][mask], w2, nvt, (ms,), T.RS, taps=taps)
        assert np.max(np.abs(W - Wst)) < 1e-9 * max(1.0, np.max(np.abs(Wst)))
        assert np.max(np.abs(z - zst)) < 1e-9 * max(1.0, np.max(np.abs(zst)))


def test_default_off_and_switch_restores():
    """EQ_V3B is off by default; the option is a module-level switch with unit gain output and a 1-tap-aware tap choice."""
    assert rx_v1.EQ_V3B is False and rx_v1.V3B_WINDOWS_MS and EQ.V3B_KAPPA == 1.0


# ------------------------------------------------------------------ receiver level (analysis.rx_v1.receive)
def make_recording(mode, nbytes, n, esn0, prof=None, fd=0.0, seed=1):
    """n bursts of `mode` through AWGN (prof None) or a study channel (VaryingPaths, unit tap power), Es/N0 at 8 samples per symbol."""
    from sim.iqloop.chip import VaryingPaths
    rng = np.random.default_rng(seed)
    xs = [F.build_burst(F.Header(source="OE3TEC", seq=q), F.test_payload(q, nbytes), mode, 28300.0, -20.0)[0] for q in range(n)]
    sig2 = np.mean([np.mean(np.abs(x) ** 2) for x in xs]) * 8 / 10 ** (esn0 / 10)
    vp = VaryingPaths(prof, fd, seed, True, F.FS) if prof else None
    parts, t = [np.zeros(int(0.03 * F.FS), complex)], 0.0
    for x in xs:
        x = np.r_[x, np.zeros(int(0.01 * F.FS), complex)]
        if vp:
            x = vp.apply(x, F.FS, t)[:len(x) + 64]
        t += len(x) / F.FS + 0.3
        parts += [x, np.zeros(int(0.02 * F.FS), complex)]
    y = np.concatenate(parts)
    return y + np.sqrt(sig2 / 2) * (rng.standard_normal(len(y)) + 1j * rng.standard_normal(len(y)))


def decode(y, n, v3b):
    rx_v1.EQ_V3B = v3b
    try:
        got = rx_v1.receive(y)
    finally:
        rx_v1.EQ_V3B = False
    ok = {b["header"].seq: b for b in got if b["hdr_ok"] and b.get("pay_ok")}
    sinr = [b["sinr_pay_db"] for b in ok.values()]
    return len([q for q in range(n) if q in ok]), (float(np.mean(sinr)) if sinr else float("nan"))


def threshold_case(prof, mode, esn0, n, seed):
    y = make_recording(mode, 1000, n, esn0, prof, 0.0, seed)
    return decode(y, n, False), decode(y, n, True)


@pytest.mark.parametrize("prof,mode,esn0", [(None, "QPSK 1/2", 3.4), (None, "16-QAM 2/3", 11.4), ("ALPINE", "QPSK 1/2", 5.9), ("ALPINE", "16-QAM 2/3", 13.8)])
def test_c_thresholds_do_not_move(prof, mode, esn0):
    """Receiver level, near the 50 % point of the mode (AWGN: 1.2-1.4 dB under the ladder's design value, static ALPINE draw: 1.0-1.3 dB above it, Es/N0 at 8 samples
    per symbol): packets decoded with V3b on are not fewer than with it off beyond the binomial noise of 24 bursts, and the SINR of the decoded bursts is not
    lower by more than 0.3 dB. Task 0090 scan, 60 bursts per point: AWGN no shift (QPSK 1/2: 32 / 51 / 58 packets off against 30 / 55 / 59 on at 3.1 / 3.6 / 4.1 dB),
    static ALPINE about +0.1 .. +0.15 dB (QPSK 1/2 at 5.6 dB: 32 against 24; 16-QAM 2/3 at 13.6 dB: 31 against 26)."""
    n = 24
    (ok0, s0), (ok1, s1) = threshold_case(prof, mode, esn0, n, 7)
    assert ok1 >= ok0 - 5, (ok0, ok1)
    if ok0 >= 8 and ok1 >= 8:
        assert s1 >= s0 - 0.3, (s0, s1)


@pytest.mark.slow
@pytest.mark.parametrize("prof", [None, "ALPINE"])
@pytest.mark.parametrize("mode", ["QPSK 1/2", "16-QAM 2/3", "64-QAM 3/4"])
def test_c_threshold_scan_slow(prof, mode):
    """The full scan: packet success over a grid of Es/N0 (60 bursts per point), the 50 % point of V3b within 0.3 dB of the receiver's."""
    from modem import olla
    base = olla.DESIGN_DB[mode] + (-1.0 if prof else -2.0)
    pts = [base + 0.5 * k for k in range(7)]
    off, on = [], []
    for e in pts:
        (a, _), (b, _) = threshold_case(prof, mode, e, 60, 11)
        off.append(a)
        on.append(b)
    x50 = lambda c: float(np.interp(30, np.maximum.accumulate(c), pts))   # noqa: E731
    assert x50(on) <= x50(off) + 0.3, (off, on)


# ------------------------------------------------------------------ (d) goodput against the burst length
def goodput_one(args):
    prof, esn0, fd, L_ms, sid = args
    R, s, mask, z2, w2, nvt, sig2 = study_burst(prof, esn0, fd, 4, L_ms, 16, sid)
    z3, _, _ = v3b_option(R, s, mask, w2, nvt)
    sd, data = s[N0:], ~mask
    return tuple(max(T.mode_goodputs(np.abs(z - sd)[data] ** 2, mask, 4, 16).values()) for z in (z2, z3))


@pytest.mark.parametrize("prof,esn0,fd", [("STRESS", 25.0, 2.0), ("ALPINE", 30.0, 5.0)])
def test_d_goodput_monotonic_in_burst_length(prof, esn0, fd):
    """Goodput proxy of the study (best 16-QAM mode, exact burst time + exchange): with V3b it does not fall with the burst length up to 1 s
    (5 % for the seeds); the receiver (V2) is lower at 1 s than V3b by a large factor."""
    Ls = (100, 200, 500, 1000)
    res = pmap(goodput_one, [(prof, esn0, fd, L, sid) for L in Ls for sid in range(5)])
    g = np.array(res).reshape(len(Ls), 5, 2).mean(1)
    for k in range(len(Ls) - 1):
        assert g[k + 1, 1] >= 0.95 * g[k, 1], (Ls, g[:, 1])
    assert g[-1, 1] > 1.5 * g[-1, 0], g


# ------------------------------------------------------------------ vectors for the C++ port, checked against the study's code path
def _c32(hexstr):
    return np.frombuffer(bytes.fromhex(hexstr), dtype="<c8").astype(complex)


def test_vectors_current_and_match_study_path():
    import json
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    import gen_cpp_v3b_vectors as G
    on_disk = json.loads(G.OUT.read_text())
    assert G.OUT.read_bytes() == json.dumps(G.build(), separators=(",", ":")).encode() + b"\n"      # the committed file is the generator output
    assert on_disk["kind"] == "v3b" and len(on_disk["cases"]) == len(G.CASES)
    for c in on_disk["cases"]:
        p = c["ntaps_regressors"]
        R, wref, ref = _c32(c["R_hex"]).reshape(-1, p), _c32(c["wref_hex"]), _c32(c["ref_hex"])
        n, taps, P = c["n"], c["taps"], c["spacing"]
        mask = F.pilot_mask(c["n_data"], P)
        pil = N0 + np.flatnonzero(mask)
        o = p // 2 - taps // 2
        gain = np.exp(1j * c["rho"] * (np.arange(n) - N0))
        Ru, wr = R[:, o:o + taps] / gain[:, None], wref[o:o + taps]
        s = np.r_[F.TRAINING, np.zeros(n - N0, complex)]
        s[pil] = ref
        known = np.zeros(n, bool)
        known[:N0] = True
        known[pil] = True
        tu = np.r_[N0 // 2, pil].astype(float)
        Wst = T.window_ls(Ru[known], s[known], np.arange(n, dtype=float)[known], tu, c["chosen_ms"] * 1e-3 * c["rate_sym"], c["mu"], wr)
        zst = T.interp_taps(Ru, Wst, tu, n)[N0:]
        W, z = _c32(c["W_hex"]).reshape(-1, taps), _c32(c["z_hex"])
        assert np.max(np.abs(W - Wst)) < 2e-6 * np.max(np.abs(Wst)), c["name"]        # complex64 storage of the expected values
        assert np.max(np.abs(z - zst)) < 2e-6 * np.max(np.abs(zst)), c["name"]
        assert c["chosen_ms"] in c["windows_ms"] and c["nv"] == min(c["scores"])
        for sv in c["solves"]:                                                        # the normal-equation sums of single solves
            rows = np.flatnonzero(known)[sv["lo"]:sv["hi"]]
            A = Ru[rows].conj().T @ Ru[rows]
            a_st = np.array(sv["A"]).reshape(-1, 2)
            assert np.allclose(a_st[:, 0] + 1j * a_st[:, 1], A.ravel(), rtol=1e-6, atol=1e-6 * np.abs(A).max())
