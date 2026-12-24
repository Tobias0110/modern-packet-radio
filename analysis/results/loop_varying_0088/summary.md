<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0088 B.3: scan 10 ms / 1024 blocks against 100 ms / 4096 with a time-varying channel

Made by `analysis/loop_varying_0088.py`. Paired over 8 seeds (policy auto, the same channel realisation for both scan variants): the difference of the delivered rate in kbit/s (10 / 1024 minus 100 / 4096; a transfer that hit max_s = 900 s counts with its confirmed bytes). 'capped': transfers of the pair set that hit max_s. 'base' / 'fast': median rate of each variant.

| channel | scenario | Es/N0 dB | size B | median | mean | range | negative | capped | base | fast |
|---|---|---|---|---|---|---|---|---|---|---|
| per attempt (task 0087, code 08d14ba) | ALPINE | 20 | 10000 | **+11.8** | +8.4 | -8.9 .. +18.1 | 2 / 8 | 0 | 27.1 | 36.3 |
| per attempt (task 0087, code 08d14ba) | ALPINE | 20 | 100000 | **+3.1** | +4.1 | -7.1 .. +20.0 | 4 / 8 | 0 | 36.5 | 44.9 |
| per attempt (task 0087, code 08d14ba) | ALPINE | 20 | 1000000 | **-3.9** | -3.5 | -8.0 .. +2.5 | 7 / 8 | 0 | 40.4 | 36.0 |
| per attempt (task 0087, code 08d14ba) | ALPINE | 30 | 10000 | **+12.8** | +11.6 | -4.7 .. +23.5 | 1 / 8 | 0 | 30.2 | 43.4 |
| per attempt (task 0087, code 08d14ba) | ALPINE | 30 | 100000 | **+4.5** | +4.3 | -8.9 .. +14.3 | 2 / 8 | 0 | 62.4 | 67.5 |
| per attempt (task 0087, code 08d14ba) | ALPINE | 30 | 1000000 | **-2.4** | -2.4 | -11.4 .. +5.4 | 7 / 8 | 0 | 64.8 | 62.1 |
| per attempt (task 0087, code 08d14ba) | STRESS | 25 | 10000 | **+10.2** | +9.0 | -8.5 .. +21.2 | 1 / 8 | 0 | 22.7 | 34.6 |
| per attempt (task 0087, code 08d14ba) | STRESS | 25 | 100000 | **+5.8** | +4.9 | -23.4 .. +24.6 | 2 / 8 | 0 | 35.0 | 40.6 |
| per attempt (task 0087, code 08d14ba) | STRESS | 25 | 1000000 | **-4.7** | -3.9 | -8.3 .. +2.0 | 6 / 8 | 0 | 34.9 | 32.2 |
| per attempt (task 0087, code 08d14ba) | STRESS | 35 | 10000 | **+11.7** | +11.8 | -6.1 .. +29.4 | 1 / 8 | 0 | 24.5 | 37.1 |
| per attempt (task 0087, code 08d14ba) | STRESS | 35 | 100000 | **+4.4** | +5.3 | -3.7 .. +20.9 | 2 / 8 | 0 | 40.5 | 42.4 |
| per attempt (task 0087, code 08d14ba) | STRESS | 35 | 1000000 | **-2.6** | -3.7 | -8.2 .. -0.4 | 8 / 8 | 0 | 42.1 | 38.9 |
| varying, fd 1 Hz, Rayleigh power fades | ALPINE | 20 | 10000 | **+2.4** | +1.5 | -4.8 .. +8.3 | 4 / 8 | 0 | 13.4 | 12.9 |
| varying, fd 1 Hz, Rayleigh power fades | ALPINE | 20 | 100000 | **-5.7** | -5.3 | -12.4 .. +2.6 | 7 / 8 | 0 | 13.9 | 6.7 |
| varying, fd 1 Hz, Rayleigh power fades | ALPINE | 20 | 1000000 | **-5.6** | -5.5 | -7.9 .. -1.9 | 8 / 8 | 7 | 13.0 | 7.0 |
| varying, fd 1 Hz, Rayleigh power fades | ALPINE | 30 | 10000 | **+4.1** | +7.3 | -10.9 .. +32.6 | 2 / 8 | 0 | 17.4 | 24.5 |
| varying, fd 1 Hz, Rayleigh power fades | ALPINE | 30 | 100000 | **-6.8** | -7.1 | -14.2 .. -1.6 | 8 / 8 | 0 | 15.6 | 10.0 |
| varying, fd 1 Hz, Rayleigh power fades | ALPINE | 30 | 1000000 | **-5.8** | -5.8 | -8.9 .. -3.8 | 8 / 8 | 5 | 14.6 | 8.5 |
| varying, fd 1 Hz, Rayleigh power fades | STRESS | 25 | 10000 | **+0.8** | +0.1 | -7.3 .. +9.0 | 3 / 8 | 0 | 6.9 | 6.9 |
| varying, fd 1 Hz, Rayleigh power fades | STRESS | 25 | 100000 | **-0.5** | -0.7 | -1.9 .. +0.2 | 7 / 8 | 0 | 5.8 | 5.2 |
| varying, fd 1 Hz, Rayleigh power fades | STRESS | 25 | 1000000 | **-1.5** | -1.5 | -2.0 .. -1.0 | 8 / 8 | 16 | 6.7 | 5.1 |
| varying, fd 1 Hz, Rayleigh power fades | STRESS | 35 | 10000 | **+6.6** | +3.9 | -8.9 .. +10.1 | 2 / 8 | 0 | 7.8 | 13.6 |
| varying, fd 1 Hz, Rayleigh power fades | STRESS | 35 | 100000 | **-0.4** | -0.6 | -2.4 .. +0.2 | 7 / 8 | 0 | 5.9 | 5.5 |
| varying, fd 1 Hz, Rayleigh power fades | STRESS | 35 | 1000000 | **-1.4** | -1.3 | -1.9 .. -0.5 | 8 / 8 | 16 | 6.6 | 5.2 |
| varying_norm, fd 1 Hz, power normalised | ALPINE | 20 | 10000 | **+6.0** | +5.9 | -6.7 .. +19.1 | 2 / 8 | 0 | 12.2 | 17.6 |
| varying_norm, fd 1 Hz, power normalised | ALPINE | 20 | 100000 | **-0.5** | -0.9 | -11.4 .. +7.2 | 4 / 8 | 0 | 14.1 | 12.3 |
| varying_norm, fd 1 Hz, power normalised | ALPINE | 20 | 1000000 | **-7.5** | -7.2 | -8.4 .. -5.0 | 8 / 8 | 6 | 14.5 | 7.5 |
| varying_norm, fd 1 Hz, power normalised | ALPINE | 30 | 10000 | **+8.2** | +8.7 | -3.7 .. +30.9 | 3 / 8 | 0 | 18.4 | 25.4 |
| varying_norm, fd 1 Hz, power normalised | ALPINE | 30 | 100000 | **-1.5** | -2.4 | -11.0 .. +4.5 | 5 / 8 | 0 | 13.8 | 10.8 |
| varying_norm, fd 1 Hz, power normalised | ALPINE | 30 | 1000000 | **-5.1** | -5.3 | -8.4 .. -3.3 | 8 / 8 | 1 | 14.8 | 9.7 |
| varying_norm, fd 1 Hz, power normalised | STRESS | 25 | 10000 | **+0.5** | -0.9 | -10.1 .. +7.7 | 3 / 8 | 0 | 6.9 | 5.9 |
| varying_norm, fd 1 Hz, power normalised | STRESS | 25 | 100000 | **-0.6** | -0.7 | -2.0 .. +0.5 | 7 / 8 | 0 | 5.9 | 5.3 |
| varying_norm, fd 1 Hz, power normalised | STRESS | 25 | 1000000 | **-1.5** | -1.5 | -2.0 .. -1.1 | 8 / 8 | 16 | 6.6 | 5.1 |
| varying_norm, fd 1 Hz, power normalised | STRESS | 35 | 10000 | **+4.6** | +3.2 | -10.6 .. +10.3 | 2 / 8 | 0 | 7.6 | 13.6 |
| varying_norm, fd 1 Hz, power normalised | STRESS | 35 | 100000 | **-0.5** | -0.5 | -1.6 .. +0.3 | 5 / 8 | 0 | 5.8 | 5.8 |
| varying_norm, fd 1 Hz, power normalised | STRESS | 35 | 1000000 | **-1.2** | -1.2 | -1.4 .. -0.8 | 8 / 8 | 16 | 6.4 | 5.2 |
| varying, fd 5 Hz, Rayleigh power fades | ALPINE | 20 | 10000 | **-4.0** | -2.3 | -11.7 .. +8.1 | 6 / 8 | 0 | 10.4 | 7.4 |
| varying, fd 5 Hz, Rayleigh power fades | ALPINE | 20 | 100000 | **-2.5** | -1.6 | -7.3 .. +4.3 | 6 / 8 | 0 | 9.1 | 7.9 |
| varying, fd 5 Hz, Rayleigh power fades | ALPINE | 20 | 1000000 | **-6.1** | -5.6 | -7.6 .. -2.6 | 8 / 8 | 7 | 11.8 | 5.7 |
| varying, fd 5 Hz, Rayleigh power fades | ALPINE | 30 | 10000 | **-0.0** | +1.4 | -6.3 .. +17.2 | 4 / 8 | 0 | 9.2 | 9.2 |
| varying, fd 5 Hz, Rayleigh power fades | ALPINE | 30 | 100000 | **-0.0** | -0.3 | -9.0 .. +7.7 | 4 / 8 | 0 | 10.1 | 9.6 |
| varying, fd 5 Hz, Rayleigh power fades | ALPINE | 30 | 1000000 | **-4.4** | -4.3 | -10.0 .. -0.5 | 8 / 8 | 5 | 12.4 | 8.2 |
| varying, fd 5 Hz, Rayleigh power fades | STRESS | 25 | 10000 | **-1.1** | -0.0 | -4.2 .. +10.1 | 5 / 8 | 0 | 5.7 | 4.7 |
| varying, fd 5 Hz, Rayleigh power fades | STRESS | 25 | 100000 | **-0.7** | -1.1 | -3.2 .. -0.0 | 8 / 8 | 0 | 5.4 | 4.8 |
| varying, fd 5 Hz, Rayleigh power fades | STRESS | 25 | 1000000 | **-1.1** | -1.1 | -1.8 .. -0.1 | 8 / 8 | 16 | 5.9 | 4.8 |
| varying, fd 5 Hz, Rayleigh power fades | STRESS | 35 | 10000 | **-1.4** | -1.4 | -7.0 .. +4.6 | 6 / 8 | 0 | 5.8 | 4.5 |
| varying, fd 5 Hz, Rayleigh power fades | STRESS | 35 | 100000 | **-1.1** | -1.5 | -2.7 .. -0.3 | 8 / 8 | 0 | 5.8 | 4.6 |
| varying, fd 5 Hz, Rayleigh power fades | STRESS | 35 | 1000000 | **-1.2** | -1.1 | -1.9 .. -0.1 | 8 / 8 | 16 | 5.9 | 4.7 |
| varying_norm, fd 5 Hz, power normalised | ALPINE | 20 | 10000 | **-2.3** | -0.8 | -9.2 .. +12.9 | 4 / 8 | 0 | 12.0 | 7.5 |
| varying_norm, fd 5 Hz, power normalised | ALPINE | 20 | 100000 | **-3.8** | -3.0 | -13.3 .. +6.7 | 5 / 8 | 0 | 12.9 | 7.8 |
| varying_norm, fd 5 Hz, power normalised | ALPINE | 20 | 1000000 | **-7.5** | -7.2 | -9.5 .. -3.6 | 8 / 8 | 7 | 14.0 | 6.2 |
| varying_norm, fd 5 Hz, power normalised | ALPINE | 30 | 10000 | **-0.9** | -0.3 | -8.4 .. +8.7 | 5 / 8 | 0 | 10.3 | 9.8 |
| varying_norm, fd 5 Hz, power normalised | ALPINE | 30 | 100000 | **-3.1** | -3.2 | -13.6 .. +5.4 | 6 / 8 | 0 | 10.5 | 5.7 |
| varying_norm, fd 5 Hz, power normalised | ALPINE | 30 | 1000000 | **-7.0** | -6.5 | -11.3 .. -1.5 | 8 / 8 | 5 | 14.2 | 7.2 |
| varying_norm, fd 5 Hz, power normalised | STRESS | 25 | 10000 | **-3.0** | -0.8 | -5.8 .. +9.0 | 5 / 8 | 0 | 6.5 | 4.5 |
| varying_norm, fd 5 Hz, power normalised | STRESS | 25 | 100000 | **-0.9** | -1.3 | -2.9 .. -0.3 | 8 / 8 | 0 | 5.4 | 4.7 |
| varying_norm, fd 5 Hz, power normalised | STRESS | 25 | 1000000 | **-0.9** | -1.1 | -1.8 .. -0.4 | 8 / 8 | 16 | 5.8 | 4.8 |
| varying_norm, fd 5 Hz, power normalised | STRESS | 35 | 10000 | **-2.3** | -2.2 | -6.3 .. +4.9 | 7 / 8 | 0 | 6.5 | 4.2 |
| varying_norm, fd 5 Hz, power normalised | STRESS | 35 | 100000 | **-1.0** | -1.2 | -2.6 .. -0.1 | 8 / 8 | 0 | 5.5 | 4.7 |
| varying_norm, fd 5 Hz, power normalised | STRESS | 35 | 1000000 | **-0.9** | -1.0 | -2.5 .. -0.3 | 8 / 8 | 16 | 5.6 | 4.7 |
