Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Task 0048 item 7: native message goodput through the whole path

Script `analysis/native_goodput_0048.py` (4 s on the PC). Path: native client -> TCP -> native server -> aggregator -> `radio_pair`, fixed mode set by `SET`, 40 messages per run, one message per burst, virtual clock stepped one exchange at a time (the 4 x `max_burst_bytes` back-pressure is in the loop). Numbers: `console.txt`, `results.json`.

## Result (kbit/s end-to-end)
| 64-QAM 5/6 | doc table | measured, table convention | delta | as emulated | 10 % codeword PER |
|---|---|---|---|---|---|
| 256 B | 14.4 | 14.0 | -3.0 % | 18.6 | 16.1 |
| 512 B | 26.0 | 25.2 | -3.0 % | 32.6 | 27.2 |
| 1024 B | 43.4 | 42.3 | -2.6 % | 52.2 | 42.1 |
| 2048 B | 65.2 | 63.9 | -2.0 % | 74.6 | 58.6 |
| 4096 B | 87.2 | 85.9 | -1.5 % | 95.0 | 73.7 |
| 7902 B | 104.1 | 102.9 | -1.1 % | 109.5 | 86.4 |

16-QAM 3/4 (table convention): 13.0 / 22.3 / 34.7 / 48.2 / 59.7 / 67.5 against 13.4 / 22.9 / 35.5 / 49.0 / 60.4 / 68.1 (-2.8 .. -0.9 %). At design threshold + 1 dB the PER is about 0 (same as lossless); at 10 % codeword PER, 2 of 480 messages ended `failed`.
Aggregation: 109 x 256 B, 54 x 512 B or 27 x 1024 B queued at once with default flags leave in 4 bursts at 106.0 / 106.2 / 106.3 kbit/s (against 18.6 / 32.6 / 52.2 one per burst).

## Where the difference to the table comes from (no loss in the native path)
1. Pack overhead (2 B per item, 2 B per codeword): 0.1-0.4 %; the same for AX.25 frames.
2. `tnc.airtime.burst_s` is 4.1 ms per burst longer than `tnc.links.burst_airtime_s`, which the table uses: 0.7-2.6 %.
3. Residual of the native path against the emulator's own air-time model: -0.03 .. -0.17 % (the 10 ms preparation before the first exchange).

## Open for the owner
* **Exchange convention:** the emulator's exchange is burst + turn-around + ACK = burst + 53.5 ms (the 90 ms of ADR 0016 counts header + ACK + turn-around), the table of `docs/tnc-design.md` section 3 uses burst (header included) + 90 ms. "As emulated" is therefore 5-29 % above the table. Which one matches the hardware is open; nothing was changed.
* The window-7 AX.25 contrast (30.4 kbit/s, `docs/tnc-design.md` section 13) was not re-measured here.
