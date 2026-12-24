# Frame v1 (task 0010 part 2, task 0012; ADR 0014, ADR 0015, ADR 0018, ADR 0019)

Coded mixed-rate burst: a header that every station can decode at the base rate (7.075 ksym/s, ADR 0019), then a payload in any mode of the ladder at its own symbol
rate. Generator `sounder/frame_v1.py`, transmit `sounder.tx --frame v1`, loopback `sounder.loopback --frame v1`, receiver
`python3 -m analysis.rx_v1`, simulation `python3 -m analysis.v1_sweep_sim`, tests `tests/test_frame_v1.py`. Frame v0 is unchanged and stays
the default. Coding library: `modem/fec.py`.

## Burst layout

```
| preamble 64 | header block 196 (182 coded + 14 pilots) | training 36 | payload block (coded symbols + pilots) |
|<---------- base rate 7.075 ksym/s, 32 samples/symbol ---------->|<-- payload rate 28.3 / 14.15 / 7.075, 8 / 16 / 32 sps -->|
```

- Device rate 226.4 kS/s (8 x 28.3 k) in every mode. Symbol rates 28 300 / 14 150 / 7 075 sym/s; the last one is labelled 7.08 k everywhere
  (226.4 k / 32 = 7 075 exactly; `--payload-rate 7080` selects it). RRC alpha 0.2, span 16 symbols, unit energy, at each rate.
  **Base rate = 7.075 ksym/s (32 samples/symbol)** for preamble, header block, header-only ACK and the base mode (QPSK 1/2 payload at 7.075 k); the
  preamble and header are about 8.5 kHz wide. The three payload rates stay in the ladder.
- Preamble: Frank 8x8 (64 symbols, as v0), aperiodic sidelobes -27.8 dB.
- Header block: header v1 (22 bytes, 176 bits) coded with `modem.fec` QPSK 1/2 = 182 symbols (6 tail bits, K = 176), BPSK pilots at
  data-block positions 0, 16, 32, ... and one closing pilot (13 + 1 = 14 pilots, 196 symbols). Pilots at the QPSK corner amplitude, sign from PRBS-9 as v0.
- Training (only when the header announces a payload): Frank 6x6, 36 symbols, constant amplitude, aperiodic autocorrelation sidelobes
  -25.1 dB (Zadoff-Chu 37 / 41 reach only -22.0 / -22.4 dB for u = 1 and about -10 .. -16 dB for the other roots tried). Requirement: >= 32 symbols, <= -15 dB.
- Payload block: coded codeword symbols concatenated, pilots as in the header block (BPSK on the diagonal at the corner amplitude of the payload constellation).
- Symbol timing: every segment is shaped with its own RRC (full convolution, tails added). The first training symbol peaks one base symbol
  period (32 samples = 141 us) after the last header symbol; training and payload follow at the payload symbol period without a gap. First preamble peak at
  sample 256, header at 256 + 64 x 32, training at 256 + 260 x 32 (`build_burst` returns all of them in `info`). Check of this rule at the new base rate: the
  header's RRC tail (8 base symbols = 1.13 ms = 32 symbols of a 28.3 k payload) now covers the whole 36-symbol training of a 28.3 k payload, and the header has 6 dB
  more Es than that payload. Measured effect (noiseless, 64-QAM 5/6 at 28.3 k): SINR on the payload 37.9 dB against 39.5 dB with the 14.15 k base rate, and a payload
  SINR 0.2-0.3 dB below the old one at 30 dB Es/N0; far below what the ladder needs (at most 21 dB), so the rule stays; the leakage is deterministic and can be cancelled
  later in a real-time receiver, since the header is decoded first.
- Power: every segment has the same mean sample power (segment amplitude sqrt(sps / 16), the natural scale of the payloads is unchanged): payload 0.707 (28.3 k), 1 (14.15 k),
  1.414 (7.08 k), and preamble and header 1.414 (sps 32). So Es of the header is 3 dB above the payload's at 14.15 k, 6 dB above at 28.3 k and equal at 7.08 k: the
  header is never the weakest link (ADR 0019); `build_burst(rms_dbfs=...)` scales a whole burst to a given RMS.
