# Weak-signal PER with the chip TX state (task 0091 L.2)

Level axis: absolute level: Lime stream dBFS (RMS while on) + Lime gain above the minimum; j1_dbm = axis + -89.68

## Threshold change (absolute level where PER crosses 10 %, dB; a positive change = the receiver needs more signal)

| mode | receiver | state | threshold (abs dBFS) | at J1 (dBm) | sd | status | change vs A (dB) | sd | note |
|---|---|---|---|---|---|---|---|---|---|
| qpsk | cpp | A | -15.50 | -105.2 | - | above_range | - | - |  |
| qpsk | cpp | Bt | -15.50 | -105.2 | - | above_range | +0.00 | - | bound: A above_range, other above_range |
| qpsk | py | A | -15.50 | -105.2 | - | above_range | - | - |  |
| qpsk | py | Bt | -15.50 | -105.2 | - | above_range | +0.00 | - | bound: A above_range, other above_range |

## qpsk: PER per absolute level

| level (abs dBFS) | J1 (dBm) | RX (dBFS, A; * = estimated) | A sent / PER cpp [Wilson] | Bt sent / PER cpp [Wilson] |
|---|---|---|---|---|
| -26.50 | -116.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -25.50 | -115.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -24.50 | -114.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -23.50 | -113.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -22.50 | -112.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -21.50 | -111.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -20.50 | -110.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -19.50 | -109.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -18.50 | -108.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -17.50 | -107.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -16.50 | -106.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |
| -15.50 | -105.2 | - | 228 / 1.000 [0.983, 1.000] | 228 / 1.000 [0.983, 1.000] |

captures: A 38 (38 unaligned; runs LAq92), Bt 38 (38 unaligned; runs LAq92)
