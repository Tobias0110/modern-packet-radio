<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
<!-- Copyright (C) 2026 Tobias Ecker and Matthias Preymann -->
# Signal paths of the modem: encode (TX) and decode (RX) block diagrams (planning update 64, owner request 2026-11-21)
Existing: `docs/cpp-port/module-interface.md` (stage table), `docs/cpp-port/review-package-0075.md` section 3 (the stage numbers 13-21 below), `docs/frame-v1.md`, `docs/cpp-port/threading-model.md`, `docs/cpp-port/performance-budget.md`. New: this page (diagrams only; the numbers are copied from the reports named under each diagram). Boxes shaded blue run per burst; the decode diagram marks the two stages that carry most of the board time (orange). Mermaid source: render with `mmdc -i file.mmd` or any Mermaid viewer. **Keep the diagrams current when a stage is added, removed or moved** (the owner uses them in discussions).

## Encode: user data to antenna port
```mermaid
flowchart LR
  A["User bytes<br/>1 to 7936 B"] --> B["Frame v1 header<br/>callsign, length, mode<br/>CRC-16"]
  A --> C["Payload<br/>CRC-32 per codeword<br/>scrambler"]
  C --> D["Convolutional code<br/>K=7, rate 1/2<br/>puncture to mode rate"]
  D --> E["Interleaver"]
  B --> F["Header block<br/>QPSK 1/2, base rate"]
  E --> G["QAM mapper<br/>4 / 16 / 64, Gray"]
  F --> H["Burst assembly<br/>preamble, header,<br/>payload + pilots<br/>every 8..72 symbols"]
  G --> H
  H --> I["RRC shaping<br/>alpha 0.2<br/>ramp up / down"]
  I --> J["TX rate adapter<br/>226.4 to 192 kS/s"]
  J --> K["I2S to SX1255<br/>to antenna port"]
  classDef burst fill:#0b6e8a22,stroke:#0b6e8a
  class B,C,D,E,F,G,H,I burst
```
Build time on the board (TX build model, task 0075 item 1): `1.52 ms + 84.6 ns per information bit + 1.79 / 3.41 / 6.66 us per symbol` at 28.3 / 14.15 / 7.08 ksym/s (`analysis/results/tx_build_model_0075/report.md`). The whole chain from "User bytes" to "RRC shaping" is built in batch form before the first sample leaves; the burst builder can render block by block (`start_burst` + `render_block`) for the later streaming TX.

