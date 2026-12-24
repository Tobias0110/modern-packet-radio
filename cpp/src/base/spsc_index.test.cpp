// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SpscIndex (task 0096 A): create limits, full / empty, wrap-around, peek (begin without commit), the counts, and the two-thread test (a producer thread and
// the test thread as consumer, 20000 items, every item once, in order, with its content: a slot that became visible too early shows as a wrong value). The
// two-thread test is the one the TSan build runs (python3 cpp/build.py tsan, then modem_tests --suite SpscIndex).
#include "base/spsc_index.h"

#include <cstdint>
#include <thread>

#include "base/buffer.h"
#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static TestSuite spsc_index_suite("SpscIndex", [](Tester& it) {
    it("a capacity below 1 is refused and a new index is empty", [] {
        expect_true("capacity 0 refused", SpscIndex::create(0).is_error());
        expect_true("negative capacity refused", SpscIndex::create(-3).is_error());
        SpscIndex q = assert_ok("SpscIndex capacity 1", SpscIndex::create(1));
        expect_equals("capacity", 1, q.capacity());
        expect_equals("size", 0, q.size());
        expect_equals("begin_read of an empty index", -1, q.begin_read());
    });
    it("fills to the capacity, refuses the next write, and frees a slot per read", [] {
        SpscIndex q = assert_ok("SpscIndex capacity 3", SpscIndex::create(3));
        for (int32_t i = 0; i < 3; i++) {
            expect_equals("slot of write " + std::to_string(i), i, q.begin_write());
            q.commit_write();
        }
        expect_equals("full", -1, q.begin_write());
        expect_equals("size when full", 3, q.size());
        expect_equals("oldest slot", 0, q.begin_read());
        q.commit_read();
        expect_equals("size after one read", 2, q.size());
        expect_equals("the freed slot is the next to write", 0, q.begin_write());
        q.commit_write();
        expect_equals("full again", -1, q.begin_write());
        expect_equals("written", 4, q.written());
        expect_equals("taken", 1, q.taken());
    });
    it("slots wrap around in order and begin without commit changes nothing", [] {
        SpscIndex q = assert_ok("SpscIndex capacity 4", SpscIndex::create(4));
        for (int32_t round = 0; round < 10; round++) {
            for (int32_t k = 0; k < 3; k++) {
                const int32_t slot = q.begin_write();
                expect_equals("begin_write is idempotent", slot, q.begin_write());
                expect_equals("write slot", (round * 3 + k) % 4, slot);
                q.commit_write();
            }
            for (int32_t k = 0; k < 3; k++) {
                const int32_t slot = q.begin_read();
                expect_equals("peek is idempotent", slot, q.begin_read());
                expect_equals("read slot", (round * 3 + k) % 4, slot);
                q.commit_read();
            }
            expect_equals("empty again", -1, q.begin_read());
        }
    });
    it("two threads: 20000 items arrive once, in order, with their content", [] {
        constexpr int32_t CAPACITY = 16;
        constexpr int64_t ITEMS = 20000;
        SpscIndex q = assert_ok("SpscIndex capacity 16", SpscIndex::create(CAPACITY));
        Buffer<int64_t> slots = assert_ok("slots", Buffer<int64_t>::create(CAPACITY));
        std::thread producer([&] {
            for (int64_t i = 0; i < ITEMS; i++) {
                int32_t slot = q.begin_write();
                while (slot < 0) {
                    std::this_thread::yield();
                    slot = q.begin_write();
                }
                slots[slot] = i * 3 + 1;
                q.commit_write();
            }
        });
        int64_t wrong = 0;
        for (int64_t i = 0; i < ITEMS; i++) {
            int32_t slot = q.begin_read();
            while (slot < 0) {
                std::this_thread::yield();
                slot = q.begin_read();
            }
            if (slots[slot] != i * 3 + 1)
                wrong++;
            q.commit_read();
        }
        producer.join();
        expect_equals("items with wrong content or order", 0, wrong);
        expect_equals("written", ITEMS, q.written());
        expect_equals("taken", ITEMS, q.taken());
    });
});
