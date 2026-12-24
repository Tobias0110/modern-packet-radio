# 0013 On-air operating point for the test phase and hardware TX gating
Status: accepted, 2026-10-15. **Amended by ADR 0028 (2026-11-06):** the 0 dBm limit does not apply to `--path amplifier`, which has its own measured caps (+24.5 dBm mean, +26.5 dBm QPSK only).

## Context
Task 0005 measured the home-built filter "Homemade1": 0.17 dB loss, 52.7 dB at 3 f_LO, 60.6 dB at 7 f_LO, but only 15.7 dB at 5 f_LO (re-entrant passband near 720 MHz). Spurious sweep at the maximum gain (+6 dBm at the Lime connector): weakest point 5 f_LO at -26 dBm (13 dB below the -13 dBm limit of ETSI EN 301 783; about 9 dB in an earlier run of uncertain quality). An idle but configured TX leaks about -40 dBm at the antenna port, which fails the -57 dBm stand-by limit by 17-20 dB; a muted TX passes.

## Decision
- Output power is the lever: spurious levels fall dB for dB with the output level. Operating point for the test phase: **-10 dBm at the antenna port by default (about 16 dB below the measured maximum)**, **0 dBm at most**, higher only after a new filter and a new sweep. At -10 dBm the 5 f_LO spur is about -42 dBm (about 29 dB below the limit; about 25 dB with the pessimistic earlier run) and the 3 f_LO spur about -73 dBm.
- Homemade1 is accepted for the test phase under this operating point. It is not a candidate for the final system: that needs a purpose-built high-power low-pass without parasitic passband (at least 60 dB at 3, 5 and 7 f_LO after the PA, ETSI EN 301 783).
- Hardware gating: on-air transmissions go through the bench switch. RF3 becomes the antenna path (Lime TX -> switch RF3 -> Homemade1 -> antenna) after re-cabling by the owner. Whenever the TX is not transmitting the switch is on `term` (RF4, 50 ohm), so the antenna port only sees the switch isolation (at least 55 dB) of the idle LO leak, about -95 dBm. Muting the TX before every switch change stays mandatory.
- Listen before talk: before an on-air run the tool listens on the channel and refuses to transmit if the channel is occupied.

## Link budget reasoning (estimates, receiver noise figure assumed 5 dB for an RTL-SDR, not measured)
Noise in 34 kHz about -128.7 dBm plus 5 dB noise figure gives -123.7 dBm. For sounding we want at least 20 dB SNR, i.e. about -104 dBm at the receiver. With -10 dBm at the antenna port and 0 dBi antennas the allowed path loss is about 94 dB, which is about 8 km in free space; 0 dBm gives about 26 km. Real valley paths have obstruction loss, so -10 dBm covers short and medium paths and 0 dBm longer ones.

## Consequences
The switch module needs an `antenna` selection (relays 1+2, byte 0x03) that is only permitted with an explicit on-air option, and the on-air tool needs the gain-to-output-power table including the switch and filter losses (task 0009).

## Update 2026-10-16 (task 0009 results, `docs/test-plan.md`)
The spurious figures were re-measured with a proper dwell (the earlier scatter came from a too short automatic sweep time): at the maximum gain the 5 f_LO copy is -24.4 dBm (100 kHz RBW, 1 ms dwell), a margin of 11.4 dB to -13 dBm (7.4 dB with the 4 dB uncertainty). At the default of -10 dBm at the antenna port (TX gain 52, digital level -12.1 dBFS) the margin is about 24 dB (20 dB with the uncertainty); 3 f_LO is about -70 dBm. The copies scale dB for dB with the output level within 0.6 dB. The tools use the operating-point table of task 0009. Test channel chosen by the owner: 144.880 MHz.
