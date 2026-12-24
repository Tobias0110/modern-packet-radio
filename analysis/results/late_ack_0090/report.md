<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0090 R3: why 1024-sample RX blocks give more retries and time-outs in AWGN

Analysis only: no change in `cpp/`, `sim/`, `tnc/` or the receiver. Nothing transmitted, no board used. Redundancy check: no protocol field changed.

Existing: `python3 tools/find_existing.py late ack block` found only `tasks/0069-update58-ack-ready-rule.md` (late ACK and false time-outs, a different cause: the rule A time-out) and `analysis/results/scan_wait_0081/report.md` (the look-ahead floor of short bursts); nothing on the 1024-block effect.
Reused: the loop harness `sim/iqloop` (`run_transfer`, `medium.IqEnv`, `chip.RxStream`, `server.ModemServer`) and its per-attempt log, `modem/parallel.py`, `analysis/results/knobs_0089/summary.md` (the B.3 numbers), `cpp/build.py release` (a scratch copy with debug lines, outside the repository).
New: `analysis/late_ack_0090.py` (`run`, `stats`, `phase`, `phase-stats`), this folder (`stats_*.json`, `phase_stats.json`, `candidate_trace_excerpts.txt`; the raw logs `raw*.json` / `phase_raw.json` are git-ignored).

