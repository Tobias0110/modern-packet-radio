// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// ResultSlots (task 0096 A.3): acquire / publish / view / release in one thread, a full pool (counted, never blocks), the sizes, and the two-thread test (a
// producer fills slots with a pattern, a consumer reads and releases them: every slot arrives whole); the TSan build runs it (modem_tests --suite ResultSlots).
#include "transceiver/result_slots.h"

#include <atomic>
#include <cstdint>
#include <thread>

#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static TestSuite result_slots_suite("ResultSlots", [](Tester& it) {
    it("the number of slots is checked", [] {
        expect_true("0 slots", ResultSlots::create(0).is_error());
        expect_true("too many slots", ResultSlots::create(RESULT_SLOTS_MAX + 1).is_error());
        expect_true("the largest pool", ResultSlots::create(RESULT_SLOTS_MAX).has_value());
    });
    it("acquire hands out each slot once, a full pool returns -1 and counts it, release frees a slot", [] {
        ResultSlots s = assert_ok("slots", ResultSlots::create(3));
        const int32_t a = s.acquire(), b = s.acquire(), c = s.acquire();
        expect_true("three different slots", a >= 0 && b >= 0 && c >= 0 && a != b && b != c && a != c);
        expect_equals("no free slot left", 0, s.free_slots());
        expect_equals("full pool", -1, s.acquire());
        expect_equals("one miss counted", 1, s.full());
        s.publish(b);
        s.release(b);
        expect_equals("one slot free again", 1, s.free_slots());
        expect_equals("the released slot is reused", b, s.acquire());
        expect_equals("full() counts misses only", 1, s.full());
    });
    it("the bytes of a published slot are what the producer wrote, up to MAX_USER_BYTES", [] {
        ResultSlots s = assert_ok("slots", ResultSlots::create(2));
        const int32_t slot = s.acquire();
        Span<uint8_t> w = s.writable(slot);
        expect_equals("writable size", MAX_USER_BYTES, w.size());
        for (int32_t i = 0; i < MAX_USER_BYTES; i++)
            w[i] = static_cast<uint8_t>(i * 7 + 1);
        s.publish(slot);
        const Span<const uint8_t> v = s.view(slot, MAX_USER_BYTES);
        bool same = true;
        for (int32_t i = 0; i < MAX_USER_BYTES; i++)
            same = same && v[i] == static_cast<uint8_t>(i * 7 + 1);
        expect_true("all bytes", same);
        expect_equals("view of n bytes", 10, s.view(slot, 10).size());
        s.release(slot);
    });
    it("a moved pool keeps its state", [] {
        ResultSlots s = assert_ok("slots", ResultSlots::create(2));
        const int32_t slot = s.acquire();
        s.publish(slot);
        ResultSlots t(std::move(s));
        expect_equals("one slot busy in the moved pool", 1, t.free_slots());
        t.release(slot);
        expect_equals("both free", 2, t.free_slots());
    });
    it("two threads: 20000 results arrive whole through 4 slots, a full pool never blocks the producer", [] {
        constexpr int32_t ITEMS = 20000;
        ResultSlots s = assert_ok("slots", ResultSlots::create(4));
        std::atomic<int32_t> posted_slot[ITEMS];   // the "event": the slot of item i, -1 = dropped
        std::atomic<int32_t> n_posted(0);
        for (int32_t i = 0; i < ITEMS; i++)
            posted_slot[i].store(-2);
        std::atomic<int32_t> bad(0), received(0);
        std::thread consumer([&] {
            int32_t next = 0;
            while (next < ITEMS) {
                if (n_posted.load(std::memory_order_acquire) <= next)
                    continue;
                const int32_t slot = posted_slot[next].load(std::memory_order_acquire);
                if (slot >= 0) {
                    const Span<const uint8_t> v = s.view(slot, 64);
                    for (int32_t k = 0; k < 64; k++)
                        if (v[k] != static_cast<uint8_t>(next + k))
                            bad.fetch_add(1);
                    s.release(slot);
                    received.fetch_add(1);
                }
                next++;
            }
        });
        int32_t dropped = 0;
        for (int32_t i = 0; i < ITEMS; i++) {
            const int32_t slot = s.acquire();
            if (slot >= 0) {
                Span<uint8_t> w = s.writable(slot);
                for (int32_t k = 0; k < 64; k++)
                    w[k] = static_cast<uint8_t>(i + k);
                s.publish(slot);
            } else {
                dropped++;
            }
            posted_slot[i].store(slot, std::memory_order_release);
            n_posted.store(i + 1, std::memory_order_release);
        }
        consumer.join();
        expect_equals("no torn or wrong slot", 0, bad.load());
        expect_equals("every non-dropped result received", ITEMS - dropped, received.load());
        expect_equals("the drops are the counted misses", dropped, s.full());
        expect_equals("all slots free at the end", 4, s.free_slots());
    });
});
