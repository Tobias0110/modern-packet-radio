// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/own_tx_mark_queue.h"

#include "base/error_or.h"

namespace modem {

ErrorOr<OwnTxMarkQueue> OwnTxMarkQueue::create(int32_t capacity) {
    SpscIndex index = TRY(SpscIndex::create(capacity));
    Buffer<OwnTxMark> slots = TRY(Buffer<OwnTxMark>::create(capacity));
    return OwnTxMarkQueue(std::move(index), std::move(slots));
}

bool OwnTxMarkQueue::push(const OwnTxMark& mark) {
    const int32_t slot = m_index.begin_write();
    if (slot < 0)
        return false;
    m_slots[slot] = mark;
    m_index.commit_write();
    return true;
}

bool OwnTxMarkQueue::pop(OwnTxMark& out) {
    const int32_t slot = m_index.begin_read();
    if (slot < 0)
        return false;
    out = m_slots[slot];
    m_index.commit_read();
    return true;
}

}  // namespace modem
