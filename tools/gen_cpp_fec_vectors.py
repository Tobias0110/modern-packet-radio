# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0070 items 2 and 3: test vectors for the C++ CRC, bit packing, interleaver, encoder, puncturing and soft-value quantiser,
generated ONCE from the Python reference (porting guide 9) into two small files of cpp/tests/vectors/.

    python3 tools/gen_cpp_fec_vectors.py            # writes fec_codewords.json and quantiser.json
    python3 tools/gen_cpp_fec_vectors.py --check    # exit 1 when a committed file differs from the generator output

fec_codewords.json (kind "fec_codewords"; checker in cpp/tests/vectors.test.cpp):
  crc          data_hex -> crc16 (sounder.coding.crc16_ccitt), crc32 (zlib); codeword_hex = data + big-endian CRC-32 (what
               sounder.frame_v1.frame_payload builds), crc_ok = the check of descramble() after the listed bit flips
  interleaver  n -> sha256 of the permutation as big-endian uint16 (the format of sim/interleaver_vectors.json), first 8 entries;
               random n in 1 .. 8012 (8012 = longest codeword 2 x (4000 + 6))
  codewords    mode, K, info_hex (bits packed MSB first), coded_hex (conv_encode: 2 (K + 6) bits), kept_hex (puncture), tx_hex
               (interleave = fec.encode_block before the QAM map); K up to 250 also carry soft_hex (random int8, the length of tx)
               and deinterleaved_hex (fec.deinterleave of it). Random K and contents per mode, edge K (1, 2, 3, 7, 8, 9) and two
               long codewords (K = 4000, 3999) with all 11 modes' patterns covered by the random part.
quantiser.json (kind "quantiser"): llr_hex = float32 little endian, scale = sim/viterbi_int.py adaptive_scale(8 bit, target 0.5)
  on those float32 values (as float64), q_hex = quantise() (int8). Classes: stage LLRs (rx_stages.json), Gaussian, heavy tail,
  constant magnitude (exact ties), integer mean 127 / 254 (exact .5 ties), decimals, sparse (punctured zeros), single non-zero,
  all zero, tiny and huge magnitudes, wide dynamic range (inexact double sums), clipping outlier.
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

from modem import fec  # noqa: E402
from sim import viterbi_int as VI  # noqa: E402
from sounder.coding import crc16_ccitt  # noqa: E402

OUT_DIR = REPO / "cpp" / "tests" / "vectors"
STAGES = REPO / "sim" / "vectors" / "stages" / "rx_stages.json"
SEED = 70023
BITS, TARGET = 8, 0.5


def hx(bits):
    return np.packbits(np.asarray(bits, np.uint8)).tobytes().hex()


# ---------------------------------------------------------------- fec_codewords.json
def crc_cases(rng):
    out = []
    lengths = [0, 1, 2, 3, 4, 5, 9, 63, 64, 65, 496, 500, 996] + [int(x) for x in rng.integers(0, 600, 12)]
    for n in lengths:
        data = rng.integers(0, 256, n, dtype=np.uint8).tobytes()
        out.append({"data_hex": data.hex(), "crc16": crc16_ccitt(data), "crc32": zlib.crc32(data)})
    cws = []
    for n in (0, 1, 20, 100, 496):
        data = rng.integers(0, 256, n, dtype=np.uint8).tobytes()
        cw = data + zlib.crc32(data).to_bytes(4, "big")
        cws.append({"codeword_hex": cw.hex(), "crc_ok": True})
        bad = bytearray(cw)
        bad[int(rng.integers(0, len(bad)))] ^= 1 << int(rng.integers(0, 8))
        raw_ok = zlib.crc32(bytes(bad[:-4])).to_bytes(4, "big") == bytes(bad[-4:])
        cws.append({"codeword_hex": bytes(bad).hex(), "crc_ok": raw_ok})
    return out, cws


def interleaver_cases(rng):
    ns = [1, 2, 3, 4, 16, 100, 1024, 2012, 4012, 8012] + [int(x) for x in rng.integers(1, 8013, 30)]
    out = []
    for n in ns:
        p = fec.interleaver(n)
        out.append({"n": n, "first8": [int(x) for x in p[:8]], "sha256_uint16_be": hashlib.sha256(p.astype(">u2").tobytes()).hexdigest()})
    return out


def codeword_case(rng, mode, K, with_soft):
    md = fec.MODES[mode]
    info = rng.integers(0, 2, K).astype(np.uint8)
    coded = fec.conv_encode(info)
    kept = fec.puncture(coded, md["rate"])
    tx = fec.interleave(kept)
    c = {"mode": mode, "k": K, "info_hex": hx(info), "coded_hex": hx(coded), "kept_hex": hx(kept), "tx_hex": hx(tx)}
    assert len(kept) == fec.coded_bits(K, md["rate"])
    if with_soft:
        soft = rng.integers(-128, 128, len(tx)).astype(np.int8)
        c["soft_hex"] = soft.tobytes().hex()
        c["deinterleaved_hex"] = fec.deinterleave(soft).astype(np.int8).tobytes().hex()
    return c


def codeword_cases(rng):
    out = []
    for mode in range(len(fec.MODES)):
        for K in [int(x) for x in rng.integers(1, 100, 2)] + [int(rng.integers(100, 251))]:
            out.append(codeword_case(rng, mode, K, True))
    for K in (1, 2, 3, 7, 8, 9):                   # short, partial puncture periods, partial bytes
        out.append(codeword_case(rng, int(rng.integers(0, 11)), K, True))
    for mode, K in ((0, 4000), (3, 3999), (10, 3998)):   # longest codewords (rates 1/2, 5/6, 5/6)
        out.append(codeword_case(rng, mode, K, False))
    return out


