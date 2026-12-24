// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/burst_queue.h"

#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

int32_t push(BurstQueue& q, bool* dropped = nullptr) {
    bool d = false;
    const int32_t slot = q.begin_push(d);
    q.commit_push(slot);
    if (dropped != nullptr)
        *dropped = d;
    return slot;
}

}  // namespace

static TestSuite burst_queue_suite("BurstQueue", [](Tester& it) {
    it("a queue needs 1 to BURST_QUEUE_MAX_WAITING waiting slots and starts empty", [] {
        expect_true("0 waiting slots are rejected", BurstQueue::create(0).is_error());
        expect_true("more than BURST_QUEUE_MAX_WAITING waiting slots are rejected", BurstQueue::create(BURST_QUEUE_MAX_WAITING + 1).is_error());
        BurstQueue q = assert_ok("BurstQueue with 1 waiting slot", BurstQueue::create(1));
        expect_equals("slots: one in decode plus one waiting", 2, q.slots());
        expect_equals("no burst waiting in a new queue", 0, q.waiting());
        expect_equals("take() of an empty queue returns -1", -1, q.take());
    });
    it("a burst that arrives while the worker is idle waits and is then taken without a drop", [] {
        // a burst that arrives while the worker is idle: it waits one call, then the worker gets it
        BurstQueue q = assert_ok("BurstQueue with 1 waiting slot", BurstQueue::create(1));
        bool dropped = true;
        const int32_t s = push(q, &dropped);
        expect_true("a push into an empty queue drops nothing", !dropped);
        expect_equals("q.waiting()", 1, q.waiting());
        expect_equals("q.take()", s, q.take());
        expect_equals("q.waiting()", 0, q.waiting());
        q.release(s);
        expect_equals("q.take()", -1, q.take());
        expect_equals("no burst dropped", 0, q.dropped());
    });
    it("a full queue drops the oldest waiting burst and never the one in decode", [] {
        // W = 1: decoding + one waiting; a third burst replaces the waiting one, the burst in decode stays
        BurstQueue q = assert_ok("BurstQueue with 1 waiting slot", BurstQueue::create(1));
        const int32_t a = push(q);
        const int32_t in_decode = q.take();
        expect_equals("take() returns the first burst", a, in_decode);
        const int32_t b = push(q);
        expect_true("the waiting burst is not the one in decode", b != a);
        expect_equals("q.waiting()", 1, q.waiting());
        bool dropped = false;
        const int32_t c = q.begin_push(dropped);   // the queue is full: b is dropped, its slot is the target
        expect_true("the push into the full queue drops a burst", dropped);
        expect_equals("the dropped burst's slot is reused", b, c);
        expect_true("the slot in decode is never the target", c != a);                              // never the slot in decode
        q.commit_push(c);
        expect_equals("one burst dropped", 1, q.dropped());
        expect_equals("q.waiting()", 1, q.waiting());
        q.release(a);
        expect_equals("q.take()", c, q.take());
        expect_equals("sequence number of the third burst", 2, q.sequence(c));                 // bursts 0 (decoded), 1 (dropped), 2
        q.release(c);
        expect_equals("bursts pushed", 3, q.pushed());
        expect_equals("bursts taken", 2, q.taken());
    });
    it("bursts are taken in arrival order and the drops hit the oldest waiting ones", [] {
        // W = 3: the oldest waiting goes first, the order of the rest is kept, the decoding slot is never the victim
        BurstQueue q = assert_ok("BurstQueue with 3 waiting slots", BurstQueue::create(3));
        expect_equals("slots: one in decode plus three waiting", 4, q.slots());
        const int32_t s0 = push(q);
        expect_equals("q.take()", s0, q.take());                     // burst 0 in decode
        int32_t s[5];
        for (int32_t i = 1; i <= 3; i++)
            s[i] = push(q);                         // bursts 1, 2, 3 wait: full
        expect_equals("q.waiting()", 3, q.waiting());
        bool dropped = false;
        s[4] = q.begin_push(dropped);               // burst 4: burst 1 (the oldest waiting) is dropped
        expect_true("burst 4 drops a burst", dropped);
        expect_equals("burst 4 reuses the slot of burst 1", s[1], s[4]);
        q.commit_push(s[4]);
        s[1] = -1;
        bool dropped2 = false;
        const int32_t s5 = q.begin_push(dropped2);  // burst 5: burst 2 is dropped
        expect_true("burst 5 drops a burst", dropped2);
        expect_equals("burst 5 reuses the slot of burst 2", s[2], s5);
        q.commit_push(s5);
        expect_equals("two bursts dropped", 2, q.dropped());
        q.release(s0);
        expect_equals("q.take()", s[3], q.take());                   // 3, 4, 5 in this order
        expect_equals("sequence number of burst 3", 3, q.sequence(s[3]));
        q.release(s[3]);
        expect_equals("q.take()", s[4], q.take());
        expect_equals("sequence number of burst 4", 4, q.sequence(s[4]));
        q.release(s[4]);
        expect_equals("q.take()", s5, q.take());
        expect_equals("sequence number of burst 5", 5, q.sequence(s5));
        q.release(s5);
        expect_equals("q.take()", -1, q.take());
    });
    it("a burst being filled is invisible to the consumer until it is committed", [] {
        // a burst being filled is not visible to the consumer; the worker finishing during the fill leaves it idle until the commit
        BurstQueue q = assert_ok("BurstQueue with 1 waiting slot", BurstQueue::create(1));
        const int32_t a = push(q);
        expect_equals("q.take()", a, q.take());
        const int32_t b = push(q);
        bool dropped = false;
        const int32_t c = q.begin_push(dropped);    // drops b, c being filled
        expect_true("the push drops burst b", dropped);
        expect_equals("the slot of b is the fill target", b, c);
        q.release(a);                               // the worker finishes while the producer copies
        expect_equals("nothing is waiting while c is being filled", 0, q.waiting());
        expect_equals("take() returns -1 while c is being filled", -1, q.take());
        q.commit_push(c);
        expect_equals("q.take()", c, q.take());
        q.release(c);
    });
    it("a long random run keeps the sequence numbers increasing and the counters consistent", [] {
        // long random run against a simple model: sequence numbers of taken bursts strictly increase, nothing is lost without being counted
        for (int32_t w = 1; w <= BURST_QUEUE_MAX_WAITING; w++) {
            BurstQueue q = assert_ok("BurstQueue with w waiting slots", BurstQueue::create(w));
            uint32_t rng = 12345u + static_cast<uint32_t>(w);
            int32_t decoding = -1;
            int64_t last_seq = -1, n_taken = 0;
            for (int32_t step = 0; step < 20000; step++) {
                rng = rng * 1664525u + 1013904223u;
                const uint32_t r = (rng >> 16) % 3;
                if (r == 0) {
                    const int32_t slot = push(q);
                    expect_true("a push never targets the slot in decode", slot != decoding);
                } else if (r == 1 && decoding < 0) {
                    decoding = q.take();
                    if (decoding >= 0) {
                        expect_true("sequence numbers of taken bursts strictly increase", q.sequence(decoding) > last_seq);
                        last_seq = q.sequence(decoding);
                        n_taken++;
                    }
                } else if (r == 2 && decoding >= 0) {
                    q.release(decoding);
                    decoding = -1;
                }
                expect_true("the waiting count stays within 0 and w", q.waiting() >= 0 && q.waiting() <= w);
                expect_equals("every pushed burst is taken, dropped or waiting", q.taken() + q.dropped() + q.waiting(), q.pushed());
            }
            expect_equals("taken count equals the takes seen", n_taken, q.taken());
            expect_true("the random run drops some bursts", q.dropped() > 0);
        }
    });
});