- Burst ends: raised-cosine ramp over the outer 4 symbols of the filter tail at the first segment's rate (start: 4 x 32 samples = 0.57 ms) and at the last segment's rate (end:
  0.57 ms for ACK and base mode, 0.14 ms for a 28.3 k payload). The ramps lie inside the filter tails (8 symbols), as before.
- ACK: header-only burst (preamble + header block), type 1, mode nibble 15, length 0; sequence field = sequence number of the acknowledged data burst, see below.

## Header v1 (22 bytes, big endian, never scrambled)

| Byte | Field | Content |
|---|---|---|
| 0 | type / version | high nibble type (0 data, 1 ACK), low nibble version = 1 |
| 1-8 | source | **base** callsign of the sending local call, ASCII upper case, space padded, clear (ADR 0008; the SSID is not part of the identification); its SSID is byte 19 |
| 9-10 | destination | CRC-16/CCITT-FALSE of the upper-case **canonical full callsign** of the destination without padding (base, plus `-SSID` when the SSID is not 0, `-0` = no SSID; `frame_v1.address_hash`, `tnc.callsign.address`; task 0093); 0xFFFF broadcast (a hash of 0xFFFF is mapped to 0xFFFE) |
| 11-12 | sequence | uint16 |
| 13 | payload mode id | bits 0-3 ladder index 0..10 (`modem.fec.MODES`), 15 = no payload; bits 4-5 symbol-rate index 0 / 1 / 2 = 28.3 / 14.15 / 7.08 k |
| 14-15 | payload length | bytes on the air including the CRC-32 of every codeword (0 without payload; at most 8000, 16 codewords) |
| 16-17 | acknowledged | ACK frame: bitmap of the correctly received codewords, bit 0 (LSB of byte 17) = codeword 0, unused bits 0. Data frame: 0 |
| 18 | SINR report | round((SINR dB + 10) x 4), clipped to 0 .. 254 (-10 .. +53.5 dB in 0.25 dB steps, rounded half up); 255 = no report |
| 19 | src_ssid | the sender's SSID code (task 0093; until then "flags", reserved 0): bits 0-5 = code 0 none, 1-15 numeric `-1` .. `-15`, 16-41 = letter `-A` .. `-Z` (`tnc/callsign.py`); bits 6-7 = 0. A code above 41 is an invalid header for the receiver (see below) |
| 20-21 | CRC-16/CCITT-FALSE over bytes 0-19 | |

Field semantics (freeze checklist items 2 and 3, accepted by the owner 2026-10-17):

