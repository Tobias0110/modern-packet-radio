## Front end (interpretation)

`analysis/rx_v1.py receive()` takes the recording at 226.4 kS/s, near 0 Hz, and applies no channel filter: its front end is the search decimator of `analysis/rx_v1_search.py` (4:1, 81 taps) inside `S.detect`, then refine, header stage, payload stage. The 125-tap channel filter at the full rate belongs to the capture path, not to `receive()`, and it is not ported. So the C++ side runs exactly the same chain with the ported parts (Decimator -> BurstSearch::detect -> Demodulator::demodulate per candidate, busy rule of `receive()` applied in the tool), and both receivers read the **same float32 file** (the recording is rounded to complex64 once, the Python receiver gets that rounded array). No filter is applied to either side. The 18 dB Es/N0 is that of the payload data symbols (`synth_v1.recording`: noise scale from the Es of the Python burst info, which holds for the C++ burst too since both bursts differ by 1.1e-7 relative RMS).

## Reading of the table

- Equality is not trivial: 1379 of the 4500 frames fail (64-QAM 5/6 at 18 dB is below its 20.8 dB design threshold, the ALPINE fades and the cells at the design threshold fail 24-40 % on purpose) and every one of them fails in all four combinations, with the same codeword CRC pattern; no frame is received by one combination only. Python RX and C++ RX also give the same header decision and codeword pattern on every one of the 4500 recordings of the Python TX (column `cw_pattern_differs_py_vs_cpp` in results.json: 0).
- TX: the C++ and the Python burst have the same length in every case and a relative RMS difference of at most 1.1e-7 (float32 rounding), so the TX side changes no outcome (PP/CP column 0).
- Reference, float Viterbi of Python (the default of the Python receiver): its outcome differs from the integer Viterbi in 12 of 4500 frames, all in cells at or beyond the design threshold of 64-QAM 5/6 (256 B clean 18 dB 9, 256 B ALPINE 18 dB 1, 2048 B ALPINE 21.8 dB 2; net effect on the FER of those cells at most 4.5 points, in both directions). The integer Viterbi is the normative decoder (2026-11-17), so the C++ port is compared with it; the C++ result is identical to the integer one.
- Goodput: (1 - FER) x 8 x user bytes / exchange time, `tnc.hwprofile exchange_time_s(burst air time)` of profile sdr-dev (burst + 0.469 s) and h3_batch_neon (burst + 0.09 s); one value for both modems, so the goodput of the C++ modem equals that of the Python modem in every cell, as the FER does. No decision of this task reduces goodput (0 kbit/s).
- Not covered here: ACK / header-only frames, two bursts per recording, STRESS, payload rates 1 and 2, the other 8 modes, frame sizes other than 256 / 2048 / 7936 B (the 3b check `demod_port_0075` covers modes 0..10, rates 0..2, 1..7936 B, STRESS, truncated and two-burst recordings stage by stage). Only one frame per recording, CFO uniform +-5 kHz, SFO uniform +-50 ppm.

## Verdict

PASS. Over 4500 frames in 27 cells the C++ modem (TX build and RX chain) takes exactly the same frame decisions as the Python modem with the integer Viterbi: FER identical in every cell for Python TX / Python RX, Python TX / C++ RX, C++ TX / Python RX and C++ TX / C++ RX, no disagreeing frame, payload SINR figures within 4.4e-4 dB. No bug found in any module.

## Reproduce

    bash cpp/build.sh release --build-dir cpp/build-loop0075
    python3 -m analysis.loopback_0075 --cases 200 --cases-thr 100 --jobs 2 --out analysis/results/loopback_0075      # PC, 3611 s on 2 jobs
    python3 -m analysis.loopback_0075_report analysis/results/loopback_0075                                           # report.md again from results.json + notes.md

Larger grid on the sim-box (not run; about 0.8 s CPU per frame, 2000 frames per cell = 54 000 frames = about 12 h CPU, about 13 min on 54 jobs; the sim-box /tmp is noexec, build on /work):

    sim-start; ssh sim-box 'cd /work/modern-packet-radio && bash cpp/build.sh release --build-dir /work/loop0075_build && \
      python3 -m analysis.loopback_0075 --cases 2000 --cases-thr 1000 --jobs 54 --build-dir /work/loop0075_build --tmp-dir /work/tmp --out /work/loop0075_out'; sim-sync-down
