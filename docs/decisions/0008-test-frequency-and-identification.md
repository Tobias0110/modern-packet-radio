# 0008 Test frequency 144.925 MHz and callsign in every frame
Status: accepted, 2026-10-12

## Context
The 2 m band plan (Austria) has a data segment 144.491-144.975 MHz. The project owner (callsign OE3TEC) recommends 144.925 MHz.
Identification rule as stated by the project owner: the callsign must be contained, unencrypted, in the transmitted data.

## Decision
- Test centre frequency: 144.925 MHz (occupied 34 kHz fits the 40 kHz allowance and the data segment). Listen before transmitting.
- Every transmitted frame (sounder frames, announce, data and ACK bursts, base-mode frames) carries the source callsign as plain ASCII in a field that is not encrypted.
  A public, documented scrambler for spectral whitening is allowed, but the callsign field is sent in clear. AX.25 frames already contain source and destination callsigns in the address field.
- No periodic ID schedule is needed beyond this. Conducted bench tests (cable and attenuator into the analyzer, no radiation) need no on-air identification.

**Note (owner, 2026-12-15, task 0093):** the SSID is not part of the identification. Frame v1 carries the base callsign in clear in its source field; the sender's SSID code travels in header byte 19 and the destination's SSID inside the destination hash (both part of the address, not of the identification).

## Consequences
Sounder frame definition (task 0001) includes a callsign field in each frame. The protocol design (ADR 0003) keeps source callsigns in every announce and ACK.
