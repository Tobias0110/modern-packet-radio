# Task 0095 C: documents brought in line with porting guide 3.6 section 10.1 and the reply of 2026-12-17

Method: grep of `docs/`, `ROADMAP.md`, `CLAUDE.md`, `image/` for the changed things (event drop policy, `Host` / `FuncPointer` sink,
`FrontEnd` / `IoBackend`, `BurstQueue` path, who switches the front end, `Settings` publication, block default, time stamps in Python,
Modem leftovers).

## Changed
| File | What |
|---|---|
| `docs/cpp-port/threading-model.md` | section 5: event rings policy (answer 5, none reaches Python), the one lock, the answered table and ACK decision on the TX thread, the front end on the TX thread (owner 2026-12-18) with the SPI measurement of update 85; thread table rows "link layer" (TX thread decides) and "service" (SPI writes are the TX thread's); section 2c: `BurstQueue` path `transceiver/burst_queue.*` |
| `docs/cpp-port/burst-transceiver-design.md` | appended part 11 "Answers of 2026-12-17" (13 answers, the three changes, the owner's decision on question 6); the earlier text is untouched |
| `docs/cpp-port/module-interface.md` | event table and Q10: pointer to the changed overflow policy (history kept) |
| `docs/cpp-port/modem-server-protocol.md` | option defaults: `--block` 1024 and `--scan-ms` 10 (the text said 4096 and 100; the code has had the new defaults since tasks 0092 / 0090) |
| `docs/cpp-port/review-package-0095.md` | created with skeleton; section C filled |

## Record, unchanged
- `docs/cpp-port/reply-*.md`, `design-note-*.md`, `cpp-style-guide.md`, `porting-guide.md`, `testing-framework-reference-impl/` (Matthias's).
- `docs/cpp-port/review-package-0070 .. 0094.md` (hits for `BurstQueue` in `rx/`: 0077, 0082, 0083, 0085, 0086, 0089, 0093) and `review-addendum`, `review-reply`, `for-matthias-*`, `proposal-for-matthias-*`, `answers-to-open-questions-20261115.md`.
- `docs/cpp-port/decision-sheet-20261104.md` (a dated decision log; line 319 already records the reply as accepted), `docs/test-plan.md`, `ROADMAP.md`, `tasks/*`, ADRs, `analysis/results/*` (reports).
- `docs/tnc-design.md` and `docs/competition-vara-fm.md`: "4096-sample blocks" in the published goodput of task 0091 is a measurement record of the configuration used then, not a default.
- `docs/cpp-port/burst-transceiver-requirements.md`: states R1-R10 without the changed forms; no edit needed (item 4: the defaults are RX configuration fields).

## Not found / nothing to change
- "Modem" versus `BurstTransceiver` leftovers: done in task 0093; only historical mentions remain (porting guide change table, records).
- `Settings` publication: only in the design (now with answer 4) and in the reply; no other document describes it.
- Time stamps in Python: only the design and the guides; `module-interface.md` has the head note that its form is redesigned.

## Contradictions to report (not resolved silently)
1. `modem-server-protocol.md` stated the old block and scan defaults against the code; fixed to the code (not a decision, a correction).
2. The reply (answer 5) says "bulk dropped and counted when full" but is silent on a full critical ring; `threading-model.md` says "not dropped silently" and the case is listed as open in review package 0095 C.1.
3. `threading-model.md` section 2c ("ACK build", 0077) still describes the decoding thread posting a request; it is marked there as the bench as built, the product path is the TX-thread decision.
