# Items 6, 7, 8 of task 0046 (analysis only; recordings not committed)

Update after item 0 was settled (conducted re-check 2026-11-01, `bench/results/direct_recheck_20261101T164757Z`): the powers of 2026-11-01 are real (nominal +about 1 dB at the Homemade1 output, antenna-cable loss unknown, the same on all days); the days 10-25/26 (through switch RF3) were about 11-13 dB below their labels ("-10 dBm" was about -21 dBm, "0 dBm" about -12 dBm). Numbers below use today's nominal powers; 10-25/26 values are corrected for that offset where stated.

Scripts (all `items678_*.py` here; survey 78 s on the PC, 4 jobs via `modem/parallel.py`; the rest seconds; nothing went to sim-box, nothing needed it): `survey` (band, clip events, carriers of all 49 recordings), `station`, `blanker`, `mobile`, `tables`. Data: `items678_survey.json`, `_station.json`, `_blanker.json`, `_mobile.json`, `_noise.csv`, `_headline.csv`, plots `_beacon_spectrum.png`.

## Item 6: the "unknown station near 144.9 MHz" is a periodic beacon at 144.962 MHz

| Property | Value |
|---|---|
| Frequency | 144.9622 MHz (+-0.3 kHz; 144.9619-144.9626 over 6 events). Not 144.9: nothing is at 144.900 in row 37 (no narrow carrier at all outside the own channel; the max-hold bumps at 144.93, 144.94 and 145.04 MHz are products of the clipped ADC) |
| Bandwidth | 8.5-8.8 kHz at -10 dB, 11.2-11.5 kHz at -20 dB (inflated by clipping): a narrow-band FM-type packet / data signal |
| Level | **>= about -60 dBm at tuner 49.6, true level unknown**: 100 % of the samples are at the ADC limit for the whole event (mean power -62.0 dBm = full scale), i.e. at least 29 dB above our signal at Site A (-89 dBm). At Site B (row 53, same slot) it is unclipped at about -93 dBm in 12 kHz, so it is strong around home, Site A and Site C (clipped on 10-26 too) and about 30 dB or more weaker at Site B |
| Duration / duty | 0.74-0.75 s per event, identical every time; one event per 900 s: duty 0.08 % |
| **Period** | **15 min exactly.** UTC (mod 900 s): 10-26 08:58:53.6 and 10:13:54.5 (phase 833.6 / 834.6 s, five periods apart); 11-01 13:29:47.4, 13:59:47.7, 14:14:47.6 (phase 887.4-887.7 s). Within a day the phase holds to 1 s over 75 min, the phase differs by 54 s between the days (free-running timer, not UTC-locked). A timer-driven beacon / telemetry / digipeater-type station |
| Same as 144.96 of earlier days | **Yes** (10-26 Site A idle2 and Site C off3 were the same two slots; 144.9624 / 144.9626 MHz, 0.74 s). The TX move 144.880 -> 144.850 MHz at 13:37Z changes nothing (event also at 13:59 and 14:14). The prediction was checked on every recording that covers a predicted slot: 5 of 6 clipped, the sixth is Site B (weak) |
| Seen in | rows 37, 44, 47 (11-01); 1.86 h recorded in total, 5 events (the others missed the slots) |

Effect on the ladder: row 37 lost 4 bursts to overload (excluded from PER, none of them failed), row 44 6, row 47 2: 0.3-0.5 % of the bursts, nothing else. The station is not a reason to lower the gain at Site A (21+ dB of SNR would be lost for 0.08 % of the time); in the final modem a band-pass in front of the ADC takes it out.

**Blanker 6.2 impulses/s and 64-QAM 5/6 (with) against 3/4 (without) in row 37: it is the ignition, not the station.** The detector reproduced 1094 events (field_check: 1107); only 2 of them lie inside the clip event of the beacon. The other 1092 have the interval pattern of the engine at idle (46 ms = 21.7 Hz and multiples; 159 of 1092 at 40-50 ms, 397 at 50-100 ms, 509 at 0.1-0.5 s with missed pulses). Row 50 (engine on, moving) has the same 5.5/s; engine-off runs 0.0/s; row 36 (engine on at home) only 0.36/s because the home signal (-71 dBm) masks the detector's side bands. Cost without blanker in row 37: 8 of 1200 payloads (0.7 %), at 64-QAM 3/4 1/40 and 5/6 3/40 failures (all three at the same position of consecutive 48 s cycles; p about 0.24, not significant by itself), with the blanker 0 of 80. "Best without = 64-QAM 3/4" is a goodput tie-break (35.4 against 34.6 kbit/s), not a real mode difference. Engine-off runs: 0 failures without blanker. The blanker works as intended at Site A with the engine on.

