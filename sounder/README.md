# sounder: test waveform generator and LimeSDR Mini v2 transmit tool

Generates the known "sounder frame v0" (same RRC pulse shaping, symbol rate and framing as the future modem) and writes it to a cf32 file or transmits it
with the LimeSDR Mini v2. Used for bench measurements (task 0003), channel sounding and PER-per-mode tests. Specification: `tasks/0001-sounding-waveform-and-lime-tx.md`.

`sounder/common.py` is the single source of frame parameters (rates, layout, header, mode id). The transmitter and the analysis (task 0002) both import it.

| File | Role |
|---|---|
| `common.py` | Constants, `FrameConfig`, `frame_layout`, Frank preamble, mode id |
| `coding.py` | PRBS-15 / PRBS-9, CRC-16/CCITT-FALSE, CRC-32, bit packing |
| `qam.py` | Gray QAM map / hard demap (unit average energy), corner amplitude |
| `frame.py` | Header bytes and parser, payload bits, pilots, `frame_symbols` |
| `pulse.py` | RRC filter, seamless block shaping, generators for `sounder`, `packets`, `cw` |
| `measure.py` | RMS/peak (dBFS), PAPR, 99 % occupied bandwidth, autocorrelation sidelobes |
| `sigmf.py` | SigMF-style metadata (`core:` plus `sounder:` namespace), software versions |
| `lime.py` | SoapySDR transmit wrapper (driver `lime`) |
| `tx.py` | Command line, safety checks, dry run and transmit |

## Frame v0

Frame = preamble (64 symbols) followed by a data section with pilots. Symbol rate 28.3 ksym/s (fallbacks 14.15 and 7.08), RRC alpha 0.2, span 16 symbols.

| Part | Definition |
|---|---|
| Preamble | Frank code 8x8, 64 symbols, constant amplitude. Aperiodic autocorrelation sidelobes -27.8 dB (best Zadoff-Chu root: -24.4 dB), perfect periodic autocorrelation |
| Header | QPSK, 68 data symbols, 17 bytes MSB first, never scrambled (ADR 0008): callsign 8 bytes ASCII upper case, space padded; frame counter uint32; mode id uint8; payload length uint16 (data symbols); CRC-16/CCITT-FALSE over the 15 bytes before it |
| Pilots | In the data section at positions 0, P, 2P, ...; one closing pilot after the last data symbol. P in 8, 16, 32, 72 (default 16). BPSK on the diagonal at the payload constellation's corner amplitude, signs from PRBS-9, identical in every frame |
| Payload | Default 400 symbols, QPSK / 16-QAM / 64-QAM (Gray). PRBS-15 (x^15 + x^14 + 1, seed all ones), continuing across frames: frame n starts at bit offset n * payload_prbs_bits mod 32767 |
| CRC-32 | Packet mode (`--crc32`): last 32 payload bits are the zlib CRC-32 of the preceding payload bits, packed MSB first |

Mode id bits: 0-1 modulation (qpsk, 16qam, 64qam), 2-3 pilot spacing index, 4-5 symbol rate index, 6 CRC-32 present, 7 reserved. Default QPSK frame: 4.

Default frame: 565 symbols = 19.96 ms at 28.3 ksym/s; sample rate 226.4 kS/s at 8 samples per symbol.

Timing: in `sounder` mode, symbol k of the continuous stream peaks at sample k*sps + 64 (filter delay span*sps/2). The metadata annotations give the sample index of each frame's first-symbol peak (`core:sample_start`) and the counter (`sounder:counter`). In `packets` mode each burst starts with the full filter tail, so the first preamble symbol peaks at sample 64 of the burst.

## Frame v1 (task 0010, ADR 0014 / 0015)
`sounder/frame_v1.py` generates the coded mixed-rate burst (preamble and QPSK 1/2 header at 14.15 ksym/s, then training and payload in a
mode of the ladder at 28.3 / 14.15 / 7.08 ksym/s, device rate 226.4 kS/s): `sounder.tx --mode packets --frame v1 --payload-mode "16-QAM 3/4"
--payload-rate 28300 --payload-bytes 250` (or `--ack`), likewise `sounder.loopback --frame v1 ...`. Frame v0 stays the default. Definition,
decisions and numbers: `docs/frame-v1.md`; receiver: `python3 -m analysis.rx_v1`.

