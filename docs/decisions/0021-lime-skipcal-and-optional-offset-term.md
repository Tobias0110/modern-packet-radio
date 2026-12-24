# 0021 RX stream of the Lime with skipCal; the receiver offset term stays optional and off
Status: accepted by the owner, 2026-10-23

## Context
Task 0019: the 64-QAM limit of the Lime loopback (16-22 dB SINR) was a TX LO line at the signal centre. Cause: LimeSuite calibrates the RX stream at activation with the TX as test source and leaves the TX in a different state (LO -9 to +1 dBc instead of -40 dBc, IQ balance 0.92-0.02j); the DC register read-back looks unchanged. With `skipCal=true` on the RX stream the stored null holds: loopback SINR 35-36 dB, 64-QAM 5/6 PER 0 in three runs. A constant-offset term in `rx_v1` (constant LS regressor, leave-one-out choice, pilot refinement) also recovers a line up to -8 dB and costs nothing on a clean channel.

## Decision
1. The RX stream of the Lime is always set up with `skipCal=true` (`sounder.lime.RX_STREAM_ARGS`), also in the final modem, where TX and RX share the chip. The RX is never calibrated.
2. The loopback tests treat the transmitter like the air path: stored TX null, no receiver-side correction. The owner prefers this because it is closer to an on-air test.
3. The receiver's offset term is kept as an option (`rx_v1.OFFSET_LS` / `OFFSET_POST`, tests set it explicitly) but is **off by default** and not in the C++ port scope. Revisit it if a foreign transmitter with an uncalibrated LO (about -12 dBc) is heard on the air; the limitation known today is a non-fading leak under emulated fading (partly recovered only).

## Consequences
Receiver results stay comparable with all earlier measurements. A station whose transmitter leaks more than about -25 dBc will lose the high 64-QAM modes until the option is switched on.