## Decode: antenna port to user data
```mermaid
flowchart TB
  subgraph STREAM["Continuous, on the sample stream (idle chain, about 0.25 core)"]
    direction LR
    S0["SX1255 I2S<br/>192 kS/s"] --> S1["RX rate adapter<br/>to 226.4 kS/s<br/>0.021 core"]
    S1 --> S2["Fused 125-tap<br/>decimating filter"]
    S2 --> S3["Gate B / D<br/>power edges"]
    S3 --> S4["Impulse blanker<br/>0.083 core"]
    S4 --> S5["Burst search v2<br/>candidates"]
  end
  S5 --> R1["Refine start,<br/>CFO estimate<br/>(1.2 ms per candidate)"]
  subgraph BURST["Per candidate, after the burst end (batch decode)"]
    direction TB
    H1["13 Header front<br/>derotate, matched filter<br/>(FFT overlap-save),<br/>T/2 Lagrange regressors"]
    H2["14 Equaliser<br/>ridge LS, PRESS tap choice"]
    H3["15 Header gain / noise<br/>tracking"]
    H4["16 Header decode<br/>demap, Viterbi, CRC-16<br/>3 ambiguity rounds"]
    C1["17 Clock grid<br/>13 points, +-90 ppm<br/>each point: equaliser<br/>training + tracking pass"]
    P1["18 Payload stage<br/>matched filter, equaliser,<br/>adaptive tracking"]
    P2["19 Payload decode per codeword<br/>soft demap, deinterleave,<br/>quantise, depuncture,<br/>Viterbi, CRC-32, descramble"]
    H1 --> H2 --> H3 --> H4 --> C1 --> P1 --> P2
  end
  R1 --> H1
  P2 --> OUT["User bytes + SINR"]
  classDef slow fill:#b4531a33,stroke:#b4531a
  class C1,P1 slow
```
Idle chain numbers: `analysis/results/idle_board_0075/report.md` (0.195 / 0.254 / 0.274 / 0.251 core with the adapter at 12 / 27 / 31 edges/s and recorded noise, against the criterion 0.25). Per-candidate stages run after the burst end in batch form (`h3_batch_*` profiles); the streaming profile would run stages 17-19 during the burst (`docs/cpp-port/streaming-rx-0054.md`).
**Board decode time against the decode model** (`analysis/results/demod_board_0075/report.md`, pass 1, 1296 MHz; **not pinned to a core: ran on the shared cores 0-1 with `isolcpus=2-3`**, rerun pinned in task 0076): 7936 B at 28.3 ksym/s: 1818 ms (mode 0) to 315 ms (mode 10), model 324 to 89 ms; 2048 B: 411 to 91 ms; 512 B: 104 to 40 ms; header only 19 ms. Cost follows the number of symbols (22-29 us per symbol), not the bits.
**Where the time goes, PC instruction profile** (callgrind, one call, 7936 B QPSK 1/2; shares of `Demodulator::demodulate`): clock grid 50 %, rest of the payload stage 41 % (equaliser rows with per-sample Lagrange interpolation 18 %, equaliser training 10 %, tracking 9 %), header and the rest 9 %. Inside the clock grid, the pilot-ramp search runs a 65 536-point **scalar** FFT once per grid point (about 19 % of the call) because the project FFT wrapper stops at 4096 points. **Board split (task 0076, pinned core 3, `analysis/results/demod_stages_0076/report.md`):** before item 2 the clock grid was 57.5 % of a 7936 B QPSK 1/2 call and the ramp FFT + magnitude 40.2 % (the scalar 65 536-point FFT); since item 2 the ramp search runs on PFFFT (`FftBank`, 8192..131072): call 1905 -> 1625 ms, ramp 26.8 %, clock grid 52.8 %, payload equaliser rows about 20 %.

## Thread placement on the four cores (planned, owner 2026-11-21; task 0077 measures it)
```mermaid
flowchart LR
  subgraph C3["Core 3 (real-time, isolated): RX thread, FIFO 70"]
    direction TB
    R1["RX ring"] --> R2["Rate adapter, blanker,<br/>filter, edges, search,<br/>header probe"]
    R2 --> R3["Copy burst samples<br/>into burst buffer"]
  end
  subgraph C2["Core 2 (real-time, isolated)"]
    direction TB
    D1["Decode worker<br/>(normal priority proposed)<br/>Demodulator::demodulate"]
    D2["TX build, FIFO 70<br/>burst builder, ACK"]
    D3["I/O thread, FIFO 80<br/>I2S in and out"]
  end
  subgraph C01["Cores 0 and 1 (bookkeeping, DMA interrupts)"]
    direction TB
    L1["Link layer, ACK timer, LBT"]
    L2["Host interfaces (KISS, ARDOP)"]
    L3["Service, logging, SPI control"]
  end
  R3 -->|"decode queue<br/>depth 2 (proposal)"| D1
  D1 -->|"events"| L1
  L1 -->|"build requests"| D2
  D3 --- R1
  D2 --- D3
```
**Measured (task 0077, `analysis/results/a1_worker_0077/report.md`, pinned, product configuration, batch decode = test configuration):** the decode worker on core 2 as drawn (variant A, SCHED_OTHER nice 0): core 3 0.21-0.73, except the 1-byte cases (10:1:0 **0.93**, above the hard limit 0.90; RT second 0.95-1.00), whose header-only payload is decoded on core 3 by the probe; core 2 up to 0.68 (RT second <= 0.40, I/O lateness <= 0.15 ms); ring backlog <= 0.10 s (10:1:0 0.51-0.53 s) against 1.61 s with the decode on core 3. The queue depth is one waiting burst plus the one in decode (0 drops). Variant C (worker FIFO 60) drives core 2 to an RT second of 1.00 and 49 ms of I/O lateness for 7936 B QPSK 1/2; variant B (nice -10) waits for the owner's limit. The owner chooses the worker's class.
