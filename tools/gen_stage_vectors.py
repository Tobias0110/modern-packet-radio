# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Stage test vectors for the C++ port (task 0053 item 4, docs/cpp-port/spec-readiness-20261104.md).

    python3 tools/gen_stage_vectors.py [--out DIR]     writes sim/vectors/stages/ (default), about 0.5 MB, fixed seeds, a few seconds

Files (language neutral: JSON, float32 interleaved I/Q ".cf32", float32 ".f32"):
  tx_stages.json    CRC-16 / CRC-32, callsign hash, SINR byte, PRBS-9 / PRBS-15 / scrambler, Frank sequences, pilots, codeword split,
                    payload framing, convolutional code, puncturing, interleaver, Gray mapping, encode_block per mode, header packing
                    and the coded header symbols, shaping of a symbol string
  pulse_taps.json   transmit pulse taps (plain RRC and Kaiser beta 6) at 8 / 16 / 32 samples per symbol, the Kaiser window
  rx_stages.json    soft demapper, Viterbi, decode_block, equalizer training / selection, pilot tracking, Lagrange interpolation, SINR,
                    pilot noise, half window
  burst_*.cf32/.json  complete bursts: TX (noise-free, `burst_tx_*`) and RX (`burst_rx_*`: recording with lead-in, noise, CFO, sample-clock
                    offset, plus the expected header stage output, payload stage output, decoded fields and SINR values)
  idle_stages.json + idle_*_fused.cf32   idle-receiver front end of the C++ port (ADR 0025 addendum 2026-11-06, task 0057 item 3): the fused stream
                    (125-tap channel filter as decimating filter, every 4th filtered sample; `analysis/idle_load_0054.py` FRONT_ENDS["fused"])
                    of two stored RX recordings, the power edges on it and the decisions of gate B (64 bins, thr 0.20) and gate D (thr 0.17)
