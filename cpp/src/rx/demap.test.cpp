// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/demap.h"

#include <cmath>
#include <complex>

#include "base/buffer.h"
#include "fec/soft_status.h"
#include "test_framework.h"
#include "tx/mapper.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;
typedef std::complex<float> Cf;

// Independent reference: brute force over all 2^bps constellation points (bit patterns mapped by qam_map), max-log in double:
// LLR_j = (min over points with bit j = 1 of |y - p|^2 - min over points with bit j = 0) / nv.
static double reference_llr(Cf y, double nv, int32_t bps, int32_t bit) {
    double min0 = 1e300, min1 = 1e300;
    for (int32_t pattern = 0; pattern < (1 << bps); pattern++) {
        uint8_t bits[6];
        for (int32_t j = 0; j < bps; j++)
            bits[j] = static_cast<uint8_t>((pattern >> (bps - 1 - j)) & 1);
        Cf p;
        assert_true("qam_map maps the bit pattern to a constellation point", qam_map(Span<const uint8_t>(bits, bps), bps, Span<Cf>(&p, 1)).has_value());
        const double dr = static_cast<double>(y.real()) - p.real(), di = static_cast<double>(y.imag()) - p.imag();
        const double d2 = dr * dr + di * di;
        if (bits[bit] != 0)
            min1 = d2 < min1 ? d2 : min1;
        else
            min0 = d2 < min0 ? d2 : min0;
    }
    return (min1 - min0) / nv;
}

