// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// I2S frame file of the stage-B bench (task 0075 item 4): a 64-byte header followed by raw frames, two slots of 32 bits each (slot 0, slot 1), the
// words little-endian as ALSA S32_LE delivers them. Written by cpp-spike/src/i2s_rec.cpp, read by cpp-spike/src/i2s_play.cpp, cpp/tools/stageb_convert.cpp and
// tools/i2s_file.py (the same layout; tests/test_i2s_file.py checks that they agree). Specification: docs/hardware/i2s-file-format.md.
// Header (all integers little-endian, offsets in bytes):
//    0  u32  magic            "I2SF" (bytes 49 32 53 46)
//    4  u16  version          1
//    6  u16  header_bytes     64 (frames start at this offset; a reader skips what it does not know)
//    8  u32  sample_rate_hz   frames per second = the word-select rate of the stream (150000, 192000, 226400, ...)
//   12  u8   slot_bits        32 (the slot width on the wire; the word in the file is always 32 bits)
//   13  u8   channel_order    0: slot 0 = I, slot 1 = Q (I = left, Q = right, the assumption of sx1255-interface.md); 1: slot 0 = Q, slot 1 = I
//   14  u8   sample_format    0: sample in the top bits of the word (MSB aligned, IISM_truncation = 1: the setting of sxxcvr, 0x13 = 0x2C), signed, full scale 2^31
//                            1: sample in the low 24 bits (S24_LE), sign-extended from bit 23, full scale 2^23
//   15  u8   flags           bit 0: the SoC was the I2S slave (recorded from a chip master); bit 1: the stream has gaps (an overrun was counted and not repaired)
//   16  u64  first_frame     frame counter of the first frame of the file (counted from the start of the stream; 0 for a first file)
//   24  u64  frame_count     frames in the file (0 while writing; set at the end by a seekable writer; readers use the file size when it is 0)
//   32  u64  start_time_ns   CLOCK_REALTIME at the first read of the first period, 0 if unknown
//   40  u32  overruns        number of capture overruns counted by the recorder
//   44  u32  period_frames   period size of the device the file was recorded with (information, 0 if unknown)
//   48  16 bytes zero
#ifndef MODEM_TOOLS_I2S_FILE_H
#define MODEM_TOOLS_I2S_FILE_H

#include <cstddef>
#include <cstdint>

#include "base/check.h"
#include "base/span.h"

// Temporary code (porting guide 9): shared with the spike's I2S tools, which build it against cpp/src (cpp-spike/build.sh compiles base/check.cpp
// into them). The header bytes are a Span (task 0089 A.2, reply-20261208 answer 2).
namespace i2sf {

constexpr uint32_t MAGIC = 0x46533249u;   // "I2SF" little-endian
constexpr uint16_t VERSION = 1;
constexpr uint16_t HEADER_BYTES = 64;
constexpr uint8_t ORDER_IQ = 0;           // slot 0 = I, slot 1 = Q
constexpr uint8_t ORDER_QI = 1;
constexpr uint8_t FORMAT_S32_MSB = 0;
constexpr uint8_t FORMAT_S24_LOW = 1;
constexpr uint8_t FLAG_SLAVE = 1;
constexpr uint8_t FLAG_GAPS = 2;

struct Header {
    uint32_t sample_rate_hz = 0;
    uint8_t slot_bits = 32;
    uint8_t channel_order = ORDER_IQ;
    uint8_t sample_format = FORMAT_S32_MSB;
    uint8_t flags = 0;
    uint64_t first_frame = 0;
    uint64_t frame_count = 0;
    uint64_t start_time_ns = 0;
    uint32_t overruns = 0;
    uint32_t period_frames = 0;
};

// The field of `bytes` bytes at `offset`, little-endian. slice() checks the range in debug builds; the header functions check the span length first.
inline void put_le(modem::Span<uint8_t> out, ptrdiff_t offset, uint64_t v, ptrdiff_t bytes) {
    const modem::Span<uint8_t> field = out.slice(offset, bytes);
    for (ptrdiff_t i = 0; i < bytes; i++)
        field[i] = static_cast<uint8_t>(v >> (8 * i));
}
inline uint64_t get_le(modem::Span<const uint8_t> in, ptrdiff_t offset, ptrdiff_t bytes) {
    const modem::Span<const uint8_t> field = in.slice(offset, bytes);
    uint64_t v = 0;
    for (ptrdiff_t i = 0; i < bytes; i++)
        v |= static_cast<uint64_t>(field[i]) << (8 * i);
    return v;
}

// out: exactly HEADER_BYTES bytes (a programming error otherwise: fatal).
inline void encode_header(const Header& h, modem::Span<uint8_t> out) {
    if (out.size() != HEADER_BYTES)
        modem::fatal("i2sf::encode_header: the header span is not 64 bytes");
    for (ptrdiff_t i = 0; i < out.size(); i++)
        out[i] = 0;
    put_le(out, 0, MAGIC, 4);
    put_le(out, 4, VERSION, 2);
    put_le(out, 6, HEADER_BYTES, 2);
    put_le(out, 8, h.sample_rate_hz, 4);
    out[12] = h.slot_bits;
    out[13] = h.channel_order;
    out[14] = h.sample_format;
    out[15] = h.flags;
    put_le(out, 16, h.first_frame, 8);
    put_le(out, 24, h.frame_count, 8);
    put_le(out, 32, h.start_time_ns, 8);
    put_le(out, 40, h.overruns, 4);
    put_le(out, 44, h.period_frames, 4);
}

// Returns nullptr when the header is valid, else a message (static text). in: exactly HEADER_BYTES bytes (fatal otherwise).
// data_offset: where the frames start.
inline const char* decode_header(modem::Span<const uint8_t> in, Header& h, uint16_t& data_offset) {
    if (in.size() != HEADER_BYTES)
        modem::fatal("i2sf::decode_header: the header span is not 64 bytes");
    if (get_le(in, 0, 4) != MAGIC)
        return "not an I2S frame file (magic)";
    if (get_le(in, 4, 2) != VERSION)
        return "unsupported version";
    data_offset = static_cast<uint16_t>(get_le(in, 6, 2));
    if (data_offset < HEADER_BYTES)
        return "header_bytes below 64";
    h.sample_rate_hz = static_cast<uint32_t>(get_le(in, 8, 4));
    h.slot_bits = in[12];
    h.channel_order = in[13];
    h.sample_format = in[14];
    h.flags = in[15];
    h.first_frame = get_le(in, 16, 8);
    h.frame_count = get_le(in, 24, 8);
    h.start_time_ns = get_le(in, 32, 8);
    h.overruns = static_cast<uint32_t>(get_le(in, 40, 4));
    h.period_frames = static_cast<uint32_t>(get_le(in, 44, 4));
    if (h.slot_bits != 32)
        return "slot_bits other than 32 is not supported";
    if (h.channel_order > ORDER_QI)
        return "unknown channel_order";
    if (h.sample_format > FORMAT_S24_LOW)
        return "unknown sample_format";
    if (h.sample_rate_hz == 0)
        return "sample_rate_hz is 0";
    return nullptr;
}

// One slot word to a float in [-1, 1).
inline float word_to_float(int32_t w, uint8_t sample_format) {
    if (sample_format == FORMAT_S32_MSB)
        return static_cast<float>(static_cast<double>(w) / 2147483648.0);
    const int32_t s = static_cast<int32_t>(static_cast<uint32_t>(w) << 8) >> 8;   // sign extension from bit 23
    return static_cast<float>(static_cast<double>(s) / 8388608.0);
}

}  // namespace i2sf

#endif
