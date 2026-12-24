<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0090 (planning update 78): report

Written for: the project owner and the planning chat. Task: `tasks/0090-update78-hardware-group-6-fsu-checks-scan-10-4096-v3b-specification.md`.
**Reused:**
- Hardware: `tools/sx1255_txcal.py`, `tools/hat_pa.py`, `tools/raspi-board/hat0084/` and `hat0088/` (with the new `play` step),
  `i2s_duplex`, the C++ TX build (`modem_server`), `bench/hat_group3.py`, the FSU driver of 0088.
- Loop and analysis: `sim/iqloop`, `tools/loop_table.py`, `analysis/loop_published_0088.py`, `analysis/loop_decomp_0088.py`.
- Equaliser and board: `analysis/rx_v1.py` / `rx_v1_eq.py`, `analysis/tracking_0089.py`, `cpp/tools/run_board_a1.sh` / `a1_bench`.

**New:**
- Drivers: `bench/hat_0090.py` (H1 / H5), `bench/hat_0090_fsu.py` (H2), `bench/hat_0090_lime.py` (H3).
- Scripts: `analysis/loop_scan_0090.py` (R1), `analysis/late_ack_0090.py` (R3).
- V3b: `docs/cpp-port/v3b-specification.md` with `tools/gen_cpp_v3b_vectors.py` (R2).
- Result folders `hat_txcal_0090`, `scan_0090`, `late_ack_0090`, `published_0090`, and this one.

**Redundancy check:** no protocol field changed (the scan defaults and V3b are inside the receiver; 0 kbit/s on air).
**Bench time:** the owner was at the bench about 2 h (21:50-23:45). H1-H4 ran in that time; H5 ran unattended afterwards.

## Summary for the owner

**LO verdict at the working point (FSU at J2, H2): MET.**
- At (3,4) with the stored correction the residual LO line is **47.7 dB below the mean 64-QAM signal** (median of the readings; worst
  44.8 dB). The target is N = 35 dB, so the margin is **+12.7 dB**. The product tool's own verdict on the same state is 49.0 dB, margin +14.0.
- The loop-baseband figure of 0089 (33.9 dB of suppression, 9.7 dB to spare) was conservative here, not optimistic.
- (3,2) gives 43.5 dB and (3,0) 37.6 dB, both met. The lowest gain gives 22.2 dB (not met, as expected).
- **New limit found:** the line is not constant near full scale. At 0.98 FS envelope it rises to -27 dBc. Keep the stream peak at or below
  about -3 dBFS. Today's 64-QAM build peaks at about -4.7 dBFS, so it already does.

**TX power and ACPR (H2).**
- U4 with the chip is **linear, 3 dB per 3 dB step, up to the highest level allowed**:
  - (3,4): +12.8 dBm CW at -3 dBFS, +15.1 dBm at -1.22 dBFS.
  - The highest output was **+17.06 dBm at (3,6), -3 dBFS**. P1dB was not reached.
  - Mixer codes 5 / 6 / 7 add about 2.2 / 2.1 / 2.1 dB.
- 64-QAM stream: channel power -0.8 dBm at -9 dBFS and +6.8 dBm at -1.22 dBFS, OBW 99 % 31.6-31.9 kHz.
- **The ACPR figures are bounds, not the TX's own values.** Every reading sits on the FSU's floor behind 40 dB of pads plus attenuation:
  - at least 48-53 dBc down at ±40 kHz, and at least 50-57 dBc at ±50 kHz;
  - harmonics at least 59-70 dBc down;
  - one spurious line over ±10 MHz: +200 kHz, -58 dBc;
  - image 45.5-48.8 dBc.
- ±75 / ±100 kHz were not measured (outside the span).

**Does the HAT's TX support the top modes (group 6)? Yes.**
- At the working point with the correction, **all 11 modes decode with PER 0**:
  - H1: 400 bursts per mode, in both the C++ and the Python receiver, SINR 28.7-32.8 dB.
  - The unattended 1 h run (H5): **19,800 bursts, 0 lost**.
- 64-QAM 5/6 has about 10 dB of margin even at the reduced stream level the J1 limit forced.
- Without the correction only QPSK gets through. At the lowest gain 64-QAM fails, because the TX's in-channel noise floor (about -90 dBm/Hz
  at J2, independent of the chip gain) leaves 17 dB there. **This confirms your direction:** run the chip at the working point and set the
  power with an attenuator.

**The Pi at scan 10 ms (R1): fits with a wide margin.**
- The RX core thread costs +0.007 of real time when idle and at most +0.042 while decoding. The highest second is at 0.316 against the A1
  limit of 0.95, and A1 is PASS everywhere.
- **The check found a bug in R1's margin removal:** the decode worker got 15-70 samples too few of every long burst, so all of them failed in
  the product's thread layout. It is fixed (2f90875), checked on the PC and the Pi, and the loop rows are re-made with the fix.

