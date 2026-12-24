# Task 0048 item 6: first-contact rate start, age of the estimate, station profiles

Emulator and simulation only; nothing transmitted. All numbers are **end-to-end goodput in kbit/s**: user bytes delivered over the time from message arrival to the end of its last exchange (bursts, ACKs, retries, pings, the 90 ms exchange); silent gaps are not counted. Every number is in `tables.md` and the CSVs; derived values in `derived.json`; real data in `field_gaps.csv` / `field_gaps.json`; plots `first_contact.png`, `age.png`, `field_gaps.png`, `mix.png`.

Code: `tnc/ratestart.py` (policy object), hooks in `tnc/aggregator.py` (`RateBook(policy=...)`, `Burst.probe`, `Aggregator.fail_queue`), `tnc/radio_ack.py` (probe exchange, status `unreachable`), `tnc/radiolink.py`, `modem/olla.py` (`choose(extra_db)`), SETHARDWARE 0x0D-0x10 and flags `--first-contact a|b|b2|c|d`, `--expiry none|always|cost`, `--profile fixed|mobile` in `tnc/server.py`, native `SET` key 6 PROFILE. **Everything is an option, default off**; with the options off the behaviour is bit-identical (golden digest in `tests/test_ratestart.py`).

## Runs
| run | where | what | wall time |
|---|---|---|---|
| `rs0048f` (final) | sim-box, `--jobs 54` | all parts, 200 seeds: first contact 93 600 runs, age 126 000, mix 273 600 | about 13 min |
| `rs0048`, `rs0048b`-`d` | sim-box | earlier grids, profile constants; superseded (`rs0048e` stopped) | 5-14 min each |
| cross-check | PC, 4 jobs | first-contact part, 200 seeds (early version): bit-identical to the box in all 360 cells | 254 s |
| field analysis, tests | PC | | 3 s |

Reproduce: `sim-start rs0048 python3 -m analysis.rate_start_0048 --part all --seeds 200 --jobs 54 --out analysis/results/rate_start_0048_remote`, `sim-sync-down . analysis/results/rate_start_0048_remote`, rename its `results.json` to `analysis/results/rate_start_0048/results_full.json` (3 MB, not committed), `python3 -m analysis.field_gaps_0048 --results-root <folder with the field bursts.csv>`, `python3 -m analysis.rate_start_0048_report`.

## 1. Recommendation (the owner decides; nothing is a default)
| item | recommendation | effect |
|---|---|---|
| first contact | `--first-contact b2` (header-only probe, then the message at the estimated mode) | first 10 messages: 256 B 11.1 -> 12.5 (+1.4), 2 kB 24.1 -> 39.3 (+15.2 ±0.2), 7.9 kB 40.0 -> 48.7 (+8.7 ±0.2); first burst at the final mode after 0.8 s instead of 3.6 s (2 kB) |
| | d (heard burst minus 2 dB, else b2) optional | +0.4 over b2 at 2 kB; with 3 dB asymmetry between the directions -1.0 .. +1.2 |
| | b (first burst one codeword) as fallback | +12.1 (2 kB), +7.3 (7.9 kB), 0 for 256 B; cannot limit one native item longer than 496 B (no segmentation) |
| age rule | `--expiry cost`, margin growth off | +2.0 .. +3.5 where the level moves (drift, steps, shadowing); -0.5 .. -1.8 on a static channel with the wrong profile |
| `T_valid` | fixed 300 s, mobile 30 s (placeholders were 120 s / 10 s) | section 4 |
| ping threshold | mobile 0.3 s, fixed 1 s of burst air time | a fixed link pings 1.4 times per 60 messages |
| margin growth | 0 dB per doubling (placeholder +1 dB) | +1 dB per doubling costs -5 (30 s) .. -28 (600 s) on a 7.9 kB burst on a static channel, no gain anywhere |
| adaptation speed | slower filter: alpha 0.15 fixed, 0.25 mobile (today 0.5) | largest single gain: +0.9 .. +1.6 mean over 8 channels; optimum not reached at 0.1 (open point 3) |
| profiles | either bundle beats today: fixed +1.28, mobile +1.30 mean (+4.5 %); auto (fixed + detector) +1.12 | wrong choice costs 0.8-2.7 |
| partner's profile in a station-info item | not worth a kind code now | section 5 |
| passive refresh | age only, no blending of the heard SNR | blending +1.5 on a symmetric channel, -5.1 on a static link with 3 dB asymmetry |

