Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
### Dead link (outage for good 3 s after the start of a 256 kB write; from the outage start to DISCONNECTED)

| mode | variant | time to DISCONNECTED | radiated air | of it full bursts | of it probes | channel occupied | exchanges | probes |
|---|---|---|---|---|---|---|---|---|
| 64-QAM 5/6 | legacy | 6.1 s | 6.29 s | 6.29 s | 0.00 s | 7.0 s | 3 | 0 |
| 64-QAM 5/6 | N3 | 26.1 s | 5.01 s | 4.19 s | 0.82 s | 6.7 s | 23 | 21 |
| 64-QAM 5/6 | N4 | 28.4 s | 7.10 s | 6.29 s | 0.81 s | 9.0 s | 24 | 21 |
| 16-QAM 3/4 | legacy | 9.8 s | 10.15 s | 10.15 s | 0.00 s | 10.9 s | 3 | 0 |
| 16-QAM 3/4 | N3 | 29.8 s | 7.59 s | 6.77 s | 0.82 s | 9.3 s | 23 | 21 |
| 16-QAM 3/4 | N4 | 33.5 s | 10.97 s | 10.15 s | 0.81 s | 12.9 s | 24 | 21 |

### Recovery after an outage (stall = first delivery after the end of the outage minus the end of the outage; 256 kB stream)

| mode | variant | outage | runs | completed | DISCONNECTED | stall mean | stall max | probes (mean) |
|---|---|---|---|---|---|---|---|---|
| 64-QAM 5/6 | legacy | 1 s | 60 | 60 | 0 | 1.23 s | 2.04 s | 0.0 |
| 64-QAM 5/6 | legacy | 5 s | 60 | 60 | 0 | 1.01 s | 1.96 s | 0.0 |
| 64-QAM 5/6 | legacy | 15 s | 60 | 0 | 60 | - | - | 0.0 |
| 64-QAM 5/6 | N3 | 1 s | 60 | 60 | 0 | 1.23 s | 2.04 s | 0.0 |
| 64-QAM 5/6 | N3 | 5 s | 60 | 60 | 0 | 1.09 s | 2.81 s | 0.4 |
| 64-QAM 5/6 | N3 | 15 s | 60 | 60 | 0 | 1.55 s | 2.45 s | 10.3 |
| 64-QAM 5/6 | N4 | 1 s | 60 | 60 | 0 | 1.23 s | 2.04 s | 0.0 |
| 64-QAM 5/6 | N4 | 5 s | 60 | 60 | 0 | 1.01 s | 1.96 s | 0.0 |
| 64-QAM 5/6 | N4 | 15 s | 60 | 60 | 0 | 1.21 s | 1.99 s | 7.7 |
| 16-QAM 3/4 | legacy | 1 s | 60 | 60 | 0 | 1.50 s | 3.04 s | 0.0 |
| 16-QAM 3/4 | legacy | 5 s | 60 | 60 | 0 | 2.25 s | 4.35 s | 0.0 |
| 16-QAM 3/4 | legacy | 15 s | 60 | 0 | 60 | - | - | 0.0 |
| 16-QAM 3/4 | N3 | 1 s | 60 | 60 | 0 | 1.50 s | 3.04 s | 0.0 |
| 16-QAM 3/4 | N3 | 5 s | 60 | 60 | 0 | 2.25 s | 4.31 s | 0.1 |
| 16-QAM 3/4 | N3 | 15 s | 60 | 60 | 0 | 1.59 s | 2.92 s | 6.9 |
| 16-QAM 3/4 | N4 | 1 s | 60 | 60 | 0 | 1.50 s | 3.04 s | 0.0 |
| 16-QAM 3/4 | N4 | 5 s | 60 | 60 | 0 | 2.25 s | 4.35 s | 0.0 |
| 16-QAM 3/4 | N4 | 15 s | 60 | 60 | 0 | 1.81 s | 2.78 s | 3.5 |

### 1 MB stream at 10 % codeword PER (no outage), paired seeds

| mode | variant | runs | failed | goodput protocol (as emulated) | goodput conservative (table convention) | exchanges | probes sent |
|---|---|---|---|---|---|---|---|
| 64-QAM 5/6 | legacy | 48 | 0 | 87.28 kbit/s | 83.05 kbit/s | 133.2 | 0 |
| 64-QAM 5/6 | N3 | 48 | 0 | 87.28 kbit/s | 83.05 kbit/s | 133.2 | 0 |
| 64-QAM 5/6 | N4 | 48 | 0 | 87.28 kbit/s | 83.05 kbit/s | 133.2 | 0 |
| 16-QAM 3/4 | legacy | 48 | 0 | 58.51 kbit/s | 56.58 kbit/s | 133.2 | 0 |
| 16-QAM 3/4 | N3 | 48 | 0 | 58.51 kbit/s | 56.58 kbit/s | 133.2 | 0 |
| 16-QAM 3/4 | N4 | 48 | 0 | 58.51 kbit/s | 56.58 kbit/s | 133.2 | 0 |

