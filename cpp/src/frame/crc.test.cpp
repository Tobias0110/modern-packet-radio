// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/crc.h"

#include <cstring>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;

static Span<const uint8_t> text_span(const char* text) { return Span<const uint8_t>(reinterpret_cast<const uint8_t*>(text), static_cast<ptrdiff_t>(strlen(text))); }

static TestSuite crc_suite("Crc", [](Tester& it) {
    it("the CRC-16 and CRC-32 give the check values of the frame definition", [] {
        // "123456789": CRC16_CHECK and CRC32_CHECK of the generated constants (sounder/coding.py, zlib), empty input
        expect_equals("CRC-16 of 123456789", CRC16_CHECK, crc16_ccitt(text_span("123456789")));
        expect_equals("CRC-32 of 123456789", CRC32_CHECK, crc32_zlib(text_span("123456789")));
        expect_equals("CRC-16 of empty input is the start value", 0xFFFF, crc16_ccitt(Span<const uint8_t>()));
        expect_equals("CRC-32 of empty input", 0, crc32_zlib(Span<const uint8_t>()));
        expect_equals("CRC-16 of the callsign OE3TEC", 11417, crc16_ccitt(text_span("OE3TEC")));   // callsign_hash of OE3TEC (tx_stages.json)
    });
    it("an appended CRC-32 checks as good and every single bit flip is detected", [] {
        modem_test::TestRng rng{70002};
        Buffer<uint8_t> cw = assert_ok("Buffer of 24 bytes", Buffer<uint8_t>::create(24));
        for (int32_t i = 0; i < 20; i++)
            cw[i] = static_cast<uint8_t>(rng.next());
        crc32_append(cw.span());
        // big endian CRC-32 of the first 20 bytes in the last four
        const uint32_t crc = crc32_zlib(cw.slice(0, 20));
        expect_equals("first CRC byte (big endian) of the appended CRC-32", crc >> 24, cw[20]);
        expect_equals("last CRC byte of the appended CRC-32", crc & 0xFF, cw[23]);
        expect_true("an appended CRC-32 checks as good", crc32_check(cw.const_span()));
        // every single bit flip of the codeword is detected (CRC-32 detects all single-bit errors)
        for (ptrdiff_t bit = 0; bit < 8 * cw.size(); bit++) {
            cw[bit / 8] ^= static_cast<uint8_t>(1u << (bit % 8));
            expect_true("a flipped bit fails the check", !crc32_check(cw.const_span()));
            cw[bit / 8] ^= static_cast<uint8_t>(1u << (bit % 8));
        }
    });
    it("a codeword shorter than the CRC aborts (a programming error)", [] {
        Buffer<uint8_t> cw = assert_ok("Buffer of 3 bytes", Buffer<uint8_t>::create(3));
        assert_aborts("crc32_append of 3 bytes", "crc32_append: codeword shorter than its CRC-32", [&] { crc32_append(cw.span()); });
        assert_aborts("crc32_check of 3 bytes", "crc32_check: codeword shorter than its CRC-32", [&] { (void)crc32_check(cw.const_span()); });
    });
    it("an empty body has CRC zero", [] {
        Buffer<uint8_t> four = assert_ok("Buffer of CRC_BYTES bytes", Buffer<uint8_t>::create(CRC_BYTES));   // empty body: the CRC-32 of nothing is 0
        crc32_append(four.span());
        expect_true("the CRC-32 of nothing checks as good", crc32_check(four.const_span()));
        four[3] = 1;
        expect_true("a changed CRC fails the check", !crc32_check(four.const_span()));
    });
});
