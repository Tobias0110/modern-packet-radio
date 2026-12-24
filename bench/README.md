# Bench: LimeSDR Mini v2 into the R&S FSU26 (task 0003)

## Connection
Since 2026-10-14 the Lime TX goes through the bench RF switch (`docs/hardware/bench-switch-setup.md`, ADR 0012, `bench/switch.py`):
`rs_measure` selects `fsu` and adds the measured switch loss to every reading (FSU reference-level offset; `--uncorrected` to skip,
`--no-switch` for a direct cable) and returns the switch to `term` at the end. The facts below were measured with the direct cable:
- Lime TX port (SMA) directly to the FSU RF input, short cable, no antenna anywhere on the Lime. FSU input rated 30 dBm, Lime maximum about
  10 dBm (measured +6 dBm at gain 64 with a -12 dBFS CW), so no external attenuator is needed. The FSU runs with 20 dB manual RF attenuation and
  +10 dBm reference level (`bench/fsu.py`, `SAFE_ATT_DB` / `SAFE_REF_DBM`).
- FSU on LAN at 192.168.10.10, VISA resource `TCPIP::192.168.10.10::INSTR` (pyvisa + pyvisa-py, VXI-11). Both instruments on their internal references.
- Never connect a PA output to the FSU without calibrated high-power attenuators.

## Running

    python3 -m bench.rs_measure                       # all steps, about 12 minutes, unattended
    python3 -m bench.rs_measure --steps cw,freq       # selected steps
    python3 -m bench.plot_results bench/results/<UTC>/

Steps: `idle` (configured, no stream), `dcnull` (LO null, writes `bench/lime_tx_correction.json`), `cw` (gain sweep per calibration mode),
`wave` (waveform spectrum, OBW, ACP), `freq` (frequency error), `spur` (100 MHz - 1 GHz overview, zoom on the LO harmonics).
Each run writes `bench/results/<UTC>/results.json`, one CSV per trace or sweep (the table view of every plot) and, after `plot_results`, PNGs.
`results.json` holds the software versions, the radio state (`LimeTx.info()`) and the last FSU settings.

## Filters and spurious emissions (task 0005)

    python3 -m bench.filter_sweep --label through                                        reference with the cable alone
    python3 -m bench.filter_sweep --label <filter> --reference bench/results/filters/<through run>/sweep.csv
    python3 -m bench.spurious --filter <filter> [--gain 64] [--modes transmit,standby,standby_none]
    python3 -m bench.spurious --reprocess bench/results/spurious/<run>/             recompute spurs from the full traces

`filter_sweep` retunes the Lime (CW, port BAND2 fixed) over 100 MHz-1.2 GHz and reads the tone on the FSU (RBW 1 kHz); the response is the
difference to the through run. `spurious` follows EN 301 783 clause 5.2.2.1 (mean power, RBW 10 kHz / 100 kHz / 1 MHz, 150 kHz-4 GHz,
exclusion band 85 kHz in transmit only) and reports margins against `docs/regulation/etsi-en-301-783.md`; full traces stay in `traces/`
(git-ignored). The owner does all cabling; ask before every change.

## Lime TX correction (`bench/lime_tx_correction.json`)
Uncorrected LO leakage is -12.6 dBc relative to a -12 dBFS tone, i.e. a strong carrier in the middle of the channel. The driver's own DC/IQ
calibration (at every stream start) fails below gain 32 and gives erratic results above. Re-run `dcnull` once per bench day: after one day the stored values had drifted enough to cost 8-10 dB of LO suppression. `dcnull` nulls the LO with the TX DC offset register
(closed loop on the FSU, about 50 dBc) at gain 40 (valid up to 52, where only PAD adds gain) and at 56 / 60 / 64. `sounder.lime` applies these
values in its default calibration mode `stored`; re-run `dcnull` when the board, frequency or software changes. Results: `docs/test-plan.md`.

## SCPI commands used (all checked against the FSU manual 1313.9646.12-02, chapter 6, or in a reference script (not published))

