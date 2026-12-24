# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 items 5d-5e: test vectors for the C++ QAM mapper, pilot insertion, RRC taps, ramps, shaping and burst build, generated ONCE
from the Python reference (porting guide 9) into cpp/tests/vectors/tx_shape.json (kind "tx_shape") and two small cf32 bursts.

    python3 tools/gen_cpp_tx_shape_vectors.py            # writes tx_shape.json and the two burst files
    python3 tools/gen_cpp_tx_shape_vectors.py --check    # exit 1 when a committed file differs from the generator output

The stored stage vectors of sim/vectors/stages/ (tx_stages.json: mapping, frank, pilot_mask, pilot_values, pilot_values_511_wrap,
segment_amplitude, modes, shape, ramp; pulse_taps.json; bursts.json + burst_tx_*.cf32) are read by the C++ test directly (the file names
are in this file's "stage_files"); this generator adds what they do not cover:
  mapping        random bits at 2 / 4 / 6 bits per symbol, lengths that are not a multiple of the bits per symbol (zero padding)
  pilots         insert_pilots at spacings 8 / 16 / 32 / 72 (data symbols = qam_map of random bits), pilot_mask
  ramps          ramp_window of the three shapes
  shapes         shape() at sps 16 and 32 with the Kaiser and the plain RRC (sps 8 is in tx_stages.json)
  bursts         the two complete bursts of sim/vectors/stages (copied from bursts.json) and two new ones, 64-QAM 5/6 at 14.15 and
                 7.08 ksym/s (burst_tx_d64qam56_14k.cf32, burst_tx_d64qam56_7k.cf32 next to tx_shape.json), so that all three payload
                 symbol rates are covered; float32 samples, compared within 1e-5 of the burst RMS
Floats in the JSON are rounded to 9 significant digits (below the float32 resolution; the compare tolerance is 1e-6 and larger).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from modem import fec  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

OUT_DIR = REPO / "cpp" / "tests" / "vectors"
SEED = 72053
STAGES = "sim/vectors/stages"


def fl(x):
    return float("%.9g" % x)


def flat(c):
    c = np.asarray(c, complex)
    return [fl(v) for z in c for v in (z.real, z.imag)]


def rnd_bits(rng, n):
    return rng.integers(0, 2, n).astype(np.uint8)


def hx(bits):
    return np.packbits(np.asarray(bits, np.uint8)).tobytes().hex()


def hdr(h):
    return {"type": h.type, "version": h.version, "source": h.source, "dest": h.dest, "seq": h.seq, "mode": h.mode, "rate": h.rate,
            "length": h.length, "ack": h.ack, "sinr": h.sinr, "src_ssid": h.src_ssid}


NEW_BURSTS = {
    "d64qam56_14k": dict(header=F.Header(type=F.TYPE_DATA, source="OE3TEC", dest=F.BROADCAST, seq=31), n_user=40, mode=10, rate=1),
    "d64qam56_7k": dict(header=F.Header(type=F.TYPE_DATA, source="OE3TEC", dest=F.BROADCAST, seq=32), n_user=33, mode=10, rate=2),
}


def build(rng_seed=SEED):
    rng = np.random.default_rng(rng_seed)
    out = {"kind": "tx_shape", "generator": "tools/gen_cpp_tx_shape_vectors.py", "seed": rng_seed,
           "stage_files": {"tx_stages": f"{STAGES}/tx_stages.json", "pulse_taps": f"{STAGES}/pulse_taps.json", "bursts": f"{STAGES}/bursts.json"}}
    files = {}
    # ---- mapping with padding
    out["mapping"] = []
    for bps in (2, 4, 6):
        for n_bits in (bps, 5 * bps, 7 * bps + 1, 11 * bps - 1, 40 * bps + 3):
            bits = rnd_bits(rng, n_bits)
            out["mapping"].append({"bps": bps, "bits_hex": hx(bits), "n_bits": n_bits, "symbols": flat(fec.qam_map(bits, bps))})
    # ---- pilots
    out["pilots"] = []
    for spacing in (8, 16, 32, 72):
        for bps in (2, 4, 6):
            for n_data in (1, 16, 41):
                bits = rnd_bits(rng, n_data * bps)
                data = fec.qam_map(bits, bps)
                blk = F.insert_pilots(data, bps, spacing)
                m = F.pilot_mask(n_data, spacing)
                out["pilots"].append({"spacing": spacing, "bps": bps, "n_data": n_data, "bits_hex": hx(bits), "block": flat(blk),
                                      "mask": "".join("1" if v else "0" for v in m)})
    # ---- ramps
    out["ramps"] = [{"kind": kind, "n": n, "values": [fl(v) for v in F.ramp_window(n, kind)]}
                    for kind in F.RAMP_SHAPES for n in (1, 16, 64)]
    # ---- shapes
    out["shapes"] = []
    for sps in (16, 32):
        for beta in (F.KAISER_BETA, None):
            sym = rng.standard_normal(6) + 1j * rng.standard_normal(6)
            sym = np.asarray(sym, np.complex64).astype(complex)
            y = F.shape(sym, sps, F._rrc(sps, F.RRC_SPAN, beta))
            out["shapes"].append({"sps": sps, "kaiser_beta": beta if beta is not None else 0.0, "symbols": flat(sym), "samples": flat(y)})
    # ---- bursts
    bursts = json.loads((REPO / STAGES / "bursts.json").read_text())["tx"]
    out["bursts"] = []
    for name, b in bursts.items():
        out["bursts"].append({"name": name, "file": f"{STAGES}/{b['file']}", "header": b["header"], "has_payload": b["mode"] is not None,
                              "mode": b["mode"] if b["mode"] is not None else 0, "rate": {8: 0, 16: 1, 32: 2}[b["rate_sps"]] if b["mode"] is not None else 0,
                              "user_hex": b["user_hex"] or "", "n_samples": b["n_samples"], "rms": b["rms"],
                              "info": {k: b["info"][k] for k in ("preamble_peak", "header_peak", "training_peak", "payload_peak", "n_header",
                                                                 "n_training", "n_payload", "n_payload_data", "length")}})
    for name, c in NEW_BURSTS.items():
        user = F.test_payload(c["header"].seq, c["n_user"])
        x, info = F.build_burst(c["header"], user, c["mode"], F.PAYLOAD_RATES[c["rate"]], None, 4)
        files[f"burst_tx_{name}.cf32"] = np.asarray(x, np.complex64).tobytes()
        xs = np.asarray(x, np.complex64).astype(complex)
        out["bursts"].append({"name": name, "file": f"cpp/tests/vectors/burst_tx_{name}.cf32", "header": hdr(F.Header.unpack(c["header"].pack())), "has_payload": True,
                              "mode": c["mode"], "rate": c["rate"], "user_hex": user.hex(), "n_samples": len(x),
                              "rms": float(np.sqrt(np.mean(np.abs(xs) ** 2))),
                              "info": {"preamble_peak": info["preamble_peak"], "header_peak": info["header_peak"], "training_peak": info["training_peak"],
                                       "payload_peak": info["payload_peak"], "n_header": info["n_header"], "n_training": info["n_training"],
                                       "n_payload": info["n_payload"], "n_payload_data": info["n_payload_data"], "length": info["length"]}})
    files["tx_shape.json"] = (json.dumps(out, indent=0) + "\n").encode()
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="compare with the committed files, exit 1 on a difference")
    ap.add_argument("--out", default=str(OUT_DIR))
    a = ap.parse_args(argv)
    files = build()
    out = Path(a.out)
    if a.check:
        bad = [n for n, t in files.items() if not (out / n).is_file() or (out / n).read_bytes() != t]
        if bad:
            print("tx shape vectors differ from the generator output: " + ", ".join(bad) + " (run tools/gen_cpp_tx_shape_vectors.py)")
            return 1
        print("tx shape vectors up to date")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for n, t in files.items():
        (out / n).write_bytes(t)
    print("wrote " + ", ".join(f"{n} ({len(t)} B)" for n, t in files.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