The test `tests/test_stage_vectors.py` regenerates everything into a temporary folder and compares it with the stored files (integers and
bits exactly, floats with the tolerances stated in docs/cpp-port/spec-readiness-20261104.md). The Python code is not changed by this tool.
"""
import argparse
import hashlib
import json
import sys
import zlib
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from analysis import rx_v1, synth_v1  # noqa: E402
from analysis import rx_v1_eq as EQ  # noqa: E402
from analysis import rx_v1_sync as S  # noqa: E402
from modem import fec  # noqa: E402
from sounder import coding as C  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
from sounder import qam  # noqa: E402

OUT = REPO / "sim" / "vectors" / "stages"
SEED = 20261104


def cx(a):
    """Complex array -> list of [re, im]."""
    a = np.asarray(a, complex).ravel()
    return [[float(v.real), float(v.imag)] for v in a]


def bits_hex(b):
    return np.packbits(np.asarray(b, np.uint8)).tobytes().hex()


def rnd_bits(rng, n):
    return rng.integers(0, 2, n).astype(np.uint8)


def hdr_dict(h):
    d = h.as_dict() if hasattr(h, "as_dict") else dict(h)
    return {k: (v if isinstance(v, (int, str, bool)) or v is None else float(v)) for k, v in d.items()}


# ------------------------------------------------------------------ TX stages
def tx_stages():
    rng = np.random.default_rng(SEED)
    v = {"seed": SEED}
    v["crc16_ccitt_false"] = [{"data_hex": d.hex(), "crc": C.crc16_ccitt(d)} for d in (b"", b"123456789", b"OE3TEC", b"OE3AAA", bytes(range(32)))]
    v["crc32_zlib"] = [{"data_hex": d.hex(), "crc": zlib.crc32(d)} for d in (b"", b"123456789", b"OE3TEC", bytes(range(64)))]
    v["callsign_hash"] = [{"callsign": c, "hash": F.callsign_hash(c)} for c in ("OE3TEC", "oe3tec ", "OE3AAA", "DL1ABC", "")]
    v["sinr_code"] = [{"db": d, "code": F.sinr_code(d)} for d in (None, -20.0, -10.0, -9.875, -9.874, 0.0, 0.124, 0.125, 12.3, 53.5, 53.6, 60.0)]
    v["sinr_from_code"] = [{"code": c, "db": F.sinr_from_code(c)} for c in (0, 1, 40, 254, 255)]
    p9, p15 = C.prbs9_period(), C.prbs15_period()
    v["prbs9"] = {"period": len(p9), "first64_hex": bits_hex(p9[:64]), "sha256_period_bits": hashlib.sha256(p9.tobytes()).hexdigest()}
    v["prbs15"] = {"period": len(p15), "first64_hex": bits_hex(p15[:64]), "sha256_period_bits": hashlib.sha256(p15.tobytes()).hexdigest()}
    v["scrambler"] = [{"seq": s, "offset": (4099 * s + 1) % 32767, "first64_hex": bits_hex(F.scrambler_bits(s, 64)),
                       "sha256_bits_2000": hashlib.sha256(np.asarray(F.scrambler_bits(s, 2000), np.uint8).tobytes()).hexdigest()}
                      for s in (0, 1, 7, 8, 65535)]
    v["frank"] = {"preamble_8x8": cx(F.PREAMBLE), "training_6x6": cx(F.TRAINING),
                  "definition": "s[k] = exp(2 pi j (k // m) (k % m) / m), k = 0 .. m*m - 1"}
    v["pilot_mask"] = [{"n_data": n, "length": len(F.pilot_mask(n)), "pilot_indices": np.flatnonzero(F.pilot_mask(n)).tolist()}
                       for n in (1, 15, 16, 30, 182, 500)]
    v["pilot_values"] = [{"bps": b, "n": 14, "values": cx(F.pilot_values(14, b))} for b in (2, 4, 6)]
    v["pilot_values_511_wrap"] = {"bps": 2, "n": 515, "tail5": cx(F.pilot_values(515, 2)[-5:])}
    v["segment_amplitude"] = {str(s): F.segment_amplitude(s) for s in (8, 16, 32)}
    v["codeword_split"] = []
    for n in (1, 20, 250, 495, 496, 497, 992, 993, 7936):
        L = F.payload_length(n)
        v["codeword_split"].append({"user": n, "length": L, "sizes": F.codeword_sizes(L), "user_back": F.user_length(L)})
    v["payload_too_long"] = 7937
    for n, key in ((20, "frame_payload_20"), (600, "frame_payload_600")):
        user = F.test_payload(7, n)
        framed = F.frame_payload(user)
        scr = np.asarray(C.bytes_to_bits(framed) ^ F.scrambler_bits(7, 8 * len(framed)), np.uint8)
        v[key] = {"seq": 7, "user_hex": user.hex(), "framed_hex": framed.hex(), "scrambled_hex": bits_hex(scr),
                  "descramble_cw_ok": F.descramble(scr, 7)[1]}
    # corrupted copy: one bit flipped in the second codeword of the 600-byte case
    scr = np.asarray(C.bytes_to_bits(F.frame_payload(F.test_payload(7, 600))) ^ F.scrambler_bits(7, 8 * (600 + 8)), np.uint8)
    scr[8 * 400] ^= 1
    v["descramble_one_error"] = {"scrambled_hex": bits_hex(scr), "cw_ok": F.descramble(scr, 7)[1]}
    info = rnd_bits(rng, 40)
    cod = fec.conv_encode(info)
    v["conv_encode"] = {"generators_octal": [oct(g) for g in fec.G], "info_hex": bits_hex(info), "n_info": 40, "coded_hex": bits_hex(cod),
                        "n_coded": len(cod), "order": "A1 B1 A2 B2 ..., A = 0o133, B = 0o171, 6 zero tail bits"}
    v["puncture"] = {r: {"pattern": list(fec.PUNCT[r]), "kept_hex": bits_hex(fec.puncture(cod, r)), "n_kept": int(len(fec.puncture(cod, r)))}
                     for r in fec.PUNCT}
    v["mapping"] = {}
    for bps in (2, 4, 6):
        idx = np.arange(1 << bps)
        bits = ((idx[:, None] >> np.arange(bps - 1, -1, -1)) & 1).astype(np.uint8)
        v["mapping"][str(bps)] = {"corner_amplitude": float(qam.corner_amplitude(bps)),
                                  "table": [{"bits": int(i), "symbol": cx(s)[0]} for i, s in zip(idx, qam.qam_map(bits.ravel(), bps))]}
    v["modes"] = []
    info = rnd_bits(rng, 40)
    for md in fec.MODES:
        cod = fec.conv_encode(info)
        tx = fec.puncture(cod, md["rate"])
        il = fec.interleave(tx)
        sym = fec.encode_block(info, md)
        v["modes"].append({"id": md["id"], "name": md["name"], "bits_per_symbol": md["bits_per_symbol"], "rate": md["rate"], "info_hex": bits_hex(info),
                           "n_tx_bits": len(tx), "interleaved_hex": bits_hex(il), "n_symbols": len(sym), "symbols": cx(sym),
                           "n_symbols_fn": fec.n_symbols(40, md)})
    v["interleaver_long"] = []
    for md in (fec.MODES[0], fec.MODES[7], fec.MODES[10]):
        K = 8 * 254
        info = np.random.default_rng(SEED + md["id"]).integers(0, 2, K).astype(np.uint8)
        tx = fec.puncture(fec.conv_encode(info), md["rate"])
        sym = fec.encode_block(info, md)
        v["interleaver_long"].append({"mode": md["id"], "K": K, "info_sha256": hashlib.sha256(info.tobytes()).hexdigest(), "n_tx_bits": len(tx),
                                      "interleaved_sha256": hashlib.sha256(np.asarray(fec.interleave(tx), np.uint8).tobytes()).hexdigest(),
                                      "n_symbols": len(sym), "first4": cx(sym[:4]), "last4": cx(sym[-4:])})
    heads = [F.Header(type=F.TYPE_DATA, source="OE3TEC", dest=F.BROADCAST, seq=1, mode=6, rate=0, length=F.payload_length(60), sinr=120),
             F.Header(type=F.TYPE_ACK, source="OE3TEC", dest="OE3AAA", seq=65535, ack=0xA5C3, sinr=F.sinr_code(17.3)),
             F.Header(type=F.TYPE_DATA, source="OE3AAA", dest=0x1234, seq=0, mode=10, rate=2, length=8000, sinr=255, src_ssid=0)]
    v["header"] = []
    for h in heads:
        raw = h.pack()
        back = F.Header.unpack(raw)
        bad = bytearray(raw)
        bad[5] ^= 0x10
        v["header"].append({"fields": hdr_dict(h), "packed_hex": raw.hex(), "unpacked": hdr_dict(back), "crc_ok": back.crc_ok,
                            "bad_crc_ok": F.Header.unpack(bytes(bad)).crc_ok})
    h = heads[1]
    data = fec.encode_block(C.bytes_to_bits(h.pack()), F.HEADER_MODE)
    v["header_block"] = {"header_index": 1, "n_data_symbols": len(data), "n_symbols_with_pilots": len(F.insert_pilots(data, 2)),
                         "symbols": cx(F.insert_pilots(data, 2))}
    sym = F.PREAMBLE[:6]
    v["shape"] = {"symbols": cx(sym), "sps": 8, "default_kaiser": cx(F.shape(sym, 8, F._rrc(8, 16, F.KAISER_BETA))),
                  "plain": cx(F.shape(sym, 8, F._rrc(8, 16, None)))}
    v["ramp"] = {"rc_ramp_16": [float(x) for x in F.ramp_window(16, "rc")]}
    return v


def kaiser_series(M, beta):
    """np.kaiser by the power series of I0, no NumPy Bessel function: the check that a C++ implementation of I0 can reproduce the window."""
    def i0(x):
        s, t, k = 1.0, 1.0, 1
        while t > 1e-18 * s:
            t *= (x / (2 * k)) ** 2
            s += t
            k += 1
        return s
    n = np.arange(M)
    r = 2.0 * n / (M - 1) - 1.0
    return np.array([i0(beta * np.sqrt(max(0.0, 1 - x * x))) for x in r]) / i0(beta)


def pulse_taps():
    v = {"alpha": 0.2, "span_symbols": 16, "kaiser_beta": F.KAISER_BETA,
         "definition": "plain: sounder.pulse.rrc (unit energy). kaiser: plain * np.kaiser(len, beta), divided by sqrt(sum h^2)",
         "taps": {}}
    for sps in F.PAYLOAD_SPS + (F.BASE_SPS,):
        if str(sps) in v["taps"]:
            continue
        plain, kai = F._rrc(sps, 16, None), F._rrc(sps, 16, F.KAISER_BETA)
        v["taps"][str(sps)] = {"n": len(plain), "plain": [float(x) for x in plain], "kaiser6": [float(x) for x in kai]}
    v["kaiser_window_129"] = [float(x) for x in np.kaiser(129, F.KAISER_BETA)]
    return v


# ------------------------------------------------------------------ RX stages
def rx_stages():
    rng = np.random.default_rng(SEED + 1)
    v = {"seed": SEED + 1}
    # soft demapper
    v["soft_demap"] = []
    for bps in (2, 4, 6):
        y = (rng.standard_normal(6) + 1j * rng.standard_normal(6)) * 0.6
        nv = 0.1
        v["soft_demap"].append({"bps": bps, "noise_var": nv, "y": cx(y), "llr": [float(x) for x in fec.soft_demap(y, nv, bps)]})
    # Viterbi on given LLRs (random values: no ties)
    v["viterbi"] = []
    for K, rate, sigma in ((64, "1/2", 0.9), (64, "3/4", 0.9), (96, "5/6", 1.3)):
        info = rnd_bits(rng, K)
        cod = fec.conv_encode(info)
        keep = fec.puncture_mask(len(cod), rate)
        llr = (1.0 - 2.0 * cod.astype(float)) * 2.0 + sigma * rng.standard_normal(len(cod))
        llr = np.round(llr, 4)
        llr[~keep] = 0.0
        bits = fec.viterbi(llr, K)
        v["viterbi"].append({"K": K, "rate": rate, "info_hex": bits_hex(info), "llr": [float(x) for x in llr], "decoded_hex": bits_hex(bits),
                             "equals_info": bool(np.array_equal(bits, info)), "reference_equal": bool(np.array_equal(bits, fec.viterbi_reference(llr, K)))})
    # decode_block: symbols with noise -> info bits
    v["decode_block"] = []
    for mid, K, nv in ((0, 120, 0.25), (6, 120, 0.04), (9, 120, 0.012)):
        md = fec.mode(mid)
        info = rnd_bits(rng, K)
        s = fec.encode_block(info, md)
        y = s + np.sqrt(nv / 2) * (rng.standard_normal(len(s)) + 1j * rng.standard_normal(len(s)))
        y = y.astype(np.complex64).astype(complex)
        v["decode_block"].append({"mode": mid, "K": K, "noise_var": nv, "info_hex": bits_hex(info), "symbols": cx(y),
                                  "decoded_hex": bits_hex(fec.decode_block(y, nv, K, md))})
    # Lagrange interpolation
    m = rng.standard_normal(24) + 1j * rng.standard_normal(24)
    pos = np.array([1.0, 2.25, 7.5, 12.999, 20.9])
    v["lagrange"] = {"m": cx(m), "pos": [float(p) for p in pos], "values": cx(EQ.lagrange(m, pos))}
    # equalizer training / selection: 36 training symbols (Frank 6x6) through a 3-tap T/2 channel + noise, 9 regressor columns
    b = F.TRAINING
    h = np.array([0.1 + 0.05j, 0.25 - 0.1j, 0.9 + 0.2j, 0.3 + 0.1j, -0.1 + 0.02j])
    R = np.zeros((len(b), 9), complex)
    for j, c in enumerate(range(2, 7)):     # columns 2..6 carry the channel (centre column 4)
        R[:, c] = b * h[j]
    R += 0.03 * (rng.standard_normal(R.shape) + 1j * rng.standard_normal(R.shape))
    w, nvt, taps = EQ.train_select(R, b, (1, 3))
    w9, nv9, taps9 = EQ.train_select(R, b)
    w3, nv3, press3 = EQ.train(R[:, 3:6], b)
    v["equalizer"] = {"b": cx(b), "R": cx(R), "shape": list(R.shape), "kappa": EQ.KAPPA, "tap_counts": list(EQ.TAP_COUNTS),
                      "train_select_1_3": {"w": cx(w), "nv": nvt, "taps": taps},
                      "train_select_all": {"w": cx(w9), "nv": nv9, "taps": taps9},
                      "train_3_centre_columns": {"w": cx(w3), "nv": nv3, "press": press3},
                      "press_3": EQ.press(R, b, 3), "press_5": EQ.press(R, b, 5)}
    # pilot tracking: gain drift with phase ramp and fading, 33 pilots 16 apart (+ closing pilot)
    n = 33 * 16 + 1
    pos = np.arange(0, n, 16)
    t = np.arange(n)
    for name, ph_amp in (("slow", 0.4), ("wrap", 3.0)):
        g = (1 + 0.15 * np.sin(2 * np.pi * t / 400)) * np.exp(1j * (0.004 * t + ph_amp * np.sin(2 * np.pi * t / 330)))
        ref = F.pilot_values(len(pos), 4)
        z = np.zeros(n, complex)
        z[pos] = g[pos] * ref + 0.03 * (rng.standard_normal(len(pos)) + 1j * rng.standard_normal(len(pos)))
        gt = EQ.track(z, pos, ref, 4)
        ga, half, nva, e = EQ.track_adaptive(z, pos, ref, (1, 2, 3, 5, 8, 12), rx_v1.ADAPT_TOL)
        gg = EQ.track_global(z, pos, ref, -32.5, 64)
        v.setdefault("track", {})[name] = {
            "n": n, "pilot_indices": pos.tolist(), "ref": cx(ref), "z_at_pilots": cx(z[pos]),
            "track_half4": cx(gt), "adaptive": {"halves": [1, 2, 3, 5, 8, 12], "tol": rx_v1.ADAPT_TOL, "half": half, "nv": nva, "gain": cx(ga)},
            "global": {"anchor_pos": -32.5, "anchor_weight": 64, "gain": cx(gg)}}
    v["half_window"] = {str(s): rx_v1.half_window(s) for s in (8, 16, 32)}
    z = rng.standard_normal(200) + 1j * rng.standard_normal(200)
    s = F.insert_pilots(fec.encode_block(rnd_bits(rng, 176), F.HEADER_MODE), 2)[:200]
    zz = 0.8 * np.exp(0.3j) * s + 0.1 * (rng.standard_normal(len(s)) + 1j * rng.standard_normal(len(s)))
    v["sinr"] = {"definition": "g = <s, z> / <s, s>; 10 log10(|g|^2 mean|s|^2 / mean|z - g s|^2)", "s": cx(s), "z": cx(zz), "db": rx_v1._sinr(zz, s)}
    return v


# ------------------------------------------------------------------ complete bursts
def _cf32(path, x):
    np.asarray(x, np.complex64).tofile(path)


def tx_bursts(out, files):
    cases = {
        "ack": (F.Header(type=F.TYPE_ACK, source="OE3TEC", dest="OE3AAA", seq=9, ack=0x0003, sinr=F.sinr_code(14.5)), None, None, F.BASE_RATE),
        "data_16qam34_28k": (F.Header(type=F.TYPE_DATA, source="OE3TEC", dest=F.BROADCAST, seq=3), F.test_payload(3, 20), 6, F.PAYLOAD_RATES[0]),
    }
    meta = {}
    for name, (h, pay, mode, rate) in cases.items():
        x, info = F.build_burst(h, pay, mode, rate, None, 4)
        _cf32(out / f"burst_tx_{name}.cf32", x)
        files.append(f"burst_tx_{name}.cf32")
        meta[name] = {"file": f"burst_tx_{name}.cf32", "shaping": "F.Shaping() default: Kaiser beta 6, ramp 4 symbols, span 16",
                      "header": hdr_dict(F.Header.unpack(h.pack())), "mode": mode, "rate_sps": F.PAYLOAD_SPS[F.rate_index(rate)] if pay else F.BASE_SPS,
                      "user_hex": None if pay is None else pay.hex(), "n_samples": len(x), "rms": float(np.sqrt(np.mean(np.abs(x) ** 2))),
                      "info": {k: info[k] for k in ("preamble_peak", "header_peak", "training_peak", "payload_peak", "n_preamble", "n_header",
                                                    "n_training", "n_payload", "n_payload_data", "length", "es_header", "es_payload")},
                      "tolerance": "float32 samples: max abs error 1e-5 of the burst rms (double reference)"}
    return meta


RX_CASES = {
    "ack_cfo3k": dict(header=F.Header(type=F.TYPE_ACK, source="OE3TEC", dest="OE3AAA", seq=9, ack=0x0003, sinr=F.sinr_code(14.5)), user=None, mode=None,
                      rate=F.BASE_RATE, esn0=12.0, cfo=3000.0, sfo=0.0, seed=11),
    "d16qam56_300B_cfo-4k2_sfo35": dict(header=F.Header(type=F.TYPE_DATA, source="OE3TEC", dest=F.BROADCAST, seq=21), user=("test", 300), mode=7,
                                        rate=F.PAYLOAD_RATES[0], esn0=22.0, cfo=-4200.0, sfo=35.0, seed=12),
    "d64qam34_40B_14k_cfo1k5": dict(header=F.Header(type=F.TYPE_DATA, source="OE3TEC", dest=F.BROADCAST, seq=22), user=("test", 40), mode=9,
                                    rate=F.PAYLOAD_RATES[1], esn0=30.0, cfo=1500.0, sfo=-20.0, seed=13),     # other symbol rate, 64-QAM, no clock search (< 30 pilots)
}


def rx_cases(out, files):
    meta = {}
    for name, c in RX_CASES.items():
        user = None if c["user"] is None else F.test_payload(c["header"].seq, c["user"][1])
        b = F.build_burst(c["header"], user, c["mode"], c["rate"], None, 4)
        y, _ = synth_v1.recording([b], c["esn0"], gap_s=0.0, lead=3000, cfo_hz=c["cfo"], sfo_ppm=c["sfo"], seed=c["seed"])
        y = y.astype(np.complex64)
        _cf32(out / f"burst_rx_{name}.cf32", y)
        yc = y.astype(complex)      # the receiver sees the stored float32 samples
        groups = S.detect(yc)
        cell = groups[0]["cells"][0]
        r = S.refine(yc, cell["n0"], cell["cfo_hz"])
        hs = rx_v1.header_stage(yc, r[1], r[2])
        got = rx_v1.receive(yc)
        assert len(got) == 1, name
        rec = got[0]
        files.append(f"burst_rx_{name}.cf32")
        e = {"file": f"burst_rx_{name}.cf32", "n_samples": len(y), "fs": F.FS, "esn0_db": c["esn0"], "cfo_hz_applied": c["cfo"], "sfo_ppm_applied": c["sfo"],
             "seed": c["seed"], "user_hex": None if user is None else user.hex(),
             "detect": {"n_groups": len(groups), "edge": int(groups[0]["edge"]), "cells": [{"n0": int(k["n0"]), "cfo_hz": float(k["cfo_hz"]), "rho": float(k["rho"])}
                                                                                        for k in groups[0]["cells"]]},
             "refine": {"start": int(r[0]), "start_f": float(r[1]), "cfo_hz": float(r[2])},
             "header_stage": {"n_symbols": len(hs["z"]), "taps": int(hs["taps"]), "sinr_train_db": float(hs["sinr_train_db"]),
                              "z_file": f"burst_rx_{name}_hdr_z.cf32", "nv_file": f"burst_rx_{name}_hdr_nv.f32"},
             "result": {"start": int(rec["start"]), "start_f": float(rec["start_f"]), "cfo_hz": float(rec["cfo_hz"]), "hdr_ok": bool(rec["hdr_ok"]),
                        "header": hdr_dict(rec["header"]), "sinr_hdr_db": float(rec["sinr_hdr_db"]), "sinr_hdr_train_db": float(rec["sinr_hdr_train_db"]),
                        "pay_ok": rec["pay_ok"], "cw_ok": rec.get("cw_ok"), "cw_bitmap": rec.get("cw_bitmap"),
                        "payload_hex": None if "payload" not in rec else rec["payload"].hex(), "bit_errors": rec["bit_errors"],
                        "sinr_pay_db": float(rec["sinr_pay_db"]), "sinr_pay_train_db": float(rec["sinr_pay_train_db"]),
                        "sinr_pay_pilot_db": float(rec["sinr_pay_pilot_db"])}}
        _cf32(out / e["header_stage"]["z_file"], hs["z"])
        np.asarray(np.broadcast_to(hs["nv"], hs["z"].shape), np.float32).tofile(out / e["header_stage"]["nv_file"])
        files += [e["header_stage"]["z_file"], e["header_stage"]["nv_file"]]
        if "pay" in rec:
            ps = rec["pay"]
            e["payload_stage"] = {"n_symbols": len(ps["z"]), "n_data": int(ps["layout"]["n_data"]), "layout_bytes": ps["layout"]["bytes"],
                                  "layout_symbols": ps["layout"]["symbols"], "taps": int(ps["taps"]), "sfo_ppm": float(ps["sfo_ppm"]), "half": int(ps["half"]),
                                  "sinr_train_db": float(ps["sinr_train_db"]), "sinr_pilot_db": float(ps["sinr_pilot_db"]), "p0": float(ps["p0"]),
                                  "z_file": f"burst_rx_{name}_pay_z.cf32", "nv_file": f"burst_rx_{name}_pay_nv.f32"}
            _cf32(out / e["payload_stage"]["z_file"], ps["z"])
            np.asarray(np.broadcast_to(ps["nv"], ps["z"].shape), np.float32).tofile(out / e["payload_stage"]["nv_file"])
            files += [e["payload_stage"]["z_file"], e["payload_stage"]["nv_file"]]
        meta[name] = e
    return meta


IDLE_CASES = ("ack_cfo3k", "d64qam34_40B_14k_cfo1k5")     # recordings already stored as burst_rx_<name>.cf32 (not written twice)


def idle_stages(out, files):
    """Fused decimated stream and gate decisions of the idle receiver (analysis/idle_load_0054.py; the Python v2 stays reference and default).

    Input: the stored `burst_rx_<name>.cf32`. Output per case: `idle_<name>_fused.cf32` (z[m] = filtered[4 m] of the 125-tap channel filter,
    centred form, as FRONT_ENDS["fused"]) and entries of idle_stages.json: power edges (ratio 1.15, 8 ms window), per edge the ranking, the
    hypotheses, the gate statistic (peak rho of the half-symbol, 64-bin coarse map, max over the hypotheses) and the decisions of gates B / D,
    plus the statistic at three search centres shifted against the edge (timing offsets of the half-symbol grid). The v2 search on the same stream is given for the equivalence check.
    """
    from analysis import idle_load_0054 as IL
    from analysis import rx_v1_search as RS
    cases = {}
    for name in IDLE_CASES:
        y = np.fromfile(out / f"burst_rx_{name}.cf32", np.float32).view(np.complex64).astype(complex)
        z = IL.FRONT_ENDS["fused"](y)
        z.astype(np.complex64).view(np.float32).tofile(out / f"idle_{name}_fused.cf32")
        files.append(f"idle_{name}_fused.cf32")
        edges = [int(e) for e in RS.window_edges(z, 8.0, 1.15)]
        per_edge = [{"edge": e} for e in edges]
        # per edge decisions: run the gated search edge by edge through search_edge (same call as detect)
        for e in per_edge:
            for key in ("B", "D"):
                info, cnt = {}, IL.Counters()
                best = IL.search_edge(z, e["edge"], IL.GATES[key], cnt, info)
                e[f"gate_{key}"] = {"stat": info.get("gate_stat"), "pass": not info.get("gated", False),
                                    "n0": None if not best else int(best[0][0]), "rho": None if not best else float(best[0][2])}
            info, cnt = {}, IL.Counters()
            best = IL.search_edge(z, e["edge"], None, cnt, info)
            e["v2"] = {"n0": None if not best else int(best[0][0]), "cfo_hz": None if not best else float(best[0][1]),
                       "rho": None if not best else float(best[0][2])}
            e["rank_score"] = info.get("rank_score")
        probes = []
        c0 = int(round((edges[0] + RS.RRC_DELAY) / RS.D))
        for dc in (-30, -12, 10):                                  # search centres off the true burst start by dc decimated samples (timing offsets of the gate grid)
            c = c0 + dc
            row = {"c": c}
            for h in range(len(RS.HYPOTHESES)):
                row[f"hyp{h}"] = IL.gate_stat(z, c, RS.HYPOTHESES[h], IL.GATES["B"], IL.Counters())
            probes.append(row)
        groups = RS.detect(None, z=z)
        cases[name] = {"input_file": f"burst_rx_{name}.cf32", "n_in": len(y), "fused_file": f"idle_{name}_fused.cf32", "n_fused": len(z), "edges": per_edge,
                       "probes_gate_B": probes,
                       "v2_candidates": [{"n0": int(g["cells"][0]["n0"]), "cfo_hz": float(g["cells"][0]["cfo_hz"]), "rho": float(g["cells"][0]["rho"]),
                                          "edge": int(g["edge"])} for g in groups]}
    return {"what": "idle receiver: fused decimating filter and gate decisions, see gen_stage_vectors.idle_stages",
            "fused": {"taps": 125, "decimation": 4, "form": "z[m] = sum_k h[k] y[4 m + 62 - k] (centred, zero beyond the ends); filter = channel_filter.taps()"},
            "gates": {k: dict(IL.GATES[k]) for k in ("B", "D")},
            "hypotheses_cfo_hz": [float(h) for h in RS.HYPOTHESES],
            "tolerances": {"fused_z": "max abs error 1e-4 relative to rms (float32 port)", "gate_stat": "relative 1e-3",
                           "decisions_and_edges": "exact (stat is more than 1 % away from the threshold in these cases; checked by the test)"},
            "cases": cases}


def generate(out=OUT):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    files = []

    def dump(name, obj):
        (out / name).write_text(json.dumps(obj, indent=0, separators=(",", ":"), allow_nan=True) + "\n")
        files.append(name)

    dump("tx_stages.json", tx_stages())
    dump("pulse_taps.json", pulse_taps())
    dump("rx_stages.json", rx_stages())
    tb = tx_bursts(out, files)
    rb = rx_cases(out, files)
    dump("idle_stages.json", idle_stages(out, files))
    dump("bursts.json", {"what": "complete bursts, see the module docstring of tools/gen_stage_vectors.py", "tx": tb, "rx": rb,
                         "rx_tolerances": {"z": "max abs error 1e-3 (unit-energy constellation; a float32 port)", "nv": "relative 1e-2",
                                           "sinr_db": 0.05, "cfo_hz": "6.9 Hz (one 1024-bin step) for a float32 port, 1e-6 relative for double",
                                           "start_f": 0.01, "sfo_ppm": 0.5, "integers_and_bits": "exact"}})
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    files = generate(Path(a.out))
    tot = sum((Path(a.out) / f).stat().st_size for f in files)
    print(f"{len(files)} files, {tot / 1024:.0f} KB -> {a.out}")


if __name__ == "__main__":
    main()
