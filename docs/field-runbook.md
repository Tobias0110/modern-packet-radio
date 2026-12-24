# Field runbook (first outdoor days)

All commands were checked against the code on 2026-10-21 (task 0017). Listen-before-talk is off by default in this test tool (`--lbt` to use it; a test setting, the released modem has it on by default, ADR 0020), so the transmitter PC needs no receiver. Every on-air start asks for the callsign to be typed; the confirmation of a long run names its duration.

## Before the first day (once, about 30 minutes)
1. **Cabling (since 2026-10-31, no switch):** Lime TX -> Homemade1 -> antenna cable -> 2 m antenna (the bench switch and its relay board are not part of the field setup; the Lime RX stays on whatever the bench needs, it is not used for the transmission). Set `direct_antenna_path_confirmed` to true in the local file `bench/switch_config.local.json` (untracked; `bench/switch_config.json` stays false in git). At -10 dBm no SWR measurement is needed (a poor SWR costs range, it cannot damage anything).
2. **Laptop:** packages, udev rules and the DVB blacklist as in `analysis/README.md` (section RTL-SDR on the laptop); test: `python3 -m analysis.record --device rtlsdr --gain-elements TUNER=49.6 --duration 10`, then `python3 -m analysis.analyze recordings/<file>.cf32`. Warm up the dongle 20 minutes before a run (it drifts about 2 Hz/s in the first minutes; the recorder default `--ppm` is 30 for the RTL-SDR and the receiver tracks the rest). GPS tracker: walking bench test once (task 0015).
3. **Clocks:** laptop and development PC on NTP.

## RTL-SDR gain (calibration of task 0016; Lime at -10 dBm at the antenna port, 0 dBi antennas, free space)
| Distance | Received power | Tuner gain |
|---|---|---|
| beyond about 300 m | below -75 dBm | 49.6 (noise -116.5 dBm in 34 kHz; clips at -66 dBm) |
| 100-300 m | -66 ... -75 dBm | 28 (clips at -54 dBm) |
| 30-100 m | -55 ... -66 dBm | 19.7 |
| closer than 30 m | above -55 dBm | 8.7-14.4 |
If the recorder reports clipping, lower the gain; if the SNR is low, raise it.
**Field day 2026-11-01 (task 0046 item 6):** in front of the house with -10 dBm (direct path) the signal was about -72 dBm, 17-25 dB below this table's assumption (TX antenna indoors), and tuner 49.6 clipped on our own signal (35 overload events). **Owner decision 2026-11-01 (accepted): this rule is now the runbook rule.** Rule: tuner 28 below 100 m at -10 dBm, 19.7 at 0 dBm or whenever the `overload:` line shows events; 49.6 from 300 m. Note: since 2026-11-01 the TX powers are real (the earlier days were about 11-13 dB weaker than labelled, `docs/field-results-20261101.md`), so the received levels of this table's calibration day are not comparable.

### RTL-SDR gain for the amplifier power (task 0058 item 3, 2026-11-07)
The table above is for -10 dBm; `--path amplifier --power-dbm 22.8` is 32.8 dB stronger. **Inputs (measured, no invented values):**
* Clip points of the R820T dongle (task 0016, `analysis/rx_calibration_rtlsdr.json`): tuner 49.6 / 38.6 at -66.3 dBm, 33.8 at -62.5 dBm, 28 at -54.1 dBm; 19.7, 14.4
  and 8.7 did not clip up to the end of the calibration range (about -54 dBm). **These were measured with the QPSK sounder waveform (peak-to-mean 5.2 dB), not CW,
  so 64-QAM bursts (7.3 dB) clip about 2 dB earlier, not 7 dB** (the 7 dB of the HackRF table is against CW). Clip for 64-QAM: 49.6 -68.4, 33.8 -64.6,
  28 -56.2 dBm. Rule: keep the strongest expected burst power at least 6 dB below that: **49.6 up to -74.4 dBm, 33.8 up to -70.6, 28 up to -62.2**; 19.7
  is linear up to about -56 dBm for 64-QAM, but its margin above that is not measured; nothing is measured above about -54 dBm.
* Received burst power at -10 dBm, field day 2026-11-01 (corrected TX powers; `burst_power_dbm` of `field_check.json`): in front of the house (TX
  antenna indoors) -71.2 to -72.3 dBm; Site A LOS -88.6 to -89.7 dBm; Site B LOS -98.3 dBm;
  Site A -> Site G moving at 0 dBm: median -89.0 dBm, header SINR 90th percentile 7 dB and maximum 11.5 dB above the median (a lower bound for
  the spread: the SINR caps at 35-40 dB).
