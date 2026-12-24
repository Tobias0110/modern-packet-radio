Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Priorities (reset 2026-10-18): real over-the-air results first

Decision of the owner: after the bench and simulation work the next result has to come from the air. Everything that does not serve this is parked until the first field data exist.

## Priority 1: show that transmission over the air works and performs well
Each demonstration ends with one number or table that can be shown to somebody.
| # | Demonstration | Result that counts |
|---|---|---|
| D1 | First light, 3-30 m | all 11 modes of the ladder decode, header CRC 100 %, PER about 0 (15 minutes) |
| D2 | Line-of-sight link of 1-3 km | PER per mode on the real link; headline: **kbps at PER <= 10 % over N km with 100 uW (-10 dBm)** |
| D3 | Range | longest distance at which the base mode (QPSK 1/2 at 7.075 ksym/s) still decodes (header CRC 90 % or better) |
| D4 | Valley / non-line-of-sight sites | the ladder result of D2 and the measured fading, delay spread |
| D5 | Mobile run with GPS | best usable mode against position and time; average goodput at 30-100 km/h |
Transmitter: the development PC with the Lime at -10 dBm (0 dBm only for the long links, owner's decision). Receiver: laptop with the RTL-SDR (HackRF only for D1). Runbook: `docs/field-runbook.md`.

## Priority 2: only what the field work needs
Task 0017 (below): ladder-scan transmit mode, unattended transmission, one-command field check on the laptop, LBT off by default. Nothing else.

## Parked until the first field results (no new work, no calibration, no simulation)
C++ core (ADR 0017) and the interleaver port to C++ (separate chat, hand-over list `docs/cpp-handoff.md`); PA and PA-filter work (ACPR, harmonic filter for 25 W); BAND1/BAND2 test; 70 cm wide probe; closed-loop rate controller on hardware (needs two TX/RX stations); AX.25/AGW; further receiver or transmitter calibration; LBT sensitivity logic (kept in the code, off by default). `docs/onair-test-procedure.md` and `docs/onair-rtlsdr-plan.md` stay as background; for the field the runbook counts.

## Rules for the next weeks
A new task is started only if it blocks one of D1-D5. Every field day ends with the results of the day in `docs/test-plan.md` and the numbers of the table above.

## Update 2026-10-22 (planning update 14)
- **Simulation may run in parallel to the field work**, as a low-priority background activity on CPU only (full-receiver, closed-loop with the real receiver, time-varying channel with Doppler, CFO and sample-clock offset). It blocks nothing; its scenario parameters (delay spread, Doppler, fading depth) are frozen only after D2/D4 data exist. **Never while the Lime transmits from the same PC with more than `MODEM_JOBS = cores - 2`.**
- All scripts use all cores (`modem/parallel.py`, task 0018 part 1). DC-offset policy: `docs/hardware/lime-dc-offset.md`. Listen-before-talk: off in the field-test tool, **on by default in the product** (ADR 0020).
- Document list for the field: `docs/field-document-index.md`.

## Update 2026-10-25 (planning update 25)
- First drive test done (`docs/field-results-20261025.md`, task 0023): line of sight works at Site B with 1 mW (24 kbps), the effective system loss is free space + 13 to 16 dB; mobile runs fail where the path is shadowed (25 to 31 dB excess).
- **Mobile tests at 100 km/h need more TX power** (owner: only one route allows a steady 100 km/h, and the signal there is below the noise with the Lime alone). The power amplifier and its output filter (parked so far) become a D5 prerequisite: documents needed are the PA datasheet and the filter data (`docs/documents-needed.md`); no PA work starts without the owner's go-ahead and the documents. Until then the useful mobile test sites are Site A and Site B.
- **Impulse blanker** (ignition noise of the receiving car): offline prototype on the recordings, task 0024; decision for `rx_v1` afterwards.
- Owner repeats Site A with the engine off and on (data list in `docs/field-day-plan.md`).

## Update 2026-10-26 (planning update 26)
- Task 0024 result: blank + erase recovers 78 of the impulse failures at Site A (1 newly failed), best mode 26.9 -> 31.4 kbps; ADR 0022 proposed. **Owner's rule: no higher receiver sample rate for it** (hardware cost); task 0025 finds the smallest workable side-band layout at 226.4 kS/s and an in-channel alternative that needs no side bands at all.
- Correction of a field note: the noise check in front of the house (2026-10-25) was also taken with the engine running (owner); the noise levels there include the ignition impulses (the 10th percentile of 2 ms windows is largely immune to 70 us impulses; the engine-off noise checks at Site A will show the difference).

## Update 2026-10-26, evening (planning update 27)
- **D2:** 32.7 kbps at PER 0 at Site A with 100 uW (engine off). **D3:** Site C at 1 mW, header decoded in 99-100 % (best 10.4 kbps). Details: `docs/field-results-20261026.md`.
- Engine off removes the unexplained failures; blanker plus retry works at 226.4 kS/s (ADR 0022 proposed, owner to accept, task 0026). Receiver selectivity against strong neighbours: task 0027.
- 2026-10-27: ADR 0022 accepted (task 0026). Simulation box available (`docs/sim-box-procedure.md`, task 0028 tests it first).

## Update 2026-10-28 (planning update 28)
- ADR 0023 (channel-select filter) accepted by the owner with a regression condition (task 0029). Front-end: a strong repeater clipped the 8-bit dongle; the final hardware needs more dynamic range and a fast, software-controlled gain stage (`docs/hardware/frontend-dynamic-range.md`, task 0030).
- C++ port: not yet (owner and planning assistant agree); start conditions in `docs/cpp-handoff.md` ("When to start").

## Update 2026-10-28, evening (planning update 29)
- Owner's goal: channels every 40 kHz with minimal unused space. Task 0031 (TX spectrum, neighbour tolerance, what limits the grid). **Policy caveat found:** the IARU Region 1 plan lists 12 kHz for our segment (`docs/regulation/band-plan-note.md`); the owner checks with ÖVSV.
- Risk register of problems of similar systems: `docs/risk-register.md`.
- Front end: requirements for the hardware are noted (`docs/hardware/frontend-dynamic-range.md`, corrected by task 0030).
- 2026-10-28: the owner confirmed the TX plan (FSU available), the threshold recommendation (task 0032: simulations now, field check later), and that 40 kHz channels are supported by ÖVSV. The research on similar systems is postponed.

## Update 2026-10-29 (planning update 30)
- Owner: ADR 0024 (Kaiser pulse) accepted, default off until one over-the-air check (alternating cycles, task 0033 item 3). Rate controller keeps today's thresholds; a dropout-recovery rule is simulated instead (task 0033 item 1). **No power control** (complexity); risk and triggers in `docs/risk-register.md`, item 17.
- Field day checklist with the TX options in `docs/field-day-plan.md`; RX phase-noise bench (RTL-SDR on the Claude Code PC, loopback cable) in task 0033 item 2. TX-chain requirements for the hardware choice: `docs/hardware/tx-spectrum.md`.

## Update 2026-10-29, evening (planning update 31)
- Update 30 delivered (505 tests): dropout rule c (default off, needs an on-air closed loop to test), RTL-SDR reciprocal-mixing bound (-98 dBc/Hz, limited by its 8-bit range), TX flags for the field day (max 7200 s per run).
- **Product goal: a KISS-compatible TNC on the NanoPi NEO Core (Python + native C++ module)**: `docs/product-kiss-tnc.md`. Colleague's C++ guide stored with the review in `docs/cpp-port/` (stale in places; answer expected in days). In the meantime: task 0034 (operation counts, float32 and quantised-Viterbi study, Python) and task 0035 (board spike, after the owner has prepared the board: `docs/cpp-port/nanopi-preparation.md`). No production C++ yet.

## Update 2026-10-30 (planning update 32)
- Task 0034 done (537 tests): float32 is enough (block rotator and window sums as exceptions), 8-bit Viterbi costs at most 0.018 dB, **the idle burst search dominates the load** (`docs/cpp-port/precision-study-20261029.md`). C++ production is gated by the colleague's answer, the faster search and the board numbers.
- Order now: **task 0036 (cheaper burst search, Python, new definition before the port)**, **task 0037 (KISS TNC prototype: KISS/AX.25 library, traffic analysis, aggregation design and simulation)**, task 0038 (HackRF as second station, bench; needs the owner at the bench), task 0035 (board spike on a separate SD card) when the owner has prepared it.
- Product: KISS first (the owner's BBS speaks KISS now); aggregation of AX.25 frames per next hop accepted, to be designed carefully; **owner records KISS traffic on the Direwolf station** (`docs/kiss-test-data.md`, no raw captures in the repository).
- **First KISS client: Tinybox** (owner 2026-10-30; GPL-3.0, own AX.25 in Python, KISS over TCP through kisshub; we run it as an external client, no code copied). **Second station for on-air closed-loop tests: the HackRF One clone**, bench first (task 0038: TX characterisation, device support, conducted two-station loop; no on-air).

## Update 2026-10-30, evening (planning update 33)
- Update 32 delivered (670 tests): burst search v2 (ADR 0025, **accepted with conditions**: top-2, the 23 missing field headers explained, ranking-window latency tested: task 0039), KISS TNC design with aggregation study (`docs/tnc-design.md`, decisions of section 11 recorded), Tinybox profile proposal (`docs/tnc-tinybox-profile.md`, to the Tinybox author), bench cabling for the HackRF (FSU connected, nothing measured yet).
- Order for Claude Code: **task 0038 item 1 now** (HackRF TX on the FSU), task 0039 (conditions, decode cost), task 0040 (aggregator, radio ACK and retry in `tnc/`, measured emulator tables), task 0041 (file-transfer demo program, 60 s warning), task 0035 when the board and Docker are ready.
- **Marketing example program:** point-to-point file transfer at the maximum rate, always listening, KISS client (`docs/product-kiss-tnc.md`, task 0041).

## Update 2026-10-30, night (planning update 34)
- Decisions: search v2 is the default (ADR 0025 addendum); sample-clock grid only after a check on real recordings; TNC ACK policy `urgent`; HackRF skirt acceptable for short bench/loop tests, not as TX model; filexfer assumptions accepted (`docs/tnc-design.md` section 11, items 7-8).
- Two-station bench through a 3-port resistive combiner (`docs/hardware/bench-combiner-setup.md`, task 0038 items 2-3). The Lime is the reference transmitter; the HackRF is the second station and the field device.
- New task 0042 (several virtual stations on one channel, simulation first), low priority.
- **Owner's remark: too much theory and simulation, more real on-air data.** Rule from now on: every task that changes the receiver, the rate control or the TNC behaviour names the on-air check that confirms it, and the next field day carries these checks together:
  | On-air backlog | From |
  |---|---|
  | alternating-cycle check of the Kaiser pulse (ADR 0024) | task 0033 item 3 |
  | real `sfo_ppm` distribution (clock grid decision) | task 0039 item 4 |
  | threshold check at the sites | task 0032 |
  | closed loop with radio ACK, rate controller, dropout rule c (HackRF as second station, with the owner's go-ahead) | tasks 0038 item 3, 0040 |
  | KISS traffic captures (Tinybox) | `docs/kiss-test-data.md` |

## Update 2026-10-31 (planning update 35)
- Field TX without the bench switch: **task 0043** (`--path direct`: Lime TX -> Homemade1 -> antenna; new operating table, owner cabling needed once; every documented field command checked by a script). Field documents already edited (`docs/field-day-plan.md` review note, runbook, index). **Blocks the next field day.**
- Owner at the next field day: re-cable the Lime TX from the combiner bench to Homemade1 and the antenna; set `direct_antenna_path_confirmed` in `bench/switch_config.local.json`.
- Task 0042 stays open (after 0035).

## Update 2026-10-31, evening (planning update 36)
- **Goodput first** (owner): must be clearly above VARA FM wide (`docs/competition-vara-fm.md`). Single 256-byte frames give only 10-14 kbit/s end-to-end; 2 kB bursts 49-65, 4-8 kB bursts 87-104 kbit/s at the top modes. **Task 0044:** burst-size study, re-open the 2048-byte cap, large-frame file transfer, long-burst field test, on-air preparation of the 64.4 kbit/s closed loop. New standing rule in `CLAUDE.md`: warn when a decision reduces goodput.
- Field day: first start at home as a supervised 60 s test; no antenna-cable measurement (owner cannot); remote desktop to the TX PC; laptop i5 10th gen.

## Update 2026-10-31, night (planning update 37)
- Owner: ADR 0026 accepted (defaults 7936 B and 3 s); HackRF without filter accepted for short on-air tests (<= -10 dBm, <= 600 s); the closed on-air loop is a later day, after the RTL-SDR field tests; long-burst test stays on the next field day.
- **Task 0045:** re-run the TNC emulator results after the PER-axis fix (the task 0040 numbers were optimistic by 0.8-6.8 dB at the payload rates); the `urgent` ACK policy stays until the re-run says otherwise. Question list for the Tinybox author on modulo 128 / SREJ / XID / paclen in `docs/tnc-tinybox-profile.md`.

## Update 2026-11-01 (planning update 38)
- Field day 2026-11-01 done (first with `--path direct`, search v2, long bursts); analysis: **task 0046**. First item: the link budget looks 6-25 dB better than on 2026-10-25/26 at -10 dBm (explain before drawing any range conclusion; conducted re-check of the direct chain if unexplained).

## Update 2026-11-01 (field day, task 0046)
- **Link budget settled:** today's TX powers are real (conducted re-check: direct chain = table +0.6..+1.3 dB); the 10-25/26 runs were about 11-13 dB below their labels (not the switch; probably the short cable pieces of those days). **The D2/D3 lines of update 27 used the old labels:** the "100 uW" of 10-26 was about 8 uW, the "1 mW" about 60 uW.
- **D2 (new):** 37.4 kbit/s (64-QAM 5/6 @28.3k, PER 0) at Site A with 100 uW, SNR 23-25 dB; **32.7 kbit/s (16-QAM 5/6) at Site B with 100 uW**, SNR 13.4 dB. End-to-end with long bursts at Site A: 104 kbit/s (7936 B). **D3:** Site B with about 3 uW (-25 dBm): QPSK 2/3 @7.08k at PER 10 %, 6.6 kbit/s. Details `docs/field-results-20261101.md`.
- On-air backlog: Kaiser alternation done (no penalty > 1.5 dB; decision with the owner); real `sfo_ppm` done (5-point grid loses nothing; decision with the owner); threshold check partly done (4-12 dB slots still empty); long-burst test done (task 0044 item 4); closed loop with radio ACK still open (later day); KISS captures still open.

## Update 2026-11-01, evening (planning update 39)
- Owner decisions: Kaiser TX pulse on by default (ADR 0024), 5-point clock grid default (ADR 0025; **reverted the same evening after the task 0047 regression: the full grid stays, the 5-point grid is an option**), rate thresholds unchanged, tuner gain rule below 100 m (runbook). The earlier field days (10-25/26) were 11-13 dB weaker than labelled (task 0046); the owner suspects the car antenna connector, the noise data allow only a few dB of receive loss (risk register item 28). **Task 0047:** defaults, per-burst SNR, live power trace with step warning, receive-loss report, next-field-day plan (reference run, connector test, Site A threshold session at -25 / -30 / -35 dBm).

## Update 2026-11-01, late evening (task 0047 done)
- Defaults: Kaiser TX pulse on; **full clock grid stays** (the 5-point grid loses 0.6-1.2 dB on 4096 B bursts at +-50 ppm; B study low priority before the C++ spec freeze). No goodput change from the defaults.
- New setting `min_ack_delay_s` (default 0): needed when a HackRF sends data (its RX is blind about 35 ms after its burst; 49.5 ms measured 2026-11-04, the preset is now 59.5 ms); 45 ms costs 6.0 kbit/s at 7936 B, 8.3 kbit/s at 2048 B (64-QAM 5/6, end-to-end). Use it on the closed on-air loop day.
- On-air backlog: Kaiser alternation done, Kaiser default done (0.1 dB criterion keeps accumulating); real `sfo_ppm` done (RTL-SDR; HackRF recording wanted); long bursts done; per-burst SNR done; **open:** thresholds 4-12 dB (Site A session, next field day), connector test and reference run (next field day), closed on-air loop with radio ACK (later day), KISS captures.

## Update 2026-11-02 (planning update 40)
- C++: the colleague's new style guide and porting guide are stored in `docs/cpp-port/` and accepted as the basis; **second review** (`review-2-20261102.md`) lists seven points to settle before porting starts (reference = head of `main` not the stale commit, equivalence criterion, performance budget with numbers, instance objects, allocation check, third-party warnings, streaming requirement). Gates unchanged: colleague's answer, board spike (task 0035), front-end decision.
- Owner decision (2026-11-02): the C++ reference is the head of `main` plus `docs/cpp-handoff.md` (and the ADRs), **not** commit `9cc018dd73`; point 1 of review 2 is settled on our side, the colleague's agreement is still asked for there.
- The B study of the clock grid (ROADMAP, after task 0047) still has to finish **before the C++ spec freeze**; it stays low priority otherwise.

## Update 2026-11-02, late (planning update 41)
- Owner decision (ADR 0027, `docs/native-interface.md`): a second host interface on the TNC core: TCP, one client, localhost, native message protocol, plus an ARDOP-style profile (ARDOP does have an ARQ stream; it needs a small session layer, task 0049); KISS stays. Tasks: **0048** native message interface (pack kind marker before the C++ spec freeze, first-contact rate start study), **0050** filexfer native profile, **0049** ARDOP profile (after 0048). Order: 0048, 0050, 0049; the simulation-only tasks may run beside the on-air backlog.
- Owner OK (2026-11-02): short excerpts of our own transmissions may be committed as C++ test inputs (equivalence criterion of `docs/cpp-port/review-2-20261102.md` point 2); complete raw recordings and KISS captures still stay out of git.
- Answer to a question of the owner: UI frames addressed to a station use the per-next-hop rate estimate (base mode only without an estimate, after two lost ACKs, until the first ACK report); broadcast UI frames are always base mode and never acknowledged (`docs/native-interface.md` section 6).

## Update 2026-11-03 (task 0048 done, simulation)
- Pack kind marker final in `docs/cpp-handoff.md` (before the C++ spec freeze). Native interface implemented, default off. Rate-start / profile options implemented, **default off**.
- **Owner decisions (goodput):** (1) first contact `b2` (probe) on by default: +15.2 kbit/s on the first 10 messages of 2 kB, +8.7 at 7.9 kB, a lone ping costs about 7.7 kbit/s on one long burst; (2) station profile default `fixed` (+1.28 mean, no negative cell) or `mobile` (+1.30 mean, -1.8 worst, the draft's choice) or none; (3) native messages above 2414 B are refused in automatic mode (`max_frame` in the base mode, the KISS rule): a client must send at most 2414 B per message there (they aggregate into full bursts again, cost about 2 bytes per message, i.e. < 0.1 %), or the limit follows the hop's estimate (larger messages in good conditions, but a message that no longer fits after a drop to the base mode would have to fail); (4) exchange convention of the goodput tables: the emulator counts burst + 53.5 ms per exchange, the tables burst + 90 ms; 5-29 % between them; which one matches the hardware (field measurement).
- Kept for later: header bias (+0.7 dB) and fixed-link T_valid need field series; adaptation speed (alpha 0.15-0.25 instead of 0.5) is the largest single gain in the emulator, check on real report noise first.
- Next: task 0050 (filexfer native profile), then 0049 (ARDOP profile, spec only, no ARDOP code).

## Update 2026-11-03, evening (planning update 42)
- Owner decisions after task 0048 (ADR 0027 update): `b2` first contact on by default; station profile default `auto` (constants of the study, slower rate-controller filter); native messages above 2414 B refused in automatic mode; table convention (burst + 90 ms) stays for published numbers until the exchange is measured, the double count of the header (about 37 ms) is to be verified.
- **SSIDs on the air are required** (ARDOP has them: 0-15 or A-Z, MYAUX up to 10 aux calls): `docs/native-interface.md` section 8, task 0051; the ARDOP profile (task 0049) gets MYCALL / MYAUX / PING mapping. Order: 0051, 0050, 0049.
- Next field day (additions, task 0051 item 4): two more fixed links one-way for 10-30 min; closed-loop day: measure the wall-clock exchange time.

## Update 2026-11-03, night (task 0051)
- Done: defaults b2 / cost / auto (gain +0.0 to +6.0 kbit/s on the study mix, no cell lower; `--profile legacy` = old behaviour), SSIDs on the air (kind 3; ARDOP syntax; LOCAL_CALLS), exchange-convention report, field-day additions (wall-clock exchange time on the closed-loop day; two more fixed one-way links).
- **Owner decision:** exchange convention (`analysis/results/exchange_convention_0051/report.md`): the tables count the data burst's header twice; proposal = one definition (burst + 53.25 ms) and two columns (conservative +90 ms / protocol +53.25 ms) until the closed-loop day measures it. Tables unchanged until then.
- Open choices of the SSID implementation (`docs/native-interface.md` section 8, status): (record, task 0051; kind 3 was retired in task 0093 and CONNECT_REQ lost its SSID bytes in task 0094) a kind-3 item with `dst_ssid` 0 is delivered to the station as a whole (like kind 1); the receive filter on local destination hashes is now on in the emulated link; a probe burst goes out under the base callsign of the first queued item.
- Next: task 0050 (filexfer native profile), then 0049 (ARDOP profile with SSIDs / MYAUX / PING).
- Native file transfer (task 0050): done in simulation. Loss-free it saves only about 1.7 % (the KISS rounds are already long), under loss 14-18 %, about 2x in deep fading. **Goodput note for the owner:** in automatic mode the 2414 B message limit costs 2.0 kbit/s (burst fill 92 %); the on-air test waits for the closed-loop day.
- Task 0051 item 5: header bias per rate available as an option (default 0, effect within noise). Rate-controller analysis: the biggest controllable loss on moving links is the margin staying high after fading losses; **proposal for a later field test:** margin ceiling about 4 dB (+3 .. +5 kbit/s on drifting / fading links in the emulator, 0 on static); owner's choice.
- Task 0049 (ARDOP profile) done in simulation. **Owner:** (1) run Pat or Winlink Express against `python3 -m tnc.server --backend radio --ardop-port 8515` (emulator, nothing transmits) and capture the TCP trace (`docs/ardop-profile.md` section 8): it settles whether the `d:` byte count includes the 3 tag bytes; (2) decide: session DATA items get 16 transmissions before "link lost" (the native default 3 lost a 1 MB stream at 10 % codeword PER in about every second run; no goodput cost, a dead link is declared after about 10 s instead of 2 s).

## Update 2026-11-03, late night (planning update 43; review of tasks 0049-0051)
- Review findings (owner agrees): failing native test; **receive filter default must be off (monitor on)** because KISS monitoring and digipeater aliases need foreign traffic; **the 2414 B message limit costs 2.0 kbit/s through burst fill (92 %), not under 0.1 % as first estimated** (planning assistant's error): fixed by a client helper that picks the message size to fill the burst plus a developer guide for application authors (`docs/native-client-guide.md`); ARDOP session: ping fallback instead of repeated full bursts into a dead link.
- Exchange convention: **two columns** (conservative burst + 90 ms headline, protocol burst + 53.25 ms), third column measured wall-clock on the closed-loop day; the measured wall-clock exchange time is the first item of that day (SDR turn-around could dominate small messages).
- Pat is installed: task 0052 item 6 tests the ARDOP profile with two Pat instances on the emulator (nothing transmits); settles whether the `d:` byte count includes the tag.
- Task 0052 is the next task.

## Update 2026-11-04 (task 0052)
- Done in simulation and on the emulator: all nine items (ROADMAP). Nothing transmitted.
- **Owner decisions:**
  - (1) **ARDOP dead-link time.** A dead link is now declared after 26-30 s (6-10 s before). `--link-lost-s 10` gives about 16-20 s. There is no goodput effect either way.
  - (2) **Pat connect timeout.** **Done (task 0053 item 1a):** the wait per attempt is now 1.5 s (`--connect-wait-s`); a never-answered Pat connect (count 10) takes 15.1 s instead of 40.1 s (measured with Pat v1.0.1 on the emulator). No goodput effect on a working link.
  - (3) **Plain ARDOP dialect for Pat.** Pat does not use the spec's `C:` / `d:` framing. Both dialects are now accepted, chosen per connection by the first command line. This is a deviation from the spec text; please confirm.
- ~~**Owner, optional:** try Winlink Express on Windows against the emulator.~~ Not supported (owner decision 2026-11-04); the ARDOP profile is frozen as tested with Pat.
- Next field day: the closed-loop day starts with the wall-clock exchange time (it decides which goodput column is real). The margin ceiling run is ready (`--margin-hi 4`).

## Update 2026-11-04 (planning update 44): priority is the modem spec and the C++ port
- **Order:** (1) task 0053: bench latency tools (the owner is cabling the combiner bench: HackRF + Lime + Wilkinson, no RTL-SDR), hardware profile (radio timing parameters become settings: the product hardware will differ from the development SDRs), spec readiness audit, constants header, streaming decomposition and module interface draft, test excerpts in git, B study, performance budget, spike preparation; (2) the NanoPi spike when the board is ready; (3) the C++ port after the colleague's answers and the spec freeze.
- **Frozen** (bug fixes only): native interface, ARDOP profile (tested with Pat; Winlink Express not supported), filexfer, session layer. **Parked** until a real-time receiver exists: closed on-air loop, wall-clock exchange time on air, margin-ceiling test, HackRF second-station loop; risk item 29 stays open (the bench measures the radio chain's own latency, not decode speed).
- **Owner:** cable the combiner bench now (HackRF at the Wilkinson common, Lime TX and RX on the outputs as in `docs/hardware/bench-combiner-setup.md`; list follows in `docs/bench-latency-plan.md` from task 0053 item 2); prepare the NanoPi SD card; Tinybox letter; KISS captures; chase the colleague's answer to review 2 (instances, equivalence criterion, reference = head of main plus `docs/cpp-handoff.md`, cross-compile, living porting guide); licence and git-history cleanup before going public (later).
- Decisions: dead-link time 26-30 s accepted; plain ARDOP dialect accepted; connect wait per attempt 1.5 s; test excerpts committed in the smallest format that leaves decoding unchanged (CLAUDE.md exception, budget 30 MB).
- **Task 0053 done (2026-11-04)** except what needs the owner: (1) run `docs/bench-latency-plan.md` on the combiner bench (about 20 minutes, conducted) and send back the result folders; keep `/tmp/latency_raw` until the HackRF excerpts are cut; (2) read `tests/data/excerpts/content_check.md` (81 excerpts, no findings), then the sample files are committed; (3) decide the clock-grid default ("rec", no goodput cost, `docs/cpp-port/spec-readiness-clockgrid-0053.md`) and the 9 decisions of `docs/cpp-port/spec-readiness-20261104.md`; (4) pass the 12 questions of `docs/cpp-port/module-interface.md` to the colleague (question 1, a causal payload stage for the radio ACK, is the important one); (5) NanoPi board run with `cpp-spike/README.md` when the SD card is ready.

## Update 2026-11-04 (planning update 45)
- **Order:** (1) task 0054: "rec" clock grid as default with the test plan (loss at most 0.1 dB, identical counts on excerpts and field recordings), (2) idle-load study (the item at risk of the budget), (3) Python streaming receiver model (decides Q1), (4) spike additions (cross-compiled Python extension, Eigen no-malloc flag in tests), (5) the colleague's v3 documents stored; board-access procedure when the owner has set up `ssh nano`.
- **Owner decisions:** adopt "rec"; Matthias owns the style guide and the porting guide; Eigen no-malloc flag in the tests only. Still open for the owner: mark `docs/cpp-port/decision-sheet-20261104.md`, send `reply-to-matthias-20261104.md`, read `tests/data/excerpts/content_check.md`, run the bench plan, prepare the NanoPi SD card (and, if wanted, `ssh nano` per `docs/nanopi-board-procedure.md`).
- **Bench run (task 0053 item 2) included:** Lime TX with hardware time stamp 0.49 ms; HackRF TX start 194 ms, blind 49.5 ms; echo turn-around 198-247 ms; the USB SDRs serve slow tests only and nothing in the port depends on them. Task 0054 items 8-10: profile values (`hackrf` min ACK delay 45 -> 59.5 ms, -2.6 kbit/s at 64-QAM 5/6, 2 kB, dev radio only), radio interface requirements document, inventory of earlier HackRF recordings that may contain gaps (the recorder bug), HackRF excerpts from the clean ladder.
- Interface work stays frozen (bug fixes only); on-air loop items stay parked.

## Update 2026-11-05 (task 0054 worked)
- **Clock grid:** "rec" was adopted but failed acceptance criterion (c) (8 of 57 field recordings differ by 1-2 payload CRCs, both directions); `full` stays the default and the port reference, "rec" stays selectable. Owner: accept the result, or relax criterion (c) (e.g. "within 0.01 % of the CRC passes") and let the AWGN / fading sweeps run (about 6 h on the sim-box).
- **Owner decisions:** idle-load proposal (fused filter + gate, ADR 0025 addendum); Q1 after the streaming thresholds; keep or replace the 10 replayed-buffer HackRF excerpts; HackRF field A/B repeat (recorded at the device rate); recorder replay check (hash of each driver buffer).
- **Owner actions:** `ssh nano` per `docs/nanopi-board-procedure.md` (then item 6 and the board run of item 5, with the board's python3-dev files in `cpp-spike/sysroot`); excerpt content check (now 103 excerpts).

## Update 2026-11-05 (planning update 46)
- **Order:** (1) **task 0055: ENI 406L power amplifier** (gain, compression, decode loss against drive, harmonics / pedestal with the new low-pass filter; conducted only; the owner rewires on request; do this first), (2) task 0056 in the background: paired comparison tool, clock-grid inspection with a control estimator, idle-gate regression, streaming loss in goodput terms, HackRF clean-up and `docs/todo-later-tests.md`.
- **Owner decisions:** see section 5 of `docs/cpp-port/decision-sheet-20261104.md`. **Owner:** rewire for the amplifier tests when Claude Code asks; give the datasheet values and the attenuator and filter ratings; tell Claude Code when `ssh nano` works.
- Frozen and parked as before; no on-air amplifier use until task 0055 gives the operating table and a verdict on the filter.
- **Task 0055 result (2026-11-05):** ENI 406L usable conducted up to +24.5 dBm mean in all modes (0.28 W; QPSK +26.5 dBm) with the 2 m low-pass; the amplifier's 2nd harmonic limits more power. **Owner:** decide whether ADR 0013's 0 dBm on-air limit is raised for the amplifier (no code changed), and whether a better 2nd-harmonic filter is wanted for more power.
- **Task 0056 result (2026-11-06):** clock grid `full` stays by the verdict rule (rec 0.027 % discordant against a 0.015 % noise floor; owner: accept the 0.1 % criterion or keep full); gated idle search passes the regression (ADR 0025 addendum proposed, waits for the board numbers); carried clock offset removes the fast-fading streaming loss (owner/colleague: adopt grow + carried for the causal receiver); HackRF clean-up done.
- **ENI 406L:** `--path amplifier` (ADR 0028). **Owner:** set `amplifier_path_confirmed` and clear `direct_antenna_path_confirmed` when the amplifier is cabled; FSU check of the muted-Lime output before the first on-air run; CLAUDE.md "On-air rules" still says 0 dBm at most (owner to amend).

## Update 2026-11-06 (planning update 47)
- **Order:** (1) task 0057 item 1: three conducted amplifier checks (muted-Lime output first; **no on-air amplifier run before it**), (2) spec decisions into the documents (clock grid `full`, idle gate, streaming Q13), (3) group-delay verification and test, (4) HackRF wording and A/B priority.
- **Owner:** rewire for the amplifier checks when Claude Code asks; read the group-delay limit in `docs/hardware/group-delay-0057.md`; tell Claude Code when `ssh nano` works. HackRF is part of the on-air plans: the A/B repeat (fixed recorder, replay test) comes before any on-air test that relies on its receiver.
- **HackRF (owner decision 2026-11-06, task 0057 item 6):** not only a bench tool: it is the second station for over-the-air tests that can both receive and transmit (the only setup where all stations can receive and transmit). The earlier "stays a bench instrument" decision (task 0021 note, 2026-10-25) rested on the invalid replayed-buffer recordings and is withdrawn. The HackRF A/B repeat (fixed recorder, replay test; `docs/todo-later-tests.md` item 1) is done before any on-air test that relies on the HackRF receiving. Blind time 49.5 ms and TX start 194 ms make it a slow-test station (profile `hackrf` in `tnc/hwprofile.py`).
- **Task 0057 result (2026-11-06):** amplifier checks passed (muted Lime, thermal); real chain loss 26.34 dB, so the amplifier levels are 1.7 dB lower than written in task 0055 (recommended maximum +22.8 dBm true). **Owner:** rescale `bench/amplifier_path.json` to true dBm (gain 37.2 dB, caps +22.8 / +24.8 dBm, same drive) or keep the nominal scale; decide on the carried clock offset (accept with the Rayleigh 13.4 Hz QPSK 1/2 4096 B exception at +0.56 dB, or a 400-frame re-run of that cell); optional: one CW point without the low-pass to get its loss.

## Update 2026-11-07 (planning update 48): everything for the amplifier field tests
- **Order (urgent):** task 0058: (1) rescale `bench/amplifier_path.json` to true dBm (gain 37.2 dB, caps +22.8 / +24.8 dBm, same drive), (2) optional CW beacon (`--beacon`, off by default, interval, callsign in Morse at 100 characters/min; `docs/beacon.md`), (3) receiver gain table for +22.8 dBm, (4) the amplifier field section of `docs/field-day-plan.md` checked against the code, with NLOS sites and the high-speed route, (5) CLAUDE.md on-air rules. Nothing else before it is finished.
- **Owner (open):** cable the chain, set `amplifier_path_confirmed` true and `direct_antenna_path_confirmed` false, check the antenna / SWR, amend CLAUDE.md, go-ahead per run; the first supervised start at home (20 minutes) before the day.
- **Task 0058 result (2026-11-07):** everything for the amplifier field days is in place and pushed (rescale, beacon, receiver gain table, checked field plan). **Owner:** cabling and flags (`amplifier_path_confirmed` true, `direct_antenna_path_confirmed` false), confirm the CLAUDE.md on-air text (it says "always with listen-before-talk"; the field tool has LBT off by default and the home transmitter has no receiver), go-ahead per run. Goodput: the beacon costs 0.55 % at a 600 s interval (off by default).

## Update 2026-11-08 (planning update 49): analysis of the first amplifier field day
- **Order:** task 0059: link budget per recording, moving runs by speed and ADC overload, blanker on real impulse noise, the two Site E sites (24 % against 100 % header), headroom of the ladder top at Site D (NLOS), trace-driven rate control on the moving runs. Analysis only, no transmission.
- **Owner decisions:** carried-offset exception accepted; task 0058 accepted; listen-before-talk where a receiver is present; no amplifier temperature checks; CW beacon: no more work until the final modem (FSU characterization later).
- **Task 0059 result (2026-11-08):** the first amplifier day decodes at NLOS sites and at highway speed (`docs/field-results-20261107.md`). Nothing in the receiver needs a change; the blanker stays on; overload by our own signal only hurts 64-QAM near the TX. **Owner:** the Site A LOS check (prepared in the field-day plan) when convenient; for rate-control evidence the closed-loop day or a fitted per-burst success model (item 5 could not be done with the existing tools).

## Update 2026-11-08, noon (planning update 50): the board run
- **Order:** task 0060: board access helpers, spike run on the NanoPi over ssh (`cpp-spike/run_board.sh`), results against `docs/cpp-port/performance-budget.md`, board-spike report. Failures are reported with the numbers; the owner decides (cheaper detector, higher limit, hardware). No radio, no USB, no eMMC.
- **Owner decisions:** field-trial items stay open (Site A LOS check, when to drive); ADC headroom entry in the hardware requirements (to confirm).
- **Task 0060 result (2026-11-08):** the H3 has the capacity (whole receiver 0.77 of 4 cores, streaming tail 6 ms) but two per-core limits fail as budgeted: ungated idle search 0.480 core against 0.25 (the gate B projection from measured rates is 0.11-0.14, to be measured) and the 7936 B burst 150.4 ms against 150 (scalar Viterbi 92 ms). **Owner:** decide the two FAILs with the budget's options (gate in the proxy or the first module, SIMD Viterbi, higher limit, hardware); whether `build.sh` gets `-DPFFFT_ENABLE_NEON`; `sudo apt install libeigen3-dev` on the board if the native compile row is wanted.

## Update 2026-11-08, evening (planning update 51): final hardware and real-time model
- **Order:** task 0061: board facts (I2S driver, jitter), spike additions, new criteria A-E measured. Then, with Matthias: threading wording, own-transmission call.
- **Owner decisions:** SX1255 on I2S to the H3 as final hardware; USB SDRs on PCs only; one receive channel; no brief fall-behind; no clock test.
- **Task 0061 result (2026-11-08, evening):** the H3 can be the I2S slave of the SX1255 (I2S0 on header J2, 192 kHz, 24-bit slots, full duplex, mainline driver + own overlay). With the gate and the NEON Viterbi one receive channel does not fall behind (criterion A 0.756 core, above the 0.70 target), RX and TX run side by side (B), the ACK chain fits (C 3.5 ms). Jitter with SCHED_FIFO (after the owner's `rt_group_sched=0`): 99.99 % within 1.91 ms, max 4.35 ms: **criterion D fails** (1 / 3 ms). **Owner:** decide D (limit, preemptible kernel, core isolation, larger I2S periods); decide on A above the target (option: NEON fused filter, about -24 ms per s); optional I2S loopback (overlay + bridge J2 pin 19 to 21); the open items of ROADMAP M7h stay.

## Update 2026-11-10 (planning update 53): rate adapters, I2S loopback, scalar-only load
- **Order:** task 0063: A1 fully scalar, TX rate adapter and adapter requirements, blanker order study, jitter step 3 (`isolcpus=2-3`), I2S loopback (internal, then wired with the H3 as master).
- **Owner decisions:** core stays at 226.4 kS/s (option A); no FunCube now; first port scalar-only; accepted update 52 proposals.
- **State 2026-11-10 night (task 0063 done):** A1 scalar 0.907 (FAIL at the top rung; NEON matched filter 0.643); D2 PASS (0 xruns, 0 bit errors in 1 h); D1 12.2 ms with NEON, about 16 ms scalar (I2S wake-up 5.65 ms, DMA interrupt on CPU0); I2S slot phase not fixed at start (I/Q swap risk); TX adapter 3.6 %; option A stays.
- **Owner (open):** scalar-only first port against these numbers; DMA interrupt on core 3 (image change); Semtech questions (B2, filter delays); Site A LOS check.

## Update 2026-11-16 (planning update 58): HAT with PA, batch-first port, ACK as soon as ready
- **HAT:** wiring to the NEO Core and the RX input range (absolute maximum +6 dBm, no P1dB in the datasheet): `docs/hardware/hat-with-pa-review.md` sections 3 and 7; slave overlay `image/nanopi/i2s/sx1255-i2s0-slave32.dts` written, **not applied**; adapters at 150 / 200 kS/s pass (`docs/hardware/sx1255-rate-slot-options.md` section 5).
- **Viterbi wrapping metrics:** 0 mismatches in 11 M extreme codewords on the sim-box; start penalty 4096 recommended (`analysis/results/viterbi_wrap_0068/report.md`).
- **ACK as soon as ready (task 0069):** policy A, k 1.0, m 10 ms, floor TA/2: 90.36 kbit/s at 64-QAM 5/6 7936 B (streaming 103.31, fixed 90 ms 85.14); owner open: two stations with different hardware (`analysis/results/ack_ready_0069/report.md` section 7).

## Update 2026-11-15, evening (planning update 57): rate and slot options, first bench plan, summary for Matthias
- **Order:** task 0067: rate and slot table with the sxxcvr-proven 32-bit-slot fallback, adapters for 144 and 250 kS/s, first bench plan, summary for Matthias and the spec-readiness addendum.
- **Owner decisions:** A2 cap 0.5 s; no contact with the sxxcvr author; test on the bench.
- **State 2026-11-15 evening (task 0067 done):** rate table and adapters (192 first, 144 fallback with 32-bit slots, 250 third), first bench plan, summary for Matthias ready to send.
- **Owner (open):** the Semtech questions (`docs/hardware/semtech-questions.md`, nothing sent); the SX1255 bench board; send `for-matthias-20261115.md` to Matthias; Site A LOS check.

## Update 2026-11-15 (planning update 56): slot-phase strategy, sxxcvr, closing the board spike
- **Order:** task 0066: SX1255 loopback notes and the sxxcvr study (reading) first, then the warm-up experiments, the detector simulation, the A2 backlog cap, memlock sizing, closing verdict.
- **Owner decisions:** warm-up + start-up check + monitor; look at sxxcvr; close the spike; next the C++ port.
- **State 2026-11-15 (task 0066 done, addendum 6):** W2 warm-up makes the slot phase static; detector design (85 ms, TNR 9.6 dB); cap proposal 0.5 s; memlock in `shipped/`; **board spike closed: the H3 is sufficient for one receive channel**; the rest needs the SX1255 on the bench (24-bit slots first: sxxcvr reports them failing).
- **Owner (open):** backlog cap; Semtech questions 1-11; Site A LOS check; next the C++ port.

## Update 2026-11-13 (planning update 55): I/O thread on core 2, load curve, D1 by percentile
- **Order:** task 0065: step 8a / 8b (I/O thread on core 2, DMA interrupt on cores 0-1 or core 2), flood phase, load curve, D1 by the 99.99 % lateness with the tail cost, E6 rebind test, one-word slot correction.
- **Owner decisions:** core 2 for the I/O thread (to be measured); D1 percentile rule accepted.
- **State 2026-11-13 evening (task 0065 done):** 8a chosen (I/O core 2, RX FIFO alone on core 3, interrupt on cores 0-1): 1 h 0 xruns, 99.99 % 0.73 ms, D1 7.3 ms at the 99.99 % (6.7 ms left), tail cost below 0.001 kbit/s; E6 confirms the leftover-state theory; correction works in the spike.
- **Owner (open):** name the 1 h load-curve point; accept 8a; Semtech questions; Site A LOS check.

## Update 2026-11-12 (planning update 54): NEON in the first port, slot phase, DMA interrupt
- **State 2026-11-12 evening (task 0064 done):** slot shift understood as far as the loopback allows (first stream after reboot in place, every later start one slot shifted; I/O-layer check and correction proposed). DMA interrupt on core 3 not better; FIFO receive thread on core 3 + busy housekeeping cores stalls I2S (cause open, root trace). D1 12.2 ms with NEON. Owner: interrupt placement decision, optional root trace, Semtech.
- **2026-11-13:** interrupt back on CPU0 (owner). Stall cause found by the root trace: **RT throttling** on core 3 (RT threads at 950 ms per second). Receive thread SCHED_OTHER: 0 xruns in 1 h, D1 13.2 ms (0.8 ms left). Owner: SCHED_OTHER receive thread, an RT budget for core 3, or `sched_rt_runtime_us = -1` (addendum 4 S7).
- **Order:** task 0064: H3 manual notes first, then the slot-phase diagnosis (where does the one-slot swap arise), jitter matrix step 4 (DMA interrupt and I/O thread on core 3), D1 recomputed.
- **Owner decisions:** NEON allowed everywhere; I/O thread on the isolated core when measured better; fix the slot phase.
- **Owner (open):** apply the tree and reboot when told; run `i2s0-regs.sh` twice; Semtech questions; Site A LOS check.

## Update 2026-11-08, late evening (planning update 52): reproducible image, criteria A and D redefined, SIMD
- **State 2026-11-08 night (task 0062):** `image/nanopi/` ready, waiting for the owner's `apply.sh` + reboot (permanent governor, isolcpus for jitter step 2). A1 0.43, A2 recovers in 0.33 s, D1 9.2 of 14 ms (chip filters unknown); SIMD: no further SIMD needed for the load; vector extensions only pay for integer kernels; NEON tests run under qemu. Jitter step 2 (2026-11-10): max 263 µs with `isolcpus=3`, so no preemptible kernel is needed for D1 (5.15 of 14 ms). Open: D2 (I2S hardware), SX1255 filter delays (Semtech), Matthias on the kernel organisation and the thread placement on the isolated core.
- **Order:** task 0062: `image/nanopi/` first (the owner applies it, then jitter and the permanent governor are measured on a documented board), A1 / A2 / D1 / D2, NEON fused filter and the vector-extension comparison.
