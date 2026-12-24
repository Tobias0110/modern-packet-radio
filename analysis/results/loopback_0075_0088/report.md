Task 0088: goodput columns recomputed from the stored burst times and FERs of analysis/results/loopback_0075 (one exchange definition; no C++ rerun); the old report is superseded. Old figures: analysis/results/loopback_0075/report.md.

Written for: the project owner and Matthias (task 0075 item 3c).

# PC loopback of the whole C++ modem against the Python modem (task 0075 item 3c)

Reused: `cpp/src/tx` (BurstBuilder), `cpp/src/rx` (Decimator, BurstSearch, Demodulator), `sounder/frame_v1.py` build_burst, `analysis/rx_v1.py` receive with the integer Viterbi (`modem/precision.py`, `sim/viterbi_int.py`), `analysis/synth_v1.py` recording (channel, CFO, SFO, noise), `sim/cmp.py` draw_channel, the case generator conventions of `analysis/demod_port_0075.py`, `tnc/hwprofile.py` exchange_time_s, `tools/gen_cpp_tx_vectors.py` user_gen, `modem/parallel.py`. New: `cpp/tools/modem_loopback.cpp`, `analysis/loopback_0075.py`, `analysis/loopback_0075_report.py`, `tests/test_loopback_0075.py`.

Cases: 4,500 frames in 27 cells (200 per cell of the set main, 100 per cell of the set thr), jobs 2, wall time 3610.8 s (CPU: Python TX + C++ TX 120.9 s, C++ RX 979.5 s, Python RX x3 4988.9 s). Seed 75033.

## Result

Received frames over all cells: Python TX -> Python RX 3121, Python TX -> C++ RX 3121, C++ TX -> Python RX 3121, C++ TX -> C++ RX 3121 (of 4500); Python TX -> Python RX with the float Viterbi 3121. Frames where Python RX and C++ RX disagree on the same recording: 0 (PP/PC plus CP/CC); where C++ TX instead of Python TX changes the outcome for the Python RX: 0; Python TX -> Python RX and C++ TX -> C++ RX (end to end): 0. Largest relative RMS difference of the two TX waveforms: 1.14e-07.

## Per cell

FER in percent. `PP` Python TX -> Python RX (integer Viterbi), `PC` Python TX -> C++ RX, `CP` C++ TX -> Python RX, `CC` C++ TX -> C++ RX, `PPf` Python TX -> Python RX with the float Viterbi (reference only). dis = frames with another outcome: PP/CC end to end, PP/PC and CP/CC (same recording, RX differs), PP/CP (TX differs). Goodput = (1 - FER) x 8 x user bytes / exchange time, kbit/s, exchange time of profile sdr-dev (burst + TA + ACK = burst + 0.432 s since task 0088; burst + 0.469 s before) and h3_batch_neon (burst + 0.0532 s; burst + 0.09 s before, header counted twice), the same for both modems.

