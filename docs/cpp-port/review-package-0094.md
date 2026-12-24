<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0094 (planning update 82)

For Matthias. Update 82 is a cleanup update. The only change in `cpp/` is section C: the late-ACK bound of the receiver's ACK
decision is now computed **per burst**, and `Settings` therefore carries the decode model. No thread, queue, worker path,
`rx/` or `frame/` code is touched.

## C. The per-burst late-ACK bound (owner, 2026-12-16)

The owner decided that the bound is the sender's own rule. For a burst the receiver answers, the bound is the end of the
sender's ACK slot as the sender computes it, measured from the burst end:
`TA + ACK + m + max(0, g - TA/2)`, with `g = max(TA/2, min_ack_delay, f x (1 + k))`. This is `tnc/hwprofile.py`
`HwProfile.ack_timeout_for` (rule A of task 0069). Here f is the decode-ready time of the burst:
`f = c0 + c1 x info bits + c2[rate] x symbols`, with the counts of `_work`. With `decode_streaming`, the counts are those of
the tail codeword. A header-only burst has no decode term, as with the probe time-out of `run_exchange`.

This replaces the single number of review package 0093 D.4 (53.21 ms = 10217 samples). The D.4 caveat paragraph no longer
applies: that number counted as late the receiver's own ACK after a long slow burst, which legitimately starts up to
347 ms after the burst end.

### C.1 What changed in `cpp/`
| file | change |
|---|---|
| `src/exchange/settings.h/.cpp` | new `struct DecodeModel { float c0; float c1_per_bit; float c2_per_symbol[PAYLOAD_RATES_COUNT]; bool streaming; float k; int64_t margin; }`, all values in device samples. In `Settings`, `late_ack_bound` is removed, and `ack_duration` (int64, `HwProfile.ack_s`) and `decode` (`DecodeModel`) are added. `check_settings` adds two rules: a negative `ack_duration` or `margin` is rejected, and so is any of c0, c1, c2[0..2], k that is not finite (NaN, ±inf) or is negative (`ARGUMENT_OUT_OF_RANGE`). An all-zero model passes: that is the protocol profile. |
| `src/exchange/ack_timing.h/.cpp` (new) | `decode_ready(header, model)` (float samples), `late_ack_bound(header, settings)` (int64 samples), `struct AckTiming` and `ack_timing(burst, settings)`, `ack_is_late(burst, ack_start, settings)`. The timing functions move here from `settings.h`. Their argument is now the `AckCandidate` (header + `burst_end`) instead of `burst_end` alone. |
| `src/exchange/ack_timing.test.cpp` (new) | suite `AckTiming`, 6 tests: earliest start (moved from `ExchangeSettings`), header-only bound, payload bound and its ordering by rate and length, streaming and all-zero model, overflow limit, late boundary. |
| `src/exchange/settings.test.cpp` | the timing tests moved out; new test: non-finite or negative model values are rejected (31 checks). |
| `src/forward.h` | `struct DecodeModel;` |
| `tests/exchange_vectors.*` | reads the new settings fields; new checks: timing per burst, the decode grid, the late grid (C.4). |
| `tools/gen_cpp_exchange_vectors.py` -> `tests/vectors/exchange.json` | `decode_model(hw)` writes `Settings.decode` from the profile; `PRODUCT_PROFILE = hwprofile.PRODUCT_PRESET` (`pi4_hat150`); new sections `decode_grid` and `late_grid`; 324 kB (183 kB before) |

### C.2 Interpretations and deviations (for your review)
1. **Argument order.** The task text writes `ack_is_late(settings, burst, ack_start)`. The code uses
   `ack_is_late(burst, ack_start, settings)`, the order of `decide_ack(candidate, table, settings)` and
   `ack_header(..., settings)` in the same module: inputs first, the settings snapshot last.
2. **Units and types.** The model coefficients are `float` in device samples (style 2.8: float first; f is at most about
   10^5 samples, so float precision is about 0.01 sample). `margin`, TA, ACK and the minimum ACK delay are int64 samples,
   as every time in `Settings`. The decode term `max(0, max(min_ack_delay, f(1+k)) - TA/2)` is rounded to the nearest
   sample once and added to the integers.
3. **Counts from the header.** Python passes the user bytes (`n_user`); C++ uses the header's `length`. The two agree
   because `length = frame_v1.payload_length(n_user)`, which is also true for a repeat of some codewords. Symbols are
   `TRAIN_LEN + pilot_block_length(n_data, PILOT_SPACING)` (`base/frame_geometry.h`), and n_data is the sum of
   `n_symbols` per codeword (`frame/payload.h`, used read-only).
4. **Air data never aborts.** A rate index of 3 is not a payload rate, and Python would raise there; C++ takes the
   largest c2 of the three, so the bound is never too short. A length of more than 16 codewords is counted as it is. The
   decode term is limited to 2^40 samples, so no finite model can overflow the sum: a test with c0 = k = 3e38 checks this,
   and the UBSan build passes it.
5. **"Late" means the ACK's END passes the bound** (the lead's decision, 2026-12-16): `ack_start + ack_duration > burst_end +
   bound`, the sender's own rule (`run_exchange` loses an ACK whose end is after its time-out). This reads decision 7c
   ("ACKs that start later than a stated bound") as a bound on the start of `bound - ACK`: `AckTiming::late_after =
   burst_end + late_ack_bound - ack_duration`, the latest start whose ACK still ends inside the time-out, and
   `ack_is_late` is `ack_start > late_after`. The first version of this task compared the start with the bound; it would
   not have counted an ACK starting in the last ACK duration (39 ms) before the time-out, which the sender misses.
