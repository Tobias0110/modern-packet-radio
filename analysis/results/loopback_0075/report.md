Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
Written for: the project owner and Matthias (task 0075 item 3c).

# PC loopback of the whole C++ modem against the Python modem (task 0075 item 3c)

Reused: `cpp/src/tx` (BurstBuilder), `cpp/src/rx` (Decimator, BurstSearch, Demodulator), `sounder/frame_v1.py` build_burst, `analysis/rx_v1.py` receive with the integer Viterbi (`modem/precision.py`, `sim/viterbi_int.py`), `analysis/synth_v1.py` recording (channel, CFO, SFO, noise), `sim/cmp.py` draw_channel, the case generator conventions of `analysis/demod_port_0075.py`, `tnc/hwprofile.py` exchange_time_s, `tools/gen_cpp_tx_vectors.py` user_gen, `modem/parallel.py`. New: `cpp/tools/modem_loopback.cpp`, `analysis/loopback_0075.py`, `analysis/loopback_0075_report.py`, `tests/test_loopback_0075.py`.

Cases: 4,500 frames in 27 cells (200 per cell of the set main, 100 per cell of the set thr), jobs 2, wall time 3610.8 s (CPU: Python TX + C++ TX 120.9 s, C++ RX 979.5 s, Python RX x3 4988.9 s). Seed 75033.

## Result

Received frames over all cells: Python TX -> Python RX 3121, Python TX -> C++ RX 3121, C++ TX -> Python RX 3121, C++ TX -> C++ RX 3121 (of 4500); Python TX -> Python RX with the float Viterbi 3121. Frames where Python RX and C++ RX disagree on the same recording: 0 (PP/PC plus CP/CC); where C++ TX instead of Python TX changes the outcome for the Python RX: 0; Python TX -> Python RX and C++ TX -> C++ RX (end to end): 0. Largest relative RMS difference of the two TX waveforms: 1.14e-07.

## Per cell

FER in percent. `PP` Python TX -> Python RX (integer Viterbi), `PC` Python TX -> C++ RX, `CP` C++ TX -> Python RX, `CC` C++ TX -> C++ RX, `PPf` Python TX -> Python RX with the float Viterbi (reference only). dis = frames with another outcome: PP/CC end to end, PP/PC and CP/CC (same recording, RX differs), PP/CP (TX differs). Goodput = (1 - FER) x 8 x user bytes / exchange time, kbit/s, exchange time of profile sdr-dev (burst + 0.469 s overhead) and h3_batch_neon (burst + 0.09 s), the same for both modems.