| cell | n | FER PP | FER PC | FER CP | FER CC | FER PPf | dis PP/CC | dis PP/PC | dis CP/CC | dis PP/CP | burst s | goodput PP / CC sdr-dev | goodput PP / CC h3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| main/QPSK 1/2/256B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.118 | 3.72 / 3.72 | 11.95 / 11.95 |
| main/QPSK 1/2/256B/ALPINE/18dB | 200 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0 | 0 | 0 | 0 | 0.118 | 3.70 / 3.70 | 11.89 / 11.89 |
| main/QPSK 1/2/2048B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.664 | 14.94 / 14.94 | 22.84 / 22.84 |
| main/QPSK 1/2/2048B/ALPINE/18dB | 200 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0 | 0 | 0 | 0 | 0.664 | 14.87 / 14.87 | 22.72 / 22.72 |
| main/QPSK 1/2/7936B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 2.455 | 21.99 / 21.99 | 25.31 / 25.31 |
| main/QPSK 1/2/7936B/ALPINE/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 2.455 | 21.99 / 21.99 | 25.31 / 25.31 |
| main/16-QAM 3/4/256B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.066 | 4.11 / 4.11 | 17.22 / 17.22 |
| main/16-QAM 3/4/256B/ALPINE/18dB | 200 | 11.0 | 11.0 | 11.0 | 11.0 | 11.0 | 0 | 0 | 0 | 0 | 0.066 | 3.66 / 3.66 | 15.33 / 15.33 |
| main/16-QAM 3/4/2048B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.248 | 24.09 / 24.09 | 54.43 / 54.43 |
| main/16-QAM 3/4/2048B/ALPINE/18dB | 200 | 16.5 | 16.5 | 16.5 | 16.5 | 16.5 | 0 | 0 | 0 | 0 | 0.248 | 20.12 / 20.12 | 45.45 / 45.45 |
| main/16-QAM 3/4/7936B/clean/18dB | 200 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 0 | 0 | 0.845 | 49.70 / 49.70 | 70.67 / 70.67 |
| main/16-QAM 3/4/7936B/ALPINE/18dB | 200 | 13.5 | 13.5 | 13.5 | 13.5 | 13.5 | 0 | 0 | 0 | 0 | 0.845 | 42.99 / 42.99 | 61.13 / 61.13 |
| main/64-QAM 5/6/256B/clean/18dB | 200 | 71.0 | 71.0 | 71.0 | 71.0 | 70.5 | 0 | 0 | 0 | 0 | 0.055 | 1.22 / 1.22 | 5.48 / 5.48 |
| main/64-QAM 5/6/256B/ALPINE/18dB | 200 | 65.5 | 65.5 | 65.5 | 65.5 | 66.0 | 0 | 0 | 0 | 0 | 0.055 | 1.45 / 1.45 | 6.52 / 6.52 |
| main/64-QAM 5/6/2048B/clean/18dB | 200 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0 | 0 | 0 | 0 | 0.164 | 0.00 / 0.00 | 0.00 / 0.00 |
| main/64-QAM 5/6/2048B/ALPINE/18dB | 200 | 79.5 | 79.5 | 79.5 | 79.5 | 79.5 | 0 | 0 | 0 | 0 | 0.164 | 5.63 / 5.63 | 15.43 / 15.43 |
| main/64-QAM 5/6/7936B/clean/18dB | 200 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0 | 0 | 0 | 0 | 0.523 | 0.00 / 0.00 | 0.00 / 0.00 |
| main/64-QAM 5/6/7936B/ALPINE/18dB | 200 | 87.0 | 87.0 | 87.0 | 87.0 | 87.0 | 0 | 0 | 0 | 0 | 0.523 | 8.64 / 8.64 | 14.32 / 14.32 |
| thr/QPSK 1/2/256B/ALPINE/5.6dB | 100 | 29.0 | 29.0 | 29.0 | 29.0 | 29.0 | 0 | 0 | 0 | 0 | 0.118 | 2.64 / 2.64 | 8.49 / 8.49 |
| thr/QPSK 1/2/2048B/ALPINE/5.6dB | 100 | 31.0 | 31.0 | 31.0 | 31.0 | 31.0 | 0 | 0 | 0 | 0 | 0.664 | 10.31 / 10.31 | 15.76 / 15.76 |
| thr/QPSK 1/2/7936B/ALPINE/5.6dB | 100 | 40.0 | 40.0 | 40.0 | 40.0 | 40.0 | 0 | 0 | 0 | 0 | 2.455 | 13.19 / 13.19 | 15.18 / 15.18 |
| thr/16-QAM 3/4/256B/ALPINE/14.7dB | 100 | 35.0 | 35.0 | 35.0 | 35.0 | 35.0 | 0 | 0 | 0 | 0 | 0.066 | 2.67 / 2.67 | 11.19 / 11.19 |
| thr/16-QAM 3/4/2048B/ALPINE/14.7dB | 100 | 31.0 | 31.0 | 31.0 | 31.0 | 31.0 | 0 | 0 | 0 | 0 | 0.248 | 16.63 / 16.63 | 37.56 / 37.56 |
| thr/16-QAM 3/4/7936B/ALPINE/14.7dB | 100 | 35.0 | 35.0 | 35.0 | 35.0 | 35.0 | 0 | 0 | 0 | 0 | 0.845 | 32.31 / 32.31 | 45.93 / 45.93 |
| thr/64-QAM 5/6/256B/ALPINE/21.8dB | 100 | 24.0 | 24.0 | 24.0 | 24.0 | 24.0 | 0 | 0 | 0 | 0 | 0.055 | 3.19 / 3.19 | 14.35 / 14.35 |
| thr/64-QAM 5/6/2048B/ALPINE/21.8dB | 100 | 31.0 | 31.0 | 31.0 | 31.0 | 31.0 | 0 | 0 | 0 | 0 | 0.164 | 18.95 / 18.95 | 51.93 / 51.93 |
| thr/64-QAM 5/6/7936B/ALPINE/21.8dB | 100 | 33.0 | 33.0 | 33.0 | 33.0 | 33.0 | 0 | 0 | 0 | 0 | 0.523 | 44.52 / 44.52 | 73.80 / 73.80 |

Frames where the integer Viterbi and the float Viterbi of Python differ in outcome (PP against PPf): main/64-QAM 5/6/256B/clean/18dB: 9, main/64-QAM 5/6/256B/ALPINE/18dB: 1, thr/64-QAM 5/6/2048B/ALPINE/21.8dB: 2.

Largest difference of the payload SINR figure (Python TX recording, both receivers, frames where both decoded): 4.44e-04 dB.

## Disagreements

None: in no cell does any of the four combinations decide a frame differently from Python TX -> Python RX.
