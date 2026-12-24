# image/nanopi: the operating-system configuration of the test board and of the shipped modem image

Task 0062 item 1 (planning update 52, owner 2026-11-08). Board: NanoPi NEO Core (H3), Armbian 26.11 trixie nightly, kernel 6.18.60-current-sunxi, host `nano`.

## Rules
- **Every change to the board's OS is made here first** (CLAUDE.md "Test board"): packages, kernel arguments, limits, sudoers, services, overlays, governor. It reaches the board only through `apply.sh`, run by the owner as root. The final image is built from this tree.
- Claude Code has no root: it writes the tree, runs `apply.sh --check` and `verify.sh` as `klaus` (read-only), and tells the owner what to apply.
- `files/` holds files exactly as they must appear on the image, at their absolute path below `files/`. Mode: 0440 for `/etc/sudoers.d/*`, 0644 otherwise, owner root:root.
- `kernel-args.txt`: tokens that must be in `extraargs=` of `/boot/armbianEnv.txt` (Armbian's `boot.scr` appends `extraargs` to the kernel command line).
- `packages.txt`: packages beyond the Armbian image, with scope `image` (shipped modem), `test` (test board only) or `i2s` (only with `--with-i2s`).
- `i2s/sx1255-i2s0-loopback.dts`, `i2s/i2s0-loop.sh`: **H3 master, loopback only, NOT the SX1255 configuration** (task 0063 item 2, 2026-11-10). Applied with `apply.sh --with-i2s-loopback`, which is **exclusive** with `--with-i2s` (both together are refused; each replaces the other in `user_overlays=`). See "I2S loopback" below.
- `i2s/sx1255-i2s0.dts`: the I2S0 overlay. **Not applied yet, SX1255 absent.** Applied only with `apply.sh --with-i2s` when the owner wires I2S0 on J2.
- `i2s/sx1255-i2s0-slave32.dts`: SX1255 slave overlay with 32-bit slots at 150 kS/s for the HAT (task 0068 item 4). **Not applied.** Compiles cleanly with `dtc -q -@` 1.7.2 on the PC (2026-11-16, same command as `apply.sh`). `apply.sh --with-i2s-slave32`, exclusive with `--with-i2s` and `--with-i2s-loopback`; never without the HAT connected and configured.
- `apply.sh` is idempotent. Before replacing a file it keeps the old one once as `<file>.orig-0062`, including `/boot/armbianEnv.txt`.

## How the owner applies it
On the PC (copies the tree to `/home/klaus/work/image/nanopi` on the board):

    tools/nano-board/nano-sync-up image/nanopi

On the board, logged in as the admin user (root via sudo). The tree is first copied to a root-owned place, so that `klaus` cannot change what root runs:

    sudo rm -rf /root/image-nanopi && sudo cp -r /home/klaus/work/image/nanopi /root/image-nanopi && sudo chown -R root:root /root/image-nanopi
    sudo /root/image-nanopi/apply.sh --check --with-i2s-loopback   # shows what would change; changes nothing
    sudo /root/image-nanopi/apply.sh --with-i2s-loopback           # applies (current apply, task 0063)
    sudo reboot

Without the loopback option `apply.sh` applies only the kernel arguments, files and packages; `--with-i2s` (instead of `--with-i2s-loopback`) is for the SX1255 overlay, only when the SX1255 is wired.

Then from the PC: `ssh nano work/image/nanopi/verify.sh` (runs as `klaus`; run as root on the board it checks the `klaus` settings with `sudo -l -U klaus` and `su - klaus`). Exit code 0 means the board matches the tree.

## I2S loopback (task 0063 item 2): H3 master, loopback only
- `--with-i2s-loopback` installs `/boot/overlay-user/sx1255-i2s0-loopback.dtbo`, puts it in `user_overlays=` (removing `sx1255-i2s0` if present) and installs `/usr/local/sbin/i2s0-loop.sh`. **The H3 is clock master** (BCLK J2-17, LRCK J2-15 driven by the SoC); the real case (SX1255 master, H3 slave) is not tested by it.
- Wiring (already done by the owner): **J2 pin 19 (SDOUT, PA20) to J2 pin 21 (SDIN, PA21)**, nothing else.
- Slot width **32 bit, not 24**: with the H3 as master, 24-bit slots at 192 kHz give a wrong LRCK (256 kHz), because `sun4i_i2s_get_bclk_div` uses integer divisions (reason in the header of the dts). 24-bit samples travel in 32-bit slots (ALSA `S24_LE` or `S32_LE`).
- Dummy codec: `compatible = "test-codec"` (module `snd-soc-test-component`, `CONFIG_SND_TEST_COMPONENT=m`): the only mainline codec without a bus that has playback and capture, continuous rates and 24/32-bit formats; one ALSA card `loopback`, one PCM device for both directions (one duplex handle).
- Internal loopback (no pins): `sudo i2s0-loop.sh status|on|off` sets the LOOP bit of `I2S/PCM_CTL`; start both streams first, then `on` (the driver rewrites CTRL from its cache on every start and stop and clears the bit).
- Register dump (read only): `sudo i2s0-regs.sh NAME` while a stream runs writes `/tmp/i2s0-regs-NAME.txt` (CTL ... RXCHMAP, TXCNT/RXCNT 8 times, ALSA status, interrupts, dmesg lines). Installed by both I2S options.
- Driver rebind (experiment E6, task 0065 item 4a): `sudo i2s0-rebind.sh` with no stream open unbinds and binds `sun4i-i2s` for `1c22000.i2s`: the I2S0 bus reset is asserted by the driver's remove and deasserted by its probe, the register cache starts from the reset defaults, the ALSA card `loopback` goes away and comes back. Nothing else is touched. Installed by both I2S options.

## DMA interrupt to the I/O thread's core (task 0065 item 1b, jitter matrix step 8b)
- `i2s-dma-irq.service` + `/usr/local/sbin/i2s-dma-irq.sh` + `/etc/default/i2s-dma-irq` (`I2S_DMA_IRQ_CPU=2`, `I2S_DMA_KSOFTIRQD_FIFO=` empty = `ksoftirqd/N` stays SCHED_OTHER). **`apply.sh` installs the unit but does not enable it** (line `# apply.sh: install only` in the unit).
- On: `sudo systemctl enable --now i2s-dma-irq.service` (takes effect at once and at every boot). Off: `sudo systemctl disable --now i2s-dma-irq.service` (its `ExecStop` puts the interrupt back on cores 0-1 and `ksoftirqd/N` back to SCHED_OTHER; no reboot).
- It replaces `i2s-dma-irq-core3.*` of task 0064 (core 3 fixed); `apply.sh` removes those files (`obsolete.txt`).

## Memory lock of the real modem (task 0066 item 6): `shipped/`, not applied
- `shipped/` holds files for the **shipped image only**, at their absolute path below `shipped/`, like `files/`. `apply.sh` and `verify.sh` never read it; the test board does not get them. The image build copies them and replaces the placeholders.
- `shipped/etc/security/limits.d/90-modem-memlock.conf`: `memlock` 65536 kB (64 MiB) soft and hard for the placeholder `MODEM_SERVICE_USER`. `klaus` keeps the Armbian default (8 MB, `ulimit -l` 8192), unchanged.
- **The `limits.d` file only covers logins** (pam_limits). A systemd service ignores it: the modem's unit needs `LimitMEMLOCK=64M` and `LimitRTPRIO=80`. Both belong to the unit file once it exists.
- Sizing: what `mlockall(MCL_CURRENT)` locks in the modem process. The assumptions are stated; item 5 of task 0066 may lower the RX backlog cap, which only makes the first row smaller.

| part | assumption | MB |
|---|---|---:|
| RX ring, device format | 192 000 frames/s x 8 B (2 x 32-bit slots) x (backlog cap 1 s + 20 ms) | 1.6 |
| RX staging at the core rate | rate adapter output, 0.1 s x 226 400 x 8 B (complex float) | 0.2 |
| RX burst buffer | longest burst 3 s (automatic mode: 2414 B, QPSK 1/2 at 7.08 ksym/s, `docs/native-protocol.md`) x 226 400 x 8 B | 5.4 |
| receiver working set | peak RSS of the pipeline proxy `bench_pipeline` (PC, native build, 2026-11-15): 10 MB, including its code and its 1 s test signal | 10.0 |
| TX burst at the core rate | 3 s x 226 400 x 8 B | 5.4 |
| TX ring, device format | 3 s x 192 000 x 8 B (the whole longest burst, after the TX rate adapter) | 4.6 |
| thread stacks | 6 threads (I/O, RX core, TX build, link layer, host interface, housekeeping) x 256 kB, set explicitly | 1.5 |
| code, libc, libasound, heap rest | static binary and allocator slack | 4.0 |
| **sum** | | **32.7** |

  The limit is twice the sum (64 MiB of 512 MB): a limit, not an allocation. Not counted: the ALSA DMA buffers (kernel memory). **Two traps for the code** (Matthias's decision, noted here only): `mlockall(MCL_FUTURE)` locks every later mapping, and each thread's default 8 MB stack would then count in full (6 threads = 48 MB). The spike therefore uses `MCL_CURRENT` after allocating and touching its rings, and its rings had to shrink to 1 MB to fit `klaus`'s 8 MB (`board-spike-20261108.md` addendum 5 U7). With `MCL_CURRENT`, memory allocated later is not locked.

## What the board had on 2026-11-08 (read over ssh as `klaus`, read-only)
| item | found | source |
|---|---|---|
| image | Armbian 26.11.0-trunk nightly, `BOARD=nanopineo`, trixie, kernel 6.18.60-current-sunxi (`PREEMPT_NONE`, `HZ=250`, `CONFIG_CPU_FREQ_DEFAULT_GOV_ONDEMAND=y`, `CONFIG_RT_GROUP_SCHED=y`) | `/etc/armbian-release`, `/boot/config-*` |
| hostname | `nanopineo` (the PC reaches it as `nano` through its ssh config) | `/etc/hostname` |
| users | `service` (uid 1000, Armbian first-login user, admin), `klaus` (uid 1001, created 2026-11-06, groups dialout audio video plugdev gpio i2c spi ...) | `getent passwd`, `id` |
| rtprio | `klaus - rtprio 80` in `/etc/security/limits.d/99-klaus-rtprio.conf` (2026-11-08 18:22); `ulimit -r` = 80 | file |
| `rt_group_sched=0` | `extraargs=rt_group_sched=0` in `/boot/armbianEnv.txt` (2026-11-08 19:06); present in `/proc/cmdline` | file, `/proc/cmdline` |
| sudoers | `(ALL) NOPASSWD: /usr/bin/cpupower frequency-set -g performance` for `klaus`. Since 2026-11-10 only in `/etc/sudoers.d/90-klaus-cpupower` (the owner removed his line from `/etc/sudoers`, which was in place from 2026-11-08 12:49) | `sudo -l`, `stat` |
| packages installed by hand | 2026-11-04: `build-essential git python3 python3-dev python3-numpy linux-perf`; 2026-11-05: `linux-cpupower` (no `cpufrequtils`, which is EOL) | `/var/log/apt/history.log` |
| tuning profile | `sbc`, applied 2026-11-04 with `armbian-config`. It writes `/etc/sysctl.d/99-zz-armbian-tuning-profile.conf` (swappiness 100, dirty-page timers for flash endurance) | `/etc/default/armbian-tuning-profile` |
| overlays | `overlays=usbhost1 usbhost2`, `overlay_prefix=sun8i-h3`, `/boot/overlay-user/` empty; `__symbols__` has `i2s0` and `i2s0_pins` | `armbianEnv.txt`, `/proc/device-tree` |
| ssh | Armbian defaults: `PermitRootLogin yes`, `PubkeyAuthentication yes`, `X11Forwarding yes`; nothing in `sshd_config.d/` | `sshd_config` |
| services | Armbian defaults (hardware-monitor, hardware-optimize, led-state, ramlog, zram-config, ...). No unattended-upgrades config: `apt-daily-upgrade.timer` only downloads | `systemctl list-unit-files`, `/etc/apt/apt.conf.d` |
| cpuidle | **no cpuidle driver** (`/sys/devices/system/cpu/cpuidle/current_driver` = `none`, no `cpu0/cpuidle`): the H3 idles with plain WFI, so `cpuidle.off=1` would change nothing | sysfs |

### Why the governor went back to `ondemand` after a reboot
Two things set it, and neither knew about the `cpupower` command:
1. The kernel default is `ondemand` (`CONFIG_CPU_FREQ_DEFAULT_GOV_ONDEMAND=y`).
2. At boot, `armbian-hardware-optimize.service` (`/usr/lib/armbian/armbian-hardware-optimization`, package `armbian-bsp-cli-nanopineo-current`) sources `/etc/default/cpufrequtils` and writes its `GOVERNOR=ondemand` to every `policy*/scaling_governor`. This is Armbian's replacement for the EOL `cpufrequtils` package; the file keeps the old format.

`sudo cpupower frequency-set -g performance` only changes the running state.

**Fix:** `files/etc/default/cpufrequtils` with `GOVERNOR=performance`. This is the mechanism the board's Armbian really uses, so no extra systemd unit is needed. The file belongs to no package (`dpkg -S` finds no owner), so upgrades do not overwrite it. `armbian-config` can rewrite it (CPU menu), and `verify.sh` would then report the difference.

## Change table
| date | what | why | file | how to revert | who |
|---|---|---|---|---|---|
| 2026-11-04 | packages `build-essential git python3 python3-dev python3-numpy linux-perf` | spike tooling on the test board | `packages.txt` | `apt purge` (test scope, not on the shipped image) | owner (by hand, recorded here 2026-11-08) |
| 2026-11-04 | tuning profile `sbc` | Armbian default for SBCs | (armbian-config; not in this tree) | `armbian-config` | owner |
| 2026-11-05 | package `linux-cpupower` | governor command (instead of `cpufrequtils`) | `packages.txt` | `apt purge linux-cpupower` | owner (by hand) |
| 2026-11-06 | user `klaus` | test user for Claude Code (task 0060) | `apply.sh` step 1 | `deluser --remove-home klaus` | owner (by hand) |
| 2026-11-08 | sudo line for `klaus`: `cpupower frequency-set -g performance` | governor before timing runs | `files/etc/sudoers.d/90-klaus-cpupower` (the owner's earlier copy in `/etc/sudoers` was removed by him on 2026-11-10; this file is now the only source) | `rm /etc/sudoers.d/90-klaus-cpupower` | owner (by hand), tree 2026-11-08 |
| 2026-11-08 | `klaus - rtprio 80` | SCHED_FIFO 80 for the real-time thread (task 0061) | `files/etc/security/limits.d/99-klaus-rtprio.conf` | delete the file, log in again | owner (by hand) |
| 2026-11-21 | `klaus - nice -10` | the decode worker of the A1 bench, variant B (SCHED_OTHER nice -10, task 0077 item 3c); `ulimit -e` was 0 | `files/etc/security/limits.d/99-klaus-rtprio.conf`; `verify.sh` checks `ulimit -e` >= 30 | remove the line, log in again | tree 2026-11-21, not applied yet |
| 2026-11-08 | kernel argument `rt_group_sched=0` | SCHED_FIFO refused with `CONFIG_RT_GROUP_SCHED=y` (task 0061 item 1c) | `kernel-args.txt` | remove it from `extraargs=` in `/boot/armbianEnv.txt`, reboot | owner (by hand) |
| 2026-11-08 | `GOVERNOR=performance` in `/etc/default/cpufrequtils` (was `ondemand`) | permanent governor (owner) | `files/etc/default/cpufrequtils` | restore `/etc/default/cpufrequtils.orig-0062`, reboot | tree 2026-11-08, applied by the owner 2026-11-10 |
| 2026-11-08 | kernel arguments `isolcpus=3 irqaffinity=0-2` | jitter matrix step 2: core 3 for the real-time thread, device IRQs off it (all were on CPU0) | `kernel-args.txt` | remove both from `extraargs=` in `/boot/armbianEnv.txt`, reboot | tree 2026-11-08, applied by the owner 2026-11-10 (step 2 measured) |
| 2026-11-10 | kernel arguments `isolcpus=2-3 irqaffinity=0-1` **replace** `isolcpus=3 irqaffinity=0-2` | jitter matrix step 3: receive thread on core 3, transmit proxy on core 2, device IRQs on cores 0-1 (task 0063 item 1b) | `kernel-args.txt` (`apply.sh` replaces same-key tokens) | put `isolcpus=3 irqaffinity=0-2` back in `extraargs=`, reboot | tree 2026-11-10, applied by the owner 2026-11-10 |
| 2026-11-10 | I2S0 loopback overlay `sx1255-i2s0-loopback` (H3 master, loopback only, 2 x 32 bit slots, `test-codec`) | I2S loopback test of the DMA and xrun path at 192 kHz (task 0063 item 2) | `i2s/sx1255-i2s0-loopback.dts`, `--with-i2s-loopback` | remove `sx1255-i2s0-loopback` from `user_overlays=`, reboot | tree 2026-11-10, applied by the owner 2026-11-10 |
| 2026-11-10 | `/usr/local/sbin/i2s0-loop.sh` (root-only helper, LOOP bit of I2S0 `CTRL` through `/dev/mem`) | internal I2S loopback without wiring (task 0063 item 2a) | `i2s/i2s0-loop.sh`, `--with-i2s-loopback` | `rm /usr/local/sbin/i2s0-loop.sh` | tree 2026-11-10, applied by the owner 2026-11-10 |
| 2026-11-12 | unit `i2s-dma-irq-core3.service` + `/usr/local/sbin/i2s-dma-irq-core3.sh`: the DMA controller's interrupt (`1c02000.dma-controller`, IRQ 30 on 6.18.60, looked up by name) to core 3; every other interrupt stays on 0-1. Users of the DMA controller on this board: **only I2S0** (DRQ 3; UART0 has a `dmas` property but requests no channel: `/sys/class/dma/dma0chan*/in_use`) | jitter matrix step 4: I2S wake-up reached 5.65 ms with the DMA interrupt on the loaded CPU0 (task 0064 item 3a) | `files/etc/systemd/system/i2s-dma-irq-core3.service`, `files/usr/local/sbin/i2s-dma-irq-core3.sh` (`apply.sh` step 2b enables the unit) | `systemctl disable --now i2s-dma-irq-core3.service`, `rm` both files, reboot (the interrupt returns to 0-1 by `irqaffinity=0-1`) | tree 2026-11-12, applied by the owner 2026-11-12 (step 4 measured: not better, max 9.4 ms); disabled by the owner 2026-11-13; **replaced 2026-11-13** by `i2s-dma-irq.service` (files removed by `apply.sh`) |
| 2026-11-12 | `/usr/local/sbin/i2s0-regs.sh` (root-only, READ-ONLY dump of the I2S0 registers through `/dev/mem`; skips the FIFO data registers) | slot-phase diagnosis, experiment E5 (task 0064 item 2b) | `i2s/i2s0-regs.sh`, `--with-i2s` or `--with-i2s-loopback` | `rm /usr/local/sbin/i2s0-regs.sh` | tree 2026-11-12, applied by the owner 2026-11-12 |
| 2026-11-12 | kernel argument `threadirqs` (step 5): **tried and removed** the same day. On 6.18.60 armhf the early parameter enables a static key before `jump_label_init()` (boot WARNING `kernel/jump_label.c:199`) and forced threading stays off (no `irq/N` thread for DMA, Ethernet, UART) | jitter matrix step 5 (task 0064 item 3c) | `kernel-args.txt` (comment only now) | remove `threadirqs` from `extraargs=` in `/boot/armbianEnv.txt`, reboot | applied by the owner 2026-11-12, removed by him the same day |
| 2026-11-12 | `i2s-dma-irq-core3.sh` also sets `ksoftirqd/3` to SCHED_FIFO 75 (step 5b) | with the DMA interrupt on core 3 the DMA completion (tasklet) is deferred to `ksoftirqd/3` (SCHED_OTHER) under load and was starved by a SCHED_FIFO receive thread on core 3 (56 xruns per minute); at FIFO 75 it runs above the receive thread (70) and below the I/O thread (80) | `files/usr/local/sbin/i2s-dma-irq-core3.sh` | `chrt -o -p 0 $(pgrep -x ksoftirqd/3)` now; for good: remove the two `chrt` lines from the script (or revert the whole step 4 row) | tree 2026-11-12, applied by the owner 2026-11-12 (step 5b measured: does not remove the stall) |
| 2026-11-13 | unit `i2s-dma-irq.service` + `/usr/local/sbin/i2s-dma-irq.sh` + `/etc/default/i2s-dma-irq`: the DMA controller's interrupt to the core in `I2S_DMA_IRQ_CPU` (default 2), optional `ksoftirqd/N` priority; **installed, not enabled** (`apply.sh` step 2b skips units marked `# apply.sh: install only`); `ExecStop` restores cores 0-1. Replaces `i2s-dma-irq-core3.*` (removed by `apply.sh` step 2c from `obsolete.txt`) | jitter matrix step 8b: I/O thread and DMA interrupt on core 2 (task 0065 item 1b) | `files/etc/systemd/system/i2s-dma-irq.service`, `files/usr/local/sbin/i2s-dma-irq.sh`, `files/etc/default/i2s-dma-irq`, `obsolete.txt` | `systemctl disable --now i2s-dma-irq.service`, `rm` the three files | tree 2026-11-13, applied by the owner 2026-11-13 |
| 2026-11-13 | `/usr/local/sbin/i2s0-rebind.sh` (root-only, unbind / bind of the `sun4i-i2s` driver for `1c22000.i2s`; refuses while a PCM is open) | experiment E6: is the first stream after a driver reset in place? (task 0065 item 4a) | `i2s/i2s0-rebind.sh`, `--with-i2s` or `--with-i2s-loopback` | `rm /usr/local/sbin/i2s0-rebind.sh` | tree 2026-11-13, applied by the owner 2026-11-13 |
| 2026-11-15 | `memlock` 65536 kB for the placeholder `MODEM_SERVICE_USER` (**not applied: for the shipped image**) | locked memory of the real modem, sized in "Memory lock of the real modem" (task 0066 item 6); `klaus` unchanged | `shipped/etc/security/limits.d/90-modem-memlock.conf` | delete the file from the image build | tree 2026-11-15, not applied |
| 2026-11-08 | I2S0 overlay `sx1255-i2s0` | SX1255 on I2S0, mode B2 (update 51) | `i2s/sx1255-i2s0.dts`, `--with-i2s` | remove `sx1255-i2s0` from `user_overlays=`, reboot | tree 2026-11-08, **not applied (SX1255 absent)** |
| 2026-11-16 | I2S0 slave overlay `sx1255-i2s0-slave32` (SX1255 chip = clock master, H3 slave, 2 x 32 bit slots, `test-codec`, mclk-fs 128, dummy ALSA rate 192000, real 150 kS/s from registers 0x12 = 0x22 / 0x13 = 0x2C at the 38.4 MHz TCXO) | HAT link plan, candidate 4 (task 0068 item 4); never without the HAT connected and configured (no clock provider: the H3 waits) | `i2s/sx1255-i2s0-slave32.dts`, `--with-i2s-slave32` (exclusive with the other two I2S options) | remove `sx1255-i2s0-slave32` from `user_overlays=`, reboot | tree 2026-11-16, **not applied** |
| 2026-11-17 | `MODEM_HW_PROFILE=h3_batch_neon` in `/etc/default/modem` (new file; the unit file of the future modem service sources it, `tnc.server` reads the environment variable; `--hw-profile` wins) | the product default hardware profile = decode model of the peer for the ACK-ready rule: set by the image, not by a code default (task 0072; later `h3_streaming`) | `files/etc/default/modem` (`apply.sh` step 2 copies it as it is; `verify.sh` checks the name against the preset list (`KNOWN_HW_PROFILES`, which since task 0073 also names `h3_unknown_peer`: the image default stays `h3_batch_neon`), pytest `tests/test_image_modem_default_0072.py` keeps that list equal to `tnc.hwprofile`) | `rm /etc/default/modem` (the modem then falls back to `protocol`) | tree 2026-11-17, not applied yet |
| 2026-11-21 | comment in `files/etc/default/modem`: `h3_batch_neon` is a test configuration of the batch decoder, the default only until a streaming profile exists (value unchanged) | owner 2026-11-21, task 0077 item 1: the batch-mode goodput is not accepted, the product needs streaming | `files/etc/default/modem` (comment lines only; `verify.sh` compares the file byte for byte, so the owner re-runs `apply.sh`) | the previous file | tree 2026-11-21, not applied yet |

## Suggestions for the shipped image (not changed; owner decides)
- `PermitRootLogin yes` (Armbian default): `prohibit-password` or `no` on a shipped modem.
- The `klaus` user, the build packages and its sudo line are test-board items; the shipped image needs a modem service user with its own `rtprio` line instead.
- A preemptible kernel (`CONFIG_PREEMPT`) is an image-build item (task 0062 item 3; see `jitter-matrix.md`).

## Files
`apply.sh`, `verify.sh`, `files/`, `shipped/` (shipped image only, never applied), `kernel-args.txt`, `packages.txt`, `i2s/sx1255-i2s0.dts`, `i2s/sx1255-i2s0-loopback.dts`, `i2s/sx1255-i2s0-slave32.dts`, `i2s/i2s0-loop.sh`, `i2s/i2s0-regs.sh`, `i2s/i2s0-rebind.sh`, `obsolete.txt`, `jitter-matrix.md` (the steps of task 0062 item 3, each a change in this tree).

## Pending, recorded for later (owner, 2026-11-27)
The NanoPi is **not used now** and this tree is frozen as the reference of the H3; the product tree is `image/raspi/`. If work on the NanoPi resumes, first re-run `apply.sh` (copy the tree as above, `sudo /root/image-nanopi/apply.sh`, reboot): it brings the board to this tree: the comment in `/etc/default/modem` (task 0077 item 1; `verify.sh` compares the file byte for byte, so it reports a difference until then) and the `klaus - nice -10` limit (task 0077; variant B of the decode worker). Until then `verify.sh` on the NanoPi is expected to report exactly these lines.
