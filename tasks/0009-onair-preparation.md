# Task 0009 Preparation for the first on-air test (2 m, low power, through the switch)

Read ADR 0013 and `docs/hardware/bench-switch-setup.md` first. Nothing in this task radiates; the owner does the cabling changes when you ask.

## Part 1: reproducibility of the spurious result
The deleted earlier run showed the carrier 3.5 dB higher and the 5 f_LO margin 9.3 dB instead of 13 dB. Find out why: repeat the conducted sweep of task 0005 part 2 at least twice at each of the gains 48, 56 and 64 with Homemade1 in the path, check FSU overload and attenuation settings, preamplifier state, detector, averaging, RBW per band, and the state of the stored correction. Report the spread between runs and which figure to trust. Also add a repeat check that the 5 f_LO result scales dB for dB with the output level (this is what ADR 0013 relies on).

## Part 2: operating-point table
Measure the output power at the Lime connector and at the end of the planned antenna path (switch loss and Homemade1 loss included) against the TX gain (including the digital level) for the sounder waveform, and tabulate which settings give -20, -10 and 0 dBm at the antenna port. The tools must use this table; refuse more than 0 dBm unless an explicit `--allow-high-power` is given.

## Part 3: switch and tool changes for on-air use
- `bench/switch.py`: add `antenna` = RF3 = state byte 0x03 (relays 1 and 2). RF3 is no longer an open port after the re-cabling; permit it only with an explicit `--on-air` option (and a setup flag in the config that the owner has confirmed). Keep refusing 0x05, 0x06, 0x07. Sequence: mute, switch, settle, verify, start the TX; at the end mute, return to `term`.
- `sounder.tx`: on-air mode through the switch (`--path antenna`), callsign required in every frame, listen-before-talk (use the listen tool of task 0008 for 30-60 s on the channel and refuse to transmit if the channel is occupied), a hard limit on transmit duration per run (default 10 minutes, parameter), and a log of start/stop times and settings.
- Tests with the fake devices; no real transmission without the owner's explicit go-ahead.

## Part 4: receiver frequency calibration (needs cabling; ask the owner)
Measure the frequency error and sample-clock error of the RTL-SDR (about -29 ppm estimated from APRS) and the HackRF with the Lime CW as source: Lime TX -> switch RF3 -> at least 50 dB of attenuation -> receiver input (temporary use of RF3 before it becomes the antenna path). Confirm that the analysis tolerates the dongle's offset (about -4.2 kHz at 145 MHz is close to the +-5 kHz design range; the coarse search must cover at least +-10 kHz).

## Part 5: test channel choice
From the PSD data of task 0008 find the quietest 40 kHz window in the data segment 144.491-144.975 MHz with at least 40-50 kHz guard to persistent activity. At 144.925 MHz there is a burst source of about 10 kHz bandwidth near 144.962 MHz (7 % of the time) 15-20 kHz above our channel edge, and APRS near 144.800 MHz (20-30 % of the time); a centre near 144.880 MHz would be about 50-60 kHz from both. Report candidates with occupancy numbers; the owner decides. Check that the stored LO null remains valid at the chosen frequency and re-run the null there.

## Acceptance
Results in `docs/test-plan.md`, operating-point table in `bench/`, switch/tool changes with tests, ROADMAP updated.
