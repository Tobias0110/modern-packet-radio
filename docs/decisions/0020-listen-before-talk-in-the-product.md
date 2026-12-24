# 0020 Listen-before-talk is on by default in the product (amends the field-test setting of task 0017)
Status: accepted by the owner, 2026-10-21

## Context
For the first field tests (D1-D5) the owner guarantees that the frequency is free and wants no extra equipment at the transmitter, so task 0017 made LBT opt-in (`--lbt`, default off) in the test tool `sounder.tx`. The owner states that this is a test setting only.

## Decision
- **The released modem (M5 and later) performs listen-before-talk before every transmission, default ON**, as collision avoidance on a shared channel. It can be switched off only by an explicit, logged operator setting (for measurements and beacons on a cleared frequency), never by default and never by a build option.
- Sensing uses the modem's own receiver (an SDR is always listening): channel energy in the occupied 34 kHz against the calibrated noise floor plus a margin (as in `sounder/lbt.py`: noise floor + 10 dB), **and** preamble detection of our own frames (a started burst may be below the energy threshold but is decodable). After a busy channel: random back-off (p-persistent CSMA, slot time and p to be fixed when the MAC is designed, with the AX.25/AGW work), and a maximum waiting time after which the operator is informed instead of transmitting blindly.
- The TX path must not transmit while the receiver is blind (switching time, PA/relay delays are part of the sensing deadline).
- The LBT code and tests of the test tool stay in the repository (`sounder/lbt.py`, `--lbt`, `tests/test_lbt.py`) as the starting point; the field-test default stays OFF as decided on 2026-10-18.

## Consequences
Roadmap M5 (MAC) gets an acceptance criterion: no transmission into an occupied channel in a two-station test with a third interferer. The hardware choice for the product must keep the RX available while the TX is armed (full duplex SDR or fast TX/RX switching).

## Update 2026-10-30 (task 0040, planning update 33): the radio ACK and the retries of one exchange are exempt from a new back-off
Status of this update: agreed by the owner (docs/tnc-design.md section 11 item 1); this ADR is a project rule, not a legal one.
- LBT (energy and preamble sensing, p-persistent back-off, maximum waiting time) applies **once per exchange**, before the first burst of an exchange. An exchange is one aggregated burst of one next hop together with
  - the header-only ACK that the receiver sends after it (the receiver answers after its turn-around of about 14 ms; it transmits inside the exchange the sender won, so it does no new sensing for the ACK), and
  - the immediate retries of the sender: only the failed codewords again after an ACK with a bitmap, or the same codewords again after the ACK slot passed without an ACK (time-out counted from the end of the burst: turn-around + ACK air time + 5 ms = 58 ms). At most **3 retries** (4 transmissions in all) per exchange.
- Why: the retry follows 14 ms after the ACK, so the channel is not available to anybody else in that gap unless they start a burst inside it; an LBT back-off before every retry would make the loss recovery slower than the AX.25 time-out it replaces (study of task 0037: goodput stays flat against codeword loss only with the quick retry) and would hand the channel to another station in the middle of an exchange. The number of retries is bounded, so the exemption cannot occupy the channel for long: the longest exchange is 4 bursts of at most 0.5 s (airtime cap per burst) plus 3 ACK slots, about 2.2 s.
- What does not change: the first burst of every exchange, every burst of a new exchange (also the next burst to the same hop after an acknowledged one), broadcast bursts (no ACK, no retry) and the operator-only switch-off remain as decided above. Proposed safeguard (my addition, not part of the owner's decision: owner to confirm): if the channel is found occupied during an exchange, that is, a retry or the ACK would start while a foreign burst is detected (preamble of another station inside the turn-around), the sender ends the exchange (gave up for the rest of the codewords, reported to the TNC) and goes back to LBT with back-off for the next burst; the receiver does not answer a burst while it is itself decoding a foreign preamble. These two rules are requirements for the native module if confirmed; the emulator of task 0040 has no collisions and does not model them.
- Implementation: `tnc/radio_ack.py` (`TxExchange`, `run_exchange`: no waiting between the ACK and the retry), test `test_no_listen_before_talk_inside_the_exchange` in `tests/test_tnc_radio_ack.py`.

## Addendum 2026-11-03 (task 0051): a rate-start probe and the data burst after it are one exchange
Status: owner decision of 2026-11-03 (first contact `b2` on by default); this ADR stays a project rule.
- The header-only probe of first contact `b2` (and of an ageing ping, `--expiry cost|always`) and the data burst that follows its ACK are **one exchange** for listen-before-talk: LBT applies once, before the probe (or before the data burst when no probe is needed); the probe's ACK, the ping retries (3 tries) and the data burst that comes next need no new sensing or back-off, exactly like the ACK and the retries of the update of 2026-10-30. The same safeguard holds: a foreign burst detected in the gap (turn-around of the probe ACK, evaluation of the report) ends the exchange; the next burst goes through LBT with back-off.
- A probe that is not answered (3 tries, `unreachable`) ends the exchange; the next message to that station starts with LBT and a probe again.
- Why: a back-off between probe and data burst would hand the channel away in the middle of an exchange and cost a slot time per first contact; the probe is only 39 ms long (a ping with 3 tries adds at most 3 x (39 ms + ACK slot) to the exchange bound of the 2026-10-30 update).
- Code: the emulator has no LBT back-off (`tnc/radiolink.py` header, `RadioMedium.advance`), so no wait exists between probe and data burst; nothing had to be changed. The native module must not place its back-off between them. Documented in `docs/tnc-design.md` section 15.

