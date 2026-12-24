# 0028 On-air amplifier path (ENI 406L) with measured power caps
Status: **accepted (owner, 2026-11-06)**; amends the 0 dBm limit of ADR 0013 for this one path only.
**Rescaled 2026-11-07 (task 0058):** `bench/amplifier_path.json` is on the true scale (chain 26.34 dB): gain 37.2 dB, caps +22.8 / +24.8 dBm, uncertainty +-0.5 dB; the Lime drive at the caps is unchanged.

## Context
Task 0055 measured the ENI 406L with the owner's 2 m low-pass on the conducted bench (`docs/hardware/pa-eni406l.md`):
- Gain is 37.6 dB, and 1 dB compression is at +31.5 dBm CW (true scale; task 0055 read 39.3 dB / +33.2 dBm on the nominal 28 dB chain).
- 64-QAM loses 0.5 dB SINR at about +22.3 dBm mean, and QPSK at about +24.8 dBm (true; nominal +24 / +26.5).
- The amplifier's 2nd harmonic is the spurious limit: about 9.5 dB margin at the cap, 5.2 dB at the QPSK cap (margins as measured on the nominal scale, not re-derived).

ADR 0013 limits on-air runs to 0 dBm at the antenna port, "higher only after a new filter and a new sweep". The sweep was done in task 0055.

## Decision
1. **New path `sounder.tx --path amplifier`.** The chain is Lime TX -> Homemade1 -> ENI 406L -> 2 m low-pass -> antenna, with no switch.
   - `--power-dbm` is the mean power at the amplifier output, after the low-pass. The antenna cable is not included.
   - It is mapped through the measured direct table (`bench/operating_point_direct.json`) and the amplifier gain in `bench/amplifier_path.json`.
2. **Caps are measured values in `bench/amplifier_path.json`, not code constants.**
   - +22.8 dBm mean for all modes, including the ladder (true scale; +24.5 on the nominal scale, same drive).
   - +24.8 dBm when every burst is QPSK (nominal +26.5).
   - `--allow-high-power` does not lift them.
   - They are re-measured with the task 0055 method whenever the filter, the amplifier or the Lime changes. A better filter for the 2nd harmonic is the owner's next step.
3. **Owner flag `amplifier_path_confirmed`** in `bench/switch_config.local.json`.
   - **It is never true together with `direct_antenna_path_confirmed`.** Both paths are refused while both flags are true.
   - Reason: with the amplifier cabled, the direct operating points (up to 0 dBm, more with `--allow-high-power`) would overdrive it.
4. **The Lime opens muted and stays muted until its stream runs.**
   - On this path it is configured at the lowest gain and muted. `LimeTx.transmit(unmute_gain=...)` unmutes it after the first block, and mutes it again before the stream closes, also on errors and Ctrl-C.
   - Reason: a configured but idle Lime emits its LO (-16.5 dBm at gain 30), and the amplifier would radiate it 40 dB higher.
5. **All other ADR 0013 / 0008 rules stay:**
   - The owner's go-ahead for every radiating run, and a limited duration.
   - Callsign in every frame, and listen-before-talk as in the field tool.
   - The data segment.

## Consequences
- **Absolute power:** +-0.5 dB since the chain calibration (task 0057; low-pass loss inside it). The harmonic and pedestal margins are the measured ones (nominal scale); they are not claimed better after the rescale.
- **Not checked by software:** whether the amplifier is really in the chain. The owner flags are the only guard. If the amplifier is cabled but `--path direct` is used with stale flags, the Lime drives the amplifier with up to 0 dBm. The amplifier survives that (+13 dBm rating), but the output distorts and the harmonics exceed the limit.
- **Checked (task 0057, 2026-11-06):** the amplifier output around the stream (configure -31 dBm brief, muted at the FSU floor, gaps -16 dBm in-channel, after Ctrl-C -14.6 dBm for 0.5 s, nothing above -13 dBm outside the bursts) and a 10-minute thermal run at the cap (no drift, case 33-34 degC). The chain calibration showed the dBm labels were 1.7 dB high; the file was rescaled on 2026-11-07 (owner).
- **Was open before task 0057:**
  - The amplifier output while the Lime is opened and muted.
  - The short window between `configure` (lowest gain) and `mute`.
  - Expected: below -11 dBm for milliseconds, from the Lime's -50 to -64 dBm at its lowest gain.
  - To be checked with the FSU before the first on-air run.
- **Thermal behaviour:** 10 minutes at the cap and <= 22 % duty showed no drift (task 0057). Higher duty (the `sounder.tx` default gap of 20 ms gives 70-80 % with the ladder) was not tested; use `--gap-ms 300` or test it first.
- **Goodput:** no reduction; more power only raises the SNR.
