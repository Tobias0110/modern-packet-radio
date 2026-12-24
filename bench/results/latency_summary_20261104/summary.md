# Latency summary (task 0053 item 2)

Sources: latency_blind_20261104, latency_echo_20261104, latency_ladder_20261104, latency_lime_tx_20261104

| step | path / metric | unit | n | missed | median | p90 | max | min |
|---|---|---|---|---|---|---|---|---|
| blind | hackrf_blind_s | ms | 20 | 0 | 49.5 | 51.0 | 52.3 | 44.2 |
| blind | hackrf_blind_ub_s | ms | 20 | 0 | 51.0 | 53.3 | 55.3 | 47.2 |
| blind | hackrf_blind_lb_s | ms | 20 | 0 | 47.5 | 48.8 | 49.4 | 41.2 |
| blind | hackrf_blind_from_carrier_off_s | ms | 20 | 0 | 1.2 | 3.0 | 6.7 | -1.5 |
| blind | hackrf_markers_missed | count | 20 | 0 | 0.0 | 0.0 | 1.0 | 0.0 |
| blind | hackrf_carrier_after_burst_s | ms | 20 | 0 | 47.0 | 48.8 | 49.1 | 45.5 |
| echo | b1_turnaround_s | ms | 30 | 0 | 247.4 | 268.6 | 271.1 | 208.8 |
| echo | b1_turnaround_carrier_s | ms | 30 | 0 | 66.2 | 88.1 | 90.2 | 27.2 |
| echo | b1_turnaround_excl_hold_s | ms | 30 | 0 | 244.4 | 265.6 | 268.1 | 205.8 |
| echo | b1_init_api_to_rf_s | ms | 30 | 0 | 190.8 | 197.0 | 198.7 | 180.9 |
| echo | b1_resp_api_to_rf_s | ms | 30 | 0 | 194.2 | 196.9 | 198.0 | 189.0 |
| echo | b1_resp_react_s | ms | 30 | 0 | 0.3 | 0.4 | 0.5 | 0.1 |
| echo | b2_turnaround_s | ms | 30 | 0 | 197.8 | 203.9 | 208.4 | 185.5 |
| echo | b2_turnaround_carrier_s | ms | 30 | 0 | 197.7 | 203.5 | 209.0 | 184.7 |
| echo | b2_turnaround_excl_hold_s | ms | 30 | 0 | 194.8 | 200.9 | 205.4 | 182.5 |
| echo | b2_init_api_to_rf_s | ms | 30 | 0 | 193.8 | 218.0 | 237.0 | 188.1 |
| echo | b2_resp_api_to_rf_s | ms | 30 | 0 | 189.0 | 197.4 | 198.4 | 181.2 |
| echo | b2_resp_react_s | ms | 30 | 0 | 0.2 | 0.3 | 0.4 | 0.1 |
| lime_tx | lime_tx_stamp_lead100ms_hw_s | ms | 50 | 0 | 0.5 | 0.5 | 0.5 | 0.5 |
| lime_tx | lime_tx_stamp_lead100ms_host_s | ms | 50 | 0 | 99.1 | 99.1 | 99.3 | 98.8 |
| lime_tx | lime_tx_now_hw_s | ms | 50 | 0 | 10.1 | 10.2 | 10.5 | 10.0 |
| lime_tx | lime_tx_now_host_s | ms | 50 | 0 | 9.0 | 9.0 | 9.4 | 8.5 |

## Known-level ladder

| Lime gain | Lime dBm | at HackRF dBm | HackRF RX | expected dBFS | measured dBFS | measured dBm | SNR exp. | SNR meas. | found / one cycle (TX repeats until its duration ends) | clipped |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | -58.8 | -91.5 | 40/30 | -38.3 | -35.7 | -88.9 | 14.3 | 16.3 | 127 / 99 | False |
| 10 | -49.9 | -82.6 | 40/30 | -29.4 | -27.3 | -80.5 | 23.2 | 24.8 | 127 / 99 | False |
| 20 | -40.7 | -73.4 | 40/30 | -20.2 | -17.5 | -70.7 | 32.4 | 34.5 | 127 / 99 | False |
| 30 | -30.1 | -62.9 | 32/20 | -27.4 | -24.8 | -60.3 | 36.8 | 38.6 | 127 / 99 | False |
| 40 | -20.0 | -52.7 | 32/20 | -17.2 | -14.8 | -50.3 | 47.0 | 48.5 | 127 / 99 | False |
| 50 | -10.1 | -42.8 | 16/16 | -23.5 | -24.7 | -44.0 | 41.4 | 39.3 | 127 / 99 | False |

## Notes

- lime_tx: method hw_time
