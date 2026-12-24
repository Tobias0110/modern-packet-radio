### Paired comparison, field

| A vs B | detected | only A / only B | payload ok A / B | A ok, B fail | B ok, A fail | discordant | % of detected | % of payload passes | p (sign) | header discordant | header p |
|---|---|---|---|---|---|---|---|---|---|---|---|
| rec vs full | 44730 | 0 / 0 | 32797 / 32800 | 3 | 6 | 9 | 0.020 | 0.027 | 0.508 | 0 | 1 |
| control vs full | 44730 | 0 / 0 | 32797 / 32800 | 1 | 4 | 5 | 0.011 | 0.015 | 0.375 | 0 | 1 |
| rec vs control | 44730 | 0 / 0 | 32797 / 32797 | 4 | 4 | 8 | 0.018 | 0.024 | 1 | 0 | 1 |
| fused vs full | 44731 | 1 / 0 | 32800 / 32800 | 0 | 0 | 0 | 0.000 | 0.000 | 1 | 1 | 1 |
| fused+gateB vs full | 44731 | 1 / 9 | 32800 / 32800 | 0 | 0 | 0 | 0.000 | 0.000 | 1 | 1 | 1 |
| fused+gateD vs full | 44731 | 1 / 0 | 32800 / 32800 | 0 | 0 | 0 | 0.000 | 0.000 | 1 | 1 | 1 |
| fused+gateB vs fused | 44731 | 0 / 9 | 32800 / 32800 | 0 | 0 | 0 | 0.000 | 0.000 | 1 | 0 | 1 |
| fused+gateD vs fused | 44731 | 0 / 0 | 32800 / 32800 | 0 | 0 | 0 | 0.000 | 0.000 | 1 | 0 | 1 |

### Discordant payload bursts rec vs full (field)

| which | src | start | mode | rate | length | snr_db | sinr_hdr | sinr_pay_rec | sinr_pay_full | sfo_rec | sfo_full | biterr_rec | biterr_full |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rec ok / full fail | rec_rtlsdr_20261025T134800Z.cf32 | 34857412 | 64-QAM 2/3 | 28.3k | 254 | 13.7 | 18.63 | 15.06 | 15.7 | 75.0 | 90.0 | 0 | 17 |
| rec ok / full fail | rec_rtlsdr_20261025T144135Z.cf32 | 1734114 | 16-QAM 3/4 | 14.15k | 254 | 12.1 | 14.97 | 11.52 | 11.91 | -14.69 | 46.3 | 0 | 7 |
| rec ok / full fail | rec_rtlsdr_20261101T145906Z.cf32 | 27909922 | 16-QAM 5/6 | 14.15k | 254 | 7.56 | 14.75 | 12.38 | 11.38 | 75.0 | 90.0 | 0 | 5 |
| full ok / rec fail | rec_rtlsdr_20261024T200930Z.cf32 | 9299410 | 16-QAM 3/4 | 28.3k | 254 | 9.35 | 19.19 | 12.29 | 12.05 | 75.0 | 90.0 | 6 | 0 |
| full ok / rec fail | rec_rtlsdr_20261026T085842Z.cf32 | 3457326 | 64-QAM 2/3 | 28.3k | 254 | 15.7 | 21.83 | 15.46 | 16.09 | 12.95 | 13.02 | 16 | 0 |
| full ok / rec fail | rec_rtlsdr_20261026T085842Z.cf32 | 25500207 | 64-QAM 3/4 | 28.3k | 254 | 14.38 | 20.02 | 16.8 | 16.23 | -75.0 | -90.0 | 6 | 0 |
| full ok / rec fail | rec_rtlsdr_20261026T092111Z.cf32 | 4617562 | 64-QAM 3/4 | 28.3k | 254 | 15.8 | 22.65 | 16.34 | 16.82 | 75.0 | 90.0 | 13 | 0 |
| full ok / rec fail | rec_rtlsdr_20261026T100524Z.cf32 | 20393642 | QPSK 2/3 | 14.15k | 254 | -1.95 | 7.65 | 4.52 | 4.07 | 75.0 | 90.0 | 19 | 0 |
| full ok / rec fail | rec_rtlsdr_20261101T150330Z.cf32 | 39510453 | QPSK 2/3 | 28.3k | 254 | 5.08 | 10.17 | 3.63 | 3.6 | 75.0 | 90.0 | 11 | 0 |

