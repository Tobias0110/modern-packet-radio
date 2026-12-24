# Task 0042: several virtual stations on one channel (owner idea, 2026-10-30)

Idea (owner): a software mixer that sums the TX streams of several modem instances and feeds the same received stream to each of them, so that to every
instance it looks like it has its own Lime. Purpose: collisions, listen-before-talk, hidden terminals, ACK timing and the TNC aggregator with more than two stations.
The HackRF stays for two-site on-air tests.

Planning assistant's opinion: good idea, in two stages. **Stage 1 (this task, simulation only, low priority, after 0038 and 0035):** build it in software on top
of `sounder/emu_radio.py` (FakeLoop), no hardware. Stage 2 (a mixer in front of the Lime) only if stage 1 leaves a question that needs real hardware timing.
Reasons: everything the mixer is for (who transmits when, who hears whom, what collides) is a property of the medium model, which software gives with
full control; the Lime adds one real thing, the USB pipeline latency, which we can model as a parameter (`latency_s`, already in the fake) and measure once.
Points to get right:
1. **Medium model:** N stations, a link matrix with per-pair gain (dB), delay, carrier offset (ppm), sample-clock offset (ppm; a common Lime clock would
   hide this), optional fading per pair from `sounder/channel_emu.py`, one noise source at the receiver. One shared virtual clock.
2. **Half-duplex:** a station is deaf while it transmits (its RX stream is muted for its own TX plus the turn-around time). A Lime loopback would feed the
   station its own signal, which a real radio does not hear.
3. **LBT and carrier sense:** a station senses the mixed stream as delayed by `latency_s`; the model must show hidden terminals (zero gain between two
   stations that both reach a third) and the effect of the pipeline delay on collision probability. Say which delay is realistic for the product (a few ms).
4. **Interfaces:** each instance sees the common radio interface (start/tx/now/wait/rx/release); processes or threads, one virtual clock owner.
5. **Outputs:** collision rate, goodput per station and total, fairness, retry statistics; reuse the TNC emulator tables of task 0040.
6. **Validation:** with two stations and no collision it reproduces the existing single-link results; check against the closed-loop run of task 0038 item 3 when it exists.
Rules: simulation box allowed (one run at a time), all cores except 2 busy only while a device transmits (not relevant here), no feature above 226.4 kS/s.
At the end: ROADMAP, `tools/sync-report.sh`, sync zip, `git tag -f claude-sync`.
