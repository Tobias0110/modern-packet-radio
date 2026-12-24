// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The per-burst late-ACK bound against hand values; the bound against Python's HwProfile.ack_timeout_for over the 198 cells of the decode fit and the
// 165-cell grid of the update 81 report are in the vector file (tests/exchange_vectors.cpp, kind "exchange").
#include "exchange/ack_timing.h"

#include <cmath>
#include <cstring>

#include "exchange/ack_decision.h"
#include "exchange/settings.h"
#include "frame/header.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

// pi4_hat150-like values at 192 kS/s: TA 2727, ACK 7490, m 10 ms, k 1
Settings product_like() {
    Settings s{};
    s.acks_enabled = true;
    s.answer_header_only = true;
    s.n_local_calls = 1;
    memcpy(s.local_calls[0].base.bytes, "OE3BBB  ", CALLSIGN_FIELD_LEN);
    s.local_calls[0].address_hash = AddressHash(0x1000);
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

AckCandidate burst(uint8_t mode, uint8_t rate, uint16_t length, int64_t end) {
    AckCandidate c{};
    c.header = header_defaults();
    c.header.mode = mode;
    c.header.rate = rate;
    c.header.length = length;
    c.burst_end = DeviceSample(end);
    return c;
}

}  // namespace

static TestSuite ack_timing_suite("AckTiming", [](Tester& it) {
    it("the earliest ACK start is the burst end plus TA / 2 rounded up, or the minimum ACK delay when that is longer", [] {
        Settings s = product_like();
        const AckCandidate b = burst(NO_PAYLOAD, 0, 0, 1000);
        expect_equals("TA / 2 rounded up after the end", 1000 + 1364, ack_timing(b, s).earliest_start.index());
        s.turnaround = DeviceSampleCount(2726);
        expect_equals("an even TA halves exactly", 1000 + 1363, ack_timing(b, s).earliest_start.index());
        s.min_ack_delay = DeviceSampleCount(1364);
        expect_equals("a minimum delay equal to the floor changes nothing", 1000 + 1364, ack_timing(b, s).earliest_start.index());
        s.min_ack_delay = DeviceSampleCount(96000);
        expect_equals("a minimum delay above TA / 2 decides", 1000 + 96000, ack_timing(b, s).earliest_start.index());
    });
    it("a header-only burst has no decode term: the bound is TA + ACK + m, plus the minimum ACK delay above TA / 2", [] {
        Settings s = product_like();
        const AckCandidate b = burst(NO_PAYLOAD, 0, 0, 0);
        expect_equals("decode-ready time of a header-only burst", 0.0f, decode_ready(b.header, s.decode));
        expect_equals("TA + ACK + m", static_cast<int64_t>(2727 + 7490 + 1920), late_ack_bound(b.header, s).count());
        s.min_ack_delay = DeviceSampleCount(96000);   // 0.5 s: 96000 - 1363.5 = 94636.5, rounded half away from zero
        expect_equals("plus min ACK delay - TA / 2", static_cast<int64_t>(2727 + 7490 + 1920 + 94637), late_ack_bound(b.header, s).count());
    });
    it("a payload burst adds f x (1 + k) - TA / 2 when that is positive, and the slower rate and the longer burst wait longer", [] {
        const Settings s = product_like();
        const AckCandidate b = burst(10, 0, 1004, 0);   // 64-QAM 5/6 at 28.3 ksym/s, 1000 user bytes in 3 codewords
        const float f = decode_ready(b.header, s.decode);
        expect_true("f is above c0 + c1 x 8 x length", f > 2737.5f + 0.0257f * 8 * 1004);
        const int64_t expected = 2727 + 7490 + 1920 + std::llround(static_cast<double>(2.0f * f - 1363.5f));
        expect_equals("TA + ACK + m + round(2 f - TA / 2)", expected, late_ack_bound(b.header, s).count());
        expect_true("the same burst at 7.08 ksym/s waits longer", late_ack_bound(burst(10, 2, 1004, 0).header, s) > late_ack_bound(b.header, s));
        expect_true("a longer burst waits longer", late_ack_bound(burst(10, 0, 4016, 0).header, s) > late_ack_bound(b.header, s));
        expect_true("rate index 3 (no payload rate) takes the slowest c2", decode_ready(burst(10, 3, 1004, 0).header, s.decode) ==
                                                                              decode_ready(burst(10, 2, 1004, 0).header, s.decode));
    });
    it("the streaming model counts the tail codeword only; an all-zero model gives the header-only bound for every burst", [] {
        Settings s = product_like();
        const AckCandidate b = burst(0, 2, 8000, 0);    // 16 codewords, the longest slow burst
        const float batch = decode_ready(b.header, s.decode);
        s.decode.streaming = true;
        expect_true("streaming is shorter than batch", decode_ready(b.header, s.decode) < batch / 8);
        s.decode = DecodeModel{};
        expect_equals("no decode model, k 0, m 0: TA + ACK", static_cast<int64_t>(2727 + 7490), late_ack_bound(b.header, s).count());
    });
    it("a huge finite model and an over-long length do not overflow: the decode term is limited", [] {
        Settings s = product_like();
        s.decode.c0 = 3e38f;
        s.decode.k = 3e38f;
        const int64_t bound = late_ack_bound(burst(0, 2, 65535, 0).header, s).count();
        expect_equals("TA + ACK + m + 2^40", static_cast<int64_t>(2727 + 7490 + 1920) + (static_cast<int64_t>(1) << 40), bound);
    });
    it("an ACK is late when it ends after the bound of its burst, and only then", [] {
        const Settings s = product_like();
        const AckCandidate b = burst(10, 1, 1004, int64_t{5000000000});
        const int64_t bound = late_ack_bound(b.header, s).count();
        expect_equals("late_after = bound - ACK duration", int64_t{5000000000} + bound - 7490, ack_timing(b, s).late_after.index());
        expect_true("an ACK that ends at the bound is not late", !ack_is_late(b, DeviceSample(int64_t{5000000000} + bound - 7490), s));
        expect_true("an ACK that ends one sample after the bound is late", ack_is_late(b, DeviceSample(int64_t{5000000000} + bound - 7489), s));
        expect_true("an ACK that starts at the bound is late", ack_is_late(b, DeviceSample(int64_t{5000000000} + bound), s));
        const int64_t ready = int64_t{5000000000} + std::llround(static_cast<double>(decode_ready(b.header, s.decode)));
        expect_true("an ACK at the receiver's own decode-ready time is not late", !ack_is_late(b, DeviceSample(ready), s));
    });
    it("the output latency of the stream (task 0098 C.3) moves the bound by exactly that many samples when the decode term dominates; a header-only burst gets it as its ACK delay", [] {
        Settings s = product_like();
        const AckCandidate b = burst(10, 1, 1004, 0);
        const int64_t before = late_ack_bound(b.header, s).count();
        s.decode.tx_output_latency = DeviceSampleCount(1600);
        expect_equals("bound + L", before + 1600, late_ack_bound(b.header, s).count());
        expect_true("an ACK that ends at the new bound is not late", !ack_is_late(b, DeviceSample(before + 1600 - 7490), s));
        Settings z = product_like();
        z.decode = DecodeModel{};
        z.decode.tx_output_latency = DeviceSampleCount(5000);
        const AckCandidate probe = burst(0, 2, 0, 0);
        expect_equals("header-only: TA + ACK + round(L - TA / 2) when L exceeds TA / 2", static_cast<int64_t>(2727 + 7490) + 3637, late_ack_bound(probe.header, z).count());   // 5000 - TA / 2 = 3636.5, rounded to 3637
    });
});
