// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/scrambler.h"

#include <utility>

#include "modem_constants.h"

namespace modem {

ErrorOr<Scrambler> Scrambler::create() {
    Buffer<uint8_t> bits = TRY(Buffer<uint8_t>::create(SCRAMBLER_PERIOD));
    // sounder/coding.py _lfsr(order, tap, n): b = (state[order - 1] ^ state[tap - 1]); state = (state << 1 | b) mod 2^order
    const int32_t order = PRBS15_TAPS[0];
    const int32_t tap = PRBS15_TAPS[1];
    const uint32_t mask = (1u << order) - 1u;
    uint32_t state = mask;
    for (ptrdiff_t i = 0; i < bits.size(); i++) {
        const uint32_t b = ((state >> (order - 1)) ^ (state >> (tap - 1))) & 1u;
        bits[i] = static_cast<uint8_t>(b);
        state = ((state << 1) | b) & mask;
    }
    return Scrambler(std::move(bits));
}

Scrambler::Scrambler(Buffer<uint8_t>&& period) : m_period(std::move(period)) {}

Scrambler::Scrambler(Scrambler&& other) : m_period(std::move(other.m_period)) {}

// (4099 x seq + 1) mod 32767; seq below 2^16, so the product fits in 32 bits
int64_t Scrambler::start_index(uint16_t seq) {
    return (static_cast<int64_t>(SCRAMBLER_MUL) * seq + 1) % SCRAMBLER_PERIOD;
}

// sounder/coding.py prbs15
void Scrambler::prbs15(int64_t offset, Span<uint8_t> out) const {
    int64_t index = offset % SCRAMBLER_PERIOD;
    if (index < 0)
        index += SCRAMBLER_PERIOD;
    for (ptrdiff_t i = 0; i < out.size(); i++) {
        out[i] = m_period[index];
        index++;
        if (index == SCRAMBLER_PERIOD)
            index = 0;
    }
}

// sounder/frame_v1.py scrambler_bits
void Scrambler::scrambler_bits(uint16_t seq, Span<uint8_t> out) const { prbs15(start_index(seq), out); }

uint8_t Scrambler::scrambler_byte(uint16_t seq, int64_t byte_index) const {
    MODULE_ASSERT(byte_index >= 0, "scrambler_byte: negative index");
    int64_t index = (start_index(seq) + 8 * byte_index) % SCRAMBLER_PERIOD;
    uint32_t value = 0;
    for (int32_t j = 0; j < 8; j++) {
        value = (value << 1) | m_period[index];
        index++;
        if (index == SCRAMBLER_PERIOD)
            index = 0;
    }
    return static_cast<uint8_t>(value);
}

// frame_v1.py encode_payload / descramble: bits ^ scrambler_bits(seq, len(bits))
ErrorOr<void> Scrambler::scramble_bits(uint16_t seq, Span<uint8_t> bytes_of_bits) const {
    for (ptrdiff_t i = 0; i < bytes_of_bits.size(); i++)
        if (bytes_of_bits[i] > 1)
            return Error{ErrorCode::INVALID_BIT, String::format("scramble_bits: bit %td has the value %u", i, static_cast<unsigned>(bytes_of_bits[i]))};
    int64_t index = start_index(seq);
    for (ptrdiff_t i = 0; i < bytes_of_bits.size(); i++) {
        bytes_of_bits[i] = static_cast<uint8_t>(bytes_of_bits[i] ^ m_period[index]);
        index++;
        if (index == SCRAMBLER_PERIOD)
            index = 0;
    }
    return {};
}

// the same XOR in the packed domain (np.packbits of bits ^ scrambler_bits)
void Scrambler::scramble_bytes(uint16_t seq, Span<uint8_t> bytes) const {
    int64_t index = start_index(seq);
    for (ptrdiff_t i = 0; i < bytes.size(); i++) {
        uint32_t value = 0;
        for (int32_t j = 0; j < 8; j++) {
            value = (value << 1) | m_period[index];
            index++;
            if (index == SCRAMBLER_PERIOD)
                index = 0;
        }
        bytes[i] = static_cast<uint8_t>(bytes[i] ^ value);
    }
}

}  // namespace modem
