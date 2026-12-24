# 0027 Native TCP host interface and an ARDOP-style profile
Status: **direction accepted (owner, 2026-11-02, planning update 41)**; protocol details proposed in `docs/native-interface.md`, to be fixed by tasks 0048-0050.
Superseded in part (2026-12-16): the SSID rule of this ADR (base callsign identifies the radio partner, SSID per item in kind 3) is superseded by tasks 0093 / 0094 (owner, 2026-12-15 / 2026-12-16): the SSID is part of the on-air address (destination hash over the full call, `src_ssid` in frame v1 byte 19), kind 3 is retired, CONNECT_REQ carries no SSID bytes; see `docs/frame-v1.md` section "The address with the SSID" and `docs/public/callsign-encoding.md` v1.1. The rest of the ADR stands.
**Task 0049 (2026-11-03): the ARDOP-style profile is implemented** (simulation only, from the public spec; `docs/ardop-profile.md`): TCP variant, command and data ports, FEC as broadcast, ARQ with a session layer (kind-2 items, `docs/native-protocol.md` section 9), PING on the header-only probe. Goodput of the stream equals native messages (0.05 % loss at 7.9 kB and above). Compatibility with real client programs is **not** claimed until the owner has traced one (section 8 of the profile document).

## Context
KISS carries AX.25. The AX.25 header, the connected-mode window (about 30 kbit/s with window 7 at 64-QAM 5/6 against 87-104 kbit/s for 4-8 kB messages), S frames and after-the-fact aggregation all cost goodput, and KISS cannot report delivery, retries or SNR per message. Over the air nothing depends on AX.25 (the modem is only compatible with itself). The core (`tnc/`) already moves opaque items per next hop with radio ACK and rate control.

## Decision
1. A second front end on the same TNC core: **TCP, one client, localhost by default, no UDP**; a message-oriented native protocol (messages up to `max_frame`, delivery result per message). No stream of our own in the native protocol.
2. An **ARDOP-style host interface** (public spec Rev 0.2) as a profile on the same core, with a small session layer only for its ARQ mode; FEC maps to broadcast.
3. A **kind marker in the packing layer** (top 3 bits of the 2-byte item length): AX.25 and native items can share bursts and are told apart on receive. Frame v1 unchanged.
4. KISS stays as the compatibility path. `apps/filexfer` gets a native profile.
5. Every part is checked against goodput. First-contact rate start (first burst one codeword; first estimate from heard bursts) is a measured proposal, not a decision.

## Measured (task 0048, 2026-11-03, simulation)
* Kind marker final (`docs/cpp-handoff.md`, "Pack format"); costs 0 bytes; AX.25-only bursts byte-identical.
* Native messages through client, server, aggregator and emulator: 64-QAM 5/6 14.0 / 25.2 / 42.3 / 63.9 / 85.9 / 102.9 kbit/s for 256 B .. 7902 B (table convention; -3.0 .. -1.1 % against `docs/tnc-design.md` section 3, all from pack overhead and the 4.1 ms difference between the two air-time models, 0.2 % or less from the native path). Aggregated small messages: about 106 kbit/s.
* First-contact probe (`--first-contact b2`): +1.4 / +15.2 / +8.7 kbit/s on the first 10 messages of 256 B / 2 kB / 7.9 kB. Station profiles (`--profile fixed|mobile`): +1.28 / +1.30 kbit/s mean on a traffic mix of 8 channels, wrong choice at most -2.7. Options, default off (owner decision pending; `analysis/results/rate_start_0048/report.md`).

## Consequences
New code in the Python TNC only (the C++ module boundary does not change; per-burst SNR, per-codeword results and end-of-burst times are already requested in `docs/tnc-design.md` section 6). The pack format must be settled before it goes into the C++ specification. Security: every client can make the station transmit, so localhost by default and a token otherwise. No encryption anywhere (amateur rules). Two interfaces to maintain; the core is shared.

