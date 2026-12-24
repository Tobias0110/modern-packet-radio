// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The answered table of the receiver's ACK decision (design note docs/cpp-port/design-note-receiver-ack-20261212.md section 4.1; task 0093 D.2):
// per source, the sequence number of the last burst answered and the device sample index of its end. Rule 5 of note 4.2 asks it whether a burst is
// a repeat of one already answered. No thread, no lock: one owner calls it (which thread owns it is the layer's design, question 1 of
// docs/cpp-port/burst-transceiver-design.md, waiting for Matthias's answer).
//   * key: the sender's full call as it is on the air, the 8 bytes of the source field and the SSID code of byte 19 (the full source call, task 0093
//     A.3). The bytes are compared as received: a sender writes the same bytes for one call every time (Header.pack: upper case, space padded).
//   * capacity fixed at creation; the next answered burst of the same source replaces its entry; with no entry of that source, a free or expired entry
//     is taken, and when the table is full of live entries the one written longest ago is replaced (counted in evicted()).
//   * expiry: an entry whose burst ended more than `expiry` device samples before `now` counts as absent (Settings::answer_expiry, the bound of one
//     exchange; the value is Python's, derived from the hardware profile, see review-package-0093.md section D).
#ifndef MODEM_EXCHANGE_ANSWER_TABLE_H
#define MODEM_EXCHANGE_ANSWER_TABLE_H

#include <cstdint>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "forward.h"
#include "frame/callsign.h"
#include "modem_constants.h"

namespace modem {

static constexpr int32_t ANSWER_TABLE_MAX_CAPACITY = 256;

class AnswerTable {
public:
    // Errors: capacity outside 1 .. ANSWER_TABLE_MAX_CAPACITY (SIZE_OUT_OF_RANGE); out of memory.
    static ErrorOr<AnswerTable> create(int32_t capacity);
    AnswerTable(AnswerTable&& other);
    AnswerTable(const AnswerTable&) = delete;
    AnswerTable& operator=(const AnswerTable&) = delete;
    AnswerTable& operator=(AnswerTable&&) = delete;

    // Rule 5: the source of `header` (source field + src_ssid) has a live entry with header.seq. Live: now - end of the entry's burst <= expiry.
    bool contains(const Header& header, DeviceSample now, DeviceSampleCount expiry) const;
    // An answered burst of the source of `header` with header.seq, which ended at burst_end, enters the table (replacing the entry of that source).
    // `expiry` decides which entries are free (as in contains(), with now = burst_end).
    void record(const Header& header, DeviceSample burst_end, DeviceSampleCount expiry);

    int32_t capacity() const { return static_cast<int32_t>(m_entries.size()); }
    int32_t live(DeviceSample now, DeviceSampleCount expiry) const;   // entries that count as present at `now`
    int64_t evicted() const { return m_evicted; }     // live entries of another source replaced because the table was full

private:
    struct Entry {
        Callsign source;
        SsidCode ssid;
        bool used;
        uint16_t seq;
        DeviceSample burst_end;
        int64_t order;      // write counter: the smallest is the entry written longest ago
    };
    explicit AnswerTable(Buffer<Entry>&& entries);
    static bool is_live(const Entry& entry, DeviceSample now, DeviceSampleCount expiry);
    int32_t find_source(const Header& header) const;   // index of the entry of this source, or -1

    Buffer<Entry> m_entries;
    int64_t m_next_order;
    int64_t m_evicted;
};

}  // namespace modem

#endif