Runs with exactly the same span as the legacy run of the same seed: {'64-QAM 5/6 N3': 48, '64-QAM 5/6 N4': 48, '16-QAM 3/4 N3': 48, '16-QAM 3/4 N4': 48}

### Streams of 1 MB that end in DISCONNECTED (10 % codeword PER plus the outage scenario)

| mode | variant | scenario | runs | lost | loss | 95 % interval | goodput of the survivors (protocol) |
|---|---|---|---|---|---|---|---|
| 64-QAM 5/6 | legacy | none | 80 | 0 | 0.0 % | 0.0..4.6 % | 87.3 |
| 64-QAM 5/6 | legacy | 5 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 82.4 |
| 64-QAM 5/6 | legacy | 10 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 64-QAM 5/6 | legacy | 15 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 64-QAM 5/6 | legacy | 25 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 64-QAM 5/6 | legacy | 40 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 64-QAM 5/6 | legacy | random | 80 | 42 | 52.5 % | 41.7..63.1 % | 80.4 |
| 64-QAM 5/6 | N3 | none | 80 | 0 | 0.0 % | 0.0..4.6 % | 87.3 |
| 64-QAM 5/6 | N3 | 5 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 82.4 |
| 64-QAM 5/6 | N3 | 10 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 78.2 |
| 64-QAM 5/6 | N3 | 15 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 74.9 |
| 64-QAM 5/6 | N3 | 25 s outage | 80 | 10 | 12.5 % | 6.9..21.5 % | 68.7 |
| 64-QAM 5/6 | N3 | 40 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 64-QAM 5/6 | N3 | random | 80 | 4 | 5.0 % | 2.0..12.2 % | 73.9 |
| 64-QAM 5/6 | N4 | none | 80 | 0 | 0.0 % | 0.0..4.6 % | 87.3 |
| 64-QAM 5/6 | N4 | 5 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 82.4 |
| 64-QAM 5/6 | N4 | 10 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 78.6 |
| 64-QAM 5/6 | N4 | 15 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 75.0 |
| 64-QAM 5/6 | N4 | 25 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 68.8 |
| 64-QAM 5/6 | N4 | 40 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 64-QAM 5/6 | N4 | random | 80 | 3 | 3.8 % | 1.3..10.5 % | 73.7 |
| 16-QAM 3/4 | legacy | none | 80 | 0 | 0.0 % | 0.0..4.6 % | 58.5 |
| 16-QAM 3/4 | legacy | 5 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 56.0 |
| 16-QAM 3/4 | legacy | 10 s outage | 80 | 8 | 10.0 % | 5.2..18.5 % | 54.4 |
| 16-QAM 3/4 | legacy | 15 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 16-QAM 3/4 | legacy | 25 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 16-QAM 3/4 | legacy | 40 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 16-QAM 3/4 | legacy | random | 80 | 31 | 38.8 % | 28.8..49.7 % | 51.5 |
| 16-QAM 3/4 | N3 | none | 80 | 0 | 0.0 % | 0.0..4.6 % | 58.5 |
| 16-QAM 3/4 | N3 | 5 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 56.0 |
| 16-QAM 3/4 | N3 | 10 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 54.3 |
| 16-QAM 3/4 | N3 | 15 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 52.7 |
| 16-QAM 3/4 | N3 | 25 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 49.4 |
| 16-QAM 3/4 | N3 | 40 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 16-QAM 3/4 | N3 | random | 80 | 3 | 3.8 % | 1.3..10.5 % | 49.2 |
| 16-QAM 3/4 | N4 | none | 80 | 0 | 0.0 % | 0.0..4.6 % | 58.5 |
| 16-QAM 3/4 | N4 | 5 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 56.0 |
| 16-QAM 3/4 | N4 | 10 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 54.4 |
| 16-QAM 3/4 | N4 | 15 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 52.6 |
| 16-QAM 3/4 | N4 | 25 s outage | 80 | 0 | 0.0 % | 0.0..4.6 % | 49.5 |
| 16-QAM 3/4 | N4 | 40 s outage | 80 | 80 | 100.0 % | 95.4..100.0 % | - |
| 16-QAM 3/4 | N4 | random | 80 | 0 | 0.0 % | 0.0..4.6 % | 49.0 |

