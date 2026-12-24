# Reply to Matthias (draft for the owner to send, 2026-11-04)

Hi Matthias,

thank you for the new `cpp-style-guide.md` and `porting-guide.md` (v3) and the reply to review 2. Both are stored in `docs/cpp-port/` as received. The style guide and the
porting guide are yours; we propose changes and you decide. We will review the style guide once after the first translated module.

Decisions on our side (details in `decision-sheet-20261104.md`):
1. Equivalence: stage vectors with tolerances; 10 % PER thresholds of all 11 modes within +-0.1 dB (+-0.15 dB for the two highest modes); decoded burst counts on the excerpt set within 0.1 %.
2. Test data: short excerpts of our own transmissions are in git (budget 30 MB).
3. Performance numbers are pass / fail criteria for the board spike only; the first board numbers replace our assumptions.
4. A Python streaming receiver model is built and validated while the spike runs; the first C++ version may be the close block translation, written as state objects with a block API.
5. The spike is already on the cross-compilation route; we add a cross-compiled Python extension test. We also use Eigen's no-malloc flag in the C++ tests (`EIGEN_RUNTIME_NO_MALLOC`).
6. Module boundary: complex float32, interleaved, 226.4 kS/s, full scale 1.0, near 0 Hz; DC removal, channel shift and resampling are in the host layer; the hardware profile is a `create()` parameter.
7. `push()` is synchronous, event pointers are valid until the next call, codewords come from a fixed arena (16 x 496 B), the TNC owns the radio ACK.
8. The payload code is the K = 7 convolutional code, not LDPC (a wording error in our notes, now corrected).
9. Hardware independence: the module contains no device code. Radio timing (latency, blind time, ACK slot) is a profile of the host layer. The USB SDRs we use now are too slow for the protocol timing (bench measurement: HackRF turn-around about 200-250 ms, receiver blind 49.5 ms after a burst; the Lime with a hardware time stamp starts 0.5 ms after it), so they serve slow tests only; the final hardware will meet the protocol values.

Please tell us if one of the interface answers conflicts with the style guide.

Tobias