### Discordant payload bursts control vs full (field)

| which | src | start | mode | rate | length | snr_db | sinr_hdr | sinr_pay_control | sinr_pay_full | sfo_control | sfo_full | biterr_control | biterr_full |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| control ok / full fail | rec_rtlsdr_20261025T144135Z.cf32 | 1734114 | 16-QAM 3/4 | 14.15k | 254 | 12.1 | 14.97 | 11.52 | 11.91 | -14.61 | 46.3 | 0 | 7 |
| full ok / control fail | rec_rtlsdr_20261026T085842Z.cf32 | 25412565 | 64-QAM 2/3 | 28.3k | 254 | 14.27 | 21.72 | 16.41 | 16.29 | -82.5 | -81.19 | 32 | 0 |
| full ok / control fail | rec_rtlsdr_20261026T085842Z.cf32 | 25500207 | 64-QAM 3/4 | 28.3k | 254 | 14.38 | 20.02 | 16.76 | 16.23 | -82.5 | -90.0 | 13 | 0 |
| full ok / control fail | rec_rtlsdr_20261026T100524Z.cf32 | 20393642 | QPSK 2/3 | 14.15k | 254 | -1.95 | 7.65 | 4.31 | 4.07 | 97.5 | 90.0 | 8 | 0 |
| full ok / control fail | rec_rtlsdr_20261101T143335Z.cf32 | 32088480 | 64-QAM 3/4 | 28.3k | 254 | 17.39 | 13.26 | 18.46 | 17.23 | 97.5 | 90.0 | 40 | 0 |

### Discordant payload bursts rec vs control (field)

| which | src | start | mode | rate | length | snr_db | sinr_hdr | sinr_pay_rec | sinr_pay_control | sfo_rec | sfo_control | biterr_rec | biterr_control |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rec ok / control fail | rec_rtlsdr_20261025T134800Z.cf32 | 34857412 | 64-QAM 2/3 | 28.3k | 254 | 13.7 | 18.63 | 15.06 | 15.69 | 75.0 | 97.5 | 0 | 17 |
| rec ok / control fail | rec_rtlsdr_20261026T085842Z.cf32 | 25412565 | 64-QAM 2/3 | 28.3k | 254 | 14.27 | 21.72 | 16.3 | 16.41 | -75.0 | -82.5 | 0 | 32 |
| rec ok / control fail | rec_rtlsdr_20261101T143335Z.cf32 | 32088480 | 64-QAM 3/4 | 28.3k | 254 | 17.39 | 13.26 | 17.22 | 18.46 | 75.0 | 97.5 | 0 | 40 |
| rec ok / control fail | rec_rtlsdr_20261101T145906Z.cf32 | 27909922 | 16-QAM 5/6 | 14.15k | 254 | 7.56 | 14.75 | 12.38 | 11.39 | 75.0 | 84.23 | 0 | 5 |
| control ok / rec fail | rec_rtlsdr_20261024T200930Z.cf32 | 9299410 | 16-QAM 3/4 | 28.3k | 254 | 9.35 | 19.19 | 12.29 | 12.03 | 75.0 | 97.5 | 6 | 0 |
| control ok / rec fail | rec_rtlsdr_20261026T085842Z.cf32 | 3457326 | 64-QAM 2/3 | 28.3k | 254 | 15.7 | 21.83 | 15.46 | 16.09 | 12.95 | 13.01 | 16 | 0 |
| control ok / rec fail | rec_rtlsdr_20261026T092111Z.cf32 | 4617562 | 64-QAM 3/4 | 28.3k | 254 | 15.8 | 22.65 | 16.34 | 16.83 | 75.0 | 82.56 | 13 | 0 |
| control ok / rec fail | rec_rtlsdr_20261101T150330Z.cf32 | 39510453 | QPSK 2/3 | 28.3k | 254 | 5.08 | 10.17 | 3.63 | 3.61 | 75.0 | 97.5 | 11 | 0 |

### Discordant payload bursts fused vs full (field)

none

### Discordant payload bursts fused+gateB vs full (field)

none

### Discordant payload bursts fused+gateD vs full (field)

none

### Discordant payload bursts fused+gateB vs fused (field)

none

### Discordant payload bursts fused+gateD vs fused (field)

none

