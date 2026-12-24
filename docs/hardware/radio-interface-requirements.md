# Radio interface requirements (from the bench run of task 0053 item 2)

Source: `bench/results/latency_summary_20261104/summary.md`, `docs/test-plan.md` ("Task 0053 item 2: bench run"), profile values in `tnc/hwprofile.py`
(`docs/tnc-design.md` section 17). Owner's reading (update 45): the USB SDRs (Lime, HackRF) are for slow tests only. Nothing in the C++ port
depends on them. The final radio hardware comes later; this page says what it must provide.

## What the modem needs from the radio interface

1. **TX bursts at a hardware time stamp.** The modem hands over a burst and the time at which it must leave the antenna. The radio starts it
   there. Measured on the Lime: 0.49 ms after the stamp, spread 4 us. The turn-around budget of the protocol is 7 ms per turn-around, so
   only this mode fits.
2. **RX samples with a time stamp and a known latency.** Every block of samples carries the time of its first sample. The delivery lag
   (end of burst on air to samples at the host) must be known and small. Lime RX: about 5 ms.
3. **No silence-filled continuous TX stream.** A stream that always runs hides the real start of a burst behind its queue. Measured on the
   Lime in this mode: 189 ms. A burst is submitted once with its stamp; between bursts the transmitter is idle.
4. **No RX blind time after a burst.** The receiver must listen again as soon as its own burst ends (the ACK comes about 7 ms later). HackRF:
   49.5 ms median, 52.3 ms maximum. If a radio cannot, the minimum ACK delay (59.5 ms for the HackRF) hides it at a cost in goodput.
5. **Fixed sample rate of at most 226.4 kS/s** in both directions (CLAUDE.md, receiver sample rate).
6. **The device rate may differ from the core rate** (update 53): the SX1255 on I2S runs RX and TX at 192 kS/s; rate adapters at the I/O boundary convert to and from the core's 226.4 kS/s (`sx1255-interface.md` section 3a). See "Rate adapter requirements" below.
7. **Channel order fixed after every start** (task 0063, 2026-11-10): I and Q must arrive in their slots after a stream start and after an xrun recovery, or the I/O layer must detect the slot phase. The H3 master loopback came up with L/R swapped on most starts (`sx1255-interface.md` section 4c); for I/Q that mirrors the spectrum.

## Values the `protocol` preset assumes (`tnc/hwprofile.py`, `PROTOCOL`)

| field | protocol value |
|---|---|
| `exchange_overhead_s` | 53.2 ms per exchange on top of the exact burst (derived: `ta_s` + `ack_s`; task 0088, it read 90 ms before, header counted twice) |
| `ta_s` | 14.2 ms for both turn-arounds of one exchange (7.1 ms each) |
| `ack_s` / `ack_margin_s` | 39.0 ms ACK slot / 5 ms margin (ACK time-out 58.25 ms) |
| `min_ack_delay_s` | 0 |
| `tx_latency_s` | 0 (command to RF) |
| `rx_latency_s` | 50 ms (end of burst to frame at the TNC, includes the decoder) |
| `blind_s` | 0 |
| `prep_s` | 10 ms (LBT sensing; the burst build is a separate model `build_s`, task 0075) |

## How far each measured radio misses them

| radio / mode | TX latency | blind time | per exchange (2 turn-arounds) | 2 kB, 64-QAM 5/6 |
|---|---|---|---|---|
| protocol (target) | 0 | 0 | 53.2 ms (TA + ACK) | 75.3 kbit/s |
| Lime, hardware time stamp (`sdr-dev-stamped`) | 0.5 ms | 0 | +1 ms | 74.9 kbit/s |
| Lime, stream started per burst (`sdr-dev-burststart`) | 10.1 ms | 0 | +20 ms | 68.9 kbit/s |
| Lime, continuous silence stream (`sdr-dev-stream`, `sdr-dev`) | 189.5 ms | 0 | +379 ms | 27.5 kbit/s |
| HackRF as sender (`hackrf`) | 194 ms (not in the preset) | 49.5 ms | +52 ms (min ACK delay 59.5 ms) | 52.5 kbit/s (preset only, TX start not included) |

Echo turn-around seen on the bench: 198 ms when the Lime answers, 247 ms when the HackRF answers, against 14 ms in the protocol. The Python
receiver is too slow for a closed loop anyway; the table is about the radio chain.

Only the time-stamped mode keeps the protocol numbers (-0.3 kbit/s). Per-burst start costs 4.7 kbit/s. The silence stream costs 38 kbit/s and
is not acceptable for a product radio. The HackRF row of the goodput column is the `hackrf` preset on the protocol overhead (the HackRF's own
TX start of 194 ms is not in that preset).

## Group delay (update 47)
The variation of the group delay inside the channel is limited: **at most +-9 us around the mean over +-17 kHz at 28.3 ksym/s (peak-to-peak 0.5 symbol
periods, about 0.2 dB for 64-QAM 5/6), goal +-3.5 us**; no fast ripple inside the band; absolute delay free (it only adds to the latency fields of the
profile). Measured with the reference receiver; reasoning, table and the consequences for narrow channel filters in [`group-delay-0057.md`](group-delay-0057.md).


