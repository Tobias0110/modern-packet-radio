# Task 0095 A: the profile on the Pi (2026-12-18)

## Cause (diagnosis by the lead, read-only on the Pi)
1. `/etc/default/modem` on the Pi is the 2026-11-27 file (`MODEM_HW_PROFILE=pi4_batch_neon`). The board copy of the tree `/home/klaus/work/image/raspi` was never re-synced after task 0094 (its file dated 2026-11-27, its `verify.sh` differed from the repository). The first step of the README, `tools/raspi-board/raspi-sync-up image/raspi` (a PC step), was skipped when the owner action was handed over. The owner copied the stale copy to `/root/image-raspi` and applied it: `apply.sh` found its own (stale) file equal to the installed one and changed nothing; the stale `verify.sh` passed `pi4_batch_neon`. Note: `raspi-sync-up` uses `rsync --update` (never overwrites a newer board file), so a board file newer than the PC file would also stay; the tree id below makes any such difference visible.
2. Nothing on the image read `/etc/default/modem`: the file's comment said the unit file of the service sources it, but no modem service unit exists in `image/raspi`. `tnc.server` used `--hw-profile`, else the environment `MODEM_HW_PROFILE`, else `protocol`, so a hand-started `tnc.server` used `protocol` even with the right file installed.
3. Code defaults naming a profile are `protocol` on the Python / PC stack by decision (docs/tnc-design.md section 17, `tnc/hwprofile.py`: three defaults). That decision is unchanged (no behaviour change on the PC).

## What changed
- `tnc/server.py`: precedence `--hw-profile` > environment `MODEM_HW_PROFILE` > the file `/etc/default/modem` (`DEFAULT_FILE`; last `MODEM_HW_PROFILE=` line, comments ignored, empty = not set) > `protocol`. Help text and docstrings say so. New `resolve_hw_profile_source` returns name and source.
- `image/raspi/files/etc/default/modem`: comment corrected (comment only); README change-table row 2026-12-18 (owner apply needed, together with the pending 2026-12-16 row).
- `image/raspi/verify.sh`: prints the effective profile and its source for every readable running `tnc.server` / `modem_server` process (cmdline `--hw-profile`, `/proc/PID/environ`), or what a `tnc.server` started now would use; FAILs if that is not `pi4_hat150` unless it comes from an explicit `--hw-profile`. Prints the tree id.
- `image/raspi/apply.sh` prints the tree id at its start (also with `--check`). `tools/raspi-board/raspi-image-id` prints it for the PC tree.
- Tree id = first 16 hex digits of `sha256` over `apply.sh verify.sh kernel-args.txt packages.txt files/** i2s/**` (not `README.md`; command in the helper).
- Procedure lines: `image/raspi/README.md` (Use), `docs/raspi-board-procedure.md`, one line in `docs/nanopi-board-procedure.md`.
- `tests/test_hw_profiles_0094.py`: a real scan over `tnc sim tools apps bench analysis/*.py *.sh` for every default that names a profile (product or the exception list below); server precedence including the file; tree id helper against a Python computation; `verify.sh` / `apply.sh` content checks. `tests/test_image_modem_default_0072.py` keeps its tests independent of a machine file.

## Exception list (defaults that are not `pi4_hat150`)
| File | Value | Reason |
|---|---|---|
| tnc/links.py, tnc/radiolink.py (two), tnc/radio_ack.py, tnc/native.py, tnc/server.py (getattr fallback) | `PROTOCOL` | protocol default of the Python / PC stack, tnc-design section 17 |
| tnc/native_wire.py | `"protocol"` (Limits.hw_profile) | same |
| tnc/server.py | `"protocol"` | last step of the precedence |
| analysis/ack_delay_cost_0047.py, native_goodput_0048.py (`--hw-profile`), items123_goodput.py, blanker_order_0063.py | `protocol` | historic scripts reproducing published numbers |

Product defaults found by the scan (allowed): `sim/iqloop/run.py` DEFAULTS, `tools/loop_table.py` (via DEFAULTS), `tools/gen_cpp_exchange_vectors.py`, `analysis/v3b_loop_0091.py`.

## Owner steps (after Claude Code has synced the tree; tree id: 6ed2436408ca7a04)
On the Pi as the admin user:

    sudo rm -rf /root/image-raspi && sudo cp -r /home/klaus/work/image/raspi /root/image-raspi && sudo chown -R root:root /root/image-raspi
    sudo /root/image-raspi/apply.sh --check
    sudo /root/image-raspi/apply.sh

Compare the line `tree id ...` printed at the start with 6ed2436408ca7a04: if it differs, stop and tell Claude Code. No reboot is needed for this file. Then (as klaus, from the PC) `ssh raspi work/image/raspi/verify.sh`: it shows the tree id, `/etc/default/modem` with `pi4_hat150`, and the effective profile of a tnc.server started now (from the file, unless the login environment sets `MODEM_HW_PROFILE`).

## After the owner's apply (2026-12-18)
The owner applied the tree (tree id `6ed2436408ca7a04` matched). `verify.sh` on the Pi (as klaus): `/etc/default/modem` PASS, `MODEM_HW_PROFILE=pi4_hat150` (the product profile), "a tnc.server started now uses pi4_hat150 (from: /etc/default/modem)", `verify: board matches the tree`.
