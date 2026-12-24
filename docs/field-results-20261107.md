# Field results 2026-11-07: first day with the amplifier (task 0059)

Transmitter: `sounder.tx --path amplifier --power-dbm 22.8` in every run (ENI 406L + 2 m low-pass, +22.8 dBm mean at the amplifier output, true
scale +-0.5 dB; Diamond X510 at 10 m, indoors; 144.850 MHz; three-rate ladder, 250 B; CW beacon on). Receiver: RTL-SDR with Diamond NR-770HSP at 1.5 m on
the car, **tuner 49.6 on every run** (owner: GQRX level at stationary sites, no table on mobile runs). Analysis only; nothing transmitted. Result files
`analysis/results/field_20261107/` (scripts, json, md; no recordings, no coordinates). **Limits:** no LOS run on this day; one receiver; the TX antenna
gain and the antenna cable loss are not calibrated (excess losses are given for 0 dBi); one power value per burst.

## What the day showed
1. **Decoding at NLOS sites and at highway speed.** Site D (NLOS): 64-QAM 5/6 at 28.3k (37.4 kbit/s best mode); Site E (NLOS, reflection only):
   16-QAM 1/2 at 28.3k; highway at about 100 km/h: header 97 %, 16-QAM 1/2 at 14.15k (16.4 kbit/s on the highway segment).
2. **NLOS costs 25-36 dB against free space** (0 dBi; add about 11 dB for the nominal antenna gains), against 0-4 dB on the LOS paths of 11-01.
3. **The receiver is not the limit:** no equalizer, delay-spread or clock problem was found; the failing site is simply below the header threshold.
4. **Our own signal clipped the dongle near the transmitter** (tuner 49.6 near the TX): harmless for QPSK / 16-QAM, fatal for 64-QAM above about 2 % clipped samples; the best mode did not change.
5. **The impulse blanker pays on the moving runs** (+1.8 kbit/s best mode on 134912Z; 84 payloads rescued, 10 lost on the day): stays on.
6. **The mobile channel is Rician (K about 6 dB) up to 60 km/h and Rayleigh-like above 90 km/h**: the sim-box assumptions (Rician K 6 dB and Rayleigh at 5 / 13.4 Hz) bracket it.

## 1. Link budget (`item1_link_budget.md`)
| run | site | P_rx dBm | SNR dB | header | ADC |
|---|---|---|---|---|---|
| 151937Z / 152340Z | Site D direction, NLOS, stationary | -91.0 / -91.5 | 21.0 / 22.2 | 100 % | margin 17-18 dB |
| 150357Z | Site E, NLOS (reflection) | -102.8 | 9.7 | 100 % | 2 impulses (not our signal) |
| 144947Z | Site F, NLOS | below -107.9 | -3.8 | 24 % | none |
| 134912Z | Site G -> Site B, moving | -94.4 (median) | 19.9 | 100 % | 157 bursts over 1 % clipped, strongest -63.3 dBm (5 dB over the 64-QAM clip point) |
| 140214Z | Site B -> Site E, moving (highway, town, country road) | -100.7 (median) | 12.2 | 90 % | 5 bursts, strongest -65.1 dBm |
**Site A LOS check: open** (no LOS run); prepared in `docs/field-day-plan.md` ("Site A LOS check", `--power-dbm 0`, expected -79 dBm if the 11-01 level is real, threshold -87 dBm).

## 2. Headroom at the ladder top: Site D NLOS (`item2_headroom.md`)
| run | 64-QAM 5/6 @28.3k | payload SINR median / p10 | margin over the 18.44 dB threshold | goodput 250 / 2048 / 7936 B (conservative / protocol, kbit/s) |
|---|---|---|---|---|
| 151937Z | 30/30, PER 0 | 21.9 / 21.1 dB | +3.4 dB | 14.1 / 19.1, 65.2 / 76.4, 104.1 / 110.8 |
| 152340Z | 26/30, PER 13 % | 19.8 / 18.9 dB | +1.3 dB | 12.2 / 16.5, 56.5 / 66.2, 90.2 / 96.0 |
Every other mode PER 0 (64-QAM 3/4 3 % in the second run). Room for a denser mode: about 13 dB between the measured SINR and the 35 dB receiver cap
(18-20 dB to 40 dB). The two runs 4-6 minutes apart are not the same channel: equal power (0.5 dB), but SINR 2 dB lower in the second run with
slightly fewer equalizer taps. The 2048 / 7936 B goodput assumes the 250 B PER (optimistic for long bursts).

