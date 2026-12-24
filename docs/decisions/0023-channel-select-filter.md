# 0023 Channel-select filter in front of the receiver
Status: accepted by the owner on 2026-10-28 ("good idea, seems to work well"), with one condition of the planning assistant: the regression check on all field recordings (task 0029) shows no loss before the filter is default-on in the field tools; `rx_v1` library default unchanged. Condition met on 2026-10-28 (task 0029): 26 field recordings of 2026-10-23 to 26, at most 1 payload burst lost per run, no best mode worse; `analysis.field_check` has the filter on by default (`--no-channel-filter`)

## Context
Task 0027 (`docs/test-plan.md`, section "Task 0027"): `rx_v1` has no channel filter in front of its burst detector. The power-edge detector (`rx_v1_sync.energy_steps`) sees +-28 kHz, so a CW, FM or AFSK signal 20-30 kHz from the centre, only 3-13 kHz outside our 34 kHz channel, hides the bursts at 10-30 dB above the wanted signal. At 50-60 kHz the truncated RRC matched filter limits 16/64-QAM at 28.3 k to 47-57 dB. Strong stations on neighbouring 2 m channels are common. The sample rate stays at 226.4 kS/s (CLAUDE.md).

## Decision
1. **Filter:** a real, linear-phase FIR low-pass at 226.4 kS/s (Kaiser window, 125 taps; `analysis.channel_filter.taps()`), flat to +-17 kHz (ripple 0.0055 dB), 69.5 dB stopband from +-25 kHz. It is applied centred, so there is no delay to compensate.
2. **Placement:** in front of the whole receiver (burst detector, preamble search, header and payload demodulation), after the impulse blanker's side-band detector, which needs the unfiltered side band (ADR 0022). The blanking itself is done before the filter as well.
3. **Field tools:** `analysis.field_check` has it on by default since task 0029 (`--no-channel-filter` off; payload / header OK and the best mode without it in the report, JSON and site card), like the blanker.

## Evidence
* CW from 25 kHz on: > 80 dB in all six test modes, against 0-30 dB today at 20-30 kHz. FM voice 34-52 dB at 25 kHz and 48-73 dB at 30 kHz; AFSK 1200 57-71 dB at 30 kHz.
* No loss on the wanted signal: the SNR at 10 % PER changes by -0.12 to +0.03 dB.
* Not helped: a v1 neighbour closer than about 30 kHz (it overlaps the channel), a v1 neighbour's own transmit skirt from 40 kHz on (41-70 dB), and ADC clipping. At TUNER 49.6 the dongle's headroom caps the selectivity at 27-57 dB above the wanted signal, depending on the mode. That cap is a gain-setting / front-end matter.

## Consequences and cost for the C++ port
* About 250 MAC per complex input sample (126 multiplications with the symmetry): 57 M MAC/s at 226.4 kS/s. That is about three times the blanker's estimate and still small against the equaliser.
* Test vectors: `sim/vectors/channel_filter/` with the taps as float64 and as text, an input with a 16-QAM burst plus a CW 30 kHz away at +40 dB, and the expected output (`tests/test_channel_filter.py`).
* Possible cheaper variant: a better band limit for the burst detector and the preamble search only. It gives most of the CW gain, but the 50-60 kHz limit of the demodulator stays.
* Open, not part of this ADR:
  * the transmit spectrum mask (the v1 neighbour skirt);
  * a gain strategy against strong neighbours (clipping at about -66 dBm at TUNER 49.6);
  * flagging ADC-overload events, as on 2026-10-26.

## Regression on real recordings (task 0029, 2026-10-28)
`analysis/filter_regression.py` (all windows of the 26 field recordings of 2026-10-23 to 26 longer than 30 s, on the sim box, 26 min): blanker + retry with and without the filter. 20 frame-v1 runs with payloads (D1 3 m and 30 m, A/B, Site A engine runs, Site C, drive tests): payload OK unchanged in 15 runs, +1 in 4 runs, -1 in one run (145252Z, 552 -> 551); header OK unchanged in 16 runs, +1 in two, +4 in 140231Z and -1 in 150221Z (541 -> 540); no best mode changed. HackRF run 201823Z: header OK 572 -> 655 (+83; no payloads in either case). v0 sounder and empty runs: no change. Results: `analysis/results/filter_regression_20261028/results.json`; `docs/test-plan.md`, section "Task 0029".
