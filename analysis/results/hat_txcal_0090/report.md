# Task 0090: HAT group 6 (H1) and the FSU checks of the working point (H2)

Date: 2026-12-09, 21:50-23:45, with the owner at the bench (about 2 h, including H3 and H4). Board `raspi` (Raspberry Pi 4, HAT 1), 430.000 MHz,
XTAL 38.4 MHz, 150 kS/s. Drivers: `bench/hat_0090.py` (H1), `bench/hat_0090_fsu.py` (H2), and the `play` step of
`tools/raspi-board/hat0088/txcal.sh`. Tests: `tests/test_hat_0090.py` and `tests/test_hat_0090_fsu.py`.

**Placement:** the TX/RX stream is `i2s_duplex` on core 2, SCHED_FIFO 80, without mlock (linked duplex, period 128, buffer 3840). Core 3 is idle
and cores 0-1 run only the ssh session. The kernel arguments read from the board are `isolcpus=2-3 irqaffinity=0-1`. Governor: performance.
This is the product's I/O placement. The receiver runs on the PC (C++ `modem_server` and the Python `rx_v1`), so no receiver CPU numbers come
from this run.

**Limits held:**
- J1 at most -30 dBm. Every file was scaled to 0.405 (stream mean -19.8 dBFS), and the RX gain was chosen so that the model peak stays at or
  below -12 dBFS.
- J2 went to the FSU only through 20 dB / 1 W pads. The J2 limit of the PC-side check was +22 dBm (`J2_FSU_LIMIT_DBM`), and every step was
  predicted before it was played.
- Every step ended with MODE 3, TX bits off, TXFE1 = 0, GPIO22 and GPIO23 low (row 1). `hat_pa` never released both inputs together. The ID
  EEPROM was not touched.

## H1: group 6a, the modes through the cable loop (J2 -> 40 dB -> J1)

**Method:**
- The C++ TX build makes 250-byte bursts, 50 per file, 4 starts per mode, 200 bursts per mode and condition.
- The TX offset is +20 kHz. The RX is shifted back on the PC and decoded twice (C++ `modem_server` and Python `rx_v1`).
- Three conditions:
  - `corr`: the working point (3,4) with the TX LO correction c(g).
  - `uncorr`: (3,4) without the correction.
  - `lowest`: (0,0) with c0.
- The metrics are aligned to the sent file: the LO line from the gap mean, the noise in the gaps, and the error vector after a 21-tap FIR fit.
- Tables: `h1_summary.md` (first pass, RX gain from the model), `h1_summary_rxhi_corr.md` / `h1_summary_rxhi_lowest.md` (second pass, 8 to
  10 dB more RX gain). The bulky decode JSONs are not committed.

| condition | modes with PER 0 (of 11) | PER of the others (C++ / Python) | SINR C++ median | LO below the burst mean | SNR in the gaps |
|---|---|---|---|---|---|
| corr (3,4)+c | **11** (both passes) | - | 29.5-32.8 dB (pass 1), 28.7-32.2 dB (pass 2) | 32-46 dB | 33.2-34.0 dB |
| uncorr (3,4) | 0 | QPSK 3-14 %, 16-QAM 1/2 94 %, the rest 100 % | about 7 dB | -0.5 to -0.8 dB (the line is as strong as the signal) | 33.5 dB |
| lowest (0,0)+c0 | 8 (QPSK, 16-QAM) | 64-QAM 2/3, 3/4, 5/6: 16 / 36 / 70 % (pass 1), 32 / 66 / 94 % (pass 2) | 15.2-19.1 dB | 15-26 dB | 17.0-17.6 dB |

**Findings:**
1. **The correction is necessary and enough at the working point.** Without it the LO line is as strong as the signal and only QPSK gets
   through. With it, all 11 modes decode without a loss in 400 bursts each. Both receivers agree to within the counting noise.