## Waveform figures

Measured with default settings, RMS -12 dBFS:

| Item | Value |
|---|---|
| 99 % occupied bandwidth | about 30.3 kHz |
| PAPR (max/mean power over one PRBS-15 period of payload, no pilots) | 5.41 / 7.12 / 7.22 dB for QPSK / 16-QAM / 64-QAM (nominal 5.2 / 6.8 / 7.3) |
| PAPR of the frame stream including pilots at corner amplitude | slightly higher, 64-QAM about 7.6-7.7 dB |
| Peak at -12 dBFS RMS | below -4 dBFS |

## Usage

Run from the repository root. Dry run is the default and radiates nothing.

```
python3 -m sounder.tx                                         # sounder mode, QPSK, 50 frames
python3 -m sounder.tx --mode packets --modulation 16qam       # ramped bursts, CRC-32, 20 ms gap
python3 -m sounder.tx --mode cw --cw-offset 10e3              # carrier 10 kHz above centre, 1 s
python3 -m sounder.tx --pilot-spacing 8 --symbol-rate 14150 --frames 100
python3 -m sounder.tx --out /tmp/test                         # choose output base path
```

Example output: `fs 226.4 kS/s, digital RMS -12.00 dBFS, peak -6.56 dBFS, PAPR 5.44 dB, 99 % OBW 30.26 kHz`

Output goes to `recordings/sounder_<mode>_<modulation>_<UTC>.cf32` plus `.sigmf-meta` (or `--out`). `recordings/` is git-ignored; the raw `.cf32` must not be committed, the small `.sigmf-meta` may be.
The metadata holds all parameters, measured levels, software versions (incl. git revision) and per-frame annotations.

Transmit:

```
# conducted bench test (cable + attenuator into the analyzer, no antenna); callsign not required
python3 -m sounder.tx --transmit --conducted --mode sounder --duration 10   # lowest gain; raise with --gain in small steps

# on air
python3 -m sounder.tx --transmit --callsign OE3TEC --freq 144.925e6
```

Other radio options: `--antenna`, `--bandwidth`, `--clock-source internal|external`, `--calibration stored|driver|explicit|off`, `--serial`, `--rms-dbfs`.

Safety rules (CLAUDE.md, ADR 0008):

- Dry run is the default; radiating needs `--transmit`. The gain is set to the lowest value right after opening the device, before anything else; on close the gain goes back to the lowest and the TX port to `NONE` (a configured Lime otherwise keeps emitting its LO).
- **No antenna without a 2 m low-pass/band-pass filter**: the Lime puts signal copies at 3 f_LO (-10.7 dBc, 435 MHz) and 5 f_LO (-15 dBc) (ADR 0011, `docs/test-plan.md`).
- On air needs `--callsign` and an interactive confirmation (type the callsign after listening on the frequency), unless `--yes`.
- On air the occupied band (centre +- (1+alpha)*Rs/2, about +-17 kHz) must lie inside the 2 m data segment 144.491-144.975 MHz.
- `cw` mode is only allowed with `--conducted`.
- Listen on 144.925 MHz before any on-air test; keep power minimal.
- The tool refuses to run if the peak is above -0.5 dBFS or the 99 % occupied bandwidth above 40 kHz.

## Radio notes (measured, `docs/test-plan.md` and `bench/README.md`)

- 226.4 kS/s runs natively (TX range 100 kHz - 4.5 MHz); `--sps` raises the device rate if needed. The driver picks the TX path `BAND2` at 145 MHz.
- Gain: PAD 0-52 dB, then IAMP up to +12 dB; output is linear, about -18 dBm at gain 40 and +6 dBm at gain 64 for a -12 dBFS CW.
- TX correction `--calibration`: `stored` (default) applies the DC offset nulled on the bench (`bench/lime_tx_correction.json`, LO about
  -50 dBc) and skips the driver's own calibration; `driver` lets SoapyLMS7 calibrate at every stream start (fails below gain 32);
  `explicit` runs `CALIBRATE_TX` once at gain 40 (emits a carrier for about 0.4 s); `off` leaves the LO at -12.6 dBc.
