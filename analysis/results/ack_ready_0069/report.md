Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# ACK as soon as the decode is ready: policies and their cost (task 0069)
Script `analysis/ack_ready_sim_0069.py`, numbers `results.json`, test `tests/test_ack_ready_sim_0069.py` (policies S and F reproduce `tnc.radio_ack.run_exchange` exactly over five loss scripts x three delays; the conservative column equals `HwProfile.goodput_kbps`). Decode model `analysis/decode_model_0069.py` (`analysis/results/decode_model_0069/`). **Reused:** `tnc.radio_ack.run_exchange` (exchange logic copied, not changed), `tnc.hwprofile.PROTOCOL`, `tnc.airtime`, the OLLA / ChannelEnv / Emulator chain of the 0047-0054 goodput studies, `modem/parallel.py`, the board-spike A3 / C1 numbers. **No change of `tnc/`, receiver, modem or waveform.**

## 1. Model
* The receiver starts its ACK at a = max(TA/2, floor, r), r = decode ready + 4.04 ms (rest of the D1 chain: ACK build, TX adapter, I2S) + chip delay (0-7 ms). r is spread: lognormal factor with spread s (0.10 expected for a batch decode on an idle core, 0.25 and 0.50 as stress), plus rare scheduler tail events (+5 ms at 4 / 5.4 M, +20 ms at 1 / 5.4 M per wake-up).
* The sender waits T = TA + ACK + m + max(0, g - TA/2) after the end of its burst, g = its expectation of the receiver's ready time. An ACK that starts after T - ACK is lost for the sender (spurious time-out): it retransmits and the receiver sees a duplicate.
* Policies: **S** streaming (decode finishes with the burst; the reference), **F** fixed `min_ack_delay_s` (22 / 45 / 90 ms), **H** the receiver holds to the fitted f(burst) and the sender expects f, **A** ASAP: receiver answers at r, sender expects g = f x (1 + k) plus m, **L** learned: g = max of the last 8 observed r / f ratios x (1 + k), default x 2, reset to the default after a spurious time-out.
* Goodput in kbit/s, user bits over the exchange time; "protocol" column = exchange overhead TA + ACK, "conservative" = 90 ms (the 0047 convention). Numbers below are conservative unless marked. Streaming here is 103.31 kbit/s at 64-QAM 5/6 7936 B, not the 103.40 of the 0047 formula (answers page section 4): the tail codeword and the ACK chain end 0.5 ms after TA/2, which the formula assumes to be free.

## 2. Results (clean channel, PER 0, NEON, s = 0.10)
Main table: A and L with k 0.25, m 5 ms, chip delay 0 (`clean`); last column the recommended setting with the 7 ms chip delay included (`k_sweep`; the 0.9 kbit/s difference at 7936 B is the chip delay and m, not k).
| case | S (streaming) | F 90 ms | H | A k 0.25 | L | **A k 1.0, m 10 ms, chip 7 ms** |
|---|---|---|---|---|---|---|
| 64-QAM 5/6, 7936 B | 103.31 | 85.14 (spurious 0.07 / exchange) | 83.54 (0.09) | 91.26 | 91.26 | **90.36** (spurious 0) |
| 64-QAM 5/6, 2048 B | 64.09 | 48.43 | 59.25 | 59.45 | 59.45 | **57.98** |
| 64-QAM 5/6, 250 B | 13.72 | 8.75 | 13.57 | 13.58 | 13.58 | |
| traffic mix (60 % 250 B, 25 % 2048, 15 % 7936) | 59.80 | 44.41 | 54.31 | 55.73 | | |
| 16-QAM 3/4, 7936 B | 67.77 | 15.78 (late) | 50.20 | 60.03 | 60.07 | |
| QPSK 1/2, 7936 B | 24.92 | 6.03 (every ACK late, 4 rounds) | 14.80 | 22.10 | 22.17 | **22.12** |
| scalar decode, 64-QAM 5/6, 7936 B | 102.56 | 23.86 (late) | 68.88 | 83.07 | 83.19 | **82.43** |
With fading (OLLA, 7936 B cap, 3 s, 4 seeds, NEON): ALPINE 18 dB S 57.31 / A k 0.25 51.31 / L 51.44 / H 39.43 (A k 1.0 with chip delay: **51.52**); ALPINE 26 dB S 98.18 / A 86.81; STRESS 18 dB S 62.45 / A 55.92; STRESS 26 dB S 100.94 / A 89.31. **F 90 ms deadlocks at 1.53 kbit/s** under OLLA: the link starts at QPSK 1/2 7.08 ksym/s, the 3 s burst (2426 B) needs 275 ms of decode, every ACK is late, and the link never leaves the base mode.

**Cost of batch decode with policy A** against streaming: -12.9 kbit/s at the best point (64-QAM 5/6, 7936 B: 103.31 -> 90.36, of which 0.9 is the assumed chip delay), -5.8 kbit/s in ALPINE 18 dB, -2.8 kbit/s at QPSK 1/2 7936 B. Against the old fixed 90 ms delay A is **+5.2 kbit/s** at the best point and works on the whole ladder (F 90 fails at every 7936 B burst below 64-QAM 3/4). This cost belongs to the batch decision (task 0068 answers page section 4), not to the ACK policy: A recovers everything a perfect hold could, plus the spread margin.

