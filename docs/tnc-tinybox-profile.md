# Proposed Tinybox / kisshub profile for the OE3TEC packet modem TNC

For the author of Tinybox. Status: proposal of 2026-10-30, tested only against our software channel emulator (no radio yet).
Background: we are building a software-defined narrowband packet modem (single-carrier QAM, 34 kHz channel, 2 m first) with a KISS TCP port.
It sends several AX.25 frames in one radio burst and acknowledges bursts itself; the exchange overhead is about 90 ms, a 272-byte frame
needs 57 ms (best mode) to 380 ms (robust mode at 7 ksym/s) of air time. The timers of the 1200 and 9600 Bd profiles are therefore far too slow for it.

## Values we propose (new profile, name for example `packetmodem`, or the generic profile with these overrides)
| Key | Value | Reason |
|---|---|---|
| `air_baud` | 57600 | Only a static estimate for kisshub's pacing and for the start of T1: one 272-byte frame costs 38 ms in that estimate, a window of 7 about 0.37 s with `txdelay_ms`, which fits under `max_lead_ms`. The real rate runs from 3.5 to 140 kbit/s with the radio link quality, so no single value is right. |
| `txdelay_ms` | 100 | The SDR has no key-up delay; 100 ms is the fixed overhead of one transmission (preamble, header, turn-around: about 90 ms measured). Used only in the air-time estimate. |
| `send_params` | no | The modem does its own listen-before-talk with its own back-off; KISS persistence / slot time are accepted but not needed (the modem maps them, defaults are fine). |
| `max_lead_ms` | 1500 | Must stay above the estimated air time of a full window (0.37 s at the values above), otherwise kisshub hands the frames to the TNC one after another and the TNC cannot put them into one burst. Please keep releasing all frames of a window back to back (our TNC groups frames that arrive within about 10 ms). |
| `paclen` | 256 | A frame (256 + up to 70 bytes of address field with digipeaters) fits one 496-byte codeword. |
| `maxframe` / `maxframe_ext` | 7 / 7 | 7 x 274 bytes = 1.9 kB is one burst of 4 codewords (our maximum burst: 2 kB, 0.16-2.4 s of air time). In the simulation window 7 gives 32 kbit/s, window 4 22 kbit/s, window 1 only 6 kbit/s (64-QAM 5/6 on a clean channel). Modulo 8 is enough. |
| `t2_sec` | 0.15 | Tinybox restarts T2 with every received I frame, which is right: all frames of a burst arrive together, so a short quiet time gives one RR per window. With T2 = 1.5 s the goodput is limited to 4-7 kbit/s whatever the modem does (simulated: 32 kbit/s at 0.1 s, 7 kbit/s at 1.5 s, window 7). 0.15 s is a little above the gap between two bursts of one window (about 0.12 s) so that a window split over two bursts still gets one RR. |
| `t1_min_sec` / `t1_max_sec` | 1.0 / 30 | A window round trip is 0.4-0.6 s at the good modes and 3-6 s at the robust base mode (window 7: 2.4 s of air time alone); T1 = 2 x SRT adapts, the minimum only prevents false timeouts. In the simulation a minimum between 0.3 s and 3 s changes the goodput by less than 10 %. |
| `srt_init_sec` (tinybox.conf) | 1.0 | The first T1 is 2 x 2.5 s = 5 s with the present start value: the first lost window costs 5 s. |

What our TNC does with a window of 4-7 frames of 256 bytes: all frames for the same next hop (first unused digipeater, otherwise the
destination) that are queued when the channel is free go into ONE burst, in order and unchanged; no waiting for more frames. Result of the simulation
(`analysis/results/tnc_aggregate_20261030/`): 1.2-1.95 bursts per kB instead of 4.5-7.8, one RR per window, goodput x1.4 (window 4) to x1.6 (window 7)
at T2 = 0.1 s, a single frame on an idle channel is not delayed. Short urgent frames (RR, UA, DISC) of another next hop are sent first. A burst that
is lost is repeated by the modem within about 0.1 s (radio-level acknowledgement), so AX.25 should rarely see a loss; without that, aggregation would
be worse than single frames from about 2 % codeword loss, which is why your T1 handling is the second line of defence only.

