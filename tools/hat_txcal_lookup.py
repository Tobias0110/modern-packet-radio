#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""The stored SX1255 TX LO correction for a board, frequency and TX gain (task 0097 E.4): the one place where Python and the C++ layer get the numbers.

    python3 tools/hat_txcal_lookup.py --freq-mhz 430.0 --dac 3 --mixer 4 [--board-id hat-4206e123] [--method fsu|loopback] [--freq-tol-mhz 2.0]
    prints one JSON line {"i", "q", "peak_limit", "tx_dc_i", ...}; the C++ tools take the offset as   --tx-dc I,Q   (the one fixed scale is derived from it, task 0098 G)
    (worker_tx_check, worker_soak) and the Python binding as   tx_dc_i=I, tx_dc_q=Q.

Rule (docs/hardware/sx1255-tx-calibration.md sections 1, 4, 5): the file bench/hat_txcal/<board-id>.json holds the entries of the calibration runs. The latest feasible
entry for the frequency is taken whose TX gain is the nearest to the wanted one (an exact (dac, mixer) match when there is one: gain distance 0), and its correction is
scaled by the measured gain law c(g) = c0 x 10^(-(g - g0)/20) (g: the DAC-to-RF gain of tools/sx1255_txcal.gain_scale_db: 3.0 dB per dac code, the measured
mixer steps 1.22 / 2.38 / 1.93 / 1.90 dB, 2 dB per code beyond 4: not measured there). The frequency must equal an entry's frequency; with --freq-tol-mhz (default 2.0,
inside the 428-432 MHz passband of X1: the 0088 readings at 428.5 / 430 / 431.5 MHz agree within their scatter, section 6.3) an entry within the tolerance is used and the
result says so (freq_offset_hz); outside it is an error (no data for 437.7 MHz: the correction is not known there, the caller must not guess).
peak_limit = 0.98 - max(|c_I|, |c_Q|) (the headroom of the stream with the offset, tools/raspi-board/hat0088/txcal_stream.CLIP_FS); the layer multiplies every burst by the one constant (peak_limit / 0.48, cpp/src/transceiver/tx_level.h; task 0098 G; before: it scaled every burst to
min(its tx_peak_limit, that), tools/sx1255_txcal.stream_peak_limit_fs. A correction outside 0.9 FS per component is an error (the calibration never writes one).
Board id: --board-id, else hat-<first 8 hex of /proc/device-tree/hat/uuid> when readable, else the one file in bench/hat_txcal/.
"""
import argparse
import json
import math
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import sx1255_txcal as T  # noqa: E402

STORE = TOOLS.parent / "bench" / "hat_txcal"
HAT_UUID = Path("/proc/device-tree/hat/uuid")
DEFAULT_FREQ_TOL_HZ = 2.0e6


class LookupError_(Exception):
    """No usable entry (the message says why)."""


def board_id_auto(store=STORE, uuid_path=HAT_UUID):
    try:
        text = Path(uuid_path).read_text().strip().replace("-", "").replace("\x00", "")
        if len(text) >= 8:
            return "hat-" + text[:8].lower()
    except OSError:
        pass
    files = sorted(Path(store).glob("*.json"))
    if len(files) == 1:
        return files[0].stem
    raise LookupError_("board id: give --board-id (no readable HAT uuid, %d stored files)" % len(files))


def lookup(board_id, freq_hz, dac, mixer, method=None, freq_tol_hz=DEFAULT_FREQ_TOL_HZ, store=STORE):
    """The scaled correction and the peak limit as a dict; LookupError_ when there is no entry."""
    path = Path(store) / ("%s.json" % board_id)
    if not path.exists():
        raise LookupError_("no stored calibration for board %s (%s)" % (board_id, path))
    d = json.loads(path.read_text())
    g_target = T.gain_scale_db(dac, mixer)
    best = None   # (key, entry); key: smaller is better: frequency distance, gain distance, then the latest date
    for index, e in enumerate(d.get("entries", [])):
        if not e.get("feasible", True) or (method is not None and e["method"] != method):
            continue
        df = abs(e["freq_hz"] - freq_hz)
        if df >= 1.0 and df > freq_tol_hz:
            continue
        dg = abs(T.gain_scale_db(e["tx_dac_gain"], e["tx_mixer_gain"]) - g_target)
        key = (0 if df < 1.0 else 1, round(dg, 6), -index)   # the later index wins a tie (the file is appended in time order)
        if best is None or key < best[0]:
            best = (key, e)
    if best is None:
        raise LookupError_("no feasible entry for board %s at %.6f MHz (tolerance %.3f MHz)%s" % (board_id, freq_hz / 1e6, freq_tol_hz / 1e6,
                                                                                               "" if method is None else ", method " + method))
    e = best[1]
    g0 = T.gain_scale_db(e["tx_dac_gain"], e["tx_mixer_gain"])
    c = T.scale_correction(complex(e["correction"][0], e["correction"][1]), g_target, g0)
    if max(abs(c.real), abs(c.imag)) > 0.9:
        raise LookupError_("the scaled correction (%.4f, %.4f) is outside 0.9 FS: not reachable by an offset at this gain" % (c.real, c.imag))
    return {
        "i": c.real, "q": c.imag, "peak_limit": T.stream_peak_limit_fs(c),
        "board_id": board_id, "freq_hz": freq_hz, "tx_dac_gain": dac, "tx_mixer_gain": mixer, "gain_db": g_target,
        "scaled_db": g_target - g0, "freq_offset_hz": e["freq_hz"] - freq_hz,
        "source_entry": {k: e.get(k) for k in ("method", "date", "commit", "freq_hz", "tx_dac_gain", "tx_mixer_gain", "correction", "suppression_db", "converged")},
        "law": "c(g) = c0 x 10^(-(g - g0)/20), g0 = %.2f dB" % g0,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--board-id")
    ap.add_argument("--freq-mhz", type=float, required=True)
    ap.add_argument("--dac", type=int, required=True, help="tx_dac_gain 0..3")
    ap.add_argument("--mixer", type=int, required=True, help="tx_mixer_gain 0..15")
    ap.add_argument("--method", choices=("fsu", "loopback"))
    ap.add_argument("--freq-tol-mhz", type=float, default=DEFAULT_FREQ_TOL_HZ / 1e6)
    ap.add_argument("--store", default=str(STORE))
    a = ap.parse_args(argv)
    try:
        board = a.board_id or board_id_auto(a.store)
        out = lookup(board, a.freq_mhz * 1e6, a.dac, a.mixer, a.method, a.freq_tol_mhz * 1e6, a.store)
    except (LookupError_, ValueError) as exc:
        print("hat_txcal_lookup: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
