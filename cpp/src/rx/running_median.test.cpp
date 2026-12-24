// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/running_median.h"

#include <algorithm>

#include "base/buffer.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

float next_value(uint32_t& s) {
    s = s * 1664525u + 1013904223u;
    // a few repeated values so that ties are exercised
    return static_cast<float>((s >> 8) % 37) * 0.25f - 3.0f;
}

// brute force: sort the window v[k - h .. k + h] with the nearest-edge rule
float brute(const Buffer<float>& v, int32_t n, int32_t h, int32_t k) {
    float w[64];
    int32_t m = 0;
    for (int32_t i = k - h; i <= k + h; i++)
        w[m++] = v[i < 0 ? 0 : (i > n - 1 ? n - 1 : i)];
    std::sort(w, w + m);
    return w[h];
}

void check_length(int32_t h, int32_t n, uint32_t seed) {
    RunningMedian rm = assert_ok("RunningMedian of half length h", RunningMedian::create(h));
    Buffer<float> v = assert_ok("Buffer of n values", Buffer<float>::create(n));
    uint32_t s = seed;
    for (int32_t i = 0; i < n; i++)
        v[i] = next_value(s);
    int32_t produced = 0;
    for (int32_t i = 0; i < n; i++) {
        float m;
        if (rm.push(v[i], m)) {
            expect_true("m == brute(v, n, h, produced)", m == brute(v, n, h, produced));
            produced++;
        }
    }
    expect_equals("outputs produced while pushing", n >= h + 1 ? n - h : 0, produced);
    expect_equals("outputs still pending after the pushes", n < h ? n : h, rm.pending());
    while (rm.pending() > 0) {
        expect_true("rm.finish_one() == brute(v, n, h, produced)", rm.finish_one() == brute(v, n, h, produced));
        produced++;
    }
    expect_equals("outputs after finishing equal the inputs", n, produced);
}

}  // namespace

static TestSuite running_median_suite("RunningMedian", [](Tester& it) {
    it("the running median equals the sorted-window median with the nearest-edge rule", [] {
        const int32_t halves[] = {1, 3, 5, 31};
        for (int32_t h : halves)
            for (int32_t n : {1, 2, h, h + 1, 2 * h + 1, 2 * h + 2, 3 * h + 5, 300})
                check_length(h, n, 7u + static_cast<uint32_t>(n));
        check_length(31, 1000, 99);
    });
    it("a half length of 0 or 5000 is refused and reset forgets the history", [] {
        expect_true("RunningMedian::create(0).is_error()", RunningMedian::create(0).is_error());
        expect_true("RunningMedian::create(5000).is_error()", RunningMedian::create(5000).is_error());
        RunningMedian rm = assert_ok("RunningMedian of half length 2", RunningMedian::create(2));
        float m;
        for (int32_t i = 0; i < 10; i++)
            (void)rm.push(static_cast<float>(i), m);
        rm.reset();
        expect_equals("rm.count()", 0, rm.count());
        for (int32_t i = 0; i < 2; i++)
            expect_true("!rm.push(1.0f, m)", !rm.push(1.0f, m));
        expect_true("rm.push(5.0f, m)", rm.push(5.0f, m));
        expect_true("m == 1.0f", m == 1.0f);
    });
});