| cell | n | FER PP | FER PC | FER CP | FER CC | FER PPf | dis PP/CC | dis PP/PC | dis CP/CC | dis PP/CP | burst s | goodput PP / CC sdr-dev | goodput PP / CC h3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| main/QPSK 1/2/256B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.118 | 3.49 / 3.49 | 9.84 / 9.84 |
| main/QPSK 1/2/256B/ALPINE/18dB | 200 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0 | 0 | 0 | 0 | 0.118 | 3.47 / 3.47 | 9.79 / 9.79 |
| main/QPSK 1/2/2048B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.664 | 14.46 / 14.46 | 21.72 / 21.72 |
| main/QPSK 1/2/2048B/ALPINE/18dB | 200 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0 | 0 | 0 | 0 | 0.664 | 14.39 / 14.39 | 21.62 / 21.62 |
| main/QPSK 1/2/7936B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 2.455 | 21.71 / 21.71 | 24.94 / 24.94 |
| main/QPSK 1/2/7936B/ALPINE/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 2.455 | 21.71 / 21.71 | 24.94 / 24.94 |
| main/16-QAM 3/4/256B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.066 | 3.83 / 3.83 | 13.15 / 13.15 |
| main/16-QAM 3/4/256B/ALPINE/18dB | 200 | 11.0 | 11.0 | 11.0 | 11.0 | 11.0 | 0 | 0 | 0 | 0 | 0.066 | 3.41 / 3.41 | 11.70 / 11.70 |
| main/16-QAM 3/4/2048B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.248 | 22.86 / 22.86 | 48.51 / 48.51 |
| main/16-QAM 3/4/2048B/ALPINE/18dB | 200 | 16.5 | 16.5 | 16.5 | 16.5 | 16.5 | 0 | 0 | 0 | 0 | 0.248 | 19.09 / 19.09 | 40.50 / 40.50 |
| main/16-QAM 3/4/7936B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.845 | 48.31 / 48.31 | 67.89 / 67.89 |
| main/16-QAM 3/4/7936B/ALPINE/18dB | 200 | 13.5 | 13.5 | 13.5 | 13.5 | 13.5 | 0 | 0 | 0 | 0 | 0.845 | 41.79 / 41.79 | 58.72 / 58.72 |
| main/64-QAM 5/6/256B/clean/18dB | 200 | 71.0 | 71.0 | 71.0 | 71.0 | 70.5 | 0 | 0 | 0 | 0 | 0.055 | 1.13 / 1.13 | 4.09 / 4.09 |
| main/64-QAM 5/6/256B/ALPINE/18dB | 200 | 65.5 | 65.5 | 65.5 | 65.5 | 66.0 | 0 | 0 | 0 | 0 | 0.055 | 1.35 / 1.35 | 4.87 / 4.87 |
| main/64-QAM 5/6/2048B/clean/18dB | 200 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0 | 0 | 0 | 0 | 0.164 | 0.00 / 0.00 | 0.00 / 0.00 |
| main/64-QAM 5/6/2048B/ALPINE/18dB | 200 | 79.5 | 79.5 | 79.5 | 79.5 | 79.5 | 0 | 0 | 0 | 0 | 0.164 | 5.30 / 5.30 | 13.20 / 13.20 |
| main/64-QAM 5/6/7936B/clean/18dB | 200 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0 | 0 | 0 | 0 | 0.523 | 0.00 / 0.00 | 0.00 / 0.00 |
| main/64-QAM 5/6/7936B/ALPINE/18dB | 200 | 87.0 | 87.0 | 87.0 | 87.0 | 87.0 | 0 | 0 | 0 | 0 | 0.523 | 8.32 / 8.32 | 13.46 / 13.46 |
| thr/QPSK 1/2/256B/ALPINE/5.6dB | 100 | 29.0 | 29.0 | 29.0 | 29.0 | 29.0 | 0 | 0 | 0 | 0 | 0.118 | 2.48 / 2.48 | 6.99 / 6.99 |
| thr/QPSK 1/2/2048B/ALPINE/5.6dB | 100 | 31.0 | 31.0 | 31.0 | 31.0 | 31.0 | 0 | 0 | 0 | 0 | 0.664 | 9.98 / 9.98 | 14.99 / 14.99 |
| thr/QPSK 1/2/7936B/ALPINE/5.6dB | 100 | 40.0 | 40.0 | 40.0 | 40.0 | 40.0 | 0 | 0 | 0 | 0 | 2.455 | 13.03 / 13.03 | 14.97 / 14.97 |
| thr/16-QAM 3/4/256B/ALPINE/14.7dB | 100 | 35.0 | 35.0 | 35.0 | 35.0 | 35.0 | 0 | 0 | 0 | 0 | 0.066 | 2.49 / 2.49 | 8.55 / 8.55 |
| thr/16-QAM 3/4/2048B/ALPINE/14.7dB | 100 | 31.0 | 31.0 | 31.0 | 31.0 | 31.0 | 0 | 0 | 0 | 0 | 0.248 | 15.77 / 15.77 | 33.47 / 33.47 |
| thr/16-QAM 3/4/7936B/ALPINE/14.7dB | 100 | 35.0 | 35.0 | 35.0 | 35.0 | 35.0 | 0 | 0 | 0 | 0 | 0.845 | 31.40 / 31.40 | 44.13 / 44.13 |
| thr/64-QAM 5/6/256B/ALPINE/21.8dB | 100 | 24.0 | 24.0 | 24.0 | 24.0 | 24.0 | 0 | 0 | 0 | 0 | 0.055 | 2.97 / 2.97 | 10.72 / 10.72 |
| thr/64-QAM 5/6/2048B/ALPINE/21.8dB | 100 | 31.0 | 31.0 | 31.0 | 31.0 | 31.0 | 0 | 0 | 0 | 0 | 0.164 | 17.85 / 17.85 | 44.42 / 44.42 |
| thr/64-QAM 5/6/7936B/ALPINE/21.8dB | 100 | 33.0 | 33.0 | 33.0 | 33.0 | 33.0 | 0 | 0 | 0 | 0 | 0.523 | 42.87 / 42.87 | 69.38 / 69.38 |

Frames where the integer Viterbi and the float Viterbi of Python differ in outcome (PP against PPf): main/64-QAM 5/6/256B/clean/18dB: 9, main/64-QAM 5/6/256B/ALPINE/18dB: 1, thr/64-QAM 5/6/2048B/ALPINE/21.8dB: 2.

