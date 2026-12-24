// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "exchange/settings.h"

#include <cmath>
#include <cstddef>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/string.h"

namespace modem {

namespace {

// false for NaN, the infinities and negative values (NaN fails every comparison)
bool finite_non_negative(float v) { return std::isfinite(v) && v >= 0.0f; }

}  // namespace

ErrorOr<void> check_settings(const Settings& settings) {
    if (settings.n_local_calls < 1 || settings.n_local_calls > MAX_LOCAL_CALLS)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("settings: %d local calls, 1 .. %d allowed", settings.n_local_calls, MAX_LOCAL_CALLS)};
    for (int32_t i = 0; i < settings.n_local_calls; i++) {
        const LocalCall call = settings.local_calls[i];
        if (call.address_hash == AddressHash(BROADCAST))
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("settings: local call %d has the broadcast hash", i)};
        if (call.ssid_code.value() > MAX_SSID_CODE)
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE,
                         String::format("settings: local call %d has SSID code %u, at most %d", i, static_cast<unsigned>(call.ssid_code.value()), MAX_SSID_CODE)};
        for (int32_t k = 0; k < CALLSIGN_FIELD_LEN; k++)
            if (call.base.bytes[k] > 0x7F)
                return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("settings: local call %d: base byte %d is not ASCII", i, k)};
        for (int32_t j = 0; j < i; j++)
            if (settings.local_calls[j].address_hash == call.address_hash)
                return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("settings: local calls %d and %d have the same hash 0x%04X", j, i,
                                                                         static_cast<unsigned>(call.address_hash.value()))};
    }
    const DeviceSampleCount zero;
    if (settings.min_ack_delay < zero || settings.turnaround < zero || settings.ack_duration < zero || settings.decode.margin < zero || settings.decode.tx_output_latency < zero)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE,
                     String::format("settings: negative time (min ACK delay %lld, TA %lld, ACK %lld, margin %lld samples)",
                                    static_cast<long long>(settings.min_ack_delay.count()), static_cast<long long>(settings.turnaround.count()),
                                    static_cast<long long>(settings.ack_duration.count()), static_cast<long long>(settings.decode.margin.count()))};
    if (settings.answer_expiry <= zero)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE,
                     String::format("settings: answer expiry %lld samples, must be positive", static_cast<long long>(settings.answer_expiry.count()))};
    const DecodeModel model = settings.decode;
    if (!finite_non_negative(model.c0) || !finite_non_negative(model.c1_per_bit) || !finite_non_negative(model.k))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("settings: decode model c0 %g, c1 %g, k %g: each must be finite and not negative",
                                                                       static_cast<double>(model.c0), static_cast<double>(model.c1_per_bit), static_cast<double>(model.k))};
    for (size_t r = 0; r < PAYLOAD_RATES_COUNT; r++)
        if (!finite_non_negative(model.c2_per_symbol[r]))
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("settings: decode model c2 of rate %d is %g, must be finite and not negative",
                                                                           static_cast<int>(r), static_cast<double>(model.c2_per_symbol[r]))};
    return {};
}

}  // namespace modem
