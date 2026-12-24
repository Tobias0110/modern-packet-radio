# Weak-signal PER with the chip TX state (task 0091 L.2)

Level axis: absolute level: Lime stream dBFS (RMS while on) + Lime gain above the minimum; j1_dbm = axis + -89.68

## Threshold change (absolute level where PER crosses 10 %, dB; a positive change = the receiver needs more signal)

| mode | receiver | state | threshold (abs dBFS) | at J1 (dBm) | sd | status | change vs A (dB) | sd | note |
|---|---|---|---|---|---|---|---|---|---|
| qam64 | cpp | A | 1.50 | -88.2 | - | above_range | - | - |  |
| qam64 | cpp | Bt | 1.50 | -88.2 | - | above_range | +0.00 | - | bound: A above_range, other above_range |
| qam64 | py | A | 1.50 | -88.2 | - | above_range | - | - |  |
| qam64 | py | Bt | 1.50 | -88.2 | - | above_range | +0.00 | - | bound: A above_range, other above_range |

## qam64: PER per absolute level

| level (abs dBFS) | J1 (dBm) | RX (dBFS, A; * = estimated) | A sent / PER cpp [Wilson] | Bt sent / PER cpp [Wilson] |
|---|---|---|---|---|
| -9.50 | -99.2 | -68.6 | 214 / 1.000 [0.982, 1.000] | 215 / 1.000 [0.982, 1.000] |
| -8.50 | -98.2 | -67.6 | 214 / 1.000 [0.982, 1.000] | 215 / 1.000 [0.982, 1.000] |
| -7.50 | -97.2 | -66.6 | 216 / 1.000 [0.983, 1.000] | 214 / 1.000 [0.982, 1.000] |
| -6.50 | -96.2 | -65.6 | 214 / 1.000 [0.982, 1.000] | 213 / 1.000 [0.982, 1.000] |
| -5.50 | -95.2 | -64.6 | 214 / 1.000 [0.982, 1.000] | 215 / 1.000 [0.982, 1.000] |
| -4.50 | -94.2 | -63.6 | 215 / 1.000 [0.982, 1.000] | 214 / 1.000 [0.982, 1.000] |
| -3.50 | -93.2 | -62.6 | 215 / 1.000 [0.982, 1.000] | 215 / 1.000 [0.982, 1.000] |
| -2.50 | -92.2 | -61.6 | 215 / 1.000 [0.982, 1.000] | 215 / 1.000 [0.982, 1.000] |
| -1.50 | -91.2 | -60.6 | 218 / 1.000 [0.983, 1.000] | 214 / 1.000 [0.982, 1.000] |
| -0.50 | -90.2 | -59.6 | 216 / 1.000 [0.983, 1.000] | 215 / 1.000 [0.982, 1.000] |
| 0.50 | -89.2 | -58.6 | 215 / 1.000 [0.982, 1.000] | 215 / 1.000 [0.982, 1.000] |
| 1.50 | -88.2 | -57.6 | 216 / 1.000 [0.983, 1.000] | 215 / 1.000 [0.982, 1.000] |

captures: A 22 (10 unaligned; runs LA6492), Bt 22 (6 unaligned; runs LA6492)