## 2. Model and limits
Emulator of task 0040 (measured PER tables, Rayleigh via `sounder.channel_emu`, 1 dB payload-report noise); one link, one traffic direction, reciprocal channel, ACK after every burst (native reliable messages); messages of 272-byte frames (so b does not apply to a single native item). SNR 10, 16, 22 dB in 34 kHz. Channels: awgn; fade5, fade13 (Rayleigh 5 / 13.4 Hz around a constant mean); drift (±5 dB over 20 min); steps (±3/6/10 dB every 300 s); fade5steps; walk (shadowing, Ornstein-Uhlenbeck sigma 8 dB, tau 60 s: median |dSNR| 3.0 / 4.8 / 6.8 dB at 10 / 30 / 100 s against 2.4 / 4.4 / 8.8 dB in the field); fade5walk. 200 seeds per cell, the same seeds for every policy (paired differences); 95 % half width of a row mean 0.05-0.3 kbit/s. The payload ACK report is taken at the end of the ACK (task 0040 convention), the probe report when its header arrived. No header-to-payload bias in the emulator; header noise 1.2 dB. The oracle uses the dB-mean SNR over the next 1.5 s and also starts the first message in the base mode.

## 3. Real data (`field_gaps.csv`; header SINR of every decoded burst)
Fixed: 13 recordings (Site A, Site B, Site C) plus the six consecutive recordings of the 2026-11-01 Site A run (gaps up to 10 min; one site-hour). Mobile: driving, walking, high-speed route, 180 s each (gaps up to 100 s).
| gap | fixed: median / p90 \|dSNR\| dB, share > 3 / > 6 dB | mobile: median / p90 dB, share > 3 / > 6 / > 10 dB |
|---|---|---|
| 1 s | 0.48 / 1.4, 2.9 % / 1.2 % | 1.6 / 4.4, 23 % / 3.8 % / 0.3 % |
| 10 s | 0.54 / 1.7, 3.5 % / 1.3 % | 2.4 / 5.8, 41 % / 8.9 % / 0.6 % |
| 30 s | 0.58 / 1.8, 3.9 % / 1.3 % | 4.4 / 9.2, 66 % / 32 % / 7.5 % |
| 100 s | 0.70 / 2.1, 5.7 % / 1.6 % | 8.8 / 19, 84 % / 68 % / 42 % |
| 300 s | 0.60 / 1.4, 0.2 % / 0 | - |
| 600 s | 0.71 / 1.8, 0.6 % / 0 | - |

A fixed link's reports differ by about 0.5 dB (estimator noise) at every gap up to 10 min; a moving station by one mode step (2.4 dB) after 10 s and 4.4 dB after 30 s. Header vs payload (17 500 bursts): payload snr34 minus header snr34 = 0.0 dB at 7.08 k, +0.7 dB at 14.15 k / 28.3 k (+1.0 dB above 20 dB SNR), sd 1.2 dB: a probe estimate is right at the base rate and 0.7-1 dB conservative at the fast rates. Detector (threshold 1.5 dB) on the field series: fixed groups 0-2 % classified mobile except three with real SNR variation (14, 25, 34 %), mobile groups 34, 42, 64 %; on the Rayleigh emulator 92 % detected, 8-13 % false positives on static, drift and steps. It measures variability, not motion.

## 4. Results
**First contact, first 10 messages** (mean over awgn, fade5, fade13, drift and the 3 SNR points; paired gain against a)
| policy | 256 B | 2 kB | 7.9 kB | first burst at final mode (2 kB / 7.9 kB) |
|---|---|---|---|---|
| a today | 11.1 | 24.1 | 40.0 | 3.6 s / 4.8 s |
| b one codeword | 11.1 | 36.1 (+12.1) | 47.3 (+7.3) | 1.1 s / 2.4 s |
| b2 probe | 12.5 (+1.4) | 39.3 (+15.2) | 48.7 (+8.7) | 0.8 s / 2.2 s |
| c0 heard, 0 dB | 13.3 | 40.2 | 49.1 | 0.7 s / 1.9 s |
| c2 heard, 2 dB | 13.2 | 39.7 | 48.8 | 1.1 s / 2.8 s |
| c4 heard, 4 dB | 13.1 | 38.9 | 48.1 | 1.6 s / 3.6 s |
| c2, partner 3 dB too strong / too weak | 13.3 / 13.0 | 40.5 / 38.3 | 49.2 / 47.6 | 0.6 / 1.8 s, 1.7 / 4.0 s |
| c2, burst heard 120 s earlier | 13.2 | 39.9 | 48.9 | 1.1 s / 2.7 s |
| d = c2, else b2 | 13.2 | 39.7 | 48.8 | 1.1 s / 2.8 s |

