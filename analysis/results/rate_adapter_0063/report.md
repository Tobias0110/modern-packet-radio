# Rate adapters RX 192 -> 226.4 kS/s and TX 226.4 -> 192 kS/s: requirements derived and achieved (task 0063 item 3b)
Code `analysis/rate_adapter_0063.py` (run `python3 -m analysis.rate_adapter_0063 --jobs 4`, 25 s), numbers `results.json`, plot `response_and_psd.png`, test `tests/test_rate_adapter_0063.py`.
Reused: `sounder/frame_v1.py` build_burst (64-QAM 5/6, 28.3 ksym/s, 250 B and 1000 B), `analysis/synth_v1.py`, the v1 receiver `analysis/rx_v1.py` (unchanged), `modem/parallel.py` (`pmap`). Nothing in receiver, modem or waveform changed.

## Model
`scipy.signal.upfirdn` with the own prototype of `cpp-spike/src/tx_proxy.h` (namespace `rs`, read and checked: `h[i] = 2 fc sinc(2 fc n) kaiser(i, beta 9) L`, fc = 58 kHz / 54.336 MHz, gain L, N = 16 L).
* RX: L/M = 283/240, 4528 taps, cut-off 58 kHz (as in the spike).
* TX: L/M = 240/283, 3840 taps, **cut-off 58 kHz, beta 9, same rule** (middle of the transition 17/20 ... 96 kHz; for TX the 96 kHz of the output Nyquist is the first fold, content from 96 to 113.2 kHz of the 226.4 kS/s stream folds onto 79 ... 96 kHz).
Output is cut to exactly len * L/M (a rate error of the model would look like a sample-clock offset).

## Where aliases and images land (basis of the stopband numbers)
Output grids: RX 226.4 kS/s, TX 192 kS/s. The channel is +-17 kHz. Upsampling by L/M creates images of every input component f at k*f_in +- f. For the RX (f_in = 192 k) an image at 192 k + f folds on the output grid to |f - 34.4 kHz|: the **channel's own image** falls on 17.4 ... 51.4 kHz, i.e. it lands next to the channel (it is removed by the channel filter, not a problem), but **neighbour content at 17.4 ... 51.4 kHz (the 40 kHz neighbour!) folds into the channel**. For the TX (f_in = 226.4 k) the image of the channel at 226.4 k + f folds to 34.4 + f = 17.4 ... 51.4 kHz on the 192 kS/s grid: **it lands on the 40 kHz neighbour channel (23 ... 57 kHz)**. In both cases the filter must be down at the frequency bands m*226.4 kHz +- 17 kHz (m >= 1, RX and the TX channel image) and n*192 kHz +- 17 kHz (TX, any image that folds into the channel); "stopband worst" below is the maximum of |H| over these bands up to 27 MHz.

