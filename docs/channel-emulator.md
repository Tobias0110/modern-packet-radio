# Channel emulator and closed-loop link test (task 0011)

Software channel in the transmit path of the loopback (and in the receiver self-tests), plus the OLLA controller of ADR 0016 with ACKs on
the air. Files: `sounder/channel_emu.py`, `sounder/emu_radio.py`, `analysis/fading_sweep.py`, `modem/olla.py`, `analysis/link_test.py`;
tests `tests/test_channel_emu.py`, `test_fading_synth.py`, `test_fading_sweep.py`, `test_olla.py`, `test_link_test.py`.

## Model (`sounder/channel_emu.py`)
- `Emulator(fs, fd_hz, seed, profile=None|"ALPINE"|"STRESS", gain_db=0)`; `process(block)` keeps filter state across blocks and counts absolute
  samples, so the channel is a deterministic function of absolute time whatever the block sizes. `gain_at(t)` returns the complex gain of every
  tap (including the static scale) and is what the log contains.
- Tap gain: sum of 64 sinusoids, arrival angles evenly spread over (0, pi) with a seeded jitter (all Doppler shifts differ), random phases from the
  seed, normalised to unit mean power; Jakes spectrum with maximum shift fd. Evaluated on a 128-sample grid (1.77 kHz) and interpolated linearly.
- Profiles: delays and powers of ADR 0005 / `sim/cmp.py`, tap powers normalised to sum 1, every tap faded independently with the same fd. Fractional
  delays by Kaiser-windowed sinc FIRs (half width 8 samples) behind a fixed bulk latency of 8 samples (35 us); the flat channel has no latency.
- The mean power is 1, so the average Es/N0 of a link is not changed; `gain_db` scales it; `limit` hard-limits |output| (DAC), counted in `n_clipped`.
- `emulate_blocks(blocks, emu)` passes `(tag, samples)` generators through and logs tagged blocks (`emu.events`). A tag that is a dict with
  `channel_n` first moves the channel time (`seek`): used by the link test to place bursts at their protocol time. `write_gain_log` writes
  `t`, `gain[time, tap]` at 1 kHz, the tap table, the parameters and the burst times (`event_*`) to .npz.
- `from_spec("13.4")`, `from_spec("5,ALPINE,7,-3")`: command-line form (fd, profile, seed, scale); used by the proposed `--emulate` option of
  `sounder.loopback` (`patches/0011-loopback-emulator.diff`).

## Radios (`sounder/emu_radio.py`)
`LimeLoop` (cabled loopback, continuous TX thread fed by a queue, continuous RX thread, both streams set up before activation, bench switch
`loopback`) and `FakeLoop` (software: emulator + AWGN at an average SNR in 34 kHz, virtual time, configurable pipeline latency) have the same
interface (`start`, `tx`, `now`, `wait`, `rx`, `release`, `record`). No existing file is touched. LimeLoop is untested on hardware.

## Part 2: PER versus average Es/N0 (`python3 -m analysis.fading_sweep`)
`python3 -m analysis.fading_sweep` (hardware) or `--dry-run` (software radio). Per mode (QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6; 250-byte codewords, 28.3 ksym/s)
and fd 0.5 / 5 / 13.4 Hz: targets = simulated 10 % point + `--offsets=-4:4` (step 2 dB), `--bursts` (300) bursts per point, a 60-burst reference
recording without emulator at the same settings before each point.
- **Average Es/N0 (x axis).** The emulator has unit mean power, so the average Es/N0 equals the Es/N0 without fading at the same TX/RX settings. The
  level model of `analysis.v1_sweep.settings` is only used to choose the settings (with 8 dB more analog gain and less digital level so that
  fading peaks do not clip the DAC); the reported average Es/N0 `esn0_ref_db` is the power mean of the payload SINR of the reference recording
  (so it includes the small implementation loss of the receiver). `esn0_real_db = esn0_ref_db + gain_avg_db`, with the mean of |g|^2 over the sent
  bursts from the emulator log: at 0.5 Hz a run holds only 10-30 independent fades and the realised mean deviates by up to 1 dB. The 10 % crossings
  are reported on both axes against `sim/fading_*.json` (expected within 1.5 dB); PER both as `per_all` (headers lost in a fade count) and
  `per_given_header` (as v1_sweep).
