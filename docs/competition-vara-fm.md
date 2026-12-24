# VARA FM as the yardstick for goodput (research 2026-10-31, planning update 36)

Our own figures below were corrected by task 0088 (one exchange definition; old figures in `docs/goodput-figures-status.md`).

Owner's rule: our modem must be **clearly above** VARA FM wide in goodput, otherwise there is no reason to use it. This page collects what is publicly known (from user reports, not from the VARA author; the VARA protocol is closed) and compares it with our numbers on the same basis.

## What VARA FM claims and what users measure
| Statement | Value | Source |
|---|---|---|
| Wide bandwidth | about 25 kHz channel (wide); narrow about 12.4 kHz | [DARC OV quick guide](https://www.darc.de/fileadmin/filemounts/distrikte/b/ortsverbaende/40/PDF/Anleitungen/17.02.2022_EDQH-VARA-FM-Kurzanleitung.pdf) |
| Top speed, wide / narrow | "up to about 25 kbps" (one passage "26 kbps max") / "up to about 13 kbps"; these are the highest speed level of the modem, not file-transfer goodput | [Zero Retries 0004](https://www.zeroretries.org/p/zero-retries-issue-0004) |
| Example transfer log | 40,704 bytes in about 46 s: peak 16.9 kbit/s, **average about 7 kbit/s** including overhead | DARC quick guide (above) |
| Typical, same guide | about 15,000 bytes/min or more (2 kbit/s) against 5,000 bytes/min for 1200 Bd packet; logs of 63,280 and 75,451 bytes/min (8.4 and 10 kbit/s) for one transfer | DARC quick guide |
| Best users report | "25 kbps" maximum level on an 18 km line of sight at 35 dB SNR; "47k" displayed rates on UHF with a Digirig (a displayed speed level, not shown to be goodput) | [VARA-MODEM thread (Digirig forum)](https://forum.digirig.net/t/vara-fm-wide-bandwidth/853) |
| Through ordinary FM radios over the air | 4.9 kbit/s wide and 4.8 kbit/s narrow (cable between sound cards: 16.0 and 9.5 kbit/s) | [modem73fm benchmark](https://github.com/cgrant417/modem73fm) |
So: **VARA FM wide gives a peak display of 17-25 kbit/s and a realistic file-transfer goodput of about 5-10 kbit/s** (up to about 16 kbit/s on a perfect audio chain). The 30 kbit/s the owner heard is the speed level, not goodput. VARA works through any FM radio's audio (microphone / speaker connector), within the radio's audio bandwidth; our modem needs an SDR front end and uses a 34 kHz channel (40 kHz grid).

## Our numbers on the same basis (end-to-end goodput = user bits / exchange time)
Since task 0088 (owner decision 2026-12-07) there is ONE definition: **exchange = exact burst (preamble, header with its pilots, training, payload with pilots, both tails) + turn-arounds + ACK = burst + 53.2 ms** (`tnc.airtime`: `TA_S` 14.2 ms + `ACK_S` 39.01 ms). The former "90 ms" was the protocol time without the payload symbols; it already contains the data burst's own header and was never to be added to a burst (header counted twice, 36.75 ms per exchange). The two columns of task 0052 (conservative / protocol) are gone; the old figures are listed only in `docs/goodput-figures-status.md`. The table is the **exchange model (upper bound for an ideal receiver)**: clean channel, no frame loss, radio turn-around as the protocol model assumes. The headline will be the measured loop value.
**Published goodput (task 0097 A.1, 2026-12-19, the strict loop table of task 0096; replaces the table of task 0091 H.4, which is superseded and kept as `analysis/results/h4_rerun_0091/table_hat150_v3b_104096/`): the two-modem IQ loop test in the product configuration**: receiver scan 10 ms with 1024-sample blocks (the default since task 0092), V3b equaliser on, DC removal, the product profile `pi4_hat150` (hand-over measured on the Pi, decode time of the V3b receiver), ACK-ready margin 12.5 ms (task 0094), the fixed loop harness (task 0091 H.1) and the loop on the `BurstTransceiver` layer: an ACK that the receiver rules forbid is no longer put on the air (task 0096, `tools/loop_table.py` default; `--phantom-acks` reproduces the 0095 table, which is superseded as well and kept in `analysis/results/update83_0095/`). The two figures that follow from it, compared with the table of task 0091: paired median per auto row +0.95 kbit/s (range -0.24 to +4.03; 2 of 30 auto rows are lower: ALPINE 20 dB 1 MB -0.13 and STRESS 25 dB 100 kB -0.24, inside the scatter of the 8 seeds; they come from the 12.5 ms margin and the 1024-sample blocks, not from the strict rule); the strict rule itself changes no row shown here (it raised three fixed rows, +0.18, +1.475 and +0.015 kbit/s, and the mean over all 480 transfers from 33.289 to 33.322 kbit/s). Sources: `analysis/results/update84_0096/loop_rows_strict/table/table.md` and `report.md`. Otherwise the assumptions of the paragraph below are unchanged: chip delay 0.031 ms, file transfer with the rate controller's own choice, median of 8 seeds with the 2.5-97.5 % range, channel static during each burst. With a channel that changes during the burst (fd 1-5 Hz), V3b gains a median of +20.7 kbit/s on the 1 MB rows (`analysis/results/h4_rerun_0091/report.md`, measured at scan 10 ms / 4096).

| channel (Es/N0 of a 28.3 ksym/s payload) | 1 kB | 10 kB | 100 kB | 1 MB |
|---|---|---|---|---|
| AWGN 30 dB | **10.7** (10.7-10.7) | **52.3** (52.3-52.3) | **84.3** (84.1-84.4) | **89.0** (88.4-89.2) |
| AWGN 15 dB | **9.8** (9.8-10.1) | **40.0** (33.3-40.0) | **60.1** (58.7-61.0) | **63.8** (63.5-64.1) |
| ALPINE 30 dB | **10.7** (8.4-10.7) | **52.3** (37.4-52.3) | **78.6** (70.3-84.4) | **81.8** (75.5-84.8) |
| ALPINE 20 dB | **9.7** (6.6-10.6) | **42.3** (29.7-46.8) | **48.6** (30.5-60.3) | **44.7** (40.5-50.5) |
| STRESS 35 dB | **9.1** (7.0-10.7) | **42.4** (22.3-52.3) | **49.7** (40.1-72.1) | **51.2** (46.8-54.9) |
| STRESS 25 dB | **8.8** (6.9-10.6) | **34.9** (24.7-51.4) | **39.0** (29.7-56.1) | **40.7** (37.9-42.8) |

*Superseded by the table above (task 0091), kept for the record:* **Published goodput: measured in the two-modem IQ loop test, measured on the HAT (group 5) (task 0088 B.1; owner 2026-12-07: the loop values are the published ones; replaced 2026-12-09 by the re-run at the measured chip delay, task 0090 P, profile of the HAT chain at 150 kS/s with the link-layer time-outs of `pi4_batch_neon`; the table of 0088 with the 7 ms assumption is superseded).** End-to-end file transfer (apps/filexfer, unchanged link layer, two C++ modems, the present receiver: scan 100 ms, 4096-sample blocks, the rate controller's own choice), median over 8 seeds in kbit/s with the 2.5-97.5 % range of the seeds in brackets. Assumptions of every number: chip delay (TX stream -> RX stream) 0.031 ms, measured on the HAT in group 5 (4.59 samples at 150 kS/s; put on the RX side; the 7 ms H3-era assumption of the earlier table is gone), no third station, one exchange at a time, carrier offset +-2.5 kHz and sample clock +-25 ppm per station, channel drawn per attempt (ALPINE / STRESS of ADR 0005), Pi 4 NEON decode-time model, 150 kS/s device rate. **The channel is static during each burst; with a channel that evolves during the transfer (fd 1-5 Hz, task 0088 B.3) the fading rows fall to 5.6-14.8 kbit/s at 1 MB and 5.7-18.4 kbit/s at 10 kB (`analysis/results/accounting_fix_0088/report.md` section B.3): for fading paths these figures are optimistic.** A 1-byte file takes 1.3-1.9 s (offer, accept, confirm; 2.0 s in the 7 ms table). Full table (both rate policies, 1 B .. 1 MB, mean with 95 % CI, the model beside it): `analysis/results/published_0090/published.md`; where the time goes: `decomposition.md` there; change against the 7 ms table per row: `delta.md` there (auto rows: median +1.06 kbit/s, range -2.30 .. +6.18; fixed rows: median 0, -5.10 .. +2.35; `analysis/results/published_0090/summary.md`). The previous table is `analysis/results/accounting_fix_0088/published.md` (superseded). The exchange-model figures below are the upper bound for an ideal receiver.

| channel (Es/N0 of a 28.3 ksym/s payload) | 1 kB | 10 kB | 100 kB | 1 MB |
|---|---|---|---|---|
| AWGN 30 dB | **6.2** (6.2-6.2) | **36.4** (27.9-36.4) | **70.4** (67.8-70.4) | **75.6** (74.2-76.4) |
| AWGN 15 dB | **5.1** (5.1-5.1) | **26.7** (25.8-29.7) | **52.7** (38.2-53.8) | **55.5** (51.7-56.5) |
| ALPINE 30 dB | **6.2** (5.2-6.2) | **36.4** (23.0-36.4) | **61.7** (58.4-69.8) | **67.1** (61.9-72.9) |
| ALPINE 20 dB | **6.2** (5.0-6.2) | **32.7** (23.1-35.9) | **40.8** (28.5-49.5) | **38.8** (34.7-47.1) |
| STRESS 35 dB | **5.0** (2.6-6.2) | **25.2** (12.5-32.7) | **42.9** (32.5-60.6) | **42.7** (38.9-47.4) |
| STRESS 25 dB | **4.1** (1.1-6.0) | **18.8** (8.9-28.6) | **35.1** (25.8-45.0) | **35.1** (32.3-41.2) |

**Against VARA FM wide (about 5-10 kbit/s real), with the strict table of task 0096 (published by task 0097):** from 10 kB on, the goodput is 34.9-89.0 kbit/s against VARA's 5-10, and 1 kB transfers (8.8-10.7 kbit/s) are at the upper edge of VARA's range or above it. The statement below refers to the superseded task 0090 table. **Against VARA FM wide (about 5-10 kbit/s real):** from 10 kB on the measured goodput is 2-7 times above it in every channel of the table (channel static during a burst; with a channel that evolves at 1-5 Hz the fading rows are at or below VARA, task 0088 B.3); **1 kB transfers (4.1-6.2 kbit/s) are at the lower edge of VARA's range** (they were 3.5-4.3 in the 7 ms table). The cause is the fixed time of a transfer at the present receiver (1.3-1.9 s for a 1-byte file: the file engine's offer / accept / confirm exchanges and 1-8 ACK time-outs per transfer, 3-20 % of the time of a 1 kB transfer in the time-out column and 9-41 % of a 1-byte one in `analysis/results/published_0090/decomposition.md`); the receiver changes of the scan-wait analysis (scan 10 ms / 4096 blocks, burst-end trigger) aim at exactly these time-outs and are published as a separate version when their rows exist (no default changed here).
Exchange model (upper bound for an ideal receiver), kbit/s at 28.3 ksym/s:
| User bytes per burst | QPSK 1/2 | 16-QAM 3/4 | 64-QAM 5/6 |
|---|---|---|---|
| 256 (one AX.25 frame) | 12.0 | 17.2 | 18.9 |
| 512 | 16.4 | 28.2 | 33.0 |
| 1024 | 20.2 | 41.6 | 52.7 |
| **2048 (former cap)** | 22.8 | 54.4 | **75.3** (the closed-loop 64.4 of task 0038, quoted earlier, is a different figure: bench protocol time) |
| 4096 | 24.4 | 64.4 | 95.7 |
| 7936 (16 codewords, frame v1 maximum) | 25.3 | 70.7 | 110.2 |
(The 37.4 kbit/s of the D1 field table is **burst-only** goodput of 250-byte bursts, gaps and exchange excluded; end-to-end for 250 bytes it is about 19 kbit/s in the exchange model. If the radio hardware turn-around is several hundred ms the real values are lower, `docs/risk-register.md`; the sdr-dev presets of `docs/tnc-design.md` section 13 give those.)

## Conclusions
1. With **single AX.25-size frames** (256 bytes per transmission) our end-to-end goodput is 12-19 kbit/s in the exchange model (upper bound for an ideal receiver), the same class as the best VARA FM links. **Not clearly above.** That is what the file-transfer demo and a plain KISS client see today.
2. With **bursts of 2 kB and more** we are at 54-75 kbit/s in the exchange model (16-QAM 3/4 / 64-QAM 5/6) against VARA's 5-10: 5 to 15 times. This needs SNR of about 14 / 21 dB, otherwise lower modes: at Site C (QPSK) we are at 10 kbit/s, comparable to VARA at its best.
3. Therefore the design must make long bursts the normal case (aggregation, large frames, larger cap): task 0044.
