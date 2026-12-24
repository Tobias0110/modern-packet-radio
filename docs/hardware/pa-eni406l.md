# ENI 406L power amplifier: gain, distortion, harmonics, operating table (task 0055, 2026-11-05)

Status: measured on the conducted bench (no antenna, no switch). Script `bench/pa_eni406l.py`, results `bench/results/pa_eni406l_20261105/`
(summaries; raw recordings in `recordings/pa_eni406l_20261105/`, not committed). Absolute levels: +-1.5 dB (nominal attenuator values, no
measured chain; low-pass loss unknown, taken as 0 dB; Lime levels from `bench/operating_point_direct.json`, 2026-10-31).

**Scale (task 0058, 2026-11-07): the true scale is the main one.** Sections 2, 3 and 3b below keep the values as measured on the nominal 28 dB chain (column "nominal"; the result files use it); the summary table here, section 4 and `bench/amplifier_path.json` are in true dBm. **Calibration (task 0057 item 1 b, 2026-11-06): the nominal levels are 1.7 dB too high.** The real loss of
low-pass + attenuators + cables at 144.925 MHz is **26.34 dB** (CW at Lime gain 40 / 50 / 56: 26.41 / 26.49 / 26.12 dB; Lime level from the
direct table), not the nominal 28 dB used as the FSU offset. True output = value below - 1.66 dB; uncertainty now about +-0.5 dB (spread
0.4 dB, Lime table, FSU). The low-pass loss cannot be separated from the attenuators with this point. The operating points (Lime gain and
digital level) and every relative result (SINR loss, adjacent channels in dBc, compression) are unchanged; only the dBm labels move:

| quantity | as written below (nominal 28 dB) | true |
|---|---|---|
| small-signal gain | 39.3 dB | **37.6 dB** |
| gain at the operating point (Lime gain 44) | 38.9 dB | 37.2 dB |
| output 1 dB compression (CW) | +33.2 dBm | **+31.5 dBm (1.4 W)** |
| recommended maximum, all modes (Lime gain 44, -12 dBFS) | +24.5 dBm | **+22.8 dBm (0.19 W)** |
| QPSK only (Lime gain 44, -10 dBFS) | +26.5 dBm | +24.8 dBm (0.30 W) |
| 2nd harmonic at the recommended maximum | about -22.5 dBm | about -24 dBm (margin about 11 dB; 290 MHz chain loss assumed equal) |
| decoding limit 64-QAM 5/6 / 16-QAM 3/4 / QPSK saturation | +31.5 / +34 / +35.4 dBm | +29.8 / +32.3 / +33.7 dBm (2.3 W) |

`bench/amplifier_path.json` was rescaled on 2026-11-07 (owner): gain 37.2 dB, caps **+22.8 / +24.8 dBm**, +-0.5 dB; `--power-dbm 22.8`
selects exactly the drive that `--power-dbm 24.5` selected before (Lime gain 44 at -12 dBFS; tested). The harmonic and pedestal margins
stay as measured (nominal scale); they are not re-derived on the true scale.

Reused: `bench/fsu.py` (FSU setup, band power), `bench/spurious.py` (segments, spur finder, carrier-skirt rule, EN 301 783 limits),
`bench/operating_point.py` (direct-chain Lime table), `sounder.lime.LimeTx` (lowest gain first, mute), `sounder.pulse` / `sounder.frame_v1`
(CW, sounder and v1 burst waveforms), `sounder.loopback --no-switch` (TX + Lime RX, as on the C4 bench), `analysis.rx_v1` (decode, SINR).

## 1. The amplifier (datasheet, `docs/manuals/ENI-406L-manual-ocr.md`, transcribed from the scan; the manual itself stays local)

| Item | Value |
|---|---|
| Frequency range | 150 kHz - 250 MHz (144.925 MHz inside) |
| Rated output | 5 W CW **and PEP** "at rated distortion" (harmonics typically -25 dBc at 5 W, -30 dBc at 4 W) |
| Gain | 40 dB nominal, +-1.5 dB over the band; class A |
| Input | -3 dBm for full power; never above 1 V RMS (+13 dBm) / 1.4 V peak; survives +16 dB overdrive into any load |
| Other | IP3 +47 dBm, NF < 10 dB, input VSWR < 1.5, output VSWR < 2; BNC; fan with filter, thermostat; output at DC ground |
| Owner (2026-11-05) | set to 230 V, used before and works; fan runs, filter clean |

