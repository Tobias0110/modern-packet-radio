# Review package: task 0078 (Raspberry Pi 4 as second test board, AArch64 build)
For Matthias (and the owner). Claude Code wrote the build, the tree and the helpers; no C++ source of the modem changed in this task. Your review of 0072 modules 5d-5e is still open (veto date 2026-12-04).
Reused: `cpp/build.sh` (cross / cross-test pattern), `cpp-spike/Dockerfile` (armhf image as the model), `image/nanopi/` and `tools/nano-board/` (copied and adapted), `cpp/tools/board_placement.sh`, `cpp/tools/run_board_*.sh`, `cpp-spike/src/jitter.cpp`.

## 1. AArch64 build (item 1d)
`cpp/build.sh cross-a64` / `cross-a64-test`, Docker image `raspi-spike-cross` (`cpp-spike/Dockerfile.raspi`: Debian trixie, aarch64 GCC 14.2, qemu-user), `-O3 -mcpu=cortex-a72 -static`, output `<build-dir>/aarch64-<simd>/bin`; static links fine against the Pi's Debian 13 arm64 userland (glibc 2.41). Deviations / interpretations:
1. **`-ffp-contract=fast`** (the GCC default for GNU C): on AArch64 it fuses multiply-add (1041 `fmla` / `fmls` / `fmadd` in `run_vectors`, `fmla` in the blanker kernel); armhf NEON `vmla` does not fuse. Float results can therefore differ in the last bits between armhf and aarch64; both builds stay within every stated bound: 48 programs pass with `fast` and with `--fp-contract off`; the demodulator differential (300 cases through qemu-aarch64) PASS with both, largest errors the same size (e.g. payload SINR 4.1e-5 / 3.6e-5 dB), 0 ties. `run_vectors` counts 45 688 checks with `fast` (as armhf) and 45 690 with `off` (two more checks; not traced).
2. **No source change** for AArch64: the four NEON kernels (Viterbi, rate adapter, idle, blanker) use intrinsics A64 also has; `vmla*` / `_lane` / `_n` forms become separate multiply and add on A64 and fuse only through the contract setting. PFFFT's NEON path is guarded by `__aarch64__` and uses FMA there; `-DPFFFT_ENABLE_NEON` is enough, `cpp/third_party` untouched.
3. New option `--fp-contract fast|off`; default builds unchanged.
4. The differential driver ran through a docker + qemu wrapper outside the repo (no binfmt handler on the PC).
5. `jitter.cpp` (cpp-spike, standalone) was compiled with the aarch64 compiler by hand (one `g++ -static` call), not through `cpp-spike/build.sh`.

## 2. Board workflow (items 1b, 1c)
1. **Two trees**: `image/raspi/` and `image/nanopi/` are separate copies; the NanoPi tree is untouched. A shared tree is worth it later only for `apply.sh` / `verify.sh` (one script with a per-board config); not before the Pi I2S work settles.
2. Kernel arguments in `/boot/firmware/cmdline.txt` (one line; `apply.sh` replaces same-key tokens, adds missing ones, refuses a multi-line file or a result without `root=`), where the NanoPi uses `extraargs=` in `armbianEnv.txt`.
3. `rt_group_sched=0` omitted: the Pi kernel has no `CONFIG_RT_GROUP_SCHED` (`verify.sh` fails if a later kernel sets it).
4. Governor: a systemd unit at boot (`raspi-governor.service`) plus the NanoPi's cpupower sudoers line; `config.txt` not edited.
5. `klaus` in group `video` (for `vcgencmd get_throttled`): one right more than on the NanoPi. `vcgencmd measure_clk arm` is not registered on this firmware: the logs take the clock from sysfs.
6. Dropped from the Pi tree: the I2S overlays and helpers of the H3, the DMA interrupt unit, `/etc/default/modem`, `shipped/`, `obsolete.txt`.
7. `apply.sh` has a `RASPI_ROOT=` test prefix (the NanoPi script has none).
8. Helpers `tools/raspi-board/raspi-*` are copies of `nano-*`; `raspi-run` has no default sync (the armhf build must not reach the 64-bit Pi), `RASPI_DEFAULT_SYNC` opts in.
9. `cpp/tools/board_placement.sh` is shared and detects the board from `/proc/device-tree/model` (`PLACE_BOARD` overrides); on the Pi it logs `vcgencmd` throttled / temperature; `run_board_demod.sh` takes `DEMOD_CPU` (default 3) for the one pass on core 2. NanoPi output unchanged (checked by running the script locally and on the Pi; not re-run on the NanoPi).
10. The Pi's root file system has 3.1 GB (308-325 MB free): only the needed binaries (about 17 MB with the noise file) were copied; `verify.sh` fails on the free space until a bigger card is fitted (owner, 2026-11-26).

## 3. I2S on the Pi (items 3a, 3b, 3d; reading only)
`docs/hardware/pi-i2s-notes.md`, draft overlay `image/raspi/i2s/sx1255-i2s-slave32.dts` (not applied). Interpretation: two `simple-audio-card` dai-links with the one-directional stub codecs `spdif-tx` / `spdif-rx` (the Pi kernel has no H3-style `test-codec`), both 2 x 32-bit slots, codec side bit-clock and frame master.
