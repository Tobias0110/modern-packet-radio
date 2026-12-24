Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Streaming receiver model (task 0054 item 4)

Status: Python model, first results and the sim-box thresholds (2026-11-05, section 4a; 200 frames per point). Code: `analysis/streaming_rx_0054.py` (model), `analysis/streaming_study_0054.py` (studies), `tests/test_streaming_rx_0054.py`. Results: `analysis/results/streaming_rx_0054/`. The batch receiver (`analysis/rx_v1*.py`) is not changed.

Existing: `docs/cpp-port/module-interface.md` (stage table, section 2.4), `analysis/block_independence_0053.py` (retained buffer, 8192 look-ahead), `analysis/clock_grid_0054.py` (Rician wrapper, cell and Es/N0 grids), `tnc/airtime.py`, `tnc/hwprofile.py`, `analysis/two_column_0052.py` (the two columns). New: stage objects with state, codeword-by-codeword delivery, the causal estimates, the measurements.

## 1. What the model is

Block API: `push(samples)`, `pull() -> events`, `flush()`. Events: `burst_found`, `header`, `codeword` (index, CRC result, payload bytes), `burst_end`, `status`. Every event has `ready_at` (the sample it depends on) so latency is measured in samples of air time, independent of the CPU.

| Stage object | State it keeps | Look-ahead / history |
|---|---|---|
| Ring | samples with absolute index, logical start | trimmed from the front |
| SearchStage | frontier (first edge not final), end of last run | history 16384, look-ahead 8192 after an edge; runs every 4096 new samples (cost only) |
| header stage | pending candidate queue | waits until start + about 9000 samples; ambiguity-cell rounds as in the batch |
| PayloadTracker (one per burst) | checkpoint parameters, equalizer output of the symbols not yet delivered, next codeword | see section 2 |
| burst book | busy-until index, burst table | none |

The front end (blanker, channel filter) is outside the model, as in `rx_v1.receive`. Not modelled: erase masks, in-channel detector, SINR fields.

## 2. The causal payload stage (module-interface 2.4 a-c)

The batch estimates three things over the whole burst: sample clock, equalizer (retrained on all pilots), tracker window and noise. The model estimates them at **checkpoints** with the batch functions on the training and the first M pilots only (`rx_v1.sample_clock` with the current `rx_v1.SFO_GRID`, `train_select`, `pay_track3`). The parameters of a checkpoint apply to the symbols after its last pilot. Default: one checkpoint at 256 pilots (4096 symbols). A burst with 256 pilots or fewer has one checkpoint over the whole burst: **it is the batch receiver exactly** (and delivers all codewords only after its end). The gain of each data symbol is the batch local regression (+-half pilots, half <= 12) evaluated as soon as `half` pilots after the symbol are in: with the same inputs this is the batch gain. So the look-ahead of the tracker is at most 12 pilots = 192 symbols.

## 3. Validation against the batch

Run: `python3 -m analysis.streaming_study_0054 --part validate --jobs 2` (100 inputs: 3 stage vectors, 5 search vectors, 11 ladder recordings, 81 excerpts; 182 bursts, 208 codewords; push blocks 65536, 4096, 997 and 1 sample (1 only on inputs up to 40000 samples)).

| Check | Result |
|---|---|
| Reference mode (`ckpts=None`, whole-burst estimates) equals `rx_v1.receive`: start within 1 sample, header, sequence, per-codeword CRC, payload bytes | **identical on all 100 inputs, all block sizes** |
| Events (content, `ready_at`, latency) the same for every push block size | **identical on all inputs**, reference, default and 64-pilot mode |
| Default mode (256-pilot checkpoint) against the batch | 0 of 208 codewords differ (all inputs are short: whole-burst checkpoint) |
| Early mode (first checkpoint at 64 pilots, real streaming on these inputs) | 12 of 208 codeword CRC results differ (marginal bursts, fading excerpts); not all losses: see `validate.md` |

The 10 % PER thresholds of all 11 modes: section 4a (sim-box, 200 frames per point). Where the model is exact by construction (burst with at most 256 pilots) the loss is 0 dB. PC-scale check at 1024 B (40 frames, 0 and +50 ppm) with a first checkpoint at 128 pilots (real streaming for QPSK 1/2 only, 140 pilots): +1.39 dB for QPSK 1/2 at +50 ppm; 64-QAM 5/6 and 16-QAM 3/4 have fewer than 128 pilots there and are the batch (0.00-0.02 dB). Checkpoints at 32 or 64 pilots lose 0.3-3 dB (section 4).

