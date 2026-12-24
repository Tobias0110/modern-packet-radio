<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0091 (planning update 79): report

## Summary for the owner
- **Cabling (L):** the extra cabling step of question 1 was done as the "board" session: J2 directly into 50 ohm, J1 from the Lime through 40 dB, cabled by you on 2026-12-11. Afterwards you re-cabled the loop (J2 -> 40 dB -> J1, fan on) for U.
- **L, the TX into the RX: +16 dB, a loss; with the TX driver off, 0 dB.**
  - With the chip's TX enabled and idle (driver on), the receiver needs 16 dB more signal on the board path alone (+35 dB with the 40 dB loop cable).
  - The rise is the TX driver's noise across the whole channel, not the LO line. The TX correction does not change it (15.9 against 16.1 dB).
  - With the driver off (MODE 0x07; TX PLL and mixer still on) the change is 0 dB. Switching the driver on per TX start costs at most 0.2 ms plus one SPI write, inside the 7.1 ms turn-around budget: **0 kbit/s**.
  - **Finding: neither receiver removes DC.** The HAT's own RX DC (-54.6 dBFS) stopped the detection of weak bursts: 0 decodes from the raw captures, 33 with the mean removed. In simulation, a DC line costs 1 dB at -10 dBc for QPSK 1/2 and at -25 dBc for 64-QAM 5/6.
  - Report: `analysis/results/lo_into_rx_0091/report.md`.
- **T, the test time: before about 61 min; the profiled run 4065 s (1:07:44), on a PC shared with other agents, so an upper figure.**
  - Nothing was made faster: no test was cut, trimmed or moved.
  - `tests/test_cpp_module.py` takes 74 % of the run (3019 s in 9 tests: the test-framework runner 1395 s, the NEON qemu run 648 s, the two sanitizer runs 498 + 449 s).
  - **9 candidates to shorten**, listed with time, what each protects and the risk (`analysis/results/test_time_0091/report.md` section 5). Candidates 1, 3 and 4 (one shared ASan build) carry the lowest risk.
  - New: `tools/test_stamp.py`. `tools/sync-report.sh` reuses the stamp of a passing full run of the same clean tree.
  - A parallel run needs `pytest-xdist`, which is not installed. On this 4-core PC it would gain little, because the C++ tests already use `--jobs 4`.
- **H, the harness fix and the tables:**
  - The loop harness took a failed first candidate of a burst as its verdict. Fixed (`sim/iqloop/medium.py::IqEnv._find`).
  - Re-made tables: no median fell by more than 0.30 kbit/s. The published long auto rows gained a median of +0.57 kbit/s, and the 10 / 1024 rows +7.1 (that artefact was a 1024-block effect).
  - **H.4:** the pi4 presets now carry the measured hand-over, 8.34 ms at scan 10 / 4096 instead of 18.31 ms (c0 -9.97 ms), and `pi4_hat150` carries the decode time of the V3b receiver.
  - **The published table is now the product configuration** (scan 10 ms / 4096, V3b on, updated preset). All 60 rows are equal to or higher than the task 0090 table: **median +3.45 kbit/s, range 0.00 to +15.90, no row lower**.
    - AWGN 30 dB, 1 kB / 10 kB / 100 kB / 1 MB: 9.6 / 50.1 / 82.6 / 87.8 kbit/s.
    - STRESS 25 dB: 8.0 / 33.5 / 39.2 / 40.3 kbit/s.
    - Now in `docs/competition-vara-fm.md` and `docs/tnc-design.md`; 1 kB transfers are at the upper edge of VARA's range.
    - A first re-run with the new preset left table 1 at the old scan of 100 ms. There, 22 of 90 rows fell, by up to -5.20 kbit/s, because a preset measured at scan 10 ms answers too early at scan 100 ms. Those rows describe no product configuration; they are kept only as a record.
- **1024 against 4096: I recommend 10 ms / 1024; 4096 stays until you decide.**
  - In the product table, 10 / 1024 is +1.05 kbit/s per row at the median (range -0.24 to +4.29). At 4096, a 1 MB AWGN 30 dB transfer has 2 late ACKs and 2 late decodes; at 1024 it has none.
  - On the Pi, 1024 costs less CPU: highest real-time second 0.251 against 0.321 (A1 limit 0.95).
- **V, V3b in C++: done, default on, accepted on the published time-varying rows.**
  - With the V3b decode time on the Pi, the 1 MB time-varying acceptance rows (ALPINE 20 / STRESS 25 at fd 1 / 2 / 3 / 5 Hz) gain a **median of +20.71 kbit/s** (+2.43 to +26.93).
  - Static rows: median +0.10. 10 of 94 rows are below V3b off, the worst -1.01 kbit/s (ALPINE 20 dB 100 kB): the static rows pay the longer decode and gain nothing.
  - **Pi cost:** A1 highest second 0.321 with V3b against 0.318 without. The decode grows by +16 to +23 % for 7936 B bursts (mode 0: 258 -> 317 ms).
  - Also done: the read-end function `payload_read_end` with its test, and review package 0091 with Matthias's three questions answered.
