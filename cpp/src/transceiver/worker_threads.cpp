// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/worker_threads.h"

#include <atomic>
#include <cerrno>
#include <cstring>
#include <pthread.h>
#include <sched.h>
#include <utility>

#include "base/check.h"
#include "base/seqlock_cell.h"
#include "base/string.h"
#include "transceiver/decode_queue.h"
#include "transceiver/event_queue.h"
#include "transceiver/monotonic_clock.h"
#include "transceiver/sample_io.h"

namespace modem {

typedef std::complex<float> Cf;

const char* status_name(ThreadClass cls) {
    switch (cls) {
        case ThreadClass::INHERIT: return "INHERIT";
        case ThreadClass::OTHER: return "OTHER";
        case ThreadClass::FIFO: return "FIFO";
    }
    return "UNKNOWN_THREAD_CLASS";
}

const char* status_name(WorkerThread thread) {
    switch (thread) {
        case WorkerThread::IO: return "io";
        case WorkerThread::TX: return "tx";
        case WorkerThread::DECODE: return "decode";
        case WorkerThread::RX: return "rx";
    }
    return "unknown";
}

WorkerPlacement placement_none() { return WorkerPlacement(); }

WorkerPlacement placement_product() {
    WorkerPlacement p;
    p.io = ThreadPlacement{ThreadClass::FIFO, 2, 80};
    p.tx = ThreadPlacement{ThreadClass::FIFO, 2, 70};
    p.decode = ThreadPlacement{ThreadClass::OTHER, 2, 0};
    p.rx = ThreadPlacement{ThreadClass::FIFO, 3, 70};
    p.lock_memory = true;
    return p;
}

namespace {

ErrorOr<void> check_one(const ThreadPlacement& p, const char* name) {
    if (p.core < -1 || p.core >= CPU_SETSIZE)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("placement of the %s thread: core %d outside -1 .. %d", name, p.core, CPU_SETSIZE - 1)};
    if (p.cls == ThreadClass::FIFO) {
        if (p.priority < 1 || p.priority > 99)
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("placement of the %s thread: FIFO priority %d outside 1 .. 99", name, p.priority)};
    } else if (p.priority != 0) {
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("placement of the %s thread: class %s takes priority 0, not %d", name, status_name(p.cls), p.priority)};
    }
    return ErrorOr<void>();
}

void post_error(NonNull<EventQueue> events, Producer producer, ErrorCode code, int64_t value, DeviceSample sample) {
    Event event{};
    event.kind = EventKind::ERROR;
    event.producer = producer;
    event.sample = sample;
    event.error.code = code;
    event.error.origin = producer;
    event.error.value = value;
    events->post(producer, event);
}

}  // namespace

ErrorOr<void> check_placement(const WorkerPlacement& placement) {
    TRY(check_one(placement.io, "io"));
    TRY(check_one(placement.tx, "tx"));
    TRY(check_one(placement.decode, "decode"));
    TRY(check_one(placement.rx, "rx"));
    return ErrorOr<void>();
}

struct WorkerThreads::Shared {
    WorkerParts parts;
    WorkerPlacement placement;
    pthread_t handle[WORKER_THREAD_COUNT];
    bool started[WORKER_THREAD_COUNT];
    std::atomic<bool> stop_flag[WORKER_THREAD_COUNT];
    SeqlockCell<RxPublished> rx_cell;
    SeqlockCell<TxPublished> tx_cell;
    SeqlockCell<DecodePublished> decode_cell;

    Shared(const WorkerParts& p, const WorkerPlacement& pl)
        : parts(p), placement(pl), handle{}, started{}, stop_flag{}, rx_cell(RxPublished{}), tx_cell(TxPublished{}), decode_cell(DecodePublished{}) {}
    Shared(Shared&& other)   // set-up only: nothing runs yet
        : parts(other.parts), placement(other.placement), handle{}, started{}, stop_flag{}, rx_cell(other.rx_cell.read().value), tx_cell(other.tx_cell.read().value),
          decode_cell(other.decode_cell.read().value) {}

    bool stopping(WorkerThread t) const { return stop_flag[static_cast<int32_t>(t)].load(std::memory_order_acquire); }
    void idle() const { sleep_for_ns(static_cast<int64_t>(parts.idle_sleep_us) * 1000); }

    static void* io_main(void* arg);
    static void* tx_main(void* arg);
    static void* decode_main(void* arg);
    static void* rx_main(void* arg);
};

// ---------------------------------------------------------------- the loops (the C interface of pthread_create passes a void pointer: converted at once)

