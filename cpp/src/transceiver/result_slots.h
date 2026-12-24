// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// ResultSlots (task 0096 A.3; burst-transceiver-design.md part 1, "the result slots for received bursts"): a small fixed pool of byte buffers that hold the
// user bytes of one decoded burst each until the consumer of the event has read them. One producer thread (the RX stage, or the decode worker) and one
// consumer thread (the reader of the events); no lock, no allocation after create(), never blocks.
//   producer: acquire() -> a FREE slot (now FILLING) or -1 when none is free (counted by full()); write the bytes through writable(); publish(slot).
//   consumer: view(slot, n) reads the bytes after it has the event that names the slot; release(slot) makes the slot FREE again.
// The state of a slot is one atomic byte: FREE -> FILLING and FILLING -> READY are the producer's, READY -> FREE the consumer's (release stores, acquire
// loads: the bytes written before publish() are visible after the consumer has seen the event that follows it, and the producer does not write a slot
// again before release() was seen: TSan-clean). A full pool is a status, never an error: the producer drops the bytes and counts it.
#ifndef MODEM_TRANSCEIVER_RESULT_SLOTS_H
#define MODEM_TRANSCEIVER_RESULT_SLOTS_H

#include <atomic>
#include <cstdint>

#include "base/buffer.h"
#include "base/pointers.h"
#include "base/span.h"
#include "forward.h"
#include "modem_constants.h"

namespace modem {

static constexpr int32_t RESULT_SLOTS_MAX = 64;

class ResultSlots {
public:
    // Errors: n_slots outside 1 .. RESULT_SLOTS_MAX (SIZE_OUT_OF_RANGE), out of memory.
    static ErrorOr<ResultSlots> create(int32_t n_slots);

    ResultSlots(ResultSlots&& other);   // set-up only: never move a pool that threads are using
    ResultSlots(const ResultSlots&) = delete;
    ResultSlots& operator=(const ResultSlots&) = delete;
    ResultSlots& operator=(ResultSlots&&) = delete;

    // Producer.
    int32_t acquire();                          // a free slot (now FILLING), or -1 (full() counts it)
    Span<uint8_t> writable(int32_t slot);       // MAX_USER_BYTES bytes of a FILLING slot
    void publish(int32_t slot);                 // FILLING -> READY
    // Consumer.
    Span<const uint8_t> view(int32_t slot, int32_t n) const;   // the first n bytes of a READY slot (n at most MAX_USER_BYTES)
    void release(int32_t slot);                 // READY -> FREE

    int32_t slots() const { return m_n_slots; }
    int32_t free_slots() const;                 // a snapshot
    int64_t full() const;                       // acquire() calls that found no free slot

private:
    struct State {
        std::atomic<uint8_t> slot[RESULT_SLOTS_MAX];
        std::atomic<int64_t> full;
        State();
        State(State&& other);   // set-up only
    };
    ResultSlots(int32_t n_slots, Buffer<uint8_t>&& bytes, OwnPtr<State>&& state);

    int32_t m_n_slots;
    Buffer<uint8_t> m_bytes;   // n_slots x MAX_USER_BYTES
    OwnPtr<State> m_state;
};

}  // namespace modem

#endif
