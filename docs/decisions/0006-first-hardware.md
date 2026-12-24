# 0006 First on-air hardware: LimeSDR Mini v2 TX, RTL-SDR RX
Status: accepted, 2026-10-12 (supersedes the earlier idea of using a modified Pluto as TX)

## Context
LimeSDR Mini v2 covers 10 MHz - 2.6 GHz (non-continuous coverage, vendor documentation; an earlier note of 3.5 GHz was wrong), max TX about 10 dBm, reference clock in/out, absolute maximum RX input +10 dBm. The Pluto needs an out-of-spec firmware change
(AD9364 attribute hack) for 144 MHz and may show degraded performance there. The project owner prefers to avoid fixing unplanned problems at the start.

## Decision
- TX: LimeSDR Mini v2. RX for one-way sounding: RTL-SDR. Lab instrument: Rohde & Schwarz analyzer (20 Hz - 26 GHz, Ethernet).
- 2 m first; 70 cm later. Pluto is optional later (second station), after verifying it at 145 MHz with the analyzer.
- Two-way tests (announce/data/ACK) need a second TX-capable radio.

## Open items
Low-band TX path and output power of the Mini v2 at 145 MHz, reference-clock use with the analyzer, software stack (LimeSuite / LimeSuiteNG / SoapySDR): to be checked in task 0001/0003.

## Addendum 2026-10-12 (equipment details supplied by the project owner)
- Analyzer: R&S FSU26 with LAN option (see `docs/hardware/README.md`). A working SCPI script is in a reference script (not published).
- RX: generic RTL-SDR (probably 20 ppm crystal, so carrier offsets of up to about 3 kHz at 145 MHz) for the first tests; a HackRF clone with TCXO is available as better-clocked RX
  and, being half-duplex TX/RX capable, as a candidate second station for two-way tests. Both radios' frequency errors are to be measured against the FSU first (task 0003).
- Stack: SoapySDR with the `lime` driver finds the LimeSDR Mini on Ubuntu 24.04.
- Stationary tests first; moving tests wait for a GPS logger that is not yet available.
