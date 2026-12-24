# Exchange convention of the goodput tables (task 0051 item 3)

Reproduce: `python3 -m analysis.exchange_convention_0051` (writes `results.json`, `table.csv`; every number below comes from it).
Nothing in the tables or in `tnc/airtime.py` was changed: the owner decides after this report.

## Verdict
**Yes: the goodput tables count the data burst's header twice, 36.75 ms per exchange.**

## Evidence
- What the 90-92 ms is. `analysis/link_test.py:149-154`: `overhead_proto_s = dt - t_payload_s`.
  - `dt` is the protocol time of one exchange, from the start of the data burst to the end of the ACK. It includes the turn-arounds and the access gap.
  - `t_payload_s` (line 127) is the payload symbol time only.
  - `docs/test-plan.md:440` breaks it down: "preamble 9.0 + header 27.7 + training + ACK 36.7 + 3 x 5 ms" = 88.5 ms + training (1.3-5.1 ms) = 90-92 ms.
  - So the 90 ms **contains the data burst's own preamble and header**, the ACK and the turn-arounds.
  - It is protocol time from symbol counts, not wall-clock time: the bench host's physical turn-around is 280-405 ms (`docs/test-plan.md:1852`).
- ADR 0016 (line 14) defines the fixed overhead as "preamble, header, ACK, turnarounds" (assumed 45 ms then). Task 0011 asked for the real value against that.
- The tables: `tnc/links.py:178-188` `burst_airtime_s` = preamble + header + training + payload, **plus** `EXCHANGE_OVERHEAD_S = 0.090`. The header appears in both terms. The same form is used in:
  - `docs/tnc-design.md` section 3
  - `docs/competition-vara-fm.md`
  - the field-day figures
  - `analysis/burst_size_study.py:139`
  - the AX.25 window-7 calculation
- The emulator is self-consistent. `tnc/airtime.py:19` sets `TA_S = 90 ms - HEADER_S - ACK_S` = 14.2 ms, so an exchange costs burst + TA_S + ACK_S = **burst + 53.25 ms**. That is `HEADER_S` = 36.75 ms less than the tables. The "53.5 ms" in `native_goodput_0048` is the same quantity, rounded.
- Small inconsistency: `links.burst_airtime_s` counts the header without its pilots (34.9 ms); `airtime.HEADER_S` counts it with them (36.75 ms).
- `OVERHEADS = (0.090, 0.400)` in `analysis/burst_size_study.py`: the 0.400 s variant is the bench host's turn-around. It is a different assumption, not a double count.

## Numbers (kbit/s, 28.3 ksym/s, clean channel)
The three conventions:
- **table**: burst + 90 ms, as published.
- **self**: burst + 53.25 ms.
- **measured**: payload time + the measured 90 ms. It lies within 0.2 kbit/s of self.

A 92 ms exchange would lower the measured column by about 0.4-2 %. The table column reproduces the documents exactly.

| User bytes | 64-QAM 5/6 table | 64-QAM 5/6 self | 16-QAM 3/4 table | 16-QAM 3/4 self | QPSK 1/2 table | QPSK 1/2 self |
|---|---|---|---|---|---|---|
| 256 | 14.4 | 19.5 (+35 %) | 13.4 | 17.7 (+32 %) | 10.0 | 12.2 |
| 512 | 26.0 | 33.9 (+30 %) | 22.9 | 28.9 | 14.4 | 16.6 |
| 1024 | 43.4 | 53.8 (+24 %) | 35.5 | 42.3 | 18.6 | 20.4 |
| 2048 | 65.2 | 76.4 (+17 %) | 49.0 | 55.0 (+12 %) | 21.8 | 22.9 |
| 4096 | 87.2 | 96.6 (+11 %) | 60.4 | 64.8 | 23.8 | 24.5 |
| 7936 | 104.1 | 110.8 (+6 %) | 68.1 | 70.9 (+4 %) | 25.0 | 25.3 |

Other affected figures:
- **AX.25 window 7** (data burst + RR, two exchanges, so two double counts): 64-QAM 5/6 30.4 → 36.0; 16-QAM 3/4 26.0 → 30.1.
- **Field day 2026-11-01**: 65.2 / 87.2 / 104.1 → 76.4 / 96.6 / 110.8.
  - These were burst air times from the recordings plus 90 ms by formula, not measured exchange times.
  - The 0 failures in 1365 bursts hold under either convention.
- **VARA FM comparison** (`docs/competition-vara-fm.md`): every figure rises by 1-35 %. The conclusions stand: a single 256 B frame is about the class of a good VARA link; bursts of 2 kB and more are 5-10 times above it.
- **Also affected, not recomputed here:**
  - the unaggregated and modulo-128 figures (`docs/tnc-design.md:147`)
  - the ping warning (`docs/native-interface.md:66`)
  - the burst-size study tables
  - `analysis/ack_delay_cost_0047.py` (64.16 kbit/s at 2048 B becomes 74.9)
- **Emulator results** ("as emulated" in `native_goodput_0048`, 74.6 kbit/s at 2048 B) already use the self-consistent convention and agree with "self" within 2-3 %.

## Proposal (for the owner)
1. **One definition.** Exchange time = burst (header included) + `TA_S` + `ACK_S` = burst + 53.25 ms. The "90 ms" is described everywhere as "fixed overhead that includes the data burst's own header" and is never added to a burst air time that already contains a header. In a later code task, `links.EXCHANGE_OVERHEAD_S` becomes an alias derived from `airtime` (or is removed).
2. **Two numbers in every table, until the hardware measurement:**
   - **conservative**: burst + 90 ms. This is today's numbers and stays the headline under the goodput rule.
   - **protocol**: burst + 53.25 ms, the potential.
3. **The closed-loop field day settles it.** It measures the wall-clock exchange time, from burst start to the end of the ACK (`docs/field-day-plan.md`, "Wall-clock exchange time"). Then the measured value replaces both numbers.
4. The ACK time-out is unaffected: it already derives from `TA_S`.
