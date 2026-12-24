# 0011 Lime TX: stored LO correction instead of chip calibration; output filter before any antenna
Status: accepted (with amendments below), 2026-10-14; proposed 2026-10-13 (bench results of task 0003, details in `docs/test-plan.md`)

## Context
Measured on the FSU26 at 144.925 MHz: uncorrected LO leakage of the LimeSDR Mini v2 is -12.6 dBc. The driver's DC/IQ calibration runs at every
stream start, fails below gain 32 and scatters between -6 and -48 dBc above; a one-time `CALIBRATE_TX` at gain 40 gives about -40 dBc but emits
a carrier for 0.4 s and cannot run with the output disconnected. The mixer's odd LO harmonics carry copies of the signal at 3 f_LO (-10.7 dBc)
and 5 f_LO (-15 dBc).

## Decision
- Default TX correction is a stored DC offset per board, frequency and gain range, nulled against the analyzer (`bench/rs_measure.py --steps dcnull`,
  `bench/lime_tx_correction.json`); the driver's automatic calibration is skipped (`skipCal`). Result: LO -39 to -60 dBc, no calibration emission.
  The modes `driver`, `explicit` and `off` stay available for comparison.
- The Lime TX output goes to an antenna only through a 2 m low-pass or band-pass filter with at least about 50 dB rejection at 435 MHz (and at
  725 MHz), verified with the FSU first. Until then all Lime transmissions stay conducted.

## Consequences
`dcnull` has to be repeated for another board, another frequency (more than 1 MHz away) or a new LimeSuite version. The 0.6 short-range on-air
check (test plan) waits for a measured filter. The IQ image (-41 dBc in `stored` mode) is uncorrected; an IQ-balance null can be added the same way.

## Amendments (project owner review, 2026-10-14)
- Filter requirement covers all odd LO harmonic copies (3 f_LO at 434.8 MHz, 5 f_LO at 724.7 MHz, and 7 f_LO), not only 435 MHz. The same applies after any PA: the PA stage needs its own low-pass with enough harmonic rejection (limit to be taken from the regulations, see `docs/documents-needed.md`).
- The filters are characterised on the bench with the Lime as stepped CW source and the FSU as receiver (task 0005); no datasheet is available and the FSU has no tracking generator option.
- TX gating: a configured Lime keeps emitting its LO at the output (-50 to -64 dBm at minimum gain, about -17 dBm at operating gain). In the final modem the TX output must be gated between bursts (antenna `NONE` or an external RF switch / PA enable), otherwise the carrier disturbs the receive periods of every station.
- Measured TX quality is sufficient for 64-QAM: image -41 dBc and LO -39 to -60 dBc give a transmitter SINR ceiling of about 37 dB against the 21-24 dB needed. The 20-40 kHz adjacent-channel pedestal (-51 to -54 dBc) is our own pulse shaping (digital waveform: -53.8 dBc); a longer RRC span would lower it if wanted.

## Amendment 2 (2026-10-14): requirements taken from ETSI EN 301 783
The filter requirement is derived from the emission limits of ETSI EN 301 783 V2.1.1 (details in `docs/regulation/etsi-en-301-783.md`): legal minimum for low-power tests about 8.3 dB at 434.8 MHz (target at least 30 dB), at least 60 dB total for the final 25 W system, and stand-by emission at the antenna port at most -57 dBm (so the TX output must be gated with at least 40 dB isolation in the final modem). The earlier "about 50 dB" figure was a conservative assumption, not a limit.
