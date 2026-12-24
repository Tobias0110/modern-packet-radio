// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SpscIndex (task 0096 A / C): the index logic of every single-producer single-consumer queue of the BurstTransceiver layer (burst-transceiver-design.md
// parts 3 and 5.3; style guide 3.8 sections 7.2, 5.10). The class owns NO storage: a queue holds a SpscIndex and a Buffer<T> of the same capacity and
// uses the slot index that begin_write() / begin_read() return (composition, so that no queue is a template).
//   * Capacity fixed at create(), at least 1. ONE producer thread (begin_write, commit_write) and ONE consumer thread (begin_read, commit_read);
//     the size counts may be read from both.
//   * begin_write() returns the slot to fill, or -1 when the queue is full; the slot belongs to the producer until commit_write(). Calling
//     begin_write() again without a commit returns the same slot. begin_read() / commit_read() are the same for the consumer (the slot returned
//     stays valid until commit_read(): the consumer may look at it ("peek") and decide not to take it).
//   * Two monotonic 64-bit counters (written, taken), each stored by its own thread only: the producer's commit is a release store, the consumer's
//     load is acquire (and the other way round for the freed slot), so the content of a slot is visible to the other side by the counter and no
//     fence is needed (TSan-clean). The two counters sit on separate cache lines. No allocation, no system call, no wait.
//   * Calling commit_write() / commit_read() without a successful begin is a programming error that the class cannot detect cheaply.
#ifndef MODEM_BASE_SPSC_INDEX_H
#define MODEM_BASE_SPSC_INDEX_H

#include <atomic>
#include <cstdint>

#include "forward.h"

namespace modem {

class SpscIndex {
public:
    // Errors: capacity below 1 or above 2^30 (SIZE_OUT_OF_RANGE).
    static ErrorOr<SpscIndex> create(int32_t capacity);

    // Moves the counters over: set-up only (create() returns by move); never move an index that another thread is using.
    SpscIndex(SpscIndex&& other);
    SpscIndex(const SpscIndex&) = delete;
    SpscIndex& operator=(const SpscIndex&) = delete;
    SpscIndex& operator=(SpscIndex&&) = delete;

    // Producer. The slot to fill (0 .. capacity - 1) or -1 when the queue is full.
    int32_t begin_write() const;
    // Producer. The slot filled since begin_write() becomes visible to the consumer.
    void commit_write();
    // Consumer. The oldest committed slot, or -1 when the queue is empty.
    int32_t begin_read() const;
    // Consumer. The slot returned by begin_read() is free again.
    void commit_read();

    int32_t capacity() const { return m_capacity; }
    // Committed and not yet taken slots; readable from both sides (a snapshot: the other side may change it at once).
    int32_t size() const;
    uint64_t written() const { return m_written.load(std::memory_order_acquire); }   // total commit_write() calls
    uint64_t taken() const { return m_taken.load(std::memory_order_acquire); }       // total commit_read() calls

private:
    explicit SpscIndex(int32_t capacity);

    alignas(64) std::atomic<uint64_t> m_written;   // stored by the producer only
    alignas(64) std::atomic<uint64_t> m_taken;     // stored by the consumer only
    int32_t m_capacity;
};

}  // namespace modem

#endif
