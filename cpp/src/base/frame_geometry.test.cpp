// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The constexpr count functions of the frame geometry (base/frame_geometry.h, task 0087 A.4): the values the static_asserts of rx/demodulator, rx/refine,
// frame/header_block and rx/header_decode rest on, evaluated here at compile time (static_assert) and at run time (the same functions over every spacing and a
// range of lengths). Their agreement with the mask of pilot_mask is tested in rx/payload_decode.test.cpp, with the puncturing pattern in fec/puncture.test.cpp.
#include "base/frame_geometry.h"

#include <cstdint>

#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

// compile time: the header block of the frame definition
static_assert(pilot_block_length(HEADER_SYMBOLS, PILOT_SPACING) == 196, "182 data symbols at spacing 16 make a block of 196");
static_assert(count_pilot_positions(196, 182, 16) == 14, "the header block has 14 pilots");
static_assert(is_pilot_position(0, 182, 16) && is_pilot_position(16, 182, 16) && is_pilot_position(195, 182, 16) && !is_pilot_position(1, 182, 16),
              "the first, the 16th and the last position are pilots");
static_assert(kept_count(364, 2, 2, Span<const int32_t>(PUNCT_1_2, PUNCT_1_2_COUNT)) == 364, "kept_count evaluates on the generated pattern table of rate 1/2");
static_assert(count_set(Span<const int32_t>(PUNCT_5_6, PUNCT_5_6_COUNT), 10) == 6 && count_set(Span<const int32_t>(PUNCT_1_2, PUNCT_1_2_COUNT), 2) == 2, "the set entries of the patterns");

static TestSuite frame_geometry_suite("FrameGeometry", [](Tester& it) {
    it("the pilots of a block are block - n_data for every configurable spacing and 0..4000 data symbols", [] {
        int32_t cases = 0;
        for (int32_t s = 0; s < static_cast<int32_t>(PILOT_SPACINGS_COUNT); s++) {
            const int32_t spacing = PILOT_SPACINGS[s];
            for (int32_t n_data = 0; n_data <= 4000; n_data++) {
                const int32_t block = pilot_block_length(n_data, spacing);
                if (count_pilot_positions(block, n_data, spacing) != block - n_data || is_pilot_position(block, n_data, spacing))
                    expect_true("spacing " + std::to_string(spacing) + " n_data " + std::to_string(n_data), false);
                cases++;
            }
        }
        expect_equals("cases run", 4 * 4001, cases);
    });
    it("no pilot is closer than two symbols and the last position is a pilot", [] {
        for (int32_t spacing : {8, 16, 32, 72}) {
            for (int32_t n_data : {1, 2, 7, 15, 16, 100, 181, 182, 1000}) {
                const int32_t block = pilot_block_length(n_data, spacing);
                expect_true("the last position is a pilot", is_pilot_position(block - 1, n_data, spacing));
                expect_true("the first position is a pilot", is_pilot_position(0, n_data, spacing));
                for (int32_t i = 1; i < block; i++)
                    if (is_pilot_position(i, n_data, spacing) && is_pilot_position(i - 1, n_data, spacing))
                        expect_true("two neighbouring pilots at " + std::to_string(i), false);
            }
        }
    });
    it("kept_count equals a position-by-position count of the repeated pattern", [] {
        const int32_t patterns[3][10] = {{1, 1, 0, 0, 0, 0, 0, 0, 0, 0}, {1, 1, 1, 0, 0, 0, 0, 0, 0, 0}, {1, 1, 0, 1, 1, 0, 0, 1, 0, 1}};
        const int32_t periods[3] = {2, 3, 10};
        for (int32_t p = 0; p < 3; p++) {
            const int32_t ones = count_set(Span<const int32_t>(patterns[p], 10), periods[p]);
            for (ptrdiff_t n_full = 0; n_full < 200; n_full++) {
                ptrdiff_t brute = 0;
                for (ptrdiff_t i = 0; i < n_full; i++)
                    brute += patterns[p][i % periods[p]];
                if (kept_count(n_full, periods[p], ones, Span<const int32_t>(patterns[p], 10)) != brute)
                    expect_true("pattern " + std::to_string(p) + " n_full " + std::to_string(n_full), false);
            }
        }
        const uint8_t bytes[4] = {1, 0, 1, 1};
        expect_equals("count_set of a byte pattern", 3, count_set(Span<const uint8_t>(bytes, 4), 4));
    });
});