## 4. Cost of the causal estimates (a)

The loss comes from the sample-clock estimate. Swapping one estimate at a time for its whole-burst value (64-QAM 5/6, 4096 B, +50 ppm, first checkpoint at 128 pilots, 30 bursts at 20.2 dB; batch 28 of 30 correct):

| swapped to whole-burst value | none | sample clock | equalizer | window | carrier ramp | noise | all |
|---|---|---|---|---|---|---|---|
| bursts correct | 18 | **26** | 19 | 18 | 18 | 18 | 28 |

The more pilots the first checkpoint sees, the smaller the loss (64-QAM 5/6, 4096 B, 40 bursts at 20.2 dB, +50 ppm, batch 36 correct): checkpoint at 64 pilots 7, 128 pilots 22, 192 pilots 31, 256 pilots 35. With 32 pilots the loss at 64-QAM is above 2 dB (1024 B). A checkpoint every doubling (256, 512, 1024, 2048: "grow") recovers more (16-QAM 3/4, 4096 B, 12.9 dB, +50 ppm, 60 bursts: batch 44, 256 only 33, grow 40).

| Channel / burst | Receiver | Loss vs batch at 10 % PER | Frames | Status |
|---|---|---|---|---|
| static AWGN, <= 256 pilots (about <= 2.5 kB at 64-QAM, 1 kB at QPSK 1/2) | 256-pilot | 0.00 dB (exact) | any | by construction |
| static AWGN, 16-QAM 3/4, 4096 B, +50 ppm | 256-pilot | +0.30 dB | 30 | preliminary, threshold noise about 0.15 dB |
| Rician K = 6 dB 13.4 Hz, 16-QAM 3/4, 4096 B, 0 ppm | 256-pilot / grow | 0.00 / 0.00 dB | 30 | preliminary (+-0.2 dB) |
| Rayleigh, Rician 5 and 13.4 Hz; static AWGN all modes | 256-pilot, grow | see section 4a | 200 | sim-box |

## 4a. Sim-box thresholds (2026-11-05, `analysis/results/streaming_rx_0054/long/table.md`)

Loss = Es/N0 at 10 % payload PER minus the batch value, same noisy samples, 200 frames per point. Threshold noise at 200 frames: about +-0.1 dB (the smallest grow values are -0.07).

| part / receiver | cells | with both thresholds | max loss | mean loss | cells over 0.1 dB |
|---|---|---|---|---|---|
| AWGN, 256-pilot (causal) | 66 | 52 | 2.84 dB | 0.61 dB | 31 |
| AWGN, grow | 66 | 66 | 0.21 dB | 0.07 dB | 22 |
| fading, 256-pilot (causal) | 48 | 25 | 6.15 dB | 0.76 dB | 10 |
| fading, grow | 48 | 25 | 1.11 dB | 0.16 dB | 9 |

* **256-pilot (single checkpoint): fails Q1.** 1024 B is exact or near 0 dB (whole-burst checkpoint for most modes). At 4096 and 7936 B the loss is 0.1-2.8 dB on AWGN, and in 14 AWGN cells the causal receiver does not reach 10 % PER in the swept range at all (QPSK 1/2-5/6 at 4096/7936 B), so the loss there is larger than the range.
* **grow (checkpoints at 256, 512, 1024, 2048 pilots): near the limit on AWGN, fails on one fading case.** AWGN: all 66 cells have a threshold. The mean is 0.07 dB; the largest values are 0.21 dB (16-QAM 1/2 7936 B +50 ppm; 64-QAM 3/4 4096 B +50 ppm). The 22 cells over 0.1 dB are all at 0.10-0.21 dB, inside about two times the threshold noise. Fading: Rician K = 6 dB at 13.4 Hz with QPSK 1/2 at 4096 B loses **+1.05 dB (0 ppm) and +1.11 dB (+50 ppm)**; Rayleigh 5 Hz with QPSK 1/2 at 1024 B and +50 ppm loses +0.72 dB. All other fading cells with a threshold are at most 0.24 dB (up to 0.38 dB at Rician 5 Hz QPSK 1/2 1024 B +50 ppm, where 256-pilot and grow are the same).
* Rayleigh: the batch reaches 10 % PER only for QPSK 1/2 (ray13 all four cells, ray5 two), so 16-QAM 3/4 and 64-QAM 5/6 give no comparison there (the Es/N0 grid ends below their thresholds).

