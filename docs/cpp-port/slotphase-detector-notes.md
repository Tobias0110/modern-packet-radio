# Slot-phase detectors for the SX1255 link: design and simulation (task 0066 item 4, no hardware)

Code: `sim/slotphase_check.py` (CLI, `--jobs`), tests `tests/test_slotphase_check.py` (6 pass), tables `analysis/results/slotphase_check_0066/results.json`. **Reused:** `modem/parallel.py`. **New:** the IQ-imbalance, LO-leakage/DC and slot-shift model (nothing of the kind exists in `sim/`, `analysis/`, `modem/`; `find_existing.py iq imbalance`: no hits). Everything here is simulation; no level of the real loopback tone is assumed.

## (a) The impairment, exact
Let x[n] = I[n] + jQ[n]. A one-word shift of the interleaved stream (`slot_shift(x, +1)`) gives the pairs (Q[n-1], I[n]), i.e. z[n] = Q[n-1] + j I[n] = j conj(I[n] + j Q[n-1]). With the delay operator d = z^-1 and I = (x + x*)/2, Q[n-1] = (x_d - x*_d)/2:

    z = j ( H_A conj(x) + H_B x ),   H_A = (1 + d)/2 (lowpass),  H_B = (1 - d)/2 (highpass)

So: mirror about the centre (conjugation), a rotation by 90 degrees (the factor j), and the one-sample delay of one component = half a sample of skew, which leaves part of the signal unmirrored. A tone e^{jwn}, w = 2 pi f/fs: main component at **-f** with gain |cos(w/2)|, residual at **+f** with gain |sin(w/2)|, so the image (residual) ratio is **tan^2(pi f/fs)**. At fs = 192 kS/s:

| f | main | residual | residual / main |
|---|---|---|---|
| 15 kHz | 0.970 | 0.243 | -12.0 dB |
| 17 kHz (half of 34 kHz) | 0.962 | 0.275 | -10.9 dB |
| **20 kHz (569 steps = 20 005 Hz: -9.38 dB)** | 0.947 | 0.321 | **-9.4 dB** |

For a modulated signal each spectral component gets this treatment: the spectrum is mirrored and a copy of it at -10.9 dB (band edge) to 0 dB-ish near DC sits unmirrored at the right place, an in-band distortion that no complex equaliser removes. (The k = -1 shift, pairs (Q[n], I[n+1]), gives the same magnitudes with the skew the other way; the TX side uses the same operator: the chip reads the words shifted.) Verified numerically to 1e-12 against the formula (`test_tone_mirror_and_residual`).
**Check against `i2s_duplex.cpp`:** a Python port of `mk_of`, `pat_marker` and the phase rule of `MarkerDec` (`phase = (slot mod 2 - c) mod 2`): the in-place pattern decodes as phase 0, the pattern after one stray word (as in `selftest_marker`, `shift = 1`) as phase 1, and the pairs the decoder sees for phase 1 are **exactly** `slot_shift(x, +1)` of the ideal pairs (I = channel 0 word, Q = channel 1 word). Phase 1 therefore is this impairment, nothing else.