## Result in four lines
1. **The extra retries are not late ACKs.** In the same seeds (AWGN 30 dB, 1 MB, scan 10 ms, seeds 1-4) the long data bursts that get no answer are **59 at 10 / 1024 against 3 at 10 / 4096** (4 runs; 15 against 0.75 per transfer, mean retries 16.5 against 2.75). Late ACKs (rule A) are 1.5 against 2.0 per transfer, and only on the 40 ms control bursts (see "what is not the cause").
2. **Cause: one burst becomes two search candidates, and the first one fails.** The first candidate gets decoded at once and ends as `HEADER_FAILED`; the second candidate of the same burst (one scan later) decodes the burst fine. The chain's merge rule (`add_candidate`, `cpp/tools/rx_chain.h`) joins two candidates only while the first one is still pending, i.e. when both are made inside **the same `process_block` call**. With 1024-sample blocks (6.8 ms) and a scan of 10 ms (566 z samples = 13.65 ms of effective scan, two blocks) consecutive scans are never in the same block, so every duplicate splits. With 4096-sample blocks (27.3 ms) about 63 % of the consecutive scan pairs share a block and are merged.
3. **The loop counts the failed first result as the burst's verdict.** `IqEnv._find` stops at the first event of the burst whatever its status; the later `PAYLOAD_DECODED` event of the same burst is then an "unattributed event" (25-34 per transfer at 1024, 1-4 at 4096), the sender sees no ACK and retries. The chain itself does decode the burst, as late as always (result delay of the final decode 18.4 ms with a duplicate against 17.9 ms without, long bursts, 10 / 1024). **Same seeds with the loop ignoring `HEADER_FAILED`: 10 / 1024 retries 16.5 -> 2.25, transfer 101.9 -> 91.1 s; 10 / 4096 2.75 -> 1.0, 95.2 -> 94.6 s.** So 10 / 1024 is the best setting once the artefact is removed (91.1 against 94.6 s per MB = 3.7 % less time, about +3 kbit/s on 77 kbit/s).
4. **4096 is at risk, about a third as often, and not through the decode time or the burst end.** Isolated bursts at 32 block phases x 4 repeats (AWGN 30 dB, the loop's chip model with random CFO and sample clocks): the first event is `HEADER_FAILED` in 10 / 1024 **10 % of long and 14 % of short bursts**, in 10 / 4096 **3 % and 6 %**, in 100 / 1024 3 % and 2 %, in 100 / 4096 0 % and 1 %. The burst end's phase against the block grid has no effect (failures by quarter of the phase: 3, 4, 3, 3 for 10 / 1024 long, flat in the others). What counts is where the two scans that see the burst fall against the block boundary.

## Method
* Loop, same seeds, AWGN 30 dB, 1 MB, policy auto, scan 10 and 100 ms with 1024 and 4096 blocks (`late_ack_0090.py run`, 4 seeds, 4 local jobs; the B.3 run had 8 seeds on the sim-box: the 4-seed means here are 16.5 against 2.75 retries per transfer, B.3's 8.96 s against 0.45 s of retry time: the same direction and size class, not the same seeds). The per-attempt log gives for every exchange: the burst end in the receiver's stream (`t_end_rx`), when the result was known (`t_done` = `done_dev` / fs: the end of the block whose processing produced it), the ACK request, the ACK end at the sender (`r_ret`), the time-out (`t_out`) and whether the ACK was late.
* A scratch copy of `cpp/` (outside the repository, not committed) with `fprintf` lines in `rx_chain.h` at edge, new candidate, merge and `demodulate` result, driven by isolated bursts in noise (`late_ack_0090.py phase`): one 7936 B or one 20 B burst (mode 10, rate 0, the two classes of the transfer) at 16-32 phases of the block grid. The decode time is not an input of the server (it decodes synchronously, `timing.py` adds the Pi's numbers afterwards), so an inflated decode time can only shift the harness' ACK times, not the chain's candidates; see "can 4096 show it".

## Per-exchange timelines (summary; `stats_raw.json`, `stats_raw_final.json`)
Burst end in the receiver's stream -> result known (ms), mean (p90, max); 4 seeds, 1 MB:

| class | 10 / 1024 | 10 / 4096 |
|---|---|---|
| long data bursts (7936 B, 523-579 per 4 runs): wait | 16.7 (18.7, 21.6) | 30.0 (31.7, 35.2) |
| long: ACK end at the sender after the burst end, `r_ret` + ACK | 89.1 (92.0) | 102.3 (105.1) |
| long: time-out `t_out` | 210.9 | 210.9 |
| long: unanswered (no ACK, not late), 4 runs | **59** | **3** |
| short control bursts (20 B, 40 ms; 11-12 per 4 runs): wait | 46.2 (50.9, 52.2) | 58.0 (72.0, 72.1) |
| short: `r_ret` (the slot start the sender sees) | 67.2 (72.1) | 79.1 (93.4) |
| short: `t_out` | 108.1 | 108.1 |
| short: late ACKs | 6 of 11 | 8 of 12 |

For long bursts every attempt has 90-100 ms of margin to the 211 ms time-out in both settings: nothing is late. The difference is in the **unanswered** row. Their log records show the loop's `t_done` 0.09 s after the burst start (the `HEADER_FAILED` event, mid-burst) and `t_end_rx` empty (no end known), whereas a good burst's result comes 17-30 ms after its end.

A duplicate in the C++ trace (scratch build; `candidate_trace_excerpts.txt`, core-rate indices, 10 / 1024, 20 B burst):
```
NEWCAND edge=2444616 n0=2446684 rho=0.619   scan_a=610148
DEMOD   status=1 (HEADER_FAILED) ... start=2446657           <- decoded at once, in the same process_block
NEWCAND edge=2444676 n0=2446848 rho=0.623   scan_a=610714    <- next scan (566 z later), the edge only 60 core samples (15 z) further
MERGE   (the first candidate is gone: no merge) ... DEMOD status=6 (PAYLOAD_DECODED) start=2447424
```
The two edge estimates of one burst start differ by a few z samples between the two overlapping scan windows and fall on both sides of the window ownership boundary (`rel < w || rel >= w + s`), so the burst is owned by two consecutive scans (second form seen in other trials: an edge 12-14 ms before the burst start, again in the previous window, with rho 0.38-0.61 against 0.94-0.99 for the true one). The first candidate's n0 is off by 0.3-3.4 ms and its ranking weaker, so its header does not decode. At 4096 the same pair is usually made inside one block call and merged (`MERGE` lines before the single `DEMOD`, second excerpt); when the block boundary falls between the two scans it splits exactly as at 1024 (first excerpt of block 4096).

## What is not the cause (checked)
* **Late ACK / rule A on long bursts:** zero late ACKs on long bursts in either setting, margin 90-100 ms.
* **Short-burst late ACKs** (6 of 11 at 1024, 8 of 12 at 4096 per 4 runs, 1.5 against 2.0 late ACKs per transfer): the look-ahead floor of `scan_wait_0081` fact 6 (wait 46-58 ms against a 108 ms time-out of which the ACK slot leaves about 66 ms): equally present in both settings, and 1024 is the better one (wait 46 against 58 ms). Cost: each such late ACK costs one 41 ms burst retry; 1-2 per MB, about 0.1 s.
* **Decode worker queue, partial headers, `HAND_OVER_MARGIN`:** the result delay of the final decode of a duplicate burst is the same as without a duplicate (long 18.4 against 17.9 ms, short 48.2 against 45.5 ms at 10 / 1024). The `modem_server` has no worker (the probe and the payload decode run on the RX path).
* **The time-out in stream time:** `t_out` is the same in both settings; the loop's late rule fires only for the short bursts above.
* **Block alignment of the burst end** (the task's second suspect): flat in the phase sweep.

## Can 4096 show it?
Yes, from the same mechanism, at about a third of the 1024 rate when the scan is 10 ms, rarely at 100 ms:
* 10 / 4096: 3 % of long and 6 % of short bursts in the isolated sweep (4 and 8 of 128); in the loop 0.75 unanswered long bursts per MB and 1-4 unattributed events per transfer. Estimate: P(duplicate) x P(two consecutive scans fall in different blocks) = (10-14 %) x (566 z / 1545 z per 4096 block = 37 %) = 4-5 %, matching.
* 100 / 4096: 0 of 128 long, 1 of 128 short; the scan window (5660 z) is much larger than the edge jitter, so duplicates rarely straddle a window boundary.
* **Longer decode time:** no effect on the probability. `process_block` runs one block at a time (scan then decode); a RX thread that falls behind processes the backlog block by block, it does not batch several blocks into one call, so the merge condition (same call) is unchanged. It changes only when the result is available. Not tested on the board (no hardware used here); the decode-worker mode of `a1_bench` is not in the loop.
* **A burst that ends near a block edge:** no effect (the phase sweep). The relevant boundary is the one between the two scans that own the burst's edge, about 72 ms (LOOK_Z) after the burst start.
* A block of 4096 samples with a scan period below the block (10 ms) is the exposed combination; a block larger than the scan period merges more, a block smaller than the scan period (1024 with 10 ms) never merges.

## Flaw in the chain, and what the next update should change
1. **The consumer must not take `HEADER_FAILED` (and the other "unfinished" results) as a burst's verdict.** In the loop (`sim/iqloop/medium.py::_find`) the data and probe waits should ignore it and wait for a final result (`PAYLOAD_DECODED`, `HEADER_ONLY`) until the burst's end plus the margin; the same rule belongs in the `Modem` layer's event contract (`docs/cpp-port/modem-server-protocol.md`): HEADER_FAILED is an attempt, not an outcome. This alone brings 10 / 1024 to 2.25 retries per MB and 91.1 s (measured here by a patch inside the analysis script; the repository's `sim/` is unchanged). All published loop rows with scan 10 / 1024 (task 0089 B.3, and R1's rows if made with 1024 blocks) carry this artefact: R1 should be re-run with the loop fix before the table is published (the fixed run is better than the published one by about 11 s per MB at 1024; 4096 gains 0.6 s).
2. **The chain should not split one burst into two candidates.** Options for the receiver change that is planned anyway (cost not measured here): (a) decode a fresh stage-0 candidate only when the scan has passed its n0 by the merge distance (at most one scan period, 10 ms, of extra wait before the first decode; for long bursts it is hidden behind the burst, for the 40 ms control bursts it would add up to 10 ms to the 46-58 ms floor, i.e. at most the same size as the late-ACK margin: to be measured); (b) let a failed stage-0 candidate stay in the merge list for the scan period (the second candidate then replaces it instead of becoming a second decode; the failed one is not reported); (c) make the edge ownership of the scan windows overlap by the edge jitter (a few z samples). (b) is the smallest change and costs nothing on the time axis. Decision for the owner / Matthias with R1.
3. The `Modem` layer should expose the duplicate count (`candidates` against decoded bursts, already in `status()` counts: in a 300 kB run both stations together made 100 candidates at 10 / 1024 against 86 at 10 / 4096 for 49 and 43 transfer attempts, with 8 and 0 `header_failed`) so that the field data show the effect.

Goodput statement: this analysis changes no cap, timer or default. Effect of the finding on published figures: the 10 / 1024 loop rows of task 0089 B.3 are about 3.5 s per MB too slow in AWGN (about 3 kbit/s of 77, fix of item 1; goodput numbers of the other cells were not re-run); 4096 rows lose 0.6 s per MB (0.5 %) to the same effect.

Placement: no hardware or board used; the loop numbers are the Pi's decode model (`timing.py` 'pi') on the PC; four local jobs; no sim-box run (the 8-run grids take 1.5-3 minutes per grid on four jobs).
