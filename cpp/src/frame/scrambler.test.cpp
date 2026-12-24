// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/scrambler.h"

#include "base/buffer.h"
#include "fec/bit_packing.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;

static TestSuite scrambler_suite("Scrambler", [](Tester& it) {
    it("the PRBS-15 has the period and the ones of a maximal-length sequence, wraps negative offsets and starts at the offset of the sequence number", [] {
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        Buffer<uint8_t> bits = assert_ok("Buffer of SCRAMBLER_PERIOD bits", Buffer<uint8_t>::create(SCRAMBLER_PERIOD));
        scrambler.prbs15(0, bits.span());
        int32_t ones = 0;
        for (ptrdiff_t i = 0; i < bits.size(); i++)
            ones += bits[i];
        expect_equals("number of ones in one period", 16384, ones);   // a maximal-length sequence of order 15 has 2^14 ones
        // periodic, and a negative offset wraps like NumPy's modulo
        Buffer<uint8_t> shifted = assert_ok("Buffer of 100 bits", Buffer<uint8_t>::create(100));
        scrambler.prbs15(SCRAMBLER_PERIOD + 5, shifted.span());
        for (int32_t i = 0; i < 100; i++)
            expect_equals("bit i of the sequence shifted by 5 after one period", bits[(5 + i) % SCRAMBLER_PERIOD], shifted[i]);
        scrambler.prbs15(-3, shifted.span());
        for (int32_t i = 0; i < 100; i++)
            expect_equals("bit i of the sequence at offset -3", bits[(SCRAMBLER_PERIOD - 3 + i) % SCRAMBLER_PERIOD], shifted[i]);
        // the scrambler of seq starts at (4099 seq + 1) mod 32767; seq 65535 and 1 start at the same bit (stage vector: offset 4100)
        Buffer<uint8_t> a = assert_ok("Buffer a of 200 bits", Buffer<uint8_t>::create(200));
        Buffer<uint8_t> b = assert_ok("Buffer b of 200 bits", Buffer<uint8_t>::create(200));
        scrambler.scrambler_bits(65535, a.span());
        scrambler.scrambler_bits(1, b.span());
        scrambler.prbs15(4100, shifted.span());
        for (int32_t i = 0; i < 100; i++) {
            expect_equals("sequence numbers 65535 and 1 start at the same bit", b[i], a[i]);
            expect_equals("the scrambler bits of seq 1 equal the sequence at offset 4100", shifted[i], a[i]);
        }
    });
    it("scrambling is its own inverse and the packed form agrees with the bit form", [] {
        modem_test::TestRng rng{72001};
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        Buffer<uint8_t> bytes = assert_ok("Buffer of 8000 bytes", Buffer<uint8_t>::create(8000));
        Buffer<uint8_t> original = assert_ok("Buffer of 8000 original bytes", Buffer<uint8_t>::create(8000));
        Buffer<uint8_t> bits = assert_ok("Buffer of 64000 bits", Buffer<uint8_t>::create(64000));
        Buffer<uint8_t> packed = assert_ok("Buffer of 8000 packed bytes", Buffer<uint8_t>::create(8000));
        for (ptrdiff_t i = 0; i < bytes.size(); i++)
            bytes[i] = original[i] = static_cast<uint8_t>(rng.next());
        const uint16_t seq = 8001;
        // packed form and bit form agree (8000 bytes = 64000 bits run through the period twice)
        unpack_bits(original.const_span(), bits.span());
        expect_true("scrambler.scramble_bits(seq, bits.span()).has_value()", scrambler.scramble_bits(seq, bits.span()).has_value());
        expect_true("pack_bits(bits.const_span(), packed.span()).has_value()", pack_bits(bits.const_span(), packed.span()).has_value());
        scrambler.scramble_bytes(seq, bytes.span());
        for (ptrdiff_t i = 0; i < bytes.size(); i++)
            expect_equals("packed scrambling of byte i equals the bit-form result", packed[i], bytes[i]);
        // scrambler_byte is the same sequence
        for (int64_t i = 0; i < 8000; i += 997)
            expect_equals("scrambler_byte equals the scrambling of the bytes", bytes[i] ^ original[i], scrambler.scrambler_byte(seq, i));
        // twice is the identity (scrambling and descrambling are one function)
        scrambler.scramble_bytes(seq, bytes.span());
        for (ptrdiff_t i = 0; i < bytes.size(); i++)
            expect_equals("scrambling twice gives back byte i", original[i], bytes[i]);
        expect_true("scrambler.scramble_bits(seq, bits.span()).has_value()", scrambler.scramble_bits(seq, bits.span()).has_value());
        expect_true("pack_bits(bits.const_span(), packed.span()).has_value()", pack_bits(bits.const_span(), packed.span()).has_value());
        for (ptrdiff_t i = 0; i < bytes.size(); i++)
            expect_equals("scrambling the bits twice and packing gives back byte i", original[i], packed[i]);
    });
    it("a bit value above 1 is an error and two scrambler instances give the same sequence", [] {
        Scrambler first = assert_ok("Scrambler", Scrambler::create());
        Scrambler second = assert_ok("Scrambler", Scrambler::create());
        uint8_t bad[3] = {0, 2, 1};
        expect_true("first.scramble_bits(0, Span<uint8_t>(bad, 3)).is_error()", first.scramble_bits(0, Span<uint8_t>(bad, 3)).is_error());
        uint8_t x[16] = {};
        uint8_t y[16] = {};
        first.scramble_bytes(3, Span<uint8_t>(x, 16));
        second.scramble_bytes(3, Span<uint8_t>(y, 16));
        for (int32_t i = 0; i < 16; i++)
            expect_equals("both instances scramble byte i the same", y[i], x[i]);
        first.scramble_bytes(0, Span<uint8_t>());   // empty is fine
    });
});