- TX stream buffer: the driver default buffers 18.7 s of samples; `LimeTx` uses `bufferLength=16384, latency=0` (about 0.25 s) and waits
  for the buffer to drain before closing, so runs end on time and complete.
- Transmit metadata records antenna, gains, calibration mode and result, DC offset, LO lock, underflows, first/last frame counter.

## Loopback on one board and frame check (task 0004)

```
python3 -m sounder.loopback --rx-only --duration 60                                  # receive only, TX untouched
python3 -m sounder.loopback --conducted --modulation 16qam --tx-gain 64 --rx-gain 50   # TX and RX at the same time
python3 -m sounder.loopback --conducted --cfo 100 ...                                  # TX shifted: injected carrier offset
python3 -m sounder.rxcheck recordings/loopback_sounder_16qam_<UTC>.cf32                # frame-by-frame decode
```

Since 2026-10-14 the tool selects the bench switch path `loopback` (Lime TX -> switch -> 30 dB -> Lime RX; `term` for `--rx-only`) and returns
it to `term` at the end; `--no-switch` keeps the switch untouched. Recommended for the cabled loopback: TX gain 40, RX gain 20 (about 50 dB SNR,
RX peak -18.5 dBFS; `docs/test-plan.md`). The measurements below are from the earlier on-board setup without a cable.
The RX runs at TX frequency + `--rx-offset` (default +50 kHz) on the port the driver picks (`Auto` = LNAW at 145 MHz). TX and RX streams are
both set up before either starts (adding a stream later restarts the driver's streamer); the first 0.5 s of RX are discarded (start-up
transient); the run stops early if the RX gets within 1 dB of full scale. `--conducted` means no antenna on the board; otherwise the on-air rules
of `sounder.tx` apply. Without `--conducted` and `--callsign` the TX is refused.

Measured (2026-10-13, TX port into the FSU, RX port as found, no cable between them; `bench/results/loopback_coupling_*/`):

| Item | Result |
|---|---|
| Coupling | linear (35.3 dB over 36 dB of TX gain) and stable (level spread at most 0.55 dB within a run); weak: TX +6 dBm (gain 64) gives -47.9 dBFS at RX gain 50 |
| RX noise in 34 kHz | -77 dBFS at RX gain 30, -71.4 at 50, -61.6 at 61 |
| SNR in 34 kHz | about 23.5 dB at TX 64 / RX 50, 24.5 dB at RX 61; decoded symbol SNR 18-23 dB |
| Decode | QPSK, 16-QAM and 64-QAM sounder runs: every frame found, every header CRC OK, callsign OE3TEC, consecutive counters |
| Carrier offset | shared clock: residual below 0.5 Hz; injected +100 / -150 Hz recovered within 0.6 Hz |
| TX LO leakage at the RX | reaches the RX on the board at the channel centre, -2 to -40 dB relative to the signal, different every session; `rxcheck` fits it jointly with the gain (`dc_offset_db`) |

