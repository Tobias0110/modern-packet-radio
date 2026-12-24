// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "exchange/settings.h"

#include <cmath>
#include <cstring>
#include <string>

#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

Settings good_settings() {
    Settings s{};
    s.acks_enabled = true;
    s.answer_header_only = true;
    s.n_local_calls = 2;
    for (int32_t i = 0; i < 2; i++) {
        memcpy(s.local_calls[i].base.bytes, "OE3BBB  ", CALLSIGN_FIELD_LEN);
        s.local_calls[i].ssid_code = SsidCode(static_cast<uint8_t>(i));
        s.local_calls[i].address_hash = AddressHash(static_cast<uint16_t>(0x1000 + i));
    }
    s.min_ack_delay = DeviceSampleCount(0);
    s.turnaround = DeviceSampleCount(2727);
    s.ack_duration = DeviceSampleCount(7490);
    s.decode.c0 = 2737.5f;
    s.decode.c1_per_bit = 0.0257f;
    s.decode.c2_per_symbol[0] = 0.758f;
    s.decode.c2_per_symbol[1] = 0.837f;
    s.decode.c2_per_symbol[2] = 1.065f;
    s.decode.k = 1.0f;
    s.decode.margin = DeviceSampleCount(1920);
    s.answer_expiry = DeviceSampleCount(192000);
    return s;
}

}  // namespace

static TestSuite settings_suite("ExchangeSettings", [](Tester& it) {
    it("a complete settings value passes the binding's checks", [] { expect_no_error("check_settings of good settings", check_settings(good_settings())); });
    it("the number of local calls must be 1 to MAX_LOCAL_CALLS", [] {
        Settings s = good_settings();
        s.n_local_calls = 0;
        expect_error("no local call", ErrorCode::SIZE_OUT_OF_RANGE, check_settings(s));
        s.n_local_calls = MAX_LOCAL_CALLS + 1;
        expect_error("MAX_LOCAL_CALLS + 1 local calls", ErrorCode::SIZE_OUT_OF_RANGE, check_settings(s));
    });
    it("a local call with the broadcast hash, an SSID code above MAX_SSID_CODE, a non-ASCII base or a repeated hash is rejected", [] {
        Settings s = good_settings();
        s.local_calls[1].address_hash = AddressHash(BROADCAST);
        expect_error("broadcast hash", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
        s = good_settings();
        s.local_calls[0].ssid_code = SsidCode(MAX_SSID_CODE + 1);
        expect_error("SSID code 42", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
        s = good_settings();
        s.local_calls[0].base.bytes[3] = 0x80;
        expect_error("base byte 0x80", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
        s = good_settings();
        s.local_calls[1].address_hash = s.local_calls[0].address_hash;
        expect_error("two local calls with one hash", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
    });
    it("negative times and an expiry of zero are rejected", [] {
        Settings s = good_settings();
        s.min_ack_delay = DeviceSampleCount(-1);
        expect_error("negative minimum ACK delay", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
        s = good_settings();
        s.turnaround = DeviceSampleCount(-1);
        expect_error("negative TA", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
        s = good_settings();
        s.ack_duration = DeviceSampleCount(-1);
        expect_error("negative ACK duration", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
        s = good_settings();
        s.decode.margin = DeviceSampleCount(-1);
        expect_error("negative margin m", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
        s = good_settings();
        s.answer_expiry = DeviceSampleCount(0);
        expect_error("expiry 0", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
    });
    it("a decode model with a value that is not finite or negative is rejected, an all-zero model passes", [] {
        const float bad[] = {NAN, INFINITY, -INFINITY, -1.0f, -1e-30f};
        for (const float v : bad) {
            Settings s = good_settings();
            s.decode.c0 = v;
            expect_error("c0 " + std::to_string(v), ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
            s = good_settings();
            s.decode.c1_per_bit = v;
            expect_error("c1 " + std::to_string(v), ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
            for (int32_t r = 0; r < 3; r++) {
                s = good_settings();
                s.decode.c2_per_symbol[r] = v;
                expect_error("c2 of rate " + std::to_string(r) + " " + std::to_string(v), ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
            }
            s = good_settings();
            s.decode.k = v;
            expect_error("k " + std::to_string(v), ErrorCode::ARGUMENT_OUT_OF_RANGE, check_settings(s));
        }
        Settings s = good_settings();
        s.decode = DecodeModel{};
        expect_no_error("the protocol profile: no decode model, k 0, m 0", check_settings(s));
    });
});