| Command | Use |
|---|---|
| `*IDN?`, `*OPC?` | identify; wait for completion after every setting (`FSU.send`) |
| `SYST:DISP:UPD ON` | keep the screen updating in remote mode |
| `INP:ATT:AUTO OFF`, `INP:ATT <dB>`, `INP:GAIN:STAT OFF` | manual RF attenuation, preamplifier off |
| `DISP:TRAC:Y:RLEV <dBm>` | reference level |
| `DISP:TRAC:Y:RLEV:OFFS <dB>` | reference-level offset: adds the switch insertion loss to every reading |
| `FREQ:CENT`, `FREQ:SPAN`, `FREQ:STAR?`, `FREQ:STOP?` | frequency axis (start/stop rebuild the trace axis) |
| `BAND <Hz>`, `BAND:VID <Hz>` | RBW, VBW (default 3 x RBW) |
| `SWE:POIN <n>`, `SWE:TIME:AUTO ON`, `SWE:COUN <n>` | trace points, coupled sweep time, sweeps per measurement. The manual lists discrete point counts; firmware 4.71 accepted 9001 as well |
| `DET RMS / POS` | RMS for power integration, positive peak for tones and spurs |
| `DISP:TRAC1:MODE WRIT / MAXH / AVER` | clear-write, max hold, averaging over `SWE:COUN` sweeps |
| `INIT:CONT OFF`, `INIT;*WAI`, `INIT:CONT ON` | single measurement with synchronisation; back to continuous at the end |
| `TRAC? TRACE1` | trace read-back (ASCII, dBm) |
| `CALC:MARK ON`, `CALC:MARK:MAX`, `CALC:MARK:X?`, `CALC:MARK:Y?` | peak marker |
| `CALC:MARK:COUN ON/OFF`, `CALC:MARK:COUN:RES 1`, `CALC:MARK:COUN:FREQ?` | frequency counter; marker on the peak first, then a fresh sweep, then read (the first reading after switching on was stale) |
| `SENS:POW:BWID 99PCT`, `CALC:MARK:FUNC:POW:SEL OBW`, `CALC:MARK:FUNC:POW:RES? OBW`, `CALC:MARK:FUNC:POW OFF` | FSU occupied-bandwidth function, cross-check of the Python OBW |
| `STAT:QUES:POW:COND?` | overload bits (0 RF, 2 IF, 3 overload trace, 7 input protection), logged with every measurement |
| `SENS:ROSC:SOUR?` | reference source (logged) |

## Measurement notes
- Channel power and ACP come from an RMS trace (RBW 300 Hz, 20 averages): bin powers summed, times bin spacing, divided by the noise
  bandwidth of the RBW filter (taken as 1.065 x RBW for the Gaussian filters). 99 % OBW from the cumulative trace power within +-40 kHz.
- CW levels use the positive-peak detector at RBW 300 Hz; LO leakage at fc, image at fc - 10 kHz.
- LO harmonics: with a square-wave LO the quadrature mixer puts replicas of the signal at n f_LO -+ f_bb (3rd at 3 f_LO - f_bb, 5th at
  5 f_LO + f_bb). Searching at n x f_tone misses them; `spur` zooms on n x fc +- 20 kHz.

## RF-level latency tools (task 0053 item 2, plan: `docs/bench-latency-plan.md`)
Combiner bench, conducted, no decode (shared energy detector in `latency_common.py`): `latency_lime_tx` (Lime TX stamp / submit to first RF sample, one hardware
clock), `latency_echo` (turn-around of HackRF and Lime responders, Lime RX as observer), `latency_blind` (HackRF blind time via a Lime marker train),
`latency_ladder` (known-level ladder recorded by the HackRF), `latency_analyze` (one table: median / p90 / max). Without `--transmit --conducted` they are dry
runs; `--fake` runs echo and blind on the software stations. Tests: `tests/test_bench_latency_0053.py`.
