Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Demodulator core on the board against the decode model (task 0075 item 3e)

Written for: the project owner (decision on the decode model of the h3 presets) and Matthias.

**Batch decode, test configuration: not an accepted goodput; the product needs streaming (owner 2026-11-21).** (task 0077 item 1; the h3 batch numbers below describe the batch decoder as a test configuration.)
Reused: `cpp/tools/run_board_tx.sh` (copied as `run_board_demod.sh`, same conditions log), `cpp/tools/demod_bench.cpp` (item 3b), the decode model of `tnc/hwprofile.py` (`decode_ready_s`, c0 / c1 / c2 of `h3_batch_neon`, `analysis/decode_model_0069.py`), `analysis/ack_ready_sim_0069.py` (`_dm().work`: information bits and symbols per burst).

## Result in five lines
1. **The C++ demodulator core (a faithful port of the Python v2 receiver: header stage, 13-point clock grid, adaptive tracking, batch decode) takes 2.0-5.6 x the time the decode model of the h3 presets assumes**, after replacing the direct matched filter by an FFT convolution (before: 5-14 x). 7936 B QPSK 1/2 at 28.3 ksym/s: 1818 ms on the board against 324 ms in the model (2455 ms of air); 64-QAM 5/6 7936 B: 315 against 89 ms; a header-only candidate: 19 ms.
2. **Rule A with the current presets would fail:** the measured decode exceeds the sender's time-out f x (1 + k) + m (k 1.0, m 10 ms) in **175 of 198 cells**, by up to 1.17 s: the sender would give up before the ACK comes. No preset is changed (task: owner decides).
3. **Proposal** (fit of the measured times, non-negative, weighted by the relative error, both passes, 198 cells): **c0 17.1 ms, c1 0.207 us per information bit, c2 20.7 / 23.6 / 28.9 us per symbol** (28.3 / 14.15 / 7.08 ksym/s); rms 6.1 %, largest -20.8 % (mode 0, 7936 B, rate 0: the model would be 21 % short there; k 1.0 covers it). The current h3_batch_neon: c0 5.76 ms, c1 0.374 us, c2 4.3 / 7.1 / 12.7 us. (An unconstrained fit gives a negative c1: the cost follows the symbols, not the bits.)
4. **Goodput if the proposal were adopted** (first-order: the exchange grows by board decode minus model decode; conservative column of `tx_build_model_0075`): 64-QAM 5/6 7936 B 85.3 -> about 65.4 kbit/s (**-19.9**), 2048 B 54.3 -> 44.9 (**-9.4**); QPSK 1/2 7936 B 21.1 -> 14.1 (**-7.0**), 2048 B 18.4 -> 13.5 (**-4.9**). Still above VARA FM wide (5-10 kbit/s real), but a large loss; the loss is real on this hardware with this code whether or not the model says so.
5. **A1 is affected:** A1 (0.426 core) used the spike proxy's decode cost; the measured decode is 0.60-0.74 of the air time at 28.3 ksym/s (0.21-0.24 at 7.08), so a sustained data-burst load plus the idle chain (0.25) approaches or exceeds one core: A1 needs a recomputation with these numbers.

## Board times (pass 1; pass 2 within 16 %; all bursts decoded)
| size, rate | board ms (mode 0 .. mode 10) | model ms | board / model | board / air |
|---|---|---|---|---|
| 7936 B, 28.3 ksym/s | 1817.5 .. 314.8 | 324.2 .. 88.8 | 3.5 .. 5.6 | 0.74 .. 0.60 |
| 7936 B, 14.15 | 1997.0 .. 352.7 | 515.6 .. 127.2 | 2.8 .. 3.9 | 0.41 .. 0.35 |
| 7936 B, 7.08 | 2353.2 .. 422.3 | 897.9 .. 203.9 | 2.1 .. 2.6 | 0.24 .. 0.21 |
| 2048 B, 28.3 | 410.6 .. 90.7 | 88.2 .. 27.3 | 3.3 .. 4.7 | 0.62 .. 0.55 |
| 2048 B, 14.15 | 462.0 .. 100.6 | 137.8 .. 37.3 | 2.7 .. 3.4 | 0.36 .. 0.35 |
| 2048 B, 7.08 | 548.4 .. 120.2 | 236.8 .. 57.3 | 2.1 .. 2.3 | 0.22 .. 0.22 |
| 512 B, 28.3 | 104.3 .. 39.8 | 26.6 .. 11.3 | 3.5 .. 3.9 | 0.53 .. 0.56 |
| 512 B, 14.15 | 117.6 .. 42.6 | 39.2 .. 13.9 | 2.8 .. 3.1 | 0.33 .. 0.41 |
| 512 B, 7.08 | 141.4 .. 47.3 | 64.3 .. 19.1 | 2.1 .. 2.7 | 0.21 .. 0.28 |
Header-only candidate (ACK, noise candidate): 19.2 ms. First run with the direct matched filter (`board_demod0075.log`): 7936 B QPSK 1/2 2441 / 4502 / 12 529 ms at the three rates (5-14 x the model; up to 1.3 x the air time).

## Why the model is short
The decode model of the h3 presets (`decode_model_0069`) was fitted to the spike proxy of task 0062 (a burst matched filter, 50 trainings, 3 equaliser passes, demap, Viterbi). The port follows the Python receiver, which does more per burst: the 13-point clock grid (each point: regressors, equaliser training and a pilot-tracking pass over all pilots; on the PC about 40-50 % of the time of a long burst), the 2001-point header phase grid, adaptive tracking with six half windows, per-symbol cos / sin of the gain, the second header pass. All of it runs after the burst end in the batch form.

## Options (owner)
A. **Make the port faster before touching the model** (no behaviour change): NEON for the regressor / equaliser and the tracker (scalar now), the clock grid with a shared Gram matrix and incremental tracking across the 13 points, refine as an FFT (19 ms per header-only candidate), and, the largest lever, the **streaming decode** (`h3_streaming`: decode codeword by codeword during the burst; the clock grid and tracking need the checkpoint model of `docs/cpp-port/streaming-rx-0054.md`). Several days; the model may then hold.
B. **Adopt the proposal now** (coefficients above in `h3_batch_neon` / `h3_batch_scalar` / `h3_unknown_peer`): rule A becomes correct for this code; goodput as in line 4. Hours.
C. **B now, A afterwards**, the model refitted after each step (my recommendation: the time-out must not be short of the real decode on the first two-board link).
Redundancy check: a profile setting (host side), no wire byte, no native key; 0 bytes on air. Goodput: see line 4 (only if B or C is chosen).

## Conditions
`nanopineo`, governor `performance`, 1296 MHz at start, after pass 1 and at the end; FFT run 38.5 / 46.5 / 47.7 degC, load at start 0.15 (valid); direct run 36.6 / 50.4 / 48.6 degC, load 0.21 (valid). Build `cpp/build.sh cross --simd neon` (PFFFT NEON; demodulator scalar except the FFT), `demod_bench` median of 5 per cell, bursts at 35 dB Es/N0 with 2 kHz CFO.
