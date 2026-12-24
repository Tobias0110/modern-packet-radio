# Field results 2026-10-26 and what they mean (planning assistant; numbers from `docs/test-plan.md` sections "Field data 2026-10-26" and "Task 0025")

> **Power note (task 0043, 2026-10-31):** the TX powers of these runs ("-10 dBm", "0 dBm") came from the operating table of 2026-10-15, which assumed the loss of switch RF3 equal to RF2 (1.32 dB, never measured). The real power at the antenna port is therefore unknown by about that amount; the SNR of every burst is measured, so the conclusions hold. The direct chain without the switch (measured 2026-10-31 at 144.880 MHz) gives 2.7-3.7 dB more at the same gain than the old table's antenna column, of which 1.32 dB is the assumed switch loss; the rest is not separable from day-to-day and frequency differences of the Lime.

## Headline numbers (line of sight, owner's station: X510 at 10 m, NR-770HSP on the car roof, RTL-SDR tuner 49.6 with ferrite)
| Site | TX port | SNR (34 kHz) | Result |
|---|---|---|---|
| Site A, engine off | -10 dBm (100 uW) | 14.3-15.4 dB | **16-QAM 5/6 at 28.3 k, 32.7 kbps, PER 0** on all three runs |
| Site B (10-25, engine idling) | 0 dBm (1 mW) | 9.4 dB | 16-QAM 1/2, 24.4 kbps; 26.2 kbps with the blanker (offline) |
| Site C, engine off | 0 dBm (1 mW) | 0.6-1.5 dB | **header decoded in 99-100 % of the bursts; best QPSK 1/2 at 14.15 k, 10.4 kbps** |
Weather made no difference: Site A in sunshine has the same loss as in the rain (within 1 dB).

## What we learned
1. **The engine was the cause of the unexplained PER at the stationary sites.** With the engine off the detector counts 0.00-0.02 impulses per second (idling: 4.7 per second) and there is no payload failure that AWGN does not predict (0 of 2876 bursts). The ignition is the only source found; the 24th's noise at the garden stays unexplained (LED lights, no ferrite).
2. **Impulse blanker (ADR 0022):** blank + erase plus the in-channel retry recovers 254 bursts (the full-band 250 kS/s prototype: 252) at the device rate of 226.4 kS/s, using one side band of 12.5 kHz (owner's rule: no higher sample rate). No false alarm on any recording without the car, including the own signal at 39 dB and neighbouring modems, FM, AFSK and CW in simulation. Decision for the owner: accept ADR 0022 (recommended).
3. **Range of the present TX (Lime, at most 0 dBm) with this antenna pair**, base mode threshold -2.2 dB, noise -113 dBm in 34 kHz, line of sight: the range figures of the original report are not published, because they were derived from the site distances. Beyond line of sight the loss is 25-30 dB above free space. D3 (longest base-mode distance) is therefore a question of TX power, not of the receiver; the PA decision (priorities) is what moves it.
4. **A strong signal 80 kHz above the channel (about 144.96 MHz), 0.7 s long, appeared twice** (Site A idle2 at 9.6-10.3 s, Site C off3 at 168.7-169.5 s). Its spread products cover the whole receiver band and cost 6-7 bursts although our signal was present. The blanker ignores it. It is most likely overload of the 8-bit dongle by a strong transmitter nearby (not an impulse); software cannot remove products generated in the ADC.
5. **Selectivity:** in the simulation of task 0025 a CW carrier 30 kHz from the channel at +30 dB, or FM/AFSK 25 kHz away at +20 dB, make the wanted signal at threshold + 3 dB undecodable with or without the blanker. A strong station on the neighbouring 2 m channel (FM repeater, voice) is common, so the receiver's rejection of strong signals just outside the channel has to be measured and, if needed, improved (task 0027). The 12.5 kHz and 25 kHz FM cases are co-channel-like, the CW at 30 kHz is not.

## Decisions and next steps
* **ADR 0022 accepted by the owner on 2026-10-27**; Claude Code does task 0026 (blanker and retry in the field tools, specification for the C++ chat).
* **Task 0027** (no hardware): adjacent-channel selectivity of `rx_v1` and, if needed, a channel-select filter at the existing rate.
* **Field, when convenient:** (a) Site B at -10 dBm with the engine off: base mode at SNR about -1 dB, the 100 uW headline of D3; (b) one or two further line-of-sight sites at -10 dBm to see where QPSK 1/2 at 7.075 k stops; line of sight is confirmed beforehand with the owner's map planning tool; (c) when the strong 144.96 MHz signal is seen again, look at it in gqrx (what is it, how often) and note the gain: the cure is a lower gain or a band-pass in front of the dongle.
* **PA:** documents of the amplifier and its filter (`docs/documents-needed.md`) before any PA work; the table above shows what +10 dB buys.
