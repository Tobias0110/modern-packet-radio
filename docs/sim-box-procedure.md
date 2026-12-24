# Procedure: move a simulation to the sim box

Decision (Claude Code decides, per task):
- Move it when the expected run time on the PC is more than about 5 minutes AND the work splits into independent pieces (`--jobs`, SNR points, profiles, seeds). Moving costs a few seconds.
- Keep it local when it needs hardware (SoapySDR/Lime, RTL-SDR, FSU, switch, GPS; check the script header, `--dry-run` variants are fine), when it is a quick test, or when it needs interactive input.
- Serial scripts only gain if you split them yourself (one process per SNR point, K, profile or seed). A single-core run is not faster on the server.

Steps (from the repo root on the PC; every ssh call returns quickly):
1. Start (syncs code, then starts a detached job with `MODEM_JOBS=54`, so `modem.parallel` takes 54 cores without `--jobs`; `sim-start` refuses while another job with more than 8 processes runs, `--force` overrides; one 54-job run at a time):
   `sim-start NAME python3 -m analysis.v1_sweep_sim --frames 300 --out analysis/results/v1_sim_remote`
2. Check: `ssh sim-box job ls` and `ssh sim-box job tail NAME 30`
3. Wait (returns after at most 90 s with "still running"; repeat): `ssh sim-box job wait NAME 90`
4. Fetch when it printed `exit 0`: `sim-sync-down analysis/results/v1_sim_remote` (from the repo root; since task 0029 the first argument is taken as the repo only when it contains `CLAUDE.md` and `modem/`)
5. Sanity check: before trusting a long remote sweep, compare one small point against a local run with the same seed. Then continue as with local results (commit only small summaries, see Housekeeping rules).
6. Cancel: `ssh sim-box job stop NAME`

Examples
- Process-pool script: as in step 1.
- Serial script, one process per independent case:
  `sim-start --cwd sim fec2000 python3 fec_sweep.py 2000` and `sim-start --cwd sim fec160 python3 fec_sweep.py 160`
  (2 cores only, but both cases run at the same time).
- `sim/run_all.sh` grid: 18 independent points of run3.py + cmp2.py run in parallel instead of the serial loop:
  ```
  sim-start --cwd sim grid bash -c 'for p in ALPINE STRESS; do for g in -5 0 5 10 15 20 25 30 35; do echo "python3 run3.py $p 100 $g && python3 cmp2.py $p 100 $g"; done; done | xargs -P 18 -I{} bash -c "{}" && python3 ana2.py && python3 dop.py && python3 uhf.py'
  ```
  then `sim-sync-down sim`. Check first that no two points write the same file (the README names `part_<profile>_<snr>.npz` and `p2_<profile>_<snr>.npy`, one per point).
- Timing: `/usr/bin/time -v python3 ...` (package `time`, in the image since 2026-10-28), or `bash -c 'time ...'`.
- New package: `ssh sim-box pip install NAME`, and add it to requirements.txt.
- Environment check after any change: `ssh sim-box 'cd /work/modern-packet-radio && python3 -m pytest -q'`.

Never: touch anything outside /work, run radio or analyzer code there, or put a passphrase or other credentials on the box.

## Appendix: findings of task 0028 (Claude Code, 2026-10-27)
- **Environment:**
  - Box: 56 cores (`os.sched_getaffinity`; cgroup limit 56 CPUs), Python 3.12.16, NumPy 1.26.4, SciPy 1.17.1.
  - PC: 4 cores, Python 3.14.4, NumPy 2.3.5, SciPy 1.16.3.
  - The box sets `OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1` and `MKL_NUM_THREADS=1`, which is why `nproc` prints 1 there.
  - Test suite on the box: 416 passed, 1 skipped (`tests/test_trace.py`: emulator results not present, the same on the PC), 9 deselected (the `slow` statistical tests, `pytest.ini`), in 3 min 37 s. The PC needs 5 min 3 s. No package was missing.
- **Same results:** byte-identical result files on the PC (`--jobs 4`) and on the box (`--jobs 54`, `--jobs 3`, `--jobs 7`):
  - `sim/fec_sweep.py 160` (all 12 cells);
  - `sim/impulse_sim.py --part 5 --bursts 4`;
  - `sim/impulse_sim_layouts.py --bursts 4`;
  - `--bursts 20` against the committed PC result `analysis/results/blanker_20261026/sim_layouts.json`.

  The different NumPy / SciPy versions do not change the results of these scripts.
- **Speed:** a box core is about half as fast as a PC core (`sim/impulse_sim_layouts.py`: 2.56 s of CPU per burst on the box, 1.26 s on the PC). The same task 0025 simulation (2880 bursts) takes 143 s on the box with `--jobs 54`, against about 905 s on the PC with 4 cores (measured on the 4-burst set: 181 s). **That is a speed-up of about 6.**
  - Small runs gain less: `fec_sweep.py 160` has only 12 cells, 8.2 s against 10.8 s.
  - The test suite is mostly serial: 1.4x.
- **`--jobs`:** `sim-start` does **not** add `--jobs 54`. Without it the scripts take all 56 cores of the box (`modem.parallel.default_jobs`). Always pass `--jobs 54`, or start with `env MODEM_JOBS=54 ...` (`MODEM_JOBS` is honoured on the box as on the PC). **Run one 54-job run at a time.** Two at once exceed the limit and slow each other down (in this test I once ran two together, by mistake).
- **What `sim-sync-up` / `sim-start` send:** the whole repo folder, including untracked and git-ignored files (recordings, `bench/station.local.json`, `sync/`, `tools/remote-sim/`). Only `.git/`, `__pycache__/`, `.pytest_cache/` and `.venv/` are skipped.
  - Stale files: see "Sync leaves no stale files (task 0096)" below; since task 0096 a file that git moved or deleted is removed on the box too.
  - A new recording or library is sent by the next `sim-start` automatically. A single file can be sent with `rsync -az FILE sim-box:/work/modern-packet-radio/FILE`.
  - `sim-sync-down` fetches `analysis/results` and `sim` by default (or the given paths). It skips `*.cf32` / `*.cu8` / `*.sigmf-data` and never overwrites a newer local file.
  - No credentials were found in the repo folder. `tools/remote-sim/` contains only `.env.example` with server settings.
