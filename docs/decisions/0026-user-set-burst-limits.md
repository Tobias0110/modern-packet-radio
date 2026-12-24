# 0026 Burst limits are user settings: max_burst_bytes and max_burst_airtime_s
Status: **accepted (owner, 2026-10-31, planning update 37): defaults 7936 B and 3 s.** Proposed in task 0044. The settings themselves follow the owner's requirement of 2026-10-31 (air time per burst is network planning, decided by the users, as for a 1200 Bd AFSK station).
Amendment 2026-12-07 (task 0088): the evidence table below and the 64.4 -> 102.9 figures are the old burst + 90 ms column (header counted twice; owner decision 21:51: that column is invalid); the decision (defaults 7936 B and 3 s) is not affected. Corrected exchange-model figures: `docs/goodput-figures-status.md`.

## Context
The TNC capped a burst at 2048 user bytes and 0.5 s of air time (`docs/tnc-design.md` section 3, the planning assistant's choice, to bound head-of-line blocking). End-to-end goodput is limited by the fixed cost per burst (preamble + header 74 ms, 90 ms exchange, ADR 0016), so the cap decides the goodput in the good modes. The owner requires goodput clearly above VARA FM wide (`docs/competition-vara-fm.md`: 5-10 kbit/s realistic) and a report in kbit/s of every limit that costs goodput (CLAUDE.md).

## Decision
Two settings, in `tnc/limits.py` (one pair of default constants), on `python -m tnc.server` (`--max-burst-bytes`, `--max-burst-airtime`) and through SETHARDWARE version 2 (sub-commands 0x06-0x0A; 0x0A QUERY_LIMITS also returns the largest single frame): `max_burst_bytes` 16-7936 (frame v1 maximum, 16 codewords x 496 bytes) and `max_burst_airtime_s` 0.2-10 s. A burst ends at whichever is reached first. Proposed defaults **7936 B and 3 s**. Frame v1 stays (no multi-burst channel access).

## Evidence (`analysis/results/burst_size_0044/report.md`; mean over AWGN, 5 / 13.4 Hz Rayleigh and dropouts, SNR 0-24 dB above each mode's threshold, 90 ms exchange = **conservative column**; see the convention note below the table)
| | QPSK 1/2 7.08k | QPSK 1/2 28.3k | 16-QAM 3/4 | 64-QAM 5/6 |
|---|---|---|---|---|
| goodput, 2048 B + 0.5 s (before) | 3.4 | 15.9 | 38.2 | 50.8 kbit/s |
| goodput, 7936 B + 3 s (proposed) | 4.5 | 18.7 | 53.5 | 82.0 kbit/s |
| wait of a short frame behind a burst, mean / worst (before) | 0.23 / 0.47 | 0.27 / 0.55 | 0.16 / 0.32 | 0.12 / 0.24 s |
| the same, proposed | 1.41 / 2.81 | 1.24 / 2.47 | 0.45 / 0.91 | 0.30 / 0.60 s |
**Convention (2026-11-03, `docs/tnc-design.md` section 3):** the table above and the 64.4 -> 102.9 below are the **conservative** column (burst + 90 ms; the 90 ms already contains the data burst's header). The **protocol** column (burst + 53.25 ms) of the fading-averaged table was **not recomputed** (it needs `analysis/burst_size_study.py` with `OVERHEADS` = 0.05325 on the sim-box: to-do for a code task); the measured (wall-clock) column is empty until the closed-loop day. Clean-AWGN line by formula, 64-QAM 5/6 at 28.3k, frames of 272 B aggregated up to the cap (`analysis/two_column_0052.py`, goodput of the frame bytes): cap 2048 B (7 frames) **62.5 conservative / 73.6 protocol**, cap 7936 B (28 frames) **102.3 / 109.0 kbit/s**; measured: — (the study's simulated 64.4 / 102.9 below differ by 1-3 % from this formula; not reconciled). The relative gain of the 7936 B cap is +64 % conservative and +48 % protocol: the cap still matters, a little less.
Clean AWGN at 64-QAM 5/6: 64.4 (2048 B) -> 102.9 kbit/s (7936 B). A mode-dependent cap gains at most 0.6 kbit/s; 2 s instead of 3 s is 0.4 kbit/s better at QPSK 28.3k and 0.2 worse at 7.08k; 0.5 s would cost 5.0 kbit/s at 16-QAM 3/4. Several bursts per channel access would add 4-6 % at 64-QAM 5/6 with a 90 ms exchange (24-43 % with the 0.4 s Python turn-around of the bench prototype).

## Consequences
Other stations wait longer at the slow modes (up to about 2.8 s at QPSK 7.08k); LBT is unchanged. A lost burst costs more air time; partial delivery by codeword limits it. Clients can send frames up to 7902 B (`QUERY_LIMITS`; in automatic mode the limit follows the base mode: 2414 B with 3 s). AX.25 connected-mode clients with N1 = 256 and window 7 are limited by their window (30.4 kbit/s at 64-QAM 5/6), not by these settings. On-air check: the long-burst field test of task 0044 item 4 (PER of 64-QAM 5/6 at 2048 / 4096 / 7936 B at the same SNR).

## Owner decision 2026-10-31
Defaults `max_burst_bytes` 7936 and `max_burst_airtime_s` 3 accepted; both stay user settings. Cost known to the owner: other stations wait up to 2.8 s (mean 1.4 s) behind a QPSK 7.08k burst.