* **Correction:** the working figure "free space + 13-16 dB" (`docs/field-results-20261025.md`) comes from the 10-25/26 days whose TX power was
  11-13 dB below its label; with the corrected powers of 2026-11-01 the line-of-sight loss is **free space + 0 to 4 dB**. The table uses both ends.
**Expected received power (strongest = free space, typical LOS = free space + 4 dB) and the tuner for the strongest value** (RTL-SDR, 0 dBi-class
antennas as on 2026-11-01; NLOS and mobile paths are 10-30 dB weaker but have strong spots: always set for the strongest part):

| distance | free space | `--power-dbm 22.8` (strongest / typical, tuner) | `10` | `0` |
|---|---|---|---|---|
| 0.1 km | 55.7 dB | -33 / -37 dBm, **not measured** (above the calibration range; see the rule) | -46 / -50 dBm, **not measured** (above the calibration range; see the rule) | -56 / -60 dBm, **not measured** (above the calibration range; see the rule) |
| 0.3 km | 65.2 dB | -42 / -46 dBm, **not measured** (above the calibration range; see the rule) | -55 / -59 dBm, **not measured** (above the calibration range; see the rule) | -65 / -69 dBm, 28 |
| 0.5 km | 69.6 dB | -47 / -51 dBm, **not measured** (above the calibration range; see the rule) | -60 / -64 dBm, 19.7 (linear to -56 dBm measured; 6 dB margin not verifiable) | -70 / -74 dBm, 28 |
| 1 km | 75.7 dB | -53 / -57 dBm, **not measured** (above the calibration range; see the rule) | -66 / -70 dBm, 28 | -76 / -80 dBm, 49.6 |
| 2 km | 81.7 dB | -59 / -63 dBm, 19.7 (linear to -56 dBm measured; 6 dB margin not verifiable) | -72 / -76 dBm, 33.8 | -82 / -86 dBm, 49.6 |
| 5 km | 89.6 dB | -67 / -71 dBm, 28 | -80 / -84 dBm, 49.6 | -90 / -94 dBm, 49.6 |
| 10 km | 95.7 dB | -73 / -77 dBm, 33.8 | -86 / -90 dBm, 49.6 | -96 / -100 dBm, 49.6 |
| 20 km | 101.7 dB | -79 / -83 dBm, 49.6 | -92 / -96 dBm, 49.6 | -102 / -106 dBm, 49.6 |

**Rules.**
* **Moving receiver:** set the gain for the strongest part of the route (the nearest point to the transmitter, or a hill with sight of it) and accept
  the loss at the weak end; the `overload:` line and the clip figure of `field_check` decide: any overload event or clipped burst at a strong part
  means one tuner step lower for the next run. Do not change the gain during a run.
* **Within about 2 km at +22.8 dBm (and 0.5 km at +10 dBm) no tuner setting is verified** (the dongle was not calibrated above -54 dBm). Either use
  less power for near sites (`--power-dbm 10` or `0`), or put a fixed attenuator in the receiver's antenna line (one of the 1 W bench pads,
  10-20 dB) and take the row 10-20 dB further out; note the attenuator in `--note`. Tuner 8.7 is the last resort; its noise is -89 dBm in 34 kHz.
* **Supervised start at home, receiver in the next room:** the level there is not measured (2026-11-01: tuner 49.6 overloaded at -10 dBm; outdoors at
  close range -72 dBm at -10 dBm). Start with `--power-dbm 0` on the amplifier path and **tuner 19.7 with a 20 dB pad in the receiver's antenna line**
  (expected about -82 dBm if the next room is like the close-range point: well inside the range), check `overload:`; then +10 dBm with the same setting
  (about -72 dBm). Do not run +22.8 dBm at home with the receiver in the house unless the pad brings the level below -62 dBm (a 30 dB pad and tuner 28).

