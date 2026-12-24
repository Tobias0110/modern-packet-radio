# Field day 2026-11-01: analysis summary (task 0046)

**First look (item 0):** +11-13 dB received power at the same nominal TX power against 10-25/26, at all sites. Settled by two conducted checks on 2026-11-01: the direct chain matches its table (+0.6..+1.3 dB), the switch RF3 path adds only 2.5 dB. Today's powers are real; the 10-25/26 runs were about 11-13 dB below their labels (probably the short cable pieces of those days). `item0_link_budget.md`.

| Item | Report | Result |
|---|---|---|
| 1 run map | `items123_runs.md` | all card labels agree with the TX log; Site B -10/-15/-20/-25 are four separate TX runs; Site A six recordings = one TX run |
| 2 Kaiser (ADR 0024) | `items123_report.md` | Site A saturated (0 failures); pooled Kaiser - default -0.4 dB [-1.6, +0.4]; no penalty > 1.5 dB |
| 3 thresholds | `items123_report.md` | pooled +0.09 dB vs real thresholds, -1.9 dB vs abstraction; 4-12 dB slots empty; OLLA thresholds 1.0-1.7 dB conservative, no change needed |
| 4 long bursts | `items45_report.md` | 0 failures in 1365 bursts (2048 / 4096 / 7936 B at about 25 dB); end-to-end 65.2 / 87.2 / 104.1 kbit/s; flat error power along the burst |
| 5 sample clock | `items45_report.md` | RTL-SDR +16..+19 ppm; 5-point grid decodes the same bursts with 26 % less window CPU |
| 6 beacon, overload | `items678_report.md` | 144.962 MHz beacon, 0.75 s every 15 min (same as 10-26); home overload is our own signal at tuner 49.6 |
| 7 noise, site card | `items678_report.md` | Site A -114.3, Site B -110.5, home -110.2 dBm in 34 kHz; fix list for the owner |
| 8 mobile, headline | `items678_report.md` | moving NLOS 0 dBm: 16-QAM 2/3, 26.9 kbit/s; Site A: 37.4 kbit/s, Site B: 32.7 kbit/s at -10 dBm |
Open: the -20 dBm Site B run reads about 7 dB too much SNR (cause not found); `field_check` writes no per-burst SNR. Per-burst re-decodes (`items123_persnr/`, 4.8 MB) and the per-burst clock table (`items45_remote/items45_sfo_bursts.json`) are kept locally, not in git.