## 3. Choice of k and m (`k_sweep` in `results.json`; m 10 ms, chip delay 7 ms)
Spurious time-outs per exchange / goodput, 64-QAM 5/6 7936 B, NEON:
| spread s | k 0.25 | k 0.5 | **k 1.0** | k 2.0 | L |
|---|---|---|---|---|---|
| 0.10 | 5e-4 / 90.31 | 0 / 90.36 | **0 / 90.36** | 0 / 90.36 | 0 / 90.36 |
| 0.25 | 0.082 / 83.69 | 0.017 / 88.88 | **8e-4 / 90.30** | 0 / 90.37 | 0.007 / 89.78 |
| 0.50 | 0.22 / 75.09 | 0.12 / 81.50 | **0.037 / 87.44** | 0.004 / 90.05 | 0.034 / 87.66 |
QPSK 1/2 and the scalar decode give the same picture (`results.json`). **A large k costs almost nothing**: the receiver answers as soon as it is ready whatever k is; k only lengthens the sender's wait when an ACK is really lost (ALPINE 18 dB, s 0.25: k 1.0 51.45, k 2.0 51.24 kbit/s, -0.2). A small k costs a lot as soon as the spread is larger than expected (k 0.25 at s 0.25: -6.7 kbit/s). A fixed margin m cannot carry a relative spread (P < 1e-3 at k 0 needs m 107 ms at s 0.10, 345 ms at s 0.25); m only covers the absolute parts (chip delay 0-7 ms, the +5 ms tail): 10 ms. One spurious time-out costs d + T (686 ms at 64-QAM 7936 B); 1e-3 per exchange costs 0.1 kbit/s. Best burst size (7936 B) and the OLLA mode choice do not change (only at 16 dB: 64-QAM 3/4 -> 2/3).

## 4. Recommendation (owner's decision)
**Policy A, k = 1.0, m = 10 ms, floor TA/2 = 7.1 ms.** 90.36 kbit/s at the best point (streaming 103.31, old fixed 90 ms 85.14 and failing below 64-QAM 3/4), 51.5 kbit/s ALPINE 18 dB; safe up to a spread of 0.25 (spurious < 1e-3). k goes down to 0.5 once the first C++ modules have measured s <= 0.1 (no goodput change: 90.36 either way). L gives the same goodput at s 0.10 without any configuration but is worse than A k 1.0 at larger spread (it learns from 8 samples and resets after a spurious time-out); keep L as the open option for peers whose profile is unknown (section 7).

## 5. Profile fields and where they enter
New fields of `tnc.hwprofile.HwProfile` (follow-up task; nothing changed now): `decode_c0_s`, `decode_c1_s_per_bit`, `decode_c2_s_per_symbol` (per symbol rate), `ack_ready_k` (1.0), `ack_ready_margin_s` (0.010), `ack_floor_s` (TA/2). Fitted values (batch, NEON; c0 includes the 4.04 ms chain part; residual of the fit <= 0.41 ms):
| | c0 | c1 per info bit | c2 per symbol 28.3 / 14.15 / 7.08 ksym/s |
|---|---|---|---|
| NEON | 5.76 ms | 0.374 us | 4.30 / 7.10 / 12.69 us |
| scalar (spike's figure) | 6.03 ms | 1.426 us | 4.30 / 7.10 / 12.69 us |
f(burst) = c0 + c1 x info bits + c2 x symbols. Entry points:
* `HwProfile.ack_timeout_s` becomes a function of the burst: TA + ACK + m + max(0, f x (1 + k) - TA/2) (today a constant plus `ack_delay_extra_s(min_ack_delay_s)`).
* `tnc.radio_ack.run_exchange`: the time-out line (`t += hw.ack_timeout_s + extra + slack`) takes the per-burst value; the ACK slot moves to r instead of max(TA/2, `min_ack_delay_s`). `min_ack_delay_s` stays as an additional floor (the HackRF preset 59.5 ms).
* Native protocol: the sender must know the peer's coefficients. `K_HW_PROFILE` (preset names) gains presets with the coefficients; for explicit values new keys `K_DECODE_MODEL` (c0, c1, c2 x 3, k, m, floor; limits in `tnc.limits`: c0 0-50 ms, c1 0-10 us, c2 0-100 us, k 0-4, m 0-50 ms) and `native_wire.VERSION` 1 -> 2 (version-1 clients keep `min_ack_delay_s`). Tests: round trip and range of the new keys (as `test_sethardware_min_ack_delay_round_trip_and_range`), `run_exchange` with policy A reproduces this script's numbers, version-1 client against a version-2 server.

## 6. C++: "decode ready" event
The receive module emits an event **decode_ready(burst_id, t_device)** with the device timestamp (sample counter of the I2S stream) when the last codeword is decided and the ACK content is known. The link layer sends the ACK when the event arrives, **not before the floor** (TA/2 after the end of the received burst, and `min_ack_delay_s` if set). The sender's time-out uses the profile formula above. The event's timestamp lets both sides log r - end of burst for every exchange: that is the measurement of s.

## 7. Open point: two stations with different hardware
The sender computes T from the **receiver's** f. With different hardware (NEON board against a PC, or a scalar build) the sender needs the peer's coefficients: (a) static configuration per peer (profile preset or `K_DECODE_MODEL` set by the user application per callsign), or (b) policy L on the sender, which needs no knowledge of the peer and costs nothing at s 0.10, at the price of the first exchanges (default x 2) and a reset after each spurious time-out. A third option, the receiver announcing its coefficients in the link set-up, is a protocol change for later. Owner's choice; the simulation favours (a) with (b) as fallback for unknown peers.

## 8. What the first C++ modules must measure
* r - end of burst per burst on the board (batch decode, every mode and rate, sizes 250 / 2048 / 7936 B): gives c0, c1, c2 and the spread s (the model assumes 0.10 and is safe to 0.25).
* The tail: 99.9 / 99.99 % of r against the median, idle board and with the user application loaded.
* The chip delay (I2S in -> SX1255 -> antenna and back; the 0-7 ms assumption) and the TX adapter's part of D1.
* The scheduler tail events (+5 / +20 ms per wake-up rates of the board spike) under the final thread layout.
