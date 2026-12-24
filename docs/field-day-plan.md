Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Field day plan for D2-D5 (one page to read, commands per task)

Written 2026-10-25 (planning update 23). The details live in `docs/field-runbook.md`; this page says what to do in which order, with the exact commands on both sides, and collects the things that bite late. Position of the transmitter (owner, 2026-10-25): see `bench/station.local.json` (untracked, task 0022); do not commit it, the repository may become public.

**Review 2026-10-31 (planning update 35):** the TX commands now use `--path direct` (Lime TX -> Homemade1 -> antenna, no bench switch); every flag in this page was checked against the code (all exist). Since the commands were written the receiver defaults changed: burst search v2 (ADR 0025), blanker (ADR 0022) and channel filter (ADR 0023) are on by default in `field_check`; the commands stay, `--no-compare` is added to the range run at a site (decode about 1 min instead of 2; task 0043). The two HISTORICAL sections (blanker test data, session of 2026-10-27) were removed on 2026-10-31: the blanker data are taken and evaluated (`docs/field-results-20261026.md`, ADR 0022) and the session list is replaced by the checklist. Radiation is only with the owner's go-ahead (ADR 0013).

**Update 36 (owner, 2026-10-31):** (1) the antenna cable loss cannot be measured: the power at the antenna connector stays unknown by that loss; the SNR comparison at Site A against 2026-10-26 (14.3-15.4 dB at -10 dBm) gives the real change. (2) **First start at home as a short supervised test** before the long run: `--power-dbm -20 --mode sounder --duration 60`, RTL-SDR in the next room (runbook D1), then the long command; the TX PC is reached by remote desktop during the day. (3) Field laptop: Intel i5 10th generation: the decode times below (4-core i5-4570S) should be equal or better; run `field_check --no-compare` once on a stored recording at home to know the number. (4) Planned for the same day: long-burst test (task 0044 item 4).

## AMPLIFIER FIELD DAYS: high-speed driving and NLOS (task 0058, planning update 48; checked 2026-11-07)
For days with the ENI 406L (ADR 0028). The `--path direct` commands of the older sections apply only while the amplifier is **not** cabled.
Assumption (owner to correct): the transmitter stays at home (Lime -> Homemade1 -> **ENI 406L -> 2 m low-pass** -> antenna, indoors at about 10 m),
the receiver laptop with the RTL-SDR and the GPS is in the car. Every command below was checked against the code on 2026-11-07 (parser and
safety check, nothing sent): `--power-dbm 0 / 10 / 16 / 22.8` select Lime gain 22 / 32 / 38 / 44 at about -12 to -13 dBFS.

**OPEN before the first radiating run**
| Item | Who | State |
|---|---|---|
| Cable Lime TX -> Homemade1 -> ENI 406L -> 2 m low-pass -> antenna; in `bench/switch_config.local.json` `amplifier_path_confirmed` **true**, `direct_antenna_path_confirmed` **false** (both true: every path refused) | owner | open |
| Antenna connected and SWR looked at before the amplifier is switched on (the manual: protected against mismatch, survives open and short loads at up to 1 V RMS input; still never transmit into an open connector) | owner | open |
| CLAUDE.md "On-air rules" text confirmed (owner, 2026-11-08: listen-before-talk **where a receiver is present**; an unattended transmitter without a receiver: the operator checks the channel before starting) | owner | done |
| Site A LOS check: is the +10 dB of 2026-11-01 reproducible with the amplifier path? No LOS run on 2026-11-07; prepared below ("Site A LOS check", task 0059 item 1) | owner (when to drive) | open |
| Go-ahead for every radiating run | owner | every run |
| First CW beacon decoded on air (`analysis.morse_check`) | first run | open |
| Done: amplifier measured (0055), muted-Lime transients and 10-minute thermal run (0057), chain calibrated and caps on the true scale (+22.8 dBm mean, +24.8 dBm QPSK only; 0058 item 1), receiver gain table (`docs/field-runbook.md` "RTL-SDR gain for the amplifier power", 0058 item 3) | | done |
| Known gaps: low-pass loss inside the +-0.5 dB; antenna cable loss unknown (power is stated at the amplifier output); per-burst speed / Doppler is not in `onair_report` for v1 runs (it has the per-run GPS start / end and the site card) | | known |

**Frequency (owner, 2026-11-08):** the commands show 144.880 MHz or 144.850 MHz; the owner picks one just before the run depending on traffic on the channel, and the automatic logs (`logs/onair.jsonl`, the run record) are the truth for what was used. The transmitter and the receiver command must use the same value.

