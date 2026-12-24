// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/puncture.h"

#include <utility>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static PuncturePattern pattern_of(int32_t mode) {
    return assert_ok("puncture pattern of the mode", puncture_pattern(mode));
}

static TestSuite puncture_suite("Puncture", [](Tester& it) {
    it("the pattern of every mode has the period and rate of the mode, and mode 3 is the 5/6 pattern", [] {
        // modem/fec.py PUNCT via MODES[mode]["rate"]: 1/2 -> 2, 2/3 -> 4, 3/4 -> 6, 5/6 -> 10 positions
        const int32_t expected_period[11] = {2, 4, 6, 10, 2, 4, 6, 10, 4, 6, 10};
        for (int32_t mode = 0; mode < N_MODES; mode++) {
            const PuncturePattern p = pattern_of(mode);
            expect_equals("pattern period of the mode", expected_period[mode], p.period);
            // code rate num / den = (period / 2) / kept_per_period
            expect_equals("code rate of the pattern equals the rate of the mode (cross-multiplied)", p.period * MODE_CODE_DEN[mode], 2 * MODE_CODE_NUM[mode] * p.kept_per_period);
        }
        const PuncturePattern p56 = pattern_of(3);
        const uint8_t want[10] = {1, 1, 1, 0, 0, 1, 1, 0, 0, 1};
        for (int32_t i = 0; i < 10; i++)
            expect_equals("rate 5/6 pattern entry i", want[i], p56.kept[i]);
        expect_true("mode -1 is an error", puncture_pattern(-1).is_error());
        expect_true("mode N_MODES is an error", puncture_pattern(N_MODES).is_error());
    });
    it("puncturing keeps exactly the positions the pattern marks", [] {
        const PuncturePattern p = pattern_of(2);   // rate 3/4: 1 1 1 0 0 1
        const int32_t k_info = 3;                  // 18 coded bits, 12 kept
        Buffer<uint8_t> full = assert_ok("Buffer<uint8_t> of 2 * (k_info + CONV_TAIL) elements", Buffer<uint8_t>::create(2 * (k_info + CONV_TAIL)));
        Buffer<uint8_t> kept = assert_ok("Buffer<uint8_t> of coded_bits(k_info, p) elements", Buffer<uint8_t>::create(coded_bits(k_info, p)));
        for (ptrdiff_t i = 0; i < full.size(); i++)
            full[i] = static_cast<uint8_t>(i);   // positions as values (the function copies, it does not look at them)
        puncture_bits(full.const_span(), p, kept.span());
        const uint8_t want[12] = {0, 1, 2, 5, 6, 7, 8, 11, 12, 13, 14, 17};
        for (int32_t i = 0; i < 12; i++)
            expect_equals("kept value i is the position of the i-th kept bit", want[i], kept[i]);
        assert_aborts("an output one bit too short", "puncture_bits: output size differs from the number of kept bits", [&] { puncture_bits(full.const_span(), p, kept.slice(0, 11)); });
    });
    it("the kept count of puncturing equals coded_bits for every mode and length", [] {
        // the kept count of puncture_bits equals coded_bits() for every mode and K (partial last period included)
        for (int32_t mode = 0; mode < N_MODES; mode++)
            for (int32_t k = 1; k <= 40; k++) {
                const PuncturePattern p = pattern_of(mode);
                Buffer<uint8_t> full = assert_ok("Buffer<uint8_t> of 2 * (k + CONV_TAIL) elements", Buffer<uint8_t>::create(2 * (k + CONV_TAIL)));
                Buffer<uint8_t> kept = assert_ok("Buffer<uint8_t> of coded_bits(k, p) elements", Buffer<uint8_t>::create(coded_bits(k, p)));
                puncture_bits(full.const_span(), p, kept.span());
            }
    });
    it("coded_bits matches the Python values for the four rates", [] {
        // python3 -c "from modem import fec; print(fec.coded_bits(K, rate))" for rates 1/2, 2/3, 3/4, 5/6
        const int32_t k_values[5] = {1, 64, 176, 4000, 4001};
        const int32_t expected[5][4] = {{14, 11, 10, 9}, {140, 105, 94, 84}, {364, 273, 243, 219}, {8012, 6009, 5342, 4808},
                                        {8014, 6011, 5343, 4809}};
        for (int32_t i = 0; i < 5; i++)
            for (int32_t r = 0; r < 4; r++)
                expect_equals("coded bits of K information bits at the rate", expected[i][r], coded_bits(k_values[i], pattern_of(r)));
    });
    it("depuncturing puts the kept values back and zeros at the dropped positions", [] {
        const PuncturePattern p = pattern_of(2);   // rate 3/4: 1 1 1 0 0 1
        const int32_t k_info = 3;                  // 18 coded bits, 3 periods, 12 kept
        auto kept_or = Buffer<int8_t>::create(coded_bits(k_info, p));
        auto full_or = Buffer<int8_t>::create(2 * (k_info + CONV_TAIL));
        assert_true("both buffers were created", kept_or.has_value() && full_or.has_value());
        Buffer<int8_t> kept = kept_or.release_value();
        Buffer<int8_t> full = full_or.release_value();
        expect_equals("kept bits of 3 information bits at rate 3/4", 12, kept.size());
        for (ptrdiff_t i = 0; i < kept.size(); i++)
            kept[i] = static_cast<int8_t>(i + 1);
        depuncture_soft(kept.const_span(), p, full.span());
        const int8_t want[18] = {1, 2, 3, 0, 0, 4, 5, 6, 7, 0, 0, 8, 9, 10, 11, 0, 0, 12};
        for (int32_t i = 0; i < 18; i++)
            expect_equals("depunctured value i (zero where dropped)", want[i], full[i]);
    });
});
