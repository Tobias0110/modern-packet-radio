<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0095 (planning update 83): foundations for the `BurstTransceiver` layer; the hardware profile on the Pi

## Summary for the owner
- **A, why the Pi still read `pi4_batch_neon`: found, fixed, applied by you, verified.** Details: `profile_on_the_pi.md`.
  - **Cause 1: the Pi's copy of `image/raspi` was stale.** The first step of the apply route is a PC step (`raspi-sync-up image/raspi`) that I skipped when I handed you the 0094 action. You copied the stale copy (its `files/etc/default/modem` dated 2026-11-27) to `/root/image-raspi`; `apply.sh` found it equal to the installed file and changed nothing; the old `verify.sh` accepted `pi4_batch_neon`. My mistake, not yours.
  - **Cause 2: nothing on the image read `/etc/default/modem`.** The file said a service unit sources it, but no such unit exists; `tnc.server` read only the environment variable, so a server started on the Pi would have used `protocol` even with the right file.
  - **Fixes:**
    - `tnc.server` now reads the file itself (`--hw-profile` > environment `MODEM_HW_PROFILE` > `/etc/default/modem` > `protocol`).
    - `verify.sh` prints the profile a running or newly started server uses, with its source, and fails when it is not `pi4_hat150`.
    - `apply.sh`, `verify.sh` and the new PC helper `tools/raspi-board/raspi-image-id` print a **tree id**, so a stale copy shows at once.
    - The procedure (`image/raspi/README.md`, `docs/raspi-board-procedure.md`): Claude Code syncs the tree and gives you the tree id before every apply step.
    - `tests/test_hw_profiles_0094.py` scans the code and scripts for every default that names a profile. Each must be the product profile or on an exception list with its reason (the `protocol` PC default of `tnc-design.md` section 17, historic analysis scripts). A planted new default fails the test.
  - **You applied it (tree id `6ed2436408ca7a04` matched).** `verify.sh` now says: `/etc/default/modem` `pi4_hat150`, "a tnc.server started now uses pi4_hat150 (from: /etc/default/modem)", board matches the tree. **Nothing more to do.**
- **B, Python refuses invalid payload modes like C++: done** (`invalid_modes.md`).
  - `analysis/rx_v1.ack_refusal` refuses a burst with mode id 11-14 or a payload length of 0-4 (not mode 15), with the counted cause `payload_invalid`. That is the C++ `NO_PAYLOAD_INVALID`, in the same rule order. Mode 15 stays header-only.
  - `tnc/radio_ack.py`, `radiolink.py` and `sim/iqloop` needed no change: they never answer air data, or they already run the C++ rule.
  - 7 cases were added to the shared exchange vectors; both sides check them. The 127 earlier cases are unchanged.
  - **No published row sends such a burst:** 36 loop tables, 18356 rows, mode ids 0-10 only; the smallest data burst has payload length 9.
- **C, guides 3.8 / 3.6 and Matthias's reply taken up: done** (`docs_in_line.md`, review package 0095 section C).
  - `threading-model.md` section 5 now has:
    - the event-ring drop policy (none of it reaches Python);
    - the decode queue's mutex as the one lock;
    - the answered table and the ACK decision owned by the TX thread;
    - your decision that the TX thread switches the front end, with the SPI time measured in update 85.
  - The design got a closing section "Answers of 2026-12-17": 13 answers, the three changes, and your decision on question 6.
  - `modem-server-protocol.md` had the old block and scan defaults (4096 / 100 ms); it is corrected to the code's 1024 / 10 ms.
  - **Open for Matthias:** his reply does not say what happens when a *critical* event ring is full (C.1).
- **D, `SeqlockCell` and the closed integer types: done** (`cpp/src/base/seqlock_cell.h`, `closed_types.h`, aliases in `forward.h`).
  - **Stress test (TSan build, three runs):** 20 000 values of 33 fields, 0 torn reads and no ThreadSanitizer report. With the second sequence check removed as a planted fault, it failed in 3 of 3 runs.
  - **Compile-time checks:** mixing clocks or ids does not compile (`static_assert` with requires-expressions).
  - **Clock conversion:** only through the rate adapter's function; round trip tested at 150 and 192 kS/s, with the rates as settings.
- **E, `Callsign`, `AddressHash`, `SsidCode`, `DeviceSample` in `frame/` and `exchange/`: done.**
  - **Byte-identical:** wire format, the 597 TX burst hashes (sha256 `68a32072...b2314f`), the ACK bursts (`1a812e13...19a6a9`), Python's hash digest (`381080fc...1871`, as in update 81), the frame vectors and the exchange vectors.
  - **Plain integers kept at boundaries:** each is listed in review package section E with its reason.
- **F, the integer rule and `BurstQueue`: done.**
  - `BurstQueue` is now in `cpp/src/transceiver/`, the only thing there; its tests are unchanged.
  - **Inventory of machine-width types in `cpp/src` after this task:** 13 numbers, 3 functions, 144 suffixed literals.
    - Library code proper: 9 numbers, 0 functions. 8 of the 9 are one `static_assert` probe, and 1 is the PFFFT C call.
    - The tools and test readers hold the rest (largest: `a1_bench.cpp` 36 / 15).
    - Estimate: about one hour for the library remainder, about half a day for tools and tests. The table is in review package F.
