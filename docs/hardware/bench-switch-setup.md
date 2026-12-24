# Bench RF switch setup (as built by the project owner 2026-10-14, re-cabled 2026-10-21 and 2026-10-30)

Manuals (kept locally, not committed): `docs/manuals/ZSWA4-63DR_.pdf` (Mini-Circuits ZSWA4-63DR+, SP4T absorptive RF switch, 1-6000 MHz),
`docs/manuals/USB_RLY08B.pdf` (Devantech/Robot Electronics USB-RLY08B, 8 relays). Example program for the relay board: a reference script (not published).

## Wiring (since 2026-10-21, new bench PC)
- LimeSDR TX -> switch RF COM.
- Switch RF1 -> **new cable** -> R&S FSU26 RF input (path `fsu`). Lime connector to FSU reading: 0.6-1.3 dB, mean 0.94 dB at 144.925 MHz
  (switch RF1 + new cable, from the operating-point table; `bench/results/fsu_path_rf1_20261021T194934Z`). Not measured at 435/725 MHz.
- Switch RF2 -> attenuator chain of the receiver calibration of task 0016 (about 48 dB: attenuators + receiver cable; 48.5 dB was measured
  in 2026-10-18 together with Homemade1 and the old FSU cable) -> LimeSDR RX (path `loopback`). Switch RF2 alone: 1.32 dB at 145 MHz.
- Switch RF3 -> Homemade1 -> antenna cable -> 2 m antenna (path `antenna`, ADR 0013; `rf3_antenna_path_confirmed` is set by the owner).
- Switch RF4: terminated with 50 ohm (safe default; confirmed by the owner 2026-10-14).
- The RTL-SDR has its own antenna (not on the switch).
- **2026-10-24 (task 0020), temporary:** the end of the RF2 chain goes to the HackRF RF input instead of the Lime RX, and the HackRF is
  connected to the bench PC. While this is wired the Lime RX has no signal: no loopback runs with the Lime RX until the owner moves the
  cable back and confirms it.

Until 2026-10-20 RF1 was the loopback (30 dB attenuator) and RF2 the FSU (old cable, Homemade1 in the FSU path for the operating-point
table). Results before 2026-10-21 name those ports. Consequences: `bench.operating_point`, `bench.spurious`, `bench.filter_sweep` and
`analysis.rx_calibration` describe the old `fsu` path with Homemade1; rerunning them now measures a path without the filter, so do not
rerun them without re-cabling or adapting the setup notes. With 48 dB instead of 30 dB the loopback signal is 18 dB weaker relative to the
on-board TX-to-RX coupling of the Lime: raise the TX gain (gain 50, about -10 dBm, gives about -60 dBm at the Lime RX).
- **2026-10-29 (task 0033 item 2), owner:** the end of the RF2 chain (48 dB total, no extra attenuator available) moved from the Lime RX to
  the RTL-SDR input (antenna off, USB on the bench PC). While this is wired there are no Lime loopback runs; the chain end goes back to the
  Lime RX when the owner says so.
- **2026-10-30 (task 0038), owner, current state:**
  - The end of the RF2 chain is back on the **Lime RX**: Lime loopback runs are possible again (path `loopback`).
  - The RF2 loopback now contains a **50 dB attenuator** (more attenuators became available). This replaces the 48 dB chain; the owner
    gives **50 dB as the total loss** from RF2 to the Lime RX (attenuator plus receiver cable; the 1.32 dB of the switch port are booked
    separately as before, `bench.switch.LOOPBACK_ATTENUATOR_DB`, `loss_db("loopback", f)`). The loopback level at the Lime RX is about 2 dB lower than the estimates below
    (TX gain 50: about -62 dBm).
  - The **FSU RF input is connected directly to the HackRF** RF port through a **38 dB attenuator**, not through the switch. RF1 therefore
    no longer ends in the FSU; the owner terminated RF1 with a **50 ohm load** (2026-10-30), so a selected RF1 is a safe, terminated
    state. `bench.switch` still refuses the path `fsu` (`UNCABLED`) because it does not lead to the analyzer: the FSU scripts with the Lime
    (`bench.operating_point`, `bench.filter_sweep`, `bench.rs_measure`, `sounder.tx --path fsu`) cannot run in this state.
  - HackRF level at the FSU: HackRF output minus 38 dB minus cable loss. The HackRF maximum output at 144.925 MHz is not documented in the
    repository; it has to be read from a datasheet or measured upwards from the lowest gain before high gains are used (task 0038). With
    the FSU rated at 30 dBm and at least 20 dB of FSU input attenuation at first, 38 dB is ample for any output a HackRF can produce
    without an external PA (never connect a PA on this path).
  - The HackRF RX sees only the FSU input (no signal source): HackRF receive tests need another cabling.