- **Latency:** `sim-start` 0.4 s with nothing to sync; `job ls` 0.08 s; `job tail` and `job stop` 0.02 s; `job wait NAME N` returns after N + 1 s while the job runs; `sim-sync-down` of a small file 0.06 s. A stopped job shows "exit unknown" in `job wait` and "killed/unknown" in `job ls`.
- **Rule of thumb confirmed:** move a run when it takes more than about 5 minutes on the PC and splits into independent pieces. Moving costs about a second. Expect about 6x for process-pool scripts with hundreds of tasks or more, and less for few cells or serial code.
- **No `/usr/bin/time` on the box** (found in task 0027): use the shell keyword, `bash -c 'time python3 ...'`. If you want it, it can be added to the image (`apt-get install time`).
- **`sim-sync-down` pitfall:** when the first argument is an existing local directory it is taken as the repo folder (`[ -d "$1" ]`). So `sim-sync-down analysis/results/X` copies the box's whole `analysis/results` and `sim` *into* `analysis/results/X` once `X` exists locally. The first call works only because `X` does not exist yet. Always give the repo explicitly: `sim-sync-down . analysis/results/X`. A fix for the owner's script: treat the first argument as the repo only when it contains `CLAUDE.md`, as `sim-sync-up` already checks.

## Appendix: changes of task 0029 (Claude Code, 2026-10-28)
- `sim-start` exports `MODEM_JOBS=54` to every job unless the caller's environment sets `MODEM_JOBS` (checked: `default_jobs()` gives 54 on the box, 7 with `MODEM_JOBS=7 sim-start ...`). Scripts with an explicit `--jobs` keep it.
- `sim-start` counts the processes of every running job (its process group) and refuses to start while one has more than 8 (prints job and count); `--force` starts anyway. Tested with a 12-process dummy job.
- `sim-sync-down` takes the first argument as the repo folder only when it contains `CLAUDE.md` and `modem/`, and stops with an error when the current folder is not the repo. `sim-sync-down analysis/results/X` now works when `X` exists (the pitfall above is fixed).
- `/usr/bin/time` is now present on the box.

## Appendix: the test suite in parallel with pytest-xdist (task 0092 T, Claude Code, 2026-12-13)
- Virtual environment `/work/venv-xdist` (pytest 9.2, pytest-xdist 3.9; `opt_venv.pth` points to the box's `/opt/venv` for NumPy / SciPy). Not installed on the PC (4 cores).
- Start (one job at a time, check `ssh sim-box job ls` first): `sim-start NAME env MODEM_JOBS=1 /work/venv-xdist/bin/python -m pytest -q -n 54 --dist loadgroup -p no:cacheprovider --junitxml=analysis/results/X/box.xml --basetemp=/work/pt-NAME`. `MODEM_JOBS=1`: no nested pools under 54 workers. Fetch with `sim-sync-down . analysis/results/X` (the repo argument first; the call fetches `analysis/results` of the box as a whole, including other jobs' result folders).
- The serial groups (`tests/conftest.py`, markers `xdist_group`, no effect without xdist): `cpp_asan` (the two sanitizer tests and the framework runner share the session fixture `asan_build`), `cpp_cross`, `spike_build` (`cpp-spike/build`, docker image), `cpp_release` (the built `modem_server` / `stageb_convert` directories).
- Result on 2026-12-13: 2484 tests, 21 min against 39 min serial on the box; the same ids and outcomes as the serial run on the box. The box is not the acceptance gate: it has no docker and a different glibc (binaries built on the PC do not start there), NumPy 1.26 against 2.3 (hash tests), and 32 failed + 25 errors + 8 skipped in both modes come from that. `test_find_existing::test_fast` (2 s budget) fails under 54 workers.

## Sync leaves no stale files (task 0096)
`sim-sync-up` (called by `sim-start`) used to leave a file on the box that git had moved or deleted (task 0095: stale `cpp/src/rx/burst_queue.*` made a box build fail with duplicate test names). Now:
- The box keeps a manifest `/work/modern-packet-radio/.sync-manifest`: what the last sync sent (`git ls-files` plus untracked files that are not ignored, existing files only). After the rsync the sync deletes exactly the paths that are in the old manifest and not in the new one. Only files that once came from here can go; results, logs, `cpp/build*` directories, `analysis/results`, `sim` result files, `__pycache__`, recordings and files made on the box are never in a manifest, and `tools/sync_manifest.py` refuses them (and any path outside the repository root) a second time by pattern. The deleted paths are printed.
- First run on a box without a manifest: the files found by the check below (source suffixes only) are removed and listed, then the manifest is written.
- `sim-sync-up --check` sends nothing and lists the files in the source trees (`cpp/src cpp/tools cpp/tests cpp/generated cpp/test_framework tests tnc modem sim apps tools docs`) that the working tree does not have; exit 1 if there are any. `sim-start` runs it after the sync and prints a warning with the list.
- Tests: `tests/test_sync_stale_0096.py` (delete-list logic, the 0095 case, a scratch directory as the box: `SIM_BOX_HOST=local SIM_BOX_ROOT=DIR`).
- `nano-sync-up` / `raspi-sync-up` (the boards) are not part of this.
