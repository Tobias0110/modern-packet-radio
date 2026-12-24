// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/puncture.h"

#include "base/check.h"
#include "base/error_or.h"
#include "base/frame_geometry.h"
#include "modem_constants.h"

namespace modem {

namespace {

void fill_pattern(PuncturePattern& pattern, Span<const int32_t> kept) {
    const ptrdiff_t period = kept.size();
    pattern.period = static_cast<int32_t>(period);
    pattern.kept_per_period = 0;
    for (int32_t i = 0; i < PUNCTURE_MAX_PERIOD; i++)
        pattern.kept[i] = 0;
    for (ptrdiff_t i = 0; i < period; i++) {
        pattern.kept[i] = static_cast<uint8_t>(kept[i]);
        pattern.kept_per_period += kept[i];
    }
}

}  // namespace

ErrorOr<PuncturePattern> puncture_pattern(int32_t mode) {
    if (mode < 0 || mode >= N_MODES)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("mode %d outside 0..%d", mode, N_MODES - 1)};
    const int32_t num = MODE_CODE_NUM[mode];
    const int32_t den = MODE_CODE_DEN[mode];
    PuncturePattern pattern;
    if (num == 1 && den == 2)
        fill_pattern(pattern, Span<const int32_t>(PUNCT_1_2, static_cast<ptrdiff_t>(PUNCT_1_2_COUNT)));
    else if (num == 2 && den == 3)
        fill_pattern(pattern, Span<const int32_t>(PUNCT_2_3, static_cast<ptrdiff_t>(PUNCT_2_3_COUNT)));
    else if (num == 3 && den == 4)
        fill_pattern(pattern, Span<const int32_t>(PUNCT_3_4, static_cast<ptrdiff_t>(PUNCT_3_4_COUNT)));
    else if (num == 5 && den == 6)
        fill_pattern(pattern, Span<const int32_t>(PUNCT_5_6, static_cast<ptrdiff_t>(PUNCT_5_6_COUNT)));
    else
        return Error{ErrorCode::NOT_SUPPORTED, String::format("mode %d: no puncturing pattern for rate %d/%d", mode, num, den)};
    return pattern;
}

int32_t coded_bits(int32_t k_info, const PuncturePattern& pattern) {
    return static_cast<int32_t>(kept_count(2 * (k_info + CONV_TAIL), pattern.period, pattern.kept_per_period, Span<const uint8_t>(pattern.kept, PUNCTURE_MAX_PERIOD)));
}

// modem/fec.py puncture
void puncture_bits(Span<const uint8_t> full, const PuncturePattern& pattern, Span<uint8_t> kept) {
    const ptrdiff_t expected = kept_count(full.size(), pattern.period, pattern.kept_per_period, Span<const uint8_t>(pattern.kept, PUNCTURE_MAX_PERIOD));
    // impossible by construction: the only caller slices kept with coded_bits(k, pattern), the same formula as expected, from the same k
    if (kept.size() != expected)
        fatal("puncture_bits: output size differs from the number of kept bits");
    ptrdiff_t k = 0;
    int32_t phase = 0;
    for (ptrdiff_t i = 0; i < full.size(); i++) {
        if (pattern.kept[phase] != 0)
            kept[k++] = full[i];
        phase = phase + 1 == pattern.period ? 0 : phase + 1;
    }
}

// modem/fec.py depuncture
void depuncture_soft(Span<const int8_t> kept, const PuncturePattern& pattern, Span<int8_t> full) {
    // (the loop reads kept and writes full through the spans: no pointer copies)
    ptrdiff_t k = 0;
    int32_t phase = 0;
    for (ptrdiff_t i = 0; i < full.size(); i++) {
        if (pattern.kept[phase] != 0) {
            MODULE_ASSERT(k < kept.size(), "depuncture_soft: too few kept values");
            full[i] = kept[k++];
        } else {
            full[i] = 0;
        }
        phase = phase + 1 == pattern.period ? 0 : phase + 1;
    }
    MODULE_ASSERT(k == kept.size(), "depuncture_soft: too many kept values");
}

}  // namespace modem
