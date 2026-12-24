<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0094 (planning update 82): cleanup after update 81

## Summary for the owner
- **A, the product profile is `pi4_hat150` everywhere: done.**
  - **Where it is set:** `tnc/hwprofile.PRODUCT_PRESET` is the one source.
    - The image: `MODEM_HW_PROFILE=pi4_hat150`, with a comment saying what it is. **You apply `image/raspi/` with `apply.sh` as root**; the change-table row is in `image/raspi/README.md`.
    - `verify.sh` fails on any other value.
    - The loop tools: `sim/iqloop/run.py` and `tools/loop_table.py --hw` now default to it. Before, they defaulted to `pi4_batch_neon`, so a run without `--hw` used the wrong profile. Old tables are reproduced with `--hw pi4_batch_neon`.
  - **Documents:** `tnc-design.md` section 17, `two-board-link-test-plan.md`, `native-client-guide.md`, the `hwprofile.py` comments and the exchange vector generator all say the same.
  - **New guide `docs/hardware/hw-profiles.md`:** all 14 presets, what each models, who uses it and how a preset is chosen. `tests/test_hw_profiles_0094.py` keeps the image, `verify.sh` and the guide's product row equal to `PRODUCT_PRESET`, and every preset in the guide.
  - **Published numbers (A.5): no current figure came from `pi4_batch_neon`, so nothing was re-made.**
    - These used `pi4_batch_neon` and are all superseded: `loop_0086` / `0087` / `0088`, `loop_varying_0088`, `loop_0089_g5`, `published_0090`, and the comparison table `harness_fix_0091/table_batch_neon`.
    - These use `pi4_hat150` and are the current figures: `h4_rerun_0091` (the one cited in `competition-vara-fm.md` and `tnc-design.md`), 0092 and 0093.
    - The existing side-by-side of 0091 (90 rows): hat150 minus batch_neon has median 0.00 kbit/s in every group, range -0.17 .. +1.23 kbit/s (AWGN 15 fixed 10 kB).
  - **A.6, the unknown peer (nothing changed, no question):** `pi4_unknown_peer` is the `pi4_batch_neon` coefficients with k 1.5. Its time-out is never shorter than a HAT peer's own over the 198-cell grid (+7.8 / +9.3 / +63.6 ms min / median / max). Deriving it from `pi4_hat150` would be worse (up to +201 ms), and the cost against a HAT peer is about 0.05 kbit/s on lossy 1 kB rows.
- **B, the ACK margin is 12.5 ms: accepted and set.** One box run of the full published table with both margins (60 rows each, 8 seeds, `pi4_hat150`, scan 10/1024, 0 of 480 transfers failed): `margin.md`.
  - **No row loses beyond its scatter.** The worst median is -0.196 kbit/s (STRESS 25 fixed 10 kB, -0.6 %, scatter 21.6).
  - **Gains (12.5 minus 10 ms, kbit/s):**
    - fixed 1 kB: +1.4 .. +2.7 (the 30 dB rows 4.9 -> 7.4 / 7.6);
    - fixed 10 kB at 30-35 dB: +6.0 .. +6.7;
    - fixed 100 kB: up to +7.8 (STRESS 35);
    - fixed 1 MB: +0.3 .. +0.6;
    - **every auto row (the product): 0.00.** Their late ACKs fall from 3-4 to 0-1 per transfer.
  - **Cost of a lost ACK detected 2.5 ms later:** -0.012 kbit/s on the lossy auto 1 kB rows, below the scatter elsewhere.
  - **Where it is set:** `PI4_ACK_READY_MARGIN_S` in the Pi presets (`pi4_hat150`, `pi4_batch_neon`, `pi4_batch_scalar`, `pi4_unknown_peer`), with your decision and the date. The H3 presets keep 10 ms. Rule A: 0 of 198 cells short. New option `tools/loop_table.py --ack-margin-ms`.
- **C, the late-ACK bound is per burst: done** (`cpp/src/exchange/ack_timing.*`).
  - **The rule:** the bound is the sender's time-out, `TA + ACK + m + max(0, g - TA/2)` with `g = max(TA/2, min_ack_delay, f x (1 + k))`. `Settings` carries the decode model (c0, c1, c2 per rate, streaming, k, m), which Python derives from the profile.
  - **When an ACK counts as late:** when it **ends** after the sender's time-out. That is how the sender loses it (`run_exchange`), and it follows from "the same formula the sender uses". Judged by its start, the counter would have missed ACKs that start in the last 39 ms before the time-out.
  - **Example bounds (`pi4_hat150`, m 12.5 ms):**

    | burst | bound | samples at 192 kS/s |
    |---|---|---|
    | header-only | 65.71 ms | 12617 |
    | 1000 B, 64-QAM 3/4 | 105.54 ms | 20263 |
    | 7936 B, QPSK 1/2 at 7.08 ksym/s | 863.56 ms | 165804 |

    The fixed 53.21 ms of update 81 is gone. The answered-table expiry is now 42.29 s.
  - **Tests:**
    - C++ against `ack_timeout_for` on the 198-cell grid, for two profiles: within one sample everywhere (identical in 348 of 396 rows, max 0.59 samples).
    - The 165-cell grid: **0 cells late** with the ACK at the receiver's own decode-ready time (smallest margin 34 ms).
    - The settings check rejects a non-finite or negative model.
    - ASan + UBSan: 371 passed, 0 failed. One planted fault was caught.
  - No thread, queue or worker path is touched. Review package 0094 section C covers the `Settings` change and what it means for layer design questions 2, 4 and 13.