6. **Which model.** `Settings.decode` is the receiver's **own** decode model, with k and m of the sender's rule as the
   profile states it. In the product, both sides run `pi4_hat150`, so the receiver's model is exactly what the sender
   assumes, and the counter measures the sender's real time-out. When the peer runs a different profile (an unknown-peer
   sender, `pi4_unknown_peer` = `pi4_batch_neon` coefficients with k 1.5), the sender's time-out differs from this bound.
   If the sender assumes a faster decoder than ours, it can time out before our counter calls the ACK late: that is the
   unknown-peer case, and the sender's k is what covers it. The counter cannot see the peer's assumption; it measures
   against our own model.

### C.3 Stated numbers (`pi4_hat150`, k 1.0, m 12.5 ms since task 0094 B; `gen_cpp_exchange_vectors.py --bounds`)
| burst | bound | 192 kS/s | 150 kS/s |
|---|---|---|---|
| header-only burst (a probe; its answer is the ACK burst): TA + ACK + m | 65.71 ms | 12617 | 9857 |
| 1000 user bytes, 64-QAM 3/4, 28.3 ksym/s | 105.54 ms | 20263 | 15831 |
| the longest slow burst: 7936 user bytes, QPSK 1/2, 7.08 ksym/s | 863.56 ms | 165804 | 129534 |

With the minimum ACK delay at its 0.5 s limit, the first two bounds become 558.61 ms (107253 samples) and the third is
unchanged. The answered-table expiry (4 x (longest burst + its bound)) is 42.29 s (8118840 samples at 192 kS/s). For
`pi4_batch_neon` the numbers are 65.71 / 103.02 / 753.48 ms. The 150 kS/s column converts the seconds; the vector file is
written at 192 kS/s (`DEVICE_RATE`), and the binding writes the model at the device rate it runs.

### C.4 Checks
- **Against `HwProfile.ack_timeout_for` on the 198 cells of the decode fit** (`analysis/results/pi_checks_0091/board_demod_v3b.log`, section `demod_neon_v3b1`, V3b on: the fit of `pi4_hat150`; the same 198 cells also for `h3_streaming`, to cover the streaming counts): 396 rows.
  - The C++ bound is **within one sample** of Python's value rounded to samples in every row, and equal to it in 348 of the 396 rows.
  - The largest |C++ - exact Python value| is **0.593 samples**. It comes from TA and ACK being whole samples in `Settings` (2727 for 2726.74, 7490 for 7490.04) plus the one rounding of the decode term.
  - `decode_ready` is within 1e-3 + 1e-6 x f samples of `decode_ready_s`.
- **The 165-cell grid of the update 81 report** (11 modes x 3 rates x 1 / 64 / 512 / 2048 / 7936 user bytes; it gives the report's 45 cells above 53.2 ms): **no cell is counted late** when the ACK starts at max(earliest start, burst end + the receiver's own decode-ready time), with lateness judged by the ACK's END. The smallest margin of the ACK's end before the bound is 34.43 ms (Python; TA/2 + m + the k share of f at the least), C++: 6610 samples at 192 kS/s (34.43 ms).
- **Timing:** 60 rows (5 profiles x 4 minimum ACK delays x the three example bursts). The earliest start is exact; `late_after` (bound - ACK duration) is within one sample.
- **Planted fault** (then restored): c2 of rate 0 for every burst. Both the `AckTiming` unit test and the vector test fail.
- **Settings check:** NaN, +inf, -inf, -1 and -1e-30 are rejected in each of c0, c1, c2[0..2] and k; a negative `ack_duration` or `margin` is rejected.
- **Regeneration:** the generator reads k and m from the profile (`decode_model`); a pytest patches the profile to m 12.5 ms and k 1.25 and finds them in the settings. A later margin change therefore needs only a regeneration.
- ASan + UBSan and release `modem_tests --skip slow`: see the task report.
- **armhf NEON under qemu (full suite, 2026-12-17):** the overflow test first failed there. `std::lround` returns `long`, which is 32 bits on armhf, so a decode term limited to 2^40 samples came back as 2^31. The rounding in `ack_timing.cpp` (and in its test) is now `std::llround`, which is 64 bits on every target. The NEON run then gave 360 passed, 0 failed.

### C.5 What it means for the layer design (`burst-transceiver-design.md` part 10)
- **Question 2 (directory layout).** The bound is the sender's time-out formula. Step 2's `ExchangeSender` needs the same
  function for its own time-out (`ack_timeout_for` today in Python), with the peer's model in place of ours.
  - New proposal: `exchange/ack_timing.h` holds this one formula as a pure function of a `DecodeModel` and a header. The
    receiver's late counter (step 1) and the sender's time-out (step 2) both call it.
  - This strengthens the lean towards two directories: `exchange/` for the pure logic shared by both steps,
    `transceiver/` for the threaded classes.
  - Note: part 10 numbers the questions so that question 2 is the directory layout. Publishing `Settings` is question 4.
    The change of `Settings` does not alter the proposal of question 4: the value grows by about 40 bytes, and the
    sequence-lock cell is unchanged.
- **Question 13 (step 1 before the layer).** `Settings` now carries the receiver's decode model. In the layer, it reaches
  `Settings` through `set_hardware_profile(...)` of part 5.2: Python converts the profile to samples, as
  `decode_model()` of the generator does today, and the binding checks the profile's ranges (`tnc/limits.py`
  `DECODE_C*_RANGE_S`, `ACK_READY_*`). `check_settings` keeps only what keeps the C++ arithmetic defined.
  - The home stays `exchange/`. Moving it later is still a rename.
  - The decode model is the same native key 10 the protocol already has for the peer's model; whether the receiver's own
    model is set through it is a binding question, not a C++ one.
- **No thread, queue or worker path is touched.** The functions own nothing and are not called by receiver code yet.