def fec_doc():
    rng = np.random.default_rng(SEED)
    crc, cws = crc_cases(rng)
    return {"kind": "fec_codewords", "generator": "tools/gen_cpp_fec_vectors.py (task 0070 item 2)",
            "definition": "bits packed MSB first (np.packbits, last byte zero padded); tx = interleave(puncture(conv_encode(info))), "
                          "deinterleave: out[p[k]] = in[k]; soft values int8 two's complement",
            "crc": crc, "crc32_codewords": cws, "interleaver": interleaver_cases(rng), "codewords": codeword_cases(rng)}


# ---------------------------------------------------------------- quantiser.json
def q_case(name, llr32):
    llr32 = np.asarray(llr32, np.float32)
    llr = llr32.astype(np.float64)
    sc = float(VI.adaptive_scale(llr, BITS, TARGET)[0])
    q = VI.quantise(llr[None], BITS, np.array([sc]))[0]
    return {"name": name, "n": int(len(llr32)), "llr_hex": llr32.astype("<f4").tobytes().hex(), "scale": sc,
            "q_hex": q.astype(np.int8).tobytes().hex()}


def stage_llrs():
    rx = json.loads(STAGES.read_text())
    out = [("stage_viterbi_%d" % i, np.array(v["llr"], float)) for i, v in enumerate(rx["viterbi"])]
    for i, c in enumerate(rx["decode_block"]):
        md, K = fec.MODES[c["mode"]], c["K"]
        y = np.array([complex(a, b) for a, b in c["symbols"]])
        llr = fec.soft_demap(y[None], c["noise_var"], md["bits_per_symbol"])[0, :fec.coded_bits(K, md["rate"])]
        out.append(("stage_block_%d" % i, fec.depuncture(fec.deinterleave(llr), md["rate"], 2 * (K + fec.TAIL))))
    return out


def quantiser_cases(rng):
    out = [q_case(n, x) for n, x in stage_llrs()]
    sgn = lambda n: rng.choice([-1.0, 1.0], n)                      # noqa: E731
    for i, n in enumerate((1, 2, 17, 64, 150)):
        out.append(q_case(f"gauss_{i}", rng.normal(0, 3.0 * 10 ** rng.uniform(-2, 2), n)))
    for i, n in enumerate((33, 100)):
        out.append(q_case(f"heavy_{i}", rng.standard_t(2, n) * 10 ** rng.uniform(-1, 1)))
    for c in (1.0, 3.0, 0.1, 0.7, 5.0, 127.0, 0.3):                  # constant magnitude: scale = 63.5 / c, ties when c x scale = 63.5
        for n in (20, 63):
            out.append(q_case(f"const_{c}_{n}", sgn(n) * c))
    for mean, n in ((127, 64), (254, 64), (127, 40), (508, 32)):    # integer mean: scale 1/2, 1/4 ... exact; odd values are exact ties
        a = rng.integers(1, 2 * mean, n).astype(float)
        a[-1] += mean * n - a.sum()                                  # force sum = mean x n exactly
        a = np.clip(a, 1, None)
        out.append(q_case(f"int_mean{mean}_{n}", sgn(n) * a))
    for i in range(4):
        out.append(q_case(f"decimal_{i}", sgn(60) * np.round(rng.uniform(0.1, 9.9, 60), 1)))
    for i in range(3):                                               # punctured zeros between values
        x = rng.normal(0, 4.0, 120) * (rng.random(120) < 0.7)
        out.append(q_case(f"sparse_{i}", x))
    out.append(q_case("single_nonzero", np.array([0, 0, -2.5, 0, 0])))
    out.append(q_case("all_zero", np.zeros(30)))
    out.append(q_case("negative_zeros", np.array([-0.0, 0.0, -0.0, 1.5, -1.5])))
    out.append(q_case("tiny", rng.normal(0, 1e-30, 40)))
    out.append(q_case("huge", rng.normal(0, 1e30, 40)))
    big = rng.normal(0, 1.0, 80)
    big[7] = 1e4
    big[50] = -1e4
    out.append(q_case("clip_outlier", big))
    for i in range(4):   # wide dynamic range: float32 magnitudes spanning > 2^29, so double sums round and the summation order matters
        out.append(q_case(f"wide_range_{i}", rng.normal(0, 1.0, 200) * 10.0 ** rng.uniform(-9, 9, 200)))
    out.append(q_case("long_1000", rng.normal(0, 2.0, 1000)))
    return out


def quantiser_doc():
    rng = np.random.default_rng(SEED + 1)
    return {"kind": "quantiser", "generator": "tools/gen_cpp_fec_vectors.py (task 0070 item 3)",
            "definition": "sim/viterbi_int.py adaptive_scale(llr, 8, 0.5) and quantise() on the float32 values widened to float64; "
                          "llr_hex float32 little endian, q_hex int8",
            "cases": quantiser_cases(rng)}


FILES = {"fec_codewords.json": fec_doc, "quantiser.json": quantiser_doc}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    bad = 0
    for name, make in FILES.items():
        text = json.dumps(make(), indent=0) + "\n"
        path = OUT_DIR / name
        if a.check:
            same = path.exists() and path.read_text() == text
            print(f"{name} " + ("up to date" if same else "DIFFERS: run python3 tools/gen_cpp_fec_vectors.py"))
            bad += not same
        else:
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print(f"wrote {path.relative_to(REPO)} ({path.stat().st_size} bytes)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
