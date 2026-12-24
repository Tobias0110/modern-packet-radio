# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0088 A.4: corrected goodput columns recomputed from STORED results (no long reruns) with the one exchange definition.

    python3 -m analysis.accounting_fix_0088 [--out analysis/results/accounting_fix_0088]

Writes `recomputed.json` (new file; nothing existing is overwritten) for
  * loopback_0075: the goodput columns from the stored mean burst time (the real C++ burst) and the stored FER with `hwprofile.exchange_time_s`;
  * blanker_order_0063: the end-to-end column of the simulation rows (stored PER, `airtime.burst_s`) and of the field rows (stored burst-only and end-to-end
    goodput: the burst time sum is T_a = bits / agg, the old exchange time T_a + n x 0.090, the new T_a + n x exchange_overhead_s);
  * apps/filexfer `linkrate.frame_airtime_s` users (single-frame ceiling, `rate_hint` x 0.85) with the old 90 ms formula for comparison.
"""
import argparse
import json
from pathlib import Path

from modem import fec
from tnc import airtime, hwprofile
from apps.filexfer import linkrate

OLD_OVH = 0.090
HW = hwprofile.PROTOCOL


def old_burst_airtime_s(n_user, mode_id, rate):
    """The formula of `links.burst_airtime_s` before task 0088 (no header pilots, no tails)."""
    from sounder import frame_v1 as F
    md = fec.MODES[mode_id]
    n_data = F.payload_layout(F.payload_length(n_user), fec.mode(mode_id))["n_data"]
    return (F.PREAMBLE_LEN + F.HEADER_SYMBOLS + 1) / F.BASE_RATE + (F.TRAIN_LEN + len(F.pilot_mask(n_data))) / F.PAYLOAD_RATES[rate]


def loopback(res):
    out = []
    for c in res["cells"]:
        row = {"cell": c["cell"], "burst_s": c["burst_s"], "size": c["size"]}
        for pn in ("sdr-dev", "h3_batch_neon"):
            prof = hwprofile.load(pn)
            t_new = prof.exchange_time_s(c["burst_s"])
            old = c["goodput_kbps"][pn]
            ok = 1.0 - c["fer_py_py"]
            row[pn] = {"exchange_s_old": old["exchange_s"], "exchange_s_new": t_new, "kbps_old": old["py_py"], "kbps_new": ok * 8 * c["size"] / t_new / 1e3}
        out.append(row)
    return out


def blanker_sim(sim):
    out = []
    for r in sim["rows"]:
        mode_id = fec.mode(r["mode"])["id"]
        b = airtime.burst_s(r["bytes"], mode_id, 0)
        g = lambda per, ovh: r["bytes"] * 8 * (1 - per) / (b + ovh) / 1e3      # noqa: E731
        # the stored old figure was computed with the old burst (ramp 2.3 ms) + 0.090 s: reconstruct it from the stored value as a check
        old_b = b + (0.0023 - airtime.tail_s(0))       # the old model burst: ramp 2.3 ms instead of the exact tails
        o = {k: r["bytes"] * 8 * (1 - r["per_" + k]) / (old_b + OLD_OVH) / 1e3 for k in ("A", "B")}
        n = {k: g(r["per_" + k], HW.exchange_overhead_s) for k in ("A", "B")}
        out.append({"mode": r["mode"], "bytes": r["bytes"], "imp_rate": r["imp_rate"], "width": r["width"], "gp_A_stored": r["gp_A"], "gp_B_stored": r["gp_B"],
                    "gp_A_new": n["A"], "gp_B_new": n["B"], "diff_B_minus_A_stored": r["gp_diff_B_minus_A"], "diff_B_minus_A_new": n["B"] - n["A"],
                    "stored_vs_reconstructed_A": r["gp_A"] - o["A"]})
    return out


def blanker_field(field):
    out = []
    for stem, ch in field["recs"].items():
        for c in ("ref", "c0", "c1"):
            e = ch[c]["stats_excl"]
            n, agg, e2e = e["payload_bursts"], e["agg_goodput_kbps"], e["e2e_goodput_kbps"]
            if not n or not agg or not e2e:
                continue
            # T_e - T_a = n x 0.090 with T = bits / goodput: bits = n x 0.090 / (1/e2e - 1/agg); new T = T_a + n x ovh
            inv = 1 / e2e - 1 / agg
            new = 1 / (1 / agg + inv * HW.exchange_overhead_s / OLD_OVH)
            out.append({"rec": stem, "chain": c, "payload_bursts": n, "agg_kbps": agg, "e2e_old": e2e, "e2e_new": new})
    return out


def filexfer():
    out = []
    for name, mode in (("QPSK 1/2", 0), ("16-QAM 3/4", 6), ("64-QAM 5/6", 10)):
        for block in (256, 1000, 7875):
            frame = block + 27
            t_new = linkrate.frame_airtime_s(frame, mode, 0)
            t_old = old_burst_airtime_s(frame + 2, mode, 0) + OLD_OVH
            out.append({"mode": name, "block": block, "frame_ms_old": 1e3 * t_old, "frame_ms_new": 1e3 * t_new, "ceiling_old_kbps": block * 8 / t_old / 1e3,
                        "ceiling_new_kbps": block * 8 / t_new / 1e3, "rate_hint_old_kbps": 0.85 * block * 8 / t_old / 1e3, "rate_hint_new_kbps": 0.85 * block * 8 / t_new / 1e3})
    return out


def ax25_tables():
    """The tables of docs/tnc-design.md section 13 (AX.25 cycles, clean channel; as `analysis/two_column_0052.ax25`) with the one exchange
    definition: exchange = exact burst + TA + ACK; the unaggregated window-7 case pays half a turn-around per frame; T2 0.1 s; the client's RR is its own
    one-frame exchange. Also the ping (probe) line of docs/native-interface.md and the clean line of ADR 0026."""
    from analysis import burst_size_study as B
    o, half_ta, t2 = HW.exchange_overhead_s, HW.ta_s / 2, 0.1
    out = {"ax25": {}, "ping": {}, "adr26": {}}
    for mode in ("QPSK 1/2", "16-QAM 3/4", "64-QAM 5/6"):
        rr = B.air(B.nu([17]), mode, 0) + o
        n7 = B.nu([B.FRAME] * 7)
        f1 = B.nu([B.FRAME])
        lens = B.frames_for_policy(mode, 0, B.MAX_BYTES, 99.0)
        n127 = B.nu(lens)
        out["ax25"][mode] = {"w7_unaggregated": 7 * 256 * 8 / (7 * (B.air(f1, mode, 0) + half_ta) + t2 + rr) / 1e3,
                             "w7_aggregated": 7 * 256 * 8 / (B.air(n7, mode, 0) + o + t2 + rr) / 1e3,
                             "w127_aggregated": len(lens) * 256 * 8 / (B.air(n127, mode, 0) + o + t2 + rr) / 1e3, "w127_frames": len(lens)}
    for n in (2048, 7936):
        b = airtime.burst_s(n, 10, 0)
        probe = airtime.ACK_S + airtime.TA_S + airtime.ACK_S        # header-only burst + TA + header-only ACK (the probe exchange)
        out["ping"][str(n)] = {"without": n * 8 / (b + o) / 1e3, "with_probe": n * 8 / (b + o + probe) / 1e3, "probe_s": probe}
    for cap in (2048, 7936):
        lens = B.frames_for_policy("64-QAM 5/6", 0, cap, 99.0)
        nn = B.nu(lens)
        out["adr26"][str(cap)] = {"frames": len(lens), "user_bytes": nn, "kbps": sum(lens) * 8 / (B.air(nn, "64-QAM 5/6", 0) + o) / 1e3}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("analysis/results/accounting_fix_0088"))
    a = ap.parse_args(argv)
    R = Path("analysis/results")
    res = {"loopback_0075": loopback(json.loads((R / "loopback_0075/results.json").read_text())),
           "blanker_sim": blanker_sim(json.loads((R / "blanker_order_0063/sim.json").read_text())),
           "blanker_field": blanker_field(json.loads((R / "blanker_order_0063/field.json").read_text())),
           "filexfer": filexfer(), "tnc_design_13": ax25_tables()}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "recomputed.json").write_text(json.dumps(res, indent=1))
    print("written", a.out / "recomputed.json")


if __name__ == "__main__":
    main()