Bench elements (owner): 2 m low-pass, 50 W (cut-off and loss unknown) -> 6 dB 12 W -> 6 dB 12 W -> 10 dB 10 W -> 1 W pads (6 dB to the FSU = 28 dB;
66 dB to the Lime RX = 88 dB). At the highest step (+35 dBm peak) the first pad sees 3.2 W, the 10 W pad 0.2 W, the 1 W pads 20 mW: all
ratings kept.

## 2. Test 2: gain, compression, waveform, spurious (Lime TX -> Homemade1 -> PA -> low-pass -> 28 dB -> FSU)

* **Idle (Lime not opened):** no oscillation (largest line above 1 MHz -48.6 dBm at the PA output in 100 kHz = FSU floor); output noise
  -124.5 dBm/Hz (-74.5 dBm in 100 kHz), consistent with 40 dB gain and NF about 10 dB.
* **CW, gain and compression** (tone at fc + 10 kHz, digital level ladder at a fixed Lime gain): small-signal gain **39.3 dB** (39.2-39.7 dB
  depending on the Lime table row); **output 1 dB compression +33.2 dBm (2.1 W) CW** at -5.1 dBm input. Same output compression curve at Lime
  gain 50 and 56, so it is the amplifier. The 5 W rating is not a 1 dB compression point.
  * **Stop-rule incident:** the first CW ladder took its small-signal gain from its first three steps, which the Lime's LO residual (+9 to
    +2 dBc at -60..-54 dBFS) had falsified; the 1 dB compression stop did not fire and the ladder went to 1.6 dB compression at +34.0 dBm
    (2.5 W) CW, below the +35 dBm stop and inside the ratings. Fixed the same day (reference = largest gain of the clean steps); the repeat
    stopped at 1.2 dB.