Per SNR point (2 kB): a 17.8 / 24.9 / 29.5, b2 24.3 / 40.0 / 53.4, d 24.1 / 40.4 / 54.6 at 10 / 16 / 22 dB. Accuracy of the first mode choice (b2 against the choice after a full-size burst, a): static rms error 1.1 dB against 1.0; Rayleigh 8.5 / 7.3 dB (one header sample against the instantaneous fade) against 2.6 / 5.3 dB (filtered over a burst); first choice above the oracle mode 27 % against 23 %. b2 still gains +8.4 / +8.5 kbit/s (2 kB) on fading, because the mean level matters and a first message in the base mode costs seconds. Cost of a ping: one 90 ms exchange; a 7.9 kB burst goes 69.7 -> 62.0 kbit/s with a ping, a 2 kB burst loses 1.7.

**Age of the estimate**: one 7.9 kB burst after a gap, goodput minus oracle (mean of the 3 SNR points)
| channel (estimate error dB at 1 / 100 / 600 s) | variant | 1 s | 10 s | 30 s | 100 s | 300 s | 600 s |
|---|---|---|---|---|---|---|---|
| awgn (0.5 / 0.5 / 0.5) | stale (today) | +0.1 | +0.1 | +0.1 | +0.1 | +0.1 | +0.1 |
| | margin growth, T 10 s | +0.1 | +0.1 | -5.1 | -16.2 | -24.1 | -27.6 |
| | ping, T 10 s | +0.1 | -7.7 | -7.7 | -7.7 | -7.7 | -7.7 |
| drift (0.5 / 1.7 / 6.4) | stale | -0.2 | -0.3 | -0.3 | -0.9 | -12.6 | -18.8 |
| | margin growth, T 10 s | -0.2 | -0.3 | -6.9 | -13.7 | -20.3 | -26.0 |
| | ping, T 10 s | -0.2 | -7.9 | -7.8 | -7.8 | -8.6 | -9.8 |
| 6 dB step in the gap (6.0 at every gap) | stale | -25.8 | -25.8 | -25.8 | -25.8 | -25.8 | -25.8 |
| | ping, T 10 s | -25.8 | -6.2 | -6.2 | -6.2 | -6.2 | -6.2 |
| fade5 (2.7 / 2.5 / 2.6) | stale / ping T 10 s | -2.8 / -2.8 | -2.8 / -6.1 | -2.1 / -4.9 | -2.2 / -5.7 | -2.5 / -5.8 | -3.2 / -6.4 |

The estimate does not degrade with age on a stationary level; fading around a constant mean makes a ping useless (it replaces a good average by one sample). It degrades when the level moves (drift: 1.7 dB after 100 s, 6.4 dB after 10 min); a 3 / 6 / 10 dB step in the gap costs -9 / -26 / -26 kbit/s, a ping cuts that to about -6. Margin growth alone never beats the ping.

**`T_valid` derivation** (`derived.json`): a ping costs C = 7.8 kbit/s on a 7.9 kB burst (1.7 on 2 kB) when nothing changed and gains B = 19.6 (3.5 on 2 kB) when the level moved by 6 dB; it pays when p·B > (1-p)·C, i.e. p > 0.28 (7.9 kB) or 0.33 (2 kB) for a 6 dB step (0.32 / 0.53 for 10 dB; a 3 dB step never pays), p(gap) = measured share of link pairs that differ by more than the step. Mobile: p = 0.28 at 25 s (7.9 kB), 0.33 at 31 s (2 kB), 6 dB; 71 s for 10 dB -> **T_valid 30 s**. Fixed: p never exceeds 1.6 % up to 100 s and is 0 at 300 and 600 s -> **T_valid 300 s** (in the mix: T 300 s costs 0.7 on a static channel, 100 s costs 2.3, 10 s about 5, while 300 s keeps +3 on drift and steps). The fixed value beyond 100 s rests on one site-hour.

