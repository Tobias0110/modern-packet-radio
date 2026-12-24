# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0075 item 3b: vectors for the C++ soft demapper and the batch decode chain (cpp/src/rx/demap.h, payload_decode.h, header_decode.h):
kind "rx_decode" (cpp/tests/vectors/rx_decode.json + rx_decode_y.cf32, rx_decode_nv.f32, rx_decode_llr.f32). Called by tools/gen_cpp_rx_vectors.py
(build_rx_decode); nothing is written here. Reference = the Python INTEGER path: modem.fec.soft_demap (float64 on the float32-rounded input),
sim/viterbi_int.py adaptive_scale + quantise + viterbi_int through fec.decode_blocks with precision.VITERBI = make_decoder() (the C++ integer decoder is
normative, owner 2026-11-17 option B; the Python default float Viterbi is NOT the reference), analysis/rx_v1.py _cw_jobs / _decode_jobs, sounder/frame_v1.py
descramble / ack_bitmap / Header.unpack.

Cases (all inputs are float32-rounded before Python sees them; seeded; every number is stored):
  codeword  one codeword, (mode, K, symbols without pilots, noise variance scalar or per symbol): the float64 LLRs of the kept bits (stored as float32),
            the quantiser scale, the int8 values in transmission order, the decoded info bits. Groups: ok (decodes to the info), bad (decode fails), edge (QPSK
            symbols built so that every kept LLR x scale lies exactly on a .5 quantiser boundary, up to the clip edge 126.5 / 127.5: ties by construction).
  payload   a payload block with pilots (spacing 8 / 16 / 32 / 72) in all 11 modes, a decodable and a failing SNR, two multi-codeword ones: user bytes,
            CRC results, ACK bitmap, all info bits. The generator re-draws the noise until no quantiser product lies within MARGIN of a .5 boundary
            (so the expected decisions are not float32 ties; the codeword cases carry the tie exercises).
  header    a header block (196 symbols with pilots): clean, noisy, an ACK, pure noise (bad first cell), a version 2 header with a valid CRC; the
            ambiguity rounds of receive() as groups of cases with the index of the candidate that stays.
