# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 3b, stage 15: vectors for the C++ gain / phase tracker (cpp/src/rx/tracking.h): kind "tracking" (cpp/tests/vectors/tracking.json). Called by
tools/gen_cpp_rx_vectors.py (build_tracking); nothing is written here.

Reference = the Python functions on float32-rounded inputs (the C++ pilots are float32): analysis/rx_v1_eq.py _ramp_and_q, track, track_adaptive,
track_global and analysis/rx_v1.py header_gain, pay_track3 and the noise lines of header_stage, all in their default double precision (modem.precision off).
tracked_offset is not part of the vectors: it is a no-op while OFFSET_LS is off.

A case holds the pilots (layout = n_data and spacing of sounder/frame_v1.py pilot_mask, the pilot values as signs times one positive complex float32
(ref_re, ref_im), the equalised values z at the pilots as float32 hex) and the expected numbers: the ramp rho and its FFT bin, the plain track (half) and
the global track at selected symbol indices, the leave-one-out error of every candidate half window, the chosen half and the noise (payload cases:
pay_track3), the static / local decision values vg, vl and the NV_RAW noise (header cases: the 14 pilots of the header). Groups:
  header_*     the header layout (182 data symbols, 14 pilots): static, ramp, Doppler drift, noise levels, near the 0.8 ratio of the static / local decision
  payload_*    payload layouts (spacing 8 / 16 / 32 / 72, 5 .. 400 pilots): slow and fast phase ramps, wrap-around (ramp up to pi / spacing), Doppler fades,
               noise levels, fewer than 6 pilots (leave-one-out error 0, the training residual as noise), 4 pilots (no ramp estimate), half-window
               choices incl. near the 1.1 tolerance
  stored_*     the real equaliser outputs of sim/vectors/stages/bursts.json (3 headers, 2 payloads; the *_hdr_z.cf32 / *_pay_z.cf32 files as they are, the
               tracked symbols z / g are the input of a second tracker pass: realistic pilot errors) read by the C++ test from their files