- **ACK frame** (type 1, header only): the sequence field (bytes 11-12) is the sequence number of the acknowledged data burst (not the ACK's own counter); bytes 16-17 are the
  bitmap of the codewords of that burst whose CRC-32 was correct (bit i = codeword i, bit 0 = codeword 0 = first codeword of the payload; bits of codewords that do not exist
  are 0); the destination is the hash of the data burst's sender's **full** call (source field + byte 19, task 0093); the ACK's source field and byte 19 are the
  base and SSID of the **local call that was addressed** by the data burst (not necessarily the receiver's primary call). A bitmap of 0 means that nothing was received correctly (or that the burst had no payload).
  The SINR report refers to the acknowledged burst: payload SINR, header SINR if it had no payload. Helpers: `frame_v1.ack_for`, `ack_bitmap`, `bitmap_flags`, `Header.acked(n)`,
  `rx_v1.ack_for_burst(record)`.
- **Data frame** (type 0): bytes 16-17 = 0 (reserved; piggy-backed acknowledgements are a v2 topic); `build_burst` refuses a non-zero value. The SINR byte of a data
  frame may carry a report about the last received burst (byte 255 = none).
- SINR byte = floor((SINR dB + 10) x 4 + 0.5) clipped to 0 .. 254, decoded as code / 4 - 10 dB; 255 = no report (`sinr_code`, `sinr_from_code`).

### The address with the SSID (task 0093, owner 2026-12-15; supersedes the base-call rule of task 0051 item 1)
Each SSID is an individual station on the air: a user with one callsign runs several modems (OE3TEC-1, -2, -3), and one callsign is registered at
several locations. The **destination hash is the CRC-16 of the canonical full callsign** (base, plus `-SSID` when the SSID is not 0), the sender's SSID
code travels in **byte 19** (`src_ssid`), the source field keeps the base callsign in clear (ADR 0008 note of 2026-12-15: the SSID is not part of the
identification). A station without an SSID sends exactly the bytes of before (byte 19 = 0, the hash of the base call): the version nibble stays 1
(no deployed receiver exists). A receiver holds every local call as the hash of its full call; a burst is ours when its destination hash equals one of
them (or 0xFFFF). **Invalid header:** a received `src_ssid` above 41 (bits 6-7 included) makes the header invalid for the link layer: the burst is not
delivered, it is counted (`rx_invalid_ssid`), and it is never acknowledged (`rx_v1.ack_for_burst` returns None; C++ `header_ssid_status` gives
`OUT_OF_RANGE`, a status: air data reaches it). The demodulator itself decodes any byte (the CRC covers it). A sender never packs a code above 41
(`Header.pack` raises, C++ `header_pack` returns `FIELD_TOO_WIDE`). The kind-3 item prefix of task 0051 (two SSID bytes per native message) is removed;
item kind 3 stays reserved and is never reused.

**Redundancy check** (`docs/protocol-change-checklist.md`, task 0093): (1) one source per quantity: the SSID of a call lives only in the full callsign,
i.e. the source field + byte 19 for the sender and the destination hash for the destination; the kind-3 prefix that repeated it is removed (the session
item CONNECT_REQ carried `src_ssid` / `dst_ssid` as a repeat of byte 19 and of the hash; closed by task 0094: removed, the item is `type`, `sid`,
-2 bytes per connect request, 0 kbit/s on every data row); (2) derivable: the destination SSID is not sent (it is in the hash), `RX_MESSAGE.dest` is derived (the local call whose
hash matched); (3) no sentinel default: code 0 is "no SSID", the natural value; (4) width: 6 bits used of byte 19, bits 6-7 zero, listed in
`docs/protocol-inventory.json` (`frame_v1:Header.src_ssid_bits_6_7`); (5) no echo; (6) no reserved byte added: byte 19 was the reserved flags byte the
owner kept for the frame v2 negotiation (checklist question 6, 2026-11-17); it is now used, the frame v2 negotiation has no reserved byte any more;
(7) **cost on the air: 0 bytes in the header and in the ACK** (byte 19 was sent anyway); the kind-3 prefix of 2 bytes per message with SSIDs is
saved (the 0051 estimate: 0.8 % of the item at 256 B, 0.05-0.18 % of the goodput per message at 256 B / 2 kB, 2.4 % for aggregated 64 B messages);
**aggregation across the SSIDs of one station is lost** (one burst has one source call and one destination call: messages of OE3TEC-1 and OE3TEC-2,
or to OE3BBB-1 and OE3BBB-2, need separate bursts, each with its own preamble, header and ACK); **the first-contact probe is repeated once per SSID**
(the rate book is per full call). **On the published loop rows (stations without an SSID) all three are 0 kbit/s**: their bursts are byte-identical
(hash proof in task 0093's report); (8) removal first: kind 3, `encode_item` / `decode_item`, `rx_ssid_mismatch` / `rx_ssid_invalid` go in the same change.

## Payload

**Frame-v1 definition change (task 0012, for the owner):** the CRC-32 is now computed per codeword, not once over the whole payload, because the ACK bitmap needs a
per-codeword result (ADR 0016, selective ARQ). Before this change a failed CRC could not say which codeword was wrong.

User bytes are split into codewords; every codeword = its share of the user bytes + CRC-32 (zlib / IEEE, big endian, over that share). Layout: the header length field L
counts the bytes on the air; the number of codewords is n = ceil(L / 500) (at most 16, so L <= 8000 and at most 7936 user bytes) and L is split equally into n codewords (the first ones
one byte longer, none above 500 bytes); a transmitter with U user bytes uses n = ceil(U / 496) and L = U + 4 n (this is consistent: ceil(L / 500) = n). The concatenation of all
codewords (with their CRCs) -> scrambler (XOR with PRBS-15 x^15 + x^14 + 1, seed all ones, read from bit offset (4099 x seq + 1) mod 32767 over the whole concatenation; public,
repeats after 4 kB) -> `modem.fec.encode_block` per codeword (K = 8 x bytes, tail, puncture, interleave, Gray) -> concatenation -> pilots. A frame of up to 496 user
bytes (one codeword) is bit-identical to the earlier frame v1 with one CRC-32 (250 user bytes: L = 254, K = 2032 as before); only bursts with two or more codewords change
(L = U + 4 n instead of U + 4). The interleaver is the xorshift32 Fisher-Yates permutation of ADR 0018 (`modem.fec.interleaver`, vectors in `sim/interleaver_vectors.json`).
Test content for sweeps: `test_payload(seq, n)` = SHAKE-128("modem-v1-test" + seq)[:n] (not PRBS-15, so that the scrambler can never cancel it).

## Timing (simulation, `analysis/results/v1_sim_7k/timing.csv`, all modes: 250-byte payload)

Symbol time in ms; "burst" includes the filter tails (2 x 8 symbols of the segment's rate) and is the length of the sample array.

| Burst | preamble | header | training | payload | symbol time | burst |
|---|---|---|---|---|---|---|
| ACK (header only) | 9.05 | 27.70 | - | - | 36.75 | 39.01 |
| 20 bytes QPSK 1/2 at 7.08 k (base mode) | 9.05 | 27.70 | 5.09 | 30.11 | 71.94 | 74.20 |
| 250 bytes QPSK 1/2 at 28.3 k | 9.05 | 27.70 | 1.27 | 76.86 | 114.88 | 116.29 |
| 250 bytes QPSK 1/2 at 14.15 k | 9.05 | 27.70 | 2.54 | 153.71 | 193.00 | 194.70 |
| 250 bytes QPSK 1/2 at 7.08 k | 9.05 | 27.70 | 5.09 | 307.42 | 349.26 | 351.52 |
| 250 bytes 16-QAM 3/4 at 28.3 k | 9.05 | 27.70 | 1.27 | 25.69 | 63.71 | 65.12 |
| 250 bytes 64-QAM 5/6 at 28.3 k | 9.05 | 27.70 | 1.27 | 15.44 | 53.46 | 54.88 |
| 250 bytes 64-QAM 5/6 at 7.08 k | 9.05 | 27.70 | 5.09 | 61.77 | 103.60 | 105.87 |

Against ADR 0019: preamble 9.0 ms, header block 27.7 ms, ACK 36.7 ms (36.75 here), 20-byte base frame about 72 ms (71.9): all as stated. The fixed cost of a data burst
(preamble + header + training) is 38.0 / 39.3 / 41.8 ms at 28.3 / 14.15 / 7.08 k (ADR 0019: about 38-42 ms). An exchange (data burst preamble + header + training + ACK, without
payload and turnarounds) costs 38.0 + 36.75 = 74.8 ms at 28.3 k, so with the turnarounds of about 10 ms about 85 ms as in ADR 0019. The payload column includes the pilots (1 symbol in 16, +6.7 %).
The ACK burst is 2.3 ms longer than its symbol time because of the filter tails (8 symbols of 141 us at each end).

Timing rules checked at the new base rate:
- One base symbol period (141 us) between the last header symbol and the first training symbol: kept; its effect is the header tail leakage discussed under Burst layout (negligible).
- Ramps: 4 symbols (0.57 ms) at the base rate inside the 8-symbol (1.13 ms) filter tail, twice as long in time as before, so the burst edges splatter less.
- Filter spans: RRC span 16 symbols = 512 samples at 32 samples/symbol (2.26 ms); receiver margins (`PAD` 700 samples around a segment, matched-filter margin of 8 symbols) cover it.
- Quiet gap before a burst: the power-edge windows are unchanged in time (8 ms); measured with synthetic bursts (2 kHz CFO): at 12 dB Es/N0 gaps of 1 ms and more find all 20 bursts of each kind (ACK,
  base mode, 28.3 k payload); at 5 dB Es/N0 gaps of 3 ms and more find all 40, 1 ms loses 3 of 40 ACK bursts. A first run with a +-30 symbol search window around the
  power edge (half the time of the old +-60 symbols at 14.15 k, but the edge of a narrow burst is located worse at a few dB Es/N0) lost 10 % of the ACK headers at 2 dB and also
  made gaps below 4 ms unreliable, so the window is +-60 symbols = +-8.5 ms.

## Receiver (`analysis/rx_v1*.py`)

Input: recording (cf32 + sigmf-meta, any sample rate, nominal offset) -> `sync.to_baseband` to 226.4 kS/s. One burst is processed in four steps.

1. Sync (`rx_v1_sync.py`): power edges (8 ms windows, ratio 1.15, band +-28 kHz) mark candidates; the coherent search over the 64 preamble
   symbols (timing +-60 symbols = +-8.5 ms around the power edge, in quarter-symbol steps, 1024 fine frequency bins, 6.9 Hz) runs for CFO hypotheses 0, +-3, +-6, +-9, +-12 kHz in this order
   (3 kHz grid, because the preamble is only 8.5 kHz wide: at most 1.5 kHz of residual offset, which costs about 0.6 dB of coherent energy; matched filter after derotation) and stops at rho >= 0.85
   (rho = coherent energy fraction, about 1/64 for noise, threshold 0.3); the three strongest cells are kept because the Frank code is ambiguous along a ridge
   (+-1 symbol, +-110 Hz give almost the same rho) and noise can pick a neighbour of the true cell; they are tried in turn when the header CRC fails. Refinement: coherent timing with parabolic interpolation and CFO from the preamble halves and the header pilots.
   CFO range at least +-12 kHz (tested at +-5, +-10, +-11.5 kHz and at the worst-case offsets half way between two hypotheses, 1.5 / 4.5 / -7.5 kHz, with 50 ppm sample-clock
   offset; header-only bursts at 5 dB Es/N0 are found up to +-13.5 kHz).
2. Header: matched filter at 32 sps (base rate); T/2-spaced ridge LS equalizer with 1, 3, 5 or 9 taps (leave-one-out error picks the length), trained on the
   preamble, then retrained on preamble + pilots; gain = constant times phase ramp (maximum likelihood ramp from the pilots, anchored at the
   preamble), unless the pilots show a time-varying gain (Doppler): then a local regression over +-2 pilots (+-4.5 ms), chosen when its pilot residual is below 0.8 times that of
   the static model (`rx_v1.header_gain`; 8-9 % header loss at fd 13.4 Hz became 1.5-2.8 %, static results unchanged); soft demapping, `decode_blocks` in one batch for all headers, CRC-16.
3. Payload (header CRC ok): matched filter at the payload rate, boundary from the header-defined position; bursts with at least 30 pilots get a
   sample-clock estimate (grid +-90 ppm, 15 ppm steps, parabolic: the offset for which one equalizer fits training and pilots best); equalizer (same selection) trained on the
   training sequence, then on training + all pilots; pilot gain tracking (local linear regression of the complex pilot gains, phase ramp removed
   with a maximum likelihood estimate; the smoothed phase is UNWRAPPED before the linear interpolation between pilots (`rx_v1_eq._expand`, task 0013: without it the gain between two pilots whose phase straddles +-pi was interpolated through 0, i.e. 15 symbols with the wrong sign; 14 % codeword PER of 2 kB bursts at fd 13.4 Hz instead of 0.7 %); Doppler adaptive: half window 1, 2, 3, 5, 8 or 12 pilots (at most 10 ms; 12 pilots = 6.8 ms at 28.3 k) chosen per burst by the leave-one-out error
   of the regression, mean |e/(1-H_ii)|^2, the longest window within 10 % of the smallest error wins, so static and slow channels keep the longest window: `rx_v1.pay_track`, `ADAPT_*` flags);
   noise variance per symbol = one value per burst (residual power of the local fit at the pilots divided by the mean of 1 - H_ii, in equalizer-output units) divided by the squared tracked gain
   of each symbol (the max-log decoder is blind to the common scale; the pilot SINR report is the mean gain power over that variance); fractional sampling by 4-point Lagrange interpolation.
4. Decode: all codewords of all bursts of one (mode, K) in one `decode_blocks` call, descrambler, CRC-32 per codeword (`cw_ok`, `cw_bitmap`; `ack_for_burst` turns the record into the ACK header). A candidate inside an accepted burst is dropped (the end
   of a burst follows from its header).
Constant offset (task 0019, `rx_v1.OFFSET_LS` / `OFFSET_POST`; **optional, off by default, ADR 0021**; not part of the C++ port scope unless a foreign uncalibrated transmitter is heard on the air): a TX LO line at the signal centre is a constant complex offset in the symbol domain after equalisation and gain division; the equalizer training (header and payload, and the sample-clock search) offers a constant regressor (pilot rows divided by the tracked gain, so its column is 1) that the leave-one-out error accepts only when it pays (10 % margin: a clean channel keeps the offset at 0), and the payload offset is refined from the pilots with the gain re-tracked on the corrected symbols (fixed window).
Study hooks (task 0013, off by default): `rx_v1.ORACLE` (callable giving the true channel gain at sample positions; the receiver then uses it times one fitted constant and phase ramp), `rx_v1.SFO_HALF` (tracker half window inside the sample-clock search; None = as the payload tracker; 3-5 pilots halve the clock estimate error under fast fading, 12.4 -> 4.9 ppm at fd 13.4 Hz, without change in static AWGN, not adopted), `EQ.PHASE_UNWRAP`. Tool: `analysis/long_burst_study.py`, results `analysis/results/long_burst_0013/`.
Output per burst (bursts.csv): time, CFO, rho, header CRC and fields, SINR from the training residual (`sinr_*_train_db`), SINR on known symbols
(`sinr_hdr_db`: re-encoded header, `sinr_pay_db`: re-encoded payload after a CRC pass, `sinr_pay_pilot_db`: pilots), payload CRC, bit errors against
`test_payload(seq)`; summary.json with bursts found, header decode rate, PER, median SINR.
Limits: a burst needs a quiet gap of about 3 ms or more before it (8 ms windows; 1 ms loses some bursts, see Timing) and the first burst of a file needs a lead-in.

## Simulation results (AWGN, full receiver, 500 bursts per point, `python3 -m analysis.v1_sweep_sim --frames 500`, about 40 min on 4 cores)

Base rate 7.075 ksym/s (ADR 0019). Es/N0 of the payload data symbols (header-only bursts: of the header; the header of a 28.3 k burst has 6 dB more Es/N0). PER counts missed bursts as lost; "given header" is
payload CRC failures among decoded headers. Reference: ideal-receiver thresholds of `sim/fec_K160_thresholds.json` / `sim/fec_K2000_thresholds.json` (K = 160 / 2000 bits;
here K = 176 header, 192 for 20 bytes + CRC-32, 2032 for 250 bytes + CRC-32). Statistical error at 500 frames: about 0.05 dB at 10 %, 0.2 dB at 1 %.

| Burst | Es/N0 for 10 % ideal | receiver | loss | Es/N0 for 1 % ideal | receiver | loss | loss at 14.15 k base (earlier run) |
|---|---|---|---|---|---|---|---|
| header only (ACK), header decode failure | 1.98 | 2.69 | 0.71 | 3.03 | 3.83 | 0.80 | 0.54 / about 1.0 |
| 20 bytes QPSK 1/2 at 7.08 k (base mode), payload given header | 1.98 | 2.92 | 0.94 | 3.03 | 3.77 | 0.74 | 0.79 / 0.63 |
| 20 bytes QPSK 1/2 at 7.08 k, burst (header and payload) | 1.98 | 3.15 | 1.17 | 3.03 | 4.22 | 1.19 | 1.00 / 0.88 |
| 250 bytes QPSK 1/2 at 28.3 k | 3.04 | 3.35 | 0.31 | 4.02 | 4.09 | 0.06 | 0.46 / 0.15 |
| 250 bytes 16-QAM 3/4 at 28.3 k | 11.90 | 12.19 | 0.29 | 12.94 | 13.22 | 0.28 | 0.44 / 0.26 |
| 250 bytes 64-QAM 5/6 at 28.3 k | 18.75 | 19.02 | 0.26 | 19.52 | 19.92 | 0.40 | 0.27 / 0.61 |

Header decode rate of the ACK: 5 % (0 dB), 16 % (0.5 dB), 35 % (1 dB), 74 % (2 dB), 94 % (3 dB), 99.4 % (4 dB), 99.8 % (5 dB); 4.5 dB (design threshold of the base mode) gives 99.8 %.
At the design threshold of the base mode (Es/N0 4.6 dB) the ACK header is lost in about 0.2 % of the bursts and the 20-byte base-mode burst in about 0.8 % in simulation. The implementation loss at the PER 10 % point is 0.3 dB
for the 250-byte frames (the 28.3 k payloads: unchanged receiver, the header now has 6 dB more Es: no more header losses in the sweep, all 500 headers decoded at every point), inside the
equalizer allowance of ADR 0014 (0.6 / 0.75 / 1.05 dB); at the base mode, with the short training, 0.9-1.2 dB, about 0.15-0.2 dB more than the 14.15 k base rate had (the narrow preamble
is located less well by the power-edge detector: a +-60 symbol search window around the edge is needed). The header (K = 176) needs 0.5-1 dB more than the 20-byte table. Seen as SNR in the 34 kHz reference
bandwidth the base mode works down to 3.15 dB Es/N0 for PER 10 %, i.e. about -3.7 dB SNR in 34 kHz (3.15 - 10 log(34 / 7.075) = 3.15 - 6.8 dB); the 14.15 k base needed 2.98 dB, i.e. -0.8 dB. Files: `analysis/results/v1_sim_7k/`
(points.csv, summary.json, per_v1.png, timing.csv); the 14.15 k base rate results stay in `analysis/results/v1_sim/` as history (they do not decode with the new frame definition).

Unit tests (`tests/test_frame_v1.py`, all synthetic): all 11 modes at all three payload rates noiseless; header fields; SINR byte round trip (negative values, 255, clipping); ACK bitmap,
per-codeword CRC and ACK round trip (receiver record -> ACK header -> burst -> decoded with bitmap and SINR report); data frame ack = 0; CFO +-5 / +-10 / +-11.5 kHz and half-way offsets (1.5 / 4.5 / -7.5 kHz)
with 50 ppm; base mode and ACK at 6 dB with CFO and -50 ppm; 250 kS/s recording at +50 kHz;
475 ms bursts with +-50 ppm (estimated sample clock within 12 ppm); two-path channel; noise only gives no burst; PER 0 of 40 frames at design threshold + 3 dB
(QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6, 100-byte payload, 1 kHz CFO, 20 ppm); `tx --frame v1` dry run and `rx_v1` command line. `tests/test_fec.py`: interleaver vectors of ADR 0018, bit-exact
with `sim/fec_bcc.py` (default permutation xorshift), slow AWGN PER tests.

## Decisions taken here (ADRs left room)

1. Header v1 byte layout as in the table; destination hash = CRC-16 of the callsign (0xFFFF broadcast; **of the canonical full callsign since task 0093**); acknowledged field = codeword bitmap in ACK frames and 0 in data frames, SINR byte offset -10 dB (accepted by the owner, checklist items 2 and 3); ~~flags reserved (0)~~ **byte 19 = `src_ssid` since task 0093 (owner 2026-12-15)**.
2. Header block with pilots (196 symbols) instead of the bare 182 symbols of ADR 0015: the receiver needs the pilots for the phase ramp and the noise estimate; cost 1.0 ms.
3. Training sequence Frank 6x6, boundary rule "one base period after the last header symbol", equal-power segments (amplitude sqrt(sps / 16)).
4. Payload length counts the bytes on the air including a CRC-32 per codeword (new in task 0012: the ACK bitmap needs a per-codeword result); scrambler PRBS-15 with per-sequence offset over the concatenation, equal codeword split, at most 500 bytes and 16 codewords per burst.
8. Base rate 7.075 ksym/s for preamble, header, ACK and base mode (ADR 0019); CFO hypothesis grid 3 kHz, preamble search window +-60 symbols around the power edge.
5. Test payload from SHAKE-128, not PRBS-15 (see above).
6. Receiver: no differential preamble detector (its noise floor is too high at a few dB Es/N0, ADR 0014 thresholds); power edge plus coherent search instead.
   Noise variance from tracked pilot errors rather than the training residual (the training residual of 36 symbols with a multi-tap equalizer is optimistic by about 1 dB;
   it is still reported as `sinr_*_train_db`). Equalizer retrained on training + pilots (with the 36 training symbols alone a 7-tap equalizer lost about 0.5 dB of SINR and gave occasional bad frames). Sample-clock estimation for bursts
   with at least 30 pilots (without it a 475 ms burst loses 2 dB at 50 ppm).
7. The sweep compares with the ideal-receiver tables as they are (K = 160 / 2000); the CRC-32 makes the blocks 32 bits longer, worth about 0.1 dB.

## Open issues

- Decided here, owner to confirm: CRC-32 per codeword and the 16-codeword / 8000-byte limit of one burst (see Payload). Bursts above 7936 user bytes need several bursts.
- ADR 0015 quotes 17.4 ms for the ACK and 26 ms for a 20-byte base frame; with the base rate of ADR 0019, header pilots and training the figures are 36.75 / 71.9 ms (ADR 0019 quotes 36.7 / about 72 ms).
- ADR 0014 says "header: the 17-byte header of frame v0 ... coded QPSK 1/2 at the symbol rate of its burst", ADR 0015 22 bytes at the base rate: v1 follows ADR 0015 (always the base rate, now 7.075 ksym/s).
- Closed: the header of a 7.08 k burst used to have 3 dB less Es than its payload; at the new base rate it has equal Es (14.15 k payload: 3 dB more, 28.3 k: 6 dB more), the header is never the weakest link.
- Closed: SINR report range (now -10 .. +53.5 dB) and the meaning of the acknowledged field and the SINR report (see Header v1). ~~The flags byte stays reserved.~~ (Superseded by task 0093: byte 19 is `src_ssid`.)
- Header tail leakage into the training sequence (the header's RRC tail covers the 36 training symbols of a 28.3 k payload) costs nothing measurable up to 38 dB SINR; a known-header cancellation is possible later.
- The tx / loopback `--payload-rate` default is still 14150, and 7075 is passed as 7080 on the command line; the base mode needs `--payload-rate 7080` explicitly.
- Real recordings: not yet run on hardware with the 7.075 k base rate (the loopback sweeps for ACK, base mode and the three 250-byte modes of task 0012 acceptance are still to be run by the owner). Unknowns: RTL-SDR AGC and DC spike, receiver noise colouring, Lime TX spurs; the power-edge detector assumes a stationary noise floor.
- Burst start in a recording without a lead-in and gaps below 2-3 ms are not detected reliably.
- Pilot tracking window (+-10 ms) trades against fast fading: untested on ALPINE / STRESS with Doppler; it costs about 0.3 dB in static channels.
- First-run speed: about 0.1 s per 250-byte burst (receive, one core); the header Viterbi and `decode_blocks` are batched. The preamble search tries up to 9 CFO hypotheses per power edge (about 2x more work than before on noise-only candidates).
