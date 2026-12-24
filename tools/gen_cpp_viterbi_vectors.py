# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0070 item 4: Viterbi test vectors for the C++ decoder, generated once from the Python reference (porting guide 9).

    python3 tools/gen_cpp_viterbi_vectors.py            # writes cpp/tests/vectors/viterbi_codewords.json
    python3 tools/gen_cpp_viterbi_vectors.py --check    # exit 1 when the committed file differs from the generator output

Expected bits come from the integer model sim/viterbi_int.py (viterbi_int: int16 metrics normalised every step, start metric
-16384); the C++ decoder (wrapping metrics, start penalty 4096) decides identically whenever the model does not saturate (checked
here: 0 saturation events), because a start penalty above 6 x 254 never lets an unreachable start state win and all survivors
come from state 0 after 6 steps (task 0068). Soft values are the KEPT values after the deinterleaver (the C++ decode_codeword
input); int8 two's complement as hex. Cases:
  stage_viterbi_*   the 3 `viterbi` cases of sim/vectors/stages/rx_stages.json, quantised with the rule of sim/viterbi_int.py
                    (adaptive scale, target 0.5, 8 bit, round half to even, +-127); `float_bits_hex` = the float decoder's
                    output stored there, `tie_free` = cases 1 and 2 (audit 5.4 option B: plausibility check only)
  stage_block_*     the 3 `decode_block` cases (symbols -> fec.soft_demap -> deinterleave -> quantise as above)
  fuzz_*            random lengths (K 1..300) and contents per mode: uniform int8 incl. -128, noisy +-127 codewords with
                    erasures, all-zero; one K = 4000 noisy codeword (rate 1/2)
The vector runner (cpp/tests/vectors.test.cpp) reads every file of cpp/tests/vectors/ by its "kind".
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from modem import fec  # noqa: E402
from sim import viterbi_int as VI  # noqa: E402

OUT = REPO / "cpp" / "tests" / "vectors" / "viterbi_codewords.json"
STAGES = REPO / "sim" / "vectors" / "stages" / "rx_stages.json"
SEED = 70004
BITS, TARGET = 8, 0.5            # sim/viterbi_int.py make_decoder defaults (8 bit, adaptive, target 0.5)


def hex_int8(q):
    return np.asarray(q, np.int8).view(np.uint8).tobytes().hex()


def bits_hex(bits):
    return np.packbits(np.asarray(bits, np.uint8)).tobytes().hex()


def quantise_adaptive(llr_full):
    sc = VI.adaptive_scale(llr_full, BITS, TARGET)
    return VI.quantise(np.atleast_2d(llr_full), BITS, sc)[0]


def int_decode(q_full, K):
    bits, st = VI.viterbi_int(np.asarray(q_full, np.int32), K, 16, True)
    assert st["sat_events"] == 0, "the model saturated: its decisions are not the wrapping decoder's"
    return bits


def case(name, mode, K, q_full, **extra):
    mask = fec.puncture_mask(2 * (K + fec.TAIL), fec.MODES[mode]["rate"])
    assert not np.any(np.asarray(q_full)[~mask]), "punctured positions must be 0"
    kept = np.asarray(q_full)[mask]
    assert len(kept) == fec.coded_bits(K, fec.MODES[mode]["rate"])
    return {"name": name, "mode": int(mode), "k": int(K), "soft_hex": hex_int8(kept), "bits_hex": bits_hex(int_decode(q_full, K)), **extra}


def mode_of_rate(rate):
    return next(m["id"] for m in fec.MODES if m["rate"] == rate)   # QPSK mode of that rate: puncturing depends on the rate only


def stage_cases():
    rx = json.loads(STAGES.read_text())
    out = []
    for i, v in enumerate(rx["viterbi"]):
        K, mode = v["K"], mode_of_rate(v["rate"])
        q = quantise_adaptive(np.array(v["llr"], float))
        out.append(case(f"stage_viterbi_{i}", mode, K, q, float_bits_hex=v["decoded_hex"], info_hex=v["info_hex"], tie_free=i < 2))
    for i, c in enumerate(rx["decode_block"]):
        md, K = fec.MODES[c["mode"]], c["K"]
        y = np.array([complex(a, b) for a, b in c["symbols"]])
        n_tx = fec.coded_bits(K, md["rate"])
        llr = fec.soft_demap(y[None], c["noise_var"], md["bits_per_symbol"])[0, :n_tx]
        full = fec.depuncture(fec.deinterleave(llr), md["rate"], 2 * (K + fec.TAIL))
        out.append(case(f"stage_block_{i}", c["mode"], K, quantise_adaptive(full), info_hex=c["info_hex"], tie_free=True))
    return out


def fuzz_cases(rng):
    out = []
    for mode, md in enumerate(fec.MODES):
        for kind in ("uniform", "noisy", "zero"):
            K = int(rng.integers(1, 301))
            n = 2 * (K + fec.TAIL)
            mask = fec.puncture_mask(n, md["rate"])
            if kind == "uniform":
                q = rng.integers(-128, 128, n)
            elif kind == "noisy":
                coded = fec.conv_encode(rng.integers(0, 2, K))
                q = np.where(coded == 1, -1, 1) * rng.integers(30, 128, n) + rng.integers(-60, 61, n)
                q = np.clip(q, -128, 127)
                q[rng.random(n) < 0.05] = 0
            else:
                q = np.zeros(n, np.int64)
            q = np.where(mask, q, 0)
            out.append(case(f"fuzz_{kind}_mode{mode}_k{K}", mode, K, q))
    K = 4000
    coded = fec.conv_encode(rng.integers(0, 2, K))
    q = np.clip(np.where(coded == 1, -1, 1) * 40 + np.round(rng.normal(0, 45, len(coded))).astype(int), -127, 127)
    out.append(case("fuzz_noisy_mode0_k4000", 0, K, q))
    return out


def generate():
    rng = np.random.default_rng(SEED)
    doc = {"kind": "viterbi_codewords",
           "generator": "tools/gen_cpp_viterbi_vectors.py (task 0070 item 4)",
           "definition": "decode_codeword(soft = kept int8 values after the deinterleaver, mode, K) -> bits; expected bits from "
                         "sim/viterbi_int.py viterbi_int (bits packed MSB first, last byte zero-padded)",
           "trellis": {"out0": [int(x) for x in fec._O0], "out1": [int(x) for x in fec._O1]},
           "cases": stage_cases() + fuzz_cases(rng)}
    return json.dumps(doc, indent=0) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text = generate()
    if a.check:
        same = OUT.exists() and OUT.read_text() == text
        print("viterbi vectors " + ("up to date" if same else "DIFFER: run python3 tools/gen_cpp_viterbi_vectors.py"))
        return 0 if same else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(REPO)} ({OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
