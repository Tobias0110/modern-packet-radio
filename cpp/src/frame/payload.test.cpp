// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/payload.h"

#include "base/buffer.h"
#include "fec/bit_packing.h"
#include "frame/crc.h"
#include "frame/scrambler.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx_inputs.h"

using namespace modem;
using namespace test_framework;

static TestSuite payload_suite("Payload", [](Tester& it) {
    it("the payload length, the codeword count and the codeword sizes follow the frame definition", [] {
        // tx_stages.json codeword_split: user -> length, sizes
        expect_equals("payload length of 1 user bytes", 5, assert_ok("payload_length(1)", payload_length(1)));
        expect_equals("payload length of 496 user bytes", 500, assert_ok("payload_length(496)", payload_length(496)));
        expect_equals("payload length of 497 user bytes", 505, assert_ok("payload_length(497)", payload_length(497)));
        expect_equals("payload length of 7936 user bytes", 8000, assert_ok("payload_length(7936)", payload_length(7936)));
        expect_equals("payload length of 0 user bytes", 4, assert_ok("payload_length(0)", payload_length(0)));
        expect_true("payload_length(7937).is_error()", payload_length(7937).is_error());   // the payload_too_long vector
        expect_true("payload_length(-1).is_error()", payload_length(-1).is_error());
        expect_equals("codeword count of a payload of 505 bytes", 2, codeword_count(505));
        expect_equals("size of codeword 0 of a payload of 505 bytes", 253, codeword_size(505, 0));
        expect_equals("size of codeword 1 of a payload of 505 bytes", 252, codeword_size(505, 1));
        expect_equals("codeword count of a payload of 1005 bytes", 3, codeword_count(1005));
        expect_equals("size of codeword 2 of a payload of 1005 bytes", 335, codeword_size(1005, 2));
        expect_equals("codeword count of a payload of 0 bytes", 1, codeword_count(0));   // codeword_sizes(0) = [0]
        expect_equals("size of codeword 0 of a payload of 0 bytes", 0, codeword_size(0, 0));
        expect_equals("codeword count of a payload of 65535 bytes", 132, codeword_count(65535));
        for (int32_t n_user = 0; n_user <= MAX_USER_BYTES; n_user += 13) {   // user_length inverts payload_length; sizes add up
            const int32_t length = assert_ok("payload_length(n_user)", payload_length(n_user));
            if (length >= CRC_BYTES)
                expect_equals("user length recovered from the payload length", n_user, assert_ok("user_length(length)", user_length(length)));
            int32_t sum = 0;
            for (int32_t i = 0; i < codeword_count(length); i++) {
                expect_true("codeword_size(length, i) <= MAX_CW_BYTES", codeword_size(length, i) <= MAX_CW_BYTES);
                sum += codeword_size(length, i);
            }
            expect_equals("codeword sizes add up to the payload length", length, sum);
        }
        expect_true("user_length(3).is_error()", user_length(3).is_error());
    });
    it("the payload layout of a full 64-QAM 5/6 frame has 16 codewords whose symbols cover their coded bits", [] {
        // 64-QAM 5/6 (mode 10): 500 byte codewords: coded_bits(4000) = 4012 x 6/5 rounded ...; checked against the stage vectors in the
        // vector test; here the structural properties
        auto layout = payload_layout(8000, 10);
        assert_true("payload_layout(8000, 10) has a value", layout.has_value());
        expect_equals("number of codewords of 8000 bytes", 16, layout.value().n_codewords);
        int32_t symbols = 0;
        for (int32_t i = 0; i < 16; i++) {
            expect_equals("bytes of codeword i", 500, layout.value().bytes[i]);
            expect_equals("symbols of codeword i equal the symbols of 4000 bytes", assert_ok("n_symbols(4000, 10)", n_symbols(4000, 10)), layout.value().symbols[i]);
            expect_true("the symbols of codeword i hold all its coded bits", layout.value().symbols[i] * MODE_BITS_PER_SYMBOL[10] >= layout.value().coded[i]);
            expect_true("the symbols of codeword i have less than one symbol of padding", layout.value().symbols[i] * MODE_BITS_PER_SYMBOL[10] - layout.value().coded[i] < MODE_BITS_PER_SYMBOL[10]);
            symbols += layout.value().symbols[i];
        }
        expect_equals("n_data is the sum of the codeword symbols", symbols, layout.value().n_data);
        expect_equals("symbols of an empty payload in mode 0", 6, assert_ok("n_symbols(0, 0)", n_symbols(0, 0)));                  // QPSK 1/2: 12 coded bits
        expect_equals("symbols of the header bytes in mode 0 equal HEADER_SYMBOLS", HEADER_SYMBOLS, assert_ok("n_symbols(8 * HEADER_BYTES, 0)", n_symbols(8 * HEADER_BYTES, 0)));
        expect_true("payload_layout(8001, 0).is_error()", payload_layout(8001, 0).is_error());            // 17 codewords
        expect_true("payload_layout(100, N_MODES).is_error()", payload_layout(100, N_MODES).is_error());
        expect_true("n_symbols(10, -1).is_error()", n_symbols(10, -1).is_error());
    });
    it("a framed and scrambled payload descrambles to the user bytes and one flipped bit spoils exactly one codeword", [] {
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        Buffer<uint8_t> user = assert_ok("Buffer of MAX_USER_BYTES bytes", Buffer<uint8_t>::create(MAX_USER_BYTES));
        Buffer<uint8_t> framed = assert_ok("Buffer of 8000 bytes", Buffer<uint8_t>::create(8000));
        Buffer<uint8_t> bits = assert_ok("Buffer of 64000 bits", Buffer<uint8_t>::create(64000));
        Buffer<uint8_t> back = assert_ok("Buffer of MAX_USER_BYTES bytes", Buffer<uint8_t>::create(MAX_USER_BYTES));
        uint8_t ok[MAX_CODEWORDS];
        const int32_t sizes[] = {1, 20, 496, 497, 993, 2000, 7936};
        for (int32_t trial = 0; trial < 7; trial++) {
            const int32_t n_user = sizes[trial];
            modem_test::fill_user_gen(static_cast<uint32_t>(1000 + trial), user.slice(0, n_user));
            const int32_t length = assert_ok("payload_length(n_user)", payload_length(n_user));
            const Span<uint8_t> f = framed.slice(0, length);
            expect_true("frame_payload(user.slice(0, n_user), f).has_value()", frame_payload(user.slice(0, n_user), f).has_value());
            // every codeword carries its CRC-32
            ptrdiff_t at = 0;
            for (int32_t i = 0; i < codeword_count(length); i++) {
                const int32_t size = codeword_size(length, i);
                expect_true("every codeword carries a good CRC-32", crc32_check(f.slice(at, size)));
                at += size;
            }
            const uint16_t seq = static_cast<uint16_t>(trial * 9000 + 7);
            scrambler.scramble_bytes(seq, f);
            const Span<uint8_t> b = bits.slice(0, 8 * length);
            unpack_bits(f, b);
            const int32_t n = codeword_count(length);
            expect_true("descramble(scrambler, b, seq, back.slice(0, n_user), Span<uint8_t>(ok, n)).has_value()", descramble(scrambler, b, seq, back.slice(0, n_user), Span<uint8_t>(ok, n)).has_value());
            for (int32_t i = 0; i < n; i++)
                expect_equals("codeword i checks as good", 1, ok[i]);
            for (int32_t i = 0; i < n_user; i++)
                expect_equals("descrambled user byte i", user[i], back[i]);
            // one flipped bit spoils exactly the codeword it is in
            const ptrdiff_t flip = 8 * (length / 2) + 3;
            b[flip] ^= 1;
            expect_true("descramble(scrambler, b, seq, back.slice(0, n_user), Span<uint8_t>(ok, n)).has_value()", descramble(scrambler, b, seq, back.slice(0, n_user), Span<uint8_t>(ok, n)).has_value());
            int32_t bad = 0;
            for (int32_t i = 0; i < n; i++)
                bad += ok[i] == 0 ? 1 : 0;
            expect_equals("number of codewords spoiled by one flipped bit", 1, bad);
            // wrong descrambler sequence number: everything fails
            b[flip] ^= 1;
            expect_true("descramble(scrambler, b, static_cast<uint16_t>(seq + 1), back.slice(0, n_user), Span<uint8_t>(ok, n)).has_value()", descramble(scrambler, b, static_cast<uint16_t>(seq + 1), back.slice(0, n_user), Span<uint8_t>(ok, n)).has_value());
            for (int32_t i = 0; i < n; i++)
                expect_equals("codeword i fails with the wrong sequence number", 0, ok[i]);
        }
    });
    it("a wrong output size aborts (a programming error)", [] {
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        uint8_t user[8] = {};
        uint8_t framed[12] = {};
        uint8_t ok[1] = {};
        uint8_t bits[96] = {};
        assert_aborts("frame_payload of 8 user bytes into 11 bytes", "frame_payload: output size is not payload_length(user.size())", [&] { (void)frame_payload(Span<const uint8_t>(user, 8), Span<uint8_t>(framed, 11)).is_error(); });
        assert_aborts("descramble of 12 bytes into 7 user bytes", "descramble: user size is not raw_length - 4 * codeword_count", [&] { (void)descramble(scrambler, Span<const uint8_t>(bits, 96), 0, Span<uint8_t>(user, 7), Span<uint8_t>(ok, 1)).is_error(); });
        assert_aborts("descramble of 12 bytes with no codeword flags", "descramble: cw_ok size is not codeword_count(raw_length)", [&] { (void)descramble(scrambler, Span<const uint8_t>(bits, 96), 0, Span<uint8_t>(user, 8), Span<uint8_t>(ok, 0)).is_error(); });
    });
    it("wrong sizes of the bit count and non-bit values are errors", [] {
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        uint8_t user[8] = {};
        uint8_t framed[12] = {};
        uint8_t ok[1] = {};
        uint8_t bits[96] = {};
        expect_true("frame_payload(Span<const uint8_t>(user, 8), Span<uint8_t>(framed, 12)).has_value()", frame_payload(Span<const uint8_t>(user, 8), Span<uint8_t>(framed, 12)).has_value());
        expect_true("descramble(scrambler, Span<const uint8_t>(bits, 95), 0, Span<uint8_t>(user, 8), Span<uint8_t>(ok, 1)).is_error()", descramble(scrambler, Span<const uint8_t>(bits, 95), 0, Span<uint8_t>(user, 8), Span<uint8_t>(ok, 1)).is_error());   // not a multiple of 8
        expect_true("descramble(scrambler, Span<const uint8_t>(bits, 24), 0, Span<uint8_t>(user, 0), Span<uint8_t>(ok, 1)).is_error()", descramble(scrambler, Span<const uint8_t>(bits, 24), 0, Span<uint8_t>(user, 0), Span<uint8_t>(ok, 1)).is_error());    // 3 bytes
        bits[5] = 2;
        expect_true("descramble(scrambler, Span<const uint8_t>(bits, 96), 0, Span<uint8_t>(user, 8), Span<uint8_t>(ok, 1)).is_error()", descramble(scrambler, Span<const uint8_t>(bits, 96), 0, Span<uint8_t>(user, 8), Span<uint8_t>(ok, 1)).is_error());
    });
});