Largest difference of the payload SINR figure (Python TX recording, both receivers, frames where both decoded): 4.44e-04 dB.

## Disagreements

None: in no cell does any of the four combinations decide a frame differently from Python TX -> Python RX.

## Front end (interpretation)

`analysis/rx_v1.py receive()` takes the recording at 226.4 kS/s, near 0 Hz, and applies no channel filter: its front end is the search decimator of `analysis/rx_v1_search.py` (4:1, 81 taps) inside `S.detect`, then refine, header stage, payload stage. The 125-tap channel filter at the full rate belongs to the capture path, not to `receive()`, and it is not ported. So the C++ side runs exactly the same chain with the ported parts (Decimator -> BurstSearch::detect -> Demodulator::demodulate per candidate, busy rule of `receive()` applied in the tool), and both receivers read the **same float32 file** (the recording is rounded to complex64 once, the Python receiver gets that rounded array). No filter is applied to either side. The 18 dB Es/N0 is that of the payload data symbols (`synth_v1.recording`: noise scale from the Es of the Python burst info, which holds for the C++ burst too since both bursts differ by 1.1e-7 relative RMS).

## Reading of the table

- Equality is not trivial: 1379 of the 4500 frames fail (64-QAM 5/6 at 18 dB is below its 20.8 dB design threshold, the ALPINE fades and the cells at the design threshold fail 24-40 % on purpose) and every one of them fails in all four combinations, with the same codeword CRC pattern; no frame is received by one combination only. Python RX and C++ RX also give the same header decision and codeword pattern on every one of the 4500 recordings of the Python TX (column `cw_pattern_differs_py_vs_cpp` in results.json: 0).
- TX: the C++ and the Python burst have the same length in every case and a relative RMS difference of at most 1.1e-7 (float32 rounding), so the TX side changes no outcome (PP/CP column 0).
- Reference, float Viterbi of Python (the default of the Python receiver): its outcome differs from the integer Viterbi in 12 of 4500 frames, all in cells at or beyond the design threshold of 64-QAM 5/6 (256 B clean 18 dB 9, 256 B ALPINE 18 dB 1, 2048 B ALPINE 21.8 dB 2; net effect on the FER of those cells at most 4.5 points, in both directions). The integer Viterbi is the normative decoder (2026-11-17), so the C++ port is compared with it; the C++ result is identical to the integer one.
- Goodput: (1 - FER) x 8 x user bytes / exchange time, `tnc.hwprofile exchange_time_s(burst air time)` of profile sdr-dev (burst + 0.469 s) and h3_batch_neon (burst + 0.09 s); one value for both modems, so the goodput of the C++ modem equals that of the Python modem in every cell, as the FER does. No decision of this task reduces goodput (0 kbit/s).
- Not covered here: ACK / header-only frames, two bursts per recording, STRESS, payload rates 1 and 2, the other 8 modes, frame sizes other than 256 / 2048 / 7936 B (the 3b check `demod_port_0075` covers modes 0..10, rates 0..2, 1..7936 B, STRESS, truncated and two-burst recordings stage by stage). Only one frame per recording, CFO uniform +-5 kHz, SFO uniform +-50 ppm.

## Verdict

PASS. Over 4500 frames in 27 cells the C++ modem (TX build and RX chain) takes exactly the same frame decisions as the Python modem with the integer Viterbi: FER identical in every cell for Python TX / Python RX, Python TX / C++ RX, C++ TX / Python RX and C++ TX / C++ RX, no disagreeing frame, payload SINR figures within 4.4e-4 dB. No bug found in any module.

## Reproduce

    bash cpp/build.sh release --build-dir cpp/build-loop0075
    python3 -m analysis.loopback_0075 --cases 200 --cases-thr 100 --jobs 2 --out analysis/results/loopback_0075      # PC, 3611 s on 2 jobs
    python3 -m analysis.loopback_0075_report analysis/results/loopback_0075                                           # report.md again from results.json + notes.md

Larger grid on the sim-box (not run; about 0.8 s CPU per frame, 2000 frames per cell = 54 000 frames = about 12 h CPU, about 13 min on 54 jobs; the sim-box /tmp is noexec, build on /work):

    sim-start; ssh sim-box 'cd /work/modern-packet-radio && bash cpp/build.sh release --build-dir /work/loop0075_build && \
      python3 -m analysis.loopback_0075 --cases 2000 --cases-thr 1000 --jobs 54 --build-dir /work/loop0075_build --tmp-dir /work/tmp --out /work/loop0075_out'; sim-sync-down

