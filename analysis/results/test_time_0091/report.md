# Test time, task 0091 part T

Summary (5 lines):
1. Run time before 61 min (2391 passed, 5 skipped, last full run); this run **4065 s (1:07:44)**, 1 failed / 2390 passed / 5 skipped / 17 deselected. Nothing was made faster (no test changed); the PC was shared with other agents (qemu, hardware tools), so this is an upper figure.
2. Top consumers: `tests/test_cpp_module.py` = 3019 s = **74 %** of the run (9 tests): the test-framework runner 1395 s, NEON build under qemu 648 s, sanitizer unit tests 498 s (scalar) and 449 s (vext). Every Python simulation test is below 61 s.
3. Stamp: `tools/test_stamp.py` (`run` / `write` / `check`), `sync/.test-stamp`, used by `tools/sync-report.sh`: a repeated sync report on the same clean tree no longer re-runs the 61-68 min suite. Not written by this run (the run failed and the tree was dirty).
4. Parallel: **not possible here, `pytest-xdist` is not installed** (not installed by me; the owner would run `pip install pytest-xdist`, Ubuntu package `python3-xdist`); the PC has 4 cores, and 74 % of the time is four C++ tests that already use `--jobs 4`, so xdist would gain little (design below).
5. Candidates to shorten: **9** (list in section 5, nothing changed).

Existing: `python3 tools/find_existing.py test time duration` found no test-time tool (only unrelated task / analysis hits). Reused: the sync-report stamp feature extends `tools/sync-report.sh` (one line), `tools/make_index.py --check` and the existing `pytest.ini` deselection of `slow` were left as they are; git plumbing only.

## Full run (T.2)

`python3 -m pytest -q --basetemp=/home/tobias/.cache/pytest-0091 --durations=40 --junitxml=...` on tree d01232f plus uncommitted files of other agents:

    1 failed, 2390 passed, 5 skipped, 17 deselected in 4064.70s (1:07:44)

The one failure is **not caused by part T**: `tests/test_make_index.py::test_index_current` (docs/INDEX.md says "Tasks (tasks/NNNN-slug.md, 90)", the tree has 91 task files since the planning-update-79 commit 087f059 added task 0091). Fix: `python3 tools/make_index.py` and commit (main session; not touched here). Without it the run would be 2391 passed, 5 skipped as before (+3 new stamp tests, which were added after the collection started).

### Per file (junit, top 25; total 4061 s over 2396 tests; 47 tests above 5 s add up to 3616 s = 89 %, 173 tests above 1 s = 3900 s = 96 %)

| file | tests | seconds | share |
|---|---:|---:|---:|
| tests/test_cpp_module.py | 9 | 3019 | 74.3% |
| tests/test_hat_0089.py | 34 | 129 | 3.2% |
| tests/test_doppler_check.py | 4 | 119 | 2.9% |
| tests/test_rx_v3b_0090.py | 11 | 63 | 1.6% |
| tests/test_viterbi_port_0070.py | 2 | 60 | 1.5% |
| tests/test_power_trace.py | 7 | 36 | 0.9% |
| tests/test_hat_txcal.py | 37 | 34 | 0.8% |
| tests/test_field_check.py | 9 | 31 | 0.8% |
| tests/test_tx_port_0072.py | 2 | 31 | 0.8% |
| tests/test_spike_tx_adapter.py | 3 | 30 | 0.7% |
| tests/test_site_position.py | 34 | 30 | 0.7% |
| tests/test_rx_calibration.py | 10 | 29 | 0.7% |
| tests/test_hat_group5.py | 27 | 27 | 0.7% |
| tests/test_onair_report.py | 6 | 22 | 0.5% |
| tests/test_analysis.py | 8 | 20 | 0.5% |
| tests/test_fillplan.py | 320 | 19 | 0.5% |
| tests/test_iqloop_0086.py | 6 | 18 | 0.4% |
| tests/test_rate_adapter_0067.py | 8 | 17 | 0.4% |
| tests/test_hat_group4.py | 29 | 15 | 0.4% |
| tests/test_hat_0090_fsu.py | 29 | 15 | 0.4% |
| tests/test_filexfer_transport.py | 20 | 12 | 0.3% |
| tests/test_exchange_definition_0088.py | 16 | 12 | 0.3% |
| tests/test_frame_v1.py | 35 | 11 | 0.3% |
| tests/test_listen.py | 10 | 10 | 0.2% |
| tests/test_hat_0090.py | 9 | 10 | 0.2% |

