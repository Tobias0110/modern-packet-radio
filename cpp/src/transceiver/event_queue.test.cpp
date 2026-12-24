// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// EventQueue (task 0096 C): the ordering rules of poll() and pop(), the full-critical-ring rule (requirement 12: counted, sticky, EVENTS_LOST first, never
// abort or block, the planted over-fill of a ring of 4 with 20 events), bulk drops, the eventfd (wait returns at once when pending, times out when not, no
// stale wake-up), and the two-thread test with two producer threads (the TSan build runs it: modem_tests --suite EventQueue).
#include "transceiver/event_queue.h"

#include <atomic>
#include <poll.h>
#include <string>
#include <thread>
#include <vector>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/span.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

// A critical event (ERROR) or a bulk event (STATUS) whose `value` carries the tag the test checks.
Event critical_event(Producer producer, int64_t sample, int64_t value) {
    Event e{};
    e.kind = EventKind::ERROR;
    e.producer = producer;
    e.sample = DeviceSample(sample);
    e.error.origin = producer;
    e.error.value = value;
    return e;
}

Event bulk_event(Producer producer, int64_t sample, int64_t value) {
    Event e{};
    e.kind = EventKind::STATUS;
    e.producer = producer;
    e.sample = DeviceSample(sample);
    e.status.value = value;
    return e;
}

int64_t tag_of(const Event& e) { return e.kind == EventKind::ERROR ? e.error.value : e.status.value; }

EventQueue make_queue(int32_t critical, int32_t bulk) {
    return assert_ok("EventQueue", EventQueue::create(EventQueueConfig{critical, bulk}));
}

bool readable(int32_t fd) {
    pollfd d;
    d.fd = fd;
    d.events = POLLIN;
    d.revents = 0;
    return ::poll(&d, 1, 0) == 1;
}

}  // namespace