static TestSuite demap_suite("Demap", [](Tester& it) {
    it("the soft demapper matches a brute-force max-log reference and a single noise variance equals the per-symbol vector", [] {
        modem_test::TestRng rng{75031};
        for (int32_t bps = 2; bps <= 6; bps += 2) {
            const int32_t n = 200;
            Buffer<Cf> y = assert_ok("Buffer of n received symbols", Buffer<Cf>::create(n));
            Buffer<float> nv = assert_ok("Buffer of n noise variances", Buffer<float>::create(n));
            Buffer<float> llr = assert_ok("Buffer of n * bps LLRs", Buffer<float>::create(n * bps));
            for (int32_t i = 0; i < n; i++) {
                y[i] = Cf(static_cast<float>(static_cast<int32_t>(rng.next()) / 2147483648.0 * 1.3), static_cast<float>(static_cast<int32_t>(rng.next()) / 2147483648.0 * 1.3));
                nv[i] = 0.01f + static_cast<float>(rng.below(1000)) * 0.001f;
            }
            assert_true("soft_demap with a variance per symbol succeeds", soft_demap(y.const_span(), nv.const_span(), bps, llr.span()).has_value());
            double worst = 0.0;
            for (int32_t i = 0; i < n; i++)
                for (int32_t j = 0; j < bps; j++) {
                    const double want = reference_llr(y[i], nv[i], bps, j);
                    const double scale = (static_cast<double>(std::abs(y[i])) + 2.0) * 2.0 / nv[i];   // float32 rounding of the squared distances
                    const double e = std::fabs(llr[i * bps + j] - want) / scale;
                    worst = e > worst ? e : worst;
                }
            expect_near("worst scaled deviation from the brute-force LLR", 0.0, worst, 4e-7);
            // a single noise variance equals the per-symbol vector of that value
            const float one = 0.37f;
            Buffer<float> llr_single = assert_ok("Buffer of n * bps LLRs for the single variance", Buffer<float>::create(n * bps));
            Buffer<float> nv_all = assert_ok("Buffer of n equal noise variances", Buffer<float>::create(n));
            for (int32_t i = 0; i < n; i++)
                nv_all[i] = one;
            assert_true("soft_demap with a single variance succeeds", soft_demap(y.const_span(), Span<const float>(&one, 1), bps, llr_single.span()).has_value());
            assert_true("soft_demap with the same variance per symbol succeeds", soft_demap(y.const_span(), nv_all.const_span(), bps, llr.span()).has_value());
            for (int32_t i = 0; i < n * bps; i++)
                expect_true("the single variance gives the same LLR as the per-symbol vector", llr_single[i] == llr[i]);
        }
    });
    it("noise-free constellation points give LLRs with the sign of their bits, scaled by the noise variance", [] {
        // noise-free constellation points: every LLR has the sign of its bit (bit 0 -> positive) and nv scales the LLR
        for (int32_t bps = 2; bps <= 6; bps += 2) {
            const int32_t count = 1 << bps;
            Buffer<uint8_t> bits = assert_ok("Buffer of the bits of all constellation points", Buffer<uint8_t>::create(count * bps));
            for (int32_t p = 0; p < count; p++)
                for (int32_t j = 0; j < bps; j++)
                    bits[p * bps + j] = static_cast<uint8_t>((p >> (bps - 1 - j)) & 1);
            Buffer<Cf> y = assert_ok("Buffer of the constellation points", Buffer<Cf>::create(count));
            assert_true("qam_map maps all bit patterns", qam_map(bits.const_span(), bps, y.span()).has_value());
            Buffer<float> a = assert_ok("Buffer of the LLRs for variance 0.5", Buffer<float>::create(count * bps));
            Buffer<float> b = assert_ok("Buffer of the LLRs for variance 0.25", Buffer<float>::create(count * bps));
            const float nv1 = 0.5f, nv2 = 0.25f;
            assert_true("soft_demap with variance 0.5 succeeds", soft_demap(y.const_span(), Span<const float>(&nv1, 1), bps, a.span()).has_value());
            assert_true("soft_demap with variance 0.25 succeeds", soft_demap(y.const_span(), Span<const float>(&nv2, 1), bps, b.span()).has_value());
            for (int32_t i = 0; i < count * bps; i++) {
                expect_true("the LLR is positive for bit 0 and negative for bit 1", bits[i] == 0 ? a[i] > 0.0f : a[i] < 0.0f);
                expect_near("halving the variance doubles the LLR", 2.0f * a[i], b[i], 1e-5 * std::fabs(a[i]));
            }
        }
    });
    it("a wrong bits-per-symbol value is an error, a bad noise variance erases the output (status, no error) and a single noise variance is accepted", [] {
        Cf y[2] = {Cf(0.1f, 0.2f), Cf(0.3f, -0.4f)};
        float nv[2] = {0.1f, 0.1f};
        float llr[12];
        expect_true("16-QAM with a variance per symbol and 8 LLRs is accepted", soft_demap(Span<const Cf>(y, 2), Span<const float>(nv, 2), 4, Span<float>(llr, 8)).has_value());
        expect_true("3 bits per symbol is an error", soft_demap(Span<const Cf>(y, 2), Span<const float>(nv, 2), 3, Span<float>(llr, 6)).is_error());     // bits per symbol
        expect_true("a single noise variance is accepted", soft_demap(Span<const Cf>(y, 2), Span<const float>(nv, 1), 4, Span<float>(llr, 8)).has_value());    // single value
        const float bad_variances[4] = {0.0f, INFINITY, -1.0f, NAN};
        const char* const bad_names[4] = {"a zero", "an infinite", "a negative", "a NaN"};
        for (int32_t i = 0; i < 4; i++) {
            nv[1] = bad_variances[i];
            for (int32_t j = 0; j < 8; j++)
                llr[j] = 9.0f;
            auto erased = soft_demap(Span<const Cf>(y, 2), Span<const float>(nv, 2), 4, Span<float>(llr, 8));
            expect_true(bad_names[i], erased.has_value() && erased.value() == SoftStatus::ERASED);
            bool zeros = true;
            for (int32_t j = 0; j < 8; j++)
                zeros = zeros && llr[j] == 0.0f;
            expect_true("the LLRs of an erased demap are zero", zeros);
        }
        nv[1] = 0.1f;
        auto valid = soft_demap(Span<const Cf>(y, 2), Span<const float>(nv, 2), 4, Span<float>(llr, 8));
        expect_true("a valid variance gives VALID", valid.has_value() && valid.value() == SoftStatus::VALID);
    });
    it("a wrong output size or a wrong count of noise variances aborts (a programming error)", [] {
        Cf y[2] = {Cf(0.1f, 0.2f), Cf(0.3f, -0.4f)};
        float nv[2] = {0.1f, 0.1f};
        float llr[12];
        assert_aborts("an output of 7 LLRs for 2 symbols of 4 bits", "soft_demap: output size is not n * bits per symbol", [&] { (void)soft_demap(Span<const Cf>(y, 2), Span<const float>(nv, 2), 4, Span<float>(llr, 7)).is_error(); });
        assert_aborts("no noise variance at all", "soft_demap: noise variance count is neither n nor 1", [&] { (void)soft_demap(Span<const Cf>(y, 2), Span<const float>(nv, 0), 4, Span<float>(llr, 8)).is_error(); });
    });
});
