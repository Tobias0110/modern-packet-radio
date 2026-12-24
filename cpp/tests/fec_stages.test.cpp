// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Stage vectors of the frame / FEC chain (sim/vectors/stages/tx_stages.json, made by tools/gen_stage_vectors.py from the Python
// reference): CRC-16 and CRC-32 cases, conv_encode, puncture at the 4 rates, and the 11 modes' interleaved bits (info -> encode ->
// puncture -> interleave). Run from the repository root.
#include <cstring>

#include "base/buffer.h"
#include "fec/bit_packing.h"
#include "fec/codeword_encoder.h"
#include "fec/conv_encoder.h"
#include "fec/puncture.h"
#include "frame/crc.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "vector_reader.h"

using namespace modem;
using namespace test_framework;
using modem_test::JsonDocument;
using modem_test::JsonValue;

namespace {

Buffer<uint8_t> bytes_of(const JsonValue& hex) {
    auto bytes = modem_test::hex_to_bytes(hex.as_string());
    if (bytes.is_error())
        fatal("test: bad hex in the vector file");
    return bytes.release_value();
}

Buffer<uint8_t> bits_of(const JsonValue& hex, ptrdiff_t n_bits) {
    const Buffer<uint8_t> bytes = bytes_of(hex);
    Buffer<uint8_t> bits = assert_ok("Buffer of the unpacked bits", Buffer<uint8_t>::create(8 * bytes.size()));
    unpack_bits(bytes.const_span(), bits.span());
    expect_true("the vector has at least the requested number of bits", n_bits <= bits.size());
    return bits;
}

bool equal_bits(const Buffer<uint8_t>& packed_source, Span<const uint8_t> bits) {
    for (ptrdiff_t i = 0; i < bits.size(); i++)
        if (packed_source[i] != bits[i])
            return false;
    return true;
}

JsonDocument load(const char* path) {
    auto doc = JsonDocument::parse_file(path);
    if (doc.is_error())
        fatal(doc.error().message().chars());
    return doc.release_value();
}

}  // namespace

