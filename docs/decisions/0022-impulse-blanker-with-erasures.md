# 0022 Impulse blanker with erasure weighting in the receiver
Status: **accepted by the owner on 2026-10-27** (task 0024, 2026-10-26; layout at 226.4 kS/s from task 0025; the engine-off check passed on 2026-10-26, no false alarms)

## Context
Task 0023: the excess PER at the stationary field sites came from the car's ignition, which puts broadband impulses into the receiver (21.7 Hz at idle, up to about 75 Hz at 91 km/h, about 70 us each). A 70 us impulse wipes out about two symbols at 28.3 k and costs up to 16 % PER in modes that are error-free in AWGN. Mobile operation needs the engine running. Task 0024 built an offline prototype (`analysis/impulse_blanker.py`, `rx_v1.receive(erase=...)`) and tested it on all field recordings and in simulation with real impulse waveforms and synthetic interferers (`docs/test-plan.md`, section "Task 0024").

## Decision (proposed)
1. **Detector before decimation:** two side bands outside the channel, 40 us blocks, 12 dB over the 5 ms running median in both bands in the same block, pulse shape (also 12 dB over the 300 us before and after), broadband (the two excesses within 10 dB), occupied-band fallback (one band alone at 18 dB plus pulse shape; off with both occupied), duty-cycle limiter (no blanking in a 100 ms window that would be more than 10 % blanked), 40 us guard.
2. **Action: blank + erase.** Zero the samples in the windows and give the header and payload symbols within 2 symbols of a blanked sample no weight in the soft demapper (erasures for the Viterbi decoder). Blank alone is not used (it is worse than nothing at high SNR, 64-QAM).
3. On by default in the receiver. The parameters are not user settings.

## Evidence
* Real data: Site A 78 bursts recovered, 1 newly failed; best mode 26.9 to 31.4 kbps. Moving runs 16-49 recovered, at most 1 newly failed. Blanked at most 0.1 % of the samples (0.63 % in the worst 10 s).
* No events in the recordings without the car, including the own signal at 39 dB.
* Simulation: impulse losses removed up to 75 impulses/s. No blanking and no changed burst with v1 neighbours at +-40-60 kHz up to +30 dB, FM voice, AFSK, CW, or the own signal at 39 dB. The parameters are uncritical (threshold 9-15 dB, guard 20-80 us).

## Consequences and cost for the C++ port
* **Sample rate (owner's rule, 2026-10-26): no increase; the blanker works at the device rate of 226.4 kS/s** (task 0025, `docs/test-plan.md` section "Task 0025").
  * **Layout:** the channel stays at the offset used against the LO spike (+-75 kHz as in the recorder; +-50 kHz works as well). The detector uses **one side band of 12.5 kHz, 25-37.5 kHz from the channel edge on the side towards the receiver centre**. There is always room for it there: below 0.45 fs and 4 kHz away from the DC line.
  * **Real data:** this layout recovers 246 of the 252 bursts the 250 kS/s full-band prototype recovers (98 %), with 0-2 newly failed per run, no events on the engine-off runs, and no events with the own signal at 39 dB. The wider layouts lie in between (one 46 kHz band: 251; both bands at -50 kHz: 251).
  * **Narrow band:** 12.5 kHz x 40 us is about 0.5 independent samples per block. In noise alone the block power is close to exponential, so the false-alarm probability of the one-band rule (18 dB over the median plus the pulse shape) is below 1e-19 per block. The narrow band costs detections, not false alarms. A longer block (80 us) does not compensate: 230 recovered.
  * **In-channel retry, used together with the side band:** bursts whose payload fails are decoded once more with outlier symbols erased (`rx_v1` `inchannel="retry"`; a codeword is replaced only when its CRC-32 passes, so it cannot lose a burst). Alone it recovers 199 of the 252 (79 %) with no bandwidth at all. With the side band it gives 254. It also keeps working when a neighbour occupies the single side band: there the side-band detector switches itself off, as designed.
  * **Wider side bands or a higher rate are not needed.** The 250 kS/s and 1 MS/s variants are not adopted.
* **Computation per input sample:** one 65-tap complex FIR and block power (one side band); running medians over 5 ms and 300 us of the block powers (about 25 000 blocks per second per band).
* **Interfaces:** the detector passes a sample mask to the demodulator. The soft demapper takes a per-symbol weight (implemented as the noise variance, 1e6 for an erased symbol) for header and payload. Without detections the receiver is bit-exact as today.
* **Second-attempt decoding (in-channel retry):** costs one extra Viterbi pass for failed bursts only.
* **Revisit if** a real-data case shows false alarms. The engine-off runs of 2026-10-26 showed none: three at Site A, three at Site C, and two noise checks. Also revisit if a strong signal in the side band becomes common, since the single-band detector then switches off and only the in-channel retry remains.
