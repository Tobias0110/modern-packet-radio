// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/header_block.h"

#include <cstring>

#include "base/buffer.h"
#include "fec/codeword_encoder.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;

static Header make_header(modem_test::TestRng& rng) {
    Header h = header_defaults();
    const uint8_t call[6] = {'O', 'E', '3', 'T', 'E', 'C'};
    expect_true("header_set_source(h, Span<const uint8_t>(call, 6)).has_value()", header_set_source(h, Span<const uint8_t>(call, 6)).has_value());
    h.type = static_cast<uint8_t>(rng.below(2));
    h.dest = AddressHash(static_cast<uint16_t>(rng.next()));
    h.seq = static_cast<uint16_t>(rng.next());
    h.mode = static_cast<uint8_t>(rng.below(N_MODES));
    h.rate = static_cast<uint8_t>(rng.below(3));
    h.length = static_cast<uint16_t>(5 + rng.below(7996));
    h.sinr = static_cast<uint8_t>(rng.next());
    h.src_ssid = SsidCode(static_cast<uint8_t>(rng.below(MAX_SSID_CODE + 1)));   // a sender packs codes 0..41 only (task 0093)
    return h;
}

static bool same_fields(const Header& a, const Header& b) {
    return a.type == b.type && a.version == b.version && memcmp(a.source.bytes, b.source.bytes, CALLSIGN_FIELD_LEN) == 0 && a.dest == b.dest &&
           a.seq == b.seq && a.mode == b.mode && a.rate == b.rate && a.length == b.length && a.ack == b.ack && a.sinr == b.sinr &&
           a.src_ssid == b.src_ssid;
}

static TestSuite header_block_suite("HeaderBlock", [](Tester& it) {
    it("an encoded header block decodes to the sent header, also with flipped soft values", [] {
        // encode -> soft values -> decode gives the header back, also with sign flips (bit 0 = +, QPSK 1/2 corrects well below its free distance)
        modem_test::TestRng rng{72002};
        CodewordEncoder encoder = assert_ok("CodewordEncoder for MAX_CW_BYTES", CodewordEncoder::create(8 * MAX_CW_BYTES));
        HeaderBlockDecoder decoder = assert_ok("HeaderBlockDecoder", HeaderBlockDecoder::create());
        Buffer<uint8_t> bits = assert_ok("Buffer of HEADER_CODED_BITS bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        Buffer<int8_t> soft = assert_ok("Buffer of HEADER_CODED_BITS soft values", Buffer<int8_t>::create(HEADER_CODED_BITS));
        for (int32_t trial = 0; trial < 60; trial++) {
            const Header sent = make_header(rng);
            expect_true("encode_header_block(encoder, sent, bits.span()).has_value()", encode_header_block(encoder, sent, bits.span()).has_value());
            for (int32_t i = 0; i < HEADER_CODED_BITS; i++) {
                const int32_t magnitude = 30 + rng.below(98);
                soft[i] = static_cast<int8_t>(bits[i] != 0 ? -magnitude : magnitude);
            }
            const int32_t flips = trial % 4 == 0 ? 0 : trial % 4 * 2;   // 0, 2, 4, 6
            for (int32_t f = 0; f < flips; f++) {
                const int32_t at = rng.below(HEADER_CODED_BITS);
                soft[at] = static_cast<int8_t>(-soft[at]);
            }
            Header got = header_defaults();
            auto decoded = decoder.decode(soft.const_span(), got);
            expect_true("decoded.has_value()", decoded.has_value());
            expect_true("decoded header has the fields of the sent header", same_fields(sent, got));
            expect_true("decoded header has crc_ok", got.crc_ok);
        }
    });
    it("random soft values still decode without a crash and an unpackable header is an error", [] {
        modem_test::TestRng rng{72003};
        CodewordEncoder encoder = assert_ok("CodewordEncoder for MAX_CW_BYTES", CodewordEncoder::create(8 * MAX_CW_BYTES));
        HeaderBlockDecoder decoder = assert_ok("HeaderBlockDecoder", HeaderBlockDecoder::create());
        Buffer<uint8_t> bits = assert_ok("Buffer of HEADER_CODED_BITS bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        Buffer<int8_t> soft = assert_ok("Buffer of HEADER_CODED_BITS soft values", Buffer<int8_t>::create(HEADER_CODED_BITS));
        Header h = header_defaults();
        // random soft values: always a header (crc_ok almost always false), never a crash or an error; all-zero soft values too
        int32_t crc_good = 0;
        for (int32_t trial = 0; trial < 200; trial++) {
            for (int32_t i = 0; i < HEADER_CODED_BITS; i++)
                soft[i] = trial == 0 ? static_cast<int8_t>(0) : static_cast<int8_t>(rng.next());
            auto decoded = decoder.decode(soft.const_span(), h);
            expect_true("decoded.has_value()", decoded.has_value());
            crc_good += h.crc_ok ? 1 : 0;
        }
        expect_true("fewer than 10 of 200 random soft-value headers pass the CRC", crc_good < 10);   // the CRC-16 passes about 1 in 65536 random headers; all-zero soft values decode to a valid-CRC header at most once
        h.type = 16;
        expect_true("encode_header_block(encoder, h, bits.span()).is_error()", encode_header_block(encoder, h, bits.span()).is_error());
    });
    it("wrong sizes abort (programming errors)", [] {
        CodewordEncoder encoder = assert_ok("CodewordEncoder for MAX_CW_BYTES", CodewordEncoder::create(8 * MAX_CW_BYTES));
        HeaderBlockDecoder decoder = assert_ok("HeaderBlockDecoder", HeaderBlockDecoder::create());
        Buffer<uint8_t> bits = assert_ok("Buffer of HEADER_CODED_BITS bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        Buffer<int8_t> soft = assert_ok("Buffer of HEADER_CODED_BITS soft values", Buffer<int8_t>::create(HEADER_CODED_BITS));
        Header h = header_defaults();
        assert_aborts("encode_header_block into HEADER_CODED_BITS - 1 bits", "CodewordEncoder: output size differs from coded_bits(k, mode)", [&] { (void)encode_header_block(encoder, h, bits.slice(0, HEADER_CODED_BITS - 1)).is_error(); });
        assert_aborts("decode of HEADER_CODED_BITS - 1 soft values", "HeaderBlockDecoder::decode_bytes: soft size is not HEADER_CODED_BITS", [&] { (void)decoder.decode(soft.slice(0, HEADER_CODED_BITS - 1), h).is_error(); });
        uint8_t bytes[21];
        assert_aborts("decode_bytes into 21 bytes", "HeaderBlockDecoder::decode_bytes: output size is not HEADER_BYTES", [&] { (void)decoder.decode_bytes(soft.const_span(), Span<uint8_t>(bytes, 21)).is_error(); });
    });
});
