// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// AckRequestQueue (task 0096 A): full / empty / order / wrap-around and the two-thread test (20000 requests, content and order checked); the TSan build
// runs it (modem_tests --suite AckRequestQueue).
#include "transceiver/ack_request_queue.h"

#include <thread>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

AckRequest request_of(int64_t n) {
    AckRequest r{};
    r.candidate.burst_end = DeviceSample(n * 7);
    r.candidate.cw_ok = static_cast<uint16_t>(n & 0xFFFF);
    r.candidate.sinr_payload_db = static_cast<double>(n) * 0.5;
    r.ready = DeviceSample(n * 7 + 3);
    return r;
}

bool is_request_of(const AckRequest& r, int64_t n) {
    return r.candidate.burst_end.index() == n * 7 && r.candidate.cw_ok == static_cast<uint16_t>(n & 0xFFFF) &&
           r.candidate.sinr_payload_db == static_cast<double>(n) * 0.5 && r.ready.index() == n * 7 + 3;
}

}  // namespace

static TestSuite ack_request_queue_suite("AckRequestQueue", [](Tester& it) {
    it("a capacity below 1 is refused", [] { expect_true("capacity 0", AckRequestQueue::create(0).is_error()); });
    it("a full queue refuses the push and keeps what it has; pop returns FIFO and false when empty", [] {
        AckRequestQueue q = assert_ok("queue", AckRequestQueue::create(3));
        AckRequest out{};
        expect_true("pop of an empty queue", !q.pop(out));
        for (int64_t n = 1; n <= 3; n++)
            expect_true("push " + std::to_string(n), q.push(request_of(n)));
        expect_true("the fourth push is refused", !q.push(request_of(4)));
        expect_equals("size", 3, q.size());
        for (int64_t n = 1; n <= 3; n++) {
            expect_true("pop " + std::to_string(n), q.pop(out));
            expect_true("content of " + std::to_string(n), is_request_of(out, n));
        }
        expect_true("empty again", !q.pop(out));
    });
    it("wrap-around keeps the order", [] {
        AckRequestQueue q = assert_ok("queue", AckRequestQueue::create(2));
        AckRequest out{};
        for (int64_t n = 0; n < 50; n++) {
            expect_true("push", q.push(request_of(n)));
            expect_true("pop", q.pop(out));
            expect_true("content " + std::to_string(n), is_request_of(out, n));
        }
    });
    it("two threads: 20000 requests arrive once, in order, with their content", [] {
        constexpr int64_t ITEMS = 20000;
        AckRequestQueue q = assert_ok("queue", AckRequestQueue::create(8));
        std::thread producer([&] {
            for (int64_t n = 0; n < ITEMS; n++)
                while (!q.push(request_of(n)))
                    std::this_thread::yield();
        });
        int64_t wrong = 0;
        for (int64_t n = 0; n < ITEMS; n++) {
            AckRequest out{};
            while (!q.pop(out))
                std::this_thread::yield();
            if (!is_request_of(out, n))
                wrong++;
        }
        producer.join();
        expect_equals("requests with wrong content or order", 0, wrong);
        expect_equals("size", 0, q.size());
    });
});
