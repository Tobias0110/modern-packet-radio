# Bench latency measurements at RF level (task 0053 item 2): plan for the owner

Nothing is decoded: the radio chain's own timing is measured with an energy detector. The C4 cabling stays as it is: HackRF on the Wilkinson common port,
output 1 -> pad A (30 dB) -> Lime TX, output 2 -> pad B (30 dB) -> Lime RX; no antenna, no switch, no RTL-SDR. Both radios on USB of this PC. All commands
are conducted tests (`--transmit --conducted`); without `--transmit` every tool is a dry run that opens no device. Gains are set to the minimum first
and the TX streams are closed (HackRF) or stopped (Lime) after each burst. Do not run anything else on the radios at the same time.
Not measured here (already in `docs/test-plan.md` task 0038 items 2 and 3): HackRF API timing, first RF sample 184 ms after activateStream at x13, RX restart
35 ms after its burst, the clock offset (not wanted).

## Levels (nominal, from `bench/operating_point.json`, `bench/combiner_paths.json`, C4 of `docs/hardware/bench-combiner-setup.md`)
| Where | dBm | Basis |
|---|---|---|
| Lime TX port, steps a-c (gain 40) | -20.0 | operating-point table |
| at the HackRF input (Lime TX -> output 1 -> pad A -> common, 32.7 dB) | -52.7 | limit -5 dBm, 47.7 dB margin |
| at the Lime RX from its own TX (on-board coupling 66.2 dB) | -86.2 | C4 loopback |
| HackRF TX port, steps b, c (VGA 26, AMP off) | -35.0 | HackRF table, as the 0038 item 3 loop |
| at the Lime RX from the HackRF (common -> output 2 -> pad B, 32.8 dB) | -67.8 | `hackrf_to_lime_rx` |
| Lime TX port, step d | -58.8 ... -10.1 | gains 0, 10, 20, 30, 40, 50 |
| at the HackRF input, step d | -91.5 ... -42.8 | same minus 32.7 dB; SNR in 34 kHz 14 ... 47 dB |
Receiver settings: Lime RX gain 50 (floor -121 dBm in 34 kHz), HackRF RX LNA/VGA 32/20 for b and c (floor -99.7 dBm), step d picks the HackRF gain pair
per level (16/16, 32/20, 40/30 of C4) so that the burst stays at or below -16 dBFS RMS. Burst-only tests; the bursts of b-d are frame v1 with the callsign
OE3TEC in the header, the probe and marker bursts of a and c are plain tones (conducted only).

## Step 0: dry runs (1 minute, nothing opens)
`python3 -m bench.latency_lime_tx --reps 50` and `python3 -m bench.latency_echo --direction both --reps 30` and
`python3 -m bench.latency_blind --reps 20` and `python3 -m bench.latency_ladder --raw /tmp/latency_raw` print the plan and the levels above.

## Step a: Lime TX trigger to RF (about 3 minutes; only the Lime is opened)
`python3 -m bench.latency_lime_tx --transmit --conducted --reps 50 --lead-ms 100 --raw /tmp/latency_raw`
50 bursts with a hardware time stamp (writeStream with HAS_TIME, stamp = getHardwareTime() + 100 ms) and 50 without (submit "now"), each seen by the Lime
RX; latency from stamp / submit to the first RF sample, one hardware clock. If the driver refuses or ignores time stamps the tool says so and falls back
(see `info` in the result); that is a result too. Optionally a second run with `--lead-ms 20,50,100` (about 6 minutes).
Send back: `bench/results/latency_lime_tx_<date>/` (results.json).

## Step b: echo tests, the Lime RX is the observer (about 5 minutes; both radios)
`python3 -m bench.latency_echo --transmit --conducted --direction both --reps 30 --raw /tmp/latency_raw`
b1: Lime burst, the HackRF listens and answers on power fall; b2: HackRF burst, the Lime answers. Turn-around end of burst to start of answer, seen at the
Lime RX, plus the API-call-to-RF latency of each side. The detector hold (3 ms) is part of the turn-around (a column without it is in the result).
Send back: `bench/results/latency_echo_<date>/`.

## Step c: HackRF blind time after its own TX (about 3 minutes; both radios)
`python3 -m bench.latency_blind --transmit --conducted --reps 20 --raw /tmp/latency_raw`
The HackRF sends a burst while the Lime sends a train of 2 ms markers; the first marker the restarted HackRF RX contains (found by the marker interval
pattern) against the end of the HackRF burst at the Lime RX gives the blind time to about 0.5-6 ms.
Send back: `bench/results/latency_blind_<date>/`.

## Step d: known-level ladder for the test excerpts (about 5 minutes; both radios)
`python3 -m bench.latency_ladder --transmit --conducted --raw /tmp/latency_raw --gains 0,10,20,30,40,50 --bursts-per-mode 3`
Per Lime gain step: all 11 modes x 3 symbol rates x 3 bursts (250 bytes, 14.5 s; the TX repeats the cycle until its duration ends, about 127 bursts), recorded by the HackRF with `analysis.record --device hackrf` at the device rate 2.0376 MS/s and decimated to 226.4 kS/s afterwards (with the decimation in the read loop the HackRF lost samples without an overflow report while the Lime ran: bench 2026-11-04). `--recheck` re-analyses the recordings in `--raw` without opening a device.
The recordings (about 45 MB per step after decimation; about 380 MB at the device rate while one step runs, in the tmpfs `/tmp`) stay in `/tmp/latency_raw` and are NOT committed or sent; the tool checks level, burst count and clipping and
writes the small results.json. Keep `/tmp/latency_raw` until item 7 (`tools/make_excerpts.py`) has cut its excerpts.
Send back: `bench/results/latency_ladder_<date>/`.

## Step e: one table
`python3 -m bench.latency_analyze --out bench/results/latency_summary_<date>`
Median, p90, max (and min, missed) per path in ms, as `summary.md` and `summary.json`. Send back the four result folders (or just this one plus them).

## If something looks wrong
- A tool stops with an error: Ctrl-C is safe (radios are muted and closed in a finally block); report the message.
- `no echo` / `markers not matched` rows: the levels above are too low or high for the real cabling; send the results.json, the thresholds are in it.

## Results of the run on 2026-11-04 (combiner bench C4, conducted)
Summary: `bench/results/latency_summary_20261104/summary.md`; details in `docs/test-plan.md` section "Task 0053 item 2: bench run".
