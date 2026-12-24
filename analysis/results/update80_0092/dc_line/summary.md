| receiver | condition | DC removal | QPSK 1/2 | 64-QAM 5/6 |
|---|---|---|---|---|
| C++ (modem_server, V3b on) | no line, DC removal OFF (the old receiver) against ON | off | <0.05 (-0.05..0.05) | <0.05 (-0.05..0.10) |
| C++ (modem_server, V3b on) | static line -54.6 dBFS | off | no 10 % point: PER 100 % at +12 dB above the no-line threshold | no 10 % point: PER 100 % at +12 dB above the no-line threshold |
| C++ (modem_server, V3b on) | static line -54.6 dBFS | on | <0.05 (-0.05..0.05) | <0.05 (-0.05..0.05) |
| C++ (modem_server, V3b on) | measured line of Ct (-54.8 dBFS, its wander) | on | 0.20 (0.15..0.25) | 0.15 (0.10..0.20) |
| C++ (modem_server, V3b on) | measured line of C, -50.7 dBFS (wander) | on | no 10 % point: PER 45 % at +12 dB above the no-line threshold | 4.45 (4.35..4.55) |
| Python (rx_v1) | no line, DC removal OFF (the old receiver) against ON | off | <0.05 (-0.05..0.05) | <0.05 (-0.05..0.05) |
| Python (rx_v1) | static line -54.6 dBFS | on | <0.05 (-0.05..0.05) | <0.05 (-0.05..0.05) |
| Python (rx_v1) | measured line of Ct (-54.8 dBFS, its wander) | on | 0.20 (0.15..0.25) | 0.15 (0.10..0.20) |
| Python (rx_v1) | measured line of C, -50.7 dBFS (wander) | on | no 10 % point: PER 32 % at +12 dB above the no-line threshold | 4.55 (4.45..4.65) |
