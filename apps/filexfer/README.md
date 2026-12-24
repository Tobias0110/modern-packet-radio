# pmft: packet modem file transfer (task 0041)

A small demonstration program: two stations move a file point to point over a KISS TNC, as fast as the link allows, and show what the
modem can do. It listens all the time, asks before accepting a file, and warns before any transfer that takes more than 60 s.
Python 3, standard library only (plus the repo's `tnc/` KISS and AX.25 code), Linux and Windows. Not part of the modem core.

## Assumptions made (the owner may change them)
1. **Name and place:** `apps/filexfer/`, run as `python -m apps.filexfer ...` from the repository root (the `tnc/` package must be importable).
2. **Protocol:** AX.25 **UI** frames addressed to the partner's callsign (link traffic in the sense of `docs/tnc-design.md` section 11 item 6), **PID 0xB7**
   (experimental; not assigned by the AX.25 standard, other software passes it through. The owner should confirm the value), no connected mode.
   **Two block profiles (task 0044 item 3):** `--profile max-rate` (default): the block is the largest frame the TNC accepts (SETHARDWARE QUERY_LIMITS, `max_frame`)
   minus 27 bytes of headers (UI 16 + DATA 11), at most 7875, re-asked for every transfer; a TNC that does not answer (plain KISS TNC, Direwolf) gets 256.
   `--profile ax25`: 256-byte blocks, the AX.25 default N1 (contrast row); `--block N` (16..7875) overrides both. The old limit of 303 bytes (330-byte frame)
   was a TNC-design assumption, not an AX.25 limit: UI frames have no negotiated length in the standard (default 256) and a KISS TNC passes any length.
   Header fields cannot overflow: block is 16 bits in the OFFER (7875 < 65536), seq / cum 32 bits, the REPORT bitmap covers at most 1600 blocks whatever their size,
   MAX_BLOCKS 2^20 per file. With 7875-byte blocks a 5 MB file is 666 blocks; a round of N blocks is capped at `round_target_s` x goodput (about 12 blocks at 100 kbit/s).
   With frames above 496 bytes one frame is several codewords (frame v1: up to 16 per burst); a lost codeword costs only a repeat of that codeword (radio ACK), and a
   frame that lost a codeword is repeated by this program's own selective repeat. The TNC's own radio ACK (task 0040) is **not** relied upon: the program has its own selective repeat.
3. **Reliability model:** rounds of N blocks (N = 8 at the start, doubles after a loss-free round up to `--round-max` 64, shrinks after a lossy round),
   the last block of a round carries a POLL flag and is answered by a REPORT (count of leading complete blocks + bitmap of up to 1600 following
   blocks, receiver SNR / mode / rate from QUERY_RX). Missing blocks are repeated lowest first. A lost POLL or REPORT costs one timer (1.5 x measured
   block time x N + 2 s); the receiver also reports by itself after 3 s of silence; 12 timeouts in a row = "link lost", the partial file is kept for resume.
   Stop-and-wait per round (no pipelining): one report exchange per round is the protocol overhead.
4. **Goodput estimate:** from `SETHARDWARE QUERY_RX` (mode and rate of the last frame the TNC heard; the other station's report carries the same for our
   own direction and is preferred) via the frame v1 timing of `tnc.links.burst_airtime_s` (needs numpy; a three-mode table is the fallback) for one block
   per burst, times 0.85. A TNC that does not answer (plain KISS TNC, Direwolf) is detected after 3 unanswered requests, then the rate is measured
   (cumulative over the transfer) and `--assume-rate` can give a first value (for example 1200 for the 1200 Bd contrast). "Estimate exceeds 60 s" means
   elapsed time + remaining bytes / goodput. After "continue" the program asks again only if the estimate grows 50 % beyond the confirmed value.
   Time spent waiting for the user is not counted.
5. **Receiver rules:** offers need the user's accept (terminal prompt or web page) unless the sender is in `--auto-accept` (a callsign without SSID matches every SSID).
   Files go to the quarantine folder (`--dir`, default `./pmft-received`). The 5 MB cap is **per file** (`--cap`, also applied to the expanded size); in
   addition a **total** cap of 100 MB for the folder including partial files and a 20 MB free-space reserve (my additions). Max 8 pending offers and 2
   simultaneous receptions (more are ignored or answered "busy"). Partial files older than 7 days are deleted at start-up.
6. **Sender limit** 16 MB per file (the web upload holds the file in memory); the receiver default of 5 MB is what limits in practice.
7. **Compression:** zlib stream (RFC 1950, deflate), "auto" uses it when it saves at least 5 %; the receiver expands with a hard output limit (the offered size).
   Hashes (CRC-32 and SHA-256) are over the original file. No encryption, no obscuring of the content.
8. **Web page:** binds to 127.0.0.1; `--web-host 0.0.0.0` for a phone on the same network (then anybody there can use it: trusted network only). Files are sent
   from the browser (upload), not by server-side path. Every POST needs the per-run token embedded in the page.
9. **Direwolf** is not installed on this PC; the transfer through it was not run (how to run it: below).
10. **Emulator with real PER tables:** only the existing frame-level emulator (`tnc/links.py`, logistic loss curve, no aggregation, no radio ACK) was available;
    the emulator does not serialise frames, so `apps/filexfer/simchannel.py` adds a one-transmission-at-a-time channel with the exchange overhead (TA + ACK, 53.2 ms since task 0088; 90 ms before, header counted twice)
    (ADR 0016) in front of it. Re-run with the task 0040 emulator tables: see the end.

## Use
```
python -m apps.filexfer listen --call OE3TEC --kiss 127.0.0.1:8001 --dir ./received --web          # receive, web page on http://127.0.0.1:8080/
python -m apps.filexfer listen --call OE3TEC --auto-accept OE3ABC,OE1XYZ --web 8090 --web-host 0.0.0.0
python -m apps.filexfer send photo.jpg --to OE3ABC --call OE3TEC --kiss 127.0.0.1:8001            # asks if the estimate exceeds 60 s (--yes: no question)
python -m apps.filexfer send photo.jpg --to OE3ABC --call OE3TEC --interface native                  # through the modem's native port (default 127.0.0.1:8002), see "Native interface profile"
python -m apps.filexfer.native_grid [--seeds 3] [--quick]                                       # KISS against native on the radio emulator (nothing is transmitted)
python -m apps.filexfer testfile 100k --seed 1                                                  # the seeded test files (100k, 1m, or a byte count)
python -m apps.filexfer measure 100k --backend virtual|radio|emulator|loopback [--profile max-rate|ax25 | --block N] [--mode 0..10 --rate 0..2 --loss 0.05 ...]   # run log in apps/filexfer/results/<stamp>-...
python -m apps.filexfer measure 1m --kiss-live --kiss HOST:PORT --call OE3TEC --to OE3ABC        # live sender run with run log (needs a partner station)
```
`--kiss` is a KISS TCP endpoint: `python -m tnc.server --backend emulator --port 8001` or Direwolf (`KISSPORT 8001`). Pty / serial KISS ports are not supported
(a serial TNC can be reached through a TCP bridge such as Direwolf or `socat`). Ctrl+C aborts a running send (the receiver deletes its partial file).
The web page shows incoming offers (accept / reject), a send form (file chooser, destination callsign, compression), the estimate before sending, per transfer
status, progress bar, rate in kbit/s, mode and symbol rate, SNR, elapsed and remaining time, repeated blocks, abort, the long-transfer warning with
Continue / Abort, the list of received files (download as attachment only) and the auto-accept list. Phone friendly, dark mode follows the system.

## Protocol in short (`protocol.py` has the byte layout)
OFFER (name, sizes, block, mtime, flags, CRC-32, SHA-256, sender callsign) - ACCEPT (= resume report) or REJECT - DATA (tid, seq, POLL flag, poll number)
- REPORT (cum, bitmap, flags DONE_OK / DONE_FAIL, SNR / mode / rate) - ABORT - POLL. The final REPORT is repeated on any later frame of that transfer, so a lost
final report does not hang the sender. **Resume:** the receiver keys partial files by (sender call, SHA-256, stored size, block size); a repeated offer of the same file
continues, the bitmap is stored next to the data (flushed before the bitmap, so a crash only causes repeats). A user abort or a reject deletes the partial file.
Unknown transfers: DATA is ignored silently, a POLL gets one ABORT per second at most (no amplification).

## Station and legal notes
- No encryption and no obscured content (amateur rules). The optional deflate is documented here and in `protocol.py`.
- Both ends must be licensed amateur stations. The TNC identifies every burst with the callsign (ADR 0008); in addition every OFFER carries the sender's callsign and
  every frame has it in the AX.25 source address.
- No commercial content, no third-party traffic that the licence does not allow; the operator is responsible for what is sent.
- The 60 s warning is a rule of thumb for long transmissions (occupying the channel, listen-before-talk, other users). It is a warning with a decision, not a legal limit. The
  5 MB cap is a program limit, not a legal one.
- Received files are untrusted: they are written under a sanitised plain name (no directories, no device names such as CON / NUL / COM1, no control or bidi characters,
  no leading dot), never over an existing file (a counter is appended), without execute permission, and never opened or executed by the program.
- Transmission uses the TNC as it is configured; this program does no radio work itself and has no transmit switch of its own. On-air tests need the owner's go-ahead (ADR 0013).

## Measured (simulation; `apps/filexfer/results/`, seeded 100 kB / 1 MB files, block 256, no deflate)
| Run | mode / symbol rate | time | goodput | PHY rate | of PHY | single-frame ceiling | of ceiling |
|---|---|---|---|---|---|---|---|
| virtual, 100 kB | QPSK 1/2, 28.3 k | 85.3 s | 9.38 kbit/s | 26.6 kbit/s | 35 % | 9.59 kbit/s | 97.8 % |
| virtual, 1 MB | QPSK 1/2, 28.3 k | 850 s | 9.41 kbit/s | 26.6 kbit/s | 35 % | 9.59 kbit/s | 98.2 % |
| virtual, 1 MB | 64-QAM 5/6, 28.3 k | 580 s | 13.8 kbit/s | 119.9 kbit/s | 11.5 % | 14.06 kbit/s | 98.2 % |
| emulator backend through two `tnc.server` TCP servers, 100 kB (scaled clock x10) | QPSK 1/2, 28.3 k | 88 s | 9.07 kbit/s | 26.6 kbit/s | 34 % | 9.59 kbit/s | 94.6 % |
| loopback through `tnc.server` (no channel limits), 1 MB | - | 1.6 s | about 5 Mbit/s | - | - | - | protocol and I/O check only |
Virtual 100 kB with frame loss 5 / 10 / 20 %: 8.9 / 5.5 / 4.7 kbit/s (one seed each, noisy); with 5 % loss, duplication, reordering and truncation together the transfer still completes (tests).
**What limits the goodput:** not this protocol (98 % of the single-frame ceiling on a clean channel: one report exchange per round is 1-2 %) but the TNC model it runs on:
one frame per burst costs 74 ms preamble + header plus the 53.2 ms exchange overhead (TA + ACK; task 0088, 90 ms before: the header was counted twice), against 77 ms of payload at QPSK 1/2 and 28.3 k, and 15 ms at 64-QAM 5/6. Aggregation of the frames of a round into
one burst and the radio ACK (task 0040) are what lift the 11-35 % of the PHY rate; the round structure (up to 64 blocks, 16 kB) is made for that. On a lossy plain TNC the limit is the timers
(a lost POLL or report costs about one round time). Stop-and-wait rounds idle the channel for one report exchange per round (12-109 rounds for 100 kB - 1 MB).
Not measured (owner to run): Direwolf at 1200 Bd for the contrast, live modem. Expected for the 1200 Bd contrast with `--assume-rate 1200`: about 0.8 kbit/s, 100 kB in about 17 min (the program warns).

## Max-rate profile against 256-byte blocks on the radio emulator (task 0044 item 3; simulation, nothing transmitted)
(Task 0045, 2026-10-31: made with the corrected PER-table reading, i.e. **after the PER-axis fix (2026-10-31)** (commit 98f646a after b1a2e32); re-run in `results/max_rate_perfix_20261031/`, byte-identical, so no figure below changes. The earlier tables of this README (virtual and `emulator` backends of `tnc/links.py`, logistic loss) never used the PER table and are not affected. Only emulator runs with the radio backend made before the fix would have been too good by 0.8 / 3.8 / 6.8 dB at 28.3 / 14.15 / 7.08 ksym/s; there are none.)
`python -m apps.filexfer.max_rate_grid` (3 seeds, 38 s on 4 cores, results in `results/max_rate_0044/`); `measure --backend radio` runs single transfers.
Backend `radio` = `tnc.radiolink` (aggregation, radio ACK, retries, measured PER tables, burst limits at the proposed defaults 7936 B / 3 s) on a virtual clock, fixed mode,
SNR given as dB above each mode's measured 10 % codeword-PER point; goodput = file bits / time from OFFER to the final REPORT, mean of 3 seeds. Column 1 is a TNC without aggregation
(one frame per burst, each acknowledged), column 2 the AX.25-conforming 256-byte blocks on the aggregating TNC (the engine's rounds of N blocks are packed into bursts), column 3 max-rate.

| mode | condition | file | 256 B, one frame per burst (no aggregation) kbit/s | 256 B (AX.25 default N1), aggregating TNC kbit/s | max-rate kbit/s (block) | max-rate / 256 B |
|---|---|---|---|---|---|---|
| QPSK 1/2 7.08k | AWGN +14 dB | 100 kB | 4.5 | 5.5 (3/3 ok) | 6.2 (block 2387, 3/3 ok) | 1.12 |
| QPSK 1/2 7.08k | fading 5 Hz +4 dB | 100 kB | 1.7 | 0.4 (2/3 ok) | 1.0 (block 2387, 3/3 ok) | 2.58 |
| QPSK 1/2 7.08k | fading 5 Hz +14 dB | 100 kB | 4.0 | 4.6 (3/3 ok) | 4.7 (block 2387, 3/3 ok) | 1.01 |
| QPSK 1/2 28.3k | AWGN +14 dB | 300 kB | 11.1 | 21.8 (3/3 ok) | 24.8 (block 7875, 3/3 ok) | 1.14 |
| QPSK 1/2 28.3k | fading 5 Hz +4 dB | 300 kB | 6.6 | 4.9 (3/3 ok) | 7.4 (block 7875, 3/3 ok) | 1.52 |
| QPSK 1/2 28.3k | fading 5 Hz +14 dB | 300 kB | 10.6 | 19.4 (3/3 ok) | 22.2 (block 7875, 3/3 ok) | 1.14 |
| 16-QAM 3/4 28.3k | AWGN +14 dB | 500 kB | 16.4 | 57.6 (3/3 ok) | 68.8 (block 7875, 3/3 ok) | 1.19 |
| 16-QAM 3/4 28.3k | fading 5 Hz +4 dB | 500 kB | 11.2 | 18.4 (3/3 ok) | 22.8 (block 7875, 3/3 ok) | 1.24 |
| 16-QAM 3/4 28.3k | fading 5 Hz +14 dB | 500 kB | 15.8 | 52.8 (3/3 ok) | 57.1 (block 7875, 3/3 ok) | 1.08 |
| 64-QAM 5/6 28.3k | AWGN +14 dB | 1000 kB | 18.1 | 85.7 (3/3 ok) | 107.1 (block 7875, 3/3 ok) | 1.25 |
| 64-QAM 5/6 28.3k | fading 5 Hz +4 dB | 1000 kB | 12.7 | 26.5 (3/3 ok) | 25.2 (block 7875, 3/3 ok) | 0.95 |
| 64-QAM 5/6 28.3k | fading 5 Hz +14 dB | 1000 kB | 17.5 | 76.2 (3/3 ok) | 93.6 (block 7875, 3/3 ok) | 1.23 |

Reading: against the VARA FM figures of `docs/competition-vara-fm.md` (realistic 5-10 kbit/s, peak display 17-25 kbit/s) even the 256-byte profile is far above them as soon as the TNC aggregates
(77-86 kbit/s at 64-QAM 5/6, 53-58 at 16-QAM 3/4, 19-22 at QPSK 1/2 28.3k, in clean or lightly fading conditions); without aggregation one 256-byte frame per burst gives 11-18 kbit/s at 28.3k, that is the
VARA range. Large blocks add +12 to +25 % (+11 to +21 kbit/s at 64-QAM 5/6: 85.7 -> 107.1 clean, 76.2 -> 93.6 in 5 Hz fading at +14 dB; 16-QAM 3/4: 57.6 -> 68.8) because they save the per-frame
header, the offset fields and the radio ACKs of every 7-frame burst and fill the 16 codewords; at QPSK 1/2 7.08k the 3 s air time limit allows blocks of 2387 bytes only (+12 %, 5.5 -> 6.2 kbit/s).
**Honest negative:** deep fading (5 Hz at +4 dB above the threshold) at 64-QAM 5/6 gives 25.2 kbit/s for 7875-byte blocks against 26.5 for 256-byte blocks (-1.3 kbit/s, 3 seeds, within the noise of the
fading model): a long burst is exposed to the fade longer. In that condition at the slowest mode (7.08k) the 256 profile lost a transfer in one of three runs (link lost), max-rate completed all.
The 60 s warning logic is unchanged (estimate from the QUERY_RX mode and the block size, times 0.85; with a 1 MB file at 100 kbit/s the estimate is about 80 s and the program asks).
Limits not from AX.25: the demo's UI frames are connectionless and carry the program's own protocol, so neither N1 = 256 nor window 7 apply to it.

### What a connected-mode AX.25 client imposes (for contrast; Tinybox and similar)
AX.25 v2.0 and default v2.2: information field N1 = 256 octets, window 7 (modulo 8): 7 x 256 = **1792 information bytes** per window (7 x 272 B frames = 1926 B on the air with the TNC's prefixes and offsets: fits
under a 2048 B burst, 3 digipeaters (2075 B) do not). Study (`analysis/results/burst_size_0044/report.md`): such a client reaches **30.4 kbit/s at 64-QAM 5/6** (26.0 at 16-QAM 3/4) whatever the burst limits, a
modulo-128 + SREJ client (window 127, v2.2 with XID for N1) **69.6 kbit/s** (50.4) (conservative column; protocol column 36.0 / 30.0 and 76.5 / 53.9; measured: —). This program is not bound by any of it. See `docs/tnc-design.md` section 13.

## Native interface profile (task 0050; `--interface native`; simulation, nothing transmitted)
See `docs/native-client-guide.md` for how another program can use the same native interface (message sizing, keeping the modem busy).
`python -m apps.filexfer send FILE --to OE3ABC --call OE3TEC --interface native [--kiss 127.0.0.1:8002]` (and `listen`): the same program and the same protocol messages (OFFER / ACCEPT / REJECT / DATA / REPORT / ABORT / POLL),
carried as **native messages** of the modem's native port (`python -m tnc.server --backend radio --native-port 8002`, `docs/native-interface.md`, `docs/native-protocol.md`) instead of AX.25 UI frames through KISS.
**The default stays the KISS UI profile**; `--kiss HOST:PORT` names the native port with `--interface native` (default 127.0.0.1:8002), `--native-token` is for a non-local port. The web page and the 60 s warning work as before.

| | KISS UI profile (default) | native profile |
|---|---|---|
| carrier | UI frame, PID 0xB7, AX.25 header 16 B | native message (kind-1 item), no header |
| block | max_frame - 27: **7875 B** at 64-QAM, **2387 B** in automatic mode (limit 2414) | max_frame - 11: **7891 B** at 64-QAM (limit 7902), **2403 B** in automatic mode until task 0052, since then **1963 B** (burst-filling size, see below); asked again for every transfer; `--block N` / `--profile ax25` cap it |
| acknowledging | the program's own: rounds of up to 64 blocks, the last one with POLL, a REPORT (cum + bitmap) answers, selective repeat, timers | the modem's per-message result: `delivered` = all codewords acknowledged (radio ACK); no POLL, no REPORT rounds |
| repeats | blocks missing in the REPORT | blocks reported `failed` / `expired` (the modem has tried 1 + 3 times, `Config.msg_retries`); blocks in flight when the connection broke |
| pipeline | one round at a time (stop and wait per round) | window of `window_bursts` (3) x max_burst_bytes in flight (queued in the modem or on the air) so the aggregator builds full bursts; the server's back-pressure (4 x) and BUFFER are never reached; the window is the program's own count, `NativeOut.room()` also checks BUFFER |
| end-to-end check | CRC-32 / SHA-256, DONE_OK / DONE_FAIL in the final REPORT | **unchanged** (the receiver's final REPORT, sent as a reliable priority-1 message); all blocks delivered and no final report after 4 s: POLL |
| link lost | 12 timeouts in a row | no block delivered for 60 s while blocks are outstanding; the partial file is kept, a repeated offer resumes (receiver bitmap in ACCEPT, unchanged) |
| receiver idle report | after 3 s of silence | after 15 s (3 s would send a REPORT after every 3 s burst at the base mode) |
| offer / accept / quarantine | unchanged | unchanged (auto-accept, 5 MB cap, partial files, resume key) |
Details of the native side: control messages (OFFER, ACCEPT, REPORT, ABORT, POLL) are reliable and priority 1 (served before the queued data blocks); the SSID is part of the on-air address (task 0093), so replies go to and are matched on the sender's full callsign (`auto_accept` may list a base callsign to accept all its SSIDs);
the modem's message limit follows the mode and the burst limits: it is asked for every new transfer (`NativeClient.max_message_length()`), after a STATUS SETTING_CHANGED, and a block refused as too long
(limit fell, for example a KISS client set a fixed slow mode or a lower air-time cap) makes the program withdraw the offer (ABORT) and offer the file again with a block that fits (new transfer id; a partial file of the old block size stays at the receiver and expires after 7 days).
A lost connection to the modem is made again every 3 s and the blocks in flight are sent again. `protocol.py` accepts blocks up to `NATIVE_MAX_BLOCK` = 7891 B (the KISS profile stays at 7875).

### Measured: KISS against native on the radio emulator (`apps/filexfer/results/native_0050/`, `python -m apps.filexfer.native_grid`; 270 runs in 31 s on 4 cores, so no sim-box)
`tnc.radiolink.radio_pair` (aggregation, radio ACK, retries, **measured PER tables**, the default burst limits 7936 B / 3 s, in automatic mode the default rate start b2 + cost + auto), virtual clock, 3 seeds, files 100 kB / 1 MB / 5 MB;
fixed 64-QAM 5/6 and 16-QAM 3/4 at 28.3 ksym/s at the mode's 10 % codeword-PER point (+0 dB), +1 dB, +14 dB (AWGN) and 5 Hz Rayleigh fading at +4 / +14 dB; automatic mode at 16 / 22 / 30 dB (AWGN) and 5 Hz fading at 22 / 30 dB.
**Goodput = file bits / (time of the verified file at the sender - time the OFFER was queued)** (first byte to verified file, end to end incl. the offer, accept and final-report exchanges), all 270 files verified.
The emulator's exchange is burst + 53.25 ms (self-consistent); the tables of `docs/tnc-design.md` section 3 count the data burst's header twice (burst + 90 ms, task 0051: `docs/tnc-design.md` section 16,
`analysis/results/exchange_convention_0051/report.md`). Every figure is given in both: **as emulated** and in the **table convention** (the same run, time + 36.75 ms per data burst); no table was changed.
Convention (2026-11-03): "table convention" = **conservative**, "as emulated" = **protocol**; **measured (wall-clock)** = — until the closed-loop day (`docs/tnc-design.md` section 3).

| 5 MB, kbit/s | doc table (7936 B, **conservative**, burst + 90 ms) | native, table conv. | doc, **protocol** (self-consistent, burst + 53.25 ms) | native, as emulated | KISS, as emulated | KISS, table conv. | native / KISS |
|---|---|---|---|---|---|---|---|
| 64-QAM 5/6, AWGN +14 dB | 104.1 | **102.7** | 110.8 | **109.2** | 107.5 | 100.6 | 1.017 |
| 64-QAM 5/6, AWGN +1 dB | 104.1 | 100.0 | 110.8 | 106.9 | 105.2 | 98.1 | 1.016 |
| 64-QAM 5/6, 10 % codeword PER | - | 84.5 | - | 92.4 | 78.0 | 71.9 | 1.18 |
| 64-QAM 5/6, 5 Hz fading +14 dB | - | 92.3 | - | 99.9 | 94.9 | 87.7 | 1.05 |
| 64-QAM 5/6, 5 Hz fading +4 dB | - | 56.0 | - | 62.4 | 30.5 | 28.5 | 2.05 |
| 16-QAM 3/4, AWGN +14 dB | 68.1 | **67.4** | 70.9 | **70.2** | 69.0 | 66.0 | 1.017 |
| 16-QAM 3/4, 10 % codeword PER | - | 54.7 | - | 58.4 | 49.9 | 46.9 | 1.17 |
| 16-QAM 3/4, 5 Hz fading +4 dB | - | 35.3 | - | 38.1 | 20.1 | 19.1 | 1.89 |
| automatic, AWGN 22-30 dB | 104.1 (64-QAM 5/6) | 100.3 | 110.8 | 107.2 | 104.2 | 96.9 | 1.030 |
| automatic, AWGN 16 dB | (mode 16-QAM 3/4 or 64-QAM) | 80.1 | - | 85.3 | 82.9 | 77.4 | 1.029 |
| automatic, 5 Hz fading 22 dB | - | 57.8 | - | 62.2 | 54.4 | 50.6 | 1.14 |
| automatic, 5 Hz fading 30 dB | - | 87.9 | - | 95.9 | 89.1 | 81.6 | 1.08 |
Smaller files carry the fixed cost of the three control exchanges (OFFER, ACCEPT, final report, about 0.35 s per file): 64-QAM 5/6 clean 100 kB 104.4 native / 102.7 KISS, 1 MB 108.8 / 107.1, 5 MB 109.2 / 107.5 (as emulated; full table in `table.md`).
**What native saves.** The KISS profile needs **49 report rounds** (51 exchanges from the receiver, 1 MB: 10 rounds / 12) per 5 MB at 64-QAM 5/6 clean, native 0 (the receiver sends 2 messages per file: ACCEPT and the final report); in the loss-free case that is only
1.6-1.7 kbit/s (1.7 %), because the KISS rounds are already long (64 blocks = 4 bursts) and the report is a short exchange; the 16 bytes of the larger block add 0.2 %. In automatic mode the gain is 3 % (blocks of 2403 against 2387 B, more rounds at the start while the mode climbs).
**Where it matters is loss:** at the 10 % codeword-PER point +14 to +18 %, 5 Hz fading +4 dB **x1.9-2.05** (30.5 -> 62.4 kbit/s): the modem repeats a failed block at once, the KISS program waits for a round's REPORT, repeats, and shrinks its rounds; the channel is busy 96 % of the time with native, 51-58 % with KISS.
(The KISS number at 5 Hz +4 dB, 20-35 kbit/s, is of the order of the 0044 grid, 25 kbit/s.)
**Burst sizes the aggregator built** (sender, user bytes per burst, 1 MB / 5 MB, `results.json`: `burst_hist`, `bursts`): 64-QAM 5/6 clean: 126 of 127 bursts are 6000-7937 B (mean 7858 native, 7874 KISS; the last burst is the remainder); automatic mode: native 138 of 140 bursts are in 6000-7937 B (median 7278 B:
3 blocks of 2403 B + headers, the 4th does not fit: 92 % of the 7936 B limit), KISS 135 of 147 (median 7278 B) and 8 at 2-3 kB while the rate controller climbs from the base mode; at 5 Hz fading +4 dB (64-QAM 5/6) native keeps full bursts (mean 7861 B) while KISS drops to 7303 B (a round of repeated blocks is short).
**Through TCP** (two native servers, two `NativeStation`s, the same emulator on a clock 20 times faster than real time): 107.8 kbit/s fixed 64-QAM 5/6 and 105.5 kbit/s automatic for 1 MB (in process: 108.8 / 106.7): the window keeps the modem's queue full over the socket.
**Where the remaining gap is** (64-QAM 5/6 clean, 5 MB, native 109.2 as emulated, 102.7 in the table convention):
1. against the table's 7936 B (104.1 / 110.8): **0.6 %** is the bytes that are not file (a message of 7902 B is 7891 B of file: 11 B DATA header; the burst adds the 2 B item header and 16 x 2 B codeword offsets, `tnc.pack`: 34 B), **0.7 %** is the air-time model of the emulator (`tnc.airtime`) against `links.burst_airtime_s` (4.1 ms per burst);
   with 7891 B per 7902 B message the ceiling is 109.35 kbit/s as emulated: the program reaches **99.9 %** of it (the rest: the three control exchanges and the short last burst);
2. the table convention (header counted twice, 36.75 ms per burst) costs the same run 6.5 kbit/s on paper (109.2 -> 102.7): that is the 0051 finding, not a loss of the program;
3. (state before task 0052; with the burst-filling block the gap is 0.5 kbit/s, see above) automatic mode: 107.2 against 109.2 at a fixed mode: the 2414 B message limit of the automatic mode (3 s at the base mode, the owner's decision) gives 3-message bursts of 7278 B = 92 % of the byte limit (**-2.0 kbit/s, -1.8 %**, same for KISS: 104.2 against 107.5); other block sizes were tried (1500 B: +0.4 kbit/s, 1969 B: worse because the 4th block no longer fits) and are not worth a rule;
4. 16-QAM 3/4: 70.2 measured, 70.19 ceiling for 7891 B blocks (100 %), table 68.1 / 70.9.
**Burst-filling block size (task 0052; the rows above are the OLD state with 2403 B blocks and stay as measured).** In automatic mode `NativeNode.block_size(dest)` uses `tnc.fillplan` (`NativeClient.fill_plan`):
the largest message length such that `n` messages fill the burst exactly, `n` the smallest count with a message of at most `max_frame` (2414 B). With 7936 B bursts (16 codewords: 32 B offsets) and the 11 B DATA header: 4 messages of 1974 B = 4 x 1974 + 32 + 8 = 7936 B,
i.e. **block 1963 B** (before 3 x 2414 B in a burst of 7302 B = 92 %). The size is asked for every transfer with the mode of the next burst to the peer (QUERY_PEER; a station the modem has not heard: the top mode 64-QAM 5/6 at 28.3 ksym/s, the link is expected to climb);
the block of a transfer is fixed (it is in the OFFER), so a mode change inside a transfer is only followed by the next one; every 28.3 ksym/s mode is capped by the 7936 B limit, so the plan is the same for all of them and a climb does not matter there.
Fixed modes are unchanged (one message of 7902 B fills the burst). Rerun of the automatic rows (`python -m apps.filexfer.native_grid --auto-only`, `apps/filexfer/results/native_0052_fill/`, the same seeds and sizes as above; 90 runs, 13 s; the "old" column is the same grid run on the code before the change, so both columns are from the current radio emulator):

| automatic, 5 MB, native | old 2403 B: as emulated | new 1963 B: as emulated | gain | old: table conv. | new: table conv. | gain | mean burst, old -> new (user bytes) |
|---|---|---|---|---|---|---|---|
| AWGN 22-30 dB | 107.2 | **108.7** | +1.5 | 100.3 | **102.1** | +1.8 | 7263 -> 7921 |
| AWGN 16 dB | 85.3 | 86.2 | +0.9 | 80.1 | 81.3 | +1.2 | 7263 -> 7921 |
| 5 Hz fading 30 dB | 95.9 | 96.8 | +0.9 | 87.9 | 89.1 | +1.2 | 7263 -> 7921 |
| 5 Hz fading 22 dB | 62.2 | 63.3 | +1.1 | 57.8 | 59.1 | +1.3 | 7262 -> 7917 |

The gain is +1.5 kbit/s (+1.4 %) as emulated and +1.8 kbit/s in the table convention at 64-QAM 5/6 (the expected 2.0 kbit/s is the ceiling: the burst is now 99.8 % full, the rest is the exchange of the short last burst and the ramp-up from the base mode); the automatic mode is now within 0.5 kbit/s of the fixed 64-QAM mode (108.7 against 109.2).
KISS is unchanged (its 2387 B frames are cut by the profile of the KISS client, not by this helper). 1 MB: 106.7 -> 108.1, 100 kB: 101.2 -> 102.3 (AWGN 30 dB). Cost: none in goodput; a link that stays at the base mode sends 1 message of 1974 B per burst (82 % of the 2426 B the 3 s air-time cap allows)
instead of 2414 B: the 90 ms exchange overhead (53.2 ms since task 0088) is 3.5 % of the longer burst and 4.3 % of the shorter one: a loss of about 0.8 % (about 0.06 kbit/s at the base mode; computed, not measured).
**Goodput rule: what the native profile costs.** Nothing in it lowers the goodput of a loss-free link below the table values (native 102.7 / 67.4 against 104.1 / 68.1 in the table convention = -1.4 / -0.7 kbit/s, explained above). Choices that cost something, with the effect:
the offer, accept and final-report exchanges are three reliable messages per file (about 0.35 s: -4 kbit/s on a 100 kB file at 64-QAM 5/6, -0.4 kbit/s on 1 MB, the same as KISS); the 15 s idle report and the 4 s final wait cost nothing in normal runs (they only act when something is lost);
the automatic-mode block of 2403 B costs 2.0 kbit/s as described (the limit is the owner's decision, not the program's). A different air-time cap at the base mode would change it (owner's choice).
**Not measured / limits:** a real modem (native server on hardware: not built, `docs/field-day-plan.md` item "File transfer on the native interface"); the unreliable burst of a 5 Hz Rayleigh model is the one of `tnc.radiolink`; the 100 MB folder cap and other receiver rules are the same as before.

## Direwolf contrast (not run here)
Two Direwolf instances need an audio path between them (virtual sound cards, for example ALSA loopback `snd-aloop` on Linux or VB-Cable on Windows), or two radios. Each instance:
`MODEM 1200`, `KISSPORT 8001` (second one `8002`), `MYCALL OE3AAA` / `OE3BBB`. Then `python -m apps.filexfer listen --call OE3BBB --kiss 127.0.0.1:8002 --auto-accept OE3AAA` and
`python -m apps.filexfer send testfile.bin --to OE3BBB --call OE3AAA --kiss 127.0.0.1:8001 --assume-rate 1200 --round-max 8` (small rounds suit Direwolf's queue; the 60 s warning will
ask). Direwolf ignores `SETHARDWARE`; the program stops asking after three tries. `python -m apps.filexfer testfile 100k` creates the seeded test file (never committed). The tests skip
the Direwolf case when `direwolf` is not on the PATH.

## To re-run with task 0040 (aggregation, radio ACK, measured PER tables in `tnc/`)
1. `python -m apps.filexfer measure 100k --backend emulator` and `1m` with the new emulator (the program already only needs `tnc.links` / `tnc.server`; `simchannel.ShapedLink`
   wraps any ModemLink, drop it if the new emulator serialises frames itself) for modes 0, 5, 9 and symbol rates 0/1/2; compare to the table above.
2. Tune `--round-max` and `Config.round_target_s` (with aggregation a round of 64 blocks is 16 kB, 4 bursts of 4 kB; check the report timer against the real burst length).
3. If the radio ACK removes losses, the lossy-link features (shrinking rounds, repeated POLL block) should stay dormant: check `retx` in the run log is 0.
4. SETHARDWARE: the program uses only QUERY_RX; a goodput or rate query of the new TNC (a proposed `GET_STATS`) would replace the table-based first estimate.

## Code map and tests
`protocol.py` (wire format), `store.py` (quarantine), `engine.py` (state machines, no I/O), `station.py` (KISS TCP, worker thread), `webui.py`, `__main__.py` (CLI),
`measure.py` (test files, runs, plots if matplotlib is installed), `linkrate.py`, `simchannel.py` (shared channel, virtual clock).
Native profile (task 0050): `native.py` (`NativeNode`: block pipeline, results, restart), `station.py` (`NativeOut`, `NativeStation` over `tnc.native_client`), `nativesim.py` (the same node in process on `tnc.radiolink`, event-driven virtual clock; `KissStation` for the UI reference),
`native_grid.py` (KISS against native grid, results in `results/native_0050/`).
Tests: `tests/test_filexfer_protocol.py`, `_store.py`, `_engine.py` (virtual time: loss, duplication, reordering, truncation, accept / reject / abort, resume, the 60 s logic, hostile input),
`_transport.py` (real KISS TCP, loopback and emulator backends, web UI, CLI), `_native.py` (native profile: in process on `radio_pair` with a virtual clock: clean and lossy, resume after link lost, offer refused by the user and by the cap, the modem's limit falling,
a lost connection, hash mismatch; through two real native servers and clients: clean, lossy, limit asked again after a mode change, mixed with a KISS client on the same core; CLI). Run: `python -m pytest tests/test_filexfer_*.py`.
