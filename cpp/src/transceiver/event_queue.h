// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// EventQueue (task 0096 C; burst-transceiver-design.md part 5.3, reply-20261217.md answer 5, burst-transceiver-requirements.md item 12): the event
// rings of the BurstTransceiver layer. Every producing thread (Producer) has its OWN pair of rings, a critical one and a bulk one, so that every
// ring has exactly one writer; the consumer is ONE thread (Python's poll, style guide 7.3). No allocation after create(), no lock, no blocking.
//   * post(producer, event): the class (critical / bulk) comes from event_class(event.kind). A full bulk ring drops the event and counts it
//     (bulk_dropped). A full CRITICAL ring (requirement 12) never aborts, never blocks and never overwrites: the event is counted and the producer's
//     STICKY loss record (count, first and last sample) grows. The next poll() / pop() delivers an EVENTS_LOST event for that producer BEFORE every
//     other event (event.producer = the producer that lost, event.sample = first lost sample, event.lost = {producer, count since the last
//     delivery, first, last}); the delivered count is subtracted; the record stays until delivered; a loss after a delivery starts a new record.
//     In a race with the delivery, `last` may run ahead of `count` by one event (the count is exact). After each post one byte goes to the
//     eventfd (never blocks; EAGAIN ignored).
//   * poll(out): the ONE consumer call of a program that polls: all pending events of all rings, EVENTS_LOST records first, then by (event.sample,
//     producer, post order within a ring): a merge of the ring heads, exact when each ring is in sample order. Up to out.size(); the rest stays
//     pending and the eventfd stays readable.
//   * pop(producer, out): the same for ONE producer, for a bench or a test that reads one producer's rings itself: its EVENTS_LOST record first, then
//     the older head of its two rings (by sample; critical before bulk on a tie). A ring has exactly ONE consumer: a program uses either poll() or
//     pop() per producer, and from one thread.
//   * wait(timeout_ms): true when an event is pending (returns at once), else waits on the eventfd up to the time-out (the binding calls it with
//     the GIL released); false on time-out. wake_fd() is the eventfd for a caller that polls it itself.
//   * Counters (std::atomic, one writer each, readable from any thread): posted (all posts of the producer, dropped and lost ones included),
//     bulk_dropped, critical_lost (total, never reset). The capacities are configuration: the facade states the bound.
#ifndef MODEM_TRANSCEIVER_EVENT_QUEUE_H
#define MODEM_TRANSCEIVER_EVENT_QUEUE_H

#include <atomic>
#include <cstdint>
#include <utility>

#include "base/buffer.h"
#include "base/spsc_index.h"
#include "forward.h"
#include "transceiver/event.h"

namespace modem {

struct EventQueueConfig {
    int32_t critical_capacity;   // events per producer's critical ring (at least 1)
    int32_t bulk_capacity;       // events per producer's bulk ring (at least 1)
};

// The two rings and the counters of one producer (a part of the EventQueue; not used on its own).
class EventProducerRings {
public:
    static ErrorOr<EventProducerRings> create(const EventQueueConfig& config);

    // Moves the counters over: set-up only.
    EventProducerRings(EventProducerRings&& other);
    EventProducerRings(const EventProducerRings&) = delete;
    EventProducerRings& operator=(const EventProducerRings&) = delete;
    EventProducerRings& operator=(EventProducerRings&&) = delete;

private:
    friend class EventQueue;
    EventProducerRings(SpscIndex&& critical_index, Buffer<Event>&& critical, SpscIndex&& bulk_index, Buffer<Event>&& bulk);

    SpscIndex m_critical_index;
    Buffer<Event> m_critical;
    SpscIndex m_bulk_index;
    Buffer<Event> m_bulk;
    std::atomic<uint64_t> m_posted;           // producer
    std::atomic<uint64_t> m_bulk_dropped;     // producer
    std::atomic<uint64_t> m_critical_lost;    // producer: total losses; the sticky record is m_critical_lost - m_lost_delivered
    std::atomic<int64_t> m_loss_first;        // producer: first sample of the current record
    std::atomic<int64_t> m_loss_last;         // producer: last sample of the current record
    std::atomic<uint64_t> m_lost_delivered;   // consumer: losses already reported by an EVENTS_LOST
};

class EventQueue {
public:
    // Errors: a capacity below 1 (SIZE_OUT_OF_RANGE), out of memory, the operating system refusing the eventfd (SYSTEM_CALL_FAILED).
    static ErrorOr<EventQueue> create(const EventQueueConfig& config);

    // Moves the state over: set-up only (the eventfd changes owner); never move a queue that threads are using.
    EventQueue(EventQueue&& other);
    EventQueue(const EventQueue&) = delete;
    EventQueue& operator=(const EventQueue&) = delete;
    EventQueue& operator=(EventQueue&&) = delete;
    ~EventQueue();

    // Producer side: one thread per Producer value.
    void post(Producer producer, const Event& event);

    // Consumer side: one thread.
    int32_t poll(Span<Event> out);
    bool pop(Producer producer, Event& out);
    ErrorOr<bool> wait(int32_t timeout_ms);   // timeout_ms >= 0 (ARGUMENT_OUT_OF_RANGE otherwise)
    int32_t wake_fd() const { return m_wake_fd; }
    int64_t pending() const;                  // events in the rings plus one per undelivered loss record (a snapshot)

    uint64_t posted(Producer producer) const;
    uint64_t bulk_dropped(Producer producer) const;
    uint64_t critical_lost(Producer producer) const;

private:
    EventQueue(EventProducerRings&& rx_stage, EventProducerRings&& decode_worker, EventProducerRings&& tx_path, EventProducerRings&& sample_io,
               EventProducerRings&& facade, int32_t wake_fd);

    EventProducerRings& rings(Producer producer);
    const EventProducerRings& rings(Producer producer) const;
    bool lost_pending(Producer producer) const;
    void make_lost_event(Producer producer, Event& out);    // delivers (and marks delivered) the record of `producer`
    // The ring head to take next of one producer: 0 = none, 1 = critical, 2 = bulk; `sample` is its time stamp.
    int32_t next_head(Producer producer, int64_t& sample) const;
    void take_head(Producer producer, int32_t head, Event& out);
    void signal();
    void drain();

    EventProducerRings m_rings[PRODUCER_COUNT];
    int32_t m_wake_fd;
};

}  // namespace modem

#endif