## Test of these values (kisshub -> our KISS server -> frame-level channel emulator, two stations, Tinybox + tbclient, v2.0, 22 dB, fading 5 Hz)
Connect, 8 kB mail transfer (sync) and disconnect all worked with the proposed values: connect at once, transfer 15.7 s (about 980 byte/s; the
emulator sends every frame as its own burst of 0.2 s and loses 5-10 % of them, so this is the unaggregated case), disconnect clean. The same session
with the unchanged 9600 Bd table (maxframe 7, T1 1.5-15 s, T2 0.5 s) needed 88 s and re-connected several times; with the 1200 Bd table (maxframe 4, T1 3-30 s,
T2 1.5 s) it did not finish within 200 s. The link statistics of kisshub (retransmissions 43 %, REJ, ack time 1.3 s)
mostly show the per-frame losses of the emulator, not the profile.

## What Tinybox does not allow (found while testing)
* `t1_min_sec`, `t1_max_sec`: at least 0.1 s (so a T1 below 0.1 s is impossible; not needed); `paclen` 16-256;
  `maxframe` 1-7, `maxframe_ext` 1-127, `n2` 1-50, `air_baud` at least 300 in kisshub (and, as we saw in tbclient's own configuration, at most 115200), `txdelay_ms` 0-10000.
* `srt_init_sec` can be set in tinybox.conf but is not part of the kisshub recommendation, so the clients get 2.5 s unless it is set there.
* The sender never sets the poll bit on an I frame (only on the enquiry after T1). A poll on the last I frame of a window would give an immediate RR:
  in the simulation 30 / 42 kbit/s (window 4 / 7) for any T2 against 22 / 32 kbit/s at T2 0.1 s. Would an option (for example `poll_last = yes`) be possible?
* `air_baud` is one static number; a modem with automatic rate adaptation changes its speed by a factor of 40. If kisshub could take the estimate from the TNC
  (we can offer a KISS SETHARDWARE query for the current mode and rate), T1 would start at the right time at the base mode.

## What we would like from you
1. A kisshub profile for this TNC (or advice how to ship the values above as a profile file).
2. The JSON links file (and `/status`) of a few real sessions of your BBS, with callsigns left out: frame sizes, retransmissions and acknowledgement times are exactly
   what we need to test aggregation against real traffic.
3. The answers to the questions above (poll on the last I frame, `srt_init_sec` in the recommendation, release of a window back to back).

## Result with aggregation and radio ACK (task 0040, 2026-10-30; numbers BEFORE the PER-axis fix of 2026-10-31, re-run below)
Same scenario (connect, 8 kB mail by sync, disconnect; TinyBox + tbclient v2.0 through kisshub, the profile values above), now on the emulator link `radio` (`tnc/radiolink.py`): aggregation (7 frames of a window in one burst, 0.5 s / 2048 byte caps), radio ACK with codeword bitmap and up to 3 immediate retries, loss from the **measured PER curves** (real_threshold_20261028) and Rayleigh fading, 3 seeds per row, time = seconds from the start of the sync until the outbox is empty (real time; harness `tools/tnc_tinybox_run.py`, raw numbers `analysis/results/tnc_aggregator_20261030/tinybox.json`). `single` = same link and loss model, one frame per burst, no radio ACK (this is the fair "unaggregated" reference); `old` = the run of task 0037 (logistic PER, one frame per burst).
| Condition (fixed mode, SNR in 34 kHz, Doppler) | old, task 0037 | single | aggregated + radio ACK | aggregated, ACK also for S/U frames |
|---|---|---|---|---|
| QPSK 1/2 @ 28.3k, 22 dB, 5 Hz | 16.9 s (15.6-18.6) | 7.7 s (7.0-8.5) | **6.2 s** (6.0-6.5) | - |
| QPSK 1/2 @ 28.3k, 12 dB, 5 Hz | - | 16.6 s (13.1-22.7) | 12.3 s (6.6, 6.6, 23.7) | 11.4 s (6.6, 7.1, 20.6) |
| QPSK 1/2 @ 28.3k, 12 dB, 1 Hz | - | 14.3 s (12.1-15.6) | **10.3 s** (8.6-11.6) | - |
| 16-QAM 3/4 @ 28.3k, 20 dB, 5 Hz | - | 22.9 s (9.6, 24.7, 34.3) | **5.4 s** (4.0-7.1) | - |
| automatic rate (Olla), 22 dB, 5 Hz | - | 18.6 s (17.6-20.6) | 10.9 s (15.1, 9.1, 8.6) | - |
Burst counts of the sender side (mean of 3, QPSK 1/2, 22 dB): single 42 bursts for the transfer, aggregated 17 data bursts + 7 ACK bursts with 0.7 retries; at 16-QAM 3/4, 20 dB: 70 bursts against 15 + 6 ACK bursts.
Reading: with the **same loss model** aggregation gives 1.2x (clean) to 4x (lossy, faster mode) shorter transfers; the old figure of 15.7-16.9 s was mostly the logistic curve's higher loss, not unaggregated traffic as such (single on the new tables: 7.7 s). The spread between seeds in the lossy rows is real (one seed has a T1 time-out in AX.25: 23.7 s in the 12 dB row), n = 3 is too few for more than the direction. In the automatic mode the controller starts at the base mode (7.075 ksym/s) and needs ACK reports to climb: the sync takes longer than at a fixed fast mode; start value and probing are open questions. The proposed profile values worked unchanged: no re-connect, no T1 problems beyond the one above. The conditions are not the "9600 Bd table" or "1200 Bd table" runs (not repeated).
Caveat: emulator only, no collisions, no LBT, 50 ms receive latency assumed.

### Re-run after the PER-axis fix (task 0045, 2026-10-31)
The tables above were made **before the PER-axis fix (2026-10-31)**: the emulator read the measured PER table as Es/N0 although its axis is SNR in 34 kHz, which made the payload 0.8 / 3.8 / 6.8 dB too good at 28.3 / 14.15 / 7.08 ksym/s. Same harness, same limits (2048 B / 0.5 s), seeds 1-3 (rows at 20 dB and 12 dB / 5 Hz: seeds 1-9), real time, mail 8 kB; goodput = 8000 B x 8 / sync time. Raw numbers `analysis/results/tnc_aggregator_perfix_20261031/tinybox.json`, comparison `analysis/results/tnc_perfix_0045/report.md`.
| Condition | single (before fix -> after) | aggregated + radio ACK (before -> after) | aggregated, ACK also for S/U (before -> after) |
|---|---|---|---|
| QPSK 1/2 @ 28.3k, 22 dB, 5 Hz | 7.7 s (8.3 kbit/s) -> 7.6 s (8.4) | 6.2 s (10.3) -> 6.4 s (10.0) | - |
| QPSK 1/2 @ 28.3k, 12 dB, 5 Hz | 16.6 s (3.9) -> 15.7 s (4.1), n = 9 | 12.3 s (5.2) -> 9.0 s (7.1), n = 9 | 11.4 s (5.6) -> 9.4 s (6.8), n = 9 |
| QPSK 1/2 @ 28.3k, 12 dB, 1 Hz | 14.3 s (4.5) -> 17.2 s (3.7) | 10.3 s (6.2) -> 10.3 s (6.2) | - |
| **16-QAM 3/4 @ 28.3k, 20 dB, 5 Hz** | **22.9 s (2.8) -> 24.5 s (2.6), median 15.1 s, range 6.1-71.6 s, n = 9** | **5.4 s (11.9) -> 6.5 s (9.9), median 5.1 s, n = 9** | not run -> 5.2 s (12.2), n = 9 |
| automatic rate (Olla), 22 dB, 5 Hz | 18.6 s (3.4) -> 17.7 s (3.6) | 10.9 s (5.9) -> 13.9 s (4.6), range 4.5-27.7 s | - |
At the new burst defaults (7936 B / 3 s, n = 3, 20 dB 16-QAM 3/4): single 15.8 s, aggregated 6.7 s, aggregated + `urgent` 7.7 s (the 8 kB mail fits one window, so the limits do not bind). Every change lies inside the scatter of the real-time harness (a T1 time-out costs 10-50 s); the old 22.9 s / 5.4 s pair stays as published, the new pair is 24.5 s (median 15.1) / 6.5 s (median 5.1): aggregation is 3.8x (mean) / 3.0x (median) faster, the direction and the size of the gain are unchanged. No `gave_up` in 81 runs.

## Questions for the author about throughput (planning update 37; the letter to the author with all questions is `docs/tinybox-author-letter.md`)
Our study (`analysis/results/burst_size_0044/report.md`) says the client's window, not our burst limit, decides the speed of a connected-mode client: window 7 with 256-byte frames reaches about 30 kbit/s at 64-QAM 5/6 (15 at QPSK 28.3 k), modulo 128 with selective reject (window up to 127) about 70 kbit/s. Please tell us: (1) does Tinybox use **modulo 128** (kisshub has `maxframe_ext` up to 127) and **selective reject** (SREJ) in practice, and is it selected per link (SABME) or only by configuration; (2) does it implement **XID** negotiation (AX.25 v2.2, I field length, window); (3) the `paclen` it uses and whether it can use a larger one (our TNC takes frames up to 7902 bytes; many other stations stay at 256); (4) the poll bit on the last I frame and `srt_init_sec` as asked before.
