# Weak-signal PER with the chip TX state (task 0091 L.2)

Level axis: absolute level: Lime stream dBFS (RMS while on) + Lime gain above the minimum; j1_dbm = axis + -89.68

## Threshold change (absolute level where PER crosses 10 %, dB; a positive change = the receiver needs more signal)

| mode | receiver | state | threshold (abs dBFS) | at J1 (dBm) | sd | status | change vs A (dB) | sd | note |
|---|---|---|---|---|---|---|---|---|---|
| qam64 | cpp | B | 16.50 | -73.2 | - | above_range | - | - |  |
| qam64 | cpp | C | 16.50 | -73.2 | - | above_range | - | - |  |
| qam64 | py | B | 16.50 | -73.2 | - | above_range | - | - |  |
| qam64 | py | C | 16.50 | -73.2 | - | above_range | - | - |  |

## qam64: PER per absolute level

| level (abs dBFS) | J1 (dBm) | RX (dBFS, A; * = estimated) | B sent / PER cpp [Wilson] | C sent / PER cpp [Wilson] |
|---|---|---|---|---|
| 5.50 | -84.2 | - | 210 / 1.000 [0.982, 1.000] | 210 / 1.000 [0.982, 1.000] |
| 6.50 | -83.2 | - | 209 / 1.000 [0.982, 1.000] | 212 / 1.000 [0.982, 1.000] |
| 7.50 | -82.2 | - | 210 / 1.000 [0.982, 1.000] | 214 / 1.000 [0.982, 1.000] |
| 8.50 | -81.2 | - | 212 / 1.000 [0.982, 1.000] | 214 / 1.000 [0.982, 1.000] |
| 9.50 | -80.2 | - | 214 / 1.000 [0.982, 1.000] | 215 / 1.000 [0.982, 1.000] |
| 10.50 | -79.2 | - | 214 / 1.000 [0.982, 1.000] | 214 / 1.000 [0.982, 1.000] |
| 11.50 | -78.2 | - | 215 / 1.000 [0.982, 1.000] | 214 / 1.000 [0.982, 1.000] |
| 12.50 | -77.2 | - | 214 / 1.000 [0.982, 1.000] | 214 / 1.000 [0.982, 1.000] |
| 13.50 | -76.2 | - | 214 / 1.000 [0.982, 1.000] | 212 / 1.000 [0.982, 1.000] |
| 14.50 | -75.2 | - | 215 / 0.963 [0.928, 0.981] | 211 / 0.896 [0.847, 0.930] |
| 15.50 | -74.2 | - | 212 / 0.769 [0.708, 0.821] | 210 / 0.619 [0.552, 0.682] |
| 16.50 | -73.2 | - | 212 / 0.349 [0.288, 0.415] | 210 / 0.262 [0.207, 0.325] |

captures: B 22 (0 unaligned; runs HB6492), C 22 (0 unaligned; runs HB6492)
