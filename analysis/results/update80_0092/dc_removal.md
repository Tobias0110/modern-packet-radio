<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0092 A: the receiver DC removal (acceptance)

Design, code places and deviations: `docs/cpp-port/review-package-0092.md` section A. Reference `analysis/rx_dc.py` + `analysis/rx_v1.py` (`DC_REMOVE`,
`DC_FIT`, `DC_FIT_TOL`), port `cpp/src/rx/dc_remover.*` + the payload stage of `cpp/src/rx/demodulator.*`, gate in `cpp/tools/rx_chain.h`.
**Redundancy check:** no protocol field changed.

Reused: `analysis/rx_dc_line_0091.py` (extended: `wander`, `run92`, `report92`), the L captures of task 0091 (`bench/hat_0091_caps/`, read only),
`analysis/demod_port_0075.py`, `cpp/tools/tx_burst_hash`, `a1_bench`, `HeaderSweep` / `LayoutSweep`.

## 1. Summary
| check | result |
|---|---|
| static line -54.6 dBFS (the chip's RX DC, TX off), both receivers, QPSK 1/2 and 64-QAM 5/6 | **penalty < 0.05 dB** against DC-free (without the removal: no 10 % point, PER 100 % up to +12 dB) |
| measured line of Ct (tx_enable on, driver off: the product's idle since decision (4) of update 80; -54.8 dBFS with its wander) | **0.20 dB (QPSK 1/2), 0.15 dB (64-QAM 5/6)**, both receivers: **above the 0.1 dB target** (section 3) |
| measured line of C (enabled-idle corrected, the old idle; -50.7 dBFS, wander +-2 dB) | **fails**: QPSK 1/2 no 10 % point (PER 45 % / 32 % at +12 dB), 64-QAM 5/6 4.45 / 4.55 dB; the state's floor is +15.7 dB anyway |
| DC-free long streams (run92 "none", removal on against off) | < 0.05 dB both receivers; decodes 1066 / 1068 (C++ QPSK), 1010 / 1005 (C++ 64-QAM), 1061 / 1061 and 1024 / 1025 (Python) of 1600 |
| vector set (`--suite Vectors`, C++ switches on) | 16 / 16 pass, `dc_removal.json` bit-identical (worst 0), column fits nv 6.6e-16, weights 1e-14 |
| 597 TX burst hashes | identical to the base build |
| differential checker 3000 (seed 75077, chunk 20) / 300 ASan (seed 75078, chunk 10) | PASS with the DC regressor off and on; **identical counts on DC-free cases**; also PASS with a -15 dBc line (`DEMOD_PORT_RX_LINE_DBC`) |
| DC regressor alone on 113 short DC-free recordings (Python) | outcomes 113 / 113 unchanged, payload SINR mean **-0.010 dB**, header 0 |
| `a1_bench` worker mode, ASan build, PC | every data and ACK burst decodes in all 18 default cases (section 5) |
| `LayoutSweep` + `HeaderSweep` `--only slow --data-cases=3000` before / after | 2 passed, 23701 checks each; output text identical |
| cost | stage: 4 operations per sample, PC RX thread +0.0004 of a core, Pi estimate +0.001 of core 3; regressor: data decode +2.3..2.6 % |

## 2. The time constant (A.1 (c))
`DC_TAU_S = 2 s` (`DC_TAU_CHUNKS = 442` chunks of 1024 samples at 226.4 kS/s), after a plain mean of the first chunks (w = 1/k until k = 442).
Data: `python3 -m analysis.rx_dc_line_0091 wander` on the L captures (150 kS/s, 9 captures of 10 s per TX-off state, 3 of C, 6 of C through the loop cable),
file `dc_line/wander.json`. The estimator (the stage's update, the 26-chunk lag of the frontier at scan 10 ms) against the 100 ms centred mean of the line:

| state | DC (dBFS) | floor (dBFS/Hz) | residual (dBFS), tau = 0.03 / 0.1 / 0.3 / 1 / 2 / 3 / 5 s |
|---|---|---|---|
| A (TX off) | -54.6 | -127.6 | -99.0 / -99.6 / -99.6 / -98.7 / **-97.9** / -97.4 / -96.8 |
| Ct (driver off; product idle) | -54.4 | -127.2 | -99.2 / -99.9 / -100.1 / -99.6 / **-98.9** / -98.3 / -97.6 |
| Bt (driver off, uncorrected) | -55.1 | -127.2 | -98.9 / -99.6 / -99.7 / -99.1 / **-98.6** / -98.3 / -97.8 |
| C (enabled-idle, corrected) | -52.0 | -111.8 | -54.0 at every tau (the line moves within 100 ms) |
| C, loop cable | -47.3 | -92.4 | -34.3 at every tau |

- The in-channel noise of A is -83.1 dBFS (28.3 kHz): the residual at 2 s is **15-16 dB below it** in the TX-off and driver-off states.
- The residual is flat over tau from 0.03 to 5 s (within 3 dB): the frontier lag (118 ms) and the line's 1/f wander (low-frequency PSD of the line
  about -96 dBFS/Hz at 0.1-0.3 Hz, -123 dBFS/Hz at 30-50 Hz) set it, not tau. A shorter tau gains at most 1.2 dB (0.3 s).
- The white-noise variance of the estimate at 2 s: N0 / (2 tau) = **-133.6 dBFS**, negligible.
- **Reason for 2 s within the flat range:** an ungated signal (a burst the gate does not know, e.g. a strong burst whose header failed beyond the 8320
  samples after its edge) moves the estimate by its length over tau, so the longer tau is the robust one; the owner asked for "a few seconds"; slower
  than the line's second-by-second wander would be pointless (the residual does not improve), faster than the thermal drift (minutes) as asked.
- **Finding (a requirement for the `Modem` layer):** with tau = 2 s a DC *step* takes seconds to follow. It appeared when one `modem_server` was reused across
  trials with lines of different phase (the second trial started with the first one's estimate). The product must not fold chunks while its own TX runs or
  across an RX gain change (a new gain is a new line): hold the stage (exclude the TX interval; restart or re-seed it after a gain change). Not built: the chain
  tool has no TX / gain events; listed as open.

## 3. The DC simulation (A.3, first item)
`python3 -m analysis.rx_dc_line_0091 run92 --jobs 54 --bursts 200` on the sim-box (1058 s), `report92`; files `dc_line/table_cpp_py.json`,
`penalties.json`, `summary.md`. Per burst (seed `[137, 92, mode, b]`): 250 user bytes, the station clocks of the loop harness, 3 s of noise lead (the
estimate settles), Es/N0 at the AWGN threshold + (-1.5, -0.5, 0.5, 1.5, 3, 5, 8, 12) dB, 200 bursts per point, a fresh receiver per burst. C++:
`modem_server` at 150 kS/s (the HAT's rate as built), scan 10 ms, block `RX_BLOCK_DEFAULT` (1024), V3b on. Python: `rx_v1.receive` at 226.4 kS/s. The line is
scaled to the trial's noise density with the line-to-floor ratio of the captures (state A's floor); "ct" / "c" take a random 3.4 s piece of a measured
trajectory (100 Hz, `dc_line/line_traj.npz`, 83 kB), "c" scaled to -50.7 dBFS. Penalty = shift at 10 % PER of the reference curve (same receiver, no line,
removal on), 0.05 dB grid, the interval is the likelihood interval of the shift.

| receiver | condition | removal | QPSK 1/2 | 64-QAM 5/6 |
|---|---|---|---|---|
| C++ | no line | off (against on) | < 0.05 (-0.05..0.05) | < 0.05 (-0.05..0.10) |
| C++ | static -54.6 dBFS | off | no 10 % point (PER 100 % at +12 dB) | no 10 % point (PER 100 % at +12 dB) |
| C++ | static -54.6 dBFS | on | **< 0.05** (-0.05..0.05) | **< 0.05** (-0.05..0.05) |
| C++ | measured Ct | on | **0.20** (0.15..0.25) | **0.15** (0.10..0.20) |
| C++ | measured C, -50.7 dBFS | on | no 10 % point (PER 45 % at +12 dB) | 4.45 (4.35..4.55) |
| Python | no line | off (against on) | < 0.05 (-0.05..0.05) | < 0.05 (-0.05..0.05) |
| Python | static -54.6 dBFS | on | **< 0.05** | **< 0.05** |
| Python | measured Ct | on | **0.20** (0.15..0.25) | **0.15** (0.10..0.20) |
| Python | measured C, -50.7 dBFS | on | no 10 % point (PER 32 % at +12 dB) | 4.55 (4.45..4.65) |

**Readings:**
1. The static line, the task's condition, passes in both receivers with margin. Without the removal no burst decodes (as in the L captures).
2. **Ct misses the 0.1 dB target (0.15-0.20 dB).** In a 50 ms window after 3 s of lead, the stage leaves the line's slow wander at -10..-27 dB of the
   in-channel noise as a burst mean (the frontier lag and the 1/f wander: section 2), plus about -20 dB within the window. The burst regressor takes out
   the mean only when it lowers the leave-one-out error by `DC_FIT_TOL` = 10 %, i.e. when the residual is above about -10 dB of the noise. Part of the
   in-window variation is the trajectory's own measurement noise (a 10 ms mean of the capture: -24.5 dB of the in-channel noise), an artefact of the method
   worth about 0.02 dB.
3. **The tolerance study (Python only, the same trials):** `RUN92_DC_FIT_TOL`, files `dc_line/tol_0/`, `dc_line/tol_0.02/`.

   | DC_FIT_TOL | Ct QPSK 1/2 | Ct 64-QAM 5/6 | DC-free cost QPSK / 64-QAM (decodes of 1600, on against off) | static |
   |---|---|---|---|---|
   | 0.1 (the code) | 0.20 (0.15..0.25) | 0.15 (0.10..0.20) | 0 / 0 dB (1061 / 1061, 1024 / 1025) | < 0.05 |
   | 0.02 | 0.15 (0.10..0.20) | < 0.05 (0.00..0.10) | 0 / up to 0.05 dB (1060 / 1061, 1017 / 1025) | < 0.05 |
   | 0 | 0.10 (0.05..0.20) | 0.05 (0.00..0.10) | 0.05 / 0.05 dB (1055 / 1061, 1015 / 1025) | < 0.05 |

   A lower tolerance halves the Ct penalty and costs up to 0.05 dB on a DC-free stream (the column is then chosen on noise). **Not changed: an owner's
   choice.** The product always has the chip's line, so for the product 0.02 or 0 is the better value; the "DC-free stream changes no outcome" condition
   holds only at 0.1. A change is one generated constant (`rx_v1.DC_FIT_TOL` -> `RX_DC_FIT_TOL`) and needs the C++ rows of this table, the checker and
   the vectors again (about 40 min on the sim-box). Goodput: 0.1-0.15 dB at the threshold is worth well under 1 % of a row's goodput (the OLLA ladder steps
   are 1.5-3 dB); the loop rows of the main session will show it.
4. **C fails, and cannot be met by this design.** The C line moves within 100 ms by -53 dBFS (5 dB below its mean power, a random walk of a few Hz): the
   stage cannot follow it (by design it only learns between bursts) and one constant per burst cannot either; header stages fail too (4 of 8 trials at +3 dB
   ended `HEADER_FAILED`). State C also has a +15.7 dB higher floor (the TX driver noise, 0091 L), so the receiver there is 16 dB worse anyway. Under the
   owner's decision (4) of update 80 (driver off after each TX; `tx_enable` kept on) the receiver idles in Ct, which passes the static and almost the wander
   target. If an RX in state C is ever needed (full duplex), it needs a DC tracker inside the burst (a per-window constant in V3b: review package A.5 item 1)
   and does not reach the Ct sensitivity anyway.

## 4. A DC-free stream (A.3, second item)
- **Vector set:** `modem_tests --suite Vectors` (release, C++ switches on, the vectors made by the Python receiver with its switches off): 16 / 16 pass with
  the same reported errors as before; `dc_removal.json` (new) bit-identical.
- **597 TX burst hashes** (`tx_burst_hash`): identical to the base build `21bcf4e` (the TX does not change).
- **Differential checker** (`analysis/demod_port_0075.py`, both sides switched by `DEMOD_PORT_DC_FIT`; files `checker/*/report.md`):

  | run | result | counts (found / header_ok / payload_decoded / codewords_ok / user bytes) |
  |---|---|---|
  | 3000, seed 75077, chunk 20, regressor off | PASS | 3023 / 2910 / 2359 / 2889 / 711727 |
  | 3000, regressor on | PASS | **identical** |
  | 3000, regressor on, -15 dBc line at the receiver's DC | PASS | 3019 / 2885 / 2349 / 2838 / 698909 (the line costs some bursts in both receivers alike) |
  | 300 ASan, seed 75078, chunk 10, off | PASS | 299 / 286 / 233 / 282 / 62678 |
  | 300 ASan, on | PASS | **identical** |
  | 300 ASan, on, -15 dBc line | PASS | 299 / 283 / 232 / 283 / 62690 |

  The checker runs without the stage (a) on both sides (`python_receive` forces `rx_v1.DC_REMOVE` off): it compares the demodulator.
- **SINR change of the estimator, DC-free** (`dcfree_sinr.json`, 120 checker-style short recordings, 113 with bursts, Python):
  - the regressor alone (tol 0.1): outcomes 113 / 113, payload SINR mean **-0.010 dB** (68 bursts; single bursts up to 0.67 dB either way from changed
    discrete choices), header 0 (no header fit): **below the expected 0.05 dB**;
  - the stage and the regressor on these short recordings (20-60 k samples, shorter than the frontier lag: the estimate is the start-up value, one chunk's
    mean): 112 / 113 (one ACK at 0.6 dB header SINR lost its header), payload -0.09 dB, header -0.08 dB. The first start-up rule (ungated mean of the first 4
    chunks) gave header -0.25 dB (max 3.4 dB) here, because a burst in the first 18 ms entered the mean: replaced by the quietest-chunk rule (`d4ae4d6`).
    Short recordings are not the product's case; the long-stream rows of section 3 ("no line", < 0.05 dB) are.

## 5. Worker mode and the slow sweeps (A.3, fourth and fifth items)
- `a1_bench --rx-core 3 --worker-core 2` (real time; `--fast` refuses worker mode), ASan + UBSan build of the final A + B code (block 1024, scan 10 ms, both
  DC parts on), PC: all 18 default cases (idle, modes 0 / 6 / 10 x 7936 / 2048 / 512 B, the 1-byte bursts, 10:max:1, 10:max:2, the four sensitivity lines):
  **every data and ACK burst decodes** (`data n/n ack n/n bad 0 drop 0`, `all_ok` 1 in every case), no sanitizer report, exit 0. Placement: PC, not product
  configuration (SCHED_OTHER, the FIFO requests refused); this is the functional check of Matthias's point 4, not a timing.
- Slow sweeps `modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000`: before (base `21bcf4e`, PC, 7 min) and after (A + B
  code, sim-box): 2 passed, 23701 checks each, the status tally and the exhaustive count (87956 cases, 747956 codewords, 0 failures) identical.

## 6. Cost (A.1 (c))
- Stage: per sample 2 float subtractions and 2 double additions (during the start-up, about 0.12 s, also the raw sum and power), a few operations per chunk of
  1024. PC: `a1_bench --fast --worker-core -1 --cases idle --span 30`, RX thread 0.0669 / 0.0669 -> 0.0672 / 0.0674 of a core (+0.0004). **Pi estimate:
  +0.001 of core 3** on A1 (0.318 / 0.321 at 4096 today, limit 0.95); the Pi check in the product placement is the main session's.
- Regressor: the pilot-pass selection trains 8 candidates instead of 4; data decode on the PC +2.3 to +2.6 % (10:7936:0 33.7 -> 34.5 ms, 0:7936:0 152.1 ->
  155.8 ms, 6:512:0 5.37 -> 5.48 ms; ACKs unchanged). On the Pi with the `pi4_batch_neon` decode model that is about +2 ms on a 64-QAM 5/6 7936-byte decode
  (about 71 ms) and +5 ms on a QPSK 1/2 one: **goodput effect estimated below 0.3 kbit/s** on the fastest row, less elsewhere (the decode sits between the
  burst and its ACK). The loop rows will measure it.

## 7. The 10 ms moving-average block of the L sweep (A.4)
`bench/hat_0091_weak.py --dc-block ma10` subtracts the **10 ms** moving average (1500 samples at 150 kS/s; the 0091 report calls it a "10-sample" block,
which is a slip): a high-pass with a notch at DC, -3 dB at about +-44 Hz, equivalent width 100 Hz. Our single carrier has its energy across +-14 kHz including
DC, so the filter removes 100 Hz / 28.3 kHz = 0.35 % of the signal power (-24.5 dB) as a distortion the equaliser cannot undo. At the AWGN threshold that
costs **about 0.02 dB for QPSK 1/2** (Es/N0 2.0 dB) and **about 0.8 dB for 64-QAM 5/6** (17.3 dB). So the absolute QPSK 1/2 thresholds of L (-114.7 dBm at
50 % PER) include about 0.02 dB of the filter's penalty (negligible); the 64-QAM sweep had no threshold (bound only). The relative +16 dB of the TX driver noise
is not affected (the same filter in every state). The stage of this task notches about 1 / (2 pi tau) = 0.08 Hz wide and the regressor one constant per
burst, which is why they cost nothing on a DC-free stream.

## 8. Switches for the loop rows and the Pi check (main session)
- `modem_server` and `a1_bench`: both parts on by default (`RX_DC_REMOVE_DEFAULT`, `RX_DC_FIT_DEFAULT`). Environment: `MODEM_DC=0|1` sets both,
  `MODEM_DC_STAGE=0|1` the stage (a), `MODEM_DC_FIT=0|1` the regressor (b) (these two override `MODEM_DC`). Block default 1024 (`RX_BLOCK_DEFAULT`), scan 10 ms.
- `sim/iqloop/server.py` and `run.py` keep their own defaults (block 4096, scan 100 ms): pass the product's values explicitly.
- The Python receiver: `rx_v1.DC_REMOVE`, `rx_v1.DC_FIT` (default off), `rx_v1.DC_FIT_TOL`.

## 9. Open points
1. `DC_FIT_TOL` 0.1 / 0.02 / 0 (section 3, reading 3): the owner's choice; the Ct penalty is 0.15-0.20 dB at 0.1.
2. The Python defaults `DC_REMOVE` / `DC_FIT` stay off (review package A.5 item 3): switching them on changes the outputs of seven vector generators and
   short-recording tests; decide with the main session's full suite.
3. The `Modem` layer must hold the stage during its own TX and across RX gain changes (section 2, finding).
4. State C (TX driver on while receiving) is not covered by this design (section 3, reading 4).
5. Where the stage lives, and the gate helpers: Matthias (review package A.2).