ADC overload events (tuner 49.6 in every run):
| Row | Site | Events | Cause |
|---|---|---|---|
| 32 | home, next room, sounder -10 dBm | 27 events, 7.1 s (first 6.5 s almost continuous) | **our own signal**: 100 % of the clipped power lies in the own channel; mean -65 ... -68 dBm, clip point of tuner 49.6 is -66 dBm (CW), about -73 dBm for 64-QAM peaks |
| 33 | in front of home, engine off | 2 events, 0.1 s | own signal (-72.3 dBm mean, within 1 dB of the limit) |
| 36 | in front of home, engine on | 35 events, 4.4 s, 36 bursts excluded | own signal (-71.2 dBm mean); not the engine |
| 37, 44, 47 | Site A | 1 event 0.74 s each | the beacon |
| 38-43, 45, 46, 48-55 | Site A / Site B | none | |
Note: received power sags 3-4 dB in the first 30 s after each recording starts (both at home and at Site A; the 2 % noise-floor percentile sags about 1.5 dB), so part of the early clipping at home is the start of the run; likely receiver warm-up and TX settling, worth knowing for item 0 style comparisons (compare run medians, not the first seconds).

**Gain for the runbook below 100 m.** The table assumes free space: "closer than 30 m: above -55 dBm". Measured at -10 dBm nominal (direct path, indoor TX antenna): close range gives -65 ... -72 dBm, Site A -89 dBm, so the real power is 17-25 dB below the table at close range and tuner 49.6 sits on the clip point (own-signal overload in 2 of 3 home runs). Proposal (provisional, from one site): at -10 dBm and distances below 100 m use **tuner 28** (clip -54 dBm CW, about -61 dBm for 64-QAM: 10 dB headroom at home, SNR still far above the 28-40 dB chain cap); at 0 dBm or when the overload line shows events use **19.7**; keep 49.6 from 300 m. The owner's 49.6 at home was habit, not a need (the SNR was 38-39 dB, chain-capped).

## Item 7: noise table and site card

`items678_noise.csv` (receiver floor -116.5 dBm in 34 kHz, tuner 49.6):
| UTC | Site | Engine | Noise dBm | Verdict | Spurs outside the channel |
|---|---|---|---|---|---|
| 11:21:46 | home, next room | indoors | -107.9 | site noise | 145.0035 and 145.0044 (+18 dB), 144.9075 (+14), 144.9576, 144.9514, 144.9993, 144.9034 (+12 ... +14) |
| 13:04:45 | in front of home | off | -110.2 | site noise | 144.9994 (+16, -120 dBm) |
| 13:06:03 | in front of home | on | -109.7 | site noise | 144.9993 (+16) |
| 13:35:25 | Site A | off | -114.3 | receiver-limited | none |
| 13:36:47 | Site A | off | -114.3 | receiver-limited | none |
| 14:49:15 | Site B | off | -110.5 | marginal | none |
Reading: the engine adds only 0.5 dB at home (6.2 -> 6.8); no engine-on noise check exists at Site A (row 37 is a field run: noise between bursts -113.7 dBm against -113.0 ... -113.9 with the engine off, no difference). The house is the noise source (next room +8.6 dB with a comb of spurs at 145.003-145.005 and 144.903-144.958, outdoors only the 144.9994 line, which is 10-15 kHz weaker than a signal and also seen on 10-25 and 10-26 at home and Site C, so probably external or the dongle, not the house). Site A is receiver-limited; Site B 3.7 dB above Site A (the "marginal" 5.9 dB costs about 3.7 dB of SNR there). Noise in the ladder gaps of the field runs: Site A -112.3 ... -114.2, Site B -111.9 ... -113.9 dBm.

Site-card check, rows 31-55 (the `notes` agree with the TX log everywhere: every power label matches the log start record of the run - -10 dBm 14:51:02, -15 at 14:58:22, -20 at 15:03:10, -25 at 15:07:12 with gain 50 / 44 / 40 / 34, so the Site B labels -10/-15/-20/-25 are correct, and 0 dBm for row 50 at 14:32:34 with gain 60; long bursts rows 46-49 have burst lengths 2068 / 4132 / 8000 / 4132 bytes in the headers = 2048 / 4096 / 7936 / 4096 B payload plus overhead, as labelled). Fix list for the owner:
3. Site name spelling: rows 33 and 36 "in front of home", rows 34-35 "front of home" (pick one; the 10-25 name was "home"); row 51-55 "Site B" against "Site B-Site C" in row 17 (different place, keep distinct); rows 33 field_check wrote "in front of homr" in its json (typo at run time, harmless).
4. Row 37: note says "unknown station on 144.9MHz": it is the 15-min beacon at 144.962 MHz, 0.75 s (say so; also "TX 144.880"). Rows 40 onwards: add "TX 144.850" (the TX frequency changed at 13:37:47Z; the card has no frequency column).
7. Columns tx_gain, antenna_port_dbm and listen_result are empty in all rows of the day: fill from the log (tx_gain 50 / 44 / 40 / 34 / 60, "LBT off") or leave a general note; tx_antenna / tx_height 10 m are filled.
8. Rows 41-45: the "no2 ... no6" series is fine; row 40 has no "no1" (cosmetic). The aborted 14:07:15 start (interrupted at 138 s, no card row, a 33 MB stub recording 14:09:45) can be mentioned in row 46's note.
9. Rows 31/32 recorder rate "250000.0" against "250000" of earlier days (cosmetic).

## Item 8: mobile run and provisional range headline