### The 40 slowest (pytest --durations=40, seconds)

    1395.16s call     tests/test_cpp_module.py::test_test_framework_runner
    647.55s call     tests/test_cpp_module.py::test_cpp_neon_build_under_qemu
    498.21s call     tests/test_cpp_module.py::test_cpp_unit_tests_under_sanitizers[scalar]
    449.38s call     tests/test_cpp_module.py::test_cpp_unit_tests_under_sanitizers[vext]
    60.60s call     tests/test_hat_0089.py::test_image_on_the_fake
    40.54s call     tests/test_doppler_check.py::test_chain_known_doppler[13.4->60 km/h]
    39.83s call     tests/test_doppler_check.py::test_chain_known_doppler[5.0-30-60 km/h]
    36.50s call     tests/test_hat_0089.py::test_tank_on_the_fake_and_its_jump_stop
    30.99s call     tests/test_viterbi_port_0070.py::test_report_counts
    29.77s setup    tests/test_spike_tx_adapter.py::test_dc_gain
    29.42s call     tests/test_doppler_check.py::test_stationary_run_has_no_moving_windows
    29.12s setup    tests/test_tx_port_0072.py::test_quick_run_passes
    28.87s call     tests/test_viterbi_port_0070.py::test_same_generator_and_zero_mismatches
    27.78s call     tests/test_cpp_module.py::test_cpp_rx_vectors_are_current
    17.58s setup    tests/test_rx_calibration.py::test_chain_step
    12.52s call     tests/test_rx_v3b_0090.py::test_c_thresholds_do_not_move[ALPINE-QPSK 1/2-5.9]
    11.54s call     tests/test_rx_v3b_0090.py::test_a_study_cases_sinr_gain
    10.50s call     tests/test_rx_v3b_0090.py::test_c_thresholds_do_not_move[None-QPSK 1/2-3.4]
    10.09s call     tests/test_hat_0089.py::test_mixer_on_the_fake
    9.84s call     tests/test_tnc_aggregate.py::test_main_quick_writes_results
    9.81s call     tests/test_hat_txcal.py::test_burst_refuses_under_a_fake_environment[22: op -- pd | lo // GPIO22 = output\n23: op -- pd | lo // GPIO23 = output-pinctrl does not show]
    9.62s call     tests/test_tx_build_model_0075.py::test_table_reproduces_the_0073_batch_column
    9.47s call     tests/test_hat_txcal.py::test_burst_refuses_under_a_fake_environment[22: ip pd | lo\n23: ip pd | lo-pinctrl does not show]
    9.20s call     tests/test_doppler_check.py::test_no_gps_unchanged
    9.20s call     tests/test_field_check.py::test_jobs_equal
    9.19s call     tests/test_hat_pa.py::test_every_sequence_keeps_the_rule
    8.83s setup    tests/test_onair_report.py::test_report_sounder_without_card_or_calibration
    8.80s call     tests/test_excerpts.py::test_excerpt_receiver_results
    8.72s call     tests/test_onair_report.py::test_report_from_recording_input
    8.39s setup    tests/test_rx_calibration.py::test_onair_report_uses_per_setting_offset
    8.13s call     tests/test_rx_v3b_0090.py::test_d_goodput_monotonic_in_burst_length[STRESS-25.0-2.0]
    7.63s call     tests/test_fading_synth.py::test_fading_per_follows_simulation_fast
    7.62s call     tests/test_power_trace.py::test_jitter_1db_silent_flutter_3db_warns_without_step_storm
    7.54s call     tests/test_power_trace.py::test_3db_step_is_below_and_4db_above_the_limit
    7.27s call     tests/test_hat_txcal.py::test_burst_refuses_under_a_fake_environment[22: op -- pd | hi // GPIO22 = output\n23: op -- pd | lo // GPIO23 = output-not hat_pa.py run]
    6.59s call     tests/test_rx_v3b_0090.py::test_d_goodput_monotonic_in_burst_length[ALPINE-30.0-5.0]
    6.19s call     tests/test_overload.py::test_field_check_flags_clipped_stretch
    5.93s call     tests/test_rx_v3b_0090.py::test_c_thresholds_do_not_move[ALPINE-16-QAM 2/3-13.8]
    5.69s call     tests/test_iqloop_0086.py::test_v_seeded_runs_repeat
    5.62s call     tests/test_power_trace.py::test_steady_signal_no_warning

Answer to "sanitizer test or slow simulations?": the **C++ tests dominate** (build + run of the ASan/UBSan and qemu variants: 2990 s of the 3019 s in `test_cpp_module.py`, plus 28 s of vector checks). The time-out of 900 s of the runner test is not reached by a single subprocess, but the test as a whole took 1395 s (it builds `native-asan-vext` then runs three programs, each with its own 900 s limit); on an idle PC the former figure was about 307-327 s for the ASan `modem_tests --skip slow` alone. Slow Python simulations are the second group but small: hat_0089 fakes 129 s, doppler_check 119 s, rx_v3b_0090 63 s, viterbi_port_0070 60 s.

## Reuse stamp (T.1)

- `tools/test_stamp.py`: `run [pytest args]` runs the FULL suite and writes `sync/.test-stamp` only if pytest passed AND the tree was clean and HEAD unchanged at start and end; `write SUMMARY SECONDS` (by hand, clean tree only); `check` prints "full test suite: reused from the full run of <time>, same tree" plus the stored summary and exits 0, otherwise exits 1.
- The stamp holds tree hash (`git rev-parse HEAD^{tree}`), summary line, seconds, time. Clean = empty `git status --porcelain` (ignored files do not count). A different tree, a dirty tree (also untracked files) or a missing / unreadable stamp -> the suite runs as before.
- `tools/sync-report.sh`: the test line is now `python3 tools/test_stamp.py check || python3 -m pytest -q | tail -6` (nothing else changed). `sync/` was already git-ignored.
- Test: `tests/test_test_stamp.py` (3 tests, temporary git repo: clean same tree reused incl. ignored file, dirty / untracked not reused and not stamped, other tree not reused).
- **How the owner writes the stamp:** on a clean committed tree, `python3 tools/test_stamp.py run --basetemp=/home/tobias/.cache/pytest-tmp` (one command, full suite, stamp on success). Then `tools/sync-report.sh` reuses it. Commit everything first: any later change (even a doc) invalidates the stamp by design.

## Parallel run (T.3)

`python3 -c "import xdist"` -> ModuleNotFoundError. Not installed, nothing installed. Package: `pip install pytest-xdist` (Ubuntu: `sudo apt install python3-xdist`). PC: 4 cores (`nproc`), so at most `-n 2` would leave 2 cores free.

Proposed design (not run):
- Serial group (`@pytest.mark.xdist_group("cpp")`, run with `--dist loadgroup`): the four `test_cpp_module.py` build / run tests. `test_cpp_unit_tests_under_sanitizers` and the NEON test call `cpp/build.py test|cross-test` which build into the shared `cpp/build/` tree (and the docker image), so two of them at once, or one next to a developer's own C++ build, collide; they already use `--jobs 4`. `test_test_framework_runner` uses its own `tmp_path` build, so it could run in parallel with the others on a machine with enough cores.
- Tests to check for shared fixed paths before enabling: everything under `tests/test_hat_*` (fake-environment scripts), `test_onair_report`, `test_excerpts`, `test_field_check::test_jobs_equal` (uses `modem/parallel.py` pools: nested parallelism, would need `MODEM_JOBS=1`), `test_make_index` / `test_cpp_*_current` (read the repo tree, must not run while another worker writes it).
- Expected gain on 4 cores: small. The 3019 s of C++ stay serial-ish and bound the wall time (the longest single test is 1395 s); the other 1040 s could shrink to about 350-500 s with `-n 2`, i.e. 4065 s -> about 3500 s at best. On the sim-box (54 cores) the same design would run in about 1400 s, the length of the longest test.
- No set comparison with the serial run was possible (nothing to compare); it needs the same passed / skipped numbers (2391 + 3 new, 5 skipped).

## Development loop (T.4)

`tools/test_touched.py [--list] [-- pytest args]`: takes `git diff --name-only HEAD` plus untracked files, maps a touched `x.py` to `tests/test_x.py` and to every test file that imports module `x`, a touched `tests/test_*.py` to itself, lists everything else as unmapped (docs, C++, shell). Docstring says: development loop only, the full suite stays the acceptance gate and is mandatory before a release.

## Candidates to shorten (T.5; nothing changed, the owner decides)

Measured time is from this run (PC shared with other agents, so about 10-30 % high). Risk = risk to the protection if shortened.

| # | test | time | what it protects | idea | risk |
|---|---|---:|---|---|---|
| 1 | `test_cpp_module.py::test_test_framework_runner` | 1395 s | the test framework's own behaviour (failing example, isolate, unknown suite) | it builds `native-asan-vext` in its own tmp dir although `test_cpp_unit_tests_under_sanitizers[vext]` builds the same configuration; reuse that build (session fixture) or run it with a ccache | low if the build is shared; the runs themselves stay |
| 2 | `test_cpp_neon_build_under_qemu` | 648 s | NEON kernels bit-exact against scalar (the board budget path) | qemu run of the whole suite; a smaller "fast" subset in the default run, the full qemu run before a release only | medium (NEON regressions found later) |
| 3 | `test_cpp_unit_tests_under_sanitizers[scalar]` | 498 s | scalar reference under ASan / UBSan | share the ASan build with candidate 1 | low |
| 4 | `test_cpp_unit_tests_under_sanitizers[vext]` | 449 s | production kernel under ASan / UBSan | same | low |
| 5 | `test_hat_0089.py` (34 tests, `test_image_on_the_fake` 61 s, tank 37 s, mixer 10 s) | 129 s | HAT register image and tank model against the fake | smaller state sweeps | low-medium |
| 6 | `test_doppler_check.py` (4 tests, two 40 s chains, 29 s, 9 s) | 119 s | Doppler chain at known speeds | shorter synthetic runs | medium (calibration of the moving-window detector) |
| 7 | `test_rx_v3b_0090.py` (11 tests, thresholds 12 / 10 / 6 s, A study 12 s, D 8 s) | 63 s | V3b equaliser: thresholds do not move, goodput monotonic | fewer Monte-Carlo trials | medium (statistical power) |
| 8 | `test_viterbi_port_0070.py` (31 + 29 s) | 60 s | zero mismatches of the Viterbi port vs the generator | fewer codewords | medium (bit-exactness evidence) |
| 9 | slow set-ups: `test_spike_tx_adapter::test_dc_gain` 30 s, `test_tx_port_0072::test_quick_run_passes` 29 s, `test_rx_calibration::test_chain_step` 18 s, `test_cpp_rx_vectors_are_current` 28 s | 105 s | spike adapter, TX port quick run, RX calibration chain, vector files current | module-scoped fixtures that reuse a result between tests of the same file | low |

Total of candidates 1, 3, 4 (shared build): not measured, the saving is one ASan build of `modem_tests` (about 100-200 s at 4 jobs, my estimate, to be measured).

Raw outputs (junit XML, log) stay in `/home/tobias/.cache/` and are not committed.
