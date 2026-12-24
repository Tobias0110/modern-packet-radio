# Rate adapters for 144 / 192 / 250 kS/s against the core rate 226.4 kS/s (task 0067 item 2)
Code: `analysis/rate_adapter_0063.py` generalised (`--io-rate`, `--fc-hz`, `--taps`; class `Rates`; the 192 kS/s defaults reproduce `analysis/results/rate_adapter_0063/results.json` exactly, test `tests/test_rate_adapter_0067.py`), `analysis/rate_adapter_0067.py` (grid, minimum designs, scaled cost, `summary.json`). Full runs: `io144/`, `io250/` (chosen designs), `io144_fcrule/`, `io250_fcrule/` (cut-off by the 0063 rule), 192 k in `../rate_adapter_0063/`.
**Reused:** the model, requirements and receiver checks of task 0063 item 3b (`report.md` there, `radio-interface-requirements.md`), `sounder/frame_v1.py`, `analysis/synth_v1.py`, the v1 receiver `analysis/rx_v1.py`, `modem/parallel.py`; board cost from task 0061 / 0063 (`board-spike-20261108.md` line 166 and C5). **No board run** (task 0067): the H3 cost is scaled, not measured.

## Ratios and where images land
| I/O rate | RX L/M | TX L/M | up rate | the TX channel image lands at | what the RX adapter must reject |
|---|---|---|---|---|---|
| 144 kS/s (36.864 MHz, R = 256) | 283/180 | 180/283 | 40.752 MS/s | +-61.6 kHz (226.4 - 144 = 82.4, folded at 72): on the 60 kHz neighbour | neighbours at 44.6 ... 72 kHz fold into the channel (images at 2 x 144 - 226.4 = 61.6 kHz) |
| 192 kS/s (36.864 MHz, R = 192) | 283/240 | 240/283 | 54.336 MS/s | +-34.4 kHz +-17: on the 40 kHz neighbour | neighbours at 17.4 ... 51.4 kHz |
| 250 kS/s (32 MHz, R = 128) | 566/625 | 625/566 | 141.5 MS/s | +-23.6 kHz +-17: half in the channel, half on the 40 kHz neighbour | content at 6.6 ... 40.6 kHz (image of 250 - f on 226.4) |
In every case the filter must be down at m x 226.4 kHz +- 17 kHz (RX, and the TX channel image) and n x fs_io +- 17 kHz (TX); the requirement values of task 0063 apply unchanged (ripple <= 0.05 dB p-p, stopband RX >= 91 dB, TX >= 86 dB, EVM floor >= 53 dB per adapter, added TX product <= -86 dBc), here **with >= 10 dB margin** (ripple <= 0.0158 dB p-p, stopband >= 101 / 96 dB, EVM >= 63 dB).

