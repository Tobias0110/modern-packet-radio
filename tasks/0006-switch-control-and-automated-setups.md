# Task 0006 Control of the bench RF switch and automated measurement setups

Read `docs/hardware/bench-switch-setup.md` and ADR 0012 first. The owner has wired the setup; vendor manuals are in `docs/manuals/` (not committed), a relay-board example is in a reference script (not published).

## Part 1: switch module (`bench/switch.py`)
- Driver for the USB-RLY08B on `/dev/serial/by-id/usb-Devantech_Ltd._USB-RLY08._1002053-if00` (pyserial; baud rate is irrelevant): commands 0x5A (version), 0x5B (read states), 0x5C + byte (set all relays at once).
- API: `select("loopback" | "fsu" | "term")` with the mapping loopback = RF1 = byte 0x01, fsu = RF2 = byte 0x02, term = RF4 = byte 0x00 (state 1). Never use bytes 0x03 (RF3, open), 0x05, 0x06 (all off, COM open) or 0x07 (unsupported). Verify bit order (relay 1 = bit 0) by reading the states back and checking the LEDs together with the owner at the first run.
- Safe switching sequence: the caller must have the TX muted (provide a hook that sets lowest gain / stops the TX stream); single atomic write; wait at least 20 ms; read back and verify; raise on mismatch.
- Always return to `term` on exit, on exceptions and on KeyboardInterrupt (context manager plus `atexit`). A `--state` CLI prints the current state and port.
- Tests with a fake serial port (state byte logic, forbidden states refused, verification failure).

## Part 2: integrate into the tools
- `bench.rs_measure`: switch to `fsu` before measuring, back to `term` afterwards; correct power readings for the switch insertion loss (parameter, measured below).
- `sounder.loopback`: switch to `loopback`; keep TX muted while switching; record the 30 dB attenuator and the switch loss in the metadata.
- Add the path (`fsu` / `loopback` / `term`) to every run's metadata.

## Part 3: measurements (ask before any cabling change)
1. Fixed facts, do not ask again: RF3 and RF4 are terminated with 50 ohm, switch Vdd is 3.2 V, relay commons are on the same supply (owner measured, 2026-10-14). Cabling is otherwise changed only by the owner.
2. Switch insertion loss COM to RF2 at 144.925 MHz and at 434.8 MHz: Lime CW through the switch to the FSU compared with the earlier direct connection (one reconnection by the owner), or a comparison with the datasheet value of about 1 dB.
3. Isolation check at 144.925 MHz: with `loopback` selected, how much of the TX CW reaches the FSU; with `fsu` selected, how much reaches the Lime RX (RX level in dBFS).
4. Loopback level budget: RX peak level (dBFS) versus TX gain and RX gain through the 30 dB attenuator. Start at TX gain 0 and low RX gain, raise TX gain in small steps, stop at a peak of -6 dBFS. Check the Mini's maximum RX input rating in its data sheet first.
5. With the cabled loopback: repeat the task 0004 decode runs (QPSK, 16-QAM, 64-QAM) and report the SNR (the on-board coupling gave 19.6-23 dB).
6. Re-run the key task 0003 numbers through the switch (output power versus gain at 145 MHz, LO leakage, image) and confirm they agree with the direct-connection results within the switch loss.

## Rules
Conducted only. TX muted before every switching action. Never leave the switch in a state that connects the Lime TX to an open port. Do not connect any PA.

## Acceptance
`python3 -m bench.switch --state` and `select()` work on the real board; tests pass; sections 2-6 results in `docs/test-plan.md`; ROADMAP updated.