Recommended: TX gain 64, RX gain 50 (RX peak about -40 dBFS, large margin to full scale). Higher SNR needs a cable from TX to RX with 30-40 dB or
more attenuation (owner's decision, not done). `rxcheck` handles carrier offsets up to about +-200 Hz; larger offsets, sample-clock offset and
multipath are task 0002.

## On air, direct: Lime TX -> Homemade1 -> antenna (task 0043; ADR 0013)

```
python3 -m sounder.tx --transmit --path direct --callsign OE3TEC --power-dbm -10 --duration 10
```

`--path direct` is the on-air path of the setup without the bench switch: it never imports `bench.switch` or opens the relay
board. It is refused (before the Lime is opened) unless the owner has set `"direct_antenna_path_confirmed": true` in
`bench/switch_config.local.json` (untracked, overrides `bench/switch_config.json`, committed as `false`; read at every start), and it is refused
with `--conducted`. Without `--conducted` the tool needs `--path direct` and `--callsign`. `--path antenna` (through switch RF3,
`"rf3_antenna_path_confirmed"`) is kept for the day a switch is back; it is refused while `bench.switch.UNCABLED` says there is none.
The power table for `--power-dbm` is `bench/operating_point_direct.json` (measured on the direct chain Lime -> Homemade1 -> FSU, antenna cable not included, `python3 -m bench.operating_point
--chain direct --ext-att-db 0 --fsu-att-db 20 --freq 144.880e6`) when it exists, otherwise `bench/operating_point.json` with its direct loss of 0.17 dB
(Homemade1 only); the confirmation text says which.

- Power: `--power-dbm` at the antenna port (default -10, above 0 only with `--allow-high-power`), mapped by
  `bench/operating_point.json` (`python3 -m bench.operating_point`) to TX gain and digital level. `--gain` and `--rms-dbfs` are refused on air.
- Listen-before-talk is **off by default in this test tool** (a test setting; the released modem has it ON by default, ADR 0020) (task 0017, owner's decision: the owner makes sure the frequency is free; no receiver is
  needed at the transmitter PC; the log records `lbt: {enabled: false}`). With `--lbt`: `--lbt-seconds` (30-60, default 45) on the 34 kHz channel with the RTL-SDR (`--lbt-device hackrf` is the
  emergency choice) via `analysis.listen.listen_channel`. The run is refused if the power or peak occupancy exceeds 1 % of the
  seconds (10 dB over the channel floor) or any second is more than 10 dB over the floor.
- LBT sensitivity check (`sounder/lbt.py`): detection threshold = calibrated noise floor of the listening device for the gain
  setting used (`noise_dbm_34k` of the setting key in `analysis/rx_calibration.json` for the HackRF, `rx_calibration_<device>.json`
  otherwise, or `--lbt-calibration FILE`) + 10 dB margin (the occupancy margin above). It is printed and refused before listening
  when above `--lbt-max-threshold-dbm` (default -105 dBm in 34 kHz; HackRF about -102 + 10 = -92 refused, RTL-SDR about -123 + 10 =
  -113 accepted). A device, gain setting or frequency without calibration has an unknown threshold: refused, naming the missing
  calibration; only the owner's `--lbt-allow-uncalibrated` lets it pass (logged as `uncalibrated_override`).
- Manual listen: `--lbt-device manual --lbt-manual-confirmed "TEXT"` (what the operator heard, e.g. 60 s on the 2 m transceiver;
  without `--yes` the tool asks for it at run time). No sensitivity check (logged as `skipped (manual)`). The 60 s count
  (`--lbt-manual-wait`, never below 60) starts inside the running tool after the callsign confirmation, the operator keeps
  listening during it and Ctrl-C aborts; then the sequence continues.
- Limits: `--max-duration` (default 600 s, at most 600 s) bounds `--duration` and the transmit loop; `--long-run` allows up to 7200 s for
  an unattended run (the typed confirmation names the duration). A heartbeat line (time, bursts sent, mode, power) goes into the log
  every 60 s. Ctrl-C and SIGTERM (`kill <pid>`) stop cleanly.
- Ladder scan (frame v1): `--payload-mode ladder` sends `--bursts-per-mode` (default 10) bursts of each of the 11 modes, QPSK 1/2 to
  64-QAM 5/6, at each of `--ladder-rates` (default the `--payload-rate`, 28300 for the ladder) in turn, repeating; payload default
  250 bytes; the counter keeps counting. The receiver reads mode and rate from every header. `sounder.loopback` has the same options.
- Sequence: confirmation (`--yes` skips), listen-before-talk (only with `--lbt`), Lime opened and muted, switch to antenna, configure, transmit,
  mute, Lime closed, switch back to `term`; also on errors, Ctrl-C and SIGTERM.
- Log: one JSON line per on-air run (also refused ones) in `logs/onair.jsonl` (`--log`): UTC start/stop, frequency, callsign,
  modulation, power target, gain, digital level, LBT result (device, setting_key, gain_elements, noise_dbm_34k, margin_db, threshold_dbm,
  limit_dbm, calibration_file, calibration_measured, uncalibrated_override; manual: manual_text, manual_confirmed_utc, manual_wait_s,
  waited_s), duration, frames, switch states, status. Plus the usual SigMF metadata.

Analysis and simulation scripts use all cores through `modem.parallel` (`--jobs`, `MODEM_JOBS`); while this tool transmits from the same PC,
run them with `MODEM_JOBS` = cores - 2 (a starved transmit thread gives USB underruns, i.e. gaps in the on-air signal).

## Tests

```
python3 -m pytest tests/
```
