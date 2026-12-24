# Documents for the on-air tests and the laptop (in the order of use, 2026-10-22)

**Read and follow (in this order)**
1. `docs/priorities.md` (2 min): what counts, D1-D5.
2. `docs/field-runbook.md` (the main document): cabling, laptop preparation, RTL-SDR gain table, D1 first-light commands, D2-D5 on the road, expectations, abort procedure.
3. `analysis/README.md`, section "RTL-SDR on the laptop": packages, udev rules, DVB blacklist, warm-up, `analysis.record`, `analysis.field_check`.
4. `tools/gps/README.md`: GPS tracker (u-blox MAX-M10M), `--gps-udp`, clock matching (needed for D5, useful for D2).
5. `bench/switch_config.local.json`: the owner's flag `direct_antenna_path_confirmed` (TX without the bench switch, task 0043). The older `rf3_antenna_path_confirmed` and `docs/hardware/bench-switch-setup.md` apply only when the switch is used again.
6. `docs/onair-site-card.csv` + `docs/onair-evaluation.md` (what to write down per site and how the numbers are read).
7. `sounder/README.md`, only the table of `sounder.tx` options (ladder scan, `--long-run`).

**For D2-D5 start here: `docs/field-day-plan.md`** (commands for the transmitter and the laptop per task, payload-rate choice, list of things that find problems late).

**Rules you must know (short)**
- `docs/public/callsign-encoding.md` and `docs/frame-v1.md` (callsign OE3TEC in every frame; the public document must be reachable before the public repository goes live).
- `docs/regulation/README.md` and `docs/regulation/etsi-en-301-783.md` (power, spurious limits, identification); ADR 0008 (test frequency) and ADR 0013 (operating point -10 dBm, 0 dBm at most, gating).
- `docs/test-plan.md`: write the results of every field day at the end of the file.

**Background only (not needed on the day)**
`docs/onair-test-procedure.md`, `docs/onair-rtlsdr-plan.md` (older phase plan), `docs/hardware/laptop-receiver-setup.md` (HackRF; only for the D1 backup receiver), `docs/hardware/lime-dc-offset.md`, `docs/decisions/` (ADR 0011, 0020).

**Not to be followed any more**
Anything that asks for new calibration before the first field run; the HackRF chain for ranges above a few metres (NF about 27 dB).