Compare (cpp/tests/rx_decode_vectors.cpp): LLR within the float32 bound of the demapper, quantiser values equal except ties (cpp/tools/tie_rule.h kinds
quantiser half edge / clip edge / llr sign, counted and reported), decoded bits, CRC results, bitmap and header fields exact.
"""
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

SEED = 75040
MARGIN = 1e-4          # of one quantiser step: expected decisions are at least this far from a .5 boundary (payload and header cases)
SPACINGS = (16, 8, 32, 72)


def fl(x):
    return float("%.9g" % x)


class Store:
    """The three binary side files (concatenated complex64 symbols, float32 noise variances, float32 LLRs)."""

    def __init__(self):
        self.y, self.nv, self.llr = [], [], []
        self.n_y = self.n_nv = self.n_llr = 0

    def add_y(self, y):
        y = np.asarray(y, np.complex64).ravel()
        self.y.append(y)
        off, self.n_y = self.n_y, self.n_y + len(y)
        return off

    def add_nv(self, nv):
        nv = np.asarray(nv, np.float32).ravel()
        self.nv.append(nv)
        off, self.n_nv = self.n_nv, self.n_nv + len(nv)
        return off

    def add_llr(self, llr):
        llr = np.asarray(llr, np.float32).ravel()
        self.llr.append(llr)
        off, self.n_llr = self.n_llr, self.n_llr + len(llr)
        return off

    def files(self):
        return {"rx_decode_y.cf32": np.concatenate(self.y).astype("<c8").tobytes(), "rx_decode_nv.f32": np.concatenate(self.nv).astype("<f4").tobytes(),
                "rx_decode_llr.f32": np.concatenate(self.llr).astype("<f4").tobytes()}


def hexbits(bits):
    return np.packbits(np.asarray(bits, np.uint8)).tobytes().hex()


def py_codeword(y, nv, k, md):
    """Reference chain of one codeword on float32-rounded inputs: dict(llr, scale, q_tx, bits, v_margin)."""
    from modem import fec, precision as PR
    from sim import viterbi_int as VI
    md = fec.mode(md)
    y = np.asarray(y, np.complex64).astype(complex)
    nv = np.asarray(nv, np.float32).astype(float)
    n_tx = fec.coded_bits(k, md["rate"])
    llr = fec.soft_demap(y, nv, md["bits_per_symbol"])[:n_tx]
    full = fec.depuncture(fec.deinterleave(llr), md["rate"], 2 * (k + fec.TAIL))
    scale = float(VI.adaptive_scale(full, 8, 0.5)[0])
    q_full = VI.quantise(full, 8, scale)
    bits_manual = VI.viterbi_int(q_full, k)
    PR.configure(viterbi=VI.make_decoder())
    try:
        bits = fec.decode_blocks(y[None], nv[None], k, md)[0]
    finally:
        PR.reset()
    assert np.array_equal(bits, bits_manual)
    q_kept = q_full[fec.puncture_mask(len(q_full), md["rate"])]
    q_tx = fec.interleave(q_kept)
    v = np.abs(llr) * scale
    d = np.abs(v - (np.floor(v) + 0.5))
    return {"llr": llr, "scale": scale, "q_tx": q_tx.astype(np.int8), "bits": bits, "margin": float(d.min()) if len(d) else 1.0, "n_tx": n_tx}


def rnd_noise(rng, n):
    return rng.standard_normal(n) + 1j * rng.standard_normal(n)


def noisy(rng, s, nv, jitter):
    """symbols + complex noise of variance nv (x a per-symbol factor 0.7..1.4 when jitter), float32-rounded; returns (y, nv per symbol)."""
    nvs = np.full(len(s), nv) * (np.exp(rng.uniform(np.log(0.7), np.log(1.4), len(s))) if jitter else 1.0)
    nvs = nvs.astype(np.float32)
    y = (s + np.sqrt(nvs.astype(float) / 2) * rnd_noise(rng, len(s))).astype(np.complex64)
    return y, nvs


NV_GUESS_DB = {2: 6.0, 4: 13.0, 6: 19.0}    # Es/N0 start for a decodable codeword, by bits per symbol (rate adds below)


def start_nv(md):
    r = {"1/2": 0.0, "2/3": 1.5, "3/4": 2.5, "5/6": 4.0}[md["rate"]]
    return 10 ** (-(NV_GUESS_DB[md["bits_per_symbol"]] + r) / 10)


def edge_symbols(rng, md, k):
    """QPSK symbols whose kept LLRs x quantiser scale lie on .5 boundaries: LLR = -4 a c / nv is linear in a, so |a| = odd / 128 with mean(odd) = 127
    gives |v| = 63.5 |a| / mean|a| = odd / 2 (the sum of N odd numbers has the parity of N, as 127 N has). The unused pad entry is 0."""
    from modem import fec
    n_tx = fec.coded_bits(k, md["rate"])
    n_sym = -(-n_tx // 2)
    # the kept LLR positions in transmission order are the first n_tx of 2 n_sym entries: entry 2 s = I of symbol s, 2 s + 1 = Q (order of soft_demap)
    odd = rng.integers(1, 128, n_tx) * 2 - 1
    odd[: n_tx // 8] = rng.integers(120, 128, n_tx // 8) * 2 - 1          # a few near the clip edge (253, 255)
    odd[0], odd[1] = 255, 253
    target = 127 * n_tx
    idx = np.arange(2, n_tx - 1)
    for _ in range(100000):
        diff = target - int(odd.sum())
        if diff == 0:
            break
        j = idx[rng.integers(len(idx))]
        step = 2 if diff > 0 else -2
        if 1 <= odd[j] + step <= 255:
            odd[j] += step
    assert odd.sum() == target, (md["name"], odd.sum(), target)
    a = np.zeros(2 * n_sym)
    a[:n_tx] = rng.choice([-1.0, 1.0], n_tx) * odd / 128.0
    return (a[0::2] + 1j * a[1::2]).astype(np.complex64)


def boundary_symbols(rng, md, k):
    """Symbols of an encoded codeword (noise-free) with about every third axis component put on a decision boundary of its axis (0 and the midpoints of
    neighbouring levels) or up to 2 float32 steps beside it: the LLR there is 0 or tiny (zeros are excluded from the quantiser mean). A scan of all
    boundaries of 16- and 64-QAM over +-40 float32 steps found no sign difference between the float32 demapper and float64 (the squared distances
    differ by 4 l delta, far above their rounding), so the tie kind llr_sign stays 0 on real data; the checker tests it on synthetic values."""
    from modem import fec
    s = fec.encode_block(rnd_bits(rng, k), md).astype(np.complex64)
    m = md["bits_per_symbol"] // 2
    L = 1 << m
    norm = np.sqrt(2 * (L * L - 1) / 3)
    bounds = np.array([0.0] + [(2 * i - (L - 1) + 1) / norm for i in range(L - 1) if 2 * i - (L - 1) + 1 > 0], np.float32)
    a = np.stack([s.real, s.imag]).astype(np.float32)
    for ax in range(2):
        for i in np.flatnonzero(rng.random(len(s)) < 0.34):
            b = np.float32(rng.choice(bounds) * rng.choice([-1.0, 1.0]))
            step = int(rng.integers(-2, 3))
            for _ in range(abs(step)):
                b = np.nextafter(b, np.float32(np.inf if step > 0 else -np.inf), dtype=np.float32)
            a[ax, i] = b
    return (a[0] + 1j * a[1]).astype(np.complex64)


def codeword_case(store, name, group, md, k, y, nv, info=None):
    ref = py_codeword(y, nv, k, md)
    nv = np.asarray(nv, np.float32)
    scalar = nv.size == 1
    return {"type": "codeword", "name": name, "group": group, "mode": md["id"], "k": k, "n_sym": len(y), "y_off": store.add_y(y),
            "nv": fl(float(nv[0])) if scalar else None, "nv_off": None if scalar else store.add_nv(nv), "n_tx": ref["n_tx"],
            "llr_off": store.add_llr(ref["llr"]), "scale": ref["scale"], "q_hex": ref["q_tx"].tobytes().hex(), "bits_hex": hexbits(ref["bits"]),
            "equals_info": None if info is None else bool(np.array_equal(ref["bits"], info))}


def rnd_bits(rng, k):
    return rng.integers(0, 2, k).astype(np.uint8)


def codeword_cases(store, rng):
    from modem import fec
    out = []
    for md in fec.MODES:
        # ok: decodes to the info bits (nv lowered 1 dB at a time from the table value until it does)
        k = 56
        info = rnd_bits(rng, k)
        s = fec.encode_block(info, md)
        nv = start_nv(md)
        while True:
            y, nvs = noisy(rng, s, nv, True)
            ref = py_codeword(y, nvs, k, md)
            if np.array_equal(ref["bits"], info) and ref["margin"] > MARGIN:
                break
            nv *= 0.8
        out.append(codeword_case(store, f"ok_{md['name']}", "ok", md, k, y, nvs, info))
    for mid in (0, 3, 4, 7, 8, 10):
        md = fec.MODES[mid]
        k = 40 + 8 * mid
        info = rnd_bits(rng, k)
        s = fec.encode_block(info, md)
        nv = start_nv(md) * 8
        while True:
            y, nvs = noisy(rng, s, nv, False)
            ref = py_codeword(y, nvs, k, md)
            if not np.array_equal(ref["bits"], info) and ref["margin"] > MARGIN:
                break
            nv *= 1.25
        out.append(codeword_case(store, f"bad_{md['name']}", "bad", md, k, y, nvs, info))
    for mid, k, nv in ((0, 64, 0.25), (1, 64, 0.5), (3, 64, 0.125), (0, 100, 0.25)):
        md = fec.MODES[mid]
        y = edge_symbols(rng, md, k)
        out.append(codeword_case(store, f"edge_{md['name']}_k{k}", "edge", md, k, y, np.array([nv], np.float32)))
    for mid, k in ((4, 56), (8, 56), (5, 80)):
        md = fec.MODES[mid]
        y = boundary_symbols(rng, md, k)
        nvs = (0.2 * np.exp(rng.uniform(-0.5, 0.5, len(y)))).astype(np.float32)
        out.append(codeword_case(store, f"boundary_{md['name']}_k{k}", "boundary", md, k, y, nvs))
    return out


def payload_block(rng, md, user, seq, spacing, nv, jitter):
    from sounder import frame_v1 as F
    data = F.encode_payload(user, seq, md)
    block = F.insert_pilots(data, md["bits_per_symbol"], spacing)
    return noisy(rng, block, nv, jitter)


def py_payload(y, nvs, md, user_len_bytes, seq, spacing):
    """analysis/rx_v1.py: data / nv without pilots, _cw_jobs, _decode_jobs (integer Viterbi), F.descramble, F.ack_bitmap."""
    from analysis import rx_v1 as R
    from modem import fec, precision as PR
    from sim import viterbi_int as VI
    from sounder import frame_v1 as F
    length = F.payload_length(user_len_bytes)
    lay = F.payload_layout(length, md)
    mask = F.pilot_mask(lay["n_data"], spacing)
    assert len(mask) == len(y)
    data = np.asarray(y, np.complex64).astype(complex)[~mask]
    nv = np.asarray(nvs, np.float32).astype(float)[~mask]
    jobs = {}
    R._cw_jobs(jobs, 0, md, {"layout": lay}, data, nv)
    PR.configure(viterbi=VI.make_decoder())
    try:
        decoded = R._decode_jobs(jobs)
    finally:
        PR.reset()
    bits = np.concatenate([decoded[(0, c)] for c in range(len(lay["bytes"]))])
    user, cw_ok = F.descramble(bits, seq)
    # margins of the quantiser products of every codeword
    margin, i = 1.0, 0
    for nb, ns in zip(lay["bytes"], lay["symbols"]):
        ref = py_codeword(data[i:i + ns].astype(np.complex64), nv[i:i + ns].astype(np.float32), 8 * nb, md)
        margin = min(margin, ref["margin"])
        i += ns
    return {"length": length, "user": user, "cw_ok": cw_ok, "bitmap": F.ack_bitmap(cw_ok), "bits": bits, "margin": margin, "n_cw": len(lay["bytes"])}


def payload_cases(store, rng):
    from modem import fec
    from sounder import frame_v1 as F
    out = []
    plan = []
    for md in fec.MODES:
        plan.append((md, 24, "ok"))
        plan.append((md, 24, "bad"))
    plan += [(fec.MODES[10], 600, "ok"), (fec.MODES[9], 497, "ok"), (fec.MODES[9], 497, "bad")]
    for n, (md, n_user, kind) in enumerate(plan):
        spacing = SPACINGS[n % 4]
        seq = int(rng.integers(0, 65536))
        user = rng.integers(0, 256, n_user).astype(np.uint8).tobytes()
        nv = start_nv(md) * (0.7 if kind == "ok" else 12.0)
        for _ in range(200):
            y, nvs = payload_block(rng, md, user, seq, spacing, nv, True)
            ref = py_payload(y, nvs, md, n_user, seq, spacing)
            good = all(ref["cw_ok"]) and ref["user"] == user
            if ref["margin"] > MARGIN and (good if kind == "ok" else not all(ref["cw_ok"])):
                break
            nv *= 0.85 if kind == "ok" else 1.2
        else:
            raise RuntimeError(f"payload case {n} ({md['name']}, {kind}): no suitable noise level")
        out.append({"type": "payload", "name": f"{kind}_{md['name']}_{n_user}B_sp{spacing}", "group": kind, "mode": md["id"], "length": ref["length"], "seq": seq,
                    "spacing": spacing, "n_block": len(y), "y_off": store.add_y(y), "nv_off": store.add_nv(nvs), "n_cw": ref["n_cw"],
                    "user_hex": ref["user"].hex(), "cw_ok": [bool(b) for b in ref["cw_ok"]], "bitmap": ref["bitmap"], "bits_hex": hexbits(ref["bits"]),
                    "user_equals_sent": bool(ref["user"] == user)})
    return out


def py_header(y, nvs):
    """analysis/rx_v1.py receive(): z[~_HDR_MASK], decode_blocks(HEADER_MODE), Header.unpack."""
    from analysis import rx_v1 as R
    from modem import fec, precision as PR
    from sim import viterbi_int as VI
    from sounder import frame_v1 as F
    from sounder.coding import bits_to_bytes
    z = np.asarray(y, np.complex64).astype(complex)[~R._HDR_MASK]
    nv = np.asarray(nvs, np.float32).astype(float)[~R._HDR_MASK]
    PR.configure(viterbi=VI.make_decoder())
    try:
        bits = fec.decode_blocks(z[None], nv[None], 8 * F.HEADER_BYTES, F.HEADER_MODE)[0]
    finally:
        PR.reset()
    h = F.Header.unpack(bits_to_bytes(bits))
    ref = py_codeword(z.astype(np.complex64), nv.astype(np.float32), 8 * F.HEADER_BYTES, F.HEADER_MODE)
    return h, bits_to_bytes(bits), ref["margin"]


def header_fields(h):
    """The Header fields; source only for a valid CRC (a garbage callsign field decodes to U+FFFD in Python, which the C++ JSON reader does not take)."""
    return {"type": h.type, "version": h.version, "source": h.source if h.crc_ok else None, "dest": h.dest, "seq": h.seq, "mode": h.mode, "rate": h.rate, "length": h.length,
            "ack": h.ack, "sinr": h.sinr, "src_ssid": h.src_ssid, "crc_ok": bool(h.crc_ok)}


def header_symbols(rng, h, nv, jitter=True, junk=False):
    from sounder import frame_v1 as F
    from modem import fec
    from sounder.coding import bytes_to_bits
    s = F.insert_pilots(fec.encode_block(bytes_to_bits(h.pack()), F.HEADER_MODE), 2)
    if junk:
        s = np.zeros(len(s), complex)
    return noisy(rng, s, nv, jitter)


def header_cases(store, rng):
    from sounder import frame_v1 as F
    hs = [("clean", F.Header(source="OE3TEC", dest="DB0XYZ", seq=4711, mode=7, rate=0, length=304), 0.05),
          ("noisy", F.Header(source="OE3TEC", dest=F.BROADCAST, seq=65535, mode=10, rate=2, length=7936 + 64, sinr=120), 0.5),
          ("ack", F.ack_for(F.Header(source="DB0XYZ", seq=77), [True, False, True, True], "OE3TEC", 17.3), 0.2),
          ("version2", F.Header(source="OE3TEC", version=2, seq=5, mode=3, length=40), 0.1)]
    cases = []

    def add(name, y, nvs, group=None):
        h, raw, margin = py_header(y, nvs)
        cases.append({"type": "header", "name": name, "y_off": store.add_y(y), "nv_off": store.add_nv(nvs), "bytes_hex": raw.hex(), "fields": header_fields(h),
                      "accepted": bool(h.crc_ok and h.version == F.VERSION), "margin": margin})
        return len(cases) - 1

    for name, h, nv in hs:
        for _ in range(200):
            y, nvs = header_symbols(rng, h, nv)
            if py_header(y, nvs)[2] > MARGIN:
                break
        add(name, y, nvs)
    # pure noise (a bad first cell): the CRC fails with probability 1 - 2^-16
    for _ in range(200):
        y, nvs = header_symbols(rng, hs[0][1], 1.0, junk=True)
        if py_header(y, nvs)[2] > MARGIN and not py_header(y, nvs)[0].crc_ok:
            break
    add("noise", y, nvs)
    # the same header at a SNR where the CRC fails (one more bad cell with structure)
    for nv in (1.5, 2.0, 3.0, 4.0):
        for _ in range(100):
            y, nvs = header_symbols(rng, hs[0][1], nv)
            h, _, margin = py_header(y, nvs)
            if margin > MARGIN and not h.crc_ok:
                break
        if not h.crc_ok:
            break
    add("noisy_fail", y, nvs)
    return cases


def header_rounds(cases):
    """receive(): over up to 3 rounds the candidate replaces the kept header when there is none or it has a valid CRC and the kept one has not; the rounds
    stop at a header with a valid CRC and the right version. Returns [{"cands": [...], "kept": index, "accepted": bool, "rounds": n}]."""
    from sounder import frame_v1 as F
    names = {c["name"]: i for i, c in enumerate(cases)}
    seqs = [["noise", "clean"], ["noise", "version2", "clean"], ["noise", "noisy_fail", "noise"], ["clean", "noise", "noise"], ["noisy_fail", "version2", "ack"]]
    out = []
    for seq in seqs:
        kept = None
        rounds = 0
        for r, name in enumerate(seq):
            rounds = r + 1
            c = cases[names[name]]
            crc_ok = c["fields"]["crc_ok"]
            if kept is None or (crc_ok and not cases[kept]["fields"]["crc_ok"]):
                kept = names[name]
            k = cases[kept]["fields"]
            if k["crc_ok"] and k["version"] == F.VERSION:
                break
        k = cases[kept]["fields"]
        out.append({"cands": [names[n] for n in seq], "kept": kept, "accepted": bool(k["crc_ok"] and k["version"] == F.VERSION), "rounds": rounds})
    return out


def build_rx_decode():
    rng = np.random.default_rng(SEED)
    store = Store()
    cases = codeword_cases(store, rng) + payload_cases(store, rng)
    hdr = header_cases(store, rng)
    j = {"kind": "rx_decode", "generator": "tools/gen_cpp_rx_decode_vectors.py", "seed": SEED, "reference": "Python integer path (sim/viterbi_int.py make_decoder), not the float Viterbi",
         "files": {"y": "rx_decode_y.cf32", "nv": "rx_decode_nv.f32", "llr": "rx_decode_llr.f32"}, "margin": MARGIN,
         "tolerances": {"llr": "float32 bound of the demapper: 4e-7 x 2 (|y| + 2) / nv", "q": "equal except ties of cpp/tools/tie_rule.h (counted per kind)",
                        "bits_crc_bitmap_header": "exact (cases without a tie); with a tie the C++ decoder on the Python q must give the Python bits"},
         "cases": cases, "header_cases": hdr, "header_rounds": header_rounds(hdr)}
    return j, store.files()
