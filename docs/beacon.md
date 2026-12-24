# Optional CW identification beacon (task 0058; off by default)

**Status 2026-11-07: implemented** (task 0058 item 2): `sounder/morse.py`, `sounder/tx.py` (`beacon_blocks`, options `--beacon*`), `analysis/morse_check.py`; tests `tests/test_beacon.py`. Software verification only, never on air yet. Details: the text may also contain single spaces (word gap 7 dits); lower case is converted to upper case; the decoder drops message parts of fewer than 3 elements.

Owner request 2026-11-07: an optional beacon for `sounder.tx`. At a configurable interval the data stops, the callsign is sent in Morse code at
**100 characters per minute**, then the data resumes. Off by default. The callsign stays in every data frame (ADR 0008); the beacon is an addition.

## Behaviour
* `--beacon` switches it on. Without it nothing changes (same samples, same log lines).
* **Interval:** `--beacon-interval-s` (default 600, allowed 30-3600), counted in stream time from the end of the previous beacon. When the interval
  has elapsed the current burst is finished (no burst is cut), the beacon is keyed, then the data resumes (after the usual `--gap-ms`). The burst
  counter does not advance during a beacon (no counter gap in the receiver's PER).
* **First and last:** one beacon at the start of the run (before the first burst) and one at the end (after the last burst, before the stream closes):
  `--no-beacon-start`, `--no-beacon-end` switch them off. The run's `--duration` includes the beacon time.
* **Text:** `--beacon-text` (default: the base callsign without SSID, e.g. `OE3TEC`); allowed characters A-Z, 0-9 and `/`; anything else is refused
  at the start (no silent stripping).
* **Speed:** `--beacon-cpm` (default 100, allowed 30-200). 100 characters per minute is 20 words per minute (PARIS standard, 5 characters per word):
  **dit = 6 / cpm s = 60 ms**, dah = 3 dits, gap inside a character 1 dit, between characters 3 dits, between words 7 dits. `OE3TEC` is 55 dits = 3.3 s.
  (The owner wrote "100 symbols per minute"; read as characters per minute. The speed is a parameter if it was meant differently.)
* **Waveform (A1A, keyed carrier):** an unmodulated carrier at the channel centre plus `--beacon-offset-hz` (default 0, allowed +-3000; a non-zero offset
  makes the carrier audible as a tone in an SSB / CW receiver tuned to the channel; an FM receiver hears nothing either way), raised-cosine rise and fall of 5 ms
  (no key clicks, occupied bandwidth well below 1 kHz). **The level is the mean power of the data bursts** (constant envelope, amplitude = the RMS of the burst
  samples): the operating-point table, the amplifier cap (ADR 0028) and the label `--power-dbm` stay valid, and the peak is lower than that of the bursts.
* **Log (`logs/onair.jsonl`):** events `beacon_start` (UTC, stream time, text, cpm, offset, duration, power target) and `beacon_end`; the heartbeat gets
  `beacon_next_in_s`; the run record gets the beacon parameters and the number of beacons.
* **Safety:** the sample count of a beacon is computed from the text and the speed before anything is sent (at most 30 s); a beacon never leaves the carrier
  on at the end of a run: the stream ends with zeros as before; the mute and the Lime handling are unchanged (`--path amplifier` included).
* Applies to the on-air modes of `sounder.tx` (ladder, packets, sounder); not to `--mode cw`. Allowed with `--conducted` (bench check at the FSU).

## Receiver side
* `analysis/morse_check.py` decodes a keyed carrier from a recording (complex samples, carrier near the channel centre plus the offset, adaptive dit) and
  prints the text with the times; `python3 -m analysis.morse_check RECORDING --offset-hz 0 ...`. Tested with synthetic keyed carriers in noise and at
  100 and other speeds.
* `field_check`, `power_trace` and the burst search must treat a beacon as what it is: no false bursts, no crash, no PER from the missing bursts
  (tested with a synthetic recording that contains a beacon). In a power trace the beacon is a plateau of 3-4 s at the data's mean power.

## Not in scope
The product TNC will need an identification timer of its own (a scheduler item next to the radio ACK, hardware profile `id_interval_s`): later, listed in ROADMAP.