## Derivations
**1. Passband ripple.** Cap: 35-40 dB (`docs/hardware/bench-combiner-setup.md` line 111; ADR 0011: transmitter ceiling about 37 dB; measured noise-free v1 chain here: 36.1 dB payload SINR). Target: the two adapters together (RX at the receiver, TX at the transmitter) add an error floor at least 10 dB below the cap, 50 dB, so 53 dB each. A sinusoidal amplitude ripple of peak size d (linear) over the channel is an error of power d^2/2 relative to the signal if the equalizer did nothing: d <= sqrt(2) 10^(-53/20) = 0.0032 = 0.028 dB peak = **0.056 dB peak-to-peak**. This is conservative: the 15-tap T/2 equalizer (trained on 36-64 symbols) removes the smooth part of any ripple, so the requirement is the unequalised bound. Requirement: **<= 0.05 dB peak-to-peak over +-17 kHz**.
**2a. RX stopband.** Aliases into the channel come from neighbour content at 17.4 ... 51.4 kHz (see above). The neighbour excess a receiver tolerates (`docs/hardware/tx-spectrum.md`): 31 dB (64-QAM 5/6) to 49 dB (QPSK 1/2) today; 50-60 dB with a better synthesizer (S = 73-83 dB, same file). The alias of a neighbour D dB above the wanted signal, attenuated by A, must stay 10 dB below the wanted SINR threshold: A >= D + threshold + 10. Today: 31 + 21 + 10 = 62 dB and 49 + 3 + 10 = 62 dB; for the final hardware D = 60 dB at 64-QAM 5/6: 60 + 21 + 10 = **91 dB**. ADR 0005 and the field data carry no separate adjacent-channel level for the RX path (the only figures are those of `tx-spectrum.md` and `frontend-dynamic-range.md`: a neighbour at 80 kHz and -40 dBm costs 25-44 % even with 14 bits, i.e. already limited by its own skirt); this derivation is therefore based on the 60 dB tolerance target. **Assumption:** the SX1255 decimation filter has removed everything above +-96 kHz before the adapter (no energy to alias from there).
**2b. TX stopband.** The TX image lands on the 40 kHz neighbour channel at (nearly) full power. Requirement of `tx-spectrum.md` for the final hardware: every contribution about 3 dB better than S, S = 83 dB (60 dB tolerance): **-86 dBc in the neighbour channel** (the table there has no formal mask: the numbers are targets, the legal mask is a policy matter, `band-plan-note.md`). Adapter alone: A >= 86 dB. For comparison the waveform's own skirt with Kaiser 6 is -101 dBc and the Lime today -54 dBc.
**3. Group delay.** Linear-phase FIR, delay (N - 1) / 2 samples at 54.336 MS/s, constant (verified: tests). No requirement beyond "constant and counted": 41.7 / 35.3 us is 0.3 % of the 14 ms of D1.
**4. EVM floor.** Target >= 53 dB per adapter (2 x 53 -> 50 dB). 64-QAM 5/6 threshold 20.8 dB (ADR 0014 design value; measured PER 10 % / 1 %: 19.2 / 20.4 dB, `docs/test-plan.md` line 345).
**5. Spectrum.** Added product in the neighbour channels <= -86 dBc (2b).

