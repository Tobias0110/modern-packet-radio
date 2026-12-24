# Task 0015 GPS logging during recordings and Doppler check against the vehicle speed

The GPS tracker (`tools/gps/gps_tracker.py`, u-blox MAX-M10M, 25 Hz UBX-NAV-PVT) sends every fix as a JSON UDP datagram. The recorder (`analysis.record --gps FILE`) only stores a file path in the metadata and the analysis does not use GPS yet. Read `docs/onair-evaluation.md` (phase 3) first.

## Part 1: UDP GPS logger and recorder integration
- A small receiver (`tools/gps/gps_log.py` or inside the recorder: `--gps-udp PORT`) that writes every datagram to a JSON-lines file together with the host receive time (UTC, monotonic offset) next to the recording, started and stopped with the recorder; the recorder metadata names the file. Handle missing datagrams, the module's UTC time stamp versus host clock (estimate and store the offset; GPS time is the better reference when the PC clock is not NTP-synchronised), and a tracker that is not running (warn, record anyway).
- Check the log format of `gps_tracker.py` (fields, units, fix quality, the timestamp) and document it in `tools/gps/README.md`; reduce the 25 Hz data to what the analysis needs (time, latitude, longitude, speed, heading, fix type, number of satellites, accuracy estimates).
- The transmit log (`logs/onair.jsonl`) is on the other PC: write down how the two clocks are compared (both NTP, or GPS UTC), and the accuracy that is needed (about 1 s is enough to match runs; the receiver finds the frames by itself).

## Part 2: analysis integration
`analysis.analyze` and the campaign report of task 0014 add speed, heading and position per frame (interpolated GPS), distance to the transmitter site if its position is given, and bins by speed (stationary below 1 m/s, up to 30, 60, above 60 km/h).

## Part 3: Doppler check
For moving runs compare the measured Doppler spread of the sounder run (and the Doppler spectrum) with the maximum Doppler expected from the GPS speed, f_d = v / lambda x cos(angle to the transmitter) (lambda = 2.07 m at 144.88 MHz; 13.4 Hz at 100 km/h), as a function of time; report agreement and deviations. Use the same data to select the Doppler setting of the channel emulator (fd 5 / 13.4 Hz) for the controller tests. Test the whole chain with a synthetic recording plus a synthetic GPS log (known speed, a Jakes channel of the matching Doppler).

## Acceptance
Recording with a simultaneous GPS log (bench test with the tracker connected, stationary and walking), analysis output with speed columns, Doppler comparison on a synthetic run, tests passing, `tools/gps/README.md`, `docs/test-plan.md` updated.