- Outputs `points.csv`, `summary.json`, `per_<mode>.png`, `gain_*.npz`.

## Part 3: closed loop (`python3 -m analysis.link_test`)
`--fake` for the software radio, otherwise the Lime loopback. One radio plays both stations; per exchange: OLLA choice -> data burst (512 / 2048 /
4096 bytes, codewords up to 500 bytes) through the emulator -> decode, ACK = bitmap + SINR report (`ack_for_burst`) -> **the ACK is sent as a
header-only burst at 7.075 ksym/s through the same emulated channel and must be decoded to count** -> controller update. A lost data header or ACK
leaves the sender without feedback: it repeats the burst (same sequence number, margin +1 dB, base mode after two in a row; the receiver
delivers every codeword once).
- **Timing.** Goodput is in *protocol time*: data burst symbol time + 5 ms turnaround + ACK symbol time (36.7 ms) + 5 ms + 5 ms access gap, because the
  Python host and the SDR pipeline add latencies a real modem would not have. Bursts are placed in the emulated channel at their protocol time, so
  the fading seen by consecutive bursts does not depend on the host delays (`--wall-channel` switches this off). Reported separately: wall time
  per exchange, TX-to-RX pipeline latency (measured with a probe burst at start and from every decoded burst; the decode window follows
  the largest recent value + 30 ms), decode time of the data and the ACK window, and the fixed overhead per exchange (all but the payload
  symbols) in protocol and wall time against the 45 ms of ADR 0016 (about 85 ms expected with ADR 0019: preamble + header + training + ACK + 3 x 5 ms).
- **Threading.** TX thread (`LimeTx.transmit` over a generator that yields queued bursts and silence blocks), RX thread (continuous `readStream`
  into a list released after every decode), main thread = protocol and decoder. The decoder runs in the main thread while TX sends silence.
- **SNR convention.** Average-power SNR in 34 kHz (frame v1 has equal mean power in every segment); `--compare-sim` runs `sim/ratecontrol.py` with
  the PAPR terms set to zero (peak-power convention off), base 7.075 k, 300 s, three seeds. `--thresholds design|sim` selects the option thresholds.
- Outputs per run: `exchanges_*.csv`, `summary.json` (goodput protocol / wall, codeword PER, header and ACK loss, mode histogram, overhead,
  latencies, decode times, controller state, simulation reference), `gain_*.npz`.

## What the hardware runs will measure
1. The PER curves of the real chain (equalizer, pilot tracking, sync, CFO) under Rayleigh fading and the shift of the 10 % points against the ideal-receiver
   simulation (receiver loss under Doppler, header loss in fades); calibration of the level model at high Es/N0.
2. Whether the controller of ADR 0016 reaches the simulated goodput (about 20 % tolerance) with real SINR reports (0.25 dB quantisation, equalizer
   SINR instead of the EESM-effective SNR) and real ACK loss.
3. The real overhead per exchange: SDR pipeline latency (tens to hundreds of ms), decode latency of 2-4 kB bursts, and the protocol overhead of the
   frame as built; the 45 ms assumed and the 85 ms of ADR 0019 are the protocol-time part only.

## Results of the software runs (fake radio, 2026-10-18; the hardware runs are still to do)
Receiver as in the repository (before any patch; the table below is the state before the Doppler changes, see the section after it for the result). 150 bursts per point, average Es/N0 = simulated 10 % point (`sim/fading_*.json`):