Row 50 (Site A -> Site G, 0 dBm nominal today, engine on, 5.3 imp/s ignition blanked; header 99 %; 1182 bursts with header, all with GPS). (Ground-speed median 21 km/h, 90th percentile 62, maximum 64 km/h; Doppler at most 8.6 Hz). `items678_mobile.json`. Whole run: best sustainable mode 16-QAM 2/3 @28.3k, 26.9 kbit/s (PER 10 %), stationary Site A at the same measured SNR (25.1 against 24.3 dB) gives 64-QAM 5/6 @28.3k, 37.4 kbit/s.
| Median speed | Median payload SINR | Best sustainable (n >= 4 per mode and rate) | Share of bursts OK, all modes |
|---|---|---|---|
| 31 km/h | 28.4 dB | 64-QAM 5/6 @14.15k, 28.5 kbit/s | 100 % |
| 18 | 23.0 | 64-QAM 3/4 @28.3k, 36.3 | 91 % |
| 21 | 19.7 | 16-QAM 5/6 @28.3k, 31.1 | **74 %** (NLOS part) |
| 63 | 30.5 | QPSK 2/3 @28.3k, 20.9 (few bursts per mode) | 100 % |
| 55 | 29.8 | 16-QAM 5/6 @7.08k, 14.9 (4 bursts per mode) | 100 % |
| 3 | 31.8 | 64-QAM 5/6 @14.15k, 28.5 | 100 % |
By speed: <= 30 km/h best QPSK 5/6 @28.3k 21.4 kbit/s (SINR 22.1 dB, 16-QAM 2/3 PER 15 %, n 20), 30-60 km/h 64-QAM 5/6 33.7, > 60 km/h 16-QAM 5/6 32.7 (16-QAM 2/3 PER 0/10). **No dependence on speed up to 64 km/h; the bad stretch is the position (segments 2-3, about 20 km/h, SINR 20-23 dB with deep fades), i.e. the multipath of the NLOS section.** 
Comparison with the 10-25 drive (same road, median 20 km/h, engine on): row 13 had a nominal -10 dBm, **really about -21 dBm**, today's row 50 +1 dBm: 22 dB more power. Measured: mean burst power -107.1 against -89.0 dBm (+18 dB), median SINR 9.5 against 23.0 dB in segment 2 (+13.5, chain-capped near 28-30 dB), best mode QPSK 2/3 @14.15k 11.7 kbit/s against 16-QAM 2/3 @28.3k 26.9 kbit/s (+15 kbit/s). With the 22 dB power offset the gain in SINR is 4 dB smaller than the burst power change implies (the SINR saturates at the receiver's EVM cap and the 10-25 route had rain). Row 17 (10-25, 0 dBm nominal = about -12 dBm real, 90 km/h): no mode sustainable, SINR 6.7-13.3 dB, 537 header bursts; nothing comparable today (no high-speed run).

**Provisional range headline (power now settled; today's nominal powers, +1 dB at the Homemade1 output, antenna-cable loss unknown, same antennas; 250-byte ladder bursts, burst-only goodput, PER <= 10 %; no end-to-end exchange overhead).** `items678_headline.csv`:
| Site | TX nominal | Measured SNR 34 kHz (burst power / noise) | Best sustainable | Goodput |
|---|---|---|---|---|
| Site A, LOS, engine off (6 runs, 40 bursts per mode) | -10 dBm | 23.1-25.0 dB (-89.0 dBm / -113.5) | 64-QAM 5/6 @28.3k, PER 0 in all six | **37.4 kbit/s** |
| Site A, long bursts 2048 / 4096 / 7936 B | -10 dBm | 23.3-25.1 dB | 64-QAM 5/6 @28.3k, PER 0.2-0.5 % | 100 / 113 / 121 kbit/s burst-only (item 4 has the end-to-end values) |
| Site B | -10 dBm | 13.4 dB (-98.3 / -111.9) | 16-QAM 5/6 @28.3k, PER 0 | **32.7 kbit/s** |
| Site B | -15 dBm | 7.8 dB | QPSK 5/6 @28.3k, PER 0 | 23.8 kbit/s |
| Site B | -20 dBm | 7.5 dB (mode SINR 0-2 dB at 28.3k) | QPSK 2/3 @7.08k, PER 2.6 % | 7.2 kbit/s |
| Site B | -25 dBm | -2.2 dB | QPSK 2/3 @7.08k, PER 10 % | 6.6 kbit/s |
Reading: 100 uW (-10 dBm) gives 32.7 kbit/s at Site B; 10 uW (-20 dBm) still 7 kbit/s; 3 uW (-25 dBm, mode SINR 5 dB at 7.08 k) still 6.6 kbit/s. Between -15 and -20 dBm the measured SNR barely changes (7.8 -> 7.5 dB) while the mode SINRs at 28.3 k fall by 8 dB: the table step -20 dBm (gain 40) radiates about 3 dB more than its neighbours imply (-10 -> -15: -5.4 dB, -15 -> -20: -2.0 dB, -20 -> -25: -4.9 dB of burst power), another reason to quote the measured SNR next to the nominal power.
