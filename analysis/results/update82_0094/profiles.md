<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0094 A: the product profile `pi4_hat150`, the published numbers, the unknown peer

## A.5 Which published numbers used `pi4_batch_neon`

Source of the profile of a table: the line "Hardware profile of both stations" in its `table.md` (and `run.DEFAULTS["hw"]`, which is still `pi4_batch_neon`, for a run without `--hw`).

| task | table | profile | status |
|---|---|---|---|
| 0086 | `analysis/results/loop_0086/table.md` | `pi4_batch_neon` | superseded (first IQ loop, harness artefact) |
| 0087 | `loop_0087/table.md` (8 seeds) | `pi4_batch_neon` | superseded |
| 0088 | `loop_0088/table.md`, `loop_varying_0088/{n1,n5,v1,v5}` | `pi4_batch_neon` | superseded (7 ms chip delay; harness artefact) |
| 0089 (G5) | `loop_0089_g5/table.md` | `pi4_batch_neon` | superseded |
| 0090 P | `published_0090/*` (the table of `loop_0089_g5` re-made; the task 0090 report noted it did not match `pi4_hat150`) | `pi4_batch_neon` | superseded by task 0091 |
| 0091 | `harness_fix_0091/table_batch_neon` (a1, harness effect alone) | `pi4_batch_neon` | comparison table; its twin `table_hat150` (a2) is the profile run |
| 0091 H.4 | `h4_rerun_0091/table_hat150_v3b*`, `table_hat150_v3boff` | **`pi4_hat150`** | **the published table** (10/4096) |
| 0092 | `update80_0092/loop_rows/*` | **`pi4_hat150`** | current (10/1024) |
| 0093 | `update81_0093/loop_rows/table_dc1_preset92` | **`pi4_hat150`** | current (`analysis/loop_rows_0093_run.sh` passes `--hw pi4_hat150`) |
| 0080 / 0081 | `pi_profile_0080`, `scan_wait_0081` (model studies, no loop table) | `pi4_batch_neon` | analyses, not published goodput |

**The current published goodput figures** (`docs/competition-vara-fm.md` line 20, `docs/tnc-design.md` line 50, `docs/goodput-figures-status.md` row "task 0091 H.4 addendum", ROADMAP) all cite `h4_rerun_0091/table_hat150_v3b_104096` and the later 0092 / 0093 tables:
every one of them ran with `pi4_hat150`. **None of the current figures came from a `pi4_batch_neon` run, so nothing was re-run for A.5.**

The side-by-side the task asks for exists already and is a measured one (task 0091 a1 against a2, the same receiver and harness, scan 100/4096, 90 rows, `analysis/results/harness_fix_0091/report.md`, section
"the profile difference alone"): `pi4_hat150` minus `pi4_batch_neon` per row, goodput kbit/s: median 0.00 in every group; auto long rows -0.01 .. +0.25, auto short -0.00 .. +0.01, fixed long -0.01 .. +0.13,
fixed short -0.17 .. +1.23 (AWGN 15 fixed 10 kB +1.23, 1 kB -0.17). The profile difference (the V3b-on fit, the 150 kS/s I2S periods, the hand-over) is thus below the scatter on the published rows; the rows
of the old tables were wrong by the harness artefact (task 0091 H.1), not by the profile. Not hidden in a scatter statement: the largest single-row effect of the profile is +1.23 kbit/s (fixed 10 kB, AWGN 15).

Note (reported, not changed): `sim/iqloop/run.py` `DEFAULTS["hw"]` and the default of `tools/loop_table.py --hw` are still `pi4_batch_neon`; a run without `--hw pi4_hat150` uses the wrong profile
(`analysis/loop_scan_0090.py`, `loop_grid_0089.py` take `loop_table.DEFAULTS["hw"]` and reproduce old tables). Changing the default would change what those scripts reproduce; the help text now says so.
`tools/gen_cpp_exchange_vectors.py` has `PRODUCT_PROFILE = "pi4_batch_neon"` (the C++ exchange vectors use it as "the product"; another agent changes that file in parallel, so it is left for the lead).

## A.6 The unknown peer (`pi4_unknown_peer`, `UNKNOWN_PEER_PRESET`): numbers only, nothing changed

What the unknown peer is assumed to be: a Raspberry Pi 4 with the batch NEON decoder as before the HAT (the `pi4_batch_neon` coefficients, c0 14.81 ms, c1 139.5 ns / bit, no V3b), with the sender's expectation
widened to f x (1 + 1.5) instead of f x (1 + 1.0) (k 1.5), margin m 12.5 ms like the other Pi presets since task 0094 B.

Sender time-out (ms from the burst end) over the 198-cell grid (11 modes x 3 rates x 1 / 64 / 512 / 1000 / 2048 / 7936 B), against a HAT peer that is itself `pi4_hat150` (rule A, k 1.0):

| assumption for the peer | time-out minus the HAT peer's own, min / median / max |
|---|---|
| `pi4_unknown_peer` (now: `pi4_batch_neon` coefficients, k 1.5) | **+7.8 / +9.3 / +63.6 ms** (never shorter than the HAT peer's own: no spurious time-out against a HAT peer in any cell) |
| `pi4_hat150` coefficients with k 1.5 (derived from the product) | +7.4 / +13.6 / +201.2 ms |

Examples (ms): header-only 1 B QPSK: HAT own 85.95, now 93.72, derived 93.40; 1 kB 64-QAM 3/4: 103.04, 111.62, 114.77; 7936 B 64-QAM 3/4 at 7.08 ksym/s: 271.55, 295.79, 325.41; 7936 B QPSK 1/2: 462.69, 479.33, 564.33.

Cost in kbit/s against a HAT peer: the unknown peer costs a lost burst or lost ACK the extra wait above (median 9.3 ms, up to 63.6 ms on the slowest bursts) instead of the HAT's own time-out, and nothing when no ACK is lost.
With the time-outs per transfer of the margin run (0.5 per transfer on the lossy auto 1 kB rows, transfer about 0.9 s) that is 0.5 x 9.3 ms in 0.9 s, about **0.5 % = 0.05 kbit/s** on those rows and below 0.05 % on the
long rows (a transfer of a megabyte takes 80 s); an estimate from the extra wait, not a loop run (the loop harness has one profile for both stations). **Deriving it from `pi4_hat150` would be worse**, not better:
median +4.3 ms longer again, up to +137 ms on the slowest bursts, because the HAT decode is slower than the batch fit at large bursts. The numbers do not differ in a direction that calls for a change: **no question to
the owner.** (A HAT peer decodes about 10-20 % slower than the `pi4_batch_neon` model on large bursts, which k 1.5 absorbs; an H3 peer, 5 x slower, is covered by neither, as stated in task 0080.)