**One open finding:** the first attempt of the 1 h run included the C++ receiver load in the product layout. It stopped after 6 minutes on
one playback underrun of the I/O thread. The I/O thread (FIFO 80, no mlock) shares core 2 with the decode worker (SCHED_OTHER). Without that
load the hour ran clean. Next round: an `i2s_duplex` with mlock and the worker load, counted over an hour (in the "next" list).

**Loop rows with the new scan defaults (R1, 10 / 4096 against 100 / 4096).** 1104 transfers on the sim-box, chip delay measured. Paired
median per row in kbit/s; the range over the rows of a group:

| group | rows | min | median | max |
|---|---|---|---|---|
| per attempt, short (1 B .. 10 kB) | 18 | 0.00 | **+3.43** | +15.17 |
| per attempt, long (100 kB, 1 MB) | 12 | -1.03 | **+7.59** | +12.30 |
| time-varying, short | 8 | -2.26 | **+2.53** | +7.01 |
| time-varying, long | 8 | -3.00 | **-1.34** | -0.38 |

- **Goodput effect: the long time-varying rows lose 0.4-3.0 kbit/s** (more retries, for example 100 kB at 1 Hz: retry time 5.1 -> 10.1 s).
  **Everything else gains.** You have the choice: keep 100 ms for long fading transfers. My recommendation is 10 / 4096: V3b in update 79
  targets exactly these rows.
- **The margin removal alone is neutral:** -3.5 .. +2.3 kbit/s, median about 0. **It is bit-identical**: 597 TX hashes, differential checker
  3000 + 300, every chain decode, and the arrival flag in 368 of 368 loop pairs.
- **Re-made after the hand-over fix** (sim-box, 2916 s, the old server rebuilt from `69de741^`): every row is identical to the printed digit (`analysis/results/scan_0090_fix/summary.md`). The loop's times come from the burst end and the decode model, not from the chain's dispatch block.
- Details: `analysis/results/scan_0090/summary.md`, `docs/cpp-port/review-package-0090.md`.

**V3b (R2): specified and implemented in the Python receiver.** Option `EQ_V3B`, default off.
- **Study cases:** +3.7 .. +14.2 dB SINR (mean +8.4), within 2 dB of the study's best window.
- **No threshold change on static channels:**
  - V3b against the old chain on static channels: +0.2 .. +0.6 dB;
  - AWGN thresholds: no shift;
  - static ALPINE: about +0.1 .. +0.15 dB, inside the binomial noise.
- **Cost:** about 38-86 complex MAC per symbol.
- **Deviation from the study:** a carrier ramp is divided out first (stated in the specification).
- **For the C++ port:** the specification is `docs/cpp-port/v3b-specification.md`. The vectors wait in `cpp/tests/vectors_pending/v3b.json`
  until update 79 adds their C++ checker.
- **What the study expects for the acceptance in update 79:** the 1 MB fading rows (5.6-14.8 kbit/s) move toward the per-attempt values.

**The late-ACK cause (R3): an artefact of the loop harness, not of the receiver.**
- With 1024-sample blocks, one burst often becomes two search candidates. The first ends `HEADER_FAILED`; the second decodes the burst.
- The loop's `IqEnv._find` takes the first event as the verdict, so the sender retries.
- With the harness fixed, **10 / 1024 is about 3.7 % faster per MB than 10 / 4096 (about +3 kbit/s on 77)**.
- 4096 shows the same split, about a third as often.
- The chain's candidate merge (`add_candidate`) is the receiver-side fix. It belongs with the trigger research, not this update.
- **The decision 4096 against 1024 stays as you made it.** The fix and a re-test of 1024 are proposed for the next update.
- Details: `analysis/results/late_ack_0090/report.md`.

**Published table (P): replaced by the measured-delay re-run (`loop_0089_g5`, chip delay 0.031 ms instead of 7 ms).**
- Auto rows: **median +1.06 kbit/s** (range -2.30 .. +6.18). Fixed rows: median 0.00 (-5.10 .. +2.35).
- 1 kB transfers are now 4.1-6.2 kbit/s, at the lower edge of VARA FM wide's 5-10 kbit/s. 10 kB and more stay 2-7 times above it.
- **Contradiction, stated:** the task says profile `pi4_hat150`. The re-run used the `pi4_batch_neon` time-outs with the measured chip delay.
  `pi4_hat150` would add 0.75 ms to the sender's time-out. The table header says exactly that.
- The scan 10 / 4096 version of the table is a separate later version, as the task asks.

**25 W (T, desk plan, `docs/hardware/tx-level-plan.md` section 8). My question to you: 25 W mean or 25 W peak (PEP)?**
- **25 W mean:** the PA must stay linear to about 134 W peak at 64-QAM (7.3 dB PAPR). That is a larger, dearer class AB stage.
- **25 W PEP:** 4.7 W mean at 64-QAM (7.6 W at 4-QAM). The ETSI reference counts PEP, and the HAT chain naturally fixes the peak.
- The three settings 100 / 50 / 25 % are a 0 / 3 / 6 dB attenuator behind the chip, in front of the PA stage.
- Two more questions in the plan:
  - Is the PA off in stand-by? The idle LO line is about -31 dBm at J2, against the ETSI stand-by limit of -57 dBm.
  - Are settings below 25 % needed?
