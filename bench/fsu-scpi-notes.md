# FSU SCPI notes (checked against the FSU Operating Manual 1313.9646.12-02, chapter 6, firmware 4.71SP5 or higher)

Remote access over LAN uses VXI-11 (and RSIB); the PyVISA resource `TCPIP::<ip>::INSTR` in a reference script (not published) works on the project owner's instrument.

## Frequency counter (marker 1 only)
`INIT:CONT OFF` (single sweep), `CALC:MARK ON`, `CALC:MARK:COUN ON`, `INIT;*WAI`, then `CALC:MARK:COUN:FREQ?`.
Counter resolution: `CALC:MARK:COUN:RES` 0.1 / 1 / 10 / 100 / 1000 / 10000 Hz. A complete sweep after switching the counter on is required.

## Channel power, adjacent-channel power, occupied bandwidth
- Select and switch on: `CALC:MARK:FUNC:POW:SEL ACP | CPOW | MCAC | OBAN (OBW) | CN | CN0`
- Query: `CALC:MARK:FUNC:POW:RES? ACP | AOBW | CPOW | MCAC | OBAN | OBW | CN | CN0`. ACP result order: transmission channel, lower adjacent, upper adjacent, then lower/upper alternate channels.
- Channel bandwidths and spacings are configured in the `SENS:POW:ACH` subsystem (`ACP` number of adjacent channel pairs 0-12, `BWID[:CHAN]`, `BWID:ACH`, `BWID:ALT<n>`: 100 Hz to 1000 MHz, `MODE ABS|REL`, spacing commands).
- Occupied bandwidth percentage: `SENS:POW:BWID 10 ... 99.9PCT` (use 99PCT).
- Results are valid only after a complete sweep in single-sweep mode: `INIT:CONT OFF`, `INIT;*WAI`, then query.
- OBW is measured on the trace on which marker 1 sits; channel/ACP power uses the trace set with `SENS:POW:TRAC 1|2|3`.

## Reference oscillator
`SENS:ROSC:SOUR INT | EXT | EAUT`, `SENS:ROSC:EXT:FREQ 1MHz ... 20MHz`, `SENS:ROSC:EXT:PLL NORM | WIDE`. The project owner confirms a 1-20 MHz reference input connector on the rear panel.

## Input and protection
`INP:ATT 0 ... 75 dB`, `INP:ATT:AUTO`, `INP:ATT:PROT:RES` (reconnects the RF input to the mixer after the overload protection has tripped), `INP:GAIN:STAT ON|OFF` (preamplifier with FSU-B25).
The status register reports RF overload, IF overload and an "overload trace" bit when MAXHOLD/AVERAGE traces were affected by an overload during a sweep.
The maximum permissible RF input level is not given in the manual text that was searched; take it from the instrument's input label and the data sheet before connecting anything, and always use attenuators.

## Gated sweep, trace averaging, noise correction (task 0031, manual chapter 6 and the instrument's error queue, 2026-10-28)
- Power averaging of the trace: `SENS:AVER:TYPE LIN` (VIDeo = logarithmic, the *RST default), `DISP:TRAC1:MODE AVER`, `SWE:COUN n`.
- Gated sweep on bursts with the IF-power detector: set `TRIG:SOUR IFP` **first** (otherwise every `SWE:EGAT...` command answers -221
  "Settings conflict"), then `TRIG:LEV:IFP <dBm>` (level at the RF input; the detector range is -50 to -10 dBm at the mixer, i.e. input level
  minus the RF attenuation), `SWE:EGAT:SOUR IFP`, `SWE:EGAT:TYPE EDGE`, `SWE:EGAT:POL POS`, `SWE:EGAT:HOLD 2ms` (delay), `SWE:EGAT:LENG 8ms`,
  `SWE:EGAT ON`; afterwards `SWE:EGAT OFF`, `TRIG:SOUR IMM`.
- ACP with 34 kHz channels: `CALC:MARK:FUNC:POW:SEL ACP`, `SENS:POW:ACH:ACP 3`, `SENS:POW:ACH:BWID:CHAN|ACH|ALT1|ALT2 34kHz`,
  `SENS:POW:ACH:SPAC 40kHz`, `SENS:POW:ACH:SPAC:ALT1 80kHz`, `SENS:POW:ACH:SPAC:ALT2 120kHz`, `SENS:POW:ACH:MODE REL`,
  `CALC:MARK:FUNC:POW:RES? ACP`. `SENS:POW:TRAC` is refused while ACP is active. **`SENS:POW:ACH:PRES:RLEV` sets the reference level and
  the RF attenuation automatically (it went to 5 dB without signal): do not use it with the Lime connected.**
- Noise correction `SENS:POW:NCOR ON` runs a reference measurement of the instrument noise first; with 50 averages it takes longer than a
  30 s VISA timeout, and the instrument then needs a device clear (`inst.clear()`) before it answers again. Use a long timeout for this command.
- Options of the project's FSU (`*OPT?`): B10, B16, B25.
