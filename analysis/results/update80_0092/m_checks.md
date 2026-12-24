<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Update 80, task 0092 section M: worker-mode check (V3b) and the 3-check difference armhf / AArch64

Tree: HEAD of the worktree branch (`bc3dfe8`, update 79). Raw logs: `/home/tobias/.cache/m0092/` (not in git). PC, `--jobs 2`; nothing run on the board, the sim-box or the bench.

## 1. Decode worker with V3b, ASan + UBSan (Matthias point 4)

Build (native ASan + UBSan, vext family; `a1_bench` is one of the 25 programs of `build`):

    python3 cpp/build.py build --jobs 2 --build-dir /home/tobias/.cache/m0092/asan      # 60 module sources, 25 programs, 170 s
    B=/home/tobias/.cache/m0092/asan/native-asan-vext/bin/a1_bench

Run, once per value of `MODEM_V3B` (`1` = the default V3b equaliser, `0` = off; `v3b_env.h` is applied in `rx_chain.h` to `ch.demod`, the worker's decoder, and to `ch.probe`):

    for v in 1 0; do
      MODEM_V3B=$v ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1 \
      $B --span 2 --worker-core 2 --worker-policy other --rx-core 3 --tx-core 1 --tx-fifo 0 --io-fifo 0 --load-duty 0 \
         --cases 0:2048:0,6:2048:0,10:2048:0,10:512:0,0:7936:0,10:max:1
    done

Option set. `--fast` is refused together with the worker ("--fast models one thread: use --worker-core -1"), so the runs are real time (the ASan build keeps up: lag max 0.05 s in the first case). No real-time priority is available on the PC (SCHED_FIFO refused, a warning only; `--worker-policy other`); pinning works without root: RX thread core 3, worker core 2, TX neighbour (ACK build) core 1. The payload bursts of these cases are longer than 4096 samples, so the RX thread copies `[lo, need)` into a slot and the worker decodes (header line "decode WORKER thread (header probe on the RX thread, burst copied into a slot and queued)", `"mode": "worker"`, `granted 1`, `pushed` = number of data bursts). Cases: ladder modes 0 / 6 / 10 with 2048 B, 512 B, 7936 B and the largest burst at rate index 1.

Result: identical counts for both settings; exit code 0 for both; 0 lines of AddressSanitizer, UBSan (`runtime error`) or LeakSanitizer in either log.

| case | data decoded / sent | ACK decoded / sent | bad | dropped | pushed to the worker |
|---|---|---|---|---|---|
| 0:2048:0 | 3 / 3 | 3 / 3 | 0 | 0 | 3 |
| 6:2048:0 | 7 / 7 | 7 / 7 | 0 | 0 | 7 |
| 10:2048:0 | 10 / 10 | 10 / 10 | 0 | 0 | 10 |
| 10:512:0 | 17 / 17 | 17 / 17 | 0 | 0 | 17 |
| 0:7936:0 | 2 / 2 | 2 / 2 | 0 | 0 | 2 |
| 10:max:1 | 2 / 2 | 2 / 2 | 0 | 0 | 2 |

41 data and 41 ACK bursts per setting. The V3b switch is effective: the mean worker decode time differs between the runs (V3b on / off, ms: 135.7 / 125.9, 59.1 / 73.7, 45.8 / 51.6, 23.9 / 22.1, 500.2 / 432.3, 153.9 / 138.9; ASan timings, only to show that both paths ran). Not tested here: TSan, real-time scheduling on the board.

Raw logs: `a1_v3b1_tx.log`, `a1_v3b0_tx.log` (and a first pair without the TX neighbour, `a1_v3b1.log`, `a1_v3b0.log`: same counts, 6 RESULT lines each, rc 0).

## 2. The 3-check difference armhf neon / AArch64 neon

Where it appeared: review package 0090 (section 4 table): armhf `314 / 1 / 13, 2 508 065`, AArch64 `314 / 1 / 13, 2 508 062`; in 0089 both were 2 508 061.

### 2.1 Both cross families on the current tree (update 79)

    python3 cpp/build.py cross-test     --jobs 2 --build-dir cpp/build-m92-armhf    # 11 min 33 s under qemu-arm
    python3 cpp/build.py cross-a64-test --jobs 2 --build-dir cpp/build-m92-a64      # under qemu-aarch64

| family | modem_tests (passed / failed / skipped, checks) | framework_selftest |
|---|---|---|
| armhf neon | 323 / 0 / 13, 2 508 803 | 12 / 0 / 1, 164 |
| AArch64 neon | 323 / 0 / 13, 2 508 803 | 12 / 0 / 1, 164 |

**No difference on this tree.** All 349 per-test lines (`PASS` / `SKIP`, name and check count) of the two logs are identical (`diff` of the extracted lists is empty). Checks per suite (same in both families; the sum over the 335 passed tests, including the 12 of `framework_selftest`, is 2 508 967 = 2 508 803 + 164), as suite (tests / checks):

BaseEdges 1/3, BitPacking 4/631, Blanker 9/83596, Buffer 5/17, Burst 6/682247, BurstQueue 6/299104, BurstStages 5/23711, Check 2/3, Checks 5/10, ClockGrid 6/8364, CodewordEncoder 3/1674, ConvEncoder 4/627, Crc 7/355, Decimator 3/1564, Demap 4/94574, Demodulator 11/1448, DspEdges 3/42, Equalizer 10/154, Error 6/16, ErrorCode 1/39, ErrorOr 8/28, FecEdges 3/22, FecStages 3/126, Fft 7/18015, FftBank 4/16421, FrameEdges 1/13, FrameGeometry 3/74, FuncPointer 1/4, FusedFilter 6/3675, Header 5/61, HeaderBlock 3/517, HeaderSweep 1/5935, Hooks 2/4, IdleGate 3/36, IdleKernel 4/2594, IdleSearch 4/89, Interleaver 6/749924, JsonReader 17/187, LayoutSweep 3/117, Mapper 4/2396, MatchedFilter 3/1845, Matrix 5/58, ModemServer 2/28, Payload 5/19830, PayloadDecode 8/20923, Pilots 4/19247, Pointers 9/52, Pulse 5/4342, Puncture 5/1443, Quantise 6/256, RateAdapter 7/24562, RunningMedian 2/2781, RxEdges 11/114946, Scrambler 3/24443, Search 4/38, Sequences 2/306, SmallLinalg 2/79, Span 3/14, StageTiming 1/1, String 4/24, Tags 2/2, Tracking 11/576, TxEdges 3/18, TxFrame 5/461, TxStages 5/609, V3b 5/275, VectorReader 2/11, Vectors 15/272663, Viterbi 7/717 (a few of these, e.g. Tags, Check, JsonReader, belong to `framework_selftest`).

The two families do differ in the last digits of the printed errors, as expected from armhf VFPv4 against AArch64 `-ffp-contract=fast` (for example the FFT error for n = 16 is 2.13e-07 on armhf); the tolerance checks that count (bounds of the vector tests, e.g. `v3b.json`, 334 checks) pass in both with the same number of checks.

### 2.2 The 0090 tree (`69de741`)

The three checks are exactly the checks of the one failing test of that tree: `Vectors/the vector file cpp/tests/vectors/v3b.json agrees with the C++ module` (`v3b.json` had no checker then). The code path in `cpp/tests/vectors.test.cpp` at that tree:

    } else {
        fprintf(stderr, "%s: unknown kind \"%s\" (add its checker to cpp/tests/vectors.test.cpp)\n", path.c_str(), k.chars());
        fail("no checker for the kind of this vector file");
    }

