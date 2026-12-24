# GPS tracker and logger (task 0015)

`gps_tracker.py` (u-blox MAX-M10M, UBX-NAV-PVT at 25 Hz, serial 460800 baud, started with `run_gps.sh`) sends every fix as one JSON UDP
datagram to 127.0.0.1:5005 (`--udp-host`, `--udp-port`). `gps_log.py` receives them and writes the log that `analysis.record` and
`analysis.analyze` use. Nothing here transmits.

## Datagram format (checked in `decode_pvt`)
One JSON object per datagram (about 600 bytes, no framing, no sequence number: gaps are detected from `itow_ms`).

| Field | Unit / values |
|---|---|
| `type` | always `"pvt"` |
| `host_time` | POSIX s, tracker PC clock at decoding (ms) |
| `itow_ms` | GPS time of week of the epoch, ms (steps of 40 ms at 25 Hz, wraps weekly) |
| `utc` | module UTC as ISO 8601 with ms (`2026-10-18T18:01:04.319+00:00`), `null` unless date and time are valid |
| `valid_date`, `valid_time`, `fully_resolved` | bool flags of NAV-PVT `valid` |
| `t_acc_ns` | time accuracy estimate, ns |
| `fix_type` | 0 none, 1 dead reckoning, 2 2D, 3 3D, 4 GNSS + DR, 5 time only |
| `fix_ok` | bool, fix within the module's limits (use `fix_ok` and `fix_type` 2-4 for a usable position) |
| `diff_soln`, `psm_state`, `carr_soln` | differential flag, power-save state, carrier solution (0 none, 1 float, 2 fixed) |
| `num_sv` | satellites used |
| `lat`, `lon` | deg, 1e-7 resolution |
| `height_m`, `hmsl_m` | m above ellipsoid / mean sea level |
| `h_acc_m`, `v_acc_m` | horizontal / vertical accuracy estimate, m |
| `vel_n_ms`, `vel_e_ms`, `vel_d_ms` | NED velocity, m/s |
| `gspeed_ms` | ground speed, m/s |
| `heading_deg` | heading of motion (0 north, clockwise), deg; noise below about 1 m/s |
| `s_acc_ms`, `head_acc_deg` | speed (m/s) and heading (deg) accuracy estimates |
| `pdop` | position DOP |

Configuration: GPS and SBAS only (Galileo, BeiDou, GLONASS off), automotive dynamic model, NMEA off. The UTC stamp is the epoch time of the
measurement; the message reaches the PC after the serial transfer and the module's processing (tens of ms), so `rx_utc` (below) is later than
`utc`: the clock offset estimate below contains that latency.

## Logger
```
python3 tools/gps/gps_log.py --port 5005 --out run.gps.jsonl [--duration 60]      # prints the summary, Ctrl-C ends
python3 -m analysis.record --gps-udp 5005 ...                                    # same, started and stopped with the recording
```
`GpsLogger(port, path).start()` / `.stop()` (thread, binds in `start()`, `port=0` picks a free one). One line per datagram: the tracker
fields plus `rx_utc` (host `time.time()` at reception) and `rx_mono` (`time.monotonic()`, immune to clock steps). A datagram that is not
JSON is kept as `{"rx_utc", "rx_mono", "raw"}`. The file is flushed every second.

`stop()` returns the summary (stored by the recorder in the SigMF metadata as `sounder:gps`, file `<out>.gps.jsonl` next to the recording):
`datagrams`, `pvt`, `fixes` (usable fixes), `gaps` and `missing_datagrams` (from `itow_ms` steps larger than 1.5 times the median step),
`max_gap_s`, `interval_s`, `offset_s` (median of GPS UTC minus host clock over all messages with valid time; negative: host clock is ahead;
`offset_scatter_s` = 5-95 % spread, `offset_n`), `first_rx_utc`, `last_rx_utc`, `warning`.
- Tracker not running: the logger keeps going, the file stays empty, the warning says "no datagrams received". The recorder records anyway.
- Tracker running without a fix: `fixes` = 0 and a warning; the analysis then has no GPS columns.
- Host clock more than 1 s from GPS UTC: warning; matching uses the GPS time.