- Control inputs V1, V2, V3 of the switch (D-sub pins 4, 3, 2) are driven by relay board contacts RLY1, RLY2, RLY3 (normally-open side to the control line, so a switched-on relay = control line high).
  Switch Vdd (pin 5) and GND (pins 6-9) per data sheet. Relay board serial port: `/dev/serial/by-id/usb-Devantech_Ltd._USB-RLY08._1002053-if00`.
- Supply (confirmed and measured by the owner, 2026-10-14): switch Vdd = 3.2 V, relay commons tied to the same supply. Fixed; not to be asked about again.

## Truth table and relay settings
V1 = relay 1, V2 = relay 2, V3 = relay 3. In the relay board's "set relay states" command (0x5C + one byte) relay 1 should be bit 0, relay 2 bit 1, relay 3 bit 2 (verify with the LEDs / command 0x5B).

| Selected | V3 V2 V1 | Relays on | State byte | Path |
|---|---|---|---|---|
| RF1 | L L H | 1 | 0x01 | Lime TX -> new cable -> FSU (`fsu`); since 2026-10-30 RF1 ends in 50 ohm (FSU on the HackRF), path refused |
| RF2 | L H L | 2 | 0x02 | Lime TX -> 50 dB attenuator -> Lime RX (`loopback`; about 48 dB 2026-10-21 to 10-29) |
| RF3 | L H H | 1 + 2 | 0x03 | Lime TX -> Homemade1 -> antenna (`antenna`, radiates) |
| RF4 (default) | L L L | none | 0x00 | open (terminate it); this is also the state after power-up, relay board off or a crashed program |
| RF4 (alternative) | H L L | 3 | 0x04 | same as above |
| All off | H L H or H H L | 1+3 or 2+3 | 0x05 / 0x06 | COM disconnected and **not terminated** (open) |
| Unsupported | H H H | 1+2+3 | 0x07 | never use |

## Safe state
The all-relays-off default routes COM to RF4. RF4 carries a 50 ohm load (done), so that the Lime TX always sees a terminated path (also when the program crashes or the relay board loses power). Do not use the "all off" states; there COM is open.
Always change the state with one "set relay states" write (0x5C + byte), never with several single-relay commands (they would pass through other ports). Relay contacts bounce, so mute the TX first (lowest gain / TX stream stopped), switch, wait at least 20 ms (relay settling; the RF switch itself needs only 320 ns), then continue.

## Level and isolation facts from the switch data sheet
- Insertion loss COM to active port: about 1 dB at 145 MHz, 1.3 dB typical up to 2.7 GHz. All earlier absolute power numbers were measured with the Lime connected directly to the FSU; through the switch they read about 1 dB lower (to be measured).
- Isolation: COM to a terminated port at least 55 dB (80 dB typical) up to 1 GHz; between RF ports at least 51 dB (73 dB typical). So the FSU sees almost nothing while RF2 is selected, and the Lime RX sees almost nothing while RF1 is selected: loopback recording and spectrum measurement are mutually exclusive in this setup.
- RF power: +33 dBm through path, absolute maximum +34 dBm (30-6000 MHz). Lime TX (about +6 dBm maximum) is far below.
- Loopback level (estimate, 48 dB chain since 2026-10-21): TX at gain 64 is about +4 dBm; with 1.3 dB switch loss and 48 dB the RX sees about -45 dBm; at gain 50 about -60 dBm (measured: -23 dBFS at RX gain 30). The vendor documentation gives +10 dBm as the absolute maximum RX input (a forum answer advises staying below 0 dBm); the worst case here is about -45 dBm. Start with low RX gain and raise TX gain stepwise.
- Relay board: 90 mA from USB, command set of single bytes (0x5A version, 0x5B get states, 0x5C set states, 0x64/0x6E all on/off, 0x65-0x6C relay n on, 0x6F-0x76 relay n off).

## On-air configuration (planned, ADR 0013)
After the owner's re-cabling RF3 carries the antenna path (Lime TX -> switch RF3 -> Homemade1 -> antenna), state byte 0x03 (relays 1 and 2). While RF3 is not selected the antenna sees the switch isolation (at least 55 dB) of whatever the Lime leaks, so the stand-by limit of EN 301 783 (-57 dBm) is met. Before the re-cabling RF3 can be used temporarily for receiver calibration (Lime CW through at least 50 dB of attenuation into the RTL-SDR or HackRF).
