// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// DecodeQueue (task 0096 A.2; burst-transceiver-design.md part 1 and 11, threading-model.md 2c): the hand-over of complete bursts from the RX stage to the
// decode worker. It owns the slot bookkeeping (BurstQueue), the slot sample buffers (n slots x slot_samples) and THE ONE LOCK of the layer: a
// priority-inheritance mutex (a SCHED_OTHER holder is boosted while a SCHED_FIFO thread waits for it) with a condition variable on CLOCK_MONOTONIC, built
// as a1_bench built it. The lock is taken for a few integer operations per call and is never held during a copy of samples or a decode: the producer
// asks for a slot (begin_push), copies the samples outside the lock, then commits; the consumer takes a slot, reads and decodes outside the lock, then
// releases it. One producer thread (the RX stage) and one consumer thread (the decode worker, or the thread that calls DecodeWorker::service in step
// mode). Waiting is only for the worker thread: wait_for_work() blocks on the condition variable; the RX stage never blocks.
// The positions of a job are indices into the RX chain's own sample stream (plain int64_t: inside the chain's buffers, not the layer's interface).
#ifndef MODEM_TRANSCEIVER_DECODE_QUEUE_H
#define MODEM_TRANSCEIVER_DECODE_QUEUE_H

#include <complex>
#include <cstdint>
#include <pthread.h>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/pointers.h"
#include "base/span.h"
#include "forward.h"
#include "rx/search.h"
#include "transceiver/burst_queue.h"

namespace modem {

// A burst of at most 3 s (ADR 0026) with the look-behind of the refine window, RX_PAD and the clock allowance of burst_read_end.
static constexpr int64_t BURST_BUF_SAMPLES = 3 * 226400 + 16384;
static constexpr int32_t DECODE_QUEUE_WAITING_DEFAULT = 2;   // waiting bursts (+ the one in decode)

// What the RX stage hands over with the samples of a burst.
struct DecodeJob {
    SearchCandidate candidate;
    int64_t first;            // absolute index in the chain's stream of the first sample in the slot
    int64_t count;            // samples in the slot
    DeviceSample ready;       // the device counter at the end of the block whose processing queued the burst
    uint64_t pushed_stamp;    // wall-clock stamp (RxStage's wall clock, 0 without one) at the commit
};

struct DecodeQueueConfig {
    int32_t waiting_capacity;   // bursts that may wait (BurstQueue: 1 .. BURST_QUEUE_MAX_WAITING); slots = waiting + 1
    int64_t slot_samples;       // samples of one slot (BURST_BUF_SAMPLES for the product)
};

class DecodeQueue {
public:
    // Errors: BurstQueue's, slot_samples below 4096 (SIZE_OUT_OF_RANGE), out of memory, the operating system refusing the mutex (SYSTEM_CALL_FAILED).
    static ErrorOr<DecodeQueue> create(const DecodeQueueConfig& config);

    DecodeQueue(DecodeQueue&& other);   // set-up only: never move a queue that threads are using
    DecodeQueue(const DecodeQueue&) = delete;
    DecodeQueue& operator=(const DecodeQueue&) = delete;
    DecodeQueue& operator=(DecodeQueue&&) = delete;
    ~DecodeQueue();

    // Producer (RX stage).
    int32_t begin_push(bool& dropped_waiting);                 // BurstQueue::begin_push under the lock: the slot to fill
    Span<std::complex<float>> slot_samples(int32_t slot);      // the slot's buffer (slot_samples() entries), filled outside the lock
    void commit_push(int32_t slot, const DecodeJob& job);      // WAITING (youngest); wakes the worker
    // Consumer (decode worker).
    int32_t take();                                            // the oldest waiting slot (now DECODING) or -1; never blocks
    const DecodeJob& job(int32_t slot) const;                  // the job of a DECODING slot (the consumer owns it)
    Span<const std::complex<float>> samples(int32_t slot) const;   // the samples of the DECODING slot's job (job.count of them)
    void release(int32_t slot);                                // DECODING -> FREE
    // A worker thread: waits until a burst is waiting, the queue is closed, or timeout_ms has passed (0 = no wait). True when a burst is waiting.
    bool wait_for_work(int32_t timeout_ms);
    // Shutdown: wait_for_work() returns at once from now on; the bursts queued so far stay to be taken. Idempotent.
    void close();
    bool closed() const;

    int32_t waiting() const;
    int64_t slot_capacity() const { return m_slot_samples; }
    int64_t pushed() const;
    int64_t dropped() const;

private:
    struct Lock {
        pthread_mutex_t mutex;
        pthread_cond_t cond;
        bool initialised;
        bool closed;
        Lock();
        Lock(Lock&& other);   // set-up only (before the primitives are initialised)
        ~Lock();
    };
    DecodeQueue(BurstQueue&& queue, Buffer<std::complex<float>>&& pool, int64_t slot_samples, OwnPtr<Lock>&& lock);

    BurstQueue m_queue;
    Buffer<std::complex<float>> m_pool;   // slots x m_slot_samples
    int64_t m_slot_samples;
    DecodeJob m_job[BURST_QUEUE_MAX_WAITING + 1];
    OwnPtr<Lock> m_lock;                  // guards m_queue and the close flag
};

}  // namespace modem

#endif