Reading for Q1: the 0.1 dB criterion is met only by bursts up to 256 pilots (no streaming there). With the growing schedule long bursts are within about 0.1-0.2 dB on AWGN, but slow-fading QPSK 1/2 at 4096 B loses about 1 dB. The cause is the same as in section 4: the sample-clock estimate from the prefix. The untested option below (carry the clock offset from burst to burst) is the next candidate. Q1 needs a decision (section 7).

Earlier reading (PC scale, before the sim-box run): the 0.1 dB limit of Q1 holds only for bursts up to 256 pilots (no streaming there) and probably not yet for long bursts with a single 256-pilot checkpoint (about 0.3 dB, to be confirmed). The growing schedule costs memory (the prefix up to the last checkpoint stays in the ring). A cheap alternative, not yet tested: carry the sample-clock offset of the receiver from burst to burst (the receiver's clock is the same for all bursts) and use it as the starting value, so that early checkpoints need no long prefix.

## 5. Latency (b) and memory (c)

Measured on clean synthetic bursts, `--part latency` (`latency.md`). Latency = last sample the event depends on minus the last symbol of the codeword; CPU time not included.

| Case | Last codeword after its last symbol | End of burst to last event |
|---|---|---|
| 28.3 ksym/s, all 11 modes, 1024 B and 7936 B | 0.45-0.7 ms (100-155 samples) | 0.4-0.6 ms (83-137 samples) |
| 14.15 ksym/s, 64-QAM 5/6, 7936 B | 0.9 ms | 0.8 ms |
| 7.08 ksym/s, QPSK 1/2, 7936 B | 2.6 ms | 2.3 ms |
| every codeword except the first ones, 28.3 ksym/s, long burst | 7-8 ms (12 pilots = 192 symbols look-ahead) | |
| every codeword, 7.08 ksym/s | 11.5-12.7 ms (10 ms window limit) | |

The last codeword needs only the closing pilot, so it waits only for the matched filter and equalizer reach (10 samples per symbol): this is what the radio ACK sees. Codewords before the first checkpoint (256 pilots = 4096 symbols = 145 ms at 28.3 ksym/s) wait for it: up to 114 ms for 64-QAM 5/6 7936 B. They are not on the ACK path. Compute time of the last codeword is added on top (Python model: 82 ms for the whole after-end work of a 7936 B burst, one Viterbi pass plus the search; C++ budget: 3-6 ms, `performance-budget.md`).

Memory per instance (samples of cf32 = 8 bytes):

| Part | Samples / symbols | Bytes |
|---|---|---|
| search window (history 16384 + look-ahead 8192 + stride 4096) | about 28700 | 230 kB |
| tracker prefix up to the last checkpoint (256 pilots) | 4096 symbols x samples per symbol: 33 k (28.3 k), 66 k (14.15 k), 131 k (7.08 k) | 0.26 / 0.5 / 1.0 MB |
| measured peak of the ring | 31.5 k (28.3 k), 65.6 k (14.15 k), 139 k (7.08 k) | 0.25 / 0.52 / 1.1 MB |
| live equalizer output: one codeword (at most 4500 symbols) + pilot window | 1100-4500 symbols (complex) | up to 36 kB |
| batch for comparison: whole burst | 118 k (7936 B 64-QAM), 680 k (3 s), 2.2 M (9.7 s) | 0.9 / 5.4 / 17.6 MB |

## 6. Goodput (7936 B, 64-QAM 5/6, 28.3 ksym/s, burst 524 ms)

Exchange = burst + overhead + max(0, D - ta/2); D = time from the end of the burst to the start of the ACK; ta = 14.2 ms. Columns: conservative = burst + 90 ms, protocol = burst + 53.25 ms (`tnc/airtime.py`, `analysis/two_column_0052.py`). Table from `--part goodput`; "ideal" is 103.4 / 110.0 here (the tables show 104.1 / 110.8 for aggregated 272 B frames).

| Scenario | D | conservative kbit/s | protocol kbit/s |
|---|---|---|---|
| streaming (0.4 ms air-time tail + 6 ms Viterbi, C++ estimate) | 6.4 ms | 103.4 | 110.0 |
| batch, C++ with NEON (60-100 ms, 80 used) | 80 ms | 92.4 | 97.6 |
| batch, C++ scalar (240-280 ms, 260 used) | 260 ms | 73.2 | 76.5 |
| batch, Python (measured 0.34 s after the end) | 340 ms | 67.0 | 69.8 |

**Cost of no streaming: 11 kbit/s (NEON) to 36 kbit/s (scalar) on 7936 B bursts, about 11 % to 35 %.** The task text said about 12 kbit/s end to end; that is not reproduced: the Python batch decode of this burst takes 0.34 s on this PC, which gives 67 kbit/s, not 12. A value near 12 kbit/s needs D of about 4.7 s. Second effect, not in the table: the sender calls the ACK lost after ta + ack + margin = 58 ms after its burst. With a batch decode of more than about 14 ms the ACK comes too late: either the timeout is raised by D (the table) or every long burst is sent again. Measured exchange time: none (closed-loop day).

## 7. What decides Q1

* Streaming is needed for the final modem: batch costs 11 to 36 kbit/s on long bursts (section 6) and the 14 ms ACK window.
* The causal tracker (local regression with 12 pilots look-ahead, gain, window, noise) costs nothing measurable; the cost is in the **sample-clock estimate** and, less, the equalizer, which need a long prefix (256 pilots).
* **Sim-box result (section 4a):** the single 256-pilot checkpoint loses up to 2.8 dB (AWGN) and is not acceptable for long bursts. The growing schedule is 0.07 dB mean / 0.21 dB max on AWGN but about 1.1 dB on Rician 13.4 Hz QPSK 1/2 4096 B. Options: (1) accept grow with a documented exception for slow-fading long QPSK bursts; (2) test the carried sample-clock offset first (Python, about one day of simulation); (3) decode bursts with more than 256 pilots in batch (exact, costs the 11-36 kbit/s of section 6). Recommendation: (2), then grow plus carried offset.
* Earlier proposal (before the sim-box run): accept the causal stage with the first checkpoint at 256 pilots, bursts up to 256 pilots decoded whole (exact), and measure the 0.1 dB criterion in the long run. If the long run shows more than 0.1 dB for long bursts, use the growing schedule (cost: 1-2 MB of ring at 7 ksym/s) or the carried sample-clock offset (to be tested).

### 7a. The loss in goodput terms (task 0056 item 4; `analysis/streaming_goodput_0056.py`, `tests/test_streaming_goodput_0056.py`, results in `analysis/results/streaming_goodput_0056/`, no new simulation)

The 0.1 dB of Q1 is an equivalence limit between two implementations of one algorithm; the causal tracker is another algorithm, so its cost is judged in goodput and range. Method: for each channel and size the modes with a batch 10 % threshold form the ladder; the streaming ladder is the same with each threshold shifted by its measured loss (+50 ppm cells, losses below 0 set to 0); at each Es/N0 the best usable mode gives the goodput. **Column: conservative** (burst + 90 ms, the headline of the goodput rule); the protocol column (burst + 53.25 ms) differs by 0.0-0.3 percentage points of loss and is in `table.md` and `results.json`. Percentages are the mean and the largest loss over the Es/N0 span from 1 dB above the lowest batch threshold to 1 dB above the top one; the "edge" column is the loss of the lowest mode in dB (the link closes that much earlier: no goodput at all in that window).

| channel | bytes | ladder | grow mean / max % | 256-only mean / max % | edge dB grow / 256-only | loss assumed (marked) |
|---|---|---|---|---|---|---|
| AWGN | 1024 | 11 modes | 0.1 / 6.1 | 0.1 / 6.1 | 0.0 / 0.0 | none |
| AWGN | 4096 | 11 | 0.5 / 9.8 | 16.9 / 100 | 0.07 / 2.56 | QPSK 1/2, 2/3 (256-only) |
| AWGN | 7936 | 11 | 0.9 / 15.3 | 22.1 / 100 | 0.06 / 2.45 | 16-QAM 1/2, QPSK 1/2-5/6 (256-only) |
| Rician 13.4 Hz | 1024 | 3 | 0.0 / 0.0 | 0.0 / 0.0 | 0.24 / 0.33 | none |
| Rician 13.4 Hz | 4096 | 3 | 0.0 / 0.0 | 22.7 / 100 | **1.11** / 6.15 | none |
| Rician 5 Hz | 1024 | 3 | 0.0 / 0.0 | 0.0 / 0.0 | 0.38 / 0.38 | none |
| Rician 5 Hz | 4096 | 3 | 0.9 / 60 | 15.1 / 100 | 0.17 / 3.27 | none |
| Rayleigh 5 Hz | 1024 / 4096 | QPSK 1/2 only | - | - | 0.72 / 0.65 | 4096 B: both (largest of the channel / kind) |
| Rayleigh 13.4 Hz | 1024 / 4096 | QPSK 1/2 only | - | - | 1.11 / 6.15 | both: the Rician 13.4 Hz 4096 B values (kind) |

Fading ladders have only the three modes of the study (QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6; Rayleigh only QPSK 1/2, the others never reach 10 % PER in the swept range), so their percentages are coarse and the number to read is the edge loss. "Max" is a mode-step effect (one mode lower at an Es/N0 just above a threshold): AWGN 4096 B lowest-to-highest goodput is 23.8 to 86.2 kbit/s, so one step costs 5 to 15 %, and a shifted threshold costs one step over a window as wide as the shift. Examples (conservative, AWGN 4096 B): at 7 dB batch 34.0 kbit/s (QPSK 3/4), grow 34.0, 256-only 23.8 (-30 %); at 19 dB batch 80.3 (64-QAM 3/4), grow and 256-only 74.0 (-8 %).

Reading in plain words:
* **What 1 dB is.** In free space (the only propagation law documented in the repo: `docs/onair-rtlsdr-plan.md`, `docs/field-results-20261025.md`; no measured path-loss exponent, the field data say "free space + 13-16 dB" over two points) range goes with 20 log d, so 1 dB is 12 % in distance (10^(1/20) = 1.122; 11 % if one rounds down) and 1 dB = 26 % in received power. Against the ladder: the 11 modes span 4 to 20 dB (AWGN, 4096 B) in 10 steps, 1.6 dB per step on average, so 1 dB is about 0.6 of a mode step and about 4 kbit/s of 24-86 (4-6 % of the goodput at any Es/N0).
* **AWGN, grow:** the 0.07-0.2 dB loss costs on average 0.1 % (1024 B) to 0.9 % (7936 B) of the goodput and at worst one mode step (6-15 %) in a window of 0.1-0.2 dB. That is far below the 11-36 kbit/s (11-35 %) that batch decoding costs on long bursts (section 6). The 256-only receiver loses 2.4-2.6 dB at 4096 / 7936 B (more than a mode step; about one fifth of the goodput on average over the span, and a long burst needs 2.5 dB more than batch to be received at all) and is not acceptable.
* **Fading, grow:** slow fading is 0.17-0.38 dB at Rician 5 Hz (3-5 % of the goodput at the lowest mode's edge) and 0.72 dB at Rayleigh 5 Hz; **the worst case is Rician K = 6 dB 13.4 Hz and Rayleigh 13.4 Hz with long bursts: 1.1 dB**, about 12 % less range and nearly a mode step (0.7 of 1.6 dB) at the lowest mode, i.e. in the weakest link the burst of 4096 B (23.8 kbit/s) is lost where batch still carries it. In a fast-fading channel the link therefore closes 1.1 dB earlier for QPSK 1/2 at 4096 B and above; a shorter burst there (1024 B: 0.24 dB, 3 %) removes the effect at a cost of 18.5 against 23.8 kbit/s (-22 %) in goodput, so it is not a cure.
* Assumed values (marked in the table and in `results.json`) are the largest measured loss of the same receiver and size (or channel, or kind); for the 256-only receiver on 4096 / 7936 B the true loss is above the swept range, so its numbers are lower bounds.
* The carried clock offset (section 8a) is aimed at exactly the 1.1 dB cells: **measured 2026-11-06, -0.16 / +0.23 dB (Rician 13.4 Hz) and -0.02 dB (Rayleigh 5 Hz) against 1.05-1.11 / 0.72 dB for grow**; with it the grow receiver is within about 0.2 dB in every measured cell after the first burst of a link.


## 8. Long runs (sim-box, `--jobs 54`; times from the PC cost per burst, 4 cores: batch 0.1-0.2 s, causal 0.3-0.8 s per burst)

```
python3 -m analysis.streaming_study_0054 --part awgn   --frames 200 --receivers batch,causal,grow --jobs 54 --out analysis/results/streaming_rx_0054/long
python3 -m analysis.streaming_study_0054 --part fading --frames 200 --receivers batch,causal,grow --jobs 54 --out analysis/results/streaming_rx_0054/long
```

Ran 2026-11-05 as sim-box job strm54b (AWGN about 2 h, fading about 2 h; 66 + 48 cells). `--part tables` rebuilds the tables.

### 8a. Carried sample-clock offset (task 0056 item 4, optional experiment; sim-box run 2026-11-06)

Opt-in receiver `carried` (`StreamConfig.carry`, `analysis/streaming_rx_0054.py`; study receiver name `carried` in `analysis/streaming_study_0054.py`): grow schedule 256/512/1024/2048, but checkpoints before the last use the offset carried from earlier bursts of the same link (running mean of the last-checkpoint estimates of up to 8 earlier bursts) instead of a prefix estimate; the last checkpoint still estimates from its long prefix and updates the carried value. The default (`carry=None`) and the reference mode are bit-exact (`tests/test_streaming_rx_0054.py`, 6 passed). In the study each chunk first decodes a 2-burst warm-up recording of the same link (same mode, size, clock offset, channel type, other noise and fading draw) to seed the carried value, so every counted burst has earlier bursts behind it. Not modelled: a clock that drifts between bursts (a 20 ppm RTL-SDR crystal drifts by well under 1 ppm in minutes), the first burst of a link, the header as a source of the offset. Tiny local check only (2 frames per point, `--jobs 2`): runs, results meaningless.

Sim-box command lines (200 frames, receivers batch, grow, carried; each about 9 points x 200 frames x 3 receivers; the two cells are small, minutes on 54 cores; one 54-job run at a time):
```
sim-start carry56a python3 -m analysis.streaming_study_0054 --part fading --frames 200 --receivers batch,grow,carried --channels rice13 --modes "QPSK 1/2" --sizes 4096 --sfos 0,50 --jobs 54 --out analysis/results/streaming_carried_0056/rice13
sim-start carry56b python3 -m analysis.streaming_study_0054 --part fading --frames 200 --receivers batch,grow,carried --channels ray5 --modes "QPSK 1/2" --sizes 1024 --sfos 50 --jobs 54 --out analysis/results/streaming_carried_0056/ray5
```
Criterion: `loss carried` in `table.md` at most about 0.2 dB (against 1.05-1.11 dB for grow; 0.72 dB for Rayleigh 5 Hz).

**Result (sim-box job carry56, 200 frames per point, `analysis/results/streaming_carried_0056/`; same noisy samples as the 0054 long run: the grow losses are reproduced exactly):**

| cell | grow | carried |
|---|---|---|
| Rician K = 6 dB 13.4 Hz, QPSK 1/2, 4096 B, 0 ppm | +1.05 dB | **-0.16 dB** |
| Rician K = 6 dB 13.4 Hz, QPSK 1/2, 4096 B, +50 ppm | +1.11 dB | **+0.23 dB** |
| Rayleigh 5 Hz, QPSK 1/2, 1024 B, +50 ppm | +0.72 dB | **-0.02 dB** |

The carried offset removes the fading loss of the two worst cells (within the threshold noise of about +-0.1-0.2 dB at 200 frames). Proposal: the causal receiver uses the grow schedule plus the carried offset after the first burst of a link; the first burst of a link (no carried value) keeps grow. Not yet checked: the AWGN cells with carried (grow is already 0.07 dB there), a header-derived offset for the first burst, a drifting clock.

### 8b. Carried offset: full check (task 0057 item 4, sim-box job carry57b, 2026-11-06; `analysis/results/streaming_carried_0057/`, summary in `summary.md`)

Run: all 66 AWGN and all 48 fading cells of the 0054 grid with `--receivers batch,grow,carried` (`main/`), plus a subset with the extra opt-in receivers `first` (first burst of a link: carry empty and frozen, so exactly grow; no header-derived offset, it would need a clock estimate from the 24-symbol header and is not cheap) and `carried_d05` / `carried_d2` (clock drifts by 0.5 / 2 ppm per burst spacing: 0.5 ppm/min with one burst per minute, 1 ppm/min with one per 2 minutes; the carried history then lags, steady state about 7 spacings = 3.5 / 14 ppm; `StreamConfig.carry` keys `frozen`, `drift`; tests `tests/test_carry_0057.py`). **150 frames per point instead of 200**: the 200-frame run was estimated at about 6 h (AWGN 3.1 h, fading about 2 h at 150 frames, so 5.3 h in total with the subset at 150) and was stopped after 8 minutes; the noisy samples are the same as the 0054 run for the first 150 frames, so the numbers differ from 8a within the threshold noise (ray5 grow +0.92 here, +0.72 there).

| part (cells with a batch threshold) | receiver | max / mean loss vs batch | cells over 0.25 dB | carried minus grow (max / mean) |
|---|---|---|---|---|
| AWGN (66) | grow | +0.20 / +0.063 | 0 | |
| AWGN (66) | carried | +0.15 / +0.020 | 0 | +0.04 / -0.043 |
| fading (25 with both) | grow | +1.00 / +0.170 | 6 | |
| fading (29 carried) | carried | +1.17 / +0.022 | 2 | +0.17 / -0.142 |

19 of the 48 fading cells (Rayleigh with 16/64-QAM and the long Rayleigh cells) have no batch threshold inside the grid; their mean PER over the grid points is identical or at most 0.03 higher for carried (same as grow; `summary.md`).

Subset (loss in dB against batch):

| cell | grow = first | carried | drift 0.5 ppm/burst | drift 2 ppm/burst |
|---|---|---|---|---|
| AWGN 64-QAM 5/6, 7936 B, +50 ppm | +0.12 | +0.09 | +0.09 | **+0.47** |
| AWGN QPSK 1/2, 7936 B, +50 ppm | +0.07 | -0.01 | -0.01 | +0.04 |
| Rician 13.4 Hz QPSK 1/2, 4096 B, 0 ppm | +0.87 | -0.34 | -0.25 | -0.18 |
| Rician 13.4 Hz QPSK 1/2, 4096 B, +50 ppm | +0.88 | +0.13 | +0.13 | +0.13 |
| Rayleigh 5 Hz QPSK 1/2, 1024 B, +50 ppm | +0.92 | +0.19 | +0.19 | -0.16 |

**Verdict: criterion not met, the default stays `grow` (carried stays opt-in).** AWGN passes (carried at most +0.15 dB against batch, never worse than grow by more than 0.04 dB, mean 0.043 dB better). Fading: carried removes the grow loss in the cells that matter (mean +0.17 -> +0.02 dB), but two cells are over 0.25 dB: (1) Rayleigh 13.4 Hz QPSK 1/2 4096 B +50 ppm, +0.56 dB (grow never reaches 10 % PER in the grid; the PER excess of carried is up to 0.12 at the steep part), a genuine small loss; (2) Rician 13.4 Hz 16-QAM 3/4 4096 B 0 ppm, +1.17 dB (grow +1.00), but there the PER curves of batch and carried differ by at most 2 frames of 150 at any point (0.10 against 0.107 on a plateau at the 10 % level), so the threshold jump is a crossing artifact of a flat PER curve, not a loss; judged by the PER curves the cell is equal to batch. Cell (1) alone fails the criterion strictly; the choice (accept +0.56 dB in one fast Rayleigh cell, or investigate) is left to the owner. Drift: 0.5 ppm per burst spacing (the value of the task) costs nothing (identical to carried in every cell, lag 3.5 ppm); 2 ppm per spacing (lag 14 ppm) costs 0.4 dB in 64-QAM 5/6 on long bursts, which the grow schedule alone (+0.12) would not: the carried value must expire before the clock moved by about 4 ppm. First burst of a link: identical to grow (+0.07..+0.92 dB, as in 4a).