| Mode | fd (Hz) | sim PER | measured PER given header | measured PER all bursts | headers ok |
|---|---|---|---|---|---|
| QPSK 1/2 | 13.4 | 0.10 | 0.128 | 0.227 | 134/150 |
| QPSK 1/2 | 0.5 | 0.10 | 0.062 | 0.100 | 145/150 |
| 16-QAM 3/4 | 13.4 | 0.10 | 0.180 | 0.273 | 134/150 |
| 16-QAM 3/4 | 0.5 | 0.10 | 0.068 | 0.080 | 149/150 |
| 64-QAM 5/6 | 13.4 | 0.10 | 0.191 | 0.289 | 131/149 |
| 64-QAM 5/6 | 0.5 | 0.10 | 0.081 | 0.081 | 149/149 |

At 0.5 Hz the real receiver matches the simulation (sd of a PER of 0.1 from 150 bursts is 0.025). At 13.4 Hz it does not:
1. Header loss: 7-12 % of the headers (and of the header-only ACKs: 92 % decoded at 25 dB, 65 % at 8 dB) are lost at fd 13.4 Hz at any SNR (2/63 at 5 Hz, 0 at
   0.5 Hz). Cause: `rx_v1.header_stage` tracks the 27.7 ms header with one static gain and a phase ramp. `patches/0011-rx-v1-header-doppler.diff` uses the
   local regression of the payload tracker when the pilot residual says so (identical results on static channels: 83 / 142 / 149 of 150 ACK headers
   at 1.5 / 3 / 4.5 dB in AWGN before and after); headers at fd 13.4 Hz, 30-40 dB: 57 -> 62 of 62; ACKs at 25 dB 229 -> 245 of 250.
2. Payload tracking: the pilot regression window (`TRACK_MS` = 10 ms, clipped to 12 pilots) is too long for 13.4 Hz. PER given header with `TRACK_MS` 10 / 5 / 3:
   16-QAM 3/4 0.186 / 0.159 / 0.110, 64-QAM 5/6 0.183 / 0.176 / 0.148, QPSK 1/2 0.122 / 0.108 / 0.094 (fd 13.4); 0.135 / 0.128 / 0.122 (16-QAM, 5 Hz); unchanged at 0.5 Hz and on
   static 16-QAM / 64-QAM, but static QPSK 1/2 at 3.6 dB worsens (0.060 / 0.065 / 0.101). The Doppler-adaptive window (per burst, leave-one-out error) is now implemented, see below. A floor remains: 16-QAM 3/4 at 26 dB average Es/N0 loses 12 % of single codewords and 16-23 % of the codewords
   of 2 kB bursts at fd 13.4 Hz (5 % at 5 Hz); the median pilot SINR is 21.6 dB (250 B) and 14.4 dB (2 kB) at 26 dB, 19 dB with a 3 ms window.

### Receiver changes for Doppler (2026-10-18, `analysis/rx_doppler_check.py`, `analysis/results/rx_doppler_check/`)
Applied `patches/0011-rx-v1-header-doppler.diff` (header gain from the local regression when the pilots show a time-varying gain; reviewed, ratio changed
0.5 -> 0.8) and made the payload pilot window Doppler adaptive (per burst, half window 1-12 pilots by leave-one-out error, longest window within 10 %). 600 bursts per point (12 chunks with
their own emulator seeds), average Es/N0 = simulated 10 % point, PER given header / header loss; "before" = receiver of the repository, "header" = patch only, "after" = all:

| Mode | fd (Hz) | before | header patch | after | sim PER |
|---|---|---|---|---|---|
| QPSK 1/2 | 0.5 | 0.093 / 3.2 % | same | same | 0.10 |
| 16-QAM 3/4 | 0.5 | 0.080 / 0.3 % | same | same | 0.10 |
| 64-QAM 5/6 | 0.5 | 0.136 / 2.0 % | same | same | 0.10 |
| QPSK 1/2 | 5 | 0.110 / 4.0 % | 0.110 / 3.8 % | 0.110 / 3.8 % | 0.10 |
| 16-QAM 3/4 | 5 | 0.135 / 0.7 % | 0.134 / 0.0 % | 0.131 / 0.0 % | 0.10 |
| 64-QAM 5/6 | 5 | 0.105 / 3.0 % | 0.104 / 2.0 % | 0.097 / 2.0 % | 0.10 |
| QPSK 1/2 | 13.4 | 0.097 / 12.0 % | 0.094 / 5.5 % | 0.094 / 5.5 % | 0.10 |
| 16-QAM 3/4 | 13.4 | 0.185 / 9.0 % | 0.180 / 1.5 % | 0.114 / 1.5 % | 0.10 |
| 64-QAM 5/6 | 13.4 | 0.220 / 9.0 % | 0.211 / 2.8 % | 0.125 / 2.8 % | 0.10 |
| Static AWGN, QPSK 1/2 3.2 dB | - | 0.175 | 0.175 | 0.175 | |
| Static, 16-QAM 3/4 12.1 dB | - | 0.167 | 0.167 | 0.165 | |
| Static, 64-QAM 5/6 19.2 dB | - | 0.078 | 0.078 | 0.085 | |
| ACK header loss at 3 dB / 1.5 dB | - | 5.2 % / 45.2 % | same | same | |

(The static Es/N0 values of task 0012 give PER 0.08-0.18 in the synthetic loopback, not exactly 0.10; what counts is the before / after comparison on identical seeds: no
regression within the statistics, sd of a PER of 0.1 from 600 bursts is 0.012.)
- Payload: PER given header at 13.4 Hz falls from 0.185 / 0.220 to 0.114 / 0.125 (16 / 64-QAM) and the whole table lies within 0.8-1.4 of the simulation (sd 0.012); at 5 Hz 0.10-0.13. The leave-one-out error
  separates the cases well: on static channels the shorter windows have a median error 2-5 % above the longest one (hence the 10 % tolerance, with 0 % the static 64-QAM PER rose from 0.078 to 0.105);
  at fd 13.4 Hz the best half window is 3-5 pilots with 15-60 % lower error. Choosing among 3 ms and 5 ms windows by hand (the earlier experiment) is what the adaptive rule does per burst.
- Header: loss at fd 13.4 Hz 9 % -> 1.5-2.8 % (16 / 64-QAM). The remaining 5.5 % for QPSK 1/2 is mostly outage: at its average Es/N0 of 10.4 dB the header (4x the payload Es/N0, i.e.
  +6 dB) sits only about 16 dB above the average and Rayleigh fades deeper than about 12 dB (about 6 %) are unrecoverable; the simulation does not model header loss. Ratio 1.0 instead of 0.8
  would give 1.3 % for 16-QAM but lose static ACK headers (1.5 dB: 48.0 instead of 47.3 % lost).
- Noise variance / LLR scaling (item 3): the per-symbol variance was already (burst value) / |g|^2, so the shape under fading is right; the burst value was the mean of |zt - ref|^2 over
  pilots normalised by the gain, which weights deep fades by 1/|g|^2 (and is then divided by |g|^2 again). It is now taken in equalizer-output units. PER is unchanged to the third digit
  because the max-log Viterbi decoder is blind to a common scale; it changes the SINR report (`sinr_pay_pilot_db` is now mean pilot gain power over the noise variance, the average Es/N0 of the burst,
  instead of 1 / a fade-weighted variance) which feeds the ACK report and the controller. A variance following the local residual power (+-4 / +-8 pilots) was tried and gave no gain (+-0.01).
- Remaining gap: no significant gap in PER given header (0.094-0.136 against 0.10 at 0.5-13.4 Hz); header loss 0-5.5 % that the simulation does not have (counts in PER all bursts);
  not examined: the sample-clock search still uses the longest window.

Closed loop, measured BEFORE the Doppler receiver changes above (to be repeated; the header loss and the SINR report changed) (`analysis.link_test --fake`, design thresholds, 60 s protocol time, SNR = average-power SNR in 34 kHz, simulation = `sim/ratecontrol.py`
with the same convention, base 7.075 k, three seeds of 300 s):