**Tuner setting (owner's practice, 2026-11-08):** the tuner table of the runbook is only a starting point. At stationary sites the owner checks the level with GQRX and sets the tuner from it; on mobile runs (mostly NLOS) the level changes too much to predict, so the table is not followed there and `overload:` events are accepted and evaluated afterwards (task 0059).

**Checklist on the day**
1. **Supervised start at home (owner at the amplifier, 20 minutes).** Amplifier off, cables and antenna checked, amplifier on, then the transmitter (amplifier on **before** the stream, off **after** it). Receiver in the next room with **a 20 dB pad in its antenna line, tuner 19.7** (runbook: the next-room level is not measured; outdoors at 9 m it was -72 dBm at -10 dBm).
```
python -m sounder.tx --transmit --path amplifier --callsign OE3TEC --freq 144.880e6 --power-dbm 0 \
  --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 --duration 600 \
  --beacon --beacon-interval-s 120
python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=19.7 --duration 180 --no-compare --site "home next room, amp 0 dBm, 20 dB pad" --note "supervised start"
python3 -m analysis.morse_check recordings/rec_rtlsdr_<UTC of the run>.cf32 --offset-hz 0 --search-hz 500
```
   Check: all modes decode, the Morse text reads OE3TEC, no `overload:` line (owner, 2026-11-08: the amplifier has heavy cooling and never got warm in use; no temperature check is needed). Then the same with `--power-dbm 10` (same receiver setting, about -72 dBm expected). **Do not run +16 / +22.8 dBm at home with the receiver in the house** unless a 30 dB pad and tuner 28 are used.
2. **Transmitter for the day (unattended, `--power-dbm 22.8` = cap; QPSK-only runs may use 24.8):**
```
python -m sounder.tx --transmit --path amplifier --callsign OE3TEC --freq 144.880e6 --power-dbm 22.8 \
  --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 \
  --alternate-rrc-window 6 --duration 7200 --max-duration 7200 --long-run \
  --beacon --beacon-interval-s 600
```
   The start line shows `amplifier` and the operating point (gain 44); heartbeat in `logs/onair.jsonl` every 60 s. Check it before the first site; stop with Ctrl-C, then the amplifier off.
3. **NLOS, stationary (5-8 minutes per site, engine off; gqrx look, noise check, range run).** Expected levels: +22.8 dBm is about 35 dB above the "0 dBm" runs of 10-25/26 (whose real power was about -12 dBm) and 33 dB above the -10 dBm runs of 11-01.
| Site | Earlier result | Expected at +22.8 dBm | Tuner |
|---|---|---|---|
| Shadowed spot at the end of the highway run | 10-25, about -12 dBm real: SNR -17 dB, nothing decoded (hill in the path) | SNR about +18 dB | 49.6 |
| Site G / road from Site A | 10-25 (about -21 dBm real, moving): header 82 %, best QPSK 2/3 @14.15k; 11-01 (0 dBm, moving): median SNR 25 dB, 16-QAM 2/3 | about -71 to -76 dBm | 33.8 |
| Highway, a safe stop in the stretch that decoded | 10-25: decoded only there | about -80 to -85 dBm | 49.6 |
| Site C (LOS, the far marginal site) | 10-26 (about -12 dBm real): SNR 20 dB, best QPSK 1/2 @14.15k | about -61 dBm (too strong for a verified tuner at +22.8) | use `--power-dbm 10` there, tuner 28 |
```
python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=<table> --duration 180 --no-compare --site "NAME nlos" --note "amplifier 22.8 dBm, antenna height, weather"
```
4. **High speed (the one route with a steady 100 km/h):** the highway Site B - Site C of 10-25 (86-96 km/h for about 4 minutes). Then (about -12 dBm real) 693 of about 1300 bursts found, header 77.5 %, no mode with PER <= 10 %, decoding only on a short stretch. Earlier mobile result for comparison: 11-01 Site A -> Site G (0 dBm, NLOS, moving): SNR 25 dB median, 16-QAM 2/3 @28.3k, 26.9 kbit/s. Tuner **49.6** for the whole route (strongest measured part about -82 dBm at +22.8 dBm); one `overload:` event: 33.8 for the next pass. GPS tracker running (`tools/gps/run_gps.sh`); the passenger runs the laptop, the driver never touches the equipment. A stationary run at the start of the route, then blocks of 120 s while driving, a stationary run at the end (shadowed spot, row 1 of the table above).
```
python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 120 --no-compare --site "highway block N moving" --note "amplifier 22.8 dBm, about 100 km/h"
```
5. **Evaluation at home:** `python3 -m analysis.onair_report <run dirs> --site-card docs/onair-site-card.csv` (per-run table, site card), `python3 -m analysis.morse_check recordings/<recording>.cf32 --offset-hz 0 --search-hz 500` for every run with a beacon (the field_check recording; 180 s with a 120 s interval holds at least one beacon); results into `docs/test-plan.md` and the site card. The beacon costs 3.3 s per interval (0.55 % at 600 s).
**Site A LOS check (prepared by task 0059 item 1; one stationary run, owner decides when).** Question: does the amplifier path see the
Site A path loss of 2026-11-01 (79 dB port to port: -89.0 dBm at -10 dBm, 6 runs, 0 dBi excess +4 dB) or that of 10-26 (about 10-12 dB more)?
At +22.8 dBm the 11-01 level would be about -56 dBm, above every verified tuner (runbook), so the run uses **`--power-dbm 0`**: expected
**-79 dBm** if 11-01 is right (tuner 49.6 is verified up to -74.4 dBm for 64-QAM: 4.6 dB margin; GQRX look first as usual), about -90 dBm if 10-26 is right.
```
python -m sounder.tx --transmit --path amplifier --callsign OE3TEC --freq 144.850e6 --power-dbm 0 \
  --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 --duration 300
python3 -m analysis.field_check --device rtlsdr --freq 144.850e6 --gain-elements TUNER=49.6 --duration 180 --no-compare --site "Site A LOS check" --note "amplifier 0 dBm, engine off, same spot as 11-01"
```
Compare `burst_power_dbm` of `field_check.json` with the 11-01 runs (-88.6 to -89.7 dBm at -10 dBm), corrected by +10 dB for the power
difference (the amplifier path's 0 dBm is on the true scale, +-0.5 dB; the 11-01 direct path was verified as nominal + 0.6 to 1.3 dB, so expect
the new value about 1 dB below -79 if everything else is equal): **-80 +- 3 dBm: the 11-01 level is real** (the 10-25/26 days were weak, as the
conducted re-check of 11-01 says); **-87 dBm or lower: not real** (something in today's or the 11-01 chain differs: then a conducted check of the
amplifier chain at the TX PC before more range claims). Any `overload:` event: repeat at `--power-dbm -10`.

**Stop and check the cables when:** the received power is more than 10 dB below the table value at a LOS site; an `overload:` line; the heartbeat missing; any odd smell. Callsign in every frame; no radiating run without the owner's go-ahead.

## Next field day (task 0047, planning update 39; do these first, in this order)
Since task 0047 the transmitter sends the **Kaiser pulse by default** (ADR 0024; `--plain-rrc` for the plain RRC) and `--alternate-rrc-window 6`
alternates plain and Kaiser cycles (log labels `plain` / `kaiser6`; logs before 2026-11-01 evening say `default` for the plain cycles, and
`threshold_check --split-by-shaping` reads both). The receiver keeps the full clock grid (ADR 0025 addendum as corrected 2026-11-01; the 5-point grid is the option `field_check --sfo-grid proposal`).
`field_check` writes the SNR of every burst into `bursts.csv` (`snr_db`), so runs can be pooled without decoding again.
Write the list of cable pieces and adapters between the Lime, Homemade1 and the antenna into the site-card note or the TX log note of the day
(risk register item 28: on 2026-10-25/26 the chain was 11-13 dB weaker than labelled and nobody noticed).

**(a) Reference run first: Site A, -10 dBm, 180 s ladder.** Transmitter (constant power, no schedule, Kaiser alternation kept):
```
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -10 \
  --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 \
  --alternate-rrc-window 6 --duration 7200 --max-duration 7200 --long-run
```
Laptop at Site A, engine off, tuner 49.6: start the power trace, then the range run:
```
python3 -m analysis.power_trace --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 60 --out trace_ref.json
python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 180 --no-compare --site "Site A ref" --note "reference run, TX -10 dBm, engine off, cable list in TX log note"
```
Expected (2026-11-01): SNR 23-25 dB, received power -25.6 to -26.4 dBFS (about -89 dBm) at tuner 49.6. **A drop of more than 3 dB: stop,
check the cables and connectors on both sides before continuing**; nothing else of the day is comparable until it is explained.

**(b) Connector test** (2 minutes at a close site, transmitter on): power trace running, then flex the cable at the car connector, the whip
and the dongle one after the other, about 20 s each with 10 s rest between; write down the second and the part when STEP / FLUTTER appears:
```
python3 -m analysis.power_trace --device rtlsdr --freq 144.880e6 --gain-elements TUNER=28 --duration 120 --out trace_connector.json
```
(tuner 28 below 100 m at -10 dBm, runbook rule; 19.7 if the `overload:` line or the trace shows clipping.) No warning while flexing:
the receive connector is not the cause of the weak earlier days (`analysis/results/receive_loss_0047/report.md`: the noise data already
allow at most about 2 dB at Site B).

**(c) Threshold session at Site A** (the SNR slots 4-12 dB are still empty). The power schedule only lowers the digital level and reaches about
-26 dBm, so the transmitter is **restarted** at each power (600 s each; the measured SNR counts, not the label); `--alternate-rrc-window 6`
is kept so that plain / Kaiser cycles accumulate for the 0.1 dB criterion of ADR 0024 (about 100 cycles per shaping at 8-14 dB):
```
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -25 --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 --alternate-rrc-window 6 --duration 600
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -30 --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 --alternate-rrc-window 6 --duration 600
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -35 --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 --alternate-rrc-window 6 --duration 600
```
(direct table, checked 2026-11-01: gain 34 / 30 / 24 at -12.5 / -13.5 / -12.0 dBFS.) Laptop: 180 s runs back to back, `--no-compare`,
three per power step (name the power in `--site`):
```
python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 180 --no-compare --site "Site A thr -25" --note "threshold session, TX -25 dBm, engine off"
```
Evaluation at home: `python3 -m analysis.threshold_check LABEL=analysis/results/field_<rec> ... --split-by-shaping logs/onair.jsonl --out analysis/results/<dir>`
(per-burst `snr_db` from `field_check`, no re-decode).

**(d) HackRF recording** (ADR 0025 addendum: the HackRF is the only receiver without a measured `sfo_ppm`): if the HackRF
is in the car, one 120 s range run with it at a close site (`field_check --device hackrf`, gains from the runbook).

## Readiness before the next field day (task 0043, 2026-10-31; do these in this order)
Checked by Claude Code on 2026-10-31: every `python -m` command of the field documents exists with these flags (`python3 tools/check_field_commands.py`, 60 commands, 0 problems; also part of every sync report), and the TX and laptop commands below ran as dry runs (`--run`: ladder with `--alternate-rrc-window` and `--power-schedule`, `field_check`, `threshold_check --split-by-shaping` on the dry-run log; one three-rate cycle 48.3 s, every burst assigned to its cycle). Nothing radiated.

| # | Where | What must be true | How to check | Status 2026-10-31 |
|---|---|---|---|---|
| 1 | TX PC | Code of task 0043 present (`--path direct`, direct table) | `git log --oneline -3` shows task 0043; `python3 tools/check_field_commands.py` prints 0 problems | done |
| 2 | TX PC | Direct-path operating table measured | `python3 -m bench.operating_point --lookup -10 --path direct` prints "direct-chain table measured 2026-10-31..." and gain 50, -13.3 dBFS | done (2026-10-31, 144.880 MHz, power at the Homemade1 output; the antenna cable loss is unknown, so the antenna sees slightly less than the nominal power) |
| 3 | TX PC | LO null stored for 144.880 MHz | `bench/lime_tx_correction.json` has an entry 144880000 of 2026-10-31 (-48 to -62 dBc) | done; valid within +-1 MHz, so any `--freq` in the data segment is covered |
| 4 | TX PC | **Cabling:** Lime TX -> Homemade1 -> antenna cable -> antenna, nothing else (no switch, no relay board, no pads) | look | owner, on the day (the bench is on the combiner now) |
| 5 | TX PC | **Owner flag** `"direct_antenna_path_confirmed": true` in `bench/switch_config.local.json` (untracked) | without it `sounder.tx --transmit --path direct` refuses before the Lime opens | owner, on the day, after item 4; set it back to false when the Lime returns to the bench |
| 6 | TX PC and laptop | NTP synchronised | `timedatectl` shows "System clock synchronized: yes" | owner, before leaving |
| 7 | TX PC | Transmitter started with the command below; the start line and the first heartbeat (60 s) in `logs/onair.jsonl` | `tail -2 logs/onair.jsonl`: `"path": "direct"`, a heartbeat with the current power and shaping | owner, before leaving |
| 8 | laptop | dongle warm, GPS tracker running, `bench/station.local.json` copied | `field_check` prints `GPS: fix ...` | owner, at the first site |
| 9 | first site | transmitter still alive | the ladder shows all modes at the first (close) site | owner |

**Command on the TX PC** (types the callsign at the prompt; 2 h at most, then restart):
```
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -10 \
  --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 \
  --alternate-rrc-window 6 --power-schedule "-10:600,-15:600,-20:600" \
  --duration 7200 --max-duration 7200 --long-run
```
**Commands on the laptop, per site:** noise check `python3 -m analysis.field_check --noise-only --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --site "NAME"`, then the range run `python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 180 --no-compare --site "NAME" --note "los/nlos, antenna height, TX -10 dBm, engine off, weather"` (decode after the recording: about 1 min on a 4-core PC with `--no-compare`, about 2 min without it; see step 3 below).

## Field day checklist (planning update 30, 2026-10-29; do these in this order)
Prerequisites: task 0033 item 3 is done (TX flags `--alternate-rrc-window` and `--power-schedule` exist; checked 2026-10-31). Task 0043 (TX without the bench switch, `--path direct`) is done (code, direct-path table and LO null measured 2026-10-31); the owner cables Lime TX -> Homemade1 -> antenna cable -> antenna and sets the flag on the day (readiness table above, items 4-5); until then these commands are refused. Everything else is as in the sections below (ferrite on, GPS tracker, noise check at each site, gain table, engine off for every run, car stationary, `--note` with engine state, TX power and "LOS (map tool)" where known).
**At home, before leaving:** start the transmitter (command in "Transmitter PC") with two additions: `--alternate-rrc-window 6` (every second cycle uses the Kaiser pulse of ADR 0024; tests the new pulse on air) and `--power-schedule "-10:600,-15:600,-20:600"` (steps -10, -15, -20 dBm in 10-minute blocks, repeated; never above `--power-dbm -10`). The tool allows at most 7200 s per run (`--long-run`; 14400 s is refused), so the command is (checked against the code, task 0033):
```
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -10 \
  --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 \
  --alternate-rrc-window 6 --power-schedule "-10:600,-15:600,-20:600" \
  --duration 7200 --max-duration 7200 --long-run
```
The confirmation prompt names the schedule and the Kaiser cycles. The power steps lower the digital level only (TX gain stays at the -10 dBm operating point, gain 50 on the direct table; -20 dBm is about -23 dBFS RMS, above the -30 dBFS floor). `logs/onair.jsonl` gets one `power_step` line per step and one `ladder_cycle` line per 48 s cycle (cycle number, `plain` / `kaiser6` since task 0047, before `default` / `kaiser6`, counter range); the heartbeat shows the current power and shaping. Confirm the heartbeat in `logs/onair.jsonl` shows the schedule before you drive away. For a day longer than 2 h the run must be restarted (or the owner raises the long-run limit).
**Site 1: Site A (LOS), engine off.** Gqrx look, noise check, then **6 x 180 s ladder runs back to back** (about 20 minutes: two full power blocks, about 15, 10 and 5 dB SNR). Result: ADR 0024 check (default vs Kaiser cycles, same site and hour) and thresholds at 5-15 dB. Write the start time of every run into your notes.
**Site 2: Site B, engine off:** noise check, 3 x 180 s (the transmitter keeps stepping power; per-burst SNR is measured, the power need not be matched to the run). This is the 100 uW headline for D3 and covers about 0 to 10 dB.
**Site 3 and 4: further line-of-sight sites** (checked with the map tool; name it in the site card note), engine off, 2 x 180 s each. They fill the SNR gaps (the evaluation shows which SNR values are still missing: see `docs/field-day-plan.md` "Threshold confirmation").
**If the strong signal at 144.96 MHz is heard again:** look at it in gqrx, note what it is, how long, and the gain used.
**At the end of the day:** copy `logs/onair.jsonl` from the transmitter PC; send the sync zip with the summaries. Claude Code's evaluation: `python3 -m analysis.threshold_check LABEL=<rec>_bursts.csv ... --split-by-shaping logs/onair.jsonl --out analysis/results/<dir>` (ADR 0024 table: PER per mode and rate, default against Kaiser, 95 % intervals, groups under 100 bursts marked too small) and the pooled threshold table. **Do not** drive with the engine on for these runs; the mobile tests stay parked until the PA question (priorities) is settled.

**Order of the next field days (owner, 2026-10-31):** first the open RTL-SDR tests (ADR 0024 alternating cycles, thresholds at the sites, real `sfo_ppm`) and the long-burst test below on the same day; the **closed on-air loop with the HackRF** (`analysis/two_station_onair.py`) follows on a later day, with the owner's go-ahead.

## Long-burst test (task 0044 item 4; same day, one close site, about 15 minutes)
Purpose: see on the air what the closed loop of task 0038 gave on the bench (64.4 kbit/s end-to-end at 2048 bytes) and what longer bursts add: PER per burst size (a longer burst has more codewords and is exposed to fading longer) and the burst-only goodput, from which the end-to-end figure follows. Expected in a clean channel (study `analysis/results/burst_size_0044/report.md`, 90 ms exchange): 64.4 / 87 / 103 kbit/s end-to-end at 2048 / 4096 / 7936 bytes; burst-only (what `field_check` prints, checked on dry runs 2026-10-31): 100.5 / 114 / 122 kbit/s.
**Site:** close, line of sight, 30-200 m from the transmitter, car stationary, engine off; aim for an SNR of 20-30 dB in 34 kHz (64-QAM 5/6 needs about 21 dB). Tuner gain from the runbook table (at -20 dBm and 100-200 m the signal is below -75 dBm: 49.6; if the recorder reports clipping, the next lower gain).
**Transmitter PC** (through the remote desktop: stop the long ladder run with Ctrl-C first, restart it afterwards with the command at the top of this page). One run per burst size, 120 s each; start -20 dBm, raise to -10 dBm only if the noise check plus the first run show less than 20 dB:
```
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -20 --mode packets --frame v1 --payload-mode "64-QAM 5/6" --payload-rate 28300 --payload-bytes 2048 --duration 120
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -20 --mode packets --frame v1 --payload-mode "64-QAM 5/6" --payload-rate 28300 --payload-bytes 4096 --duration 120
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -20 --mode packets --frame v1 --payload-mode "64-QAM 5/6" --payload-rate 28300 --payload-bytes 7936 --duration 120
```
**Laptop**, during each TX run (start it a few seconds after the transmitter; name the size in `--site`):
```
python3 -m analysis.field_check --noise-only --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --site "NAME long"
python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 100 --no-compare --site "NAME long 2048" --note "long bursts 2048 B, 64-QAM 5/6, TX -20 dBm, engine off"
```
(repeat the second line with 4096 and 7936 in `--site` and `--note`). The table shows one row, 64-QAM 5/6 at 28.3k, with PER and the burst-only goodput; the SNR line is right also for these long bursts (the transmitter is on air 94-96 % of the time; `field_check` uses the quiet blocks since 2026-10-31). Write down PER and SNR per size. End-to-end goodput = user bits / (burst air time + 90 ms) x (1 - PER), computed at home (`tnc.links.burst_airtime_s`); the 0.4 s of the Python turn-around (task 0038 item 3) is the bench prototype's, not the modem's.
**Result that counts:** PER of 64-QAM 5/6 per burst size at the same SNR; if 7936 bytes shows clearly more PER than 2048 at the same SNR, the burst-size defaults (`max_burst_bytes`, `max_burst_airtime_s`, task 0044 item 2) are reviewed with this number.

## Power trace (task 0047 item 3)
Once per second the received burst power and the noise in the 34 kHz channel (dBm with the calibration of the gain setting), with warnings: **STEP** (burst power steps by more than 3 dB), **NOISE** (noise changes by more than 2 dB), **FLUTTER** (more than 4 dB between the highest and lowest second of the last 10: a contact that comes and goes); summary at the end or Ctrl-C (median, 5th / 95th percentile, steps). Use: (a) **connector test**: start it, transmitter on, flex the cable at the car connector, the whip and the dongle one after the other, write down the second and the part when a warning appears; (b) **reference check** at each site: the median burst power against the site card (Site A, -10 dBm: about -89 dBm at tuner 49.6; a drop of more than 3 dB: stop and check cables and connectors). Works with the ladder and with long bursts. Receive only; it records to `recordings/` (not committed) while it runs.
```
python3 -m analysis.power_trace --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 120 --out trace.json
python3 -m analysis.power_trace --device hackrf --freq 144.880e6 --gain-elements LNA=16,VGA=20 --duration 120 --out trace.json
python3 -m analysis.power_trace recordings/rec_rtlsdr_<UTC>.cf32 --out trace.json
```
Seconds without enough burst blocks (SNR below about 8 dB, or the transmitter off) show `-` and are skipped by the detectors. The first 15 s after a start can drift by 3 dB (tuner warm-up on the RTL-SDR, seen on 2026-11-01): wait with the connector test until the first lines are steady.

## Closed-loop day: wall-clock exchange time (task 0051 item 3; measurement settles the convention)
**Priority order of the closed-loop day (task 0052 item 8, 2026-11-03):**
1. **Wall-clock exchange time** (this section, first command). It decides which column of the goodput tables is real: **conservative** (burst + 90 ms), **protocol** (burst + 53.25 ms) or neither (`docs/tnc-design.md` section 3; risk register item 29, radio hardware turn-around). Record with it: the HackRF needs a minimum ACK delay of 45 ms as the responder (`tnc.limits.HACKRF_MIN_ACK_DELAY_S`, second command below), and the bench host's physical turn-around was 280-405 ms (`docs/test-plan.md`), so expect the measured value to be far above both columns for this prototype.
2. The closed-loop run (second command: wall time per exchange, rate controller on a live link).
3. The **margin ceiling test** (end of this section), only after 1 and 2 gave usable data.
4. Everything else of the day (two more fixed links, native file transfer).
Question: do the 90-92 ms of ADR 0016 contain the data burst's own preamble + header? Analysis (`analysis/results/exchange_convention_0051/report.md`, script `analysis/exchange_convention_0051.py`):
yes, they do (data burst header 36.75 ms + ACK 36.75 ms + 3 x 5 ms + training), so the tables (`burst_airtime_s` + 90 ms) count the header twice; protocol-time goodput would be 6-35 % higher
(64-QAM 5/6: 76.4 / 96.6 / 110.8 kbit/s at 2048 / 4096 / 7936 B instead of 65.2 / 87.2 / 104.1). The owner decided on 2026-11-03: two columns, conservative (burst + 90 ms, headline) and protocol (burst + 53.25 ms), plus a third column measured (wall-clock) from this day (`docs/tnc-design.md` section 3). What the hardware can add is the wall-clock
time of one exchange: **data burst start to ACK end, per exchange**, with the Lime and the HackRF as the two stations (the closed on-air loop of ADR 0013 / task 0044 item 5, owner's go-ahead for the run,
both radios on one PC and two antennas: `analysis/two_station_onair.py` gates; the real split Lime-at-home / HackRF-in-the-field is not built, see `docs/test-plan.md`, so this is the same-site variant).
Command (both directions, 30 exchanges each; LBT once at the start, callsign in every header, -10 dBm at the antenna port, the typed confirmation names both stations, run limited to 600 s; the answer
of the Lime TX is the ACK of the HackRF and the other way round):
```
python3 -m analysis.two_station_loop --transmit --turnaround --exchanges 30 --payload-bytes 250 --directions a2b,b2a --freq 144.925e6 --lime-dbm -10 --hackrf-dbm -10 --hackrf-amp --session-max 600 --callsign OE3TEC --lbt-device rtlsdr
python3 -m analysis.two_station_loop --transmit --loop --snr native --directions a2b,b2a --protocol-s 30 --max-wall 150 --session-max 600 --freq 144.925e6 --lime-dbm -10 --hackrf-dbm -10 --hackrf-amp --callsign OE3TEC --lbt-device rtlsdr
```
(Optional second `--turnaround` run with `--min-ack-delay-ms 45` for the HackRF as responder, `tnc.limits.HACKRF_MIN_ACK_DELAY_S`.) Per exchange the `turnaround_*.csv` of `analysis/results/two_station_<UTC>/` has
`seg_s` (air time of the data burst and of the ACK as seen on the Lime stream) and `gap_s` (end of the data burst to the start of the ACK); **exchange time = seg_s[0] + gap_s + seg_s[1]**; the loop run adds
`wall_per_exchange_ms` (includes the Python decode, not a modem number). Evaluation at home: compare median exchange time with (a) the model of the table (burst + 90 ms), (b) the self-consistent one (burst + 53.25 ms)
and with the physical turn-around of the bench (280-405 ms, `docs/test-plan.md`). Expected: the host turn-around (Python decode, HackRF TX start 180 ms, RX transfer 64 ms) dominates by far, so the measurement
gives the cost of this prototype, not of the final modem; it still fixes the radio-side parts (ACK air time, TX-to-RX switching, the HackRF restart) in wall time and shows which convention the hardware is nearer to.
**To do (nothing invented):** the CSV has no ready `exchange_s` column and the turn-around data burst is always the base mode (QPSK 1/2 at 7.08 ksym/s), so a long 64-QAM burst is not part of this
tool; an `--exchange-time` column and a selectable burst mode are not in the code yet (task 0051 follow-up). Until then two sizes (`--payload-bytes 60` and `250`) show that the exchange time grows with the burst length only.

**Margin ceiling test, moving station on a closed loop (optional follow-up of `analysis/results/followups_0051/report.md`, recommendation 3).** In the emulator a margin ceiling of about 4 dB (`modem.olla.Olla` argument `hi`, default 12 dB; optionally with `up` 0.15) gives +3 to +5 kbit/s on drifting, shadowed and fading links and nothing on a static one; the risk is a harder step down after a real fade, which only a moving station on a real loop shows. The loop takes it as `--margin-hi DB` (and `--margin-up DB`; defaults 12 / 0.3 = `modem.olla`, task 0052); the station profiles of `tnc/ratestart.py` do not carry it (a product setting only if the field test supports it). Record the baseline and the ceiling run on the same drive, HackRF in the car, Lime at home or the same-site variant with the emulated fade (the real split Lime-at-home / HackRF-in-the-field is not built); all radiating rules of ADR 0013 apply (callsign in every header, LBT, -10 dBm at the antenna port, owner's go-ahead for the run, session limit, switch back to `term`):
```
python3 -m analysis.two_station_loop --transmit --loop --snr native --directions a2b,b2a --protocol-s 300 --max-wall 600 --session-max 600 --freq 144.925e6 --lime-dbm -10 --hackrf-dbm -10 --hackrf-amp --callsign OE3TEC --lbt-device rtlsdr
python3 -m analysis.two_station_loop --transmit --loop --snr native --dropout 3,30,30 --rules none --directions a2b,b2a --protocol-s 300 --max-wall 600 --session-max 600 --freq 144.925e6 --lime-dbm -10 --hackrf-dbm -10 --hackrf-amp --callsign OE3TEC --lbt-device rtlsdr
python3 -m analysis.two_station_loop --transmit --loop --snr native --margin-hi 4 --directions a2b,b2a --protocol-s 300 --max-wall 600 --session-max 600 --freq 144.925e6 --lime-dbm -10 --hackrf-dbm -10 --hackrf-amp --callsign OE3TEC --lbt-device rtlsdr
```
(The first line is the baseline on the drive, the second adds the emulated 3 s dropouts of 30 dB every 30 s, the third is the ceiling run (repeat it with `--dropout 3,30,30 --rules none` for the dropout comparison). Compare goodput per exchange and the fraction of exchanges with retries; a ceiling that raises goodput by 3-5 kbit/s but doubles the retries after a fade is not adopted. Expected gain on a static link: nothing.)

## Two more fixed links, recorded one-way (task 0051 item 4; same day or one more, 10-30 minutes per site)
Purpose: `T_valid` 300 s for fixed links (ADR 0027, `analysis/results/rate_start_0048/report.md`) rests on 1.05 site-hours of one or two sites (`analysis/field_gaps_0048.py`). Two more fixed sites chosen by the owner
(one of them **Site A, directly after the reference run (a)**, so the transmitter and the path are known), 30 minutes each: SNR changes up to 600 s apart need that length (300 s runs back to back give about 100 pairs at
a 300 s gap per site).
**Transmitter PC** (home, through the remote desktop: stop the long ladder run with Ctrl-C first, restart it afterwards with the command of the reference run; callsign in every header, LBT on, -10 dBm, `--transmit`
only with the owner's go-ahead for the run). One short data burst (one codeword, 250 B) every 10 s for 30 minutes (180 bursts, under 1 % of the time on air):
```
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -10 --mode packets --frame v1 --payload-mode "16-QAM 3/4" --payload-rate 28300 --payload-bytes 250 --gap-ms 10000 --duration 1800 --max-duration 1800 --long-run
```
**Laptop** at each site (engine off, car stationary, antenna position unchanged for the whole run, tuner gain from the runbook table; receive only, nothing is transmitted from the site). Six runs of 300 s back to back
(a few seconds between runs; one raw recording per run stays small), the site named in `--site`:
```
python3 -m analysis.field_check --noise-only --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --site "NAME beacon"
python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 300 --no-compare --site "NAME beacon 1" --note "one-way beacon every 10 s, TX -10 dBm, engine off, T_valid data"
```
(repeat the second line with the numbers 2-6.) At home, per site one group of the six result folders:
```
python3 -m analysis.field_gaps_0048 --extra "NAME=analysis/results/field_rec_rtlsdr_<UTC1>,analysis/results/field_rec_rtlsdr_<UTC2>" --extra "NAME2=analysis/results/field_rec_rtlsdr_<UTC7>,analysis/results/field_rec_rtlsdr_<UTC8>"
```
The default groups stay, the new ones are added to the pooled gap table and to the variability-detector replay, `field_gaps.json` gets a `site_hours` entry, and the output goes to
`analysis/results/rate_start_0048_extra/` (the default run without `--extra` still writes `rate_start_0048/` unchanged; the folder names carry the UTC time stamp that gives the absolute time). Decision rule: if the median
and 90th percentile of the 300 s bin stay within the earlier values, `T_valid` 300 s for fixed links stands on three or more sites; otherwise the report names the site that differs.
**Pings against data bursts for the header bias (`hdr_bias_db`, +0.7 dB at the fast rates): left out.** A comparison needs ping bursts (`sounder.tx --ack`, header-only) interleaved with the data bursts of the same
link; a transmitter run sends one burst type only, so it would take a second set of transmissions (extra on-air time and a second TX restart per site). The rule of this item is "only without extra transmissions";
the bias stays at its default 0 and the existing 17 500-burst comparison (header against payload SINR) stands.

## File transfer on the native interface, two stations on air (task 0050): open until the owner has the closed-loop day
Status: **open, nothing to run before the closed on-air loop of ADR 0013 / task 0044 item 5 exists.** The program (`apps/filexfer`, commands `send` and `listen` with `--interface native`, see `apps/filexfer/README.md`) is only a client of
the modem's native port; it has no transmit switch. Everything measured so far is simulation (`apps/filexfer/results/native_0050/`: KISS 105-107 and native 106-109 kbit/s at 64-QAM 5/6 on a clean channel, 16-QAM 3/4 68-70, automatic mode 104-107).
What the day has to answer, in this order (each step needs the owner's go-ahead for that run, the callsign in every frame, listen-before-talk on, -10 dBm at the antenna port, a limited duration; the switch returns to `term`):
1. **Prerequisite (not built yet):** the native server on a modem with a real backend (today `python -m tnc.server --backend radio` and `python -m tnc.native` are the emulator), on both stations (Lime + HackRF as in `analysis/two_station_onair.py`).
   Until then this item cannot be run; the on-air tools above stay the way to the closed loop.
2. **First on-air file:** a 100 kB seeded file (the program's `testfile 100k` command), sender and receiver attended by the owner, the receiver listening (`--auto-accept` the sender's callsign only), one direction, fixed 64-QAM 5/6 if the link carries it,
   else automatic mode. Success = verified file (SHA-256 check of the program) and a goodput figure; compare with the emulator row of the same mode in `apps/filexfer/results/native_0050/table.md`.
3. **KISS profile against native on the same link** (same file, same minute, two runs) to see the report rounds' cost on a real channel; the HackRF's `min_ack_delay_s` (59.5 ms since task 0054 item 8, was 45 ms; `tnc.limits`) applies to both.
4. **Interrupt and resume:** switch the sender's attenuator or antenna off for 70 s (the program declares the link lost after 60 s without a delivered block), restore, send the same file again: the receiver's partial file must resume.
Evaluation at home: wall-clock goodput against the table and against the emulator at the measured SNR; the exchange-convention finding (section "Closed-loop day: wall-clock exchange time") applies to the comparison. No command of this item transmits by itself: every on-air
run is started by the owner on the day with the on-air flags of `docs/onair-test-procedure.md`. Dry run at home (simulation, nothing is transmitted): `python3 -m apps.filexfer.native_grid --quick --seeds 1 --sizes 100000 --out grid_dry`.

## Where to read (in this order)
1. This page (5 min).
2. `docs/field-runbook.md`: sections "RTL-SDR gain", "D2-D5: on the road", "Noise check at each site" (step 0 = gqrx), "What to expect".
3. `analysis/README.md`, section "RTL-SDR on the laptop"; `tools/gps/README.md` (GPS tracker).
4. `docs/field-document-index.md` for the rest (regulation, callsign document, RF3 setup).

## Choices that decide what you learn
| Question | Setting | Why |
|---|---|---|
| Which payload rates? | **`--ladder-rates 28300,14150,7080`** at every site from about 1 km on, and at any site where 64-QAM already fails at 28300. At short distances (D1 style) the default 28300 alone is enough. | Halving the symbol rate halves the noise bandwidth: +3 dB per step (+6 dB at 7075) for the same mode, at half / a quarter of the goodput. Only the three-rate scan shows where each mode stops and which rate wins. One cycle (11 modes x 10 bursts x 3 rates) lasts about 48 s (measured with the frame builder; 28300 alone: 10.5 s), so use a **recording of 180 s** (3-4 cycles, 30-40 bursts per mode and rate); 120 s is enough with 28300 alone. |
| Payload length? | Keep `--payload-bytes 250` (default of the ladder) for D2-D4. | All sites stay comparable. A shorter or longer payload changes the PER at the same SNR; do that only as a separate, labelled run at one site. |
| TX power? | -10 dBm default; **write the power into `--note`** (the log has it too). 0 dBm only after the base mode failed at -10 dBm (owner's decision). | The headline is "kbps at PER <= 10 % with 100 uW". |
| Receiver gain? | Table in the runbook; tuner 49.6 beyond about 300 m, but **49.6 clips from -66 dBm**: at 100-300 m use 28, at 30-100 m 19.7. Bursts of 64-QAM clip about 7 dB earlier than CW. | Any clipped sample spoils the high modes; the recorder prints the clipping figure: if it is not zero, lower the gain and repeat. |
| Channel? | 144.880 MHz; after the gqrx look (runbook step 0) move within the data segment (`--freq`) if a carrier sits in 144.863-144.897 MHz. Transmitter and receiver must use the same `--freq`. | In-channel spurs seen at 144.8874 and 144.8945 MHz. |

## Transmitter PC (home, unattended; position known)
Before leaving (about 10 minutes): NTP synchronised (`timedatectl`), Lime TX cabled directly to Homemade1 and the antenna (no switch: the relay board is not used), `direct_antenna_path_confirmed` set in `bench/switch_config.local.json` (see runbook), the operating table of the direct path measured (task 0043), no other heavy job running (at most cores - 2 jobs while the Lime transmits), power saving off (no sleep). Start (the tool asks for the callsign to be typed and names the duration):
```
python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -10 \
  --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 \
  --duration 7200 --max-duration 7200 --long-run
```
Heartbeat every 60 s in `logs/onair.jsonl`; stop with Ctrl-C or `kill <pid>`. **Check the log line of the start, and confirm the heartbeat is still running when you reach the first site** (the owner can check the heartbeat through the remote desktop to the TX PC; it does not run unattended, he restarts it from there if needed). A run that stopped silently looks like "no signal" at the site. After the day copy `logs/onair.jsonl` to the laptop for `analysis.onair_report`.

## Receiver laptop (at each site, about 5-8 minutes; stop the car first)
Preparation once per day: laptop on battery if possible, dongle plugged in 15-20 minutes earlier (warm-up), USB 2 port, antenna on a USB extension with ferrite, GPS tracker running (`tools/gps/run_gps.sh`): `field_check` and `record` use it on UDP 5005 by default and print `GPS: fix, N satellites, ...` or a warning (a missing tracker never stops the run; `--no-gps` switches it off); `bench/station.local.json` (copied from the transmitter PC, never committed) gives distance and bearing to the transmitter. The commands below need no `--gps-udp`. Per site:
1. **Look at the band** (gqrx, 1-2 minutes, transmitter running is fine): our channel free? narrow carriers? LED lamps / chargers? Close gqrx afterwards.
2. **Noise check** (20 s): `python3 -m analysis.field_check --noise-only --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --site "NAME"` -> median noise in 34 kHz and verdict (receiver-limited or site noise dominates). If site noise dominates, cures in the runbook (move the antenna, ferrite, battery); repeat once.
3. **Range run** (180 s): `python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 180 --no-compare --site "NAME" --note "los/nlos, antenna height, TX -10 dBm, weather"`. After the recording it prints a PRELIMINARY table after about 13 s (only the first 3-4 windows, about a third of the bursts, some rows missing: do not read PER from it), the final one after about 1 min (4-core PC; 75 s with 2 cores), and appends the row to `docs/onair-site-card.csv`. `--no-compare` gives the same bursts, table and site-card row and leaves out only the "without blanker / filter" numbers, which can be computed at home from the recording; without it the decode takes about 2 min (119-140 s on 4 cores, about 185 s on 2; measured 2026-10-31 with search v2 on a real 180 s Site A recording).
4. Write the result into your own notes at once (site, mode that works, header CRC); decide: move on, or repeat at a lower gain / a different channel.

Each task:
| Task | TX command | RX at the site | Result that counts |
|---|---|---|---|
| D2 | as above, -10 dBm, three rates | steps 1-3 at 1 km, 3 km, 10 km along line of sight (same antennas, same height, outdoors; at 100-300 m use tuner 28) | best mode at PER <= 10 % with kbps, per site; plot against distance |
| D3 | same; raise to `--power-dbm 0` only after the base mode failed | steps 1-3 farther and farther; the base mode is **QPSK 1/2 at 7.075 ksym/s** | longest distance with header CRC >= 90 % (take the 7080 row of the table) |
| D4 | same | steps 1-3 in valley / NLOS sites; add the delay spread from the site card analysis | ladder result and fading (`analysis.onair_report`) |
| D5 | same, the transmitter runs as long as the drive | the GPS is logged automatically (task 0022; the row is marked `gps: moving`); the passenger operates the laptop; run `field_check` in blocks of 120 s while driving, and a stationary one at every stop | goodput against position and speed |

## Things that find problems late (check before leaving, and again at the first site)
1. **Transmitter alive?** Heartbeat in `logs/onair.jsonl`; the first site close to home as a check: the ladder must show all modes there.
2. **Same frequency on both sides**, `--freq` identical; callsign typed on the transmitter.
3. **Clocks:** both PCs NTP; otherwise matching of runs and GPS fails. The laptop in the field has no network: sync it before leaving and let the GPS tracker (UTC) check the offset (`sounder:gps.offset_s`, warning at more than 1 s).
4. **Warm dongle and `--ppm 30`**; cold air shifts the frequency by a few ppm, the per-burst CFO estimation handles it, a recalibration is not needed.
5. **Gain against distance:** wrong gain is the commonest cause of "bad" results (clipping near, no signal far). If a site shows a header CRC far below the neighbours, repeat it at the next lower and the next higher gain before drawing a conclusion.
6. **Site noise:** the -90 dBm of the A/B day decides everything beyond 1 km; the noise check (step 2) tells whether a result is the link or the site. Always write the noise into the site card.
7. **Antenna:** same antenna, same height (or write it down); the antenna on the car roof is a different antenna than on a pole. A whip on a roof of a car has a ground plane, a handheld Diamond SRH-519 has not.
8. **Transmitter antenna** is indoors at about 10 m height behind a brick wall (D1): the first km includes that loss; keep this constant for all D2 sites; a move of the antenna outdoors changes the baseline (note it).
9. **Overload by strong stations** nearby (broadcast, pagers, TETRA): at tuner 49.6 the 8-bit ADC may be saturated by a strong out-of-channel signal even with a free channel. The clipping figure shows it; a band-pass filter at the receiver is the cure (not yet available).
10. **Disk space and time:** an RTL-SDR recording of 180 s at the recorder's default (250 kS/s, cf32) is 360 MB (`--format cu8` halves it); clear old recordings before the day (`recordings/` is not in git). Laptop battery: a full day with the dongle only needs a power bank; the USB power of a bank can add noise (step 3 of the noise check).
11. **Run order at a site:** gqrx look -> noise check -> range run. Never skip the noise check: a bad site is cheaper to move than to explain.
12. **Safety and rules:** the driver never operates the equipment; -10 dBm, callsign in every frame, no radiating test without the owner's go-ahead (ADR 0013).
13. **Privacy:** the published site card holds no receiver positions, distances or bearings.
14. **Evaluation at home:** `python3 -m analysis.onair_report <run dirs> --site-card docs/onair-site-card.csv`; send the sync zip with the recordings' summaries (not the raw files).

15. **Site card:** edit `docs/onair-site-card.csv` with a text editor, not a spreadsheet program (it changed decimal points to commas and a delimiter on 2026-10-25; repaired in update 24). Notes in the card should not contain commas or semicolons; `--note` text is quoted by the tool.
16. **Results of the first drive test:** `docs/field-results-20261025.md` (link budget: free space + 13-16 dB, noise outdoors -115 / -110 dBm, mobile much worse than stationary).

## Threshold confirmation (task 0032)
Why: the check of 2026-10-28 (`analysis/results/threshold_check_20261028/report.md`) says the real thresholds of the full receiver hold within about 1 dB (field +0.5 dB on average, the abstraction 1.5 dB conservative), but only from two SNR regions: 15 dB (Site A, near the threshold of 16-QAM and 64-QAM at 28.3 k) and about 1 dB (Site C, QPSK), plus 10 dB with the engine running. QPSK and 16-QAM at 28.3 k and 16-QAM at 7.08 k are mostly far from their threshold in those runs. The rate controller candidate (design thresholds 1 dB lower) is decided on this.
What to add to the next sessions (same transmitter setup as above, -10 dBm unless stated, three-rate ladder, engine **off** for every run; engine state and TX power into `--note`):
1. **Four to six stationary sites with SNR between 0 and 20 dB**, spread so that every 3-4 dB step is covered: for example about 0 dB (Site C at 0 dBm gives 1 dB), 4-6 dB, 8-10 dB (Site B at 0 dBm gave 9-10 dB; use the engine-off recording), 12 dB, 16-20 dB. SNR can be set by distance **or by TX power**: at one site, runs at -10, -15 and -20 dBm (`--power-dbm`) move the SNR in 5 dB steps without moving the car, with identical multipath; this is the cheapest way to get a clean PER against SNR curve. Include **a weak site**: Site B at **-10 dBm** (expected SNR about -1 dB, the base mode QPSK 1/2 at 7.08 k borderline), which also gives the header threshold.
2. **At each site one 180 s three-rate ladder** (`--ladder-rates 28300,14150,7080 --payload-bytes 250`, 3-4 cycles, 30-40 bursts per mode and rate); two runs where the site is near a threshold (the aim is at least 100 bursts per mode and rate near its 10 % point: a group has a useful interval from about 100 bursts).
3. **A noise check at each site** (20 s, `--noise-only`, TX running is fine) and the receiver gain from the table (no clipping); the engine off, same antenna position, car stationary for the whole run (a moving car invalidates the AWGN comparison).
4. The slots at 3-4 dB and 8-10 dB are the most valuable: the 7.08 k and 14.15 k rungs of QPSK 2/3-5/6 and 16-QAM, which were measured at +1.0 to +1.5 dB against the real threshold, sit there.

Evaluation (one command, one table of PER against SNR per mode and rate with both predictions and the dB shift against the real threshold and the abstraction; blanker and channel filter are on by default in `field_check` since task 0029, so the burst lists of new runs have them):
```
python3 -m analysis.threshold_check --out analysis/results/threshold_check_<date> \
    "Site A=analysis/results/field_<date>/rec_..._bursts.csv" "Site B=..." ...
```
Use the burst lists of `analysis.drive_test` (`<rec>_bursts.csv`, per-burst SNR) or of `analysis.field_check` (`bursts.csv`, then the run median SNR is used); `--preset 0032` repeats the check on the runs of 2026-10-23/25/26 for comparison, runs can be combined in one call (pooled fit per mode and rate). Read the "delta vs real" column: within +-1 dB = confirmed; a one-sided entry (`<=`, `>=`) means that mode and rate was not near its threshold at any site. The 1 dB lowering of the rate controller (task 0032 item 2) stays a candidate until this table is in.

PA: see `docs/hardware/pa-eni406l.md` (operating table; on-air use needs the owner's decision on the 0 dBm limit of ADR 0013).