## HackRF gain (task 0020, AMP on, recorder device rate 2 MS/s; LNA in 8 dB steps 0-40, VGA 20-30, never VGA 40)
| Distance | Received power | Gain elements (`--device hackrf --gain-elements AMP=14,LNA=..,VGA=..`) |
|---|---|---|
| beyond about 100 m | below -57 dBm | `AMP=14,LNA=40,VGA=20` (noise -114.3 dBm in 34 kHz, NF 14.3 dB, clips at -57 dBm) |
| 30-100 m | -57 ... -49 dBm | `AMP=14,LNA=32,VGA=20` (clips at -49 dBm) |
| closer than 30 m | above -49 dBm | `AMP=14,LNA=16,VGA=20` (no clipping up to -45.6 dBm measured) |
The recorder keeps the amplifier off unless `AMP=14` is in `--gain-elements` (or `--amp` is given).
**Clip levels above were measured with a CW tone; 64-QAM bursts have 7.3 dB peak-to-mean, so the mean power at which a burst clips is about 7 dB lower** (30-100 m row: use the next lower gain from -56 dBm on; at 3 m use `AMP=0,LNA=16,VGA=20`). Watch the clipping figure the recorder prints; any clipped samples: lower the gain and repeat.

## A/B of the receivers (one field site, optional)
During one 5-minute ladder run of the transmitter: `python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 120 --site "NAME A/B rtlsdr"`, then the HackRF on the same antenna and place: `python3 -m analysis.field_check --device hackrf --freq 144.880e6 --gain-elements AMP=14,LNA=40,VGA=20 --duration 120 --site "NAME A/B hackrf"`. **Choose a weak signal, otherwise the comparison is hidden by the impairment cap of both chains (SINR 28-30 dB):** at the 30 m site of D1 use `--power-dbm -35` on the transmitter (about -92 dBm received, SNR about 25 dB with the RTL-SDR at tuner 49.6 and about 23 dB with the HackRF) and a transmitter run of at least 8 minutes (`--duration 480`): RTL-SDR 120 s, HackRF 120 s, RTL-SDR 120 s again (the first and last RTL-SDR runs show whether the link itself drifted). Same antenna and position for all three; the 3 m / 30 m repeat of D1 at -20 dBm with the HackRF (gain table above) is a second, simpler comparison with the D1 data. The SNR of the `field_check.json` files is the comparison (bench: RTL-SDR NF 12.2 dB, HackRF 14.3 dB +-1.5 dB, i.e. expect the RTL-SDR 0-3 dB ahead at equal antennas).

## D1: first light (15 minutes, receiver in the next room or the garden, 3-30 m)
`--power-dbm -20` resolves on the direct-path table (task 0043, 2026-10-31) to gain 40 and -13.2 dBFS at the Homemade1 output (`-35`: gain 24). The D1 runs of 2026-10-23 went through switch RF3 with the old table, whose antenna power was uncertain by the unmeasured RF3 loss; compare a repeat with them by the measured SNR, not by the nominal power.
Transmitter PC (the tool asks for a typed confirmation):
`python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -20 --mode sounder --duration 60`
Laptop: `python3 -m analysis.record --device rtlsdr --freq 144.880e6 --gain-elements TUNER=14.4 --duration 40`, then `python3 -m analysis.analyze recordings/<file>.cf32`: expect frames found, header CRC 100 %, SINR 30-40 dB (the chain caps at about 40 dB; a higher power is not better here).
Then the ladder scan (0017): `python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -20 --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --payload-rate 28300 --duration 180` and on the laptop `python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=14.4 --duration 120`: the table must show all modes with PER about 0.

