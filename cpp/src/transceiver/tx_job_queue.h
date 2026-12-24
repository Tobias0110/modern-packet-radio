// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// TxJobQueue (task 0096 A; burst-transceiver-design.md part 3): submit_burst's data bursts for the TX path. Single producer (the facade's submit call),
// single consumer (the TX thread), fixed capacity (the call site states it), copy in and out (a TxJob is about 8 KB: no pointer into it), no
// allocation after create(), never blocks. A full queue refuses the push and writes nothing: the caller reports StatusCode::TX_QUEUE_FULL.
#ifndef MODEM_TRANSCEIVER_TX_JOB_QUEUE_H
#define MODEM_TRANSCEIVER_TX_JOB_QUEUE_H

#include <cstdint>
#include <utility>

#include "base/buffer.h"
#include "base/spsc_index.h"
#include "forward.h"
#include "transceiver/tx_job.h"

namespace modem {

class TxJobQueue {
public:
    // Errors: capacity below 1 (SIZE_OUT_OF_RANGE), out of memory.
    static ErrorOr<TxJobQueue> create(int32_t capacity);

    // Producer. false = full, nothing written.
    bool push(const TxJob& request);
    // Consumer. false = empty, `out` untouched.
    bool pop(TxJob& out);
    // Consumer (task 0097 D.2): copies the oldest job without taking it (false = empty); discard_front() takes it. The TX path leaves an exchange job in the queue while
    // another exchange runs.
    bool peek(TxJob& out) const;
    void discard_front();
    // Queued requests (a snapshot, readable from both sides).
    int32_t size() const { return m_index.size(); }
    int32_t capacity() const { return m_index.capacity(); }

private:
    TxJobQueue(SpscIndex&& index, Buffer<TxJob>&& slots) : m_index(std::move(index)), m_slots(std::move(slots)) {}

    SpscIndex m_index;
    Buffer<TxJob> m_slots;
};

}  // namespace modem

#endif