**Traffic mix**: 60 messages of 256 B .. 7.9 kB, gaps 1 s .. 10 min log-uniform; change against today, mean of the 3 SNR points
| policy | awgn | fade5 | fade13 | drift | steps | fade5steps | walk | fade5walk | mean | pings / 60 msg |
|---|---|---|---|---|---|---|---|---|---|---|
| today (absolute) | 52.5 | 26.2 | 25.9 | 39.1 | 34.2 | 20.7 | 19.7 | 13.2 | 28.9 | 0 |
| oracle | +1.3 | +3.3 | +3.4 | +13.6 | +13.9 | +3.9 | +17.9 | +4.8 | +7.8 | 0 |
| always ping (long bursts) | -4.5 | -0.7 | -0.6 | +1.7 | +0.6 | +0.2 | +3.7 | +1.7 | +0.3 | 36.5 |
| cost rule, old placeholders (T 10 s, growth 1 dB) | -3.6 | 0.0 | +0.2 | +2.5 | +1.8 | +0.8 | +3.8 | +1.8 | +0.9 | 20.3 |
| cost, T 100 s | -1.4 | +0.9 | +0.9 | +3.7 | +1.7 | +1.2 | +2.4 | +1.1 | +1.3 | 9.2 |
| cost, T 300 s | -0.5 | +1.3 | +1.4 | +2.3 | +0.7 | +0.9 | +1.1 | +0.5 | +1.0 | 3.5 |
| slower filter only (alpha 0.15) | +1.1 | +2.2 | +2.3 | +1.8 | +0.3 | +0.7 | +0.9 | +0.6 | +1.25 | 0 |
| profile fixed (implemented) | +1.0 | +1.9 | +2.0 | +2.0 | +0.4 | +0.8 | +1.4 | +0.8 | +1.28 | 1.4 |
| profile mobile (implemented) | -1.8 | +0.5 | +0.7 | +3.5 | +1.7 | +1.0 | +3.1 | +1.6 | +1.30 | 14.6 |
| auto (fixed + detector) | +0.7 | +0.4 | +0.6 | +2.1 | +0.4 | +0.9 | +2.5 | +1.4 | +1.12 | 10.0 |
| old placeholder fixed (T 120 s, alpha 0.35, growth 1) | -2.5 | -0.6 | -0.5 | +6.4 | +5.2 | +0.5 | +2.6 | +0.8 | +1.48 | 8.4 |
| old placeholder mobile (T 10 s, alpha 0.5, growth 1) | -3.6 | -0.9 | -0.6 | +2.3 | +1.7 | +0.7 | +3.9 | +1.7 | +0.64 | 21.9 |
| passive blend of heard bursts (1 per min, symmetric) | -0.5 | -0.2 | 0.0 | +6.5 | +4.7 | +1.2 | +2.1 | +0.8 | +1.83 | 0 |
| same, partner heard 3 dB too strong / too weak | -5.1 / -1.1 | -0.3 / -0.9 | 0.0 / -0.5 | +2.9 / +8.3 | +2.1 / +5.5 | +1.1 / +0.8 | +2.3 / +1.9 | +1.1 / +0.2 | +0.51 / +1.78 | 0 |

* The gap to the oracle (7.8 mean, 14-18 on drifting and shadowed channels) shows that the estimate lags the channel; a wrong mode is worse than one lost burst because each failed codeword adds 0.3 dB of margin, which takes 10+ good bursts to decay.
* The cost rule helps where the level moves (+2 .. +4 on drift, steps, walk), is neutral on pure fading and costs on a perfectly static channel. Always pinging is the worst policy on static and fading channels (36 pings per 60 messages = 3.3 s).
* Most of the profiles' mean gain is the slower filter: alpha 0.5 -> 0.15 +1.25, 0.25 +0.89, 0.35 +0.50, 0.7 -0.66 kbit/s, positive on every channel. The ageing rule adds +1.4 .. +2.7 on walk and fade5walk and costs 1.2-2.7 on awgn and pure fading. Ping weight 0.5 beats replacing for the mobile profile on fading.
* `unreachable`: 0.02 per 60 messages (fixed), 0.16 (mobile), 0.77 on fade5walk where the SNR really falls below the base mode's limit; there today 5.4 bursts per 60 messages go into the outage and are given up after up to 4 tries of 3 s, with the profile 4.2. Messages fail fast (about 0.3 s) instead of occupying the channel for 12 s.
* `lost_to_base` (2, 3, 4) and `probe_every` had no effect here (every burst is acknowledged and ACK losses are rare); they stay documented placeholders.