void* WorkerThreads::Shared::io_main(void* arg) {
    NonNull<Shared> s = NonNull<Shared>::from_pointer(static_cast<Shared*>(arg));
    bool failed = false;
    // the stream is opened (ALSA: started and its slot phase checked) by the thread that runs it; start() of the facade waits for the result (open_state())
    auto opened = s->parts.io->open_stream();
    if (opened.is_error()) {
        post_error(s->parts.events, Producer::SAMPLE_IO, opened.error().code(), 0, s->parts.io->counter());
        failed = true;
        s->parts.io->mark_dead();
    }
    while (!s->stopping(WorkerThread::IO)) {
        if (failed) {
            s->idle();   // the stream is dead after an error of the back end (the event told the owner); wait for the stop
            continue;
        }
        auto result = s->parts.io->service();
        if (result.is_error()) {
            post_error(s->parts.events, Producer::SAMPLE_IO, result.error().code(), s->parts.io->counter().index(), s->parts.io->counter());
            failed = true;
            s->parts.io->mark_dead();
            continue;
        }
        switch (result.value()) {
            case IoServiceStatus::MOVED: break;                           // the next period at once: real time sleeps inside service()
            case IoServiceStatus::WAITING: s->idle(); break;              // the RX consumer is behind (as fast as possible)
            case IoServiceStatus::ENDED: sleep_for_ns(1000000); break;    // the file ended: the stream stays ended until the stop
            case IoServiceStatus::NO_DATA: break;                         // ALSA: the wait inside service() paced the loop; the stop flag is tested at the top
            case IoServiceStatus::RECOVERED: {
                const StreamFaultRecord record = s->parts.io->last_fault();
                Event event{};
                event.kind = EventKind::STREAM_FAULT;
                event.producer = Producer::SAMPLE_IO;
                event.sample = record.counter;
                event.stream.fault = record.fault;
                event.stream.phase = record.phase;
                event.stream.lost_frames = record.lost_frames;
                event.stream.restarts = record.restarts;
                s->parts.events->post(Producer::SAMPLE_IO, event);
                break;
            }
        }
    }
    s->parts.io->close_stream();   // the thread's last act: the device stream ends with the thread that ran it
    return nullptr;
}

void* WorkerThreads::Shared::rx_main(void* arg) {
    NonNull<Shared> s = NonNull<Shared>::from_pointer(static_cast<Shared*>(arg));
    const int64_t block = s->parts.block->size();
    int64_t consumed = 0;   // device samples handed to the stage so far
    RxPublished published{};
    while (!s->stopping(WorkerThread::RX)) {
        if (s->parts.io->rx_ring().available() < block) {
            s->idle();
            continue;
        }
        const int32_t got = s->parts.io->rx_ring().read(s->parts.block->span());
        MODULE_ASSERT(got == s->parts.block->size(), "RX ring read of one block");
        consumed += block;
        published.blocks++;
        auto result = s->parts.rx->process_block(s->parts.block->const_span(), DeviceSample(consumed));
        if (result.is_error()) {
            published.errors++;
            post_error(s->parts.events, Producer::RX_STAGE, result.error().code(), consumed, DeviceSample(consumed));
        }
        published.stats = s->parts.rx->stats();
        s->rx_cell.publish(published);
    }
    return nullptr;
}

void* WorkerThreads::Shared::tx_main(void* arg) {
    NonNull<Shared> s = NonNull<Shared>::from_pointer(static_cast<Shared*>(arg));
    TxPublished published{};
    bool switched_off = false;
    while (!s->stopping(WorkerThread::TX)) {
        const DeviceSample counter = s->parts.io->counter();
        const bool dead = s->parts.io->dead();
        if (!switched_off && dead) {   // the stream was given up: the counter stands still, so the front end is put into its safe state now
            s->parts.tx->switch_off(counter);
            switched_off = true;
        }
        auto result = s->parts.tx->service(counter);
        if (result.is_error()) {
            published.errors++;
            post_error(s->parts.events, Producer::TX_PATH, result.error().code(), counter.index(), counter);
        }
        if (dead) {
            s->parts.tx->flush_front_end();   // service() may have queued an ON for a burst that will never be played: nothing is switched on any more
        } else {
            const FrontEndRunResult ran = s->parts.tx->run_front_end();
            if (ran.failed > 0) {
                published.front_end_error_events++;
                post_error(s->parts.events, Producer::TX_PATH, ran.first_error, ran.failed, counter);
            }
        }
        published.passes++;
        published.counters = s->parts.tx->counters();
        published.front_end = s->parts.tx->front_end().stats();
        published.driver_on = s->parts.tx->front_end().driver_on();
        s->tx_cell.publish(published);
        // sleep until the earliest front-end action is due, at most one slice (the next job or a stop request is seen then)
        const int64_t slice_end = monotonic_ns() + static_cast<int64_t>(s->parts.idle_sleep_us) * 1000;
        const int64_t due = dead ? INT64_MAX : s->parts.tx->front_end_next_due_ns();
        sleep_until_ns(due < slice_end ? due : slice_end);
    }
    return nullptr;
}

void* WorkerThreads::Shared::decode_main(void* arg) {
    NonNull<Shared> s = NonNull<Shared>::from_pointer(static_cast<Shared*>(arg));
    DecodePublished published{};
    while (true) {
        const DecodeServiceStatus status = s->parts.decode->service();
        if (status != DecodeServiceStatus::IDLE) {
            if (status == DecodeServiceStatus::FAILED)
                published.errors++;
            published.stats = s->parts.decode->stats();
            s->decode_cell.publish(published);
            continue;
        }
        if (s->stopping(WorkerThread::DECODE) && s->parts.decode_queue->waiting() == 0)
            break;   // the bursts that were waiting at the stop are decoded first (nothing is lost on the way out)
        s->parts.decode_queue->wait_for_work(20);
    }
    return nullptr;
}

