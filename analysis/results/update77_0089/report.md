<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0089 (planning update 77): report

Written for: the project owner and the planning chat. Task: `tasks/0089-update77-guides-3-4-refactor-round-3-lo-effect-scan-knobs-tracking-study-hat-group-5.md`.

## Summary for the owner

**The LO question (B.1).** **Yes, the residual LO line is low enough at the working gain, and the calibration accuracy costs no measurable performance there.** The simulation used the C++ receiver, 11 modes, AWGN / ALPINE / STRESS, 1.98 M bursts, and the two-modem loop (`analysis/results/lo_effect_0089/summary.md`).
* **N = 35 dB.** At 35 dB below the mean signal, 64-QAM 5/6 loses 0.1 dB (AWGN 35.1, ALPINE 35.3). 36 dB would give 0.08 dB as a margin. The penalty grows about 3.2 times per 5 dB.
* **QPSK and 16-QAM 3/4 need much less:** the line may sit 20-30 dB below the mean signal.
* **At gain 3 the corrected line is 38.6 dBc below the mean 64-QAM signal (median).** From the 0088 FSU readings: power mean 36.3 dBc, worst reading 31.7 dBc.
  * 64-QAM 5/6 costs 0.05 dB at the median and 0.14-0.16 dB at the worst reading; QPSK and 16-QAM 3/4 under 0.05 dB.
  * In the loop every published row is unchanged within the seed scatter at -30 dBc and below. Goodput effect: none measurable.
* **The working point (3, 4) does better still:** 44.7 dB from the loop's own suppression (C.4), 9.7 dB above N.
* **At the lowest gain the answer is no for 64-QAM.**
  * The corrected line is at -22.8 dBc. 64-QAM 5/6 costs 1.8 dB at the median and over 10 dB at the worst reading.
  * In the loop that is about -6 to -8 kbit/s (AWGN 30, ALPINE 30 and AWGN 15 dB rows, 100 kB). At -15 dBc it would be -26 kbit/s.
  * Your choice of a high chip gain with a switchable attenuator avoids this case.
* **Calibration accuracy and drift:** one FSU reading scatters by 4 dB. A 4 dB rise from the median reaches 34.6 dBc and costs 0.11 dB. The power-cycle and 48.7 degC repeats moved the line by about 2 dB. **Inside the margin at gain 3.**
* **A receiver offset term (Python `OFFSET_LS`) would buy nothing at gain 3.** At the lowest gain it would cut the 64-QAM 5/6 penalty from 1.8 to about 0.3 dB. No decision; ADR 0021 unchanged.
* **Not covered by this study:** the TX image (-47 dB at gain 3), the DAC resolution, U4, phase noise, filter ripple, and the on-board leakage path.

**The scan knobs (B.3).** The two knobs do different things.
* **The 10 ms scan interval gives the short-transfer gain.** 10 ms / 4096 (the present block, a faster scan) against today's 100 ms / 4096, auto, median of 8 seeds:
  * 1 kB: +3.4 to +5.5 kbit/s (3.5-3.9 -> 7.0-9.3 kbit/s; about twice as fast, but still at the VARA FM level).
  * 10 kB: +5.6 to +16.6 kbit/s.
  * AWGN 30 dB: +10.9 at 100 kB and +9.5 at 1 MB (84.2 kbit/s, with fewer retries and time-outs).
* **The 1024-sample block is what hurts long transfers.** With 1024-sample blocks, more ACKs come late and retries and time-outs go up, even in AWGN. At 1 MB in AWGN 30 dB:
  * 10 / 1024: retries 8.96 s, time-outs 3.77 s.
  * 10 / 4096: retries 0.45 s, time-outs 0.22 s.

  The cause inside the chain is open. It is the next thing to look at before the scan-wait change.
* **Price of 10 / 4096 on fading paths at 1 MB:**
  * per attempt: -2.7 (ALPINE 20) and -0.3 (STRESS 25) kbit/s;
  * time-varying channel: -0.2 to -1.5 kbit/s;
  * at 100 kB, time-varying: -0.2 to -2.9 kbit/s.

  10 / 1024 (the 0087 candidate) costs -7.5 kbit/s at 1 MB in time-varying ALPINE.