## Redesign
The 0063 cut-off rule (middle of 20 kHz ... min(io, core)/2) gives 46 kHz at 144 k and 66.6 kHz at 250 k. With 16 taps per phase it **fails at 144 kS/s TX** (ripple 0.096 dB p-p, EVM 60 dB; paired SINR change -0.11 dB, `io144_fcrule/`): the TX filter runs at the core's 226.4 kS/s input, so its transition is as wide as at 192 k, and a 46 kHz cut-off puts the passband edge inside the channel. The core TX stream holds only our own waveform, so the TX transition can extend beyond 72 kHz; 52 kHz passes. Grid taps 12 / 16 / 20 x cut-off 46 / 52 / 58 / 66.6 kHz, beta 9 (`summary.json` "grid"):
| I/O rate | minimum RX (>= 10 dB margin) | minimum TX | one design for both directions |
|---|---|---|---|
| 144 kS/s | 12 taps, 58 kHz | 16 taps, 52 kHz (ripple 0.0150 vs 0.0158: tight) | **16 taps, 52 kHz** (20 taps, 52 kHz for a wide margin) |
| 192 kS/s | 16 taps, 58 kHz (12: stopband 98.9 dB) | 16 taps, 52-66.6 kHz | **16 taps, 58 kHz** (task 0063; the spike's TX uses 56.5 kHz, also passes) |
| 250 kS/s | 16 taps, 58 kHz (stopband 101.05 dB: tight) | 12 taps, 66.6 kHz | **16 taps, 58 kHz** (20 taps, 52 kHz for a wide margin) |
**`tx_proxy.h` (`rs` / `ra`) would need:** the ratio as a parameter (L, M), the cut-off as a parameter (52 kHz at 144 k; 58 / 56.5 kHz otherwise), the up rate fs_io x L_rx, and nothing else; 16 taps per phase and beta 9 stay. The coefficient table grows with L: 18 / 15 kB (192 k RX / TX), 18 / 11 kB (144 k), **35 / 39 kB (250 k: above the 32 kB L1 data cache of the A7; the per-output cost is the same, cache misses not modelled)**.

## Chosen designs: achieved
| | 144 kS/s (16, 52 kHz) | 192 kS/s (16, 58 kHz) | 250 kS/s (16, 58 kHz) |
|---|---|---|---|
| ripple RX / TX (dB p-p) | 0.0006 / 0.0150 | 0.0006 / 0.0007 | 0.0059 / 0.0007 |
| stopband worst RX / TX (dB) | 106.7 / 99.1 | 107.2 / 99.1 | 101.1 / 103.8 |
| TX channel-image band (m x 226.4 k +- 17 k) | 100.5 | 102.4 | 102.4 |
| EVM floor RX / TX / chain (dB, in +-17 kHz) | 94.9 / 80.8 / 81.2 | 93.6 / 92.0 / 106.9 | 89.7 / 92.0 / 90.6 |
| added TX product at +-40 / 60 / 80 kHz (worst, dBc) | -101.2 | -104.3 | -104.5 |
| v1 receiver, noise-free, 2 x 250 B 64-QAM 5/6 | all decode, 36.11-36.13 dB | same | all decode, 36.10-36.11 dB |
| paired SINR change at Es/N0 38 dB, both adapters (dB +- s.e.) | -0.007 +- 0.004 | +0.005 +- 0.002 | -0.009 +- 0.001 |
| group delay RX / TX | 55.5 / 35.3 us | 41.7 / 35.3 us | 32.0 / 35.3 us |
All pass every requirement with >= 10 dB margin. The changes in payload SINR are below 0.02 dB at 34 dB: invisible at any decision threshold.

## Cost on the H3 (scaled from the board, not measured) and the criteria
Polyphase cost = taps per phase multiply-adds per output sample. RX output is always 226.4 kS/s; TX output is the I/O rate. Scaled from the measured 39.4 ms (scalar) / 32.6 ms (NEON) per s for RX at 16 taps and 35.8 ms per s for TX at 16 taps and 192 kS/s output.
| | 144 kS/s | 192 kS/s (measured) | 250 kS/s |
|---|---|---|---|
| RX adapter, ms per s scalar / NEON (% of a core) | 39.4 / 32.6 (3.3-3.9 %) | 39.4 / 32.6 (3.3-3.9 %) | 39.4 / 32.6 (3.3-3.9 %; L1 misses not modelled) |
| TX adapter, ms per s of output, scalar | 26.9 (2.7 %) | 35.8 (3.6 %) | 46.6 (4.7 %) |
| A1 (contains the RX adapter at 0.033) | 0.426 | 0.426 | 0.426 |
| B: TX instance (0.099 core at 100 % occupancy with the 192 k adapter) | about 0.090 | 0.099 | about 0.110 |
| D1 at the 99.99 %: TX adapter on the ACK + group delays | 1.05 + 0.09 ms: **6.9 ms**, 7.1 ms left | 1.40 + 0.08 ms: **7.3 ms**, 6.7 ms left | 1.82 + 0.07 ms: **7.7 ms**, 6.3 ms left |
The differences are small against every limit (A1 0.70 / 0.90, B 2.0, D1 14 ms). Only the TX side and D1 move, by -0.4 / +0.4 ms.

## What the chip's decimator must deliver
The adapters assume that the SX1255 has removed everything outside +-fs_io/2. A neighbour at offset f folds to fs_io - f; it lands in the channel if f is within fs_io +- 17 kHz. So the chip's decimation filter must reject **127 ... 161 kHz at 144 kS/s, 175 ... 209 kHz at 192 kS/s, 233 ... 267 kHz at 250 kS/s** by >= 91 dB (same derivation as the RX stopband: neighbour 60 dB + threshold 21 dB + 10 dB) for the final-hardware tolerance, or 62 dB for today's neighbours. Its passband droop at +-17 kHz must stay within the ripple budget or be equalised (the 15-tap equaliser takes a smooth droop). The lower the rate, the closer the alias band sits to the channel relative to the chip's own filter, so 144 kS/s asks most of the chip's filter. **The response is not in the datasheet: it is the first bench measurement** (a tone sweep through the chip, `docs/hardware/sx1255-first-bench-plan.md`), together with the group delay that D1 needs.

## Recommendation (not a decision; the bench decides the rate)
Keep **192 kS/s** as the first try (option A, measured adapters). If 24-bit slots fail on the bench, **144 kS/s with 32-bit slots** is the fallback: the adapters work there with 16 taps per phase and a 52 kHz cut-off, cost the same on RX and 0.9 % of a core less on TX, and gain 0.4 ms in D1; it has sxxcvr's register values but asks more of the chip's decimator (alias band at 127 kHz). 250 kS/s works as well (16 taps, 58 kHz) but needs XTAL 32 MHz, a 16 MHz BCLK in slave mode and the dummy rate above the driver's 192 kHz, and its coefficient tables leave the L1 cache: third choice. **No goodput change** at any of the three rates.

## Addendum task 0068 item 2: the HAT's rates 150 and 200 kS/s
150 kS/s = 38.4 MHz TCXO of the HAT, R = 256, clk_div 4, 32-bit slots (first tests, owner 2026-11-15); 200 kS/s = 38.4 MHz, R = 192, 24-bit slots (si5351 later / 24-bit variant). Runs `io150/`, `io200/`, grid in `summary.json` (the 144 / 192 / 250 entries are unchanged, checked byte for byte).
| | 150 kS/s (16 taps, 52 kHz) | 200 kS/s (16 taps, 52 kHz) |
|---|---|---|
| RX / TX L/M, up rate | 566/375 / 375/566, 84.9 MS/s | 283/250 / 250/283, 56.6 MS/s |
| minimum with >= 10 dB margin, RX / TX | 12 taps 52 kHz / 16 taps 52 or 66.6 kHz | 12 taps 66.6 kHz / 16 taps 52-66.6 kHz |
| ripple RX / TX (dB p-p) | 0.0004 / 0.0149 | 0.0013 / 0.0150 |
| stopband worst RX / TX; TX channel-image band (dB) | 101.6 / 99.1; 100.4 | 102.2 / 99.7; 100.4 |
| EVM floor RX / TX / chain (dB) | 98.0 / 80.8 / 81.0 | 91.9 / 80.8 / 80.8 |
| added TX product, worst (dBc) | -100.8 | -102.9 |
| v1 receiver: all bursts decode; paired SINR change, both adapters | yes; -0.013 +- 0.003 dB | yes; -0.011 +- 0.002 dB |
| group delay RX / TX | 53.3 / 35.3 us | 40.0 / 35.3 us |
| scaled H3 cost RX / TX | 3.3-3.9 % / 2.8 % | 3.3-3.9 % / 3.7 % |
| D1 at the 99.99 % (chip filters not included) | 7.0 ms (7.0 left) | 7.3 ms (6.7 left) |
| coefficient tables RX / TX | 35 / 23 kB (RX above the 32 kB L1) | 18 / 16 kB |
| **chip decimator must reject** (fs_io +- 17 kHz, >= 91 dB final / 62 dB today) | **133 ... 167 kHz** | **183 ... 217 kHz** |
Both rates pass every requirement with >= 10 dB margin (the TX ripple at 52 kHz is the tight one, 0.0149-0.0150 against 0.0158; 20 taps give a wide margin). A1 is unchanged (RX output always 226.4 kS/s); B and D1 move by less than 0.1 core / 0.3 ms. The 150 kS/s RX table (L = 566) leaves the L1 cache as at 250 kS/s: the per-output cost is the same, cache misses are not modelled.
