// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/event_queue.h"

#include <cerrno>
#include <chrono>
#include <poll.h>
#include <sys/eventfd.h>
#include <unistd.h>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"

namespace modem {

// ---- EventProducerRings

ErrorOr<EventProducerRings> EventProducerRings::create(const EventQueueConfig& config) {
    SpscIndex critical_index = TRY(SpscIndex::create(config.critical_capacity));
    Buffer<Event> critical = TRY(Buffer<Event>::create(config.critical_capacity));
    SpscIndex bulk_index = TRY(SpscIndex::create(config.bulk_capacity));
    Buffer<Event> bulk = TRY(Buffer<Event>::create(config.bulk_capacity));
    return EventProducerRings(std::move(critical_index), std::move(critical), std::move(bulk_index), std::move(bulk));
}

EventProducerRings::EventProducerRings(SpscIndex&& critical_index, Buffer<Event>&& critical, SpscIndex&& bulk_index, Buffer<Event>&& bulk)
    : m_critical_index(std::move(critical_index)),
      m_critical(std::move(critical)),
      m_bulk_index(std::move(bulk_index)),
      m_bulk(std::move(bulk)),
      m_posted(0),
      m_bulk_dropped(0),
      m_critical_lost(0),
      m_loss_first(0),
      m_loss_last(0),
      m_lost_delivered(0) {}

EventProducerRings::EventProducerRings(EventProducerRings&& other)
    : m_critical_index(std::move(other.m_critical_index)),
      m_critical(std::move(other.m_critical)),
      m_bulk_index(std::move(other.m_bulk_index)),
      m_bulk(std::move(other.m_bulk)),
      m_posted(other.m_posted.load(std::memory_order_relaxed)),
      m_bulk_dropped(other.m_bulk_dropped.load(std::memory_order_relaxed)),
      m_critical_lost(other.m_critical_lost.load(std::memory_order_relaxed)),
      m_loss_first(other.m_loss_first.load(std::memory_order_relaxed)),
      m_loss_last(other.m_loss_last.load(std::memory_order_relaxed)),
      m_lost_delivered(other.m_lost_delivered.load(std::memory_order_relaxed)) {}

// ---- EventQueue

ErrorOr<EventQueue> EventQueue::create(const EventQueueConfig& config) {
    EventProducerRings rx_stage = TRY(EventProducerRings::create(config));
    EventProducerRings decode_worker = TRY(EventProducerRings::create(config));
    EventProducerRings tx_path = TRY(EventProducerRings::create(config));
    EventProducerRings sample_io = TRY(EventProducerRings::create(config));
    EventProducerRings facade = TRY(EventProducerRings::create(config));
    const int fd = eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
    if (fd < 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("EventQueue: eventfd failed, errno %d", errno)};
    return EventQueue(std::move(rx_stage), std::move(decode_worker), std::move(tx_path), std::move(sample_io), std::move(facade), static_cast<int32_t>(fd));
}

EventQueue::EventQueue(EventProducerRings&& rx_stage, EventProducerRings&& decode_worker, EventProducerRings&& tx_path, EventProducerRings&& sample_io,
                       EventProducerRings&& facade, int32_t wake_fd)
    : m_rings{std::move(rx_stage), std::move(decode_worker), std::move(tx_path), std::move(sample_io), std::move(facade)}, m_wake_fd(wake_fd) {}

EventQueue::EventQueue(EventQueue&& other)
    : m_rings{std::move(other.m_rings[0]), std::move(other.m_rings[1]), std::move(other.m_rings[2]), std::move(other.m_rings[3]), std::move(other.m_rings[4])},
      m_wake_fd(other.m_wake_fd) {
    other.m_wake_fd = -1;
}

EventQueue::~EventQueue() {
    if (m_wake_fd >= 0)
        close(static_cast<int>(m_wake_fd));
}

EventProducerRings& EventQueue::rings(Producer producer) {
    const int32_t index = static_cast<int32_t>(producer);
    if (index < 0 || index >= PRODUCER_COUNT)
        fatal("EventQueue: producer out of range");
    return m_rings[index];
}

const EventProducerRings& EventQueue::rings(Producer producer) const {
    const int32_t index = static_cast<int32_t>(producer);
    if (index < 0 || index >= PRODUCER_COUNT)
        fatal("EventQueue: producer out of range");
    return m_rings[index];
}

void EventQueue::signal() {
    const uint64_t one = 1;
    const ssize_t written = ::write(static_cast<int>(m_wake_fd), &one, sizeof(one));   // EAGAIN (counter full) means it is readable already
    (void)written;
}

void EventQueue::drain() {
    uint64_t counter = 0;
    const ssize_t got = ::read(static_cast<int>(m_wake_fd), &counter, sizeof(counter));   // EAGAIN: nothing to drain
    (void)got;
}

// ---- producer side

void EventQueue::post(Producer producer, const Event& event) {
    EventProducerRings& r = rings(producer);
    r.m_posted.store(r.m_posted.load(std::memory_order_relaxed) + 1, std::memory_order_relaxed);
    if (event_class(event.kind) == EventClass::CRITICAL) {
        const int32_t slot = r.m_critical_index.begin_write();
        if (slot >= 0) {
            r.m_critical[slot] = event;
            r.m_critical_index.commit_write();
        } else {
            // the sticky loss record: a new record starts when the last one was delivered; the count is published last, after first and last
            const uint64_t total = r.m_critical_lost.load(std::memory_order_relaxed);
            if (total == r.m_lost_delivered.load(std::memory_order_acquire))
                r.m_loss_first.store(event.sample.index(), std::memory_order_relaxed);
            r.m_loss_last.store(event.sample.index(), std::memory_order_relaxed);
            r.m_critical_lost.store(total + 1, std::memory_order_release);
        }
    } else {
        const int32_t slot = r.m_bulk_index.begin_write();
        if (slot >= 0) {
            r.m_bulk[slot] = event;
            r.m_bulk_index.commit_write();
        } else {
            r.m_bulk_dropped.store(r.m_bulk_dropped.load(std::memory_order_relaxed) + 1, std::memory_order_relaxed);
        }
    }
    signal();
}

// ---- consumer side

bool EventQueue::lost_pending(Producer producer) const {
    const EventProducerRings& r = rings(producer);
    return r.m_critical_lost.load(std::memory_order_acquire) != r.m_lost_delivered.load(std::memory_order_acquire);
}

void EventQueue::make_lost_event(Producer producer, Event& out) {
    EventProducerRings& r = rings(producer);
    uint64_t total = 0;
    int64_t first = 0;
    int64_t last = 0;
    for (;;) {   // the record is read whole: the count is published after first and last
        total = r.m_critical_lost.load(std::memory_order_acquire);
        first = r.m_loss_first.load(std::memory_order_relaxed);
        last = r.m_loss_last.load(std::memory_order_relaxed);
        if (r.m_critical_lost.load(std::memory_order_acquire) == total)
            break;
    }
    const uint64_t delivered = r.m_lost_delivered.load(std::memory_order_relaxed);
    out = Event{};
    out.kind = EventKind::EVENTS_LOST;
    out.producer = producer;
    out.sample = DeviceSample(first);
    out.lost.lost = producer;
    out.lost.count = total - delivered;
    out.lost.first = DeviceSample(first);
    out.lost.last = DeviceSample(last);
    r.m_lost_delivered.store(total, std::memory_order_release);
}

int32_t EventQueue::next_head(Producer producer, int64_t& sample) const {
    const EventProducerRings& r = rings(producer);
    const int32_t critical = r.m_critical_index.begin_read();
    const int32_t bulk = r.m_bulk_index.begin_read();
    if (critical < 0 && bulk < 0)
        return 0;
    if (bulk < 0) {
        sample = r.m_critical[critical].sample.index();
        return 1;
    }
    if (critical < 0) {
        sample = r.m_bulk[bulk].sample.index();
        return 2;
    }
    const int64_t sample_critical = r.m_critical[critical].sample.index();
    const int64_t sample_bulk = r.m_bulk[bulk].sample.index();
    if (sample_critical <= sample_bulk) {   // critical before bulk on a tie
        sample = sample_critical;
        return 1;
    }
    sample = sample_bulk;
    return 2;
}

void EventQueue::take_head(Producer producer, int32_t head, Event& out) {
    EventProducerRings& r = rings(producer);
    if (head == 1) {
        out = r.m_critical[r.m_critical_index.begin_read()];
        r.m_critical_index.commit_read();
    } else {
        out = r.m_bulk[r.m_bulk_index.begin_read()];
        r.m_bulk_index.commit_read();
    }
}

int32_t EventQueue::poll(Span<Event> out) {
    drain();   // before collecting: an event posted after this point signals again, so a wake-up is never lost
    int32_t n = 0;
    for (int32_t p = 0; p < PRODUCER_COUNT && n < out.size(); p++) {
        const Producer producer = static_cast<Producer>(p);
        if (lost_pending(producer)) {
            make_lost_event(producer, out[n]);
            n++;
        }
    }
    while (n < out.size()) {
        int32_t best_producer = -1;
        int32_t best_head = 0;
        int64_t best_sample = 0;
        for (int32_t p = 0; p < PRODUCER_COUNT; p++) {
            int64_t sample = 0;
            const int32_t head = next_head(static_cast<Producer>(p), sample);
            if (head != 0 && (best_producer < 0 || sample < best_sample)) {   // ties: the lower producer wins (first found)
                best_producer = p;
                best_head = head;
                best_sample = sample;
            }
        }
        if (best_producer < 0)
            break;
        take_head(static_cast<Producer>(best_producer), best_head, out[n]);
        n++;
    }
    if (pending() > 0)
        signal();   // left over (out was full) or posted meanwhile: stay readable
    return n;
}

bool EventQueue::pop(Producer producer, Event& out) {
    if (lost_pending(producer)) {
        make_lost_event(producer, out);
        return true;
    }
    int64_t sample = 0;
    const int32_t head = next_head(producer, sample);
    if (head == 0)
        return false;
    take_head(producer, head, out);
    return true;
}

int64_t EventQueue::pending() const {
    int64_t total = 0;
    for (int32_t p = 0; p < PRODUCER_COUNT; p++) {
        const EventProducerRings& r = m_rings[p];
        total += r.m_critical_index.size() + r.m_bulk_index.size();
        if (r.m_critical_lost.load(std::memory_order_acquire) != r.m_lost_delivered.load(std::memory_order_acquire))
            total++;
    }
    return total;
}

ErrorOr<bool> EventQueue::wait(int32_t timeout_ms) {
    if (timeout_ms < 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("EventQueue::wait: negative time-out %d", timeout_ms)};
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(timeout_ms);
    for (;;) {
        if (pending() > 0)
            return true;
        const auto left = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - std::chrono::steady_clock::now()).count();
        if (left <= 0)
            return false;
        pollfd descriptor;
        descriptor.fd = static_cast<int>(m_wake_fd);
        descriptor.events = POLLIN;
        descriptor.revents = 0;
        const int result = ::poll(&descriptor, 1, static_cast<int>(left));
        if (result < 0 && errno != EINTR)
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("EventQueue::wait: poll failed, errno %d", errno)};
        if (result > 0)
            drain();   // a stale signal (events taken by pop() or poll() meanwhile) must not make the next wait return at once
    }
}

uint64_t EventQueue::posted(Producer producer) const { return rings(producer).m_posted.load(std::memory_order_relaxed); }
uint64_t EventQueue::bulk_dropped(Producer producer) const { return rings(producer).m_bulk_dropped.load(std::memory_order_relaxed); }
uint64_t EventQueue::critical_lost(Producer producer) const { return rings(producer).m_critical_lost.load(std::memory_order_relaxed); }

}  // namespace modem