// ---------------------------------------------------------------- the class

WorkerThreads::WorkerThreads(OwnPtr<Shared>&& shared) : m_shared(std::move(shared)) {}

NonNull<WorkerThreads::Shared> WorkerThreads::sh() const { return m_shared.get(); }

WorkerThreads::WorkerThreads(WorkerThreads&& other) : m_shared(std::move(other.m_shared)) {}


ErrorOr<WorkerThreads> WorkerThreads::create(const WorkerPlacement& placement, const WorkerParts& parts) {
    TRY(check_placement(placement));
    if (parts.idle_sleep_us < 1 || parts.idle_sleep_us > 100000)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("WorkerThreads: idle_sleep_us outside 1 .. 100000")};
    auto shared = TRY(OwnPtr<Shared>::create_from(Shared(parts, placement)));
    return WorkerThreads(std::move(shared));
}

WorkerThreads::~WorkerThreads() {
    // a moved-from object owns nothing: nothing to stop. Else stop in the reverse of the start order.
    if (m_shared.is_null())
        return;
    stop(WorkerThread::IO);
    stop(WorkerThread::TX);
    stop(WorkerThread::RX);
    stop(WorkerThread::DECODE);
}

bool WorkerThreads::running(WorkerThread thread) const { return sh()->started[static_cast<int32_t>(thread)]; }

const WorkerPlacement& WorkerThreads::placement() const { return sh()->placement; }

RxPublished WorkerThreads::rx_published() const { return sh()->rx_cell.read().value; }
DecodePublished WorkerThreads::decode_published() const { return sh()->decode_cell.read().value; }
TxPublished WorkerThreads::tx_published() const { return sh()->tx_cell.read().value; }

ErrorOr<void> WorkerThreads::start(WorkerThread thread) {
    const int32_t index = static_cast<int32_t>(thread);
    if (sh()->started[index])
        return Error{ErrorCode::CALL_ORDER, String::format("WorkerThreads: the %s thread runs already", status_name(thread))};
    const ThreadPlacement& p = thread == WorkerThread::IO       ? sh()->placement.io
                               : thread == WorkerThread::TX     ? sh()->placement.tx
                               : thread == WorkerThread::DECODE ? sh()->placement.decode
                                                                : sh()->placement.rx;
    void* (*entry)(void*) = thread == WorkerThread::IO       ? &Shared::io_main
                            : thread == WorkerThread::TX     ? &Shared::tx_main
                            : thread == WorkerThread::DECODE ? &Shared::decode_main
                                                             : &Shared::rx_main;
    pthread_attr_t attr;
    int32_t rc = pthread_attr_init(&attr);   // pthread's int results: the C interface
    if (rc != 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("start the %s thread: pthread_attr_init: %s", status_name(thread), strerror(rc))};
    const char* step = "";
    if (p.core >= 0) {
        cpu_set_t set;
        CPU_ZERO(&set);
        CPU_SET(p.core, &set);
        step = "pthread_attr_setaffinity_np";
        rc = pthread_attr_setaffinity_np(&attr, sizeof set, &set);
    }
    if (rc == 0 && p.cls != ThreadClass::INHERIT) {
        step = "pthread_attr_setschedpolicy";
        rc = pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
        if (rc == 0)
            rc = pthread_attr_setschedpolicy(&attr, p.cls == ThreadClass::FIFO ? SCHED_FIFO : SCHED_OTHER);
        if (rc == 0) {
            sched_param param;
            memset(&param, 0, sizeof param);
            param.sched_priority = p.priority;
            step = "pthread_attr_setschedparam";
            rc = pthread_attr_setschedparam(&attr, &param);
        }
    }
    if (rc == 0) {
        sh()->stop_flag[index].store(false, std::memory_order_release);
        step = "pthread_create (the operating system refused the placement: core, class or priority)";
        rc = pthread_create(&sh()->handle[index], &attr, entry, sh().raw());
    }
    pthread_attr_destroy(&attr);
    if (rc != 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("start the %s thread (core %d, class %s, priority %d): %s: %s", status_name(thread), p.core,
                                                                   status_name(p.cls), p.priority, step, strerror(rc))};
    sh()->started[index] = true;
    return ErrorOr<void>();
}

void WorkerThreads::stop(WorkerThread thread) {
    const int32_t index = static_cast<int32_t>(thread);
    if (!sh()->started[index])
        return;
    if (thread == WorkerThread::DECODE)
        sh()->parts.decode_queue->close();   // wakes the worker from its wait
    sh()->stop_flag[index].store(true, std::memory_order_release);
    pthread_join(sh()->handle[index], nullptr);
    sh()->started[index] = false;
}

}  // namespace modem
