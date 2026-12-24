// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "exchange/answer_table.h"

#include <utility>

#include "base/error_or.h"
#include "base/string.h"
#include "frame/header.h"

namespace modem {

AnswerTable::AnswerTable(Buffer<Entry>&& entries) : m_entries(std::move(entries)), m_next_order(0), m_evicted(0) {}

AnswerTable::AnswerTable(AnswerTable&& other) : m_entries(std::move(other.m_entries)), m_next_order(other.m_next_order), m_evicted(other.m_evicted) {}

ErrorOr<AnswerTable> AnswerTable::create(int32_t capacity) {
    if (capacity < 1 || capacity > ANSWER_TABLE_MAX_CAPACITY)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("answer table: capacity %d outside 1 .. %d", capacity, ANSWER_TABLE_MAX_CAPACITY)};
    auto entries = TRY(Buffer<Entry>::create(capacity));
    return AnswerTable(std::move(entries));   // Buffer::create zero-fills: every entry unused
}

bool AnswerTable::is_live(const Entry& entry, DeviceSample now, DeviceSampleCount expiry) { return entry.used && now - entry.burst_end <= expiry; }

int32_t AnswerTable::find_source(const Header& header) const {
    for (int32_t i = 0; i < capacity(); i++)
        if (m_entries[i].used && m_entries[i].ssid == header.src_ssid && m_entries[i].source == header.source)
            return i;
    return -1;
}

bool AnswerTable::contains(const Header& header, DeviceSample now, DeviceSampleCount expiry) const {
    const int32_t i = find_source(header);
    return i >= 0 && is_live(m_entries[i], now, expiry) && m_entries[i].seq == header.seq;
}

void AnswerTable::record(const Header& header, DeviceSample burst_end, DeviceSampleCount expiry) {
    int32_t slot = find_source(header);
    if (slot < 0) {
        for (int32_t i = 0; i < capacity() && slot < 0; i++)   // a free entry first, then an expired one
            if (!m_entries[i].used)
                slot = i;
        for (int32_t i = 0; i < capacity() && slot < 0; i++)
            if (!is_live(m_entries[i], burst_end, expiry))
                slot = i;
    }
    if (slot < 0) {   // full of live entries of other sources: the one written longest ago goes
        slot = 0;
        for (int32_t i = 1; i < capacity(); i++)
            if (m_entries[i].order < m_entries[slot].order)
                slot = i;
        m_evicted++;
    }
    Entry entry;
    entry.source = header.source;
    entry.ssid = header.src_ssid;
    entry.used = true;
    entry.seq = header.seq;
    entry.burst_end = burst_end;
    entry.order = m_next_order++;
    m_entries[slot] = entry;
}

int32_t AnswerTable::live(DeviceSample now, DeviceSampleCount expiry) const {
    int32_t n = 0;
    for (int32_t i = 0; i < capacity(); i++)
        if (is_live(m_entries[i], now, expiry))
            n++;
    return n;
}

}  // namespace modem
