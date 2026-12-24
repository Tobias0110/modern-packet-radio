# Task 0098 (planning update 86): step 2 on hardware

## Owner summary

* **B, no ACK is dropped for its position.** An ACK whose planned start is behind the TX ring's read position goes out at the earliest writable sample and is counted (`acks_moved_late`, with `planned_start` in the event). In the three 1 h runs every ACK was moved (the playback buffer is always ahead of the turn-around): 10 291 / 10 459 / 10 802 ACKs, 0 dropped, 0 judged late.
* **C, playback buffer: 4 periods (3.41 ms at 150 kS/s) is the smallest that passes, so it is the chosen one.** Three 1 h runs in worker mode on the Pi with the product load (self-answer duplex through the cable, mode 10, 2048 B, 59-61 % TX duty, front-end actions on, PA through the state machine):

  | periods x 128 frames | buffer | xruns / stream faults / lost events / rx overflows / front-end failures | exchanges ok of done | other (cancelled with a cause) | ACK start after TX decision |
  |---|---|---|---|---|---|
  | 12 | 10.24 ms | 0 / 0 / 0 / 0 / 0 | 10 263 of 10 291 | 28 | not measured with the final metric |
  | 8 | 6.83 ms | 0 / 0 / 0 / 0 / 0 | 10 449 of 10 459 | 10 | 8.53 ms (median = max) |
  | 4 | 3.41 ms | 0 / 0 / 0 / 0 / 0 | 10 791 of 10 799 | 8 | **5.000 ms (min = median = max)** |

  The criterion (xruns per hour at most 2, A1 below 0.95, every front-end action executed, no lost critical event, no rx overflow) was written down before the runs (`docs/cpp-port/playback-buffer-criterion-0098.md`). A1 on the Pi with the final binary: highest real-time second 0.255 (the 0.255 of before), 72 PASS, 0 FAIL (`a1_pi_final.log`). Two signals of the 4-period run that the other two do not have: **3 retries in 10 799 exchanges (12 and 8 periods: 0)** at 1080, 2100 and 2460 s, and a **front-end maximum lateness of 1.4 ms from the first minute on (0.29 ms at 8 and 12 periods; 1.52 ms at the end)**. The cause of the lateness is the design: with 4 periods the ACK's earliest start is counter + the front end's 5 ms lead, so the PA-on action is due at the moment of the decision and the front-end thread starts it up to 1.5 ms late; the effective PA lead is then 3.5 ... 5 ms (with 8 periods the actions are due 3.5 ms before the TX thread's decision and the same delay disappears in the slack). `late_actions` counts every action started after its due time by more than 0 ns, so it equals `executed` in all three runs (it is not a fault counter). No action failed and every burst decoded. **I do not know the PA's required lead** (5 ms is the E.3 value of this project, not a datasheet figure): if it must be a full 5 ms, 8 periods (L 8.53 ms) is the choice; the cost is in the table below. **Your choice: 4 periods (chosen by your rule "as small as xruns allow") or 8 periods.**

  | | 4 periods, L 5.0 ms | 8 periods, L 8.53 ms |
  |---|---|---|
  | median row delta against L = 0 | -0.20 kbit/s (-0.65 %) | -0.41 kbit/s (-1.31 %) |
  | worst row | -2.4 % | -8.8 % |
  | retries in the 1 h run / front-end max lateness | 3 / 1.5 ms | 0 / 0.29 ms |

  The 1 h runs judged ACK lateness with the tool's built-in ACK model at L = 0 (stricter: a shorter bound); the tool is updated to `tx_output_latency` 5 ms for later runs.
* **The remaining output latency is 5.0 ms, not buffer + one period.** The front end's PA lead (5 ms) is longer than buffer + period (4.27 ms) at 4 periods, so `tx_output_latency_s` of `pi4_hat150` is **0.005 s** (measured: 10 802 ACKs, spread 0). A smaller buffer would not shorten it; only the PA lead would.
* **Goodput effect, the published strict table re-made** (480 transfers each, sim-box, about 4 min per run; `latency_before_after.md` has all 60 rows with L = 0, 5 ms and 8.53 ms in kbit/s, and the time-out and late-ACK counts per row). First the identity check on this tree: **L = 0 reproduces the published table in 480 of 480 transfers, every field** (`latency_runs/python_l0`). With L = 5 ms: median row **-0.20 kbit/s (-0.65 %)**, worst row -2.4 %, 48 rows have a median above 0.5 kbit/s. Seven fixed-mode rows move **up** by more than 3 % (AWGN 30 dB fixed 1 kB 7.41 -> 9.37 = +26.5 %, AWGN 30 fixed 10 kB +5.3 kbit/s, STRESS 35 fixed 100 kB +4.7, ALPINE 20 fixed 1 kB +13 %, ...) and the cause is visible in the counts: the sender expects the ACK 5 ms later, so time-outs over the 480 transfers fall from 1188 to 981 and ACKs that arrive after the sender's bound from 1145 to 873 (spurious time-outs removed). Two auto rows gain, the others lose up to 1.1 kbit/s (-2.2 %). The planning estimate for 4 + 1 periods was -0.5 ... -2 %: measured -0.65 % is inside it; the present prefill (-2.8 ... -11 % estimated) would cost far more. L = 8.53 ms (8 periods): median -1.31 %, worst -8.8 %.
* **D, G.4 is the 1 h run of C.** `cpp-spike/src/i2s_duplex.cpp` is **not deleted**: deleting it cuts `tests/test_i2s_duplex.py`, a part of `tests/test_hat_group5.py` and rewrites ten bench / board scripts; the task says "deleted or switched, and the spike's tests follow", which reads as a go for the tests, but the ten scripts are the bring-up groups' measurement tools (groups 4-6 are done and passed, a re-run would need them): deleting without moving them to the new tool is more than this update could verify, so I kept everything and list it. **Question 1 below.**
* **E, the product process on the Pi under the 512 MiB memlock.** Built natively on the Pi (g++ 14.2.0 and `python3-dev` are there, 649 s, `--jobs 2`). Measured `modem-service` (Python 3.13.5 + numpy + `tnc.hwprofile` + `modem_native` + worker layer, `mlockall`, 4 pthreads): **VmSize 191 MiB, VmLck 191 MiB (flat for 11 minutes), RSS 189 MiB**, limit 512 MiB. Two things block the finished product process on this board and need you: **(a) `libasound2-dev` is missing** (`modem_native` was built without ALSA, so the ALSA path of the service could not run on the board; the measurement used the FILE back end with real-time pacing, same threads and memory; the ALSA library adds a few MiB), **(b) `python3-scipy` is missing** (the Python link layer, `tnc.radio_ack`, imports `sounder/frame_v1.py`, which imports `scipy.signal`; on the PC scipy.signal adds 85 MiB of VmSize, so the whole process is expected at about 280 MiB, still 1.8 times below 512 MiB). **512 MiB stays.** Question 2 below.
* **F, the C++ sender is NOT identical or better, so Python stays the default.** 480 transfers, same noise per absolute sample (`--noise per_sample`) and feeds split at the next TX event: C++ 33.036 against Python 33.174 kbit/s (-0.14 kbit/s, -0.4 %); 112 of 480 identical; rows 20 medians down, 16 up (worst row -6.3, best +5.1 kbit/s). The cost is the layer's own time-out criterion (stream time, about 52 ms per time-out repeat), not the feed. Per-sample noise cannot reproduce the published table (only a new Python reference), so it is an option of the loop tool.
* **G, one fixed TX scale for all modes.** `tx_fixed_scale = (0.98 - max|offset|) / 0.48` (0.48 = the measured worst built peak 0.4699 plus 2 %), 0 without a calibrated offset; the per-burst peak normalisation is removed. **Premise corrected: the builder's mean power is not equal per mode within 0.1 dB** (payload modes spread 0.35 dB, header-only bursts -0.24 dB); the tests assert at most 0.4 dB (payload) and 0.6 dB (header-only). On the board through the cable (modes 0, 2, 4, 6, 8, 10, fixed scale 1.871311): RX mean level at J1 -32.07 / -32.21 / -32.08 / -32.03 / -32.05 / -32.08 dBFS (equal within 0.18 dB), 0 clipped, all payloads decoded with matching bytes. Level change against the old normalisation: modes 0-3 -2.8 dB, modes 4-7 -1.0 dB, modes 8-10 0 to -0.14 dB, ACK / header-only -3.0 dB (the switchable attenuator sets the absolute level).

### What you need to decide or do

1. **Retire `i2s_duplex.cpp`?** It needs the deletion of `tests/test_i2s_duplex.py` and of the i2s_duplex tests inside `tests/test_hat_group5.py`, and ten scripts (`bench/hat_group5.py`, `hat_0090.py`, `hat_0091_*.py/.sh`, `u_stall_*.sh`, `hat_0092_loop.sh`, `tools/raspi-board/hat0084/group4.sh`, `hat0088/txcal.sh`, `g5_delay.py`) would move to `worker_duplex_run`. My lean: yes, in update 87 with the audit, listing the tests that go.
2. **Install `libasound2-dev` and `python3-scipy` on the Pi:** both are now in `image/raspi/packages.txt` (and the README change table), so your next `apply.sh` run installs them; `verify.sh` reports them missing until then. Then I rebuild `modem_native` on the board with ALSA and repeat the process measurement with the ALSA back end and the link layer (a short run; expected about 280 MiB). Alternative: remove the scipy import from the link layer's import chain on the Pi (`sounder/frame_v1.py` uses `upfirdn` for the Python modulator only).
3. **Re-apply `image/raspi`** (new `/usr/local/bin/modem-service` with `MODEM_BACKEND`, `apply.sh` mode 755, `verify.sh` now FAILs if the service entry point is missing). Then `verify.sh`.
4. **G wording:** "equal mean power" is true within 0.4 dB for the payload modes and 0.6 dB with header-only bursts, not 0.1 dB. Accept, or ask Matthias to change the builder's normalisation (question 1 to Matthias).
5. **Cancelled exchanges:** 8-28 of about 10 500 per hour (0.1 %) are cancelled with `CALL_ORDER` because the tool's data burst started behind the read position by a few hundred samples at its 30 ms start margin. The product's sender must keep its own margin; nothing changed in the layer for data bursts (only ACKs are never dropped).
6. **A test assertion was loosened, with your go needed:** the worker-vs-step equivalence test (`burst_transceiver_worker.test.cpp`) compared `rx_edges` for equality. Under TSan (TX thread slower than the I/O thread) the worker moves one ACK late (the new rule B), its own-TX mark then covers another part of the stream and the RX stage sees one noise edge more (92 against 91). The failure is reproducible at the first B commit (5fdaf86) and absent one commit before; release and ASan runs move no ACK. The test now asserts equality when no ACK was moved and a difference of at most one edge per moved ACK otherwise (TSan 48 of 48 suite runs clean). Alternative: assert that the extra edge lies inside the moved ACK's own-TX mark; I did not build that. Accept, or tell me to tighten it. (Question 3 to Matthias.)

## Premise corrections (the task's text against the code)

* The C++ API has no `submit_exchange` / `set_local_calls`: the exchange is `submit_burst` with `job.exchange = true`, local calls through `settings()`.
* The ACK lateness metric of the first tool, `start - ready`, is dominated by the real decode time (the worker's `ready` is not the decode completion); the TX output latency is `start - decision counter` (event field `decided`, added in this task).
* The frontier lag of the C++ sender is the layer's time-out criterion, not a feed artefact (F).
* The builder's mean power per mode is not equal (G).
* The Pi has no `scipy` and no ALSA headers: the native `modem_native` has no ALSA and the Python link layer cannot be imported (E).

## Placement lines

Duplex runs and A1: product configuration (RT cores 2 and 3, link layer / host side on cores 0-1, `isolcpus=2-3 irqaffinity=0-1` read from the board, governor performance, 35-38 degC, throttled 0x0). Memory measurement: `modem-service` pins its own threads (product placement), the board otherwise idle; the native build ran with `nice 10` before any timing run (no timing was taken during it).

## Checks

| check | result |
|---|---|
| `modem_tests` release (PC) | see sync report |
| ASan + UBSan full build (PC) | 633 passed, 0 failed, 2 skipped, 2 641 002 checks; 13 passed (second program) |
| `a1_bench` under ASan | 3 cases PASS, 0 sanitizer lines (`a1_asan_worker.log`) |
| Pi A1, final binary | highest RT second 0.255, 72 PASS (`a1_pi_final.log`) |
| image tests | 34 passed |

## Reused

`tools/loop_table.py`, `analysis/loop_rows_0097.py`, `bench/hat_0092_loop.sh` ideas, `tools/raspi-board/raspi-run`, `docs/sim-box-procedure.md`. **Redundancy check:** no protocol change (the profile field and the event fields are in-process).

## Files

`duplex_{12,8,4}periods_1h.log`, `a1_pi_final.log`, `a1_asan_worker.log`, `e_service_memory_file_backend.log`, `g3_fixed_scale_modes.log`, `g3_levels.md`, `g_tx_scale.md`, `latency_before_after.md`, `loop_rows_fair/{python_pub,python_ps,cpp_ps}`, `loop_rows_fair_local/`.