The stored sim/vectors/stages/rx_stages.json keys `track` (slow, wrap) and `half_window` are checked by the C++ test as they are.
Seeded; floats rounded to 9 significant digits.
"""
import contextlib
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

SEED = 75150
HALF_TOL = 0.1
NV_TRAIN = 0.05
STORED = REPO / "sim" / "vectors" / "stages"
N_ROWS = 12


def fl(x):
    return float("%.9g" % x)


def c32(x):
    """complex128 -> the float32-rounded values as complex128 (the C++ inputs)."""
    return np.asarray(x, complex).astype(np.complex64).astype(complex)


def layout(n_data, spacing):
    from sounder import frame_v1 as F
    mask = F.pilot_mask(n_data, spacing)
    return mask, np.flatnonzero(mask)


def pilot_ref(count, bps):
    """pilot_values rounded to float32: the signs and the positive part (re, im)."""
    from sounder import frame_v1 as F
    ref = F.pilot_values(count, bps)
    r32 = c32(ref)
    signs = "".join("+" if v.real > 0 else "-" for v in r32)
    pos_part = abs(r32[0].real), abs(r32[0].imag)
    assert np.all(r32 == np.array([(1 if s == "+" else -1) * complex(*pos_part) for s in signs]))
    return r32, signs, pos_part


def rows_for(n, pos, n_rows=N_ROWS):
    """symbol indices where the gains are stored: the ends, the first pilots and their neighbours, then spread."""
    pos = list(map(int, pos))
    r = {0, 1, n - 1, n - 2, pos[0], pos[-1], pos[-1] - 1, min(n - 1, pos[-1] + 1)}
    r |= {pos[len(pos) // 2], pos[len(pos) // 2] + 3, pos[len(pos) // 3] + 7}
    k = 0
    while len(r) < n_rows and k < 64:
        r.add(int((k * 2654435761 + 12345) % n))
        k += 1
    return sorted(i for i in r if 0 <= i < n)


def flat(vals):
    return [fl(v) for z in np.asarray(vals, complex) for v in (z.real, z.imag)]


def py_ramp(z, pos, ref):
    """(rho, bin of the maximum, nfft) of _ramp_and_q (the NumPy double FFT of the same input)."""
    from analysis import rx_v1_eq as EQ
    q, rho = EQ._ramp_and_q(z, pos, ref)
    r = (z[pos] / ref)
    if len(r) > 4:
        nfft = 1 << int(np.ceil(np.log2(8 * (len(r) - 1))))
        k = int(np.argmax(np.abs(np.fft.fft(r[:-1], nfft))))
        return float(rho), k, nfft
    return float(rho), -1, 0


def py_loo(z, pos, ref, halves):
    from analysis import rx_v1_eq as EQ
    q, _ = EQ._ramp_and_q(z, pos, ref)
    out = []
    for half in sorted(set(halves)):
        a, h = EQ._local_fit(q, pos, half)
        e = np.abs(q - a) ** 2
        out.append(float(np.mean(e / (1 - h) ** 2)) if len(q) > 6 else 0.0)
    return out


def case_common(name, n_data, spacing, bps, z_pil, ref_info):
    mask, pos = layout(n_data, spacing)
    ref32, signs, pos_part = ref_info
    n = len(mask)
    z = np.zeros(n, complex)
    z[pos] = c32(z_pil)
    return {"name": name, "n_data": n_data, "spacing": spacing, "n": n, "pilots": len(pos), "signs": signs, "ref_re": fl(pos_part[0]), "ref_im": fl(pos_part[1]),
            "z_hex": np.asarray(z[pos], complex).astype(np.complex64).astype("<c8").tobytes().hex()}, z, pos, ref32


def payload_expect(case, z, pos, ref, half, n, with_global=True):
    from analysis import rx_v1 as RX
    from analysis import rx_v1_eq as EQ
    rows = rows_for(n, pos)
    halves = [h for h in RX.TRACK_HALVES if h < half] + [half]
    g, nv, hw = RX.pay_track3(z, pos, ref, half, NV_TRAIN)
    g_plain = EQ.track(z, pos, ref, 4)
    rho, k, nfft = py_ramp(z, pos, ref)
    out_global = {}
    if with_global:
        gg = EQ.track_global(z, pos, ref, -33.0, 36)
        anchor_x = np.r_[-33.0, np.asarray(pos, float)]
        r = np.r_[1.0, z[pos] / ref]
        wt = np.r_[36.0, np.ones(len(pos))]
        grid = np.linspace(-0.1, 0.1, 2001)
        X = np.abs(np.exp(-1j * grid[:, None] * anchor_x[None, :]) @ (wt * r))
        out_global = {"global_anchor_pos": -33.0, "global_anchor_weight": 36.0, "global_bin": int(np.argmax(X)), "global_gain": flat(gg[rows])}
    case.update({"kind": "payload", "half_in": half, "nv_train": NV_TRAIN, "rows": rows, "rho": fl(rho), "ramp_bin": k, "ramp_nfft": nfft,
                 "halves": halves, "loo": [fl(v) for v in py_loo(z, pos, ref, halves)], "adaptive_half": int(hw), "adaptive_nv": fl(nv),
                 "adaptive_gain": flat(g[rows]), "plain_half": 4, "plain_gain": flat(g_plain[rows])})
    case.update(out_global)
    return case


@contextlib.contextmanager
def rx_hdr_ref(ref):
    """analysis.rx_v1._HDR_REF set to the float32-rounded reference of a case for the duration of the block, then restored (task 0079 item 1:
    the rebinding was left behind, so every later in-process decode of the test session used the rounded reference)."""
    from analysis import rx_v1 as RX
    old = RX._HDR_REF
    RX._HDR_REF = ref
    try:
        yield RX
    finally:
        RX._HDR_REF = old


def header_expect(case, z, pos, ref, n):
    from analysis import rx_v1 as RX
    from analysis import rx_v1_eq as EQ
    rows = rows_for(n, pos)
    with rx_hdr_ref(ref):
        g = EQ.track_global(z, RX._HDR_PIL, RX._HDR_REF, -(RX.F.PREAMBLE_LEN + 1) / 2, RX.F.PREAMBLE_LEN)
        gl = EQ.track(z, RX._HDR_PIL, RX._HDR_REF, RX.HDR_HALF)
        w = min(len(RX._HDR_PIL), 2 * RX.HDR_HALF + 1)
        vg = RX.pilot_noise(z / g, RX._HDR_PIL, RX._HDR_REF, 1e9, NV_TRAIN)
        vl = float(np.mean(np.abs(z[RX._HDR_PIL] / gl[RX._HDR_PIL] - RX._HDR_REF) ** 2) / (1 - 1 / w) ** 2)
        gsel = RX.header_gain(z, NV_TRAIN)
        local = bool(gsel is not g and np.array_equal(gsel, gl) and not np.array_equal(gl, g))
        # the NV_RAW noise of header_stage (z is the equaliser output, the chosen gain divides nothing here)
        nv = float(np.mean(np.abs(z[RX._HDR_PIL] - gsel[RX._HDR_PIL] * RX._HDR_REF) ** 2) / (1 - 1 / len(RX._HDR_PIL)) ** 2)
    rho, k, nfft = py_ramp(z, pos, ref)
    case.update({"kind": "header", "nv_train": NV_TRAIN, "rows": rows, "rho": fl(rho), "ramp_bin": k, "ramp_nfft": nfft, "vg": fl(vg), "vl": fl(vl), "local": local,
                 "nv": fl(nv), "gain": flat(gsel[rows]), "global_gain": flat(g[rows]), "local_gain": flat(gl[rows]), "ratio": fl(vl / vg)})
    return case


def make_gain(t, rng, kind, rho_c=0.0, fd=0.0, depth=0.5, header=False):
    """Complex channel gain at the symbol indices t (symbol rate 28300 / s for the Doppler phase). header: the equaliser has unit gain at the preamble
    (the anchor of track_global at -32.5): amplitude about 1, phase 0 there; payload: any gain."""
    if header:
        g0 = (0.93 + 0.14 * rng.random()) * np.exp(1j * rho_c * 32.5)
    else:
        g0 = (0.6 + 0.9 * rng.random()) * np.exp(1j * rng.uniform(-np.pi, np.pi))
    base = g0 * np.exp(1j * rho_c * t)
    if kind == "static":
        return base
    phi = rng.uniform(0, 2 * np.pi)
    return base * (1 + depth * np.exp(1j * (2 * np.pi * fd * t / 28300.0 + phi)))


def noisy(g, ref, sigma, rng):
    """z at the pilots = g ref + noise (complex Gaussian, sigma total standard deviation relative to |ref|)."""
    nz = (rng.standard_normal(len(g)) + 1j * rng.standard_normal(len(g))) * sigma / np.sqrt(2)
    return g * ref + nz * np.abs(ref)


def bisect_flip(fn, lo, hi, iters=70):
    """lo, hi with fn(lo) != fn(hi): the bracket after bisection (adjacent float values in the end)."""
    flo = fn(lo)
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        if fn(mid) == flo:
            lo = mid
        else:
            hi = mid
    return lo, hi


def gen_inputs(n_data, spacing, bps, seed, sigma, g0, rho_c, fd, depth, phi):
    """(z over the burst, pos, ref, signs, ref part) of a generated case (see generated_case)."""
    from gen_cpp_rx_vectors import xorshift_values
    mask, pos = layout(n_data, spacing)
    ref_info = pilot_ref(len(pos), bps)
    ref32 = ref_info[0]
    t = pos.astype(float)
    w = 2.0 * np.pi * fd / 28300.0
    g = g0 * np.exp(1j * rho_c * t) * (1.0 + depth * np.exp(1j * (w * t + phi)))
    u = xorshift_values(seed, 2 * len(pos)).astype(float)
    zp = g * ref32 + sigma * (u[0::2] + 1j * u[1::2]) * abs(ref32[0])
    z = np.zeros(len(mask), complex)
    z[pos] = c32(zp)
    return z, pos, ref32, ref_info


def generated_case(name, n_data, spacing, bps, seed, sigma, g0, rho_c, fd, depth, phi, half, with_global):
    """A case the C++ test rebuilds itself (big pilot counts, bisected cases): z = ref g(t) + sigma (u1 + j u2) |ref| with xorshift32 uniform values u (the
    stream of gen_cpp_rx_vectors.xorshift_values, two per pilot), g(t) = g0 exp(j rho_c t) (1 + depth exp(j (2 pi fd t / 28300 + phi))), all in double, rounded
    to float32."""
    z, pos, ref32, ref_info = gen_inputs(n_data, spacing, bps, seed, sigma, g0, rho_c, fd, depth, phi)
    case = {"name": name, "generated": True, "n_data": n_data, "spacing": spacing, "n": len(z), "pilots": len(pos), "signs": ref_info[1], "ref_re": fl(ref_info[2][0]),
            "ref_im": fl(ref_info[2][1]), "seed": seed, "sigma": sigma, "g0_re": g0.real, "g0_im": g0.imag, "rho_c": rho_c, "fd": fd, "depth": depth, "phi": phi}
    return payload_expect(case, z, pos, ref32, half, len(z), with_global)


def build_tracking():
    with np.errstate(all="ignore"):
        return _build_tracking()


def _build_tracking():
    from analysis import rx_v1 as RX
    from analysis import rx_v1_eq as EQ
    from sounder import frame_v1 as F
    rng = np.random.default_rng(SEED)
    cases = []
    hdr_ref = pilot_ref(14, 2)

    # ---------------------------------------------------------------- header cases
    def header_case(name, g_fun, sigma, seed_extra):
        r = np.random.default_rng(SEED + seed_extra)
        pos = np.flatnonzero(F.pilot_mask(182))
        zp = noisy(g_fun(pos.astype(float), r), hdr_ref[0], sigma, r)
        case, z, pos, ref = case_common(name, 182, 16, 2, zp, hdr_ref)
        return header_expect(case, z, pos, ref, case["n"])

    for i, (rho_c, sigma) in enumerate([(0.0, 0.02), (0.0, 0.3), (0.004, 0.05), (-0.015, 0.1), (0.05, 0.05), (0.19, 0.02), (-0.19, 0.4)]):
        cases.append(header_case(f"header_static_rho{rho_c}_sigma{sigma}", lambda t, r, rc=rho_c: make_gain(t, r, "static", rho_c=rc, header=True), sigma, 100 + i))
    for i, (fd, depth, sigma) in enumerate([(13.4, 0.3, 0.03), (60.0, 0.4, 0.05), (120.0, 0.5, 0.02), (250.0, 0.6, 0.1)]):
        cases.append(header_case(f"header_doppler_fd{fd}_depth{depth}", lambda t, r, f=fd, d=depth: make_gain(t, r, "dop", rho_c=0.002, fd=f, depth=d, header=True), sigma, 200 + i))

    # near the 0.8 ratio: the depth of a Doppler drift is bisected until the decision flips
    def local_flag(depth, seed, sigma, fd):
        r = np.random.default_rng(seed)
        pos = np.flatnonzero(F.pilot_mask(182))
        zp = noisy(make_gain(pos.astype(float), r, "dop", rho_c=0.001, fd=fd, depth=depth, header=True), hdr_ref[0], sigma, r)
        z = np.zeros(196, complex)
        z[pos] = c32(zp)
        with rx_hdr_ref(hdr_ref[0]):
            g = EQ.track_global(z, RX._HDR_PIL, RX._HDR_REF, -(F.PREAMBLE_LEN + 1) / 2, F.PREAMBLE_LEN)
            gl = EQ.track(z, RX._HDR_PIL, RX._HDR_REF, RX.HDR_HALF)
            w = 5
            vg = RX.pilot_noise(z / g, RX._HDR_PIL, RX._HDR_REF, 1e9, NV_TRAIN)
            vl = float(np.mean(np.abs(z[RX._HDR_PIL] / gl[RX._HDR_PIL] - RX._HDR_REF) ** 2) / (1 - 1 / w) ** 2)
        return vl < 0.8 * vg

    for j, (seed_extra, sigma, fd) in enumerate([(300, 0.05, 40.0), (301, 0.1, 90.0), (302, 0.03, 20.0)]):
        flag = lambda d, s=SEED + seed_extra, sg=sigma, f=fd: local_flag(d, s, sg, f)   # noqa: E731
        if flag(0.0) == flag(0.9):
            continue
        lo, hi = bisect_flip(flag, 0.0, 0.9)
        for tag, depth in (("below", lo), ("above", hi), ("far_below", lo * 0.9), ("far_above", hi * 1.1)):
            cases.append(header_case(f"header_near08_{j}_{tag}", lambda t, r, d=depth, f=fd: make_gain(t, r, "dop", rho_c=0.001, fd=f, depth=d, header=True), sigma, seed_extra))

    # ---------------------------------------------------------------- payload cases
    def payload_case(name, n_data, spacing, bps, g_fun, sigma, seed_extra, half):
        r = np.random.default_rng(SEED + seed_extra)
        mask, pos = layout(n_data, spacing)
        ref_info = pilot_ref(len(pos), bps)
        zp = noisy(g_fun(pos.astype(float), r), ref_info[0], sigma, r)
        case, z, pos, ref = case_common(name, n_data, spacing, bps, zp, ref_info)
        return payload_expect(case, z, pos, ref, half, case["n"])

    spec = [("slow", 16, 4, 600, 0.0, 0.0, 0.0, 0.03, 12), ("slow_ramp", 16, 4, 800, 0.003, 0.0, 0.0, 0.05, 12), ("ramp", 8, 2, 400, -0.02, 0.0, 0.0, 0.1, 12),
            ("wrap", 16, 2, 600, 0.19, 0.0, 0.0, 0.05, 12), ("wrap_neg", 32, 6, 3000, -0.095, 0.0, 0.0, 0.03, 9),
            ("doppler_slow", 16, 4, 1500, 0.002, 13.4, 0.5, 0.05, 12), ("doppler_fast", 16, 4, 1500, 0.0, 120.0, 0.5, 0.05, 12),
            ("doppler_vfast", 8, 2, 1500, 0.001, 400.0, 0.6, 0.1, 12), ("fade", 16, 4, 1500, 0.0, 30.0, 0.97, 0.03, 12),
            ("noisy", 72, 4, 3000, 0.001, 20.0, 0.3, 0.6, 4), ("long", 16, 2, 3000, 0.001, 50.0, 0.4, 0.2, 12), ("ramp_large", 72, 6, 12000, 0.04, 8.0, 0.3, 0.05, 4),
            ("many", 8, 2, 1200, 0.0005, 70.0, 0.4, 0.2, 12), ("spacing32_fast", 32, 4, 5000, -0.01, 150.0, 0.5, 0.1, 5)]
    for i, (tag, spacing, bps, n_data, rho_c, fd, depth, sigma, half) in enumerate(spec):
        kind = "static" if fd == 0.0 else "dop"
        cases.append(payload_case(f"payload_{tag}", n_data, spacing, bps,
                                  lambda t, r, rc=rho_c, f=fd, d=depth, k=kind: make_gain(t, r, k, rho_c=rc, fd=f, depth=d), sigma, 400 + i, half))
    # few pilots: 2, 3, 4 (no ramp estimate), 5, 6, 7 pilots, spacing 16
    for i, n_data in enumerate((5, 20, 45, 60, 75, 90)):
        cases.append(payload_case(f"payload_few_{n_data}", n_data, 16, 4, lambda t, r: make_gain(t, r, "dop", rho_c=0.003, fd=40.0, depth=0.3), 0.08, 500 + i, 12))
    # a single data symbol: two pilots; and a pilot spacing of 8 with 12 pilots
    cases.append(payload_case("payload_two_pilots", 1, 16, 2, lambda t, r: make_gain(t, r, "static", rho_c=0.01), 0.05, 520, 12))

    # half-window choices: the Doppler frequency scanned for a change of the chosen half window, then bisected at the 1.1 tolerance (generated cases)
    G0 = 0.9 * np.exp(0.3j)

    def chosen(fd, seed, spacing, n_data, sigma):
        z, pos, ref, _ = gen_inputs(n_data, spacing, 4, seed, sigma, G0, 0.001, fd, 0.5, 0.4)
        halves = [h for h in RX.TRACK_HALVES if h < 12] + [12]
        return EQ.track_adaptive(z, pos, ref, halves, RX.ADAPT_TOL)[1]
    seen = set()
    j = 0
    for seed_extra, spacing, n_data, sigma in ((600, 16, 1500, 0.3), (601, 16, 1500, 0.6), (602, 32, 3000, 0.3), (603, 32, 3000, 0.6)):
        fds = np.geomspace(2.0, 600.0, 60)
        halves_seen = [chosen(f, SEED + seed_extra, spacing, n_data, sigma) for f in fds]
        for a in range(len(fds) - 1):
            if halves_seen[a] != halves_seen[a + 1] and (halves_seen[a], halves_seen[a + 1]) not in seen and len(seen) < 8:
                seen.add((halves_seen[a], halves_seen[a + 1]))
                lo, hi = bisect_flip(lambda f: chosen(f, SEED + seed_extra, spacing, n_data, sigma), float(fds[a]), float(fds[a + 1]))
                for tag, f in (("lo", lo), ("hi", hi)):
                    cases.append(generated_case(f"payload_half_{halves_seen[a]}_{halves_seen[a + 1]}_{j}_{tag}", n_data, spacing, 4, SEED + seed_extra, sigma, G0, 0.001, f,
                                                0.5, 0.4, 12, True))
                j += 1

    # big pilot counts (FFT sizes above 4096: 600 pilots -> 8192, 2300 -> 32768, the longest burst 9085 -> 131072); rebuilt by the C++ test from the parameters
    cases.append(generated_case("payload_gen_600_pilots", 9600, 16, 4, SEED + 700, 0.1, 0.9 * np.exp(0.4j), 0.002, 30.0, 0.3, 0.7, 12, True))
    cases.append(generated_case("payload_gen_2300_pilots", 18400, 8, 2, SEED + 701, 0.2, 1.1 * np.exp(-1.0j), -0.004, 8.0, 0.4, 2.0, 12, False))
    cases.append(generated_case("payload_gen_9085_pilots_longest_burst", 63584, 8, 2, SEED + 702, 0.15, 0.8 * np.exp(2.0j), 0.0007, 60.0, 0.5, -1.0, 12, False))

    # ---------------------------------------------------------------- stored real bursts (inputs read from the committed files)
    import json
    bursts = json.loads((STORED / "bursts.json").read_text())["rx"]
    stored = []
    for name, v in bursts.items():
        hs = v["header_stage"]
        z = np.fromfile(STORED / hs["z_file"], "<c8").astype(complex)
        pos = np.flatnonzero(F.pilot_mask(182))
        entry = {"name": name, "kind": "header", "z_file": "sim/vectors/stages/" + hs["z_file"]}
        entry.update(header_expect({}, z, pos, hdr_ref[0], len(z)))
        entry.update({"n_data": 182, "spacing": 16, "n": len(z), "signs": hdr_ref[1], "ref_re": fl(hdr_ref[2][0]), "ref_im": fl(hdr_ref[2][1])})
        stored.append(entry)
        ps = v.get("payload_stage")
        if ps:
            z = np.fromfile(STORED / ps["z_file"], "<c8").astype(complex)
            n_data = ps["n_data"]
            mask, pos = layout(n_data, 16)
            assert len(mask) == len(z)
            bps = 4 if "16qam" in name else 6
            ref_info = pilot_ref(len(pos), bps)
            entry = {"name": name, "z_file": "sim/vectors/stages/" + ps["z_file"], "n_data": n_data, "spacing": 16, "n": len(z), "pilots": len(pos),
                     "signs": ref_info[1], "ref_re": fl(ref_info[2][0]), "ref_im": fl(ref_info[2][1])}
            payload_expect(entry, z, pos, ref_info[0], 12, len(z))
            stored.append(entry)
    return {"kind": "tracking", "generator": "tools/gen_cpp_tracking_vectors.py", "seed": SEED, "stored": "sim/vectors/stages/rx_stages.json, bursts.json",
            "tolerances": {"gain": 1e-5, "nv": 1e-5, "rho": 1e-5, "decision_tie": 1e-6}, "cases": cases, "stored_bursts": stored}, {}
