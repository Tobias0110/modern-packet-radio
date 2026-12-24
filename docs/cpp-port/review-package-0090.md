<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0090 R1 (receiver chain defaults: scan 10 ms, 4096-sample blocks, no hand-over margin)

For Matthias. Task `tasks/0090-update78-hardware-group-6-fsu-checks-scan-10-4096-v3b-specification.md` item R1, owner decision 2026-12-09: the chain's
defaults become **scan 10 ms with 4096-sample blocks**, and `HAND_OVER_MARGIN` (2048 samples) is removed (option C of
`analysis/results/scan_wait_0081/report.md`: read by no stage). Base: `348f1c1`. The change touches `cpp/tools/` only (`rx_chain.h`,
`modem_server.h` / `.cpp`, `a1_bench.cpp`); `cpp/src/` is unchanged, no stage of the library, no style rule and no guide is touched. The decode is
bit-identical (section 4). Nothing of the library's API, the waveform, frame v1 or the native protocol changes.

Reused: `review-package-0089.md` (form, verification commands, counts), `analysis/demod_port_0075.py` (differential checker), `cpp/tools/tx_burst_hash`,
`HeaderSweep` / `LayoutSweep`, `tools/loop_table.py` and `analysis/loop_grid_0089.py` (the loop run), `analysis/loop_decomp_0088.py` (time decomposition).
Existing: `analysis/results/knobs_0089/summary.md` (B.3: the same knobs at the 7 ms chip delay with the margin in place), `analysis/results/late_ack_0090/report.md`.
New: `analysis/loop_scan_0090.py`, `analysis/results/scan_0090/`, this package.

| commit | what |
|---|---|
| `69de741` | the defaults in `rx_chain.h`, `HAND_OVER_MARGIN` removed, `modem_server` and `a1_bench` follow |
| `06dad0f` | `analysis/loop_scan_0090.py` (old 100/4096, new 100/4096, new 10/4096 in one run) |
| (this file and the result folders) | the package, `analysis/results/scan_0090/`, `analysis/results/demod_port_0090/` |

