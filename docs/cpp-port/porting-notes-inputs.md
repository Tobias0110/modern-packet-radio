# Porting notes: inputs for the C++ budget (task 0052 item 2c)

Question: is it worth skipping the payload decode of bursts that are not addressed to the station (receive filter on the header's destination
hash) on the NanoPi, at the price of losing monitoring (KISS monitor use, digipeater next-hop frames, native `foreign` messages)?
The Python receiver already makes the choice cheap to state: `tnc.radiolink` delivers foreign bursts with the filter off (default, "monitor") and
drops them after the header with the filter on (`--rx-filter on`, SETHARDWARE 0x11, native SET key 8).

## 1. How many foreign bursts did the field recordings hold?

**None. Every decoded burst of every field recording was sent by our own test transmitter** (source `OE3TEC`, destination hash 0xFFFF = broadcast, the
sounder / test-payload frames). Counts, from `analysis/results/field_*/field_check.json` (`callsigns`, `bursts_found`) and the recording sizes:
41 recordings of the field days 2026-10-23 to 2026-11-01 (RTL-SDR and HackRF, 1.98 h in total), 45 443 detected bursts, one source callsign
(OE3TEC) in all of them, destination hash 0xFFFF in the 114 bursts of a 20 s slice that was decoded again for the timing below. One 2026-11-01
recording (112500Z) holds no frame v1 at all (0 bursts). **Foreign bursts per hour: 0 measured.** The 2 m data segment was empty apart from our
transmitter on every run, so these recordings say nothing about real channel loads; the budget below is therefore a CPU model, not a count.

## 2. CPU cost of a foreign burst in the Python receiver

Method: `analysis.rx_v1.receive` on a 20 s slice (t = 20 .. 40 s, 4.53 MS at 226.4 kS/s) of `rec_rtlsdr_20261101T135037Z.cf32` (Site A, -10 dBm,
all 11 ladder modes, 114 bursts, 17.5 s of air = 87 % occupancy, mean burst 153 ms), one thread (`OMP_NUM_THREADS=1`, `time.process_time`),
desktop CPU Intel i5-4570S 2.9 GHz (2013). "Header only" = same call with the payload stage skipped (sync, header equalizer, header Viterbi, CRC;
what a receiver that drops foreign bursts after the header does). Resampling to 226.4 kS/s is not included (done in the SDR front end chain).

| Stage | CPU s for the 20 s slice | per burst | per second of air |
|---|---|---|---|
| Burst search (`rx_v1_sync.detect`, runs over every sample, also on an empty channel) | 2.0 | | 0.10 s per second of channel time |
| Header (refine, equalizer, Viterbi, CRC) | 0.88 | 7.7 ms | 0.050 s |
| Payload (matched filter, equalizer, tracking, Viterbi decode of the K = 7 code, CRC) | 3.61 | 31.7 ms | 0.206 s |
| Whole receive | 6.49 | | |
| Header only (search + header) | 2.88 | | |

The slice has the ladder's modes in equal numbers, so the payload cost is the average over all modes, not what a field day with 64-QAM 5/6 bursts of
7.9 kB would give (those are the most expensive per burst, not per second of air: Viterbi work is proportional to the coded bits, i.e. roughly constant per codeword).

Share of ONE core of this desktop CPU that foreign traffic costs, by channel occupancy `o` of foreign bursts (cost per second = coefficient x `o`):

| Occupancy by foreign bursts | header only (filter on) | header + payload (monitor) | saved by the filter |
|---|---|---|---|
| 10 % | 0.5 % | 2.6 % | 2.1 % |
| 50 % | 2.5 % | 12.8 % | 10.3 % |
| 90 % | 4.5 % | 23.0 % | 18.5 % |

plus the constant burst search of 10 % of a core regardless of traffic. CPU seconds per foreign burst of 153 ms: 0.039 s (monitor) against 0.008 s
(filter). In words: skipping foreign payloads saves about 0.21 CPU s per second of foreign air in the Python receiver, i.e. a fifth of a desktop core at a
fully loaded channel. Python / NumPy numbers; the C++ ratio between header and payload will differ (the Viterbi decoder in C++ is much faster than the Python batch
path, the search and equalizer less so), so the colleague should re-measure the ratio on the NanoPi before deciding. What the filter costs: no
monitoring of other stations' frames, and no digipeater next hops that are not a local call or an alias (aliases are accepted with the filter on:
WIDE1, RELAY as aux entries of the local call list).

Reproduce: the timing script is a 25-line wrapper around `analysis.rx_v1.receive` (see the method above); the recordings stay out of git.