- H2 has replaced the plan's assumptions on U4 (section 8.5a).

**Your other question (how long at the bench):** answered by you, about 2 h. All four steps that needed you (H1-H4) fit in that time.

## Hardware (H1-H5)

- **Full text:**
  - `analysis/results/hat_txcal_0090/report.md`: H1, H2, the LO verdict, the power and spectrum tables.
  - `analysis/results/hat_bringup_0084/report.md`: the group 6 section and "Group 5 rest". Each has its Placement line, limits and cabling.
- **Cabling per step:**
  - H1: J2 -> 40 dB -> J1.
  - H2: J2 -> 20 dB / 1 W pads -> FSU (20 dB input attenuation), J1 terminated.
  - H3: Lime -> 40 dB -> J1.
  - H4: J2 -> 40 dB -> J1 (the owner restored it).
  - H5: the same, unattended.
- **Limits:** written down before each step (`plan_h1.json`, `plan_h2.json`, the H3 JSON).
  - The highest prediction at J1 stayed below -30 dBm.
  - The highest J2 level was +17.06 dBm (FSU behind 20 dB).
  - Every script ended with MODE 3 or 1, TX bits off, GPIO22 and GPIO23 low.
- **H3, decimator:**
  - Droop -0.88 dB at ±17 kHz (the channel edge), -3.4 dB at ±30 kHz.
  - Aliases into the channel at least 42.7 dB down (the measurement's limit).
  - The transition band is weak: 7.5 dB at -80 kHz.
- **Skipped:** the TX / RX delay split (needs a scope), and the FSU EVM (the FSU has no option K70).

## Pi check (R1): RX core thread at scan 100 ms and 10 ms

- **Run:** board `raspi`, 2026-12-10 01:14-01:28, `a1_bench` from tree 2f90875, 4096-sample blocks, the default A1 cases, two passes per
  scan. Full table: `analysis/results/scan_0090/pi/pi_check.md`.
- **Placement:** RX core thread alone on core 3, SCHED_FIFO 70. Decode worker on core 2, SCHED_OTHER, together with the TX proxy (FIFO 70)
  and the I/O proxy (FIFO 80). Monitor on core 1. 50 % load on cores 0-1. Kernel arguments read from the board:
  `isolcpus=2-3 irqaffinity=0-1`. Governor performance, 1.5 GHz, `get_throttled` 0x0, 36.5-41.4 degC.
- **Result:** scan 10 ms costs the RX core thread +0.007 of real time when idle (0.069 -> 0.075). While decoding it costs +0.002 .. +0.042;
  the most is in the 1-byte transfers (0.216 -> 0.258). The highest 1 s window is 0.316, so **0.63 below the A1 limit of 0.95**. A1 is PASS
  in every case, at both scans and in both passes, and every burst is decoded. **10 ms fits on the Pi 4.**
- **The first Pi run found a bug in R1's margin removal.** "Nothing reads past burst end + `RX_PAD`" was wrong: the payload stage reads the
  1e-4 clock allowance of `payload_segment()`, 15-70 samples more on a long burst.
  - In the product's thread layout every burst handed to the decode worker failed (data 0 / n in 14 of 18 cases, at both scans).
  - Every PC check used single-thread mode, where a truncated retry one block later hid the bug.
  - **Fixed in 2f90875:** `burst_read_end()` in `rx_chain.h` uses the demodulator's own expression. The PC and the Pi now decode every
    burst, and the ASan family passes (323 / 0 / 2).
  - The loop rows of R1 are re-made with the fix (`analysis/results/scan_0090_fix/`).
  - Package 0090 section 1a.

## Verification
- Tests:
  - targeted pytest for every new driver and tool: `tests/test_hat_0090.py`, `tests/test_hat_0090_fsu.py`, `tests/test_hat_txcal.py`,
    `tests/test_hat_group5.py`, `tests/test_rx_v3b_0090.py`;
  - the full pytest (count in the sync report);
  - the C++ families of R1 in the review package;
  - the `Vectors` suite after the `v3b.json` move: 14 / 0.
- **Slow sweeps** before the `rx_chain.h` change: on the sim-box, 2 passed (`HeaderSweep` 23 675 checks, `LayoutSweep` 26), identical to
  0089.
- **Not measured:** the AArch64 family's count line (one failure, the `v3b.json` file since moved; count expected as armhf).

## Next
- V3b in C++ (update 79, acceptance: the published time-varying rows).
- The harness fix of `IqEnv._find` and the `add_candidate` merge, then 10 / 1024 against 10 / 4096 again.
- `i2s_duplex` with mlock and the decode worker on core 2, over an hour.
- A cleaner ACPR reading (less FSU attenuation, or a notch), with ±75 / ±100 kHz.
- The `decode_c0_s` / `rx_latency_s` fields of the pi4 presets after the margin removal (package section 2; not changed here).
- The trigger research; then the `Modem` layer; the second Pi + HAT when you ask.
