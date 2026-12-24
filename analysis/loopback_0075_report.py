# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Report (report.md) of analysis/loopback_0075.py from its results dict. The notes file (analysis/results/loopback_0075/notes.md, written by hand after looking at the
disagreements) is appended when it exists."""
import json
import os


def _pct(x):
    return f"{100 * x:.1f}"


def write_report(res, path, notes_path=None):
    p, t = res["params"], res["totals"]
    L = ["Written for: the project owner and Matthias (task 0075 item 3c).", "",
         "# PC loopback of the whole C++ modem against the Python modem (task 0075 item 3c)", "",
         "Reused: `cpp/src/tx` (BurstBuilder), `cpp/src/rx` (Decimator, BurstSearch, Demodulator), `sounder/frame_v1.py` build_burst, `analysis/rx_v1.py` receive with the integer Viterbi "
         "(`modem/precision.py`, `sim/viterbi_int.py`), `analysis/synth_v1.py` recording (channel, CFO, SFO, noise), `sim/cmp.py` draw_channel, the case generator conventions of "
         "`analysis/demod_port_0075.py`, `tnc/hwprofile.py` exchange_time_s, `tools/gen_cpp_tx_vectors.py` user_gen, `modem/parallel.py`. New: `cpp/tools/modem_loopback.cpp`, "
         "`analysis/loopback_0075.py`, `analysis/loopback_0075_report.py`, `tests/test_loopback_0075.py`.", "",
         f"Cases: {t['cases']:,} frames in {p['cells']} cells ({p['cases_per_cell']} per cell of the set main, {p['cases_per_cell_thr']} per cell of the set thr), jobs {p['jobs']}, wall time {res['wall_seconds']} s "
         f"(CPU: Python TX + C++ TX {res['cpu_seconds']['t_tx']} s, C++ RX {res['cpu_seconds']['t_cpp']} s, Python RX x3 {res['cpu_seconds']['t_py']} s). Seed {p['seed']}.", "",
         "## Result", "",
         f"Received frames over all cells: Python TX -> Python RX {t['py_py']}, Python TX -> C++ RX {t['py_cpp']}, C++ TX -> Python RX {t['cpp_py']}, C++ TX -> C++ RX {t['cpp_cpp']} "
         f"(of {t['cases']}); Python TX -> Python RX with the float Viterbi {t['py_pyfloat']}. "
         f"Frames where Python RX and C++ RX disagree on the same recording: {t['disagree_cross']} (PP/PC plus CP/CC); "
         f"where C++ TX instead of Python TX changes the outcome for the Python RX: {t['disagree_tx_effect']}; "
         f"Python TX -> Python RX and C++ TX -> C++ RX (end to end): {t['disagree_py_vs_cpp_rx']}. Largest relative RMS difference of the two TX waveforms: {t['tx_rel_rms_max']:.2e}.", "",
         "## Per cell", "",
         "FER in percent. `PP` Python TX -> Python RX (integer Viterbi), `PC` Python TX -> C++ RX, `CP` C++ TX -> Python RX, `CC` C++ TX -> C++ RX, `PPf` Python TX -> Python RX "
         "with the float Viterbi (reference only). dis = frames with another outcome: PP/CC end to end, PP/PC and CP/CC (same recording, RX differs), PP/CP (TX differs). "
         "Goodput = (1 - FER) x 8 x user bytes / exchange time, kbit/s, exchange time of profile sdr-dev (burst + TA + ACK = burst + 0.432 s since task 0088; burst + 0.469 s before) and h3_batch_neon (burst + 0.0532 s; burst + 0.09 s before, header counted twice), the same for both modems.", "",
         "| cell | n | FER PP | FER PC | FER CP | FER CC | FER PPf | dis PP/CC | dis PP/PC | dis CP/CC | dis PP/CP | burst s | goodput PP / CC sdr-dev | goodput PP / CC h3 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|"]
    for c in res["cells"]:
        g1, g2 = c["goodput_kbps"]["sdr-dev"], c["goodput_kbps"]["h3_batch_neon"]
        L.append(f"| {c['cell']} | {c['cases']} | {_pct(c['fer_py_py'])} | {_pct(c['fer_py_cpp'])} | {_pct(c['fer_cpp_py'])} | {_pct(c['fer_cpp_cpp'])} | {_pct(c['fer_py_pyfloat'])} | "
                 f"{c['disagree_py_vs_cpp_rx']} | {c['disagree_same_rec_py_tx']} | {c['disagree_same_rec_cpp_tx']} | {c['disagree_tx_effect_py_rx']} | {c['burst_s']:.3f} | "
                 f"{g1['py_py']:.2f} / {g1['cpp_cpp']:.2f} | {g2['py_py']:.2f} / {g2['cpp_cpp']:.2f} |")
    L += ["", "Frames where the integer Viterbi and the float Viterbi of Python differ in outcome (PP against PPf): "
          + ", ".join(f"{c['cell']}: {c['disagree_int_vs_float_viterbi']}" for c in res["cells"] if c["disagree_int_vs_float_viterbi"]) + "." if any(c["disagree_int_vs_float_viterbi"] for c in res["cells"])
          else "Frames where the integer Viterbi and the float Viterbi of Python differ in outcome: none.", ""]
    mx = max((c["sinr_pay_db_abs_diff_max"] for c in res["cells"] if c["sinr_pay_db_abs_diff_max"] is not None), default=None)
    L.append(f"Largest difference of the payload SINR figure (Python TX recording, both receivers, frames where both decoded): {mx:.2e} dB." if mx is not None else "")
    L += ["", "## Disagreements", ""]
    if not res["disagreements"]:
        L.append("None: in no cell does any of the four combinations decide a frame differently from Python TX -> Python RX.")
    else:
        L += ["| cell | case | pair | reason |", "|---|---:|---|---|"]
        for d in res["disagreements"]:
            L.append(f"| {d['cell']} | {d['case']} | {d['pair']} | {d['reason']} |")
    if notes_path and os.path.exists(notes_path):
        L += ["", open(notes_path).read().rstrip(), ""]
    with open(path, "w") as f:
        f.write("\n".join(L) + "\n")


if __name__ == "__main__":
    import sys
    d = sys.argv[1]
    write_report(json.load(open(os.path.join(d, "results.json"))), os.path.join(d, "report.md"), os.path.join(d, "notes.md"))