- **D, CONNECT_REQ without `src_ssid` / `dst_ssid`: done** (about an hour: 3 code files, 1 vector file, 4 tests, 6 documents and the inventory).
  - **The item:** `type`, `sid` = 2 bytes. **-2 bytes per connect request, 0 kbit/s on every data row**, and the connect time is unchanged (101 / 202 ms). The called local call is selected by the destination hash alone, and the old 4-byte item is rejected.
  - **ARDOP is unchanged:** the profile tests and the Pat replay pass, and a live Pat run against the emulator gives the same command-port text before and after.
- **E, the SSID in every specification: done.**
  - **`docs/public/callsign-encoding.md` v1.1:** byte 19 = `src_ssid`, the canonical address and its hash, the ACK's source and destination, the code table, kind 3 retired, vectors with and without an SSID, a change log. A station without an SSID still sends the v1.0 bytes. `tests/test_public_doc.py` checks the vectors against the code.
  - **The sweep** (`ssid_sweep.md`, 546 hits): 16 changed, 250 consistent, 138 records kept, 142 unrelated. "Consistent" was checked with targeted greps for stale phrases, not row by row.
  - ADR 0015 and 0027 have "superseded in part" status lines; ADR 0008's note is correct.
  - Your rule "no provisions for future versions" is written into `frame-v2-candidates.md` (A1: byte 19 is used; the model announcement stays a candidate with no reserved field), the checklist question 6 and audit A1.
- **F: done.**
  - `rx_v1.ack_for_burst` no longer raises on air data. It refuses with a counted cause, in the order of the C++ rule 2.
  - `MAX_LOCAL_CALLS` has one Python definition.
  - The bare-"transceiver" grep found 14 lines, all meaning the RF hardware, so nothing changed.
  - Also removed: the `ssid` argument of `fill_plan` (no effect since update 81; your no-compatibility rule).
- **Receiver chain:** no change to `rx/`, `frame/` or the chain, so no slow sweeps, worker `a1_bench` or Pi check were needed.
- **Your actions:** apply `image/raspi/` (`apply.sh`, root), upload the sync zip, then `git tag -f claude-sync`.

**Redundancy check:**
1. CONNECT_REQ: -2 bytes (both SSIDs repeated the burst's address); no field added.
2. No reserved field anywhere.
3. The margin and the late bound are host-side settings, with no wire byte. The receiver's own decode model is **not** set through native key 10 (key 10 is the peer's model, as before). It comes from the hardware profile (`MODEM_HW_PROFILE`) when the layer is bound (design question 13).

Goodput: the table above (B); everything else 0 kbit/s.

## Questions for you
None: A.6 shows no difference that needs your go, and no row loses in B.

## Open points (no decision needed now)
- **Python against C++ on invalid modes:** C++ refuses a burst with payload mode 11-14 or a length of 4 or less as invalid (`NO_PAYLOAD_INVALID`); Python answers it as header-only. Align them with the next receiver change (Matthias's view first).
- **Records left as they are:**
  - Matthias's design note (`design-note-receiver-ack-20261212.md`) still describes the base-callsign hash and an ACK from the primary call (it predates update 81). His file; listed for him.
  - `docs/cpp-port/modem-server-protocol.md` has `reserved (0)` bytes in the TX_BURST / RX layouts of the temporary bench server. That server is deleted when the layer replaces it, so I left it.
- **Device rate of the exchange vectors:** they are written at 192 kS/s. The binding must write the model at the rate it really runs (150 kS/s on today's HAT).
- **Still listed from earlier:** the stored C++ burst vectors with the DC fit off; the `create()` argument sorting and 64-bit time stamps (with the layer); two lines in `testing-framework-reference-impl/` (Matthias's).

## Parts and files
| part | report | status |
|---|---|---|
| A | `profiles.md`, `docs/hardware/hw-profiles.md`, `tests/test_hw_profiles_0094.py` | done; image to apply |
| B | `margin.md`, `margin_small.json`, `analysis/margin_0094*.{py,sh}` | done, 12.5 ms |
| C | `docs/cpp-port/review-package-0094.md`, `cpp/src/exchange/ack_timing.*` | done |
| D | `connect_req.md` | done |
| E | `ssid_sweep.md`, `docs/public/callsign-encoding.md` v1.1 | done |
| F | `ssid_sweep.md` (transceiver), `tests/test_ssid_0051.py` | done |

Reused: `tnc/hwprofile.py` (`ack_timeout_for`), `tools/loop_table.py` and the 0093 box-run script, `cpp/src/exchange/` and its generator, `tnc/session_wire.py` / `session.py` / `sim/session_vectors.py`, `analysis/pat_0053_connect.py`, `tools/public_vector.py`, the 0091 side-by-side table. New: `docs/hardware/hw-profiles.md`, `exchange/ack_timing.*`, the margin runner, the sweep table.
