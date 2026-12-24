## Remote simulation box (append to CLAUDE.md)

Long simulations run on the server container `sim-box` (about 50 cores, no radio hardware), not on this PC.
- Access: `ssh sim-box <command>` (key already set up, no passwords). File transfer: `sim-sync-up` (repo to container), `sim-sync-down [PATH ...]` (results back). The repo lives at `/work/modern-packet-radio` in the container.
- Only touch `/work` there. Do not try to reach other hosts or the Docker host from the container. Never run anything that needs radio, switch or analyzer hardware there; those stay local (CLAUDE.md hardware rules still apply).
- Run long jobs detached so the call returns: `ssh sim-box job start NAME python3 -m analysis.v1_sweep_sim --jobs 48 ...`, then `ssh sim-box job ls`, `job tail NAME 40`, `job wait NAME 300`, `job stop NAME`. Logs are in `/work/jobs/`.
- Parallelism: most sweeps use `--jobs N` (ProcessPoolExecutor, default 4): use `--jobs 48` there. `sim/fec_sweep.py` and `sim/run_all.sh` are serial; start several instances in parallel (one per K, profile or SNR point). Threads per process are fixed at 1 (OMP_NUM_THREADS=1).
- Python packages: allowed to `pip install` into the container venv (`/opt/venv`). If requirements.txt changed: `ssh sim-box pip install -r /work/modern-packet-radio/requirements.txt`. Keep it reproducible: add new packages to requirements.txt too.
- After a run: `sim-sync-down analysis/results/<folder>` and commit only small summary files (see Housekeeping rules).

- Which tasks to move and how (decision rule, examples, polling): `PROCEDURE-move-task.md` (keep it in the repo, for example under `docs/`). Helper: `sim-start [--force] [--cwd SUBDIR] NAME CMD...` syncs and starts a job in one step (with `MODEM_JOBS=54`; refuses while another large job runs).
