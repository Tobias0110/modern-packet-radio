// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/bit_packing.h"

#include "base/buffer.h"
#include "test_framework.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;

static TestSuite bit_packing_suite("BitPacking", [](Tester& it) {
    it("bits are packed most significant bit first and unpacking pads with zeros", [] {
        const uint8_t bits[11] = {1, 0, 1, 1, 0, 0, 0, 1, 1, 1, 1};   // np.packbits -> 0xB1, 0xE0
        Buffer<uint8_t> bytes = assert_ok("Buffer<uint8_t> of 2 elements", Buffer<uint8_t>::create(2));
        expect_true("packing 11 bits into 2 bytes succeeds", pack_bits(Span<const uint8_t>(bits, 11), bytes.span()).has_value());
        expect_equals("first packed byte", 0xB1, bytes[0]);
        expect_equals("second packed byte, zero padded", 0xE0, bytes[1]);
        Buffer<uint8_t> out = assert_ok("Buffer<uint8_t> of 16 elements", Buffer<uint8_t>::create(16));
        unpack_bits(bytes.const_span(), out.span());
        for (int32_t i = 0; i < 11; i++)
            expect_equals("unpacked bit i equals the original", bits[i], out[i]);
        for (int32_t i = 11; i < 16; i++)
            expect_equals("padding bit i is zero", 0, out[i]);
    });
    it("packing and unpacking random lengths gives back the bits", [] {
        modem_test::TestRng rng{70002};
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 4006 elements", Buffer<uint8_t>::create(4006));
        Buffer<uint8_t> bytes = assert_ok("Buffer<uint8_t> of 501 elements", Buffer<uint8_t>::create(501));
        Buffer<uint8_t> back = assert_ok("Buffer<uint8_t> of 4008 elements", Buffer<uint8_t>::create(4008));
        for (int32_t trial = 0; trial < 300; trial++) {
            const int32_t n = 1 + rng.below(4006);
            for (int32_t i = 0; i < n; i++)
                bits[i] = static_cast<uint8_t>(rng.next() & 1);
            const ptrdiff_t n_bytes = (n + 7) / 8;
            expect_true("packing n bits succeeds", pack_bits(bits.slice(0, n), bytes.slice(0, n_bytes)).has_value());
            unpack_bits(bytes.slice(0, n_bytes), back.slice(0, 8 * n_bytes));
            bool same = true;
            for (int32_t i = 0; i < n; i++)
                same = same && back[i] == bits[i];
            for (ptrdiff_t i = n; i < 8 * n_bytes; i++)
                same = same && back[i] == 0;
            expect_true("unpacked bits equal the original and the padding is zero", same);
        }
    });
    it("a bit value above 1 is an error", [] {
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 9 elements", Buffer<uint8_t>::create(9));
        Buffer<uint8_t> bytes = assert_ok("Buffer<uint8_t> of 2 elements", Buffer<uint8_t>::create(2));
        bits[3] = 2;
        expect_true("packing a bit value above 1 is an error", pack_bits(bits.const_span(), bytes.span()).is_error());              // a bit value above 1
    });
    it("a wrong output size aborts (a programming error)", [] {
        Buffer<uint8_t> bits = assert_ok("Buffer<uint8_t> of 9 elements", Buffer<uint8_t>::create(9));
        Buffer<uint8_t> bytes = assert_ok("Buffer<uint8_t> of 2 elements", Buffer<uint8_t>::create(2));
        assert_aborts("packing 8 bits into 2 bytes", "pack_bits: output size is not ceil(bits / 8)", [&] { (void)pack_bits(bits.slice(0, 8), bytes.span()).is_error(); });   // 2 bytes for 8 bits
        assert_aborts("unpacking 2 bytes into 9 bits", "unpack_bits: output size is not 8 x the byte count", [&] { unpack_bits(bytes.const_span(), bits.slice(0, 9)); });
    });
});
