// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// DecodeQueue (task 0096 A.2): the slot protocol through the class (push, take, job, samples, release; a full queue drops the OLDEST waiting burst; the burst in
// decode is never dropped), the blocking wait (time-out, wake by a commit, wake by close), and the two-thread test (a producer copies bursts of a pattern
// into slots, a consumer thread waits, takes, checks the samples and the job and releases): the TSan build runs it (modem_tests --suite DecodeQueue).
#include "transceiver/decode_queue.h"

#include <atomic>
#include <chrono>
#include <complex>
#include <cstdint>
#include <thread>

#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

DecodeQueue make_queue(int32_t waiting) { return assert_ok("queue", DecodeQueue::create(DecodeQueueConfig{waiting, 8192})); }

// pushes a burst of n samples whose value is (tag, i); returns whether a waiting burst was dropped
bool push(DecodeQueue& q, int64_t tag, int64_t n) {
    bool dropped = false;
    const int32_t slot = q.begin_push(dropped);
    Span<Cf> s = q.slot_samples(slot);
    for (int64_t i = 0; i < n; i++)
        s[i] = Cf(static_cast<float>(tag), static_cast<float>(i));
    DecodeJob job{};
    job.first = tag * 100;
    job.count = n;
    job.ready = DeviceSample(tag * 1000);
    job.pushed_stamp = static_cast<uint64_t>(tag);
    q.commit_push(slot, job);
    return dropped;
}

bool burst_is(const DecodeQueue& q, int32_t slot, int64_t tag, int64_t n) {
    const DecodeJob& j = q.job(slot);
    if (j.first != tag * 100 || j.count != n || j.ready.index() != tag * 1000 || j.pushed_stamp != static_cast<uint64_t>(tag))
        return false;
    const Span<const Cf> s = q.samples(slot);
    if (s.size() != n)
        return false;
    for (int64_t i = 0; i < n; i++)
        if (s[i] != Cf(static_cast<float>(tag), static_cast<float>(i)))
            return false;
    return true;
}

}  // namespace

static TestSuite decode_queue_suite("DecodeQueue", [](Tester& it) {
    it("the configuration is checked", [] {
        expect_true("slots below 4096 samples", DecodeQueue::create(DecodeQueueConfig{2, 100}).is_error());
        expect_true("waiting capacity 0", DecodeQueue::create(DecodeQueueConfig{0, 8192}).is_error());
        expect_true("waiting capacity above the BurstQueue's", DecodeQueue::create(DecodeQueueConfig{BURST_QUEUE_MAX_WAITING + 1, 8192}).is_error());
    });
    it("push, take, job, samples, release: bursts leave in order with their samples and job", [] {
        DecodeQueue q = make_queue(2);
        expect_equals("nothing to take", -1, q.take());
        expect_true("no drop", !push(q, 1, 300));
        expect_true("no drop", !push(q, 2, 500));
        expect_equals("two waiting", 2, q.waiting());
        const int32_t a = q.take();
        expect_true("first burst", a >= 0 && burst_is(q, a, 1, 300));
        q.release(a);
        const int32_t b = q.take();
        expect_true("second burst", b >= 0 && burst_is(q, b, 2, 500));
        q.release(b);
        expect_equals("pushed", 2, q.pushed());
        expect_equals("dropped", 0, q.dropped());
    });
    it("a full queue drops the oldest waiting burst, never the one in decode", [] {
        DecodeQueue q = make_queue(1);   // one waiting + one in decode
        push(q, 1, 100);
        const int32_t decoding = q.take();   // burst 1 is in decode
        expect_true("burst 1 in decode", burst_is(q, decoding, 1, 100));
        expect_true("burst 2 waits, no drop", !push(q, 2, 100));
        expect_true("burst 3 replaces the waiting burst 2", push(q, 3, 100));
        expect_true("the burst in decode is intact", burst_is(q, decoding, 1, 100));
        q.release(decoding);
        const int32_t next = q.take();
        expect_true("burst 3 is next, burst 2 is gone", next >= 0 && burst_is(q, next, 3, 100));
        q.release(next);
        expect_equals("one drop counted", 1, q.dropped());
    });
    it("wait_for_work: a time-out returns false, work present returns true at once, close wakes a waiter", [] {
        DecodeQueue q = make_queue(2);
        expect_true("0 ms: no wait, nothing waiting", !q.wait_for_work(0));
        const auto t0 = std::chrono::steady_clock::now();
        expect_true("time-out with nothing waiting", !q.wait_for_work(60));
        const double waited = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        expect_true("the wait lasted about the time-out", waited >= 0.05 && waited < 2.0);
        push(q, 1, 10);
        expect_true("work waiting", q.wait_for_work(1000));
        const int32_t slot = q.take();
        q.release(slot);
        std::atomic<int32_t> woke(0);
        std::thread waiter([&] {
            const bool work = q.wait_for_work(10000);
            woke.store(work ? 1 : 2);
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        expect_true("not closed yet", !q.closed());
        q.close();
        waiter.join();
        expect_equals("the waiter woke without work", 2, woke.load());
        expect_true("closed", q.closed());
        expect_true("a closed queue does not block", !q.wait_for_work(5000));
    });
    it("two threads: 3000 bursts through 2 waiting slots arrive whole and in order (a slow consumer makes the producer drop the oldest)", [] {
        constexpr int64_t BURSTS = 3000;
        DecodeQueue q = make_queue(2);
        std::atomic<int64_t> bad(0), taken(0), last_tag(0);
        std::atomic<bool> finished(false);
        std::thread consumer([&] {
            for (;;) {
                q.wait_for_work(20);
                const bool closing = q.closed();
                for (;;) {
                    const int32_t slot = q.take();
                    if (slot < 0)
                        break;
                    const int64_t tag = static_cast<int64_t>(q.job(slot).pushed_stamp);
                    if (!burst_is(q, slot, tag, 50 + tag % 100) || tag <= last_tag.load())
                        bad.fetch_add(1);
                    last_tag.store(tag);
                    taken.fetch_add(1);
                    if (tag % 7 == 0)
                        std::this_thread::yield();
                    q.release(slot);
                }
                if (closing)
                    break;
            }
            finished.store(true);
        });
        for (int64_t tag = 1; tag <= BURSTS; tag++)
            push(q, tag, 50 + tag % 100);
        q.close();
        consumer.join();
        expect_equals("no torn or out-of-order burst", 0, bad.load());
        expect_equals("every burst is taken or counted dropped", BURSTS, taken.load() + q.dropped());
        expect_equals("pushed", BURSTS, q.pushed());
        expect_true("the consumer saw the close", finished.load());
    });
});
