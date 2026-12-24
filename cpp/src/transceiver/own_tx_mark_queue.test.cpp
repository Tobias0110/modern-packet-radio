// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// OwnTxMarkQueue (task 0097 D.3): full / empty / order / wrap-around and a two-thread run (the TSan build runs it: modem_tests --suite OwnTxMarkQueue).
#include "transceiver/own_tx_mark_queue.h"

#include <thread>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

OwnTxMark mark_of(int64_t n) { return OwnTxMark{DeviceSample(n * 11), DeviceSample(n * 11 + 5)}; }

bool is_mark_of(const OwnTxMark& m, int64_t n) { return m.from.index() == n * 11 && m.to.index() == n * 11 + 5; }

}  // namespace

static TestSuite own_tx_mark_queue_suite("OwnTxMarkQueue", [](Tester& it) {
    it("a capacity below 1 is refused", [] { expect_true("capacity 0", OwnTxMarkQueue::create(0).is_error()); });
    it("a full queue refuses the push and keeps what it has; pop returns FIFO and false when empty; wrap-around keeps the order", [] {
        OwnTxMarkQueue q = assert_ok("queue", OwnTxMarkQueue::create(2));
        OwnTxMark out{};
        expect_true("pop of an empty queue", !q.pop(out));
        expect_true("push 1", q.push(mark_of(1)));
        expect_true("push 2", q.push(mark_of(2)));
        expect_true("the third push is refused", !q.push(mark_of(3)));
        expect_equals("size", 2, q.size());
        expect_true("pop 1", q.pop(out) && is_mark_of(out, 1));
        for (int64_t n = 3; n < 40; n++) {
            expect_true("push", q.push(mark_of(n)));
            expect_true("pop", q.pop(out) && is_mark_of(out, n - 1));
        }
    });
    it("two threads: 20000 marks arrive once, in order, with their content", [] {
        constexpr int64_t ITEMS = 20000;
        OwnTxMarkQueue q = assert_ok("queue", OwnTxMarkQueue::create(8));
        std::thread producer([&] {
            for (int64_t n = 0; n < ITEMS; n++)
                while (!q.push(mark_of(n)))
                    std::this_thread::yield();
        });
        int64_t wrong = 0;
        for (int64_t n = 0; n < ITEMS; n++) {
            OwnTxMark out{};
            while (!q.pop(out))
                std::this_thread::yield();
            if (!is_mark_of(out, n))
                wrong++;
        }
        producer.join();
        expect_equals("marks with wrong content or order", 0, wrong);
    });
});