## 5. Profiles on every channel, including the wrong choice (change against today)
| channel | fixed | mobile | auto | wrong choice costs |
|---|---|---|---|---|
| awgn (fixed link) | +1.0 | -1.8 | +0.7 | mobile on a fixed link: -2.7 (10.6 more pings per run) |
| drift / steps | +2.0 / +0.4 | +3.5 / +1.7 | +2.1 / +0.4 | fixed on a drifting link: -1.5 / -1.3 |
| fade5 / fade13 (constant mean) | +1.9 / +2.0 | +0.5 / +0.7 | +0.4 / +0.6 | mobile on pure fading: -1.4 / -1.3 |
| fade5steps | +0.8 | +1.0 | +0.9 | -0.2 |
| walk / fade5walk (moving station) | +1.4 / +0.8 | +3.1 / +1.6 | +2.5 / +1.4 | fixed on a moving station: -1.7 / -0.8 |
| mean of the 8 | +1.28 | +1.30 | +1.12 | |

Bursts given up per 60 messages: today 2.10, fixed 2.01, mobile 1.82, auto 1.83; lost data 2 % in every case. The wrong choice never costs more than 2.7 kbit/s (5 % of a 53 kbit/s channel); the filter constant matters more than the profile. **Partner's profile in a station-info item:** the largest regret of not knowing it is 1.7 kbit/s (a fixed station talking to a moving one), and the detector already recovers 1.4-2.5 of the 1.6-3.1 available there: not recommended now.

## 6. Cost summary (goodput rule)
* First contact b2: one ping (90 ms) per first contact, +1.4 .. +15 kbit/s over the first 10 messages; a lone ping before a long message costs about 7.7 kbit/s on that burst (without it the first burst runs in the base mode at roughly 5 kbit/s).
* Cost rule with the recommended profiles: -1.8 kbit/s worst cell (mobile on a static 22 dB link), +1.3 mean; the fixed profile has no negative cell.
* Margin growth: up to -28 kbit/s on a long burst, no gain: off.
* Scope: an ACK after every burst (native reliable messages). With the KISS ack policy `urgent`, single-frame bursts give no report and the estimate ages faster than these tables say (`probe_every` is meant for that; not exercised here).

## 7. Open points for the owner
1. Defaults: `--first-contact b2` recommended. Profile default: `mobile` (the draft) +1.30 mean with a -1.8 worst cell, `fixed` +1.28 with no negative cell; `mobile` costs about 2.7 kbit/s on an AWGN-like link against `fixed` and gains 1.4 on a moving one.
2. Partner's profile in a station-info item (section 6b option b of `docs/native-interface.md`): not now; revisit with field data of moving links with ACK report series.
3. Adaptation speed: alpha 0.5 -> 0.1 gains 1.55 kbit/s mean in the emulator, but its report noise (1 dB) is about twice the field header noise (0.5 dB); the optimum for the real receiver needs a field series. It is a controller setting independent of the profile.
4. Reciprocity: c, d and passive blending assume equal SNR both ways; 3 dB asymmetry turns +1.8 into +0.5 (and -5.1 on a static link). Needs TX power and receiver noise in a station-info item, or a per-peer bias (`hdr_bias_db` exists).
5. Native items longer than one codeword cannot be limited for variant b (no segmentation); b2 and c do not have the problem.
6. Header estimate bias of +0.7 dB at the fast rates: `hdr_bias_db` default 0; one field series of pings against data bursts would confirm it.
7. Fixed-link T_valid beyond 100 s rests on one site-hour: record two more fixed links over 10-30 min before 300 s is final.
8. Study limits: no header bias in the emulator, optimistic payload-report convention, oracle = dB-mean over 1.5 s.
