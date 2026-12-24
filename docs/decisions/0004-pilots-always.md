# 0004 Pilot symbols always included
Status: accepted, 2026-10-12

## Context
Every coherent mode needs channel tracking for moving stations. Simulation: preamble-only reference gives a channel-estimation SIR ceiling
of 5 dB at 100 km/h (2 m, 16 ms packet); one pilot per 72 symbols gives about 52 dB.

## Decision
Pilots are always present at a fixed spacing (start with 1 per 16-32 symbols; tune with measurements). No "pilot-less" mode in v0.

## Consequences
1.4-6 % overhead. Simpler receiver design. Density may be lowered later for fixed links.
