# I2S frame file (stage-B bench, task 0075 item 4)

Existing: the record / play idea of `two-board-link-test-plan.md` stage B; `cpp-spike/src/i2s_duplex.cpp` (ALSA access, no file output). New: this file format and its tools. Definition in code: `cpp/tools/i2s_file.h` (C++) and `tools/i2s_file.py` (Python); `tests/test_i2s_file.py` checks that the two and the C++ tools agree.

A recording is a **64-byte header followed by raw frames**; a frame is two 32-bit little-endian words (slot 0, slot 1), exactly what ALSA S32_LE delivers for a stereo capture of the SX1255 B2 stream. Words are stored as received; the tools never reorder them.

| offset | type | field | meaning |
|---|---|---|---|
| 0 | u32 | magic | bytes `I2SF` |
| 4 | u16 | version | 1 |
| 6 | u16 | header_bytes | 64; frames start here (a reader skips unknown extra header bytes) |
| 8 | u32 | sample_rate_hz | frames per second = word-select rate (150000, 192000, 200000, 226400, ...) |
| 12 | u8 | slot_bits | 32 (the only value accepted) |
| 13 | u8 | channel_order | 0: slot 0 = I, slot 1 = Q (the working assumption: I = left, Q = right); 1: slot 0 = Q, slot 1 = I |
| 14 | u8 | sample_format | 0: sample in the top bits of the word (MSB aligned, `IISM_truncation` = 1, register 0x13 = 0x2C as sxxcvr), signed, full scale 2^31; 1: sample in the low 24 bits (S24_LE), sign-extended from bit 23, full scale 2^23 |
| 15 | u8 | flags | bit 0: the SoC was the I2S slave (chip = master); bit 1: the stream has gaps (overruns were counted, not repaired) |
| 16 | u64 | first_frame | frame counter of the first frame of the file (from the stream start; 0 for a first file) |
| 24 | u64 | frame_count | frames in the file; 0 while writing and for a pipe; readers then use the file length |
| 32 | u64 | start_time_ns | CLOCK_REALTIME at the start of the recording, 0 if unknown |
| 40 | u32 | overruns | capture overruns counted by the recorder |
| 44 | u32 | period_frames | period size of the capture (information) |
| 48 | 16 bytes | zero | padding |

**Open points (labels, not facts; check with the tone test of bench plan step 3):** (1) which slot is I: `sx1255-interface.md` says I = left, Q = right (LinHT article), the datasheet does not say; the header field and `--channel-order` / `stageb_convert --order` make it a label; (2) bit alignment: the sxxcvr setting is MSB aligned in a 32-bit slot (`sample_format` 0); for our 24-bit-slot plan (`dai-tdm-slot-width = <24>`) the data would arrive as S24; the label `s24low` and `--sample-format` cover it, which one the H3 delivers is to be seen on the first capture; (3) spectrum sign: `stageb_convert --conj`; (4) the slot phase after a start (one slot shift = I and Q swapped, `sx1255-interface.md` 4c) is not corrected by these tools; `--channel-order qi` or `--swap-slots` is the manual fix, the automatic check belongs to the I/O layer.

## Tools
| tool | where | what |
|---|---|---|
| `i2s_rec` | `cpp-spike/src/i2s_rec.cpp` (ALSA like `i2s_duplex`, built by `cpp-spike/build.sh`) | device -> file. `--device file:RAW` / `-` / ALSA name (required), `--out FILE` / `-` (required), `--rate`, `--alsa-rate` (the dummy rate 192000 of the slave32 overlay for a real 150000), `--seconds` (default 10) or `--frames`, `--slave`, `--channel-order iq|qi`, `--sample-format s32msb|s24low`, `--allow-gaps`. Capture only. An overrun stops the recording (exit 3) unless `--allow-gaps`. SIGINT / SIGTERM end cleanly with a finished header. One JSON line on stderr |
| `i2s_play` | same | file -> device, with an **underrun counter** (summary line, exit 3 if any). **No default device; an ALSA device is refused without `--transmit`** (a playback stream feeds the chip's TX path). `file:PATH` / `-` need no flag. `--swap-slots` |
| `stageb_convert` | `cpp/tools/stageb_convert.cpp` (built by `cpp/build.sh`) | file -> complex float32 -> `RateAdapter` (192 / 150 / 200 kS/s -> 226.4 kS/s) -> `.cf32` at 226.4 kS/s, the input of `idle_bench idle --noise-file`. `--order file|iq|qi`, `--conj`, `--no-adapter`. Prints a 10 ms power envelope (peak window, median, ratio) |
| `tools/make_stageb_synth.py` | Python | synthetic file at the device rate: noise plus one v1 burst through the TX adapter model |

Test hooks: `--inject-xrun-at F,...` on `i2s_rec` / `i2s_play` makes a file device report an overrun / underrun at frame F (for the tests; not for the board).
