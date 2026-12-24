# 0003 Rate adaptation: fixed base mode, announce / data / ACK, one demodulator
Status: accepted, 2026-10-12

## Context
AX.25 has no automatic modulation change. The proposal of two simultaneous demodulators (fixed control mode + negotiated fast mode) was assessed:
all stations share one half-duplex channel, so a second demodulator rarely hears anything useful during a fast burst.
What the receiver needs is to know the format of the next burst.

## Decision
- All stations idle in a fixed base mode (robust 4-QAM). Beacons, UI frames, connection requests, announcements and ACKs always use it.
- Unicast bursts: a short announce burst (base mode) names destination, mode and length; the data burst follows in the chosen mode;
  everyone returns to base mode afterwards (timeout as safety); ACK in base mode carries link quality (EVM/SNR).
- The sender chooses the mode from reported quality and observed PER. No session state.
- Rate adaptation sits in a thin MAC below AX.25; AGW clients see a normal link.

## Consequences
Overhead per exchange about 10-15 ms (estimate), efficiency about 75-85 % for 1 kB bursts. Several frames are aggregated per burst.
A software receiver may still run several demodulators in parallel later if useful.
