// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/tx_job_queue.h"

#include "base/error_or.h"

namespace modem {

ErrorOr<TxJobQueue> TxJobQueue::create(int32_t capacity) {
    SpscIndex index = TRY(SpscIndex::create(capacity));
    Buffer<TxJob> slots = TRY(Buffer<TxJob>::create(capacity));
    return TxJobQueue(std::move(index), std::move(slots));
}

bool TxJobQueue::push(const TxJob& request) {
    const int32_t slot = m_index.begin_write();
    if (slot < 0)
        return false;
    m_slots[slot] = request;
    m_index.commit_write();
    return true;
}

bool TxJobQueue::pop(TxJob& out) {
    const int32_t slot = m_index.begin_read();
    if (slot < 0)
        return false;
    out = m_slots[slot];
    m_index.commit_read();
    return true;
}

bool TxJobQueue::peek(TxJob& out) const {
    const int32_t slot = m_index.begin_read();
    if (slot < 0)
        return false;
    out = m_slots[slot];
    return true;
}

void TxJobQueue::discard_front() {
    if (m_index.begin_read() >= 0)
        m_index.commit_read();
}

}  // namespace modem