(before it: the parse check and the "has a kind" check; with `fail` the test shows 3 checks.) Armhf's +4 against 0089 is that test (3 checks + the new test); AArch64's +1 means that in that run the failing test did not count its 3 checks.

I extracted `cpp/` of `69de741` into `/home/tobias/.cache/m0092/tree69`, built it with `build.py cross` and `cross-a64` (own build dirs) and ran `modem_tests --suite Vectors` under qemu (`docker run --rm -v $PWD:/work -w /work nanopi-spike-cross qemu-arm cpp/b-armhf/armhf-neon/bin/modem_tests --suite Vectors`, likewise `raspi-spike-cross` and `qemu-aarch64`). Both give `7 passed, 8 failed, 313 skipped, 22009 checks`, and the `v3b.json` test has 3 checks in both. (The 8 failures are an artefact of the extract, which holds only `cpp/`: the `sim/vectors/...` inputs are missing; the v3b line is the point.) A full run of that tree aborts for the same reason (`sim/vectors/stages/tx_stages.json`), so it was not completed.

So the 0090 difference does **not** reproduce, neither in the Vectors suite of that tree nor in the whole suites of the current tree. The most probable reading is a property of that one run, not of the code (for instance an AArch64 build directory not rebuilt for the same tree state); this cannot be proven, the logs of that day are not kept (no file with "2 508 062" exists).

### Conclusion

**No real numerical difference between armhf and AArch64 neon.** With no failing test the check counts are equal in both families (2 508 803 each, identical per test); a loop whose length depends on a floating-point result would show up as a per-test difference, and there is none among the 335 tests. The 0090 difference involved only the failing `v3b.json` test and does not reproduce.