* **Recommendation for your decision in the next update: scan 10 ms with 4096-sample blocks.** It keeps most of the short-transfer gain and loses at most 2.9 kbit/s on long fading transfers. Nothing was changed.
* **Not run:** the hand-over margin (2048 samples) is a C++ constant, not a `modem_server` argument.

Table: `analysis/results/knobs_0089/summary.md`.

**Equaliser tracking (B.4).**
* **The hypothesis is confirmed.** The receiver keeps one set of equaliser taps for the whole burst: the taps are trained on the training symbols and then retrained once on all pilots, which makes them the burst average. The pilots then give only one complex gain over time.
* **Cost:** at fd 1-5 Hz it loses 6-16 dB of SINR against taps that follow the channel, and 65-100 % of the time-varying loss is the static taps. Static links are unaffected.
* **Option V3b: windowed LS taps re-estimated at each pilot, interpolated between pilots.**
  * recovers +6 to +13 dB;
  * about +37 kbit/s on the goodput proxy at 500 ms bursts;
  * about 40 complex MAC per symbol;
  * no extra overhead and no protocol change.
* **Recommendation: implement V3b first.**
  * RLS gives about 7 kbit/s less.
  * A decision-directed pass on top adds about 6 kbit/s more, at 10 times the cost.
* **Pilot spacing:** 16 stays right for V3b.
* **The burst cap is not the lever:** a 2048 B cap gives -2.0 to +1.0 kbit/s, and 512 B gives as low as -8.8 kbit/s.
* **Effect on the published table:** with V3b, the 1 MB fading rows of 5.6-14.8 kbit/s (time-varying, `loop_varying_0088`) should approach the per-attempt values. That is the acceptance measure of the later C++ change.

Reports: `analysis/results/tracking_0089/study_summary.md`, `tracking_0089/loop_caps/summary.md`.

**Group 5 (C.1) measured the TX stream -> RX stream delay of the HAT.**
* **The delay is 4.59 samples = 0.031 ms at 150 kS/s.**
  * Through the RF loopback: 100 / 100 linked starts, spread 0.44 samples.
  * Through the cable: 4.70 samples, the same delay.
* **The 7 ms H3-era chip filter delay of the simulations does not exist.**
* Slot phase static; leakage-tone detectors 1 and 2 right in 100 / 100; TNR at least 57 dB in 100 Hz.
* New preset `pi4_hat150` from the measured device rate. No default changed.
* **Loop table with the measured delay** (`analysis/results/loop_0089_g5/summary.md`): only the delay changes, 7 ms -> 0.031 ms.
  * The scan wait falls, and fewer RX decodes and ACKs come late.
  * Auto rows: median +1.06 kbit/s, range -2.30 .. +6.18. AWGN 30 dB: 1 kB +2.33, 10 kB +4.25, 100 kB +1.82, 1 MB +0.26 kbit/s.
  * Fixed rows: median 0, range -5.10 .. +2.35. These rows sit at the edge of the time-out.
  * Rule A: `pi4_hat150` would lengthen the sender's time-out by 0.75 ms (k = 1), which is more margin.
  * The published figures are not replaced; that is your decision, together with the scan-wait change.
* **Not done:** the split into TX and RX delay, and the decimator droop / alias rejection. Both need the Lime or a scope, and you at the hardware.
* **Not run:** the digital loopback, because the TX PLL does not lock in MODE 0x03.

**Semtech questions (C.2).** Answered by measurement (`docs/hardware/semtech-questions.md` section E):
* **Q15:** the DAC word is two's complement, and at least 10 bits reach the DAC. An offset finer than one 8-bit step is realisable.
* **Q16:** TXFE2 is a gain trim only; nothing beats the reset value. **The chip's reset value is 0x1F, not the datasheet's 0x24.**
* **Q17:** the RF loopback needs MODE 0x0F; the J1 path is not part of the loop reading.
* **Q18:** the datasheet's TXLO -8 dBc matches our -9.1 dBc at the working gain (3, 4); after the calibration it is -43 dBc.

**Remaining for Semtech** (the to-send list in section E; nothing sent):
* Q14: is there an undocumented LO / I/Q trim register, and what residual does Semtech's own calibration reach?
* Q15: the real word width and the DAC LSB.
* Q16: the tank settings for 144 MHz and the band edges.
* Q17: the loopback path attenuation.
* Q18: the gain condition of the TXLO figure.
* Q19: the reset-value discrepancy.