## ADC headroom (update 50, from the field day 2026-11-07)
A receiver front end must not clip on a strong nearby signal of our own kind. Measured with the RTL-SDR (8-bit ADC, tuner 49.6) next to the amplifier transmitter (`analysis/results/field_20261107/item4c_overload.md`, task 0059): **QPSK and 16-QAM bursts decode with more than 20 % of the samples clipped; 64-QAM fails above about 2 % clipped samples** (2-5 %: PER 25 %; above 20 %: 100 %; 22 overloaded 64-QAM bursts at header SINR above 30 dB: PER 45 % against 1 % for clean bursts at the same SINR). Requirement for the product front end: **no more than 1 % clipped samples on a 64-QAM burst at the strongest signal the station is meant to receive** (a station near a repeater site or a mobile close to the transmitter), by analog gain control (AGC) or by ADC headroom; QPSK and 16-QAM need no extra margin. The wanted-signal peak-to-mean figures are 5.2 / 6.8 / 7.3 dB (4 / 16 / 64-QAM), so 64-QAM clips about 2 dB earlier than QPSK at equal mean power. The top rung of the ladder near the transmitter is lost without this; far from it the effect does not exist. The 1 % figure is a requirement proposal (the measured limit is about 2 %, one dongle, one day): the owner confirms it.

## Rate adapter requirements (update 53; derived in task 0063 item 3b, 2026-11-10)
Applies to the RX adapter (192 -> 226.4 kS/s) and the TX adapter (226.4 -> 192 kS/s). Each value is derived from a number of the repo; the derivations are in `analysis/results/rate_adapter_0063/report.md` (model `analysis/rate_adapter_0063.py`, the spike prototype rebuilt in Python: polyphase, Kaiser beta 9, 16 taps per phase, 4528 taps RX / 3840 taps TX at 54.336 MS/s). "Achieved" is that prototype; the C++ spike (`cpp-spike/src/tx_proxy.h`, namespaces `rs` and `ra`) is the same design (TX cut-off 56.5 kHz there, 58 kHz in the model: both pass, see the report's note).
| requirement | required | derivation | RX achieved | TX achieved |
|---|---|---|---|---|
| passband ripple over +-17 kHz | <= 0.05 dB p-p | added EVM floor >= 53 dB per adapter (SINR cap 40 dB minus 10 dB, shared by two adapters, plus margin); unequalised ripple d gives an error of about d^2/2 | 0.0006 dB | 0.0007 dB (0.0015 dB at 56.5 kHz) |
| stopband (bands m x 226.4 kHz +-17 kHz and n x 192 kHz +-17 kHz, which fold onto the channel) | RX >= 91 dB, TX >= 86 dB | RX: neighbour 60 dB above us (final-hardware target of `tx-spectrum.md`) + 64-QAM 5/6 threshold 21 dB + 10 dB; TX: neighbour-channel target S = 83 dB of `tx-spectrum.md` + 3 dB (no formal mask exists there) | 107.2 dB | 99.1 dB (102.5 dB at 56.5 kHz) |
| EVM floor per adapter, 64-QAM 5/6 burst | >= 53 dB | as for the ripple | about 110 dB (RX + TX in series 106.9 dB in +-17 kHz, noise-free, against an ideal resampler) | about 110 dB |
| effect through the v1 receiver | not measurable | payload SINR 36.11 dB reference, 36.14 (RX), 36.11 (TX), 36.14 (both), 32 of 32 bursts decoded, paired change +0.002 to +0.005 dB (s.e. 0.001-0.003) | pass | pass |
| TX added out-of-band product at +-40 / 60 / 80 kHz | <= -86 dBc | as the TX stopband | | -105.7 / -105.2 / -104.3 dBc (measurement floor) |
| group delay, constant (linear-phase FIR) | counted in `rx_latency_s` / `tx_latency_s` and in D1 | (N-1)/2 of the prototype | 41.66 us (8.0 samples at 192 kS/s) | 35.33 us (8.0 samples at 226.4 kS/s) |
| CPU cost (board, scalar) | RX in A1, TX in B (<= 10 % growth of RX, sum <= 2.0 cores) | measured, task 0063 items 1a and 3a | 35.5-41.6 ms per s of input (3.6-4.2 % of a core over three board runs; 32.6-33.6 ms with NEON) | 35.8 ms per s of output (3.6 % of a core); RX CPU next to it x1.014, TX instance 0.099 core at 100 % occupancy |
| filter length | | sweep 8 / 12 / 16 / 20 / 24 / 32 taps per phase | 8 fails (ripple 0.24-0.36 dB, chain EVM 39.6 dB); 12 is the minimum (TX ripple 0.060 dB just over); **16 passes everything with >= 13 dB margin**; more taps gain nothing | |
| time stamps | `mdm_rx_note_own_tx(t_start, t_end, tag)` and the TX burst stamps are in device samples (192 kS/s); the adapter converts to core samples (226.4 kS/s): core = device x 283/240 minus the adapter delay; the conversion is exact in whole periods (283 core samples per 240 device samples), so the adapter owns the phase counter | | | |
Where they run (task 0063 item 3c): **RX adapter in the receive core thread** (its first stage, on the receive core), not in the I/O thread: it costs 3.6-4.2 % of a core, about 25 us of work per 0.67 ms I2S period, and the I/O thread stays a copy into the ring so that its wake-up jitter alone sets D1. **TX adapter in the transmit core thread** while the burst or ACK is built (burst plus ACK 51.9 ms with the adapter against 28.9 ms without, B concurrent on the board); for the ACK it adds about 1.4 ms of CPU (7500 output samples at 186 ns) and 35 us of delay to D1. The I/O thread only moves 192 kS/s device samples and stamps them with the device sample counter; `mdm_rx_note_own_tx` takes those device stamps, and the receive core thread converts them with the RX adapter's phase counter (core index = device index x 283 / 240 + adapter delay in core samples).
Assumption: the SX1255 decimator removes everything above +-96 kHz before the I2S (its response is not documented in the repo; Semtech question open).
