// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// StageTimers and STAGE_BEGIN / STAGE_END (task 0076 item 3). Migrated to the test framework (task 0081 item B6; was a CHECK program).
#include "base/stage_timing.h"

#include <cstdint>

#include "test_framework.h"

using namespace test_framework;

#ifdef MODULE_STAGE_TIMING

using namespace modem;

namespace {

uint64_t g_now = 0;
uint64_t g_step = 1;
uint64_t fake_clock() {   // every read advances by g_step ns (test code: file-scope state of the suite)
    g_now += g_step;
    return g_now;
}

void start(StageTimers& t, uint64_t now, uint64_t step) {
    t.reset();
    g_now = now;
    g_step = step;
    t.set_clock(fake_clock);
}

}  // namespace

static TestSuite stage_timing_suite("StageTiming", [](Tester& it) {
    it("exclusive times add up to the call", [] {
        StageTimers t;
        start(t, 100, 10);
        t.start_call();                       // 110
        t.begin(StageId::REFINE);             // 120: OTHER += 10
        t.begin(StageId::HDR_EQ);             // 130: REFINE += 10
        t.end();                              // 140: HDR_EQ += 10
        t.end();                              // 150: REFINE += 10
        t.end_call();                         // 160: OTHER += 10
        expect_equals("OTHER", 20, t.ns(StageId::OTHER));
        expect_equals("REFINE", 20, t.ns(StageId::REFINE));
        expect_equals("HDR_EQ", 10, t.ns(StageId::HDR_EQ));
        expect_equals("sum", 50, t.sum_ns());
        expect_equals("call = sum", 50, t.call_ns());
        expect_equals("calls", 1, t.calls());
        expect_equals("entries REFINE", 1, t.entries(StageId::REFINE));
        expect_equals("entries HDR_EQ", 1, t.entries(StageId::HDR_EQ));
        expect_equals("entries SINR", 0, t.entries(StageId::SINR));
        expect_equals("overflow", 0, t.overflow());
    });
    it("end_call closes open stages", [] {
        StageTimers t;
        start(t, 0, 5);
        t.start_call();                       // 5
        t.begin(StageId::GRID_REG);           // 10
        t.begin(StageId::GRID_FFT);           // 15
        t.end_call();                         // 20 (an error return left both open)
        expect_equals("sum", 15, t.sum_ns());
        expect_equals("call", 15, t.call_ns());
        t.start_call();
        t.end_call();
        expect_equals("calls", 2, t.calls());
        expect_equals("sum = call", t.call_ns(), t.sum_ns());
    });
    it("without a clock or an open call nothing is recorded", [] {
        StageTimers t;
        t.reset();
        t.begin(StageId::REFINE);
        t.end();
        t.start_call();
        t.end_call();
        expect_equals("sum", 0, t.sum_ns());
        expect_equals("calls", 0, t.calls());
        g_now = 0;
        g_step = 1;
        t.set_clock(fake_clock);
        t.begin(StageId::REFINE);
        t.end();
        expect_equals("entries", 0, t.entries(StageId::REFINE));
        expect_equals("clock not read", 0, g_now);
        expect_true("COUNT", StageId::COUNT == static_cast<StageId>(STAGE_COUNT));
        for (int32_t i = 0; i < STAGE_COUNT; i++)
            expect_true("name of stage " + std::to_string(i), StageTimers::name(static_cast<StageId>(i))[0] != '\0');
    });
    it("a nesting deeper than the stack is counted", [] {
        StageTimers t;
        start(t, 0, 1);
        t.start_call();
        for (int32_t i = 0; i < STAGE_MAX_DEPTH + 2; i++)
            t.begin(StageId::REFINE);
        expect_true("overflow >= 2", t.overflow() >= 2);
        t.end_call();
        expect_equals("sum = call", t.call_ns(), t.sum_ns());
    });
    it("the macros accept a null timer (a Nullable<StageTimers>)", [] {
        Nullable<StageTimers> none;
        STAGE_BEGIN(none, StageId::REFINE);
        STAGE_END(none);
        StageTimers t;
        start(t, 0, 1);
        const Nullable<StageTimers> p = NonNull<StageTimers>(t);
        t.start_call();
        STAGE_BEGIN(p, StageId::SINR);
        STAGE_END(p);
        t.end_call();
        expect_equals("entries SINR", 1, t.entries(StageId::SINR));
    });
});

#else

static TestSuite stage_timing_suite("StageTiming", [](Tester& it) {
    it("product build: the macros are empty statements", [] {
        int unused = 0;
        STAGE_BEGIN(&unused, 1);
        STAGE_END(&unused);
        expect_equals("untouched", 0, unused);
    });
});

#endif