**The calibration (C.3-C.5).**
* **The 4 dB scatter of the corrected LO line is the chip's own, not the FSU's.** It also shows in the RX baseband: std 2.0 dB in pattern bursts, against 0.04-0.07 dB for the uncorrected line.
* Median suppression 33-35 dB, with no drift over 30 minutes.
* About 41 dB is the ceiling for any constant correction at the measured jitter.
* The scaling c(g) holds over mixer codes 0-4 (31.7-34.5 dB).
* **Absolute target, N = 35 dB, from B.1.** Now in `tools/sx1255_txcal.py`: `--target-readings 5` checks the median of 5 verify readings with `lo_target_check`, tested on the simulated chip.
  * At the working point (3, 4) it needs 24.2 dB of suppression; 33.9 dB was measured, 9.7 dB to spare.
  * At (3, 0) it is marginal (+0.4 dB); at the lowest gain it is not met.
  * The FSU verification waits for you at the hardware.

**Part A (guides 3.4): done, behaviour-neutral.**
* `NullableOwnPtr` / `Nullable` have no `->`.
* `i2s_file.h` and the spike run on `Span`; on the board the rebuilt I2S tools give the same output as before.
* **One `DemodStatus` per cause.** Values 0-6 keep their numbers; the two "not decodable" values became five:
  * header: equaliser not trainable;
  * header: positions outside;
  * payload: equaliser not trainable;
  * payload: clock not estimable;
  * payload: positions outside.
* **`cpp/src/forward.h`** declares the 88 library types; a pytest scan keeps it complete. The include pass makes rebuilds smaller (touching `frame/payload.h` now rebuilds 18 units instead of 31); the full build time is unchanged.
* **Bit-identical:**
  * the 597 TX burst hashes;
  * the differential checker, 3000 + 300 cases, every count equal to 0087;
  * the slow sweeps pass in release.
* **All 7 build families pass with 0 failures.**
* **The Pi `demod_bench` shows no measurable cost.** Against `74836a9`, over 200 cell-passes, every cell decodes in both builds.
  * New against old: mean +0.01 %, median -0.05 % (range -4.02 to +1.15 %, both extremes in the 15-24 ms cells).
  * Pass-to-pass noise up to 3.67 %.
  * Placement: core 3 SCHED_FIFO 70, alone on its core; `isolcpus=2-3 irqaffinity=0-1`; governor performance; 33.6-37.9 degC, never throttled.
  * Details: `analysis/results/demod_port_0089/pi_check.md`.
* Three questions for Matthias: `docs/cpp-port/review-package-0089.md` section 11.

**Your questions** (from the task):
1. The product's maximum and minimum output power at the antenna port. No document has them. `docs/hardware/tx-level-plan.md` assumes a range and marks it.
2. Should HAT group 6 (EVM through the cable loop with the stored correction; the FSU for image and EVM) be update 78? It needs you at the hardware.

**Goodput:**
* Part A changes no goodput.
* B and C change no default, so no goodput changes yet.
* The decisions B prepares raise goodput:
  * scan 10 / 4096: +3.4 to +16.6 kbit/s for short transfers, -0.2 to -2.9 kbit/s on long fading transfers;
  * V3b: about +37 kbit/s on the proxy for time-varying channels.

## Details
- B.1: `analysis/results/lo_effect_0089/summary.md`.
- B.2: `docs/hardware/tx-level-plan.md`. Working point `tx_dac_gain` 3 / `tx_mixer_gain` 4; the switchable attenuator after U4 / FL1 at J2.
- B.3: `analysis/results/knobs_0089/summary.md`.
- B.4: `analysis/results/tracking_0089/`.
- C: `analysis/results/hat_txcal_0089/report.md` and the group 5 section of `analysis/results/hat_bringup_0084/report.md`.
- A: `docs/cpp-port/review-package-0089.md`.

Reused: `sim/iqloop` and `tools/loop_table.py`, `analysis/loop_decomp_0088.py`, the receiver's own tracking functions (`analysis/rx_v1_eq.py`), `sounder/channel_emu.py`, the 0088 HAT tools (`txcal.sh`, `tools/sx1255_txcal.py`, `tools/hat_pa.py`), `i2s_duplex`, `modem/parallel.py`, the sim-box.
