# 0012 Bench RF switch matrix with relay-board control
Status: accepted, 2026-10-14

## Context
One Lime, one analyzer and wired loopback need different connections. Re-cabling by hand is slow and error-prone. The owner built an SP4T absorptive switch (Mini-Circuits ZSWA4-63DR+) controlled through three relays of a USB-RLY08B; wiring and truth table in `docs/hardware/bench-switch-setup.md`.

## Decision
- Measurement paths are selected by software through the switch: RF1 loopback (30 dB attenuator to Lime RX), RF2 analyzer. RF3 and RF4 are terminated with 50 ohm; RF4 is the default and safe state (all relays off).
- All tools use one module for switching (task 0006): TX muted before a change, one atomic write of the relay state, settling delay, verification by reading the relay state back, and a return to the safe state on exit or error.
- Results measured through the switch are corrected for its insertion loss (to be measured at 144.9 and 434.8 MHz).

## Consequences
Loopback recording and analyzer measurement cannot run at the same time. A coupler/splitter would be needed for that. The same arrangement is the model for TX gating in the final modem (there with a fast semiconductor switch and a GPIO instead of relays).