| SNR (dB) | fd (Hz) | burst (B) | goodput kbps | sim kbps | codeword PER | exchanges without feedback |
|---|---|---|---|---|---|---|
| 20 | 5 | 2048 | 27.1 | 35.9 | 0.108 | 3.5 % |
| 30 | 5 | 2048 | 58.1 | 65.8 | 0.094 | 2.5 % |
| 20 | 13.4 | 2048 | 2.4 | 40.2 | 0.608 | 29 % |
| 30 | 13.4 | 512 / 2048 / 4096 | 5.2 / 2.8 / 2.0 | 28.7 / 63.2 / 77.9 | 0.27 / 0.49 / 0.69 | 16 % / 25 % / 0 % |
| 30 | 13.4, header patch | 512 / 2048 | 11.5 / 3.4 | 28.7 / 63.2 | 0.15 / 0.46 | 3.5 % / 0 % |

At 5 Hz the goodput is within 12-25 % of the simulation (the 20 % tolerance holds at 30 dB). At 13.4 Hz the loop collapses because of the receiver
effects above: lost ACKs raise the margin by 1 dB each (a good codeword lowers it by 0.033 dB), and long bursts see a codeword error rate far above the 10 %
the loop aims at. Both are receiver limits, not controller logic: the controller reproduces `sim/ratecontrol.py` exactly (tests/test_olla.py).
Protocol overhead per exchange 90-94 ms (preamble 9.0 + header 27.7 + training 1.3-5.1 + ACK 36.7 + 3 x 5 ms), against 45 ms in ADR 0016 and about 85 ms
in ADR 0019. Wall-clock overhead in the software loop is 0.6-9 s per exchange (decode of the 2-4 kB windows, 40 ms fake pipeline latency); the hardware
value will add the real SDR latency.

## Task 0013: long bursts under fast fading (2026-10-18, simulation only; `analysis/results/long_burst_0013/`)
**Cause of the 13.4 Hz floor: a receiver bug, not the emulator and not the channel.** `rx_v1_eq._expand` interpolated the tracked gain between pilots as amplitude and *wrapped* phase (`np.interp` of `np.angle`). The phase relative to the
fitted ramp starts at about 0 (the equalizer is trained there) and wanders over a long burst; whenever it sits near +-pi at two neighbouring pilots the interpolation runs the long way through 0 and the 15 symbols in between get the
opposite sign. Chance per pilot interval grows with the burst length, so 2 kB bursts at 13.4 Hz lost 12-17 % of their codewords at any SNR and any codeword index (flat in the index, not growing), 512-byte bursts 1.7 %, 2 kB at 5 Hz 1.8-2.6 %.
Evidence (16-QAM 1/2, 28.3 k, 30 dB average-power SNR in 34 kHz, 400 bursts per point, `python3 -m analysis.long_burst_study`, tables in `study_tables.md`, plot `per_codeword.png`):
1. Failure rate versus the pilot-derived codeword SINR is flat at 9-14 % from 14 to 30+ dB (a tracking floor), against 0 % above 18 dB for a perfectly tracked receiver.
2. Oracle (true emulator gain, one constant and a phase ramp fitted): PER 0.9 % (2 kB, 13.4 Hz) against 13.8 % for the old receiver; 5 Hz 0.1 % against 1.8 %. So the culprit is tracking, not equalizer, timing or emulator.
3. Channel-estimate error (|g_est - g_true|^2 / mean |g_true|^2, 2 kB, 13.4 Hz): median -35 dB and flat in time (no growth along the burst), but mean -22.5 dB with a 99th percentile of -12 dB: rare flipped intervals. The failing codewords are those that contain one
   (15 symbols with error above the signal power, found at pilot mid points). Noise-variance estimate per burst against the actual error power per codeword: median +0.4 dB (0.2 to 0.7 dB by codeword index, no trend), the SINR report is 0.4 dB low: no noise-estimate problem.
   Window length is irrelevant for the floor (fixed half windows 1-12 pilots all 14-15 % PER offline) which is why shortening it did not help.
