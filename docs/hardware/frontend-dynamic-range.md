# Front-end dynamic range of the final receiver (planning note, 2026-10-28; checked by task 0030 on 2026-10-28, see the end)

## Why
On 2026-10-26 a classic 1200 baud packet repeater at 144.962 MHz (line of sight, owner) clipped the 8-bit RTL-SDR at about -62 dBm for 0.7 s: 50 % of the samples at full scale, the in-channel power rose by 15 dB, 6-7 bursts were lost although our signal was present (task 0027, `analysis/results/field_20261026/overload_event.json`). Strong stations in the 2 m data segment are a fact of life, so the final hardware needs a dynamic range or a gain control that survives them (owner, 2026-10-28).

## Numbers (estimates)
Wanted signals reach down to -115 dBm in 34 kHz (base mode at 6 km and more). Strong neighbours in the same band: a 25-50 W repeater or digipeater in line of sight at 1-5 km gives -50 to -25 dBm at our antenna (free space 75.7 dB at 1 km; antenna gains add). Spread: 65 to 90 dB.
Quantisation noise of an N-bit ADC at full scale FS, 226.4 kS/s complex, in 34 kHz: Nq = FS - (6.02 N + 1.76) - 5.2 dB (ideal ADC; a real one has 1-2 bits less):
| Level that fills the ADC (the blocker or the gain setting) | 8 bit | 10 bit | 12 bit | 14 bit |
|---|---|---|---|---|
| -62 dBm (RTL-SDR at TUNER 49.6) | -117 | -129 | -141 | -153 |
| -50 dBm | -105 | -117 | -129 | -141 |
| -40 dBm | -95 | -107 | -119 | -131 |
| -30 dBm | -85 | -97 | -109 | -121 |
(dBm in 34 kHz). **Corrected by task 0030 (see the end): the two bold claims below are 10-15 dB optimistic.** A wanted signal at -110 dBm needs the quantisation noise at least 6-10 dB below it: **12 bits survive a blocker of -40 dBm without gain reduction, 14 bits one of -30 dBm; 8 bits (the RTL-SDR) survive nothing above about -62 dBm** (and with the gain turned down for a blocker the dongle's own noise rises, as seen).
Consequences for the hardware (to be verified against real parts and by task 0030):
1. ADC of at least 12 bits (effective number of bits 10.5 or better), not 8 bits.
2. A software-controlled gain stage or step attenuator in front of the ADC with a fast attack (the modem counts samples at full scale per block and lowers the gain within about 1 ms), a threshold close to full scale (the AGC acts only when a blocker comes within about 6-10 dB of clipping) and a slow release; a classic analog AGC that follows the total power would lower our weak signal with every strong neighbour and is not wanted.
3. A 2 m band-pass in front of the LNA (144-146 MHz) to remove other bands; it does not help against a signal 80 kHz away (as on 2026-10-26).
4. A narrow channel filter before the ADC (crystal/ceramic at an IF) would solve it classically but needs a superheterodyne front end; with a 12-bit ADC it should not be necessary.
5. In the receiver: count clipped samples per burst, flag overloaded bursts, treat them as erased and keep them out of the PER statistics (task 0030).

## Result of task 0030 (Claude Code, 2026-10-28; simulation, `sim/frontend_sim.py`, details in `docs/test-plan.md`, section "Task 0030")
Model: thermal noise of the RTL-SDR's NF (12.2 dB, -116.5 dBm in 34 kHz); the wanted burst at the receiver's real threshold + 3 dB (base mode -117 dBm, 16-QAM 3/4 -102 dBm, 64-QAM 3/4 -96.5 dBm); one blocker at 25-80 kHz; an ideal N-bit ADC at the processing rate 226.4 kS/s (plus variants with 1.5 bits less); channel filter (ADR 0023) and `rx_v1`. "Bits" below are **bits in the 226.4 kHz channel**: an ADC sampling at fs_adc with ideal decimation counts 0.5 log2(fs_adc / 226.4 kHz) bits more (2 MS/s: +1.6, 28.8 MS/s: +3.5). The RTL-SDR behaves like 8.9 bits with full scale at -64 dBm (TUNER 49.6), fitted to its measured noise against tuner gain.

**Corrections of the table above** (noise-figure loss of the ADC kept at 0.4 dB, so the base mode keeps its sensitivity):
* 12 bits survive -55 dBm with a fixed gain and -45 dBm with an ideal AGC (not -40 dBm without gain reduction).
* 14 bits survive -40 dBm with a fixed gain and -30 dBm with an ideal AGC (not -30 dBm fixed).
* The cause: the table sets the gain for a -110 dBm wanted signal, while the base mode works down to -117 dBm.
* 8 bits at the channel rate survive about -80 dBm. The dongle (8.9 bits effective, full scale at -64 dBm) loses bursts at -62 dBm in the simulation, as it did on 2026-10-26.

**A fast AGC as specified (threshold -6 dBFS, attack 1 ms, release 100 ms) does not reach the ideal AGC.**
* Its first step after clipping (12 dB), plus the margin below the threshold, leaves the ADC 6-9 dB lower than needed.
* With 12 bits a -40 dBm AFSK blocker then costs 19-33 % of the bursts while it is present (7-17 % with a -1 dBFS threshold). With 14 bits the AGC never acts up to -40 dBm.

**Requirements for the hardware** (evidence for the owner; no part selection):
1. **ADC resolution:** at least **14 effective bits in the 226.4 kHz channel** for blockers up to -40 dBm without losses and without relying on the AGC.
   * At 2 MS/s that is an ADC with about 12.4 ENOB; at 28.8 MS/s about 10.5 ENOB, with a decimation filter that does not alias the blocker.
   * 12 bits in the channel are enough up to -55 / -50 dBm.
2. **Gain control:** software-controlled, in front of the ADC, as protection above the ADC's range (blockers above -40 dBm).
   * **Range:** about 20 dB with 14 bits in the channel (for blockers up to -20 dBm); 33 dB with 12 bits.
   * **Speed:** attack within 1 ms.
   * **Step size:** fine steps (3 dB or less) or an RSSI that measures the overload, so that it lands within about 3 dB of full scale instead of 9 dB below it.
   * **Threshold:** close to full scale.
   * **Release:** slow (100 ms).
   * **Known steps:** the modem must know each step (digital compensation); an unknown error of 0.5 dB / 3 deg per step was tolerated in the simulation.
   * A total-power AGC is not wanted, as stated above.
3. **Filters:** a 2 m band-pass (144-146 MHz) against other bands. It does not help against a station 80 kHz away (as on 2026-10-26). A narrow IF filter is not needed with 14 bits in the channel.
4. **Not a front-end matter:** a v1 neighbour at 80 kHz and -40 dBm costs 25-44 % even with 14 bits. That is its own transmit skirt (TX spectrum mask, open since task 0027). FM / AFSK stations 25-30 kHz away are limited by their own spectrum and the channel filter (task 0027 / 0029).
5. **Receiver:** the overload flag (task 0030 item 1) counts clipped samples per burst and keeps overloaded bursts out of the PER statistics. The final modem should feed the same count to the gain control.
