// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/sequences.h"

#include <cmath>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
typedef std::complex<float> Cf;

static TestSuite sequences_suite("Sequences", [](Tester& it) {
    it("a Frank code has constant amplitude, starts with ones and has the phase pattern of its order", [] {
        // Frank code: constant amplitude, first m symbols 1, and the (k div m)(k mod m) phase pattern; order 1 is the single symbol 1
        for (int32_t m = 1; m <= 8; m++) {
            Buffer<Cf> s = assert_ok("Buffer of a Frank code", Buffer<Cf>::create(m * m));
            expect_true("frank(m, s.span()).has_value()", frank(m, s.span()).has_value());
            for (int32_t k = 0; k < m * m; k++) {
                expect_near("amplitude of symbol k", 1.0, std::abs(s[k]), 1e-6);
                if (k < m) {
                    expect_near("real part of the first m symbols", 1.0, s[k].real(), 1e-6);
                    expect_near("imaginary part of the first m symbols", 0.0, s[k].imag(), 1e-6);
                }
            }
        }
        Buffer<Cf> s = assert_ok("Buffer of 64 symbols", Buffer<Cf>::create(64));
        expect_true("frank(8, s.span()).has_value()", frank(8, s.span()).has_value());
        // k = 9: (1)(1) / 8 turn = 45 degrees; k = 10: 2/8 turn = 90 degrees; k = 12: 4/8 turn = 180 degrees
        expect_near("real part at 45 degrees", std::sqrt(0.5), s[9].real(), 1e-6);
        expect_near("imaginary part at 45 degrees", std::sqrt(0.5), s[9].imag(), 1e-6);
        expect_near("imaginary part at 90 degrees", 1.0, s[10].imag(), 1e-6);
        expect_near("real part at 180 degrees", -1.0, s[12].real(), 1e-6);
        expect_near("real part of the last symbol", std::cos(2.0 * 3.14159265358979323846 * 49.0 / 8.0), s[63].real(), 1e-6);   // 7 x 7 = 49: 1/8 turn
    });
    it("the segment amplitude follows the samples per symbol and a wrong order is an error and a wrong size aborts", [] {
        expect_near("segment amplitude at 8 samples per symbol", std::sqrt(0.5), segment_amplitude(8), 1e-15);
        expect_near("segment amplitude at 16 samples per symbol", 1.0, segment_amplitude(16), 1e-15);
        expect_near("segment amplitude at 32 samples per symbol", std::sqrt(2.0), segment_amplitude(32), 1e-15);
        Buffer<Cf> s = assert_ok("Buffer of 10 symbols", Buffer<Cf>::create(10));
        expect_true("frank(0, s.span()).is_error()", frank(0, s.span()).is_error());
        assert_aborts("frank(3, s.span()).is_error()", "frank: output size is not m * m", [&] { (void)frank(3, s.span()).is_error(); });   // 9 symbols needed
        expect_true("frank(3, s.slice(0, 9)).has_value()", frank(3, s.slice(0, 9)).has_value());
    });
});
