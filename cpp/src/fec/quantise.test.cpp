// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/quantise.h"

#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "fec/soft_status.h"
#include "test_framework.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;

static Buffer<float> floats(const float* values, ptrdiff_t n) {
    Buffer<float> b = assert_ok("Buffer<float> of n elements", Buffer<float>::create(n));
    for (ptrdiff_t i = 0; i < n; i++)
        b[i] = values[i];
    return b;
}

static TestSuite quantise_suite("Quantise", [](Tester& it) {
    it("the scale is 63.5 over the mean magnitude and values are rounded half to even and clipped", [] {
        // mean |llr| = 127 -> scale 0.5: 1 -> 0.5 -> 0 (half to even), 3 -> 1.5 -> 2, -5 -> -2.5 -> -2, 253 -> 126.5 -> 126
        const float values[8] = {1.0f, 3.0f, -5.0f, 253.0f, -127.0f, 127.0f, 127.0f, 373.0f};   // sum of |x| = 1016 = 8 x 127
        Buffer<float> llr = floats(values, 8);
        Buffer<int8_t> q = assert_ok("Buffer<int8_t> of 8 elements", Buffer<int8_t>::create(8));
        const SoftScale scale = quantise_codeword(llr.const_span(), q.span());
        expect_true("the 8 values are valid", scale.succeeded());
        expect_near("scale for a mean magnitude of 127", 0.5, scale.scale, 0.0);
        expect_equals("1 x 0.5 = 0.5 rounds to 0 (half to even)", 0, q[0]);
        expect_equals("3 x 0.5 = 1.5 rounds to 2", 2, q[1]);
        expect_equals("-5 x 0.5 = -2.5 rounds to -2", -2, q[2]);
        expect_equals("253 x 0.5 = 126.5 rounds to 126", 126, q[3]);
        expect_equals("-127 x 0.5 = -63.5 rounds to -64", -64, q[4]);   // -63.5 -> -64
        expect_equals("373 x 0.5 = 186.5 is clipped to 127", 127, q[7]);   // 373 x 0.5 = 186.5, clipped
    });
    it("all-zero, single-value, wide and empty inputs quantise without overflow or -128", [] {
        Buffer<int8_t> q = assert_ok("Buffer<int8_t> of 4 elements", Buffer<int8_t>::create(4));
        const float zero_values[4] = {0.0f, -0.0f, 0.0f, 0.0f};
        auto zeros = floats(zero_values, 4);
        const SoftScale scale = quantise_codeword(zeros.const_span(), q.span());
        expect_true("an all-zero codeword is valid", scale.succeeded());
        expect_near("scale of an all-zero codeword", 1.0, scale.scale, 0.0);
        for (int32_t i = 0; i < 4; i++)
            expect_equals("quantised zero value i", 0, q[i]);
        // one non-zero entry: mean = |x|, so it maps to round(63.5) = 64 (half to even), sign kept
        const float single_values[4] = {0.0f, -2.5f, 0.0f, 0.0f};
        auto single = floats(single_values, 4);
        expect_true("the single non-zero entry is valid", quantise_codeword(single.const_span(), q.span()).succeeded());
        expect_equals("the single entry maps to -64 with its sign kept", -64, q[1]);
        // the output never contains -128
        const float wide_values[8] = {1000.0f, -1000.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f};   // mean 250.75: 1000 x 0.2532 = 253 -> 127
        Buffer<float> wide = floats(wide_values, 8);
        Buffer<int8_t> q8 = assert_ok("Buffer<int8_t> of 8 elements", Buffer<int8_t>::create(8));
        expect_true("the wide values are valid", quantise_codeword(wide.const_span(), q8.span()).succeeded());
        expect_equals("1000 is clipped to 127", 127, q8[0]);
        expect_equals("-1000 is clipped to -127, never -128", -127, q8[1]);
        expect_equals("1 maps to 0", 0, q8[2]);
        // empty codeword: scale 1, nothing to write
        expect_true("an empty codeword is valid", quantise_codeword(Span<const float>(), Span<int8_t>()).succeeded());
    });
    it("every soft status has its name and the success flag of the design", [] {
        const SoftStatus all[] = {SoftStatus::VALID, SoftStatus::ERASED};
        const char* const names[] = {"VALID", "ERASED"};
        const bool success[] = {true, false};
        for (int32_t i = 0; i < 2; i++) {
            expect_true("the name of the status", strcmp(names[i], status_name(all[i])) == 0);
            expect_true("the success flag of the status", status_succeeded(all[i]) == success[i]);
        }
        expect_true("a valid scale has succeeded()", (SoftScale{SoftStatus::VALID, 1.0}).succeeded());
        expect_true("an erased scale has no success", !(SoftScale{SoftStatus::ERASED, 0.0}).succeeded());
    });
    it("non-finite values or an infinite scale erase the codeword with zero output and no error", [] {
        Buffer<int8_t> q = assert_ok("Buffer<int8_t> of 3 elements", Buffer<int8_t>::create(3));
        const float bad_values[3] = {1.0f, NAN, 2.0f};
        auto bad = floats(bad_values, 3);
        for (int32_t i = 0; i < 3; i++)
            q[i] = 5;
        const SoftScale erased = quantise_codeword(bad.const_span(), q.span());
        expect_true("a NaN value erases the codeword", erased.status == SoftStatus::ERASED && !erased.succeeded() && erased.scale == 0.0);
        expect_true("the output of an erased codeword is zero", q[0] == 0 && q[1] == 0 && q[2] == 0);
        const float inf_values[3] = {1.0f, INFINITY, 2.0f};
        auto inf = floats(inf_values, 3);
        const SoftScale inf_scale = adaptive_scale(inf.const_span());
        expect_true("an infinite value gives an erased adaptive scale", inf_scale.status == SoftStatus::ERASED && inf_scale.scale == 0.0);
        const SoftScale nan_scale = adaptive_scale(bad.const_span());
        expect_true("a NaN value gives an erased adaptive scale", !nan_scale.succeeded());
        const float fine_values[3] = {1.0f, 2.0f, 3.0f};
        auto fine = floats(fine_values, 3);
        const SoftScale fine_scale = adaptive_scale(fine.const_span());
        expect_true("finite values give a valid scale", fine_scale.succeeded() && fine_scale.scale > 0.0);
        for (int32_t i = 0; i < 3; i++)
            q[i] = 5;
        const SoftStatus inf_status = quantise_with_scale(fine.const_span(), INFINITY, q.span());
        expect_true("an infinite scale erases the codeword", inf_status == SoftStatus::ERASED && q[0] == 0 && q[2] == 0);
        const SoftStatus nan_status = quantise_with_scale(bad.const_span(), 1.0, q.span());
        expect_true("a NaN value erases the codeword", nan_status == SoftStatus::ERASED);
        const SoftStatus ok_status = quantise_with_scale(fine.const_span(), 1.0, q.span());
        expect_true("finite values are valid", ok_status == SoftStatus::VALID && q[2] == 3);
    });
    it("an output smaller than the input aborts (a programming error)", [] {
        Buffer<int8_t> q = assert_ok("Buffer<int8_t> of 3 elements", Buffer<int8_t>::create(3));
        const float fine_values[3] = {1.0f, 2.0f, 3.0f};
        auto fine = floats(fine_values, 3);
        assert_aborts("quantise_codeword with an output of 2 for 3 inputs", "quantise: output size differs from the input size", [&] { (void)quantise_codeword(fine.const_span(), q.slice(0, 2)); });
        assert_aborts("quantise_with_scale with an output of 2 for 3 inputs", "quantise: output size differs from the input size", [&] { (void)quantise_with_scale(fine.const_span(), 1.0, q.slice(0, 2)); });
    });
    it("scaling every LLR by a positive factor changes the quantised values by at most one", [] {
        // scaling every LLR by a positive factor leaves the quantised values (nearly) unchanged: the rule is scale free
        modem_test::TestRng rng{70002};
        Buffer<float> a = assert_ok("Buffer<float> of 200 elements", Buffer<float>::create(200));
        Buffer<float> b = assert_ok("Buffer<float> of 200 elements", Buffer<float>::create(200));
        Buffer<int8_t> qa = assert_ok("Buffer<int8_t> of 200 elements", Buffer<int8_t>::create(200));
        Buffer<int8_t> qb = assert_ok("Buffer<int8_t> of 200 elements", Buffer<int8_t>::create(200));
        for (int32_t i = 0; i < 200; i++) {
            a[i] = static_cast<float>(rng.below(2001) - 1000) / 37.0f;
            b[i] = a[i] * 4.0f;   // exact in float
        }
        expect_true("a is valid", quantise_codeword(a.const_span(), qa.span()).succeeded());
        expect_true("4 x a is valid", quantise_codeword(b.const_span(), qb.span()).succeeded());
        for (int32_t i = 0; i < 200; i++)
            expect_true("quantised values of a and 4 x a differ by at most 1", std::abs(qa[i] - qb[i]) <= 1);
    });
});