4. The receiver of `sim/fading_coded.py` (pilots smoothed over W = 3, complex linear interpolation, CSI weighted LLRs) on the same equalizer outputs: 1.6 % (2 kB, 13.4 Hz, 30 dB), like the fixed receiver (0.7 %) and the oracle (1.0 %, 400 bursts).
Fix: `np.unwrap` of the smoothed phase before interpolation (`rx_v1_eq.PHASE_UNWRAP`, flag only for before / after comparisons). 2 kB, 13.4 Hz, 16-QAM 1/2 codeword failure rate: 30 dB 13.8 -> 0.7 % (oracle 1.0), 25 dB 12.5 -> 1.7 % (oracle 1.0); 512 B 1.7 -> 0.9 % and 2.6 -> 0.5 %; 5 Hz 2 kB 1.8 -> 0.1 % and 2.6 -> 0.9 %.
The other candidate fixes of the task (adapted window over the whole burst: already in place and not the cause; per-codeword gain / equalizer re-estimation; decision-directed refinement; per-codeword noise estimate) are not needed and were not implemented.
Residual: the first and last codeword of a 2 kB burst fail 1-5 % against 0.3 % in the middle, also with the oracle gain and with the sim receiver; they disappear with the clock search switched off (true offset 0) so they are the timing error of the search (std 12.4 ppm = 0.1 symbol drift
over the burst under fast fading, 2 ppm in static AWGN). A 3-pilot tracker inside the search gives 4.9 ppm and removes most of it, static results unchanged (`rx_v1.SFO_HALF`, not adopted: it would change the already measured hardware behaviour for 0.2 % PER). +-50 ppm true offset is recovered
(mean -49.2 / +50.4, std 12 ppm) with PER 0.5-0.8 %; without the search 18.5 %.
Closed loop (fake radio, `link_tables.md`, 60 s protocol time per run, goodput kbps, ratio to `sim/ratecontrol.py`): 2 kB at 13.4 Hz before -> after: 30 dB 29.9 (0.47) -> 60.8 (0.96) against sim 63.2, 25 dB 18.4 (0.36) -> 43.0 (0.85) against 50.8, 20 dB 10.0 -> 33.9 (0.84), 15 dB 5.9 -> 21.0 (0.84);
codeword PER 0.22-0.44 -> 0.09-0.11. 512 B at 13.4 Hz: 20 dB 0.45 -> 0.96, 15 dB 0.29 -> 0.82, 25-30 dB unchanged (1.0-1.05). 5 Hz: 2 kB 20 dB 0.72 -> 1.02, 15 dB 0.34 -> 0.50 for seed 1 but 21.3 and 23.6 kbps (0.92, 1.02) for seeds 2 and 3 (about 11 % of exchanges without feedback with seed 1: statistics of a 60 s run, about 100 exchanges).
Regression (`analysis.rx_doppler_check`, 300 bursts): 250-byte bursts identical before / after at all fading and static points (short bursts rarely reach a phase of +-pi); full pytest 245 passed, `-m slow` 9 passed; `tests/test_public_doc.py` untouched and passing.
**Acceptance:** met, 2 kB bursts at 13.4 Hz reach 0.96 / 0.85 of the simulation at 30 / 25 dB with codeword PER 0.10-0.11. No burst-length cap is needed for fast fading. Proposed ADR 0016 update line (for the owner to paste; decision lines untouched):
"Update 2026-10-18 (task 0013): the long-burst floor at 13.4 Hz was a receiver bug (phase wrap in the pilot interpolation), fixed; with the fixed receiver the closed loop reaches 0.84-0.96 of the simulation for 2 kB bursts at 13.4 Hz (15-30 dB, fake radio) and the codeword PER of 2 kB bursts equals that of a receiver with perfect channel knowledge; no burst-length cap for fast fading is required. Hardware loopback confirmation pending."