## D2-D5: on the road
The transmitter PC runs unattended in the garden or at home (`--long-run`): ladder scan at -10 dBm, started before leaving:
`python -m sounder.tx --transmit --path direct --callsign OE3TEC --freq 144.880e6 --power-dbm -10 --mode packets --frame v1 --payload-mode ladder --payload-bytes 250 --ladder-rates 28300,14150,7080 --duration 7200 --max-duration 7200 --long-run`
(the command of `docs/field-day-plan.md`; `--duration` is needed as well: without it a run lasts 10 s. Without `--long-run` the limit is 600 s. Ladder defaults: 28300 sym/s, 250 bytes, 10 bursts per mode; one cycle of the three rates lasts 48 s, of 28300 alone 10.5 s. Stop early with Ctrl-C or `kill <pid>` (SIGTERM): both mute and close the Lime.) A heartbeat line goes into `logs/onair.jsonl` every 60 s; the log `logs/onair.jsonl` records the start and stop times. If the owner prefers a second person at the transmitter, the runs can be shorter.
At each site (about 5-8 minutes, order: gqrx look, noise check, range run; see `docs/field-day-plan.md`): antenna up, tuner gain from the table (49.6 for anything beyond 300 m), `python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --duration 180 --no-compare --site "NAME" --note "los/nlos, antenna height, TX -10 dBm, weather"` (180 s = 3-4 cycles of the three-rate ladder; 120 s is enough with 28300 alone). After the recording it prints a PRELIMINARY table (after about 13 s with `--no-compare`, 33 s without; it holds only the first 3-4 windows, a third of the bursts, so do not read PER from it) and the final one after the full decode (see the next paragraph for the times). The GPS tracker on UDP 5005 is used automatically (task 0022): the position, the distance and the bearing to the transmitter (`bench/station.local.json`) go into the report and the site card; a missing tracker only warns (`--no-gps` switches it off). It shows: bursts found, header CRC, SNR, the table per mode (bursts, PER, SINR), the best sustainable mode (PER 10 % or less) and its goodput (user bits over burst airtime x (1 - PER), gaps excluded), and appends one row to `docs/onair-site-card.csv` (time, position, receiver settings, result). For the mobile run (D5) just drive (the GPS is logged by default; `--gps-udp N` only for a tracker on another port, `tools/gps/README.md`); the passenger runs the laptop. Safety first: the driver never operates the equipment.
Impulse blanker (ADR 0022, task 0026): on by default. The final table is the one with the blanker, and the line `blanker:` gives impulses per second, the blanked fraction and the best mode without the blanker. `--no-blanker` switches it off. Channel-select filter (ADR 0023, task 0029): also on by default, after the blanker's detector; the line `channel filter:` gives payload / header OK and the best mode without it (`--no-channel-filter` off). Decode time with search v2 (ADR 0025), blanker and filter on, measured 2026-10-31 on a real 180 s three-rate recording (Site A, 1244 bursts) on the 4-core PC: **about 2 min** (119-140 s; about 185 s with 2 cores), because every window is decoded with and without blanker / filter for the comparison; **with `--no-compare` about 1 min** (50-57 s on 4 cores, 75 s on 2), with the same bursts, table and site-card row, only the "without" numbers missing. Use `--no-compare` at the site; the comparison can be run at home on the recording. The PRELIMINARY table shows the final path but only the first windows. ADC overload (task 0030): the line `overload:` gives the clipped events and the overloaded bursts, which are kept out of the PER table; an event means a strong station clipped the dongle; lower the tuner gain if it repeats.
Distances to try: 1 km, 3 km, 10 km along line of sight, then the valley sites; on a weak site raise the TX power to 0 dBm only after the base mode failed at -10 dBm (`--power-dbm 0`, owner's decision; `--allow-high-power` is only needed above 0 dBm and is not to be used).

## Site noise warning (2026-10-24)
On the A/B day the noise at the antenna was -90 dBm in 34 kHz, 26 dB above the RTL-SDR's own floor (HackRF: -93 dBm, 21 dB above its floor): the site or the laptop next to the antenna set the noise, not the receiver. Range results depend on it, so check the noise at every site (next section). (Power-based figures; valid. The HackRF decode rates of that day are invalid: replayed buffers, see docs/hackrf-recording-gaps-0054.md, task 0056.)

## Noise check at each site (2 minutes, the transmitter may keep running)
**Engine off** for the noise check and for every stationary range run (task 0023: the ignition puts broadband impulses at 21.7 Hz at idle into the receiver; they cost up to 16 % PER at 28.3 k and do not show in gqrx). Only the mobile run (D5) is done with the engine running.

The check measures the noise between the transmitter's bursts (10th percentile of 2 ms windows, the ladder has 20 ms gaps); with a signal without gaps in the channel (sounder mode, another station) it takes the noise from a band beside the channel; if the signal is more than 35 dB above the noise (receiver close to the transmitter) it gives no verdict, because the 8-bit receiver's dynamic range limits the estimate: then check farther away or with the transmitter off.
0. **Look at the band first (gqrx, 2 minutes, owner's idea 2026-10-25; open question: the LED lights near the site, on during the noisy A/B day 2026-10-24 and off on 2026-10-23, are untested suspects: switch them while watching):** RTL-SDR in gqrx at 144.880 MHz, 1-2 MS/s, waterfall and FFT, gain at about the planned value, transmitter off. Watch about 1 minute for: narrow carriers inside 144.863-144.897 MHz (our channel; two such spurs were seen in the recordings, 144.8874 and 144.8945 MHz), other stations, a broad rise of the floor, anything that blinks. Then **switch the suspects on and off one by one while watching** (LED lamps, chargers, monitors, the laptop's power supply, the router): a source shows as an immediate change of the floor or a comb of spurs. Close gqrx before recording: one program at a time can use the dongle. Decide the site (or the position of the antenna) on what you see, then do steps 1-4.
1. Antenna connected, the gain of the planned run: `python3 -m analysis.field_check --noise-only --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6 --site "NAME noise antenna"` (HackRF: `--device hackrf --gain-elements AMP=14,LNA=40,VGA=20`). It records 20 s and prints the noise in 34 kHz in dBm (median and 90th percentile of short windows), the receiver's own floor for that setting, the excess and a verdict: receiver-limited (excess below 3 dB) or site noise dominates (above 6 dB), plus the slope of the noise floor and the strongest narrow spurs with their frequencies.
2. Same command and gain with a 50 ohm load on the receiver input instead of the antenna (`--site "NAME noise load"`): the difference between 1 and 2 is the external noise; if the load reading is also high, the noise enters through the laptop, the USB cable or the dongle itself.
3. If the excess is above 6 dB: put the antenna 2-3 m away from the laptop on a USB extension cable with a ferrite on it **directly in front of the dongle** (owner, 2026-10-25: this reduced the noise floor drastically; it stays on permanently), run the laptop on battery (charger unplugged), plug the dongle into a USB 2 port (not USB 3: its spectrum reaches into the 2 m band), switch off other electronics nearby (phones, power banks, LED lamps), then repeat 1. A narrow spur at a fixed frequency points at a clock (laptop, USB, display); a broad rise points at a switching supply or USB 3.
4. Note the median noise in dBm in the site card; the SNR of the range runs is received power minus the higher of the site noise and the receiver floor.

## What to expect (free space, 0 dBi antennas; estimates; valley paths lose 20-40 dB more)
**SNR = received power - max(site noise, receiver floor).** The left SNR column assumes the receiver floor (RTL-SDR tuner 49.6: -116.5 dBm in 34 kHz), the right one the site floor of the A/B day (-90 dBm). Free-space loss at 144.9 MHz: 75.7 dB at 1 km, +20 dB per decade of distance.
**D1 check (2026-10-23, -20 dBm, antennas of about 0 dBi):** 3 m indoors was 7 dB, 30 m with one brick wall 11 dB below free space, so the table below is a reasonable upper bound; the real distance slope is to be measured in D2 on one line-of-sight path (several distances, same antennas, outdoors, no wall). Note the RTL-SDR gain: tuner 19.7 has a noise floor of about -95 dBm in 34 kHz, use 49.6 for anything beyond 300 m.
| Distance | Received power at -10 dBm | SNR, receiver floor -116.5 dBm: -10 / 0 dBm | SNR, site floor -90 dBm: -10 / 0 dBm |
|---|---|---|---|
| 100 m | -65.7 dBm | 51 dB (chain-capped at about 40 dB) | 24 / 34 dB |
| 1 km | -85.7 dBm | 31 / 41 dB | 4 / 14 dB |
| 3 km | -95.2 dBm | 21 / 31 dB | -5 / 5 dB |
| 10 km | -105.7 dBm | 11 / 21 dB | -16 / -6 dB |
| 30 km | -115.2 dBm | 1 / 11 dB | -25 / -15 dB |
Receiver-limited, 31 dB at 1 km carries all modes up to 64-QAM 5/6 with a fade margin; at 3 km about 16-QAM 3/4 to 64-QAM 2/3; at 10 km QPSK to 16-QAM 1/2 and the base mode. With a -90 dBm site floor, -10 dBm reach (design SNR without / with the 10 dB fade margin of `docs/onair-evaluation.md`): base mode QPSK 1/2 at 7.075 k (-2.2 dB) about 2.1 / 0.7 km, QPSK 1/2 at 28.3 k (3.8 dB) 1.1 / 0.33 km, 64-QAM 5/6 (20.0 dB) 160 / 50 m; 0 dBm about three times further. Reduce the site noise first (previous section). Antenna gains (a dipole has 2 dBi, a Yagi 7-10 dBi) add directly.

## When something is odd
Stop transmitting (Ctrl-C ends the run: TX muted, Lime closed), write the observation into the run notes, and continue only when the cause is clear. Interference from or to other stations: stop and move the frequency inside the data segment (`--freq`); the channel choice of task 0009 lists the alternatives.
