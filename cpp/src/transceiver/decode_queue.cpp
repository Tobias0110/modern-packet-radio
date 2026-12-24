// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/decode_queue.h"

#include <cerrno>
#include <ctime>
#include <utility>

#include "base/check.h"
#include "base/error_or.h"
#include "base/string.h"

namespace modem {

namespace {
typedef std::complex<float> Cf;

// Holds the mutex for the length of one scope.
class Hold {
public:
    explicit Hold(pthread_mutex_t& mutex) : m_mutex(mutex) { pthread_mutex_lock(m_mutex.raw()); }
    Hold(const Hold&) = delete;
    Hold& operator=(const Hold&) = delete;
    ~Hold() { pthread_mutex_unlock(m_mutex.raw()); }

private:
    NonNull<pthread_mutex_t> m_mutex;
};
}  // namespace

DecodeQueue::Lock::Lock() : initialised(false), closed(false) {}

DecodeQueue::Lock::Lock(Lock&& other) : initialised(false), closed(other.closed) { MODULE_ASSERT(!other.initialised, "DecodeQueue::Lock moved after initialisation"); }

DecodeQueue::Lock::~Lock() {
    if (initialised) {
        pthread_cond_destroy(&cond);
        pthread_mutex_destroy(&mutex);
    }
}

DecodeQueue::DecodeQueue(BurstQueue&& queue, Buffer<Cf>&& pool, int64_t slot_samples, OwnPtr<Lock>&& lock)
    : m_queue(std::move(queue)), m_pool(std::move(pool)), m_slot_samples(slot_samples), m_job(), m_lock(std::move(lock)) {}

DecodeQueue::DecodeQueue(DecodeQueue&& other)
    : m_queue(std::move(other.m_queue)), m_pool(std::move(other.m_pool)), m_slot_samples(other.m_slot_samples), m_job(), m_lock(std::move(other.m_lock)) {
    for (int32_t i = 0; i <= BURST_QUEUE_MAX_WAITING; i++)
        m_job[i] = other.m_job[i];
}

DecodeQueue::~DecodeQueue() = default;

ErrorOr<DecodeQueue> DecodeQueue::create(const DecodeQueueConfig& config) {
    if (config.slot_samples < 4096)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("decode queue: %lld samples per slot (at least 4096)", static_cast<long long>(config.slot_samples))};
    BurstQueue queue = TRY(BurstQueue::create(config.waiting_capacity));
    Buffer<Cf> pool = TRY(Buffer<Cf>::create(static_cast<ptrdiff_t>(queue.slots()) * config.slot_samples));
    for (ptrdiff_t i = 0; i < pool.size(); i++)   // the page faults do not belong in a timed loop
        pool[i] = Cf(0.0f, 0.0f);
    OwnPtr<Lock> lock = TRY(OwnPtr<Lock>::create_from(Lock()));
    // The priority-inheritance mutex and the condition variable on the monotonic clock, as a1_bench builds them.
    pthread_mutexattr_t ma;
    pthread_mutexattr_init(&ma);
    pthread_mutexattr_setprotocol(&ma, PTHREAD_PRIO_INHERIT);
    const int32_t mutex_status = pthread_mutex_init(&lock->mutex, &ma);
    pthread_mutexattr_destroy(&ma);
    if (mutex_status != 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("decode queue: pthread_mutex_init failed (%d)", mutex_status)};
    pthread_condattr_t ca;
    pthread_condattr_init(&ca);
    pthread_condattr_setclock(&ca, CLOCK_MONOTONIC);
    const int32_t cond_status = pthread_cond_init(&lock->cond, &ca);
    pthread_condattr_destroy(&ca);
    if (cond_status != 0) {
        pthread_mutex_destroy(&lock->mutex);
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("decode queue: pthread_cond_init failed (%d)", cond_status)};
    }
    lock->initialised = true;
    return DecodeQueue(std::move(queue), std::move(pool), config.slot_samples, std::move(lock));
}

int32_t DecodeQueue::begin_push(bool& dropped_waiting) {
    Hold hold(m_lock->mutex);
    return m_queue.begin_push(dropped_waiting);
}

Span<Cf> DecodeQueue::slot_samples(int32_t slot) {
    if (slot < 0 || slot >= m_queue.slots())
        fatal("DecodeQueue::slot_samples: slot out of range");
    return m_pool.span().slice(static_cast<ptrdiff_t>(slot) * m_slot_samples, m_slot_samples);
}

void DecodeQueue::commit_push(int32_t slot, const DecodeJob& job) {
    if (slot < 0 || slot >= m_queue.slots())
        fatal("DecodeQueue::commit_push: slot out of range");
    m_job[slot] = job;   // the slot is FILLING: only the producer touches it
    {
        Hold hold(m_lock->mutex);
        m_queue.commit_push(slot);
    }
    pthread_cond_signal(&m_lock->cond);
}

int32_t DecodeQueue::take() {
    Hold hold(m_lock->mutex);
    return m_queue.take();
}

const DecodeJob& DecodeQueue::job(int32_t slot) const {
    if (slot < 0 || slot >= m_queue.slots())
        fatal("DecodeQueue::job: slot out of range");
    return m_job[slot];
}

Span<const Cf> DecodeQueue::samples(int32_t slot) const {
    if (slot < 0 || slot >= m_queue.slots())
        fatal("DecodeQueue::samples: slot out of range");
    return m_pool.const_span().slice(static_cast<ptrdiff_t>(slot) * m_slot_samples, m_job[slot].count);
}

void DecodeQueue::release(int32_t slot) {
    Hold hold(m_lock->mutex);
    m_queue.release(slot);
}

bool DecodeQueue::wait_for_work(int32_t timeout_ms) {
    Hold hold(m_lock->mutex);
    if (timeout_ms > 0 && m_queue.waiting() == 0 && !m_lock->closed) {
        timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        ts.tv_sec += timeout_ms / 1000;
        ts.tv_nsec += static_cast<int64_t>(timeout_ms % 1000) * 1000000;
        if (ts.tv_nsec >= 1000000000) {
            ts.tv_sec += 1;
            ts.tv_nsec -= 1000000000;
        }
        while (m_queue.waiting() == 0 && !m_lock->closed) {
            if (pthread_cond_timedwait(&m_lock->cond, &m_lock->mutex, &ts) == ETIMEDOUT)
                break;
        }
    }
    return m_queue.waiting() > 0;
}

void DecodeQueue::close() {
    {
        Hold hold(m_lock->mutex);
        m_lock->closed = true;
    }
    pthread_cond_broadcast(&m_lock->cond);
}

bool DecodeQueue::closed() const {
    Hold hold(m_lock->mutex);
    return m_lock->closed;
}

int32_t DecodeQueue::waiting() const {
    Hold hold(m_lock->mutex);
    return m_queue.waiting();
}

int64_t DecodeQueue::pushed() const {
    Hold hold(m_lock->mutex);
    return m_queue.pushed();
}

int64_t DecodeQueue::dropped() const {
    Hold hold(m_lock->mutex);
    return m_queue.dropped();
}

}  // namespace modem
