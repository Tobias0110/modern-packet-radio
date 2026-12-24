// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// BurstTransceiver layer infrastructure (moved from rx/ by task 0095 F, reply-20261217.md answer 10: rx/ is the DSP layer, style guide 7.1).
// Slot bookkeeping of the decode queue between the RX thread and a decode worker (task 0077 item 3b; docs/cpp-port/threading-model.md 2c).
// The class holds NO samples and has NO thread or operating-system dependency (ADR 0017 point 2): it only decides which slot a new burst goes
// into, which waiting burst is dropped, and which slot the worker takes next. The burst buffers are owned by the caller, one per slot index; the
// synchronisation (who may call what, when) is the caller's: every call here is a few integer operations, the caller serialises them (a mutex in
// tools/a1_bench.cpp). The copy of the samples into the slot happens between begin_push() and commit_push() and is outside any lock.
//
// Slots: waiting_capacity + 1 (W waiting bursts and the one in decode). Slot states: FREE, FILLING (the producer is copying), WAITING (queued),
// DECODING (the worker has it). Rules:
//   * one producer and one consumer; at most one slot FILLING and at most one DECODING at a time (a violation is a programming error: fatal);
//   * begin_push(): a FREE slot when fewer than W bursts wait; with W waiting, the OLDEST waiting burst (the one that has not started) is dropped and
//     its slot is reused, counted in dropped(); the burst in decode is never dropped;
//   * take(): the oldest WAITING slot becomes DECODING (-1 when nothing waits); release(): DECODING -> FREE.
// Bursts leave the queue in the order they were committed (sequence numbers, strictly increasing).
#ifndef MODEM_TRANSCEIVER_BURST_QUEUE_H
#define MODEM_TRANSCEIVER_BURST_QUEUE_H

#include <cstdint>

#include "forward.h"

namespace modem {

static constexpr int32_t BURST_QUEUE_MAX_WAITING = 6;

class BurstQueue {
public:
    // Errors: waiting_capacity outside 1 .. BURST_QUEUE_MAX_WAITING.
    static ErrorOr<BurstQueue> create(int32_t waiting_capacity);

    // Producer. Returns the slot to fill; `dropped_waiting` is set when a waiting burst was discarded to make room. The slot is FILLING until commit_push().
    int32_t begin_push(bool& dropped_waiting);
    // Producer. The filled slot becomes WAITING (youngest).
    void commit_push(int32_t slot);
    // Consumer. The oldest waiting slot (now DECODING) or -1.
    int32_t take();
    // Consumer. The slot in decode becomes FREE.
    void release(int32_t slot);

    int32_t waiting() const { return m_waiting; }
    int32_t slots() const { return m_slots; }
    int32_t waiting_capacity() const { return m_slots - 1; }
    int64_t sequence(int32_t slot) const { return m_seq[slot]; }   // sequence number given at commit_push() (WAITING / DECODING slots)
    int64_t pushed() const { return m_pushed; }                    // committed bursts
    int64_t dropped() const { return m_dropped; }                  // waiting bursts discarded by begin_push()
    int64_t taken() const { return m_taken; }

private:
    explicit BurstQueue(int32_t slots);
    enum : uint8_t { FREE = 0, FILLING = 1, WAITING = 2, DECODING = 3 };
    int32_t m_slots;
    int32_t m_waiting;
    uint8_t m_state[BURST_QUEUE_MAX_WAITING + 1];
    int64_t m_seq[BURST_QUEUE_MAX_WAITING + 1];
    int64_t m_next_seq;
    int64_t m_pushed, m_dropped, m_taken;
};

}  // namespace modem

#endif