## (b) Detector 1, RX absolute reference
TX LO offset by Delta = 20 005 Hz, zeros sent, RF loopback; leakage tone at +Delta in a correct RX, at -Delta (gain 0.947) plus the residual at +Delta (0.321) in a shifted RX. Decision: matched DFT at exactly +-Delta (not an FFT bin: 569 steps is not bin-centred), correct if |b(+)|^2 > |b(-)|^2, block mean subtracted first. Model: RX image rejection IRR (image of the tone at -Delta, amplitude 10^(-IRR/20), phase chosen worst case), white noise, RX DC offset.
**Tone-to-noise ratio (TNR):** tone power / noise power in 100 Hz of the 192 kS/s stream; C/N0 = TNR + 20 dB-Hz; per-sample noise variance = P_tone * 192000 / (100 * TNR). The bin SNR is TNR + 10 log10(N * 100 / 192000) = TNR - 2.7 dB (N = 1024), +3.3 (4096), +9.3 (16384).
The skew residual, not the chip's IRR, limits the decision: in a shifted RX the wrong bin is only 9.4 dB below the right one (in place: 24 to 40 dB), so IRR 24 / 30 / 40 dB changes the needed TNR by only 0.6 to 1 dB per step pair.
Error probability: closed form (Marcum Q, Stein's two-Rician formula, arguments nu / (sqrt 2 sigma_r)) for one coherent block; numerical integration of the non-central chi-square for K non-coherent blocks. Monte Carlo (200 000 trials, N = 1024, IRR 24, worst image phase, 3 jobs): analytic 9.98e-3 vs MC 9.98e-3 (1996 errors) at TNR 15.5 dB; analytic 1.003e-4 vs MC 1.3e-4 (26 errors, 20 expected) at 19.5 dB. Detector 2 the same (1.002e-2 vs 9.99e-3; 1.003e-4 vs 1.3e-4). The state "shifted" is the weak one (4e-2 vs 3e-3 at TNR 10 dB, N = 1024); an unequal threshold could balance them, not needed.

P_wrong (worse of the two states), **coherent N = 16384 (85.3 ms)**, rows TNR, columns IRR (RX only, detector 1 | TX + RX each, detector 2):

| TNR dB | det 1: 24 / 30 / 40 dB | det 2: 24 / 30 / 40 dB |
|---|---|---|
| -10 | 0.38 / 0.37 / 0.36 | 0.37 / 0.36 / 0.36 |
| -5 | 0.22 / 0.21 / 0.20 | 0.21 / 0.20 / 0.20 |
| 0 | 6.3e-2 / 5.1e-2 / 4.4e-2 | 6.0e-2 / 5.0e-2 / 4.3e-2 |
| 5 | 2.6e-3 / 1.3e-3 / 8.4e-4 | 2.4e-3 / 1.3e-3 / 8.3e-4 |
| 10 | 2.6e-7 / 3.6e-8 / 8.7e-9 | 2.1e-7 / 3.4e-8 / 8.5e-9 |
| 15 | 1.8e-19 / 3.9e-22 / 4.5e-24 | 1.0e-19 / 3.2e-22 / 4.3e-24 |
| 20 and up | < 1e-56 | < 1e-57 |

Short observation, **N = 1024 (5.3 ms)**, detector 1, IRR 24 dB: TNR -10 / -5 / 0 / 5 / 10 / 15 / 20 / 25 / 30 dB give 0.49 / 0.47 / 0.42 / 0.29 / 0.12 / 1.4e-2 / 3.7e-5 / 7.6e-13 / 1e-36. All cells (N 1024, 4096, 16384, both detectors, IRR 24/30/40) are in the JSON.

**TNR needed for P_wrong < 1e-6** (IRR 24 / 30 / 40 dB):

| observation | time | det 1 | det 2 |
|---|---|---|---|
| coherent N = 1024 | 5.3 ms | 21.6 / 21.0 / 20.6 | 21.6 / 21.0 / 20.6 |
| coherent N = 4096 | 21.3 ms | 15.6 / 15.0 / 14.6 | 15.5 / 15.0 / 14.6 |
| **coherent N = 16384** | **85.3 ms** | **9.6 / 9.0 / 8.6** | **9.5 / 9.0 / 8.6** |
| 16 x 1024 non-coherent | 85.3 ms | 10.4 / 9.9 / 9.6 | 10.2 / 9.8 / 9.6 |
| 4 x 4096 non-coherent | 85.3 ms | 9.8 / 9.2 / 8.9 | 9.7 / 9.2 / 8.8 |

Each doubling of the coherent length buys 3 dB, each 4x costs the same 6 dB less TNR needed; non-coherent averaging is about 0.8 dB worse than coherent for the same time but does not need a stable phase between the two PLLs.
**DC offset (RX, detector 1) and the leakage interferer (detector 2):** a tone at 0 Hz is 20 kHz from the bins; the rectangular-window leakage into a bin is at most 1/(N sin(pi Delta/fs)) = -50 dB (N = 1024), -62 (4096), -74 (16384) of the DC amplitude: a DC of +40 dBc leaks 0.32 of the tone amplitude into a bin at N = 1024 (JSON `dc_effect`), so it must be removed: subtracting the block mean removes it exactly (the bins then equal the DC-free case in the noise-free simulation). With the mean removed a DC of any level is harmless as long as the ADC does not clip. A leakage tone at an offset instead of DC (TX LO offset in detector 2) needs a notch or the same projection at that frequency.
**Recommendation:** detector 1 and 2: coherent N = 16384 (85.3 ms), mean removed, matched DFT at +-Delta (resp. +-f0), no absolute threshold for the decision itself (bin comparison); needs TNR >= 9.6 dB (C/N0 >= 29.6 dB-Hz) at IRR 24 dB for P_wrong < 1e-6 (add a margin of 3 dB for the unknown). Add an "undecided" rule: the larger bin must exceed a noise estimate (mean power of eight bins near +-30 kHz) by 10 dB, otherwise report "no tone" instead of a coin toss (no tone gives 50 % wrong). Two independent observations agreeing before a correction is applied (probabilities multiply). If the PLL phase noise spoils the coherence over 85 ms (unknown), use 16 x 1024 non-coherent (+0.8 dB).

## (c) Detector 2, TX phase with RX known
Known tone at +f0 (take f0 = 20 kHz) from the H3 through TX, RF loopback, TX LO = RX LO. A TX shift mirrors it to -f0 with the same residual (gains as in the table of (a)); TX and RX image rejection both act (worst case phases aligned, so the image amplitude is 2 x 10^(-IRR/20), included in the table columns as "each"); leakage at 0 Hz is the interferer discussed above. The RX stream must be known to be in place (after detector 1 or the pattern check).

## (d) Detector 3, the chip's digital loopback
If the digital loopback works at I2S level (unproven, `sx1255-loopback-notes.md` (a); sxxcvr: "did not seem to work"), the known marker pattern of the spike (`MarkerDec`) shows the combined TX x RX phase directly: first marker slot after one frame (5.2 us), pipeline latency one period (128 frames = 0.67 ms), robust steady-state vote over 8192 slots = 21 ms. No table needed (no noise, bit-exact). It measures TX and RX together (like the wired loopback), not each alone.

## (e) Monitor in operation: own bursts
With S the shift operator: S(S(x))[n] = I[n-1] + j Q[n-1] = x[n-1], exactly. **Both shifted** (TX and RX) therefore cancels: a pure one-sample delay, but only if nothing complex sits between the two shifts. With a complex gain e^(j theta) between (the unknown RF/LO phase of own bursts), S(g S(x)) = H_A (g* (H_A x + H_B x*)) - H_B (g (H_A x* + H_B x)), so a mirrored term (g* - g) H_A H_B x* = -2j sin(theta) H_A H_B x* appears, amplitude sin(theta) sin(w): the two half-sample skews do not cancel unless theta is 0 or 180 degrees. Simulated 64-QAM, RRC alpha 0.2, 28.3 ksym/s, fs = 192 kS/s, EVM after one complex gain and best timing (no equaliser):

| theta | 0 | 15 | 30 | 45 | 60 | 90 | 120 | 165 | 180 |
|---|---|---|---|---|---|---|---|---|---|
| EVM dB | -57.5 | -24.7 | -19.1 | -16.0 | -14.1 | -12.7 | -14.0 | -24.7 | -57.5 |

-57.5 dB is the floor of the test pulse (also without any shift). RMS over uniform theta: -16.2 dB; 64-QAM needs about -25 dB, so double-shifted own bursts decode only within about +-15 degrees of 0 / 180 (fs = 226.4 kS/s gives numbers 1.5 dB better, but the shift happens at 192 kS/s). **Only one shifted:** mirrored spectrum, EVM >> 0 dB, the decode fails. So an own-burst decode is a weak monitor: success = states 00, or 11 with theta near 0 / 180; failure = 01, 10, or 11 with a bad theta. It cannot tell 00 from a lucky 11. Trigger: **N consecutive own-burst failures (suggest N = 3, with the burst known to be transmitted and the RX not blanked) schedule detector 1 and 2 at the next idle time**; do not correct blindly from the failure alone. Impact on goodput: none (idle-time check only).

## (f) Cost
FFT cost 5 N log2 N flop at the PFFFT rates of `performance-budget.md` (814 Mflop/s scalar, 868 NEON, H3, 1024 points; assumed equal for the other sizes): N = 1024: 51 kflop = 63 / 59 us; 4096: 246 kflop = 302 / 283 us; 16384: 1.15 Mflop = 1.41 / 1.32 ms; 16 x 1024: 1.0 ms. The matched DFT at two frequencies (complex input, about 16 N flop, mean removal 2 N) is cheaper: 16384 points 0.30 Mflop = 0.4 ms scalar. The time is the capture: 5.3 / 21.3 / 85.3 ms plus settling of the TX PLL (unknown, see (g)). Memory 128 kB for 16384 complex float samples. The check runs once per start and after a stream restart in the idle search, never in a burst; against the idle search (0.46 core) it is a one-off of about 1 to 2 ms CPU.

## (g) Unknown until the chip is on the bench
- Level of the leakage tone at Delta in the RX (TNR), with RF loopback and TX zeros; whether TX zeros give a leakage tone at all; DC offset level; whether the ADC clips.
- Whether the two PLLs 20 kHz apart pull each other (the datasheet does not say) and their relative phase noise over 85 ms (decides coherent vs non-coherent).
- TX/RX PLL settling after programming the offset; TX pin emission control during the RF loopback.
- Real image rejection (24 to 30 dB is derived from the mismatch specs), and whether imbalance is constant over the 40 kHz.
- Whether the digital loopback works at I2S level in mode B2.
- Whether the chip-side slot state (RX and TX alone) can differ from the H3 side; the phase theta between TX and RX for own bursts (decides (e)).
- The recommendation of 3 dB margin and N = 3 failures are assumptions.
