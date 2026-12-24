# Tests to do later (task 0056 item 5)

Written 2026-11-05. Items that are not done now and have no task yet. Each has a one-line "when". Nothing here may transmit without the owner's go-ahead for that run (ADR 0013).

Existing: `docs/hackrf-recording-gaps-0054.md` (why the HackRF recordings of 2026-10-24 are invalid), `docs/field-day-plan.md` (commands for the field and closed-loop days), `docs/priorities.md` (parked list). New: this list only; no test is added by it.

## 1. HackRF field A/B repeat (raised 2026-11-06, owner decision, task 0057 item 6)
**When:** **before any on-air test that relies on the HackRF receiving** (the HackRF is planned as the second station that both receives and transmits, not only a bench tool); at the next field day on which the owner takes the HackRF to a site (field-day plan item (d) gives the same HackRF recording for `sfo_ppm`); before any statement about HackRF reception at a site. With a blind time of 49.5 ms and a TX start of 194 ms it is a slow-test station (hardware profile `hackrf` in `tnc/hwprofile.py`).

What was compared originally (2026-10-24, `docs/test-plan.md` "A/B of the receivers", now marked invalid): RTL-SDR (tuner 49.6, ppm 30) against HackRF (AMP 14, LNA 40, VGA 20) on the same antenna at the 30 m site of D1, Lime transmitting the ladder at -25 dBm (gain 38). Runs: RTL-SDR 20:09, HackRF 20:12 and 20:18 UTC, 120 s each, `analysis.field_check` / `--noise-only`. Quantities: burst power, noise power in 34 kHz, SNR, header CRC rate, payload decode, best sustainable mode, sample-clock offset. Outcome then: RTL-SDR 9.0 dB SNR, 100 % headers; HackRF -0.5 / -1.7 dB, 1.9 % / 54 % headers, no payload. The decode figures are invalid (replayed driver buffers, about 22 % of blocks); only the power-based SNR and noise figures stand (site noise -90 dBm dominates both receivers).

How to repeat (fixed recorder):
* Record at the device rate (about 2.0376 MS/s) without decimation in the read loop, decimate afterwards (as `bench.latency_ladder` does); no filter work in the loop.
* No second radio process on the same PC while recording (no Lime transmitting from the recording PC; use the Lime on the other PC or the field transmitter), HackRF alone on its USB port if possible.
* Run the replay test on every file before drawing a conclusion: `python3 -m analysis.recording_gaps_0054 replay FILE.cf32` (stale blocks must be 0 / 400).
* Same weak signal (SNR near 10 dB, see runbook "A/B of the receivers") for RTL-SDR, HackRF, RTL-SDR; compare header and payload rates per mode, SNR, and `sfo_ppm` of the HackRF.

## 2. Carried clock offset: remaining checks
**When:** before the streaming receiver is fixed for the C++ port.

Done in task 0056 item 4 (2026-11-06, `docs/cpp-port/streaming-rx-0054.md` section 8a): the carried offset brings the two worst cells from 1.05-1.11 / 0.72 dB to -0.16..+0.23 / -0.02 dB. Done in task 0057 item 4 (2026-11-06, section 8b of that document, `analysis/results/streaming_carried_0057/`): AWGN passes, first burst of a link = grow, drift of 0.5 ppm per burst spacing costs nothing (2 ppm per spacing costs 0.4 dB at 64-QAM 7936 B). The 0.25 dB criterion is not met in fading cell Rayleigh 13.4 Hz QPSK 1/2 4096 B +50 ppm (+0.56 dB; a second cell, Rician 16-QAM 3/4 4096 B, is a threshold artifact of a flat PER curve); default stays `grow`. Still open: the owner decides whether to accept carried with that exception (or look at the Rayleigh 13 Hz cell with 400 frames), a header-derived offset for the first burst (not done, not cheap).

## 3. Parked on-air items
Parked until a real-time receiver exists and the owner agrees on a field day (`docs/priorities.md`: "Parked until a real-time receiver exists"). Commands: `docs/field-day-plan.md` section "Closed-loop day".

| Item | When |
|---|---|
| Closed on-air loop with radio ACK, rate controller and dropout rule c (ADR 0013, task 0044 item 5; `analysis/two_station_onair.py`, `analysis/two_station_loop`) | on a closed-loop field day after the RTL-SDR field tests; Lime at -10 dBm at the antenna port, LBT, callsign in every frame |
| Wall-clock exchange time (data burst start to ACK end per exchange; decides whether the conservative 90 ms or the protocol 53.25 ms column of the goodput tables is real; risk item 29) | first measurement of the closed-loop day, before the margin ceiling run |
| Margin ceiling test (`--margin-hi 4`, optionally `--margin-up`; +3 to +5 kbit/s expected on drifting links in the emulator, risk: harder step down after a real fade) | same closed-loop day, only after the two items above gave usable data; baseline and ceiling run on the same drive |
| HackRF as second station in the loop (`HackRfStation`; `min_ack_delay_s` about 45-59.5 ms because its RX is blind 49.5 ms after its burst, costs 6.0 kbit/s at 7936 B, 8.3 kbit/s at 2048 B) | same closed-loop day; HackRF recordings of it must pass the replay test of item 1 |

## 4. CW beacon: characterization with the FSU (raised 2026-11-08, owner)
**When:** only if the beacon is shipped in the final modem (product TNC identification timer, `docs/beacon.md` "Not in scope"). Not now.
State: the beacon of task 0058 was decoded by the owner on an OpenWebRX receiver on the first amplifier day (2026-11-07): level acceptable, decoding successful. What is still open: `--conducted --beacon` into the FSU (plateau at the burst mean power, edge shape, keying side bands against the spectral mask, carrier offset), and a check of the Morse timing on the real hardware chain. `analysis/morse_check.py` and `tests/test_beacon.py` exist.
