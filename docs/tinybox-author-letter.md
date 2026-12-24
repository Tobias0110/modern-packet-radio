# Questions about Tinybox / kisshub for a new high-speed KISS TNC

*To: the author of Tinybox (OE3GAS). From: Tobias, OE3TEC. Draft prepared 2026-10-31; please edit as you like before sending.*

Hello,

I use Tinybox as my BBS and I am building a software-defined packet modem with a KISS TCP port, and Tinybox is the first program I want to run on it. It is an amateur project; nothing here asks you to change anything. I would be glad for your answers to the questions below, and for your thoughts if you see a better way.

## What the modem is, in five lines
- Single-carrier QAM (QPSK, 16-QAM, 64-QAM) in a 34 kHz channel on 2 m (70 cm later); raw rates from about 3.5 to 140 kbit/s, chosen automatically per link from the signal quality.
- The TNC speaks KISS over TCP (the way kisshub connects to a TNC today) and a few extra commands through KISS SETHARDWARE.
- One radio transmission has a fixed cost of about 90 ms (preamble, header, turn-around), so it sends **several AX.25 frames queued for the same next hop in one burst** and acknowledges the burst itself (a short radio-level acknowledgement, repeated within about 0.1 s when a part is lost). AX.25 should rarely see a loss.
- With one 256-byte frame per transmission the end-to-end speed is only 10-14 kbit/s; with a full window in one burst we reach about 30 kbit/s at the best mode with window 7, and about 70 kbit/s with modulo 128 and selective reject (simulation with the measured error curves; not yet on the air with Tinybox). For comparison, VARA FM wide gives 5-10 kbit/s in practice. So **the link-layer settings of the client decide how much of the speed is used.**
- I run Tinybox as an external program against the TNC. I do not copy or modify any Tinybox code (it is GPL-3.0, my own licence is not chosen yet).

## Questions
**A. Link layer (this decides most of the speed)**
1. **Modulo 128 / SABME and selective reject:** does Tinybox use extended (modulo 128) mode and SREJ in practice? Is it chosen per link (SABME, falling back to SABM) or only through the configuration (`maxframe_ext`)? With window 7 and 256-byte frames at most 1.8 kB are in flight per round trip; with window up to 127 a long transfer can fill bursts of several kB.
2. **XID (AX.25 v2.2):** is XID negotiation (information-field length, window size) implemented, on the sending and on the receiving side?
3. **Frame length:** `paclen` is limited to 256 in the configuration. Is that a hard limit of the program, or only the default? Our TNC accepts frames up to 7.9 kB; would a larger information field (negotiated by XID with partners that support it) be possible, and does Tinybox use the v2.2 segmenter?
4. **Poll bit on the last I frame of a window:** Tinybox sets the poll bit only on the enquiry after T1. A poll on the last I frame would bring the receiver's RR at once; in my simulation that is 30 / 42 kbit/s (window 4 / 7) for any T2 against 22 / 32 kbit/s at T2 = 0.1 s. Would an option (for example `poll_last = yes`) be possible?
5. **T2:** I read that Tinybox restarts T2 with each received I frame, so that a burst of frames is answered by one RR after a short quiet time. Is that right? Is 0.15 s a usable value?

**B. Timers and pacing in kisshub**
6. **Profile for a fast modem:** my proposal is `air_baud` 57600, `txdelay_ms` 100, `max_lead_ms` 1500, `maxframe` 7, `t2_sec` 0.15, `t1_min_sec` 1.0, `t1_max_sec` 30 (full table with reasons and test results in the attachment). Could kisshub ship such a profile (name e.g. `packetmodem`), or what is the right way to provide it?
7. **Release of a window:** the TNC groups frames that arrive within about 10 ms. Does kisshub hand all frames of a window to the TNC back to back (it did in my tests), and is that behaviour stable?
8. **Start value of T1:** `srt_init_sec` (default 2.5 s, so the first T1 is 5 s) can be set in `tinybox.conf` but is not part of the kisshub recommendation. Could it be?
9. **Speed information from the TNC:** `air_baud` is one static number, while the modem changes its speed by a factor of 40. We can answer a KISS SETHARDWARE query with the current mode and net rate. Would kisshub be willing to use such a value for its pacing and for the start of T1 (we would write the exact format)? If not, no problem; a good static value works too.

**C. Traffic and data**
10. **Other traffic:** besides I frames and the usual S/U frames, which frames does Tinybox send (UI beacons, XID, TEST), and are KISS persistence / slot time / TX-delay commands sent by kisshub or only configured? Our TNC does its own listen-before-talk and accepts these commands without needing them.
11. **Real traffic for testing:** would you share the JSON links file and `/status` of a few real sessions (callsigns removed): frame sizes, retransmissions, acknowledgement times? That is exactly what I need to test the aggregation against real traffic. Alternatively I record it on my own station (tcpdump on the kisshub port; I will not publish any payload or callsign).
12. **A real test:** if you are interested, later I can offer a test of Tinybox over the air between two stations when the modem has been tested on the band (with both stations licensed, of course).

## Attachment
`docs/tnc-tinybox-profile.md` (proposed profile, test results and background). Everything is simulation so far (a software channel with measured error curves; no radio test with Tinybox yet). We found an error in our channel model after the attachment was written; the throughput numbers in it are being recomputed and are somewhat optimistic at the slower modes. The proposed timer values are not expected to change, and I will send the corrected numbers.

Thank you and 73,
Tobias, OE3TEC
