// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/mapper.h"

#include <cmath>

#include "base/buffer.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
typedef std::complex<float> Cf;

static TestSuite mapper_suite("Mapper", [](Tester& it) {
    it("4-QAM maps the bit pairs to the four diagonal points", [] {
        // 4-QAM: bits (b0 b1) -> I = b0 ? +1 : -1 (levels -1, +1), Q the same; the reference table is the stage vector, here the hand-derived values
        const float a = static_cast<float>(1.0 / std::sqrt(2.0));
        const uint8_t bits[8] = {0, 0, 0, 1, 1, 0, 1, 1};
        Cf out[4];
        expect_true("qam_map(Span<const uint8_t>(bits, 8), 2, Span<Cf>(out, 4)).has_value()", qam_map(Span<const uint8_t>(bits, 8), 2, Span<Cf>(out, 4)).has_value());
        expect_near("out[0].real()", -a, out[0].real(), 1e-7);
        expect_near("out[0].imag()", -a, out[0].imag(), 1e-7);
        expect_near("out[1].real()", -a, out[1].real(), 1e-7);
        expect_near("out[1].imag()", a, out[1].imag(), 1e-7);
        expect_near("out[2].real()", a, out[2].real(), 1e-7);
        expect_near("out[2].imag()", -a, out[2].imag(), 1e-7);
        expect_near("out[3].real()", a, out[3].real(), 1e-7);
        expect_near("out[3].imag()", a, out[3].imag(), 1e-7);
    });
    it("every constellation has unit mean energy, distinct points, the corner amplitude and the Gray property", [] {
        // All constellation points: unit average energy, distinct points, Gray property (nearest neighbours differ in one bit), corner amplitude
        for (int32_t bps = 2; bps <= 6; bps += 2) {
            const int32_t n = 1 << bps;
            Buffer<Cf> points = assert_ok("Buffer of the constellation points", Buffer<Cf>::create(n));
            double energy = 0.0;
            double largest = 0.0;
            for (int32_t v = 0; v < n; v++) {
                uint8_t bits[6];
                for (int32_t j = 0; j < bps; j++)
                    bits[j] = static_cast<uint8_t>((v >> (bps - 1 - j)) & 1);
                expect_true("qam_map(Span<const uint8_t>(bits, bps), bps, points.slice(v, 1)).has_value()", qam_map(Span<const uint8_t>(bits, bps), bps, points.slice(v, 1)).has_value());
                energy += std::norm(points[v]);
                largest = std::fmax(largest, std::abs(points[v]));
            }
            expect_near("mean energy of the constellation", 1.0, energy / n, 1e-6);
            expect_near("largest point amplitude equals the corner amplitude", corner_amplitude(bps), largest, 1e-6);
            const double spacing = 2.0 / std::sqrt(2.0 * (n - 1) / 3.0);   // 2 / norm for the L x L grid: 2 / sqrt(2 (L^2 - 1) / 3), L^2 = n
            for (int32_t a = 0; a < n; a++) {
                for (int32_t b = a + 1; b < n; b++) {
                    expect_true("two points are at least half a grid spacing apart", std::abs(points[a] - points[b]) > 0.5 * spacing);   // distinct
                    if (std::abs(points[a] - points[b]) < 1.01 * spacing)
                        expect_equals("nearest neighbours differ in one bit", 1, __builtin_popcount(static_cast<unsigned>(a ^ b)));   // Gray: nearest neighbours differ in one bit
                }
            }
        }
        expect_near("corner amplitude of 4-QAM", 1.0, corner_amplitude(2), 1e-15);
        expect_near("corner amplitude of 16-QAM", std::sqrt(2.0) * 3.0 / std::sqrt(10.0), corner_amplitude(4), 1e-15);
    });
    it("a bit count that is not a multiple of the bits per symbol is completed with zero bits", [] {
        // A length that is not a multiple of the bits per symbol is completed with zero bits, like modem/fec.py qam_map
        const uint8_t bits5[5] = {1, 0, 1, 1, 1};
        const uint8_t bits6[6] = {1, 0, 1, 1, 1, 0};
        Cf padded[1];
        Cf full[1];
        expect_equals("symbols of 5 bits at 6 bits per symbol", 1, qam_symbol_count(5, 6));
        expect_equals("symbols of 12 bits at 6 bits per symbol", 2, qam_symbol_count(12, 6));
        expect_equals("symbols of 13 bits at 6 bits per symbol", 3, qam_symbol_count(13, 6));
        expect_true("qam_map(Span<const uint8_t>(bits5, 5), 6, Span<Cf>(padded, 1)).has_value()", qam_map(Span<const uint8_t>(bits5, 5), 6, Span<Cf>(padded, 1)).has_value());
        expect_true("qam_map(Span<const uint8_t>(bits6, 6), 6, Span<Cf>(full, 1)).has_value()", qam_map(Span<const uint8_t>(bits6, 6), 6, Span<Cf>(full, 1)).has_value());
        expect_true("5 bits padded with a zero give the symbol of the 6 bits", padded[0] == full[0]);
        expect_true("qam_map(Span<const uint8_t>(), 6, Span<Cf>()).has_value()", qam_map(Span<const uint8_t>(), 6, Span<Cf>()).has_value());   // no bits, no symbols
    });
    it("a bad bits-per-symbol and a bit above 1 are errors and a wrong output size aborts", [] {
        const uint8_t bits[6] = {0, 0, 0, 0, 0, 0};
        const uint8_t bad[2] = {0, 2};
        Cf out[4];
        expect_true("qam_map(Span<const uint8_t>(bits, 6), 3, Span<Cf>(out, 2)).is_error()", qam_map(Span<const uint8_t>(bits, 6), 3, Span<Cf>(out, 2)).is_error());    // bits per symbol
        assert_aborts("qam_map(Span<const uint8_t>(bits, 6), 6, Span<Cf>(out, 2)).is_error()", "qam_map: output size is not qam_symbol_count(n_bits, bits per symbol)", [&] { (void)qam_map(Span<const uint8_t>(bits, 6), 6, Span<Cf>(out, 2)).is_error(); });    // output size
        expect_true("qam_map(Span<const uint8_t>(bad, 2), 2, Span<Cf>(out, 1)).is_error()", qam_map(Span<const uint8_t>(bad, 2), 2, Span<Cf>(out, 1)).is_error());     // bit above 1
    });
});
