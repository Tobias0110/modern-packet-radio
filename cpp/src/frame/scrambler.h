// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// PRBS-15 scrambler of frame v1 (sounder/coding.py prbs15, sounder/frame_v1.py scrambler_bits). One function serves both directions:
// scrambling and descrambling are the same XOR. The object holds the one constant period of the sequence (32767 bits, computed in
// create()); the methods are const, nothing is carried from one call to the next (rules 1 and 2 of the streaming-ready design).
#ifndef MODEM_FRAME_SCRAMBLER_H
#define MODEM_FRAME_SCRAMBLER_H

#include <cstdint>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

class Scrambler {
public:
    // sounder/coding.py prbs15_period(): Fibonacci LFSR x^15 + x^14 + 1, seed all ones, one period of SCRAMBLER_PERIOD bits.
    static ErrorOr<Scrambler> create();
    Scrambler(Scrambler&& other);
    Scrambler(const Scrambler&) = delete;
    Scrambler& operator=(const Scrambler&) = delete;
    Scrambler& operator=(Scrambler&&) = delete;

    // sounder/coding.py prbs15(offset, n): out.size() bits (0 / 1 per byte) of the periodic sequence from bit `offset`
    // (any integer; a negative offset wraps like NumPy's modulo).
    void prbs15(int64_t offset, Span<uint8_t> out) const;

    // sounder/frame_v1.py scrambler_bits(seq, n): prbs15 from bit (4099 x seq + 1) mod 32767 (seq is a 16-bit field).
    void scrambler_bits(uint16_t seq, Span<uint8_t> out) const;

    // One byte of the sequence: the 8 bits from bit 8 x byte_index of scrambler_bits(seq, ...), first bit in the MSB (the packing of
    // sounder/coding.py bits_to_bytes). byte_index >= 0.
    uint8_t scrambler_byte(uint16_t seq, int64_t byte_index) const;

    // bits ^= scrambler_bits(seq, bits.size()), in place, bits as 0 / 1 per byte (frame_v1.py encode_payload, descramble).
    // Error: a value above 1.
    ErrorOr<void> scramble_bits(uint16_t seq, Span<uint8_t> bytes_of_bits) const;

    // The same XOR on packed bytes: bytes[i] ^= scrambler_byte(seq, i) (8 x bytes.size() bits, MSB first). No error possible.
    void scramble_bytes(uint16_t seq, Span<uint8_t> bytes) const;

private:
    explicit Scrambler(Buffer<uint8_t>&& period);
    static int64_t start_index(uint16_t seq);

    Buffer<uint8_t> m_period;   // SCRAMBLER_PERIOD bits, 0 / 1 per byte (constant after create)
};

}  // namespace modem

#endif
