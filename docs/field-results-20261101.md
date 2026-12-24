Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Field results 2026-11-01 (task 0046; read this first)

First field day with `--path direct` (Lime TX -> Homemade1 -> antenna), the direct-path table, search v2, the Kaiser alternation and long bursts. Details: `analysis/results/field_20261101/` (`summary.md` and the item reports).

## 1. The link budget (item 0): today's powers are real, the earlier days were weak
- At the same nominal power the received signal was **11-13 dB stronger** than on 10-25/26 at all repeated sites, also right next to the transmitter (so not propagation or weather); receiver, calibration and gain unchanged; TX log at the table's settings.
- **Conducted re-check (owner cabling, 2026-11-01):** the direct chain matches the table of 2026-10-31 within **+0.6 to +1.3 dB** (30 dB attenuator to the FSU), also at the exact TX-log settings. **The powers of 2026-11-01 are real** (about nominal + 1 dB at the Homemade1 output; antenna cable loss unknown, the same on all days). No transmitter correction needed.
- The switch RF3 path with today's cables adds only 2.5 dB (assumed 1.32), so **the switch is not the source**. The 10-25/26 runs were about **11-13 dB below their labels** ("-10 dBm" was about -21 dBm, "0 dBm" about -12 dBm); the likely cause is the short cable pieces / adapters of those days (changed since; not measurable unless they still exist). Their SNR, PER curves and thresholds stay valid; their power labels and range claims do not.

## 2. Headline (measured SNR in 34 kHz; burst-only goodput of the 250-byte ladder at PER <= 10 %)
| Site | TX (nominal, real about +1 dB) | SNR | Best mode | Goodput |
|---|---|---|---|---|
| Site A, LOS, 6 runs | -10 dBm (100 uW) | 23.1-25.0 dB | 64-QAM 5/6 @28.3k | 37.4 kbit/s |
| Site B | -10 dBm | 13.4 dB | 16-QAM 5/6 @28.3k | 32.7 kbit/s |
| Site B | -15 dBm | 7.8 dB | QPSK 5/6 @28.3k | 23.8 kbit/s |
| Site B | -20 dBm | see note | QPSK 2/3 @7.08k | 7.2 kbit/s |
| Site B | -25 dBm (3 uW) | -2.2 dB | QPSK 2/3 @7.08k (PER 10 %) | 6.6 kbit/s |
| Site A -> Site G, moving, NLOS | 0 dBm | 25 dB median | 16-QAM 2/3 @28.3k | 26.9 kbit/s |
Note: the -20 dBm run reads 7.5 dB SNR but behaves like about -0.5 dB (QPSK 1/2 at 28.3k fails 40/40; header SINR 6.7 dB); its received power fell only 2 dB from the -15 dBm run; cause not found. Quote measured SNR next to any nominal power.
**Long bursts (Site A, about 25 dB, 64-QAM 5/6):** no failure in 1365 bursts / 11 402 codewords at 2048 / 4096 / 7936 B; goodput by formula: **these are formula values, not measured exchanges** (burst air times of the recordings plus the 90 ms convention; the field day measured the bursts' PER, not the wall-clock time of an exchange). Two columns (`docs/tnc-design.md` section 3, `analysis/two_column_0052.py`), kbit/s at 2048 / 4096 / 7936 B: **conservative (burst + 90 ms) 65.2 / 87.2 / 104.1, protocol (burst + 53.25 ms) 76.4 / 96.6 / 110.8, measured (wall-clock) — (closed-loop day)**; as the study predicted (ADR 0026). Error power flat along the 0.52 s burst. This supports 7936 B for static LOS links with a few dB of margin; nothing is known yet near the threshold or with fading.

## 3. Decisions for the owner
1. **Kaiser pulse (ADR 0024):** on air no penalty above about 1.5 dB (pooled -0.4 dB, 95 % interval -1.6..+0.4 dB); simulation says 0.01-0.07 dB. Switch it on by default, or repeat with about 100 cycles per shaping at 8-14 dB SNR (about 2.7 h with the full ladder) if the 0.1 dB criterion must be shown on air.
2. **Sample-clock grid (`SFO_GRID`):** the 5-point grid decoded exactly the same bursts as the full grid (8784 of 8786 both) with 26 % less window-decode CPU; RTL-SDR offset +16 to +19 ppm as before. Adopt it, or wait for a HackRF recording (the only open condition).
3. **Rate-controller thresholds:** the design thresholds lie 1.0-1.7 dB above the field 10 % points; lowering them by 1 dB gains about +0.5 kbit/s on average (up to +1.6 kbit/s at a switching point). Recommendation: no change (OLLA's margin absorbs it); `lower_db = 1.0` if you want it.
4. **Runbook gain below 100 m:** next to the transmitter and -10 dBm the RTL-SDR at tuner 49.6 sits at its clip point (our own signal, about -72 dBm, clipped). Proposal: tuner 28 below 100 m at -10 dBm, 19.7 at 0 dBm or when `overload:` shows events.
5. **Site card fixes** (text editor): see `analysis/results/field_20261101/items678_report.md`, section "Item 7" (row 37 note: the station is the 144.962 MHz beacon, rows 40 on at 144.850 MHz, row 50 engine state, empty columns).

## 4. Other findings
- The "unknown station" is a **beacon at 144.962 MHz, 0.75 s every 15 min**, the same as the 144.96 MHz signal of 10-26; it clips the dongle at Site A (at least -60 dBm) but cost no burst. The blanker's 6.2 impulses/s in that run are the ignition, not the beacon.
- ADC overload at home is our own signal (tuner too high), at Site A only the beacon.
- Noise: Site A -114.3 dBm in 34 kHz (2.2 dB over the receiver floor), Site B -110.5, in front of home -110.2 (engine on +0.5 dB).
- `field_check` writes no per-burst SNR, so `threshold_check` falls back to the run median on its burst lists; the analysis re-decoded the recordings to get it. Proposal: let `field_check` write `snr_db` per burst.
- Threshold coverage: 4-8 dB and 8-12 dB SNR still have no mode with 100 bursts near its 10 % point; 12-16 dB half. The next threshold runs need stationary sites at 4-12 dB (at Site B -15 / -20 dBm).