static TestSuite event_queue_suite("EventQueue", [](Tester& it) {
    it("event.cpp: names and classes", [] {
        expect_equals("producer", std::string("TX_PATH"), std::string(producer_name(Producer::TX_PATH)));
        expect_equals("kind", std::string("EVENTS_LOST"), std::string(event_kind_name(EventKind::EVENTS_LOST)));
        expect_equals("status code", std::string("TX_QUEUE_FULL"), std::string(status_code_name(StatusCode::TX_QUEUE_FULL)));
        expect_true("EVENTS_LOST is critical", event_class(EventKind::EVENTS_LOST) == EventClass::CRITICAL);
        expect_true("SETTINGS_APPLIED is critical", event_class(EventKind::SETTINGS_APPLIED) == EventClass::CRITICAL);
        expect_true("ACK_SENT is critical", event_class(EventKind::ACK_SENT) == EventClass::CRITICAL);
        expect_true("EXCHANGE_DONE is critical", event_class(EventKind::EXCHANGE_DONE) == EventClass::CRITICAL);
        expect_equals("EXCHANGE_DONE name", std::string("EXCHANGE_DONE"), std::string(event_kind_name(EventKind::EXCHANGE_DONE)));
        expect_true("ERROR is critical", event_class(EventKind::ERROR) == EventClass::CRITICAL);
        expect_true("BURST_RECEIVED is bulk", event_class(EventKind::BURST_RECEIVED) == EventClass::BULK);
        expect_true("STATUS is bulk", event_class(EventKind::STATUS) == EventClass::BULK);
    });
    it("a capacity below 1 is refused; a new queue is empty and has an eventfd", [] {
        expect_true("critical 0", EventQueue::create(EventQueueConfig{0, 4}).is_error());
        expect_true("bulk 0", EventQueue::create(EventQueueConfig{4, 0}).is_error());
        EventQueue q = make_queue(4, 4);
        expect_true("a descriptor", q.wake_fd() >= 0);
        expect_equals("pending", 0, q.pending());
        Event out[4];
        expect_equals("poll of an empty queue", 0, q.poll(Span<Event>(out, 4)));
        Event one{};
        expect_true("pop of an empty ring", !q.pop(Producer::FACADE, one));
    });
    it("poll orders by sample, then producer, and keeps the post order within a ring", [] {
        EventQueue q = make_queue(8, 8);
        q.post(Producer::TX_PATH, critical_event(Producer::TX_PATH, 50, 1));
        q.post(Producer::RX_STAGE, bulk_event(Producer::RX_STAGE, 40, 2));
        q.post(Producer::RX_STAGE, critical_event(Producer::RX_STAGE, 50, 3));   // ties with TX_PATH's: the lower producer first
        q.post(Producer::DECODE_WORKER, bulk_event(Producer::DECODE_WORKER, 10, 4));
        q.post(Producer::RX_STAGE, bulk_event(Producer::RX_STAGE, 60, 5));
        q.post(Producer::FACADE, critical_event(Producer::FACADE, 60, 6));
        expect_equals("pending", 6, q.pending());
        Event out[16];
        const int32_t n = q.poll(Span<Event>(out, 16));
        expect_equals("poll count", 6, n);
        const int64_t expect_order[6] = {4, 2, 3, 1, 5, 6};
        for (int32_t i = 0; i < n && i < 6; i++)
            expect_equals("event " + std::to_string(i), expect_order[i], tag_of(out[i]));
        expect_equals("pending after", 0, q.pending());
        expect_equals("posted by RX_STAGE", 3, q.posted(Producer::RX_STAGE));
    });
    it("poll with a small output keeps the rest pending and the eventfd readable", [] {
        EventQueue q = make_queue(8, 8);
        for (int64_t i = 0; i < 5; i++)
            q.post(Producer::RX_STAGE, critical_event(Producer::RX_STAGE, i, i));
        Event out[2];
        expect_equals("first poll", 2, q.poll(Span<Event>(out, 2)));
        expect_equals("tags", 0, tag_of(out[0]));
        expect_equals("tags", 1, tag_of(out[1]));
        expect_true("readable with events left", readable(q.wake_fd()));
        expect_equals("second poll", 2, q.poll(Span<Event>(out, 2)));
        expect_equals("tag", 2, tag_of(out[0]));
        expect_equals("third poll", 1, q.poll(Span<Event>(out, 2)));
        expect_equals("tag", 4, tag_of(out[0]));
        expect_true("not readable when nothing is left", !readable(q.wake_fd()));
        expect_equals("a poll with no room delivers nothing", 0, q.poll(Span<Event>(out, 0)));
    });
    it("pop reads one producer's rings: older sample first, critical before bulk on a tie", [] {
        EventQueue q = make_queue(8, 8);
        q.post(Producer::TX_PATH, bulk_event(Producer::TX_PATH, 20, 1));
        q.post(Producer::TX_PATH, bulk_event(Producer::TX_PATH, 30, 2));
        q.post(Producer::TX_PATH, critical_event(Producer::TX_PATH, 20, 3));
        q.post(Producer::TX_PATH, critical_event(Producer::TX_PATH, 25, 4));
        Event e{};
        const int64_t expect_order[4] = {3, 1, 4, 2};
        for (int32_t i = 0; i < 4; i++) {
            expect_true("pop " + std::to_string(i), q.pop(Producer::TX_PATH, e));
            expect_equals("order " + std::to_string(i), expect_order[i], tag_of(e));
        }
        expect_true("empty", !q.pop(Producer::TX_PATH, e));
    });
    it("a full critical ring: 20 events into a ring of 4 give 4 events and an EVENTS_LOST of 16, and nothing aborts or blocks", [] {
        EventQueue q = make_queue(4, 4);
        for (int64_t i = 0; i < 20; i++)
            q.post(Producer::RX_STAGE, critical_event(Producer::RX_STAGE, 100 + i, i));
        expect_equals("critical_lost", 16, q.critical_lost(Producer::RX_STAGE));
        expect_equals("posted counts every post", 20, q.posted(Producer::RX_STAGE));
        expect_equals("pending: 4 events and the record", 5, q.pending());
        Event out[32];
        const int32_t n = q.poll(Span<Event>(out, 32));
        expect_equals("delivered", 5, n);
        expect_true("the loss record comes first", out[0].kind == EventKind::EVENTS_LOST);
        expect_true("it names the producer", out[0].producer == Producer::RX_STAGE && out[0].lost.lost == Producer::RX_STAGE);
        expect_equals("count", 16, out[0].lost.count);
        expect_equals("first lost sample", 104, out[0].lost.first.index());
        expect_equals("last lost sample", 119, out[0].lost.last.index());
        expect_equals("event.sample = first lost", 104, out[0].sample.index());
        for (int32_t i = 0; i < 4; i++)
            expect_equals("surviving event " + std::to_string(i), i, tag_of(out[1 + i]));
        expect_equals("the total is never reset", 16, q.critical_lost(Producer::RX_STAGE));
        expect_equals("nothing left", 0, q.poll(Span<Event>(out, 32)));
    });
    it("the loss record is sticky until delivered and a loss after a delivery starts a new record", [] {
        EventQueue q = make_queue(2, 2);
        for (int64_t i = 0; i < 5; i++)
            q.post(Producer::DECODE_WORKER, critical_event(Producer::DECODE_WORKER, 10 + i, i));   // 3 lost: samples 12, 13, 14
        Event out[8];
        expect_equals("a one-event poll delivers the record only", 1, q.poll(Span<Event>(out, 1)));
        expect_true("it is EVENTS_LOST", out[0].kind == EventKind::EVENTS_LOST);
        expect_equals("count", 3, out[0].lost.count);
        expect_equals("first", 12, out[0].lost.first.index());
        expect_equals("last", 14, out[0].lost.last.index());
        expect_equals("the two stored events are still there", 2, q.pending());
        expect_equals("they are delivered next", 2, q.poll(Span<Event>(out, 8)));
        // a second loss after the delivery
        for (int64_t i = 0; i < 4; i++)
            q.post(Producer::DECODE_WORKER, critical_event(Producer::DECODE_WORKER, 200 + i, 50 + i));   // 2 stored, 2 lost: 202, 203
        expect_equals("critical_lost total", 5, q.critical_lost(Producer::DECODE_WORKER));
        const int32_t n = q.poll(Span<Event>(out, 8));
        expect_equals("record plus 2 events", 3, n);
        expect_true("record first", out[0].kind == EventKind::EVENTS_LOST);
        expect_equals("new count", 2, out[0].lost.count);
        expect_equals("new first", 202, out[0].lost.first.index());
        expect_equals("new last", 203, out[0].lost.last.index());
        // a loss that grows while undelivered: counts add up
        for (int64_t i = 0; i < 4; i++)
            q.post(Producer::DECODE_WORKER, critical_event(Producer::DECODE_WORKER, 300 + i, i));   // 2 lost
        Event e{};
        expect_true("pop delivers the record first", q.pop(Producer::DECODE_WORKER, e) && e.kind == EventKind::EVENTS_LOST && e.lost.count == 2);
        expect_equals("first of the later record", 302, e.lost.first.index());
    });
    it("the records of two producers come first, in producer order, before every other event", [] {
        EventQueue q = make_queue(1, 4);
        q.post(Producer::TX_PATH, critical_event(Producer::TX_PATH, 5, 1));
        q.post(Producer::TX_PATH, critical_event(Producer::TX_PATH, 6, 2));   // lost
        q.post(Producer::RX_STAGE, critical_event(Producer::RX_STAGE, 1, 3));
        q.post(Producer::RX_STAGE, critical_event(Producer::RX_STAGE, 2, 4));   // lost
        Event out[8];
        expect_equals("count", 4, q.poll(Span<Event>(out, 8)));
        expect_true("RX_STAGE record", out[0].kind == EventKind::EVENTS_LOST && out[0].lost.lost == Producer::RX_STAGE);
        expect_true("TX_PATH record", out[1].kind == EventKind::EVENTS_LOST && out[1].lost.lost == Producer::TX_PATH);
        expect_equals("RX event", 3, tag_of(out[2]));
        expect_equals("TX event", 1, tag_of(out[3]));
    });
    it("a full bulk ring drops and counts the event, and critical events survive", [] {
        EventQueue q = make_queue(4, 2);
        for (int64_t i = 0; i < 5; i++)
            q.post(Producer::RX_STAGE, bulk_event(Producer::RX_STAGE, i, i));
        q.post(Producer::RX_STAGE, critical_event(Producer::RX_STAGE, 7, 99));
        expect_equals("bulk_dropped", 3, q.bulk_dropped(Producer::RX_STAGE));
        expect_equals("critical_lost", 0, q.critical_lost(Producer::RX_STAGE));
        Event out[8];
        expect_equals("delivered", 3, q.poll(Span<Event>(out, 8)));
        expect_equals("bulk 0", 0, tag_of(out[0]));
        expect_equals("bulk 1", 1, tag_of(out[1]));
        expect_equals("the critical event", 99, tag_of(out[2]));
        expect_true("a dropped bulk event leaves no EVENTS_LOST", out[0].kind != EventKind::EVENTS_LOST);
    });
    it("wait returns at once when an event is pending and times out when none is; no stale wake-up", [] {
        EventQueue q = make_queue(4, 4);
        ErrorOr<bool> empty = q.wait(20);
        expect_true("wait of an empty queue", !empty.is_error() && !empty.release_value());
        q.post(Producer::FACADE, bulk_event(Producer::FACADE, 1, 1));
        ErrorOr<bool> ready = q.wait(5000);
        expect_true("wait with an event pending", !ready.is_error() && ready.release_value());
        Event e{};
        expect_true("pop it", q.pop(Producer::FACADE, e));   // pop does not drain the eventfd: the signal is stale now
        ErrorOr<bool> stale = q.wait(20);
        expect_true("a stale signal does not wake the wait", !stale.is_error() && !stale.release_value());
        q.post(Producer::FACADE, critical_event(Producer::FACADE, 2, 2));
        Event out[2];
        expect_equals("poll", 1, q.poll(Span<Event>(out, 2)));
        ErrorOr<bool> after = q.wait(20);
        expect_true("after a poll the queue is quiet", !after.is_error() && !after.release_value());
        ErrorOr<bool> bad = q.wait(-1);
        expect_true("a negative time-out is an error", bad.is_error());
    });
    it("wait wakes when another thread posts", [] {
        EventQueue q = make_queue(4, 4);
        std::thread poster([&] {
            std::this_thread::sleep_for(std::chrono::milliseconds(30));
            q.post(Producer::SAMPLE_IO, critical_event(Producer::SAMPLE_IO, 1, 1));
        });
        ErrorOr<bool> woke = q.wait(10000);
        poster.join();
        expect_true("woken by the post", !woke.is_error() && woke.release_value());
    });
    it("a pending loss record counts as pending for the wait", [] {
        EventQueue q = make_queue(1, 1);
        q.post(Producer::TX_PATH, critical_event(Producer::TX_PATH, 1, 1));
        Event out[4];
        expect_equals("drain", 1, q.poll(Span<Event>(out, 4)));
        q.post(Producer::TX_PATH, critical_event(Producer::TX_PATH, 2, 2));   // stored
        q.post(Producer::TX_PATH, critical_event(Producer::TX_PATH, 3, 3));   // lost
        ErrorOr<bool> woke = q.wait(5000);
        expect_true("the wait returns at once with a record pending", !woke.is_error() && woke.release_value());
        expect_equals("poll", 2, q.poll(Span<Event>(out, 4)));
        expect_true("the record leads", out[0].kind == EventKind::EVENTS_LOST);
    });
    it("two producer threads, 20000 events each, polled by this thread: every event once, in order, with its content", [] {
        constexpr int64_t PER_PRODUCER = 20000;
        constexpr int64_t WINDOW = 40;   // the producer waits until the consumer is within this many events: nothing may be lost
        EventQueue q = make_queue(64, 64);
        std::atomic<int64_t> consumed[2];
        consumed[0].store(0);
        consumed[1].store(0);
        const Producer producers[2] = {Producer::RX_STAGE, Producer::TX_PATH};
        std::thread threads[2];
        for (int32_t t = 0; t < 2; t++) {
            threads[t] = std::thread([&q, &consumed, t, producers] {
                for (int64_t i = 0; i < PER_PRODUCER; i++) {
                    while (i - consumed[t].load(std::memory_order_acquire) >= WINDOW)
                        std::this_thread::yield();
                    // even: critical (ERROR), odd: bulk (STATUS); the tag is i, the sample 3 * i + t
                    if (i % 2 == 0)
                        q.post(producers[t], critical_event(producers[t], 3 * i + t, i));
                    else
                        q.post(producers[t], bulk_event(producers[t], 3 * i + t, i));
                }
            });
        }
        int64_t next[2] = {0, 0};
        int64_t wrong = 0;
        int64_t total = 0;
        std::vector<Event> out(16);
        while (total < 2 * PER_PRODUCER) {
            const int32_t n = q.poll(Span<Event>(out.data(), 16));
            if (n == 0) {
                ErrorOr<bool> w = q.wait(1000);
                if (w.is_error())
                    break;
                w.release_value();
                continue;
            }
            for (int32_t k = 0; k < n; k++) {
                const Event& e = out[static_cast<size_t>(k)];
                const int32_t t = e.producer == Producer::RX_STAGE ? 0 : 1;
                const int64_t i = tag_of(e);
                const bool kind_ok = (i % 2 == 0) == (e.kind == EventKind::ERROR) && (i % 2 == 1) == (e.kind == EventKind::STATUS);
                if (!kind_ok || i != next[t] || e.sample.index() != 3 * i + t)
                    wrong++;
                next[t]++;
                consumed[t].store(next[t], std::memory_order_release);
            }
            total += n;
        }
        threads[0].join();
        threads[1].join();
        expect_equals("events with wrong content, kind or order", 0, wrong);
        expect_equals("events of RX_STAGE", PER_PRODUCER, next[0]);
        expect_equals("events of TX_PATH", PER_PRODUCER, next[1]);
        expect_equals("nothing lost", 0, q.critical_lost(Producer::RX_STAGE) + q.critical_lost(Producer::TX_PATH));
        expect_equals("nothing dropped", 0, q.bulk_dropped(Producer::RX_STAGE) + q.bulk_dropped(Producer::TX_PATH));
    });
});