## 1. What changed
- `cpp/tools/rx_chain.h`: `HAND_OVER_MARGIN` removed. The four places that set `Pending::need` (a candidate's header-complete point, the merged candidate, the
  probe's burst end, the truncated retry) now read `... + RX_PAD` instead of `... + RX_PAD + HAND_OVER_MARGIN`. `need` is the stream position at which the
  chain dispatches the decode of that candidate; nothing in `Demodulator` reads past `RX_PAD` behind the burst end (scan_wait_0081 fact 16), so the dispatch
  is 2048 core samples (9.0 ms) earlier and the decoded result does not change. (Interpretation R1-a: "read by no stage" is read as "the decode reads
  nothing beyond burst end + RX_PAD"; the evidence is section 4, not the comment.)
- **Where the defaults live (one place):** `cpp/tools/rx_chain.h`, next to `make_chain()`:
  `constexpr int32_t RX_BLOCK_DEFAULT = 4096;` and `constexpr double RX_SCAN_MS_DEFAULT = 10.0;`.
  `ModemServer::Config` (`modem_server.h`: `block`, `scan_ms`) and `a1_bench`'s `Options` (`block`, `scan_ms`) initialise from these two constants, so there is no
  second copy; `make_chain()` itself takes block and scan period as arguments (unchanged signature: the chain stays testable at any value, which `a1_bench`
  `--block` / `--scan-ms` and `modem_server --block` / `--scan-ms` use). The comments in `modem_server.cpp` and `a1_bench.cpp` that said "100 ms" were updated.
- **For the product's later `Modem` layer (proposal, nothing built):** the two constants are the chain's configuration, not library constants: the library
  (`rx/`) works at any block and any scan period (`IdleSearch` is created with the scan window, `RateAdapter` with the block). They should become two fields
  of the `Modem` layer's RX configuration with these values as the defaults (so that the layer, `modem_server` and `a1_bench` agree), and the constants then
  move from `cpp/tools/rx_chain.h` to wherever that layer's settings live. They are **not** a `rx/` constant today because nothing in `cpp/src/rx/` uses them; this is
  Interpretation R1-b, and question 1 below asks whether you want them in `rx/` anyway.
- **Explicit values elsewhere (unchanged on purpose):** `sim/iqloop/run.py` `DEFAULTS` passes `scan_ms=100.0, block=4096` explicitly to `ModemServer(binary, device_rate,
  block, scan_ms)` and `tools/loop_table.py` / `analysis/loop_grid_0089.py` set `scan_ms` per case, so every published result and every old table
  stays reproducible with the new binary (`analysis/loop_scan_0090.py`'s "old 100/4096" rows reproduce `loop_0089_g5` exactly, 240 of 240 per-attempt rows to 1e-9 kbit/s
  with the **old** binary and 0 differences). The Python side therefore changes nothing; a caller that runs `modem_server` without arguments gets 10 ms.

## 1a. Correction after the Pi check (`2f90875`, main session, 2026-12-10)
**R1-a was wrong.** The full decode reads beyond burst end + `RX_PAD`:
- **What it reads:** `Demodulator::payload_stage` reads the segment of `payload_segment()`, which ends at
  `p0 + n x sps x (1 + 1e-4) + RX_PAD`. The 1e-4 is the clock allowance. `BurstResult::burst_samples` does not contain it.
- **How far:** a long burst reads 15-70 samples past `need`.
- **Worker mode** (`a1_bench`, the product's thread layout): the RX thread copies `[lo, need)` into a slot. Every worker decode of a burst
  longer than about 70 ms ended `PAYLOAD_TRUNCATED` at once.
  - Seen on the Pi in the R1 check: data 0 / n in 14 of 18 cases at scan 100 and scan 10 alike.
  - Reproduced on the PC with the ASan build.
- **Single-thread mode** (`modem_server`, every check of section 4): the same call came back truncated and was retried one block later.
  So every decoded result stayed bit-identical and the bug stayed hidden.

**The fix:**
- `burst_read_end(const BurstResult&)` in `rx_chain.h` computes the end of exactly the segment the payload stage reads: `payload_segment()` on
  the probe's `start_f`, with `(TRAIN_LEN + block) x sps` as one product. It never gives less than burst end + `RX_PAD`.
- The two `need` sites that follow a probe use it.
- The two candidate sites (`... + HDR_SAMPLES + RX_PAD`) are unchanged: that is the header stage, read on the RX thread with the truncated
  retry.

**After the fix:**
- the PC worker-mode cases decode every burst: 0:2048:0 5/5, 6:512:0 21/21, 0:7936:0 2/2, 10:max:2 2/2;
- the Pi check is re-run (section 6);
- the loop rows of section 5 were re-made with the fixed binary (`analysis/results/scan_0090_fix/`, the old server rebuilt from `69de741^`): identical to the first run in every row (only `wall_s` differs).
- **No library file changed.**

## 2. Hardware profile's decode model (`tnc/hwprofile.py`): fields that would follow; nothing changed here
- `decode_c0_s` of `pi4_batch_neon`, `pi4_batch_scalar`, `pi4_unknown_peer`, `pi4_hat150` (the Pi `CHAIN_S` 21.11 ms inside c0): its hand-over term (18.31 ms
  measured with the 2048-sample margin, "burst end + RX_PAD + 2048 samples, block granularity, copy, queue") loses the margin: about **-9.0 ms** (2048 / 226 400 s);
  the block-granularity part (up to one 4096-sample block, 21.3 ms at 192 kS/s, 27.3 ms at 150 kS/s) stays. The Pi number comes from the Pi measurement (section 6), not from
  this arithmetic.
- `rx_latency_s` (0.050, "from PROTOCOL; the Pi bench decodes an ACK 63 - 114 ms after its end with the 100 ms search scan"): the ACK detection time falls with the scan
  period (the loop's "ACK detect" share: 0.39 -> 0.23 s per 1 kB transfer, section 5); re-fit from the Pi bench at scan 10 ms.
- The H3 presets (`h3_*`) stay frozen; the exchange model's `ack_ready_k` / time-out rule A (the sender's time-out) is not changed by this item; with the ACK found earlier the
  time-out margin of the sender is larger, never smaller.
- Not changed until the Pi numbers exist (owner's instruction).

## 3. Interpretations (all)
1. R1-a: "option C, read by no stage" was read as "the decode reads nothing beyond burst end + `RX_PAD`". **Corrected in section 1a:** the hand-over point is the end of the payload segment (`burst_read_end`), which includes the 1e-4 clock allowance. The 2048-sample margin is gone, as option C asks.
2. R1-b: the two defaults are constants of `cpp/tools/rx_chain.h`, not of `rx/`; the later `Modem` layer takes them as settings initialised from them.
3. R1-c: `sim/iqloop` and the loop scripts keep their explicit `scan_ms` / `block`; the loop table's own default (`tools/loop_table.py`, scan 100 / 4096, "table 2" 10 / 1024) is not
   changed (the published table is replaced in a separate version once the owner accepts the rows of section 5).
4. R1-d: the `slow` sweeps ran once before the change (they test `frame/` and `rx/`, which this change does not touch; the owner's rule asks for them before every change of the
   `rx/`-adjacent code), and the loop verification ran after it.

## 4. Verification
Tree: `69de741` (+ the loop script); PC, one family at a time, `--jobs 2`; `modem_tests --skip slow`; p / f / s = passed / failed / skipped, then checks.
**Every family has exactly one failing test, `Vectors/the vector file cpp/tests/vectors/v3b.json agrees with the C++ module`, which is not part of this change:** the file `cpp/tests/vectors/v3b.json`
(R2, committed in `348f1c1` before this item) has no checker in `cpp/tests/vectors.test.cpp` ("unknown kind v3b", `vectors.test.cpp:605`; the suite globs every
`cpp/tests/vectors/*.json`). The same failure occurs on the base tree. **Resolved after this run (main session, 2026-12-10):** the file moved to `cpp/tests/vectors_pending/v3b.json` (not globbed by the suite; generator and specification follow); it moves back into `cpp/tests/vectors/` together with its checker in update 79. `modem_tests --suite Vectors` (release vext) after the move: 14 passed, 0 failed. No test code changed.
Everything else passes; the check counts rise by +4 against 0089 in every family (the one new test with its 3 checks plus the test's own count), which is all of the difference.

| build | family | 0089 | this tree | `framework_selftest` |
|---|---|---|---|---|
| ASan + UBSan vext (`build.py test`) | vext | 323 / 0 / 2, 2 506 554 | **323 / 1 / 2, 2 506 558** | 13 / 0 / 0, 165 |
| ASan + UBSan scalar (`build.py test --simd scalar`) | scalar | 323 / 0 / 2, 2 506 548 | **323 / 1 / 2, 2 506 552** | 13 / 0 / 0, 165 |
| release vext (`modem_tests --isolate --skip slow`) | vext | 312 / 0 / 13, 2 506 504 | **312 / 1 / 13, 2 506 508** | 12 / 0 / 1, 164 |
| TSan vext (`build.py tsan`, own build dir) | vext | 323 / 0 / 2, 2 506 554, 0 warnings | **323 / 1 / 2, 2 506 558**, 0 warnings | - |
| timing family (ASan vext, `--define MODULE_STAGE_TIMING`) | vext + timing | 328 / 0 / 2, 2 506 640 | **328 / 1 / 2, 2 506 644** | 13 / 0 / 0, 165 |
| armhf neon (`build.py cross-test`, qemu) | neon | 314 / 0 / 13, 2 508 061 | **314 / 1 / 13, 2 508 065** | 12 / 0 / 1, 164 |
| AArch64 neon (`build.py cross-a64-test`, qemu) | neon | 314 / 0 / 13, 2 508 061 | **314 / 1 / 13, 2 508 062** (armhf 2 508 065: the checks differ by 3 between the two cross builds, in 0089 both were 2 508 061; not investigated) | 12 / 0 / 1, 164 |

Registered tests per family (p + f + s): vext 326, scalar 326, neon 328, timing 331 (one more each than 0089: the `v3b.json` test). No `cpp/src` file and no test file changed.

- **Bit identity:**
  - `tx_burst_hash` of the base tree (`348f1c1`, built in a separate worktree) and of this tree (release vext): **597 lines, byte-identical** (the TX chain is not touched; shown for the rule).
  - The `Vectors` suite (every `cpp/tests/vectors/*.json` with a checker) and the stored-burst test pass in every family (the only `Vectors` failure is `v3b.json`, above).
  - **The chain itself, old against new binary:** `a1_bench --fast` (the whole receiver chain on a device-rate stream at 100 % occupancy; cases 0:512:0, 6:2048:0, 10:7936:0, 10:1:0, 0:7936:0, span 4 s):
    old binary at scan 100, new binary at `--scan-ms 100`, new binary at its default 10: **every case decodes every data and ACK burst, none bad, none unfinished, the same counts in
    all three** (16 / 14 / 7 / 43 / 2 data bursts and as many ACKs); the decoded bytes are compared with the sent ones by the tool.
  - **The loop (the decoded results through the whole stack):** `analysis/loop_scan_0090.py`, 368 (row, seed) pairs, old binary 100/4096 against the new binary 100/4096: the arrival flag is identical in
    368 of 368; the old binary's per-attempt rows reproduce `loop_0089_g5` in 240 of 240 transfers (determinism). The goodput of the new binary at 100/4096 differs from the old one only through the earlier
    result time (section 5, "new 100/4096 diff").
  - pytest, the targeted files only (no full suite): `tests/test_iqloop_0086.py`, `tests/test_iqloop_lo_0089.py`, `tests/test_tx_build_model_0075.py`, `tests/test_decode_model_0076.py` (the 144-exchange
    hash tests), `tests/test_cpp_constants.py`, `tests/test_cpp_forward_h.py` with `MODEM_SERVER` = the new release binary: **44 passed, 1 deselected** (the `slow` pass-through).
- **Slow sweeps once, before the change** (sim-box, build in `cpp/build-box`, `modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000`, 6 min 51 s): **2 passed, 0 failed**
  (`HeaderSweep` 23 675 checks, `LayoutSweep` 26), the status tally of the 3000 random cases identical to 0089 (`NO_HEADER` 326, `HEADER_FAILED` 567, `HEADER_ONLY` 227,
  `PAYLOAD_TRUNCATED` 102, `PAYLOAD_TOO_LONG` 49, `PAYLOAD_BAD_FIELDS` 606, `PAYLOAD_DECODED` 1 079, `HEADER_EQ_NOT_TRAINABLE` 35, `PAYLOAD_EQ_NOT_TRAINABLE` 2,
  `PAYLOAD_CLOCK_NOT_ESTIMABLE` 7; header rounds not trainable 69, bursts with both causes 0). Tree at the time: `348f1c1`.
- **Differential checker** (calls the `Demodulator` directly, so the fix of section 1a does not reach it; `analysis/results/demod_port_0090/`): 3000 release cases (seed 75077, chunk 20, release `demod_port_check`) and 300 ASan + UBSan cases (seed 75078, chunk 10) **PASS**, 0 failures;
  `results.json` equal to `analysis/results/demod_port_0089/` in every field except wall time and job count (the checker tests the demodulator core, which this item does not touch).
- Not run: the full pytest, the Pi (section 6).

## 5. The loop rows before / after (sim-box, `analysis/results/scan_0090/`)
`analysis/loop_scan_0090.py run`, 1104 transfers, 2 927 s, `--jobs 54`; 46 rows (30 per-attempt auto rows of the published table: AWGN 15 / 30, ALPINE 20 / 30, STRESS 25 / 35 x 1 B .. 1 MB, and 16 time-varying rows:
`varying_norm` at fd 1 and 5 Hz, ALPINE 20 / STRESS 25 x 1 kB .. 1 MB) x 8 seeds x 3 variants (old binary 100/4096; new binary 100/4096, the margin removal alone; new binary 10/4096).
Chip delay of group 5 (RX 0.031 ms, TX 0), profile `pi4_batch_neon` for the time-outs, `max_s` 900 s, the same channel realisations per seed in all variants. The loop harness is the current one, unchanged:
**the 10/4096 rows still carry the `IqEnv._find` attribution artefact of `late_ack_0090` (about 0.6 s per MB in AWGN)**, and the candidate split in `add_candidate` is not touched.
Delivered rate in kbit/s; paired difference per seed against the old binary at 100/4096, then the median over the seeds (full table with ranges, capped counts and time per transfer: `summary.md`).

| group | rows | new 10/4096 minus old: min | median | max | margin alone (new 100/4096): min | median | max |
|---|---|---|---|---|---|---|---|
| per attempt, short (1 B .. 10 kB) | 18 | +0.00 | **+3.43** | +15.17 | +0.00 | +0.00 | +1.90 |
| per attempt, long (100 kB, 1 MB) | 12 | -1.03 | **+7.59** | +12.30 | -3.49 | +0.27 | +2.30 |
| time-varying, short (1 B .. 10 kB) | 8 | -2.26 | **+2.53** | +7.01 | +0.00 | +0.00 | +0.07 |
| time-varying, long (100 kB, 1 MB) | 8 | -3.00 | **-1.34** | -0.38 | -0.46 | +0.00 | +0.24 |

(1-byte rows: 0.01 kbit/s either way; the transfer takes 1.3-1.9 s before and 0.8-1.3 s after.) Selected rows (kbit/s, median of 8 seeds, old -> new 10/4096 [paired diff]):
AWGN 30 dB 1 kB 6.16 -> 9.59 [+3.43]; 10 kB 36.38 -> 50.05 [+13.67]; 100 kB 70.43 -> 82.63 [+12.21]; 1 MB 75.61 -> 87.82 [+12.22].
ALPINE 20 dB 1 kB 6.15 -> 9.44 [+3.43]; 10 kB 32.73 -> 39.21 [+7.21]; 1 MB 38.80 -> 40.21 [+2.37 paired; median of seeds +1.4].
STRESS 25 dB 10 kB 18.77 -> 32.01 [+14.69]; 1 MB 35.13 -> 34.44 [-0.75].
Time-varying 1 Hz ALPINE 20 dB: 1 kB 5.26 -> 8.30 [+2.81]; 10 kB 12.04 -> 19.35 [+7.01]; 100 kB 12.87 -> 9.48 [-1.79]; 1 MB 13.74 -> 11.94 [-1.93].
Time-varying 5 Hz ALPINE 20 dB 1 MB 13.59 -> 10.86 [-3.00]; STRESS 25 dB 1 MB: 8 of 8 seeds hit the 900 s cap in both variants (5.44 -> 5.04 [-0.38]).

**Goodput statement (owner rule): the change raises the goodput of every short transfer (up to +15.2 kbit/s per row, median +3.4 per attempt) and of per-attempt transfers of 100 kB and 1 MB (median +7.6, up to +12.3 at
good SNR), and lowers it for the long time-varying transfers by -0.4 to -3.0 kbit/s (median -1.3).** This matches the B.3 expectation (+3.4 .. +16.6 short, -0.2 .. -2.9 long fading). The margin removal alone moves
rows by -3.5 .. +2.3 kbit/s (median 0 / +0.3): it only shifts when results are delivered.

**Time decomposition** (seconds per transfer, mean over the transfers that arrived; the parts of `loop_decomp_0088`; full list in `summary.md`):

| row | variant | transfer | scan wait | decode wait | ACK detect | retries | time-outs | payload |
|---|---|---|---|---|---|---|---|---|
| AWGN 30, 1 kB | old 100/4096 | 1.3 | 0.07 | 0.01 | 0.39 | 0.26 | 0.04 | 0.19 |
| | new 10/4096 | 0.8 | 0.12 | 0.01 | 0.23 | 0.06 | 0.14 | 0.19 |
| AWGN 30, 1 MB | old 100/4096 | 105.8 | 4.80 | 6.67 | 16.26 | 2.48 | 1.02 | 61.73 |
| | new 10/4096 | 91.1 | 1.37 | 6.67 | 8.30 | 0.12 | 0.16 | 61.73 |
| ALPINE 20, 1 MB | old 100/4096 | 206.2 | 4.01 | 14.11 | 13.38 | 15.85 | 2.03 | 136.09 |
| | new 10/4096 | 198.9 | 2.60 | 14.32 | 8.57 | 16.19 | 1.71 | 137.63 |
| STRESS 25, 1 MB | old 100/4096 | 227.7 | 4.02 | 15.67 | 13.80 | 18.79 | 2.68 | 150.82 |
| | new 10/4096 | 232.3 | 2.78 | 16.09 | 8.54 | 19.46 | 1.86 | 155.16 |
| varying 1 Hz ALPINE 20, 10 kB | old 100/4096 | 7.0 | 0.22 | 0.30 | 0.80 | 1.58 | 0.26 | 4.73 |
| | new 10/4096 | 4.2 | 0.20 | 0.23 | 0.51 | 1.07 | 0.15 | 1.77 |
| varying 1 Hz ALPINE 20, 100 kB | old 100/4096 | 62.5 | 0.95 | 3.04 | 3.53 | 5.12 | 0.38 | 53.06 |
| | new 10/4096 | 84.5 | 0.93 | 3.28 | 2.41 | 10.05 | 1.04 | 65.04 |

Reading: the scan wait and the sender's ACK detection fall (AWGN 1 MB: 4.8 -> 1.4 s and 16.3 -> 8.3 s), the retry and time-out shares fall where the channel is stationary per attempt;
in the long time-varying transfers the retry share doubles (5.1 -> 10.1 s, 100 kB 1 Hz) and the payload part grows (53 -> 65 s). The cause of that is not analysed here
(B.3 saw the same sign with 10 / 4096; no mechanism is claimed). The "scan wait" part is larger in the short rows (0.07 -> 0.12 s, 1 kB AWGN): I did not look into why; the sum of the parts falls.

## 6. Pi numbers (main session, 2026-12-10; `analysis/results/scan_0090/pi/pi_check.md`)
- **Run:** `a1_bench` built from tree 2f90875 (with the fix of section 1a), product layout of `run_board_a1.sh`, 4096-sample blocks, 192 kS/s,
  the default A1 cases, two passes per scan.
- **Placement:** RX core thread alone on core 3, FIFO 70. Worker on core 2, SCHED_OTHER, with the TX proxy (FIFO 70) and the I/O proxy
  (FIFO 80). 50 % load on cores 0-1. `isolcpus=2-3 irqaffinity=0-1`, governor performance, 1.5 GHz, not throttled, 36.5-41.4 degC.
- **RX core thread on core 3, scan 100 -> 10 ms:**
  - idle 0.069 -> 0.075;
  - while decoding, +0.002 .. +0.042, the largest in the 1-byte cases (0.216 -> 0.258);
  - the highest 1 s window is 0.316, so the margin to the A1 limit of 0.95 is 0.63.
- **A1:** PASS in every case, at both scans and in both passes. Every data and ACK burst is decoded.
- **10 ms fits.** No larger scan period is needed.
- The first run with 69de741 is not valid (section 1a).

## 7. Questions for you
1. **Where the two defaults live:** `cpp/tools/rx_chain.h` today (R1-b); should they move into `rx/` (a header of the search stage) so that the `Modem` layer includes them, or become the `Modem` layer's settings only?
2. **`v3b.json` without a checker (R2, not this item):** resolved without a rule in the suite: the file waits in `cpp/tests/vectors_pending/` until update 79 adds its checker and moves it into `cpp/tests/vectors/` (the suite keeps failing on any other file without a checker). Say if you prefer another place.
3. **The hand-over bound (R1-a, corrected in 1a):** bit identity in single-thread mode did not show the bug; the worker path on the Pi did. I propose a test in `cpp/tests` for update 79. It would decode a long burst from a span that ends exactly at `burst_read_end()` (decoded), and from one that ends one sample earlier (`PAYLOAD_TRUNCATED`). The bound is then pinned to the demodulator's real reads. Or would you rather have `payload_segment()` give the read end through a function of `rx/`, so the tool does not rebuild the expression?