2. **The TX noise floor sets the SNR, not the RX.** The noise in the gaps stays at 33.5 dB below the burst mean with 8 dB more RX gain, so it
   comes from the TX side while the TX is on (the noise of the active TX chain inside the channel, seen by the HAT's own RX). At J2 that is about -90 dBm/Hz, independent of the chip gain. This also explains why the
   lowest gain (0,0) gives only 17 dB: the signal drops and the floor does not. For the product (working point and a switchable attenuator
   after the chip, the owner's direction) the in-channel SNR at the working point estimates to about 52 dB at the full-scale stream. The H1
   figure of 33 dB comes from the reduced stream level that the J1 limit forced.
3. **The top modes have margin.** At the working point 64-QAM 5/6 runs at 29.8-31.9 dB SINR. The lowest gain shows that the mode breaks
   down at about 19 dB (PER 70-94 % at 17.5 dB). That leaves about 10 dB of margin at the reduced stream level of this test, and more at the
   product's full-scale stream.
4. **The echo and the LO line cost nothing measurable.**
   - The error vector after the 21-tap fit (-33.1 to -33.5 dB) equals the noise in the gaps (33.2-34.0 dB). So everything that is not
     noise costs less than about 0.4 dB: the on-board TX -> RX leakage echo (about 20 dB below the cable path), the residual LO line and the
     TX distortion together.
   - B.1 (`lo_effect_0089`) predicts below 0.15 dB of penalty for 64-QAM 5/6 at a line 32-46 dB down, so this agrees.
   - At the lowest gain the line is 15-26 dB down. There B.1 predicts 1.8 dB or more for 64-QAM 5/6, on top of the 17 dB noise limit.
5. **At the lowest gain 64-QAM fails.** It needs about 20 dB or more, and (0,0) gives 17 dB. The two passes differ (16 % against 32 % at
   2/3). That is the spread near the threshold, not an effect of the RX gain. The median SINR of 64-QAM at (0,0) looks higher than that of
   QPSK because it is taken over the decoded bursts only. This confirms the owner's direction: run the chip at the working point and set the
   power by an attenuator.

## H2: FSU at J2 (20 dB pads, FSU options B10 / B16 / B25, no EVM option)

### LO verification against N = 35 dB (the product target: residual LO line at least N dB below the mean signal power)

The residual LO line is measured against the mean power of a 64-QAM stream (median of the readings, linear mean of 8 sweeps each,
`lo.json`):

| gain (dac, mixer) | median below the mean | margin against 35 dB | worst reading | verdict |
|---|---|---|---|---|
| **(3,4) working point** | **47.7 dB** | **+12.7 dB** | 44.8 dB | **MET** |
| (3,2) | 43.5 dB | +8.5 dB | | MET |
| (3,0) | 37.6 dB | +2.6 dB | | MET |
| (0,0) | 22.2 dB | -12.8 dB | | NOT MET |

- The product tool (`tools/sx1255_txcal.py`, `--target-readings 5 --leak-model 0089 --max-dc 0.2`) gives **MET at (3,4), 49.0 dB, margin
  +14.0 dB** (`product.json`).
- For comparison, the loop-baseband figure of task 0089 was 33.9 dB of suppression with a 9.7 dB margin. The FSU reading at J2 is the
  binding one.
- The 0088 leakage model refused (3,4). The 0089 model (leakage -3.1 dBm independent of the gain, c in phase) is used. The box of 0.2 FS
  covers the measured c.

### TX power and compression (CW, AM/AM, 3 dB steps, `power.json`)

- At (3,4) the output is linear, 3 dB per 3 dB step: -14.29 dBm at -30 dBFS, +12.82 dBm at -3 dBFS and +15.14 dBm at -1.22 dBFS (the top
  step allowed by the PC limit, amplitude + |c| <= 0.98 FS).
- The mixer codes 5 / 6 / 7 add about 2.2 / 2.07 / 2.09 dB.
- The highest output at J2 was **+17.06 dBm at (3,6), -3 dBFS**. P1dB was not reached in any measured setting. (3,7) at -3 dBFS was skipped
  by the limit.
- The image is 36-49 dBc.

### Spectrum (64-QAM, RRC 0.2, `spectrum.json`)

Setup: 10 sweeps, RBW 3 kHz, span 300 kHz. Spurious lines over +-10 MHz at RBW 10 kHz. Harmonics at 860 and 1290 MHz.

| setting | channel power | OBW 99 % | ACPR +-40 kHz | ACPR +-50 kHz | harmonics 2 / 3 | spurious lines +-10 MHz | image (CW) | LO line (CW) |
|---|---|---|---|---|---|---|---|---|
| (3,4), -9 dBFS | -0.8 dBm | 31.9 kHz | <= -48.4 dBc | <= -50.2 dBc | -60.5 / -59.4 dBc | none above the floor (max -52.6 dBm) | -48.8 dBc | |
| (3,4), -1.22 dBFS | +6.8 dBm | 31.6 kHz | <= -52.5 / -52.8 dBc | <= -55.6 / -57.0 dBc | -67.7 / -68.1 dBc | one line at +200 kHz, -58.1 dBc | -45.5 dBc | **-27.2 dBc** |
| (3,6), -3 dBFS | +9.7 dBm | 31.7 kHz | <= -53.7 / -54.7 dBc | <= -58.5 / -59.0 dBc | -70.4 / -70.6 dBc | none above the floor | -48.5 dBc | -47.4 dBc |

- **The ACPR figures are bounds, not the TX's own figures.** Every +-40 and +-50 kHz row is marked noise-limited: the FSU's floor behind 20 dB
  of pads and 20 dB of input attenuation sets them, after correction for that floor. That is why they "improve" with level. The TX's own
  adjacent-channel power is at least this far down. Its in-channel noise floor (finding 2 of H1) is a different quantity.
- **Not measured:** +-75 and +-100 kHz (outside the 300 kHz span). The harmonic and spurious readings are also at the FSU floor (about
  -61 dBm), so they too are bounds.
- The +-25 kHz window overlaps the 34 kHz signal itself (about -7 dBc) and is not an adjacent-channel figure.
- **What a cleaner reading needs:** less input attenuation (10 dB, with the mixer level checked first) or a notch. That is for a later round.

### Finding: the LO line rises near full scale

- With a CW at 0.98 FS envelope at (3,4) (-1.22 dBFS), the line at the LO frequency rises to -12 dBm at J2 (**-27 dBc**). At -3 dBFS it is
  -28.9 dBm (41.7 dBc).
- The correction c(g) does not follow this, because it is a constant per gain.
- **Recommendation for the TX build:** keep the stream peak at or below about -3 dBFS, or reach the same output with mixer code 5 at a
  lower stream level.
- Today's 64-QAM build has its peak about 7.3 dB above a -12 dBFS mean, so it is already below -3 dBFS.

## Not done in this round
- The TX/RX split measurement stays skipped (the cabling was not changed for it).
- No EVM reading from the FSU (no option K70). The error-vector figures come from the loop (H1).