## Default use in the field tools (task 0022)
`analysis.record` and `analysis.field_check --device` (also `--noise-only`) log the tracker on **UDP port 5005 by default**: no `--gps-udp`
is needed on a normal run. `--gps-udp N` uses another port, `--no-gps` switches the logging off. At the start the tool waits up to 5 s
for datagrams and prints `GPS: fix, N satellites, h_acc X m` or the warning `GPS: no tracker datagrams on port 5005 (start
tools/gps/run_gps.sh); position will be missing`. With datagrams but no usable fix it waits up to 30 s more (progress line every 5 s) and
then goes on with a warning. GPS never stops a run (no tracker, port in use, bad datagrams: warning, the recording continues).
`field_check FILE` (analysing an existing recording) does not wait: it uses `<name>.gps.jsonl` (or the file named in `sounder:gps.file`) if it exists.

The position of the run is computed from the usable fixes during the recording: median lat/lon, median `h_acc_m` and satellites, spread
(5-95 % range of the fixes, m), number of fixes, median ground speed. `stationary` = median speed below 1 m/s and spread below 15 m,
otherwise `moving` (start and end fix are noted). It goes into `field_check.json` / `noise_check.json` (`position`), the printed line
`Position LAT N LON E (+-4 m, 9 sat), D m, bearing B deg from the receiver to the TX`, and the site card row
(`latitude`, `longitude` to 5 decimals, `distance_to_tx_m`, `bearing_to_tx_deg`, note `gps: stationary` / `gps: moving`). Without `--site`
a live run is named `auto <UTC> <lat>,<lon>` and gets a card row. The bearing is the initial great-circle bearing from the receiver
towards the transmitter, degrees clockwise from north (0 = the TX is north of you).

### Station file (transmitter position)
Distance and bearing come from `bench/station.local.json`, format (see `bench/station.example.json`, dummy values):
`{"tx_lat": 47.0, "tx_lon": 15.0, "tx_name": "home"}`. The file is untracked (in `.gitignore`) because the repository may become
public and the transmitter stands at a private home: **never commit it**, copy it by hand to the receive laptop (`scp`/USB stick). If it
is missing or invalid, the run goes on without distance and bearing and prints a note. The transmitter coordinates are not written to
any result file; note that distance plus receiver position still reveal them, so decide before publishing the site card.

## Reduced fields for the analysis (`analysis/gps.py`)
`load_log(path)` keeps the usable fixes (`fix_ok`, fix type 2-4) as arrays: `t_utc` (GPS UTC; host receive time for a fix without valid time,
noted in `log["notes"]`), `lat`, `lon`, `speed_mps`, `heading_deg`, `fix`, `nsat`, `hacc_m`, `sacc_mps`. `at_times(log, t)` interpolates them
to the frame times (heading on the circle, NaN outside the log or across gaps above 2 s). Also `distance_bearing`, `speed_bin` (stationary
below 1 m/s, up to 30, up to 60, above 60 km/h) and `expected_doppler_hz` (v / lambda, 13.4 Hz at 100 km/h and 144.88 MHz).
`python3 -m analysis.analyze rec.cf32 [--gps FILE] [--tx-lat D --tx-lon D]` adds `utc_s, lat, lon, speed_mps, heading_deg, gps_fix,
speed_bin` (and `dist_tx_m, bearing_tx_deg`) to `frames.csv` and a `gps` section to `summary.json`; without `--gps` it uses the file named in
the recording metadata if it exists. Frame UTC = `captures[0].core:datetime` (recorder start, taken just before streaming) + `t_s`.
`python3 -m analysis.doppler_check RUN_DIR` compares the measured Doppler with the GPS speed (see its docstring).

## Matching with the transmit log
The transmitter PC writes one JSON line per on-air run to `logs/onair.jsonl` (`start_utc`, `stop_utc`, `tx_start_utc`, ...) from its own clock;
the receive laptop has its recording start (`core:datetime`) and the GPS log from its clock and from GPS UTC. Runs are matched by
the time overlap of the two UTC intervals. Both PCs must be NTP-synchronised (`timedatectl`: "System clock synchronized: yes"), or the
receive laptop uses the GPS UTC (`sounder:gps.offset_s` tells how far its clock was off; add it to `core:datetime` and to `rx_utc`, the
fix times `t_utc` are GPS time already). A match accurate to about 1 s is enough: the receiver finds the frames itself, and the frame
times come from the recording, only the GPS speed lookup needs the recording start (1 s at 100 km/h moves the speed by far less than
the 1 m/s resolution of the bins, except in acceleration phases). The TX PC's clock error shifts only the matching, not any measurement.
