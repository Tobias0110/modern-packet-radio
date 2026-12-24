# Task 0008 Listen-only recording at 144.925 MHz: occupancy and noise statistics (short run)

## Goal
Quick look at who is on the test channel and its neighbours, and a first real-device test of the recorder. Receive only: nothing from the Lime is recorded and the Lime and switch cabling stay untouched. A long recording is not needed: a free-channel check before each test is a short listen, and the noise floor that matters is the one at the field sites, so it is measured there during the sounding runs. Receive only. The recorder of task 0002 has only been tested with a simulated device: this is also its first test with a real RTL-SDR (generic dongle, probably 20 ppm). The owner connects a 2 m antenna to the RTL-SDR; nothing is transmitted and the Lime setup stays as it is.

## Method
- Do not store raw I/Q (about 1.8 GB for 15 minutes at 1.024 MS/s). Add a spectrum-statistics mode (`analysis/listen.py`): sample rate 1.024 MS/s centred on 144.925 MHz (covers 144.41-145.44 MHz, the whole data segment 144.491-144.975), Welch PSD every second at about 1 kHz resolution, store the PSD time series (float16/int8 in dB, a few MB), per-second maximum, and run-level average/maximum/percentiles per frequency bin. Optionally keep 10 s of raw I/Q at start and end and whenever a channel exceeds a threshold.
- Gain: manual, start low-to-medium (about 20-30 dB); count and report clipping (fraction of samples at the 8-bit limits). No hardening of the receive chain is wanted (it is a development tool at a benign location): if clipping occurs just lower the gain.
- Frequency calibration: use a known carrier (for example the Lime CW through the switch and a small coupling, or a known repeater/beacon) to measure the dongle's ppm error; record it.
- Statistics: noise floor per bin (low percentile), occupancy per 12.5 kHz and 25 kHz channel (fraction of time more than 10 dB above the floor) with emphasis on the planned channel 144.908-144.942 MHz and its neighbours, list of persistent carriers (for example APRS near 144.800 MHz, beacons 144.400-144.491 MHz), time-of-day information. Duration: 15 minutes by default (long enough to see a few APRS/beacon cycles); a longer or repeated run only if activity is found.
- Outputs: waterfall plot, occupancy table, noise floor plot, JSON summary in `analysis/results/listen_<UTC>/`, short summary in `docs/test-plan.md`.

## Acceptance
Reproducible command, plots and tables, clipping and ppm reported, and a clear statement whether 144.925 MHz (34 kHz occupied) was free during the recording.
