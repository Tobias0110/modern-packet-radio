<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Product calibration: open points (task 0092 section P; document only, nothing decided)

Written for the hardware optimisation update. Every question below is **unanswered**; each lists what depends on it and the data the repo has.
Existing: `docs/hardware/sx1255-tx-calibration.md` (the two TX LO methods; its section 6 and 7 are the bench open points, not the product ones), `docs/hardware/tx-level-plan.md` (levels, N = 35 dB target), `docs/hardware/lime-dc-offset.md` (the Lime's offset rules, not the HAT), `analysis/results/lo_into_rx_0091/report.md` (RX DC, driver noise), `docs/decisions/0020-*` (LBT default on). `python3 tools/find_existing.py calibration open points` found no document of the product calibration questions. New: this list.

**Owner's requirement (2026-12-13):** during any calibration in the final product no signal from the antenna may reach the receiver. The RX DC and the TX LO correction are measured through the chip's own RX; an antenna signal would be taken for chip offset.

Two quantities are calibrated, and they differ:
* **RX DC** (the chip's own offset in the I/Q stream): -54.6 dBFS at RX (LNA 1, PGA 15) with the TX off (about -92 dBm referred to J1); -72.1 dBFS at (6, 0) (`analysis/results/hat_txcal_0088/report.md`). Task 0092 section A removes it in the receiver (an estimate from the idle stream).
* **TX LO correction** (a constant I/Q offset in the TX stream that nulls the LO leakage at J2; `sx1255-tx-calibration.md` section 4): measured today through the chip's RF loopback or at J2 with the FSU.

## 1. When is a calibration done?
Options: at start-up; periodically (a day, a week); after a temperature change or a gain change; on a failing self-check (the line level of the idle stream).
* **Depends on it:** the deaf time and the quiet-channel requirement (question 5); whether a stored per-board file (`hat-<id>.json`, `burst-transceiver-requirements.md` entry 6) is enough; the TX LO target N = 35 dB (`sx1255-tx-calibration.md` section 7).
* **Data:**
  * RX DC: -54.6 dBFS +-0.2 dB over 60 s at constant temperature, TX off, identical in states A / A2 / A_2 (-54.6 / -54.5 / -54.5) (`lo_into_rx_0091/report.md` section 1). With the TX enabled-idle and corrected it is -50.7 dBFS and wanders +-2 dB second by second (+-10 dB through the loop cable). No data over hours or days.
  * TX LO line: the stored correction holds over a power-cycle and a warm start (46.7 degC): -35.8 / -37.9 dBm against -2.9 / -3.4 uncorrected (0088, `sx1255-tx-calibration.md` section 6 point 4). Over 30 minutes at 34-38 degC: drift -0.035 +- 0.055 dB/min, suppression 33.1 dB median, burst-to-burst jitter 0.87 % rms of the LO amplitude (-41.2 dB), about 41 dB at most for any constant correction (0089 C.3, section 7 there).
  * Gain: one stored correction plus the measured gain steps holds over mixer codes 0-4 at dac 3 (suppression 31.7-34.5 dB); codes above 4 not measured (0089). The uncorrected LO does not move with the mixer code.
  * Temperature range seen: 35 -> 49.7 degC in the 1 h run with the fan (task 0085 / `hat_bringup_0084/report.md`). No temperature sweep, no drift over days, no measurement across boards.
  * The correction target is not met everywhere: N = 35 dB is missed at the lowest gain (34 dB against 46.6 needed), marginal at (3,0), 9.7 dB spare at (3,4) (0089).
* **Unanswered:** the trigger(s), the interval, and whether the idle line level is a usable self-check (the corrected idle line wanders +-2 dB, so a threshold has to sit outside that).

## 2. How: the chip's internal loopback or an external path?
* **Depends on it:** whether a calibration can run with the antenna connected, whether the TX radiates during it, the accuracy.
* **Data:**
  * The chip's RF loopback works with VBAT3 on and needs `driver_enable` (MODE 0x0F); with MODE 0x07 the RX sees no loop line (67 dB lower) (0088 C.1). **With the driver on, J2 carries the full LO leakage: -3.1 dBm uncorrected (at J2, after U4).** The loopback is never a "nothing on air" state: an antenna on J2 would radiate that line.
  * The J1 path is not in the loop reading: 0.03 dB between LNA codes 6 and 3 with `rf_loopback_en` (0089 `paths.json`, `sx1255-tx-calibration.md` section 7): the loop enters after the LNA, so a signal at J1 does not reach the TX LO measurement.
  * Accuracy against the FSU at J2: +6.9 dB at the lowest gain (outside the 6 dB proposal), -1.0 dB at tx_dac_gain 3; the loop judges the FSU's correction at 33 dB, as J2 does (0088 C.5, 0089). Duration: 8.6 s per setting (4 readings, `bench/hat_txcal/hat-4206e123.json`), 500 s for the FSU method.
  * The RX DC is measured with J1 terminated (50 ohm) so far; it needs no TX at all.
* **Unanswered:** which of the two corrections is calibrated through which path in the product (RX DC from the idle stream or with a termination; TX LO through the loopback or at J2), and whether the loopback's +6.9 dB accuracy is acceptable.

## 3. Isolation from the antenna
Do RX and TX have to be isolated from the antenna by RF switches during calibration (a T/R switch with an isolated state)? Does either port have to be terminated with 50 ohm? What isolation in dB is enough? What does the switch cost?
* **Depends on it:** the board (a T/R switch with an isolated, terminated state on both RX and TX side), the receive noise figure (`rx-sensitivity-target.md`), the TX power, the regulatory side (the LO line on J2 during the loop calibration, `docs/regulation/README.md`).
* **Data and a bound.**
  * The RX DC is about 28 dB above the in-channel noise: -54.6 dBFS against -127.6 dBFS/Hz + 45.3 dB (34 kHz) = -82.3 dBFS.
  * The DC residual that costs 0.1 dB at the 10 % PER point (`lo_into_rx_0091/report.md` section 3, simulation): a line of -25 dBc (QPSK 1/2) or -35 dBc (64-QAM 5/6) against the signal. Assumption: the 0.1 dB budget is mine; the owner may set another.
  * With the signal at the threshold (`rx-sensitivity-target.md`, NF 10 dB: QPSK 1/2 -116.2 dBm, 64-QAM 5/6 -100.3 dBm) the allowed calibration error at J1 is E_max = -141 dBm (QPSK 1/2, binding) / -135 dBm (64-QAM 5/6).
  * **The bound:** an antenna-side signal of level P (dBm, within the estimator's bandwidth of the LO frequency, i.e. one that looks like DC) must reach the chip below E_max: isolation I >= P - E_max = P + 141 dB. Examples: P = -100 dBm needs 41 dB, -50 dBm needs 91 dB, 0 dBm needs 141 dB (before the T/R switch's own isolation; a termination does not need isolation, it makes P the 50 ohm thermal level, -174 dBm/Hz). A band-limited signal that is not at the LO frequency averages out of a DC estimate; its random error is about the noise density divided by the averaging time. With the site floor of `docs/field-runbook.md` line 109 (-90 dBm in 34 kHz, about -135 dBm/Hz) that is -135 dBm for 1 s, -145 dBm for 10 s: above E_max for an averaging time of 1 s, below it from about 4 s (arithmetic, not a measurement).
  * Board isolation today: J2 to the chip's RX about 60.7 dB (group 4c, `hat_0089.py` `BOARD_LEAK_DB`); not an antenna isolation.
  * Switch data in the repo: the bench SP4T ZSWA4-63DR+ has an insertion loss of about 1 dB at 145 MHz and 1.3 dB typical (`docs/hardware/bench-switch-setup.md`); its isolation and the loss of a product switch at 430 MHz are not in the repo. A switch before the receiver adds its loss to the noise figure dB for dB; behind the TX stage it costs power (1 dB = 21 % of the power).
* **Unanswered:** switch yes or no; termination on RX, TX, both; the isolation figure; the switch part.

## 4. The alternative that needs no isolation: the on-line DC estimate
Section A of task 0092 estimates the RX DC from the idle stream with a time constant of a few seconds. Ordinary signals and noise average to zero at DC; **bias comes from an unmodulated carrier or a strong interferer exactly on the LO frequency** (within about 1 / (2 pi tau) of it).
* **How large:** a carrier of level P_c on the LO frequency adds directly to the estimate; it hurts the calibration when P_c is above E_max (-141 dBm, question 3), a level 20 dB or so below a QPSK 1/2 signal at the threshold. At the same level it also hurts decoding as an interferer in the channel, whether or not it is estimated; the estimator removes it while it is steady and leaves an error after it vanishes, for a few time constants.
* **How likely:** no data in the repo. Reasoning only: the carrier must lie within about 0.3 Hz (tau = 3 s) of the channel centre while the CFO range of stations is +-5 kHz (CLAUDE.md), so a random carrier is a rare case (+-3 Hz of 5 kHz is 0.1 % on that argument; marked as an assumption). Known unmodulated sources are our own beacon (`docs/beacon.md`: A1A keyed carrier at the channel centre plus an offset, default 0; our own station is deaf while it transmits) and other stations' beacons or heterodynes; the false-trigger question of the trigger research is related (not done).
* **The TX LO correction has no such alternative:** it is a transmitter property that cannot be estimated from the received signal in the idle stream except through the loopback.
* **Data:** `analysis/results/lo_into_rx_0091/report.md` section 3 (a DC line costs 1 dB at -10 dBc QPSK 1/2 and at -25 dBc 64-QAM 5/6; raw captures at RX LO = carrier gave 0 decodes, with the mean removed 33). The sweep of task 0092 H repeats this with the real DC removal.
* **Unanswered:** whether the estimator alone satisfies the owner's requirement (it is not a calibration with an antenna signal blocked, it is an estimate that an antenna carrier can bias), and what the receiver does when the estimate jumps.

## 5. What the calibration does to the exchange; failure
* **Depends on it:** the listen-before-talk interplay (ADR 0020: the modem's own receiver senses the channel against the calibrated noise floor; a calibration that blanks the receiver blinds the LBT and the ACK window), the 7.1 ms turn-around budget per TX start, the exchange time (`docs/goodput-figures-status.md`).
* **Data:** the driver switch costs 0.2 ms settling plus one SPI write (task 0091 L, `driver_settle.json`); the loopback calibration needs about 8.6 s per setting with the driver on (question 2); the RX DC estimate needs several seconds of idle stream; the channel has to be quiet for the RX DC (question 4) and the TX must not radiate the LO line (question 2).
* **Unanswered:** how long the modem may be deaf and when (start-up only, an idle slot, between sessions); whether a calibration may start while a link is open; what the modem does on failure (default values from the per-board file, a flag in the status, a refusal to transmit when the TX LO target is not met) and who sees the flag.

No decision is taken here; the questions are input to the hardware optimisation update.