## Table
| requirement | derived value | derivation (one line) | RX achieved | TX achieved | pass/fail |
|---|---|---|---|---|---|
| passband ripple +-17 kHz | <= 0.05 dB p-p | 53 dB floor per adapter, unequalised sinusoidal ripple d^2/2 | 0.0006 dB p-p | 0.0007 dB p-p | pass (70x)|
| stopband, bands that fold into / next to the channel | RX >= 91 dB, TX >= 86 dB | RX: D 60 + threshold 21 + 10; TX: S 83 + 3 | 107.2 dB (m*226.4 kHz +- 17 kHz, m >= 1) | 99.1 dB (n*192 kHz +- 17 kHz); 102.4 dB at 209.4 kHz and up | pass (16 / 13 dB) |
| stopband 96 ... 209 kHz (information) | none required (folds outside the channel) | alias lands 17 ... 113 kHz, channel filter removes it | about -89 dB (96 ... 172 kHz) | about -88 dB (100 ... 180 kHz); 68 dB at exactly 96 kHz | info |
| group delay | constant, counted in rx_latency_s / tx_latency_s and D1 | linear-phase FIR (N-1)/2 | 41.66 us = 7.998 samples at 192 k = 9.431 at 226.4 k | 35.33 us = 7.998 samples at 226.4 k = 6.783 at 192 k | pass (sum 77 us) |
| EVM floor per adapter | >= 53 dB SINR-equivalent | cap 40 dB - 10 dB, shared by 2 adapters | >= 93.6 dB (limited by the ideal reference; chain below) | >= 92.0 dB (same) | pass (>= 39 dB margin over the requirement) |
| EVM floor RX + TX in series | >= 50 dB | cap - 10 dB | 106.9 dB in +-17 kHz (104.6 dB in 34 kHz): about 110 dB per adapter | | pass |
| added TX out-of-band product at +-40 / 60 / 80 kHz | <= -86 dBc | S 83 + 3 | | -105.7 / -105.2 / -104.3 dBc (error against ideal resampler, floor of the measurement about -105); the output spectrum equals the ideal one (+-40 kHz: -93.6 vs -93.4 dBc, the burst's own skirt) | pass (19 dB) |
| margin to 64-QAM 5/6 threshold | adapters invisible at threshold | | 106.9 dB - 20.8 dB = 86 dB above the threshold; 67 dB above the 40 dB cap | | pass |

## EVM floors in detail
* Direct (noise-free, error against an ideal FFT resampler delayed by the group delay, best-fit complex gain): RX 93.6 dB, TX 92.0 dB (both limited by the FFT reference itself), **RX then TX chain 106.9 dB (+-17 kHz) / 104.6 dB (+-34 kHz)**, no ideal resampler involved. As SINR-equivalent this costs less than 0.0001 dB at the 36-40 dB ceiling.
* Through the real v1 receiver (`rx_v1.receive`, 2 x 250 B 64-QAM 5/6, noise-free): payload SINR ref 36.11, RX 36.14, TX 36.11, both 36.14 dB (36 dB is the receiver's and waveform's own ceiling). With noise (Es/N0 38 dB, same recording through all chains, 8 seeds x 2 bursts, all 32 bursts decode): mean paired change in payload SINR RX +0.002 +- 0.003, TX +0.003 +- 0.001, both +0.005 +- 0.002 dB (reference 34.0 dB): no change is measurable; a change below 0.01 dB at 34 dB means a floor above about 60 dB.

## Taps per phase (sweep, beta 9, cut-off 58 kHz, same rule)
| taps | ripple p-p RX / TX (dB) | stopband RX / TX worst (dB) | EVM in +-17 kHz RX / TX / both (dB) | verdict |
|---|---|---|---|---|
| 8 | 0.241 / 0.357 | 93.4 / 90.4 | 47.6 / 43.8 / 39.6 | fails ripple and EVM (both 39.6 dB = at the cap) |
| 12 | 0.009 / 0.060 | 98.9 / 96.7 | 85.5 / 62.3 / 62.0 | passes except TX ripple 0.060 vs 0.05 (marginal; EVM 62 dB passes) |
| **16** | 0.0006 / 0.0007 | 107.2 / 99.1 | 93.6 / 92.0 / 106.9 | passes everything |
| 20 | 0.0004 / 0.0006 | 109.2 / 100.8 | 99.0 / 95.1 / 103.2 | passes |
| 24 | 0.0002 / 0.0003 | 104.2 / 102.0 | 104.2 / 105.3 / 99.8 | passes |
| 32 | 0.0003 / 0.0002 | 106.8 / 104.3 | 101.4 / 104.0 / 110.9 | passes |
(EVM figures above about 92 dB are limited by the FFT reference and the burst edges, so they do not rank the long filters.) **16 taps per phase are enough and are the knee: 12 is the minimum that meets the EVM and stopband requirements (ripple of the TX marginal), 8 does not.** More taps gain nothing that matters. The binding limit of the design is Kaiser beta 9 (stopband about 89 dB beyond the first sidelobes at 96 ... 180 kHz, which is irrelevant for the channel); beta is not a free change here because the stopband that matters (>= 209 kHz, 99-107 dB) is already met.

## Caveats
* Stopband "worst" is a bound over all bands that can fold into the channel, not weighted by real spectra (the real spectrum at +-96 ... 113 kHz is empty), hence the PSD check.
* Fixed-point / float32 arithmetic of the C++ version is not modelled (float32 gives about 140 dB dynamic range, far below these numbers; the C++ agent should verify against this model).
* Only the 28.3 ksym/s bursts were run (the widest); the slower rates occupy less bandwidth and are easier.

## Note: cut-off of the C++ TX adapter (added on review)
The spike's TX adapter (`cpp-spike/src/tx_proxy.h` namespace `ra`, item 3a) uses a cut-off of 56.5 kHz, while this model uses 58 kHz for both directions. `metrics('tx', fc_hz=56.5e3)` gives a ripple of 0.0015 dB p-p, a worst stopband of 102.5 dB (107.5 dB from 209 kHz), 78.1 dB at 96 kHz and 93.5 dB at 113.2 kHz, and the same group delay. Both cut-offs pass every requirement in the table above.