static TestSuite fec_stages_suite("FecStages", [](Tester& it) {
    it("the CRC-16 and CRC-32 of the stage vectors and the CRC-32 of the framed payload match the Python reference", [] {
        const JsonDocument doc = load("sim/vectors/stages/tx_stages.json");
        const JsonValue crc16 = doc.root().get("crc16_ccitt_false");
        expect_true("at least 5 CRC-16 cases in the vector file", crc16.count() >= 5);
        for (int32_t i = 0; i < crc16.count(); i++) {
            const Buffer<uint8_t> data = bytes_of(crc16.at(i).get("data_hex"));
            expect_equals("CRC-16 of the case", crc16.at(i).get("crc").as_int(), crc16_ccitt(data.const_span()));
        }
        const JsonValue crc32 = doc.root().get("crc32_zlib");
        expect_true("at least 4 CRC-32 cases in the vector file", crc32.count() >= 4);
        for (int32_t i = 0; i < crc32.count(); i++) {
            const Buffer<uint8_t> data = bytes_of(crc32.at(i).get("data_hex"));
            expect_equals("CRC-32 of the case", crc32.at(i).get("crc").as_int(), crc32_zlib(data.const_span()));
        }
        // frame_payload: the framed codewords of the stage vectors carry their CRC-32 (1 codeword of 24 bytes, 2 of 304)
        const JsonValue framed = doc.root().get("frame_payload_20");
        const Buffer<uint8_t> cw = bytes_of(framed.get("framed_hex"));
        expect_true("the framed codewords of the vector carry a good CRC-32", crc32_check(cw.const_span()));
        const Buffer<uint8_t> user = bytes_of(framed.get("user_hex"));
        Buffer<uint8_t> rebuilt = assert_ok("Buffer of the user bytes and the CRC", Buffer<uint8_t>::create(user.size() + CRC_BYTES));
        memcpy(rebuilt.data(), user.data(), static_cast<size_t>(user.size()));
        crc32_append(rebuilt.span());
        expect_true("user bytes with an appended CRC-32 equal the framed codeword of the vector", rebuilt.size() == cw.size() && memcmp(rebuilt.data(), cw.data(), static_cast<size_t>(cw.size())) == 0);
    });
    it("the convolutional encoder and the puncturing at the four rates give the bits of the stage vectors", [] {
        const JsonDocument doc = load("sim/vectors/stages/tx_stages.json");
        const JsonValue enc = doc.root().get("conv_encode");
        const int32_t k = static_cast<int32_t>(enc.get("n_info").as_int());
        const Buffer<uint8_t> info = bits_of(enc.get("info_hex"), k);
        Buffer<uint8_t> coded = assert_ok("Buffer of the coded bits", Buffer<uint8_t>::create(2 * (k + CONV_TAIL)));
        expect_true("conv_encode of no bits is an error", conv_encode(Span<const uint8_t>(), Span<uint8_t>()).is_error());   // K = 0 is an error
        expect_true("conv_encode(Span<const uint8_t>(info.data(), k), coded.span()).has_value()", conv_encode(Span<const uint8_t>(info.data(), k), coded.span()).has_value());
        expect_equals("number of coded bits", enc.get("n_coded").as_int(), coded.size());
        const Buffer<uint8_t> want = bits_of(enc.get("coded_hex"), coded.size());
        expect_true("coded bits equal the vector", equal_bits(want, coded.const_span()));
        const JsonValue punct = doc.root().get("puncture");
        const char* const rates[4] = {"1/2", "2/3", "3/4", "5/6"};
        const int32_t rate_mode[4] = {0, 1, 2, 3};   // QPSK mode of each rate (puncturing depends on the rate only)
        for (int32_t r = 0; r < 4; r++) {
            const JsonValue entry = punct.get(rates[r]);
            const PuncturePattern pattern = assert_ok("puncture_pattern of the rate", puncture_pattern(rate_mode[r]));
            const int32_t n_kept = coded_bits(k, pattern);
            expect_equals("number of kept bits", entry.get("n_kept").as_int(), n_kept);
            Buffer<uint8_t> kept = assert_ok("Buffer of the kept bits", Buffer<uint8_t>::create(n_kept));
            puncture_bits(coded.const_span(), pattern, kept.span());
            const Buffer<uint8_t> want_kept = bits_of(entry.get("kept_hex"), n_kept);
            expect_true("punctured bits equal the vector", equal_bits(want_kept, kept.const_span()));
        }
    });
    it("the codeword encoder gives the interleaved bits of the stage vectors in every mode", [] {
        const JsonDocument doc = load("sim/vectors/stages/tx_stages.json");
        const JsonValue modes = doc.root().get("modes");
        expect_equals("number of modes in the vector file", modes.count(), N_MODES);
        CodewordEncoder encoder = assert_ok("CodewordEncoder", CodewordEncoder::create(MAX_CW_BYTES * 8));
        for (int32_t i = 0; i < modes.count(); i++) {
            const JsonValue m = modes.at(i);
            const int32_t mode = static_cast<int32_t>(m.get("id").as_int());
            const int32_t n_tx = static_cast<int32_t>(m.get("n_tx_bits").as_int());
            const int32_t k = 40;   // the stage vector encodes the 5 bytes of info_hex
            const Buffer<uint8_t> info = bits_of(m.get("info_hex"), k);
            Buffer<uint8_t> tx = assert_ok("Buffer of the interleaved bits", Buffer<uint8_t>::create(n_tx));
            expect_true("encoder.encode_codeword(Span<const uint8_t>(info.data(), k), mode, tx.span()).has_value()", encoder.encode_codeword(Span<const uint8_t>(info.data(), k), mode, tx.span()).has_value());
            const Buffer<uint8_t> want = bits_of(m.get("interleaved_hex"), n_tx);
            expect_true("interleaved bits equal the vector", equal_bits(want, tx.const_span()));
        }
    });
});
