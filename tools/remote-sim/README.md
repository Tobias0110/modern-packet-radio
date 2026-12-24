# Simulation container for modern-packet-radio

SSH-only container on the server. Claude Code connects to the container (`ssh sim-box`), never to the Docker daemon.
Not tested on a live Docker host here (the Python dependency set and the test suite were verified in a fresh Python 3.12 environment, the `job` helper was run locally).

## 1. On your PC
```bash
./client/setup-client.sh SERVER_LAN_IP        # creates ~/.ssh/id_ed25519_simbox and the "sim-box" entry in ~/.ssh/config
```
It prints the public key. Copy the files to the server, for example `scp -r remote-sim you@SERVER:~/` and put the key there:
```bash
ssh you@SERVER 'cat > ~/remote-sim/authorized_keys' < ~/.ssh/id_ed25519_simbox.pub
```
Put `client/sim-start`, `client/sim-sync-up` and `client/sim-sync-down` somewhere on your PATH (for example `~/bin`).

## 2. On the server
```bash
cd ~/remote-sim
cp .env.example .env && nano .env              # BIND_IP, CPUS, MEM_LIMIT, WORK_DIR, SIM_UID
sudo mkdir -p /srv/sim-work && sudo chown 1000:1000 /srv/sim-work      # same UID as SIM_UID
docker compose version                         # if missing: apt install docker-compose-v2 (Debian 13) or the compose plugin
docker compose up -d --build
docker compose logs --tail 20                  # expect: "Server listening on 0.0.0.0 port 22"
```

## 3. Test from the PC
```bash
ssh sim-box 'whoami; nproc; python3 -c "import numpy, scipy; print(numpy.__version__)"; nproc --all'
cd ~/path/to/modern-packet-radio && sim-sync-up
ssh sim-box 'cd /work/modern-packet-radio && python3 -m pytest -q'       # 310 passed, 1 skipped expected
ssh sim-box job start demo python3 -m analysis.v1_sweep_sim --frames 20 --jobs 48 --out /work/demo_out
ssh sim-box job ls
```
Note: `nproc` prints 1 here because the container sets OMP_NUM_THREADS=1 (nproc obeys it). Use `nproc --all`. The CPU limit is enforced by Docker: `docker stats packet-radio-sim` on the server.

## What protects the host
- No Docker socket, no `docker` group, not privileged, one bind mount (`/work`).
- sshd: key only, user `sim` only, no root login, no forwarding of ports, agent or X11.
- All capabilities dropped except those sshd needs for root inside the container; the `sim` session has none, and `no-new-privileges` blocks setuid tricks.
- CPU, memory (no swap), PIDs and shm limits; low CPU share, so your other containers win under load.
- SSH port published on the LAN address only.
- Host key stored in a named volume (stable across recreation). `docker compose down -v` resets it.

Remaining risks: a rootful Docker daemon means a kernel or runtime exploit from inside the container would land as root. Keep Docker and the kernel updated. Stronger option: a rootless Podman/Docker instance just for this container.

## LAN access from the container
Not restricted: the R&S FSU sits on a separate network card of the PC, not on the server's LAN, so the container cannot reach it. Add iptables rules for the subnet 172.28.50.0/24 later if you want it.

## Everyday use
```
sim-sync-up                                     # code and small inputs to /work/modern-packet-radio (copies the whole folder including git-ignored files, never deletes, never overwrites newer remote files)
ssh sim-box job start NAME <command...>         # detached, log in /work/jobs/NAME.log
ssh sim-box job ls | job tail NAME 40 | job wait NAME 300 | job stop NAME
sim-sync-down analysis/results/<folder>         # results back
docker compose down / up -d                     # restart; /work survives, the rest is fresh
docker compose build --no-cache                 # after changing requirements-container.txt
```
Add `CLAUDE-remote-sim.md` to the repo's `CLAUDE.md` so Claude Code knows the workflow.

## If SSH login fails
`docker compose logs`: `Permission denied (publickey)` means the key in `./authorized_keys` differs from the PC's `.pub`; `Missing privilege separation directory` or `chroot` errors mean a capability is missing (SYS_CHROOT is in the list); `account is locked` means `usermod -p '*'` did not run (rebuild).
