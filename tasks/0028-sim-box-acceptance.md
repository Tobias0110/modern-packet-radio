# Task 0028: test the remote simulation box before it is used for real work (do this first, before task 0027's simulations)

Background: `docs/sim-box-procedure.md` (owner's description of the box, 2026-10-27) and `CLAUDE.md`, section "Simulation box". Purpose: find out that it works, how much faster it is, and that the results are the same as on the PC, before long sweeps are trusted to it.

1. **Environment:** `ssh sim-box 'cd /work/modern-packet-radio && python3 -m pytest -q'` after a `sim-start` sync; report passed / failed / skipped and the run time against the PC's 5 minutes (the suite still has hardware tests that are skipped or deselected: say which). Missing packages: `ssh sim-box pip install NAME`, add them to `requirements.txt`, tell the owner.
2. **Same result as the PC:** one small point of a seeded simulation (for example one cell of `sim/fec_sweep.py` and one burst set of `sim/impulse_sim.py`) run locally and on the box with the same seed and different `--jobs`; the result files must be identical (the seeds come from `modem.parallel.spawn_seeds`, so they must). Report any difference; do not use the box for anything that differs.
3. **Speed:** one real piece of work of task 0027 (the adjacent-channel sweep of item 1, or the sim of task 0025 `sim/impulse_sim_layouts.py`) with `--jobs 54` on the box against `--jobs` (cores) on the PC, same inputs; report both run times and the speed-up, and the PC's core count. Check that the default `--jobs` of the scripts (all cores of the machine they run on) is overridden by `sim-start`'s `--jobs 54`, and that `MODEM_JOBS` is handled the same way on the box.
4. **What is synced:** list what `sim-start` sends to the box and what is left out (the box is under the owner's full control, so private files need no exclusion, but untracked local files must arrive when a simulation needs them, for example `bench/station.local.json` or a recorded impulse library; say how to send such a file). No credentials on the box.
5. **Handling:** run `job ls`, `job tail`, `job wait`, `job stop` once each on a harmless job, `sim-sync-down` of a small result, and note the real latency of each; write the findings (including the rule of thumb "move it when the run is longer than 5 minutes and splits into independent pieces") into `docs/sim-box-procedure.md` as an appendix "Findings of task 0028" (keep the owner's text unchanged above it).
6. Result in `docs/test-plan.md`; list questions to the owner if anything is unclear (credentials are never to be requested in the repository).

Rules: no radio work, no transmission, nothing outside `/work` on the box, no credentials in the repository or on the box.

**Status (Claude Code):** Done 2026-10-27: appendix of `docs/sim-box-procedure.md`, `docs/test-plan.md` section "Task 0028".
