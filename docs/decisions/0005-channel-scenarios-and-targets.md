# 0005 Channel scenarios and design targets
Status: accepted (provisional), 2026-10-12

## Decision
Use two scenarios for all simulations and tests until measurements exist:
- ALPINE: taps 0/8/20 us at 0/-6/-10 dB, RMS delay spread 5.7 us
- STRESS: taps 0/12/30/60 us at 0/-4/-7/-12 dB, RMS delay spread 14.2 us
Rayleigh block fading, 100 realizations, peak-power SNR in a 34 kHz reference bandwidth.

## After measurements (M2)
Design target = 95th percentile of measured delay spread / Doppler across sites and runs, multiplied by a margin of 1.5-2.
ALPINE and STRESS stay as upper test cases. Valleys with strong fading are available to the project owner; true alpine conditions are not.
Note: a 34 kHz probe resolves delay only to about 29 us, which is the resolution the modem sees as well. Finer resolution needs a wide probe on 70 cm.
