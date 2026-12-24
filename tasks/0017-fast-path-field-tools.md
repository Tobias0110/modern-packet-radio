# Task 0017 Fast path to the first over-the-air results (small, do first)

Read `docs/priorities.md` and `docs/field-runbook.md`. The owner wants real-world results now: **no new calibration, no simulation, no new analysis features, no ADRs** unless they block the field work. Keep every part small.

## Part 1: listen-before-talk off by default
The owner takes care that the frequency is free. Make the LBT opt-in (`--lbt`), default off, including the sensitivity check; the typed confirmation, the operating-point power, the switch gating, the callsign and the run log stay. An on-air run must work with no receiver connected to the transmitter PC. Keep the LBT code and its tests (optional use). Update the docstring and README.

## Part 2: ladder-scan transmit mode
`--frame v1 --mode packets --payload-mode ladder`: cycles through the 11 modes of the ladder from QPSK 1/2 up to 64-QAM 5/6 at the given `--payload-rate` (default 28300), `--bursts-per-mode` (default 10) bursts of `--payload-bytes` (default 250) per mode, gap as set, counter continuing; the cycle repeats until the duration ends. The receiver reads the mode from every header, so no schedule synchronisation is needed. Also allow `--ladder-rates 28300,14150,7080` to scan the lower rates for the lowest modes.

## Part 3: unattended long run
`--max-duration` up to 7200 s only together with `--long-run` (typed confirmation text mentions the duration); a heartbeat line every 60 s in the log (time, bursts sent, mode, power); clean stop on Ctrl-C and SIGTERM (mute, close, switch to `term`); no receiver needed.

## Part 4: one-command field check on the laptop (`python3 -m analysis.field_check`)
Records N seconds with the RTL-SDR (or HackRF) like `analysis.record`, then decodes frame v1 bursts and sounder v0 frames (detect which) and prints within about 30 seconds of the end of the recording (decode a window or the first bursts if the whole file takes longer, finish in the background): bursts found, header CRC rate, mean SNR/SINR (in dBm when the receiver setting is calibrated), a table per mode (bursts, PER, mean SINR) and **the best sustainable mode (PER 10 % or less) with its goodput in kbps**; JSON result and one row appended to the site card (`--site NAME --note TEXT`; time, position from `--gps-udp` or the tracker, receiver settings filled automatically). Measure the run time of the decode for a 120 s recording and report it.

## Part 5: dress rehearsal on the bench (about one hour, no new measurements beyond this)
Ladder scan through the cabled loopback path (Lime -> switch loopback -> Lime RX is the existing path; or the RTL-SDR chain via RF2 as in task 0016) and `field_check` on the recording: all modes decoded, the per-mode table and the best-mode line correct. Fix what is found and stop. Correct `docs/field-runbook.md` where a command or option differs from the code.

## Acceptance
LBT off by default, ladder scan and long run working with tests, `field_check` working on the rehearsal recording, runbook commands verified.