## Update 2026-11-03 (planning update 42): owner decisions after task 0048
* **First contact `b2` (header-only probe) on by default**, for KISS and native traffic; the probe and the data burst are one exchange for listen-before-talk.
* **Station profile default `auto`** (fixed constants plus the variability detector; `fixed` and `mobile` remain selectable); the profiles carry the slower rate-controller filter (alpha 0.15 fixed, 0.25 mobile), the ping threshold and `T_valid` 300 / 30 s; margin growth off; passive blending, heard-burst start and a station-info item are not adopted.
* **Native messages above 2414 B are refused in automatic mode** (`max_frame` in the base mode, as for KISS); 7902 B in a fixed mode; clients read QUERY_LIMITS again after a mode change.
* **Exchange convention:** the tables of `docs/tnc-design.md` section 3 (burst + 90 ms) stay the convention for published and VARA-comparison numbers until the exchange has been measured on hardware; the emulator's convention (burst + 53.5 ms) is the self-consistent one with the definition in `tnc/airtime.py` (the 90 ms contains header, ACK and turn-around, the table's burst airtime already contains the header: about 37 ms counted twice, to be verified in task 0051).
* **SSIDs are supported on the air** (`docs/native-interface.md` section 8): ~~base callsign identifies the station and the radio partner, the SSID travels per item (kind 3),~~ **[superseded by task 0093 A, owner 2026-12-15: the SSID is part of the address, every SSID is an individual station: destination hash of the full call, sender's SSID in frame v1 header byte 19, kind 3 retired; the base callsign in clear still identifies the station (ADR 0008)]** local callsigns (MYCALL + up to 10 MYAUX) as ARDOP has them; supersedes "the SSID is not carried".

### Measured (task 0051, 2026-11-03; simulation)
* New defaults (b2 + expiry cost + profile auto) against `legacy` on the study's traffic mix (60 messages 256-7936 B, 8 channel kinds, 10/16/22 dB, 100 paired seeds): **+0.0 to +6.0 kbit/s, no cell lower** (e.g. AWGN 22 dB 66.2 → 71.4, walk 22 dB 30.8 → 36.7); link level KISS AWGN 22 dB 67.8 → 73.3, native (≤ 2414 B messages) 42.6 → 46.9 kbit/s (`analysis/results/defaults_0051/`). The new profile with first contact `a` alone is within noise of legacy (up to 0.3 kbit/s below): the gain comes from b2 together with the slower filter. `legacy` is bit-identical with the behaviour before task 0048 (golden digest).
* SSIDs (kind 3, 2 bytes per message): -0.10 % at 256 B and -0.06 % at 2048 B single messages (64-QAM 5/6), -0.59 % for aggregated 256 B messages, -2.4 % for aggregated 64 B messages; no cost without SSID (`analysis/results/ssid_0051/`).
* Exchange convention: the tables count the data burst's header twice (36.75 ms); see `docs/tnc-design.md` section 16.

## Addendum 2026-11-04 (task 0052, planning update 43)
* **Exchange convention decided (owner, 2026-11-03):**
  * Every goodput table has two columns:
    * **conservative**: burst + 90 ms, the headline;
    * **protocol**: burst + 53.25 ms.
  * A third column, **measured (wall-clock)**, stays empty until the closed-loop day.
  * Definition and tables: `docs/tnc-design.md` section 3. Numbers: `analysis/two_column_0052.py`.
  * **Void since 2026-12-07 21:51 (owner decision, task 0088): the two columns and the "conservative = headline" decision are invalid (the 90 ms counted the header twice); one definition, exact burst + TA + ACK; `docs/goodput-figures-status.md`.**
* **Receive filter: OFF by default (monitor).**
  * Every decoded burst is delivered.
  * AX.25 items go to the KISS client, whoever they are addressed to.
  * Native items (kind 1 / 3) of other stations go to the native client with RX_MESSAGE flag bit 1 (foreign) and a u16 `dest_hash` after `t_end`. This is a layout change; no external clients exist.
  * Settings: `--rx-filter on|off`, SETHARDWARE 0x11 / 0x12, native SET key 8.
  * With the filter on, a burst is accepted for a local call, an alias or broadcast. An alias is an aux entry such as WIDE1 or RELAY; it is never the primary call or the frame v1 source.
  * The ARDOP profile ignores foreign session items; only a foreign ID is passed on, for MONITOR.
  * Field recordings: all 45 443 decoded bursts were our own broadcast test frames, so none was foreign.
  * Python receiver cost of decoding foreign payloads: about 0.21 CPU s per second of foreign air (`docs/cpp-port/porting-notes-inputs.md`).
  * No goodput effect.
* **Burst-filling message size.**
  * The 2414 B message limit in automatic mode (owner decision 3) stays.
  * The clients' block size recovers the 2.0 kbit/s it cost. `tnc.fillplan.plan()` picks the message length at which n messages fill the burst exactly: 4 × 1974 B at 7936 B.
  * `NativeClient.fill_plan(peer)` queries the limits and the peer, then plans. The plan is valid for the mode and limits at query time; ask again after SETTING_CHANGED or a peer rate change.
  * Used by the native file transfer: automatic mode 107.2 → 108.7 kbit/s protocol, 100.3 → 102.1 conservative, now within 0.5 kbit/s of fixed 64-QAM 5/6.
  * Used by the ARDOP session layer: burst fill 91.7 % → 100 %, 107.7 → 109.1 kbit/s.
* **ARDOP session repeats (ping fallback).**
  * A DATA item first gets 3 full-burst exchanges. After that, header-only probes go out about once a second, and the item is repeated only when a probe is answered.
  * The link counts as lost after `--link-lost-s` (default 20 s) without an answered probe, or after 16 exchanges.
  * `--link-lost-s` is a server flag because the ARDOP spec has no command for it; `ARQTIMEOUT` is the idle timeout. `--probe-after 0` restores the old behaviour.
  * No goodput effect on a working link: at 10 % codeword PER the 1 MB results are bit-identical, 87.3 / 83.1 kbit/s at 64-QAM 5/6 (protocol / conservative).
  * Streams survive outages of up to about 20 s, where 10 s was the old limit. Under random outages (one every 30 s, mean 5 s) the stream loss rate drops from 52 % to 5 %.
  * The price: a dead link is declared after 26-30 s instead of 6-10 s.
* Documentation for application authors: `docs/native-client-guide.md` (sizing and burst-filling rule from `tnc.fillplan`; every Python example is run by `tests/test_native_guide_examples.py`).
* **Pat v1.0.1 as a real ARDOP client** (emulator only, network namespace with loopback only, test calls TEST1 / TEST2).
  * Connect, 8 kB and 100 kB messages, and disconnect work in both directions at 64-QAM 5/6 and 16-QAM 3/4.
  * Goodput (protocol column):
    * The first message runs at the stream's speed: 108 / 70 kbit/s.
    * The second message reaches 97 / 64 kbit/s, because of B2F's half-duplex turn of about 0.9 s.
  * The ARDOP host interface now has **two dialects, chosen per connection by the first command line**:
    * the spec's (`C:` / `D:`);
    * the plain one Pat uses (no prefixes). In it, data frames to the host are cut at 4000 bytes, because Pat panics on frames over 4096 bytes.
  * Two small deviations from the spec's "ignored / no reply", because Pat waits for them:
    * `DISCONNECT` in DISC is answered with `NEWSTATE DISC`;
    * `BUFFER 0` precedes `DISCONNECTED`.
  * Pat confirmed that the `d:` count includes the 3 tag bytes. Winlink Express has not been tried.

## Owner decisions 2026-11-03/04 (planning update 44, task 0053 item 1)
- **Dead-link time kept:** with the ping fallback an ARDOP session declares the link lost 26-30 s after a dead link (`link_lost_s` 20 s, `probe_after` 3). `--link-lost-s` stays a server setting; no goodput effect.
- **Plain ARDOP dialect accepted:** besides the spec's `C:` / `D:` framing the host port accepts the prefix-free form Pat uses (chosen per connection by the first command line; plain data frames cut at 4000 bytes). This deviation from the spec text is accepted.
- **Connect wait:** the wait for CONNECT_ACK after the radio ACK of a CONNECT_REQ becomes 1.5 s per attempt (was 4 s), a setting (task 0053 item 1a).
- **Winlink Express is not supported;** the ARDOP profile is frozen as tested with Pat v1.0.1. The native interface, the ARDOP profile, filexfer and the session layer are frozen except bug fixes.
- **Hardware profile (task 0053 item 3):** the radio timing parameters (turn-around, ACK slot and time-out, minimum ACK delay, exchange overhead, TX / RX latency, blind time, LBT preparation) are one profile (`tnc/hwprofile.py`): `--hw-profile`, SETHARDWARE 0x13 / 0x14, native SET key 9, a trailing `hw_profile` field in LIMITS (additions only, no version change). Default `protocol` = the earlier constants.
