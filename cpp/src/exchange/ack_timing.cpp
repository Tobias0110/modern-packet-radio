// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "exchange/ack_timing.h"

#include <cmath>
#include <cstddef>

#include "base/check.h"
#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/frame_geometry.h"
#include "exchange/ack_decision.h"
#include "exchange/settings.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "modem_constants.h"

namespace modem {

namespace {

// the limit of the decode term of late_ack_bound: 2^40 samples, far above any real time-out and far below the int64 range of the sum
static constexpr float MAX_DECODE_TERM = 1099511627776.0f;

// modem/fec.py n_symbols for a mode the caller has checked (header_has_payload: mode < N_MODES; k_info >= 0)
int32_t symbols_of(int32_t k_info_bits, int32_t mode) {
    auto n = n_symbols(k_info_bits, mode);
    if (n.is_error())
        fatal("decode_ready: n_symbols refused a checked mode");
    return n.value();
}

}  // namespace

// HwProfile.decode_ready_s with the counts of tnc/hwprofile.py _work (payload_layout of the length: bytes per codeword, data symbols per codeword)
float decode_ready(const Header& header, const DecodeModel& model) {
    if (!header_has_payload(header))
        return 0.0f;
    const int32_t length = header.length;
    const int32_t mode = header.mode;
    const int32_t n_codewords = codeword_count(length);
    int32_t bits;
    int32_t symbols;
    if (model.streaming) {   // the tail codeword: its bits and its data symbols (no training, no pilots: _work's lay["symbols"][-1])
        const int32_t last = codeword_size(length, n_codewords - 1);
        bits = 8 * last;
        symbols = symbols_of(8 * last, mode);
    } else {
        int32_t n_data = 0;
        for (int32_t i = 0; i < n_codewords; i++)
            n_data += symbols_of(8 * codeword_size(length, i), mode);
        bits = 8 * length;
        symbols = TRAIN_LEN + pilot_block_length(n_data, PILOT_SPACING);
    }
    float c2 = 0.0f;
    if (header.rate < PAYLOAD_RATES_COUNT) {
        c2 = model.c2_per_symbol[header.rate];
    } else {   // rate index 3 is no payload rate (air data): the slowest decode of the three, so that the bound is not too short
        for (size_t r = 0; r < PAYLOAD_RATES_COUNT; r++)
            c2 = std::fmax(c2, model.c2_per_symbol[r]);
    }
    return model.c0 + model.c1_per_bit * static_cast<float>(bits) + c2 * static_cast<float>(symbols);
}

// HwProfile.ack_timeout_for: max(0, g - TA / 2) = max(0, max(min ACK delay, f x (1 + k) + L) - TA / 2), L = tx_output_latency, because the TA / 2 inside g cancels
DeviceSampleCount late_ack_bound(const Header& header, const Settings& settings) {
    const DecodeModel model = settings.decode;
    const float expect = decode_ready(header, model) * (1.0f + model.k) + static_cast<float>(model.tx_output_latency.count());   // + the output latency of the stream (task 0098 C.3)
    const float over = std::fmax(static_cast<float>(settings.min_ack_delay.count()), expect) - 0.5f * static_cast<float>(settings.turnaround.count());
    const DeviceSampleCount extra(over > 0.0f ? static_cast<int64_t>(std::llround(static_cast<double>(std::fmin(over, MAX_DECODE_TERM)))) : 0);
    return settings.turnaround + settings.ack_duration + model.margin + extra;
}

// HwProfile.ack_floor (TA / 2) against the minimum ACK delay, both from the end of the received burst. TA / 2 is rounded up: never earlier than the
// profile's floor.
AckTiming ack_timing(const AckCandidate& burst, const Settings& settings) {
    const DeviceSampleCount floor((settings.turnaround.count() + 1) / 2);   // a halving: the closed type has no division (5.11), so the count is taken out
    AckTiming timing;
    timing.earliest_start = burst.burst_end + (settings.min_ack_delay > floor ? settings.min_ack_delay : floor);
    timing.late_after = burst.burst_end + late_ack_bound(burst.header, settings) - settings.ack_duration;   // the ACK's end, not its start, is compared
    return timing;
}

bool ack_is_late(const AckCandidate& burst, DeviceSample ack_start, const Settings& settings) { return ack_start > ack_timing(burst, settings).late_after; }

}  // namespace modem