- **G, `release_error()` and `TRY`: done, nothing slipped.**
  - `TRY_ASSIGN` and `DEMOD_TRY` are removed. 275 pass-through points were reviewed: the 196 `return Error{x.error()};`, 63 macro uses and 16 `return x;`.
  - **Results:**
    - **60 got context** (`reword`): where an error leaves a component, a stage of the demodulator or the TX chain, a callee called twice, or a loop index.
    - **209 `TRY`.**
    - **6 `release_error()`:** after a timing `STAGE_END`.
    - 17 more `release_error()` in the test readers.
  - **Example:**
    - Before: `SIZE_OUT_OF_RANGE: PowerEdges: max_z must be positive`.
    - After: `IdleSearch: burst search / due to: BurstSearch: power edges / due to: PowerEdges: max_z must be positive`.
  - One effect outside the success path: `Blanker::create` stops at the first failed allocation instead of allocating the rest first.
  - **No site where `TRY` hides a context you would want kept: no question.**
- **No behaviour change, proven:**
  - The 597 TX hashes and the ACK hashes are identical.
  - Exchange, frame and decode vectors pass.
  - **The published loop rows are identical seed by seed: 480 transfers, every result field equal** to the 0094 margin-12.5 table (`loop_rows/compare.md`).
  - The slow sweeps before and after are identical (2 passed, 23701 checks; only the skipped count differs, by +13 new non-slow tests).
  - Worker-mode `a1_bench` under ASan + UBSan: 18 / 18 cases, every data and ACK burst decodes, 0 sanitizer lines.
  - The cross tests under qemu pass: armhf NEON 372 / 0, AArch64 NEON 372 / 0.
  - **Pi: A1 highest second 0.2545** (the task's reference 0.2545; 0093 0.2540).
  - **Goodput: 0 kbit/s change.**
- **Questions for you: none.**

Redundancy check: no protocol change (no field, key, message or byte on the air or the host link changes; B makes the Python reference refuse what C++ already refused).
Reused: the `image/raspi` apply route and `verify.sh`, `tnc/server.py`'s profile resolution, `tools/gen_cpp_exchange_vectors.py` and the shared exchange vectors, `analysis/rx_v1.ack_refusal` (0094), `tx_burst_hash` and `analysis/nossid_hash_0093.py`, the 0093 recipes for the slow sweeps, the loop rows, `a1_bench` under ASan and the Pi check (`analysis/results/update81_0093/verify.md`), the 0094 margin-12.5 loop table as the reference.

## Verification
| check | result | file |
|---|---|---|
| slow sweeps before / after (sim-box, `LayoutSweep`, `HeaderSweep`, release) | 2 passed, 23701 checks both; every status count identical | `slow_before_box.log`, `slow_after_box.log`, `slow_run.sh` |
| published loop rows (sim-box, `pi4_hat150`, V3b, DC, 10/1024, 8 seeds, 60 rows) | 480 transfers identical in every result field to the 0094 margin-12.5 table | `loop_rows/compare.md`, `../../loop_rows_0095{.py,_run.sh}` |
| `a1_bench` worker mode, ASan + UBSan, PC | 18 / 18 PASS, data and ACK all decoded, bad 0, 0 sanitizer lines; Placement: PC, SCHED_OTHER (FIFO refused), not product configuration, functional check only | `a1_asan_worker.log` |
| armhf NEON under qemu (`cross-test --simd neon`) | `modem_tests` 372 passed, 0 failed, 15 skipped; self-test 12 / 0 | (PC log) |
| AArch64 NEON under qemu (`cross-a64-test`) | 372 passed, 0 failed, 15 skipped; self-test 12 / 0 | (PC log) |
| native ASan + UBSan / release (`modem_tests --skip slow`, after G) | 384 / 0 / 2 skipped; release 370 / 0 / 15 | review package G |
| TSan (`SeqlockCell` suite, three runs) | 3 passed, no report; planted torn read caught 3 / 3 | review package D |
| hashes | TX 597 `68a32072...b2314f`, ACK `1a812e13...19a6a9`, Python no-SSID `381080fc...1871`: unchanged | review package E, G |
| Pi (`a1_bench`, 18 cases, two passes) | highest RT second **0.2545** (limit 0.95), decode fraction mean 0.117 / max 0.146, data 1098 / 1098, ACK 988 / 988, bad 0; core loads max core 3 0.230, core 2 0.137 | `pi95v.log` |
| full pytest | in the sync report (stamp) | |

**Placement (Pi):** `a1_bench` on core 3 SCHED_FIFO 70 (read back: cpu_pin 3, SCHED_FIFO 70), decode worker core 2 SCHED_OTHER, TX build proxy core 2 FIFO 70, I/O proxy core 2 FIFO 80, housekeeping load cores 0 / 1 duty 0.5, monitor core 1; `--block 1024`; kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`; Raspberry Pi 4 Model B Rev 1.1, load 0.01 before, governor performance, 1500 MHz at start and after both passes, 36.0 -> 40.9 -> 41.4 degC, `vcgencmd get_throttled` 0x0 at start and after both passes; exit 0.

## Notes found on the way
- **The sim-box sync does not delete.** `sim-start` copies with rsync without `--delete`, so the moved `rx/burst_queue.*` stayed on the box and the first "after" sweep stopped on duplicate test names. I removed the four stale files under `/work` (the old `burst_queue` triple and `cpp/tests/vectors_pending/v3b.json`, moved in 0090) and ran it again. Before a box run after a file move or deletion, compare `git ls-files` with the box (done here for `cpp/src` and `cpp/tests`).
- **`raspi-sync-up` uses `rsync --update`:** a board file newer than the PC's is not overwritten. The tree id now makes any such difference visible.
- **`image/nanopi/files/etc/default/modem`** has the same wrong "the unit sources it" comment; the NanoPi tree is frozen, so it is left as it is.
- **PC memory:** the session crashed once during part G. The likely cause is a test program of the C++ agent that asked the demodulator for several GB, while other builds were running. After that: builds with `--jobs 2-3`, one heavy job at a time, and cross tests only from the main session.

## Next
Update 84: the layer's skeleton with step 1 end to end. Matthias: review package 0095 (D-G and the open point C.1).
