# Weak-signal PER with the chip TX state (task 0091 L.2)

Level axis: absolute level: Lime stream dBFS (RMS while on) + Lime gain above the minimum; j1_dbm = axis + -89.68

## Threshold change (absolute level where PER crosses 10 %, dB; a positive change = the receiver needs more signal)

| mode | receiver | state | threshold (abs dBFS) | at J1 (dBm) | sd | status | change vs A (dB) | sd | note |
|---|---|---|---|---|---|---|---|---|---|
| qpsk | cpp | B | 0.50 | -89.2 | - | above_range | - | - |  |
| qpsk | cpp | C | 0.50 | -89.2 | 0.02 | above_range | - | - |  |
| qpsk | py | B | -0.06 | -89.7 | 0.20 | ok | - | - |  |
| qpsk | py | C | 0.07 | -89.6 | 0.11 | ok | - | - |  |

## qpsk: PER per absolute level

| level (abs dBFS) | J1 (dBm) | RX (dBFS, A; * = estimated) | B sent / PER cpp [Wilson] | C sent / PER cpp [Wilson] |
|---|---|---|---|---|
| -10.50 | -100.2 | - | 215 / 1.000 [0.982, 1.000] | 212 / 1.000 [0.982, 1.000] |
| -9.50 | -99.2 | - | 215 / 1.000 [0.982, 1.000] | 213 / 1.000 [0.982, 1.000] |
| -8.50 | -98.2 | - | 212 / 1.000 [0.982, 1.000] | 211 / 1.000 [0.982, 1.000] |
| -7.50 | -97.2 | - | 212 / 1.000 [0.982, 1.000] | 207 / 1.000 [0.982, 1.000] |
| -6.50 | -96.2 | - | 212 / 1.000 [0.982, 1.000] | 209 / 1.000 [0.982, 1.000] |
| -5.50 | -95.2 | - | 208 / 1.000 [0.982, 1.000] | 211 / 1.000 [0.982, 1.000] |
| -4.50 | -94.2 | - | 208 / 1.000 [0.982, 1.000] | 209 / 1.000 [0.982, 1.000] |
| -3.50 | -93.2 | - | 210 / 1.000 [0.982, 1.000] | 213 / 0.995 [0.974, 0.999] |
| -2.50 | -92.2 | - | 210 / 0.924 [0.880, 0.953] | 215 / 0.837 [0.782, 0.881] |
| -1.50 | -91.2 | - | 213 / 0.685 [0.620, 0.744] | 214 / 0.528 [0.461, 0.594] |
| -0.50 | -90.2 | - | 216 / 0.477 [0.411, 0.543] | 216 / 0.301 [0.244, 0.365] |
| 0.50 | -89.2 | - | 215 / 0.298 [0.241, 0.362] | 216 / 0.139 [0.099, 0.191] |

captures: B 38 (0 unaligned; runs HBq92), C 38 (0 unaligned; runs HBq92)