- **U, the 1 h run: one xrun per hour, in each of two hours.**
  - The memory lock held in every one of the 1408 starts. 11263 of 11264 ladder bursts decoded; the lost one is in the capture with an xrun.
  - The load: `run_board_a1.sh` (the product's RX core thread, TX build and decode worker on a 100 % occupied channel), with A1 at most 0.333. Per core at most 0.50 / 0.50 / 0.14 / 0.27; decode fraction at most 0.146.
  - **In the second hour the load is at the product's on cores 2-3. It is above the product's on cores 0-1 (housekeeping duty 0.5) and on core 2 (an extra I/O proxy).**
  - The first hour found a fault in the test tool: the control shell ran at FIFO 80 on the I/O core. It is fixed, and the fix was confirmed by experiment. **No product layout change is proposed.**
  - The product's memlock limit must be raised in `image/raspi` (your go, question 6).
  - Report: `analysis/results/u_run_0091/report.md`.
- **D, the desk plan: done** (`docs/hardware/tx-level-plan.md` 8.6-8.8):
  - 25 W mean; a 150 W PEP class PA stage.
  - Requirement for the PA: on and settled within 7.1 ms of the switch command. Each extra 1 / 5 / 10 ms per exchange costs up to -0.19 / -0.94 / -1.87 kbit/s.
  - A per-mode cap on 64-QAM costs at most -0.36 kbit/s, only within about 2 dB of the 64-QAM threshold, and allows a PA one class smaller.
  - The idle LO line is -3.1 dBm at J2 uncorrected; the earlier "-31 dBm" was a misquote. This is recorded as open for the PA-off design.

**Goodput rule:** no decision of this task lowers goodput. The changes in kbit/s:
- the harness fix: up or unchanged, at most -0.30 inside the seed scatter;
- the preset with the measured hand-over: neutral at scan 10 / 4096 (median 0.00, -1.11 to +0.92);
- V3b on: +20.71 on the time-varying acceptance rows; the cost on static rows is at most -1.01 per row, and the scan 10 / 1024 table shows 0.5 to 1.5 on clean long rows;
- TX driver off in RX: 0;
- the 10 / 1024 option: +1.05 if you take it.

**Redundancy check:** no protocol change (no native key or message, SETHARDWARE, frame header or session item changed).

## Questions for you
1. **L, extra cabling step:** done as the "board" session (above). No action.
2. **T, test candidates:** which of the 9 do you want to take? My recommendation is 1 + 3 + 4 (one shared ASan build, low risk), measured first. Nothing is changed without your go.
3. **L, DC handling:** DC removal in the receiver (my recommendation: a DC block before the detector, no rate increase) or RX LO offset tuning? The C++ receiver has not been changed.
4. **L, TX driver off during receive:** the product keeps `tx_enable` on, switches the driver on at a TX start and off after it (0 dB, 0 kbit/s). Do you agree?
5. **H.3, block size:** switch the receiver default to scan 10 ms / 1024 (+1.05 kbit/s median, lower Pi CPU)? Until you decide, 4096 stays.
6. **U, memlock:** may the modem service get a memlock limit above its resident size (for example `LimitMEMLOCK=64M`) in `image/raspi/`? `mlockall` fails at the 8 MB default, and the Demodulator alone is 18.7 MB.
7. **T, pytest-xdist:** install it (`pip install pytest-xdist` or the Ubuntu package `python3-xdist`)? It gains little on this PC; it would help on a machine with more cores.

## Parts and where they are
| part | report | state |
|---|---|---|
| L | `analysis/results/lo_into_rx_0091/report.md` | done (sessions 1-2 and board) |
| T | `analysis/results/test_time_0091/report.md`, `tools/test_stamp.py` | done; candidates wait for you |
| H.1-H.2 | `analysis/results/harness_fix_0091/report.md` | done |
| H.3 | `analysis/results/pi_checks_0091/` (block_4096_1024.md), this report | recommendation 10 / 1024, 4096 stays |
| H.4 | `analysis/results/h4_rerun_0091/report.md` (with the addendum at scan 10 / 4096) | done; published table replaced |
| V | `docs/cpp-port/review-package-0091.md`, `analysis/results/v3b_loop_0091/report.md`, `analysis/results/pi_checks_0091/` | done; V.5 numbers superseded by H.4 |
| U | `analysis/results/u_run_0091/report.md` | done (two hours) |
| D | `docs/hardware/tx-level-plan.md` sections 8.6-8.8 | done |

Placement (board numbers in this task): each report carries its own Placement line. Pi checks and U: RX core thread on core 3 at SCHED_FIFO 70; TX build and I/O on core 2 at FIFO 70 / 80; decode worker on core 2 at SCHED_OTHER; housekeeping on cores 0-1. Kernel arguments read from the board: `isolcpus=2-3 irqaffinity=0-1`. Governor performance; not throttled.
