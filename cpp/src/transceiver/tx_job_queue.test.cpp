// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// TxJobQueue (task 0096 A): full / empty / order / wrap-around and the two-thread test (20000 jobs of about 8 KB, every byte of the content checked); the TSan
// build runs it (modem_tests --suite TxJobQueue).
#include "transceiver/tx_job_queue.h"

#include <thread>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

TxJob job_of(int64_t n) {
    TxJob j{};
    j.has_payload = true;
    j.n_user = static_cast<int32_t>(n % MAX_USER_BYTES);
    j.start = DeviceSample(n * 11);
    j.id = n;
    for (int32_t k = 0; k < MAX_USER_BYTES; k++)
        j.user[k] = static_cast<uint8_t>(n + k);
    return j;
}

bool is_job_of(const TxJob& j, int64_t n) {
    if (j.id != n || j.start.index() != n * 11 || j.n_user != static_cast<int32_t>(n % MAX_USER_BYTES) || !j.has_payload)
        return false;
    for (int32_t k = 0; k < MAX_USER_BYTES; k++)
        if (j.user[k] != static_cast<uint8_t>(n + k))
            return false;
    return true;
}

}  // namespace

static TestSuite tx_job_queue_suite("TxJobQueue", [](Tester& it) {
    it("a capacity below 1 is refused", [] { expect_true("capacity 0", TxJobQueue::create(0).is_error()); });
    it("a full queue refuses the push and keeps what it has; pop returns FIFO and false when empty", [] {
        TxJobQueue q = assert_ok("queue", TxJobQueue::create(2));
        TxJob out{};
        expect_true("pop of an empty queue", !q.pop(out));
        expect_true("push 1", q.push(job_of(1)));
        expect_true("push 2", q.push(job_of(2)));
        expect_true("the third push is refused", !q.push(job_of(3)));
        expect_equals("size", 2, q.size());
        expect_true("pop 1", q.pop(out));
        expect_true("content 1", is_job_of(out, 1));
        expect_true("a push after a pop fits", q.push(job_of(4)));
        expect_true("pop 2", q.pop(out));
        expect_true("content 2", is_job_of(out, 2));
        expect_true("pop 4", q.pop(out));
        expect_true("content 4", is_job_of(out, 4));
        expect_true("empty", !q.pop(out));
    });
    it("peek copies the oldest job without taking it; discard_front takes it (task 0097 D.2)", [] {
        TxJobQueue q = assert_ok("queue", TxJobQueue::create(2));
        TxJob out{};
        expect_true("peek of an empty queue", !q.peek(out));
        q.discard_front();   // empty: nothing happens
        expect_true("push 1", q.push(job_of(1)));
        expect_true("push 2", q.push(job_of(2)));
        expect_true("peek", q.peek(out) && is_job_of(out, 1));
        expect_true("peek again: the same job", q.peek(out) && is_job_of(out, 1));
        expect_equals("nothing was taken", 2, q.size());
        q.discard_front();
        expect_true("peek: the next one", q.peek(out) && is_job_of(out, 2));
        expect_true("pop takes it", q.pop(out) && is_job_of(out, 2));
        expect_true("empty", !q.peek(out));
    });
    it("two threads: 20000 jobs arrive once, in order, with their content", [] {
        constexpr int64_t ITEMS = 20000;
        TxJobQueue q = assert_ok("queue", TxJobQueue::create(4));
        std::thread producer([&] {
            for (int64_t n = 0; n < ITEMS; n++) {
                const TxJob j = job_of(n);
                while (!q.push(j))
                    std::this_thread::yield();
            }
        });
        int64_t wrong = 0;
        TxJob out{};
        for (int64_t n = 0; n < ITEMS; n++) {
            while (!q.pop(out))
                std::this_thread::yield();
            if (!is_job_of(out, n))
                wrong++;
        }
        producer.join();
        expect_equals("jobs with wrong content or order", 0, wrong);
    });
});