* **v1 waveform, adjacent channels** (34 kHz at +-40 / +-80 kHz, 1 kHz RBW). With the Lime near its normal digital level (gain 44,
  -21..-9 dBFS) the amplifier adds nothing measurable up to about +23 dBm mean (+-40 kHz -50 to -52 dBc = the Lime's own floor); above:

  | mean output | 64-QAM +-40 kHz | QPSK +-40 kHz | +-80 kHz (both) |
  |---|---|---|---|
  | +23 dBm | -50.5 dBc | -52 dBc | -57 dBc |
  | +24.3 / +25.6 dBm | -49.8 / -48.6 dBc | | -58 dBc |
  | +26.4 / +26.6 dBm | -45.8 dBc | -49.1 dBc | -58 dBc |
  | +27.3 dBm | -43.1 dBc | -46.2 dBc | -58 dBc |
  | +28.2 / +29.0 dBm (QPSK) | | -43.8 / -40.6 dBc | -58 dBc |

  At a high Lime gain with a low digital level (gain 56, -40..-20 dBFS) the adjacent channels sit at a fixed -21 dBm in 34 kHz: the Lime's own
  noise floor times 40 dB. **Drive the amplifier with a moderate Lime gain and the digital level near -12 dBFS, not with a high Lime gain.**
* **Spurious emissions** (task 0005 method, `bench.spurious` segments and spur finder, 64-QAM, Lime gain 44; limit EN 301 783 Table 6:
  -13 dBm above 30 MHz; uncertainty 4 dB; each sweep its own on-period of at most 30 s):

  | mean output | 2 f (289.85 MHz) | 3 f-7 f | pedestal 143-146.5 MHz outside +-242.5 kHz (100 kHz) | worst margin |
  |---|---|---|---|---|
  | +15.3 dBm | -40.8 dBm (-56 dBc) | below the FSU floor (-46.5 dBm): margin >= 33 dB | -33.3 dBm | 20.3 dB (pedestal) |
  | +21.2 dBm | -29.6 dBm (-51 dBc) | idem | -34.0 dBm | 16.6 dB (2 f) |
  | +26.6 dBm | **-18.2 dBm (-45 dBc)** | idem | -34.2 dBm | **5.2 dB (2 f)** |

  The 2nd harmonic grows 2 dB per dB and is the limit; the Lime's 3 f_LO / 5 f_LO copies (434.8 / 724.6 MHz) are below the floor. The
  pedestal is constant with drive (the Lime's noise at gain 44 times 40 dB; at +-1 MHz -36 dBm/100 kHz). Close to the carrier (42.5-242.5 kHz)
  the 100 kHz RBW shows the carrier's skirt (the rule of `bench.spurious`); there the 1 kHz-RBW readings apply (+-80 kHz: -58 dBc).

## 3. Test 1: decoding against drive (Lime TX -> Homemade1 -> PA -> low-pass -> 88 dB -> Lime RX, RX gain 40)

v1 bursts at 28.3 ksym/s, 250 B, gap 300 ms (duty <= 22 %), 26 s per step and 30 s pause; 64-QAM 3/4 and 5/6 in a second run (12 s per step,
34 bursts each). Payload SINR (data-aided, = -EVM) against the linear region (the largest value at +20..+22 dBm mean; 34.9-37.6 dB, the bench
ceiling as on the C4 bench). Below +17 dBm the SINR is lower because of the Lime RX noise, not the amplifier. The Lime also hears itself on its
board about 17 dB below the amplified signal (clean copy), which slightly dilutes the measured distortion.

| mean output (64-QAM peak) | QPSK (4 modes) | 16-QAM (4 modes) | 64-QAM 2/3, 3/4, 5/6 | payload CRC |
|---|---|---|---|---|
| +21.9 dBm (29.2) | 0.0 to -0.3 dB | 0.0 to -0.2 dB | -0.2 / -0.1 / -0.3 dB | all |
| +24.5 dBm (31.8) | -0.1 to -0.3 dB | -0.2 to -0.7 dB | -0.6 / -0.6 / -0.6 dB | all |
| +25.5 dBm (32.8) | -0.3 to -0.4 dB | -0.4 to -0.8 dB | -1.1 / -1.0 / -1.1 dB | all |
| +26.5 dBm (33.8) | -0.3 to -0.4 dB | -1.2 to -1.4 dB | -1.9 / -2.0 / -1.9 dB | all |
| +27.5 dBm (34.8) | -0.8 to -1.0 dB | -2.2 to -2.6 dB | -3.2 / -3.3 / -3.4 dB | all |

No payload failed at any step (the highest step is the +35 dBm peak limit, so the level where payloads start to fail was not reached; at the
bench SINR of 35 dB the distortion is far above the thresholds of 4-21 dB). What it costs at a threshold: at +27.5 dBm the distortion alone is
about 34 dB SINR for 64-QAM 5/6, which raises its 21 dB threshold by about 0.2 dB; at +24.5 dBm by less than 0.1 dB.

**Highest output with at most 0.5 dB SINR loss:** 64-QAM about **+24 dBm mean** (0.25 W, peak +31.3 dBm); 16-QAM about +24.5 dBm (0.28 W);
QPSK about **+26.5 dBm** (0.45 W, peak +31.7 dBm). (Nominal scale; true: about +22.3 / +22.8 / +24.8 dBm.)

## 3b. Where decoding fails (owner request 2026-11-06: harmonics and adjacent channels ignored)

Same bench as test 1. QPSK 1/2, 16-QAM 3/4 and 64-QAM 5/6, 12 s per step (29 / 33 / 34 bursts), 1 dB steps of amplifier input from -10.5 to
+2.5 dBm mean (10 dB below the +13 dBm rating; the +35 dBm peak stop of task 0055 was lifted by the owner; the amplifier saturates near 5 W and is
rated for overdrive). Lime gain 48-58 with the digital level at -9 to -13 dBFS. "Real mean" is the Lime RX level referred to the first step
(+28.4 dBm, nearly linear), so it shows the compression; +-1.5 dB absolute. Result `bench/results/pa_eni406l_20261105/decode_limit_000051.json`.

| input (mean) | real mean output | QPSK 1/2 | 16-QAM 3/4 | 64-QAM 5/6 |
|---|---|---|---|---|
| -10.5 dBm | +28.4 dBm | 28/28, 35.4 dB | 33/33, 31.1 dB | 34/34, 29.2 dB |
| -7.5 dBm | +31.0 dBm | 28/28, 30.2 dB | 33/33, 25.1 dB | **34/34, 23.4 dB** |
| -6.5 dBm | +31.7 dBm | 28/28, 28.2 dB | 33/33, 23.0 dB | **19/34**, 21.6 dB |
| -5.5 dBm | +32.4 dBm | 28/28, 26.7 dB | 33/33, 21.3 dB | **0/34** |
| -1.5 dBm | +33.9 dBm | 28/28, 21.6 dB | **33/33**, 15.4 dB | 0/34 |
| -0.5 dBm | +34.0 dBm | 28/28, 21.1 dB | **30/33**, 14.7 dB | 0/34 |
| +0.5 dBm | +34.6 dBm | 28/28, 17.7 dB | 22/33, 13.5 dB | 0/34 |
| +2.5 dBm | +35.4 dBm (about 3.5 W, saturation) | **28/28**, 18.4 dB | 15/33, 13.1 dB | 0/34 |

(QPSK 1/2: the 29th burst of every recording is cut by the end of the 12 s recording, header decoded, payload incomplete; it is not counted.)

* **64-QAM 5/6 fails at about +31.5 dBm mean** (about 1.4 W; input -7 dBm, 2 dB below the CW 1 dB compression point).
* **16-QAM 3/4 fails from about +34 dBm mean** (2.5 W; input about 0 dBm).
* **QPSK 1/2 does not fail up to saturation** (+35.4 dBm mean, 3.5 W; SINR still 18 dB against a threshold of about 4 dB).
* At these levels the spectrum is far outside what is allowed on air: the 2nd harmonic grows 2 dB per dB (about -9 dBm at +31 dBm mean by
  extrapolation, against -13 dBm), and +-40 kHz is -43 dBc already at +27.3 dBm mean. Above Lime gain 52 the Lime's own output (up to +3 dBm)
  may add distortion too. These numbers are the decoding limit for a better filter, not operating points.

## 4. Operating table (true dBm at the amplifier output after the low-pass; +-0.5 dB; nominal value of task 0055 in brackets)

Mean = Lime power at the Homemade1 output (direct table, -12 dBFS) + 37.2 dB (amplifier gain at Lime gain 44, true). Peak = mean + 5.2 /
6.8 / 7.3 dB (QPSK / 16-QAM / 64-QAM). `sounder.tx --path amplifier --power-dbm X` picks these settings itself.

| Lime TX gain | level | mean output | peak 64-QAM | use |
|---|---|---|---|---|
| 30 | -12 dBFS | +8.7 dBm (10.4) | +16.0 dBm | |
| 34 | -12 dBFS | +12.7 dBm (14.4) | +20.0 dBm | |
| 38 | -12 dBFS | +16.5 dBm (18.2) | +23.8 dBm | |
| 40 | -12 dBFS | +18.4 dBm (20.1) | +25.7 dBm | all modes, full spectral margin |
| 42 | -12 dBFS | +20.2 dBm (21.9) | +27.5 dBm | all modes; 2 f margin about 15 dB (as measured) |
| **44** | **-12 dBFS** | **+22.8 dBm (24.5), 0.19 W** | +30.1 dBm | **cap, all modes** (64-QAM -0.6 dB SINR, +-40 kHz -50 dBc, 2 f margin about 9.5 dB as measured) |
| 48 | -13.8 dBFS | +24.8 dBm (26.5), 0.30 W | | **cap, QPSK only** (-0.4 dB); 2 f margin about 5.5 dB as measured (1.5 dB after the 4 dB uncertainty) |
| 44 | -9 dBFS | +25.8 dBm (27.5) | +33.1 dBm | do not use (64-QAM -3.3 dB, +-40 kHz -43 dBc, 2 f margin < 5 dB) |

Against the direct path (-10 dBm at the antenna port, ADR 0013) the cap is about **+32.8 dB** more power.

## 5. Verdict on the 2 m low-pass filter

Sufficient for an antenna **up to +22.8 dBm mean true (+24.5 nominal; Lime gain 44 at -12 dBFS)** in all modes: worst emission the 2nd harmonic at about
-22.5 dBm (margin about 9.5 dB, 5.5 dB after the measurement uncertainty), pedestal margin 21 dB, 3 f-7 f below the floor (>= 33 dB margin,
70 cm copies included). Up to +24.8 dBm true (QPSK; +26.5 nominal) it is only just sufficient (2 f margin 5.2 dB, 1.2 dB after the uncertainty). For more power a
better 2nd-harmonic rejection is needed (a low-pass with a steeper skirt at 290 MHz or a band-pass after the amplifier); the amplifier's own 2nd
harmonic, not the Lime's mixer products, is the limit.

## 6. What the owner must not do

* No use without the low-pass on the amplifier output; never connect the amplifier output to the Lime RX, the FSU or the bench switch directly.
* Input never above +13 dBm; keep it at or below -14 dBm mean (Lime gain 44 at -12 dBFS, or the same Lime power): above, the waveform compresses.
* Do not drive with a high Lime gain and a low digital level (the Lime's noise floor comes out 40 dB higher).
* Mute the Lime (lowest gain, port NONE) before switching the amplifier on or off: a configured, idle Lime emits its LO (-16.5 dBm at gain 30),
  which the amplifier raises by 40 dB.
* **On air:** only with `sounder.tx --path amplifier` (ADR 0028, owner 2026-11-06): true power at the amplifier output, capped at +22.8 dBm
  mean (+24.8 dBm QPSK only) from `bench/amplifier_path.json`; owner flag `amplifier_path_confirmed`, never together with
  `direct_antenna_path_confirmed` (with the amplifier cabled, `--path direct` would overdrive it).

## 7. Checks of task 0057 and open points

* **Amplifier output around the stream (0057 item 1 a, `bench/results/pa_eni406l_20261106/mutecheck*.json/png`; zero span at fc, RBW
  100 kHz, positive peak; levels on the nominal scale, true about 1.7 dB lower):** Lime closed -34.8 dBm (= the FSU floor, -39 dBm
  median); Lime opened at the lowest gain -35.5 dBm; `configure` at the lowest gain -31.3 dBm (brief); muted -35.9 dBm; `sounder.tx --path
  amplifier` (real tool, owner flag replaced in the subprocess only, nothing radiated): before the first burst at most -31.3 dBm, between
  bursts -16 to -18 dBm (the Lime's LO residual at the channel centre, 40 dB below the bursts, in-channel), after the last burst the same
  -16.5 dBm for about 0.27 s (buffer play-out), then the floor; after Ctrl-C (SIGINT) -14.6 dBm for about 0.5 s, then the floor. **Nothing
  above -13 dBm outside the bursts; no unmodulated carrier at any edge.** The first on-air run is not blocked by this check.
* **Thermal (0057 item 1 c):** about 10 minutes at the recommended maximum (Lime gain 44, -12 dBFS, v1 ladder, gap 300 ms, duty <= 22 %):
  burst level at fc within -0.24 / +0.05 dB, 2nd harmonic -22.4 to -23.6 dBm (never above the start; it moves with the mode mix in the
  window); case (owner, thermal camera on the right cooling vent) 33 / 34 / 34 degC at 0 / 5 / 10 min. At this power the class A stage's own
  dissipation dominates; run length is not a limit. Note: `sounder.tx` defaults to a 20 ms gap (duty 70-80 % with the ladder); longer duty
  was not tested.
* The low-pass filter's cut-off and its own loss are unknown (one more CW point without it would give the loss; not done, the task said
  not to characterise the filter).
* The payload failure level is measured (section 3b).
