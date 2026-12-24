# Task 0098 G: one fixed TX scale. Status: STOPPED after the measurement (premise of the equal mean does not hold)

## 1. What `scale_to_headroom` does today (confirmed)
`TxPath::scale_to_headroom` (`cpp/src/transceiver/tx_path.cpp`) is called after the TX rate adapter in `build_device` (data, job, exchange) and in the ACK path.
With `peak_limit_fs > 0` it measures the burst's own peak per component and multiplies the whole burst by `peak_limit_fs * (1 - 1e-6) / peak`:
every burst, whatever its mode, gets the SAME peak (e = min(tx_peak_limit, 0.98 - |c_I|, 0.98 - |c_Q|)) and therefore a mean power that follows the mode's
peak-to-mean ratio (4-QAM 5.8 dB, 16-QAM 7.4 dB, 64-QAM 8.2 dB at the burst level). `peak_limit_fs` is 0 (off, bit-identical) when c = 0 and
`tx_peak_limit` = 0.98 (`tx_effective_peak`). Counter `bursts_scaled`. This confirms review package 0097 E.7.

## 2. Measurement (tool `cpp/tools/tx_scale_levels.cpp`, committed)
`tx_scale_levels --bursts N [--size B] --json`: BurstBuilder + `burst_render_defaults()` + TxRateAdapter at device rate 150000, no scaling; modes 0..10 x rate 0..2
(payload sizes 1 / 60 / 400 / 1500 bytes cycled, random content), header-only bursts (ACK type with random bitmap / data type, random seq / dest / sinr).
Raw output: `g_tx_scale_levels_16.txt` (16 bursts per row), `g_tx_scale_levels_1500.txt` (12 bursts of 1500 bytes per row).

Worst peak per component at unit scale (16 bursts per row): **0.4699** (mode 9, rate 1/2).

| kind | peak max per component | max peak-to-mean (corner, dB) | mean power at unit scale (dB re FS^2, 16 bursts of mixed sizes) |
|---|---|---|---|
| modes 0-3 | 0.3416 | 5.83-5.92 | -12.12 .. -12.13 |
| modes 4-7 | 0.4189-0.4216 | 7.36-7.55 | -12.01 .. -12.04 |
| modes 8, 9, 10 | 0.4623 / 0.4699 / 0.4653 | 8.20-8.25 | -11.99 .. -12.01 |
| header-only (ACK, probe) | 0.3330 | 5.77 | -12.30 |

## 3. The premise "mean power already equal within 0.1 dB" is FALSE (measured; no compensation invented, work stopped here)
Mean power at unit scale, 1500-byte payloads (long bursts, little statistical noise; `g_tx_scale_levels_1500.txt`):

| kind | mean dB | difference to modes 0-3 |
|---|---|---|
| modes 0-3 (4-QAM), rates 0/1/2 | -12.060 .. -12.046 | 0 |
| modes 4-7 (16-QAM) | -11.92 .. -11.84 | +0.15 .. +0.21 dB |
| modes 8-10 (64-QAM) | -11.85 .. -11.71 | +0.20 .. +0.34 dB |
| header-only (ACK, probe) | -12.296 | -0.24 dB |

So the builder's natural levels differ by about 0.35 dB over the payload modes (and 0.58 dB from the 64-QAM mode at rate 2 to a header-only burst); the rate index
adds up to 0.1 dB within a mode. The spread depends on the payload size too (1500 bytes: modes 0-3 -12.05 dB; 200 bytes: -12.10 dB, because the header and
preamble segment, at -12.30 dB, weighs more in a short burst). The 0.1 dB test the task asks for therefore cannot pass with one constant scale; the cause is
the builder's normalisation ("equal mean power per segment", `burst_stages.h segment_amplitude`) which equalises the constellation power in theory but the
bursts differ in the share of pilots / training / header and in the higher-order constellations' realised mean (not analysed further: out of scope).
Whether the owner's "mean power equal in every mode" means (a) the constellation / payload-segment power (then the stated 0.35 dB differences are a builder
normalisation issue to fix in the builder, which changes every burst and the shared test vectors), (b) the mean over the burst as built (then a per-mode correction of
up to 0.35 dB, which would not be one scale), or (c) within about 0.35 dB (then the test tolerance is 0.4 dB) is a decision for the owner / Matthias.

## 4. Level change if the per-burst peak normalisation is replaced by one scale s = e / 0.4699 (peak of the worst mode at e)
New level of a mode relative to its old level (old: each burst's own peak at e): 20 log10(peak of the mode / 0.4699), worst case over the vector set (the median burst
of the mode gains/loses about 0.2-0.4 dB more because the old normalisation also levelled the burst-to-burst peak spread of 0.3-0.5 dB):

| kind | worst-case change | change at the median peak of the mode |
|---|---|---|
| modes 0-3 | -2.77 dB | -2.90 .. -2.99 dB |
| modes 4-7 | -0.94 .. -1.00 dB | -1.18 .. -1.34 dB |
| mode 8 / 9 / 10 | -0.14 / 0.00 / -0.09 dB | -0.58 / -0.88 / -0.76 dB |
| header-only (ACK, probe) | -2.99 dB | -2.99 dB |

At the same e the 64-QAM modes keep their level, the lower modes and the ACK drop (they had been boosted to the same peak). Mean level of the transmitted modes
after the change (unit mean -12.05 .. -11.78 dB + 20 log10 s): spread 0.3 dB for payload modes, ACK 0.25-0.5 dB below.
Clipping probability: at s from the worst measured peak (0.4699 of 16 x 33 bursts) no sample of the vector set exceeds the limit by construction; the sample peaks of
mode 8-10 bursts vary between 0.44 and 0.47 (median 0.43-0.45), the distribution has no tail beyond the measured maximum in 16 bursts per row; the I/O side counts
(`io_tx_clipped`) and clamps, so the residual risk of a rarer, higher peak is a counted clip of one sample, not a wrap. A margin (the constant worst peak
rounded up by 2 %) would cost 0.17 dB.

## 5. What was NOT done and why
Per the task's own instruction (equal-mean premise false: report the per-mode dB and stop) tx_peak_limit / scale_to_headroom are still in the tree, no scale
configuration was added and no test was written. Open for the lead / owner: which meaning of "equal mean" (section 3); then the change is small: a
`tx_scale` configuration value in `TxPathConfig`, derived `s = (0.98 - max|c|) * (1 - 1e-6) / WORST_PEAK_UNIT` (WORST_PEAK_UNIT = 0.47 at device rate 150000, to be
re-measured per device rate with this tool), off when c = 0 and no scale is given, `tx_peak_limit` / `--tx-peak-limit` / the kwarg removed.
