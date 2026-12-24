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