## 3. The two Site E sites, 24 % against 100 % header (`item3_site_e.md`)
**Low SNR.** Header training SINR 3.4 dB (Site F) against 16.5 dB, a 13.4 dB gap: about 10 dB less signal and 3.4 dB more broadband noise. Header
SINR = SNR + 6.8 dB at both sites (no equalizer loss); the Site F run lies on the day's header success curve (39 % at 3-4 dB, 88 % at 5-6 dB) and
fades slowly over the 3 minutes (47 % -> 0-4 % success per 30 s). Ruled out: delay spread (taps up to +-8 T change nothing, 77 % of the bursts choose
1 tap; no echo above -20 / -25 dB from 1.5 to 8 T: spread below about 1 T at 7.075 ksym/s), interference (no spur, broadband noise), clock (CFO as at
the good site). The two overload events at Site E are wide-band impulses (1-2 ms); one cost a header.

## 4. Moving runs
**(a) Per speed** (`item4a_speed.md`; `analysis.onair_report` now builds this table for v1 runs from the GPS log, tested). 140214Z by segment
(speed rule: >= 80 km/h highway, < 50 town, else country road; no map): highway 2563 bursts, header 97 %, best 16-QAM 1/2 @14.15k 16.4 kbit/s;
town 982, 74 %, QPSK 1/2 @7.08k 5.2 kbit/s; country road 561, 86 %, QPSK 1/2 @14.15k 10.4 kbit/s. Speed itself is not the limit: on 134912Z the bin above
90 km/h (624 bursts) decodes at header 100 %, pooled PER 9 %, best 16-QAM 3/4 @28.3k 30.3 kbit/s; the bins are dominated by distance and terrain.
**(b) Fading** (`item4b_doppler.md`): Doppler is not measurable from per-burst data (`doppler_check` needs v0 frames; CFO vs GPS radial speed
correlation 0.1-0.2). Burst-power statistics against Jakes models with the GPS speed and the real burst times: Rician K about 6 dB at 5-60 km/h,
K about 3 dB at 60-90 km/h, Rayleigh-like above 90 km/h (1 % fade -7.1 dB measured, -6.8 Rayleigh, -3.8 K 6 dB with burst averaging). Limit: one
value per burst (15-85 ms averaging, at least 77 ms apart).
**(c) ADC overload** (`item4c_overload.md`): QPSK and 16-QAM decode up to more than 20 % clipped samples; 64-QAM fails above about 2 % (PER 25-100 %).
Best mode and goodput unchanged with the overloaded bursts excluded or included: the owner's practice cost nothing on this day; `field_check` keeps
excluding them.
**(d) Blanker** (`item4d_blanker.md`): rescued / lost payloads 30 / 5 (134912Z, 9.2 impulses/s), 50 / 3 (140214Z), 4 / 2 (150357Z); best mode +1.8 kbit/s
on 134912Z (16-QAM 2/3 26.9 against 16-QAM 1/2 25.1), +2.0 and +4.7 kbit/s on the 11-01 Site A and mobile runs; no cost on quiet runs. **Stays on.**

## 5. Trace-driven rate control (`item5_trace_rc.md`): not possible with the existing tools (stopped)
The adapter is small, but the model is not: the PER abstraction of `sim/ratecontrol` predicts 0.89-1.00 success for 16- and 64-QAM where the moving
runs measured 0.31-0.87 (30-60 points too optimistic), so any controller / oracle goodput from it would be fiction. Other reasons: one value per burst
(median 133 ms apart, gaps up to 5 s), no clipping term, 10 % of 140214Z without a header value, and the ladder tests one mode per burst. The trace tools
have no margin-ceiling option (`modem.olla` and `analysis/two_station_loop.py --margin-hi` have it, on air / emulator only). What is missing: a per-burst
success model fitted on the ladder runs (SINR, mode, rate, clip, speed), or the closed-loop day (`docs/todo-later-tests.md` item 3).
