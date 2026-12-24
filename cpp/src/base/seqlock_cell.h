// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SeqlockCell<T> (cpp-style-guide.md 3.8 section 5.10; reply-20261217.md answer 4; task 0095 D.1): one small plain-data value that ONE thread
// publishes and any number of threads read as a whole, without a lock and without a wait for the writer (the operating state of the
// BurstTransceiver, burst-transceiver-design.md part 5.2).
//   * The value is kept as 64-bit words of std::atomic, so every concurrent access is an atomic access (no data race; the TSan build checks the
//     cell) and T itself stays a plain struct.
//   * Ordered loads and stores, NO explicit fences (GCC's TSan does not support std::atomic_thread_fence). publish(): the sequence number becomes
//     odd by an acquire-release read-modify-write, the words are stored with release stores, the number becomes even again with a release store.
//     read(): the number (acquire), the words (acquire), the number again (acquire); a read that saw an odd number or two different numbers is
//     retried. Why that is enough without fences: a word load that sees a word of a publish in progress synchronises with that word's release
//     store, so the odd number stored before it is visible to the second load of the number, which then differs from the first; and a first load
//     that sees the even number of a finished publish synchronises with its release store, so every word of that publish is visible.
//   * ONE writer. The cell cannot check it: its owner documents who the writer is (in the BurstTransceiver, the binding, serialised by its busy
//     flag). A second concurrent writer is a programming error.
//   * The generation counts the publishes: 0 for the initial value, then 1, 2, ... (the sequence number / 2). The layer's valid_from (the device
//     sample counter at publication, design part 5.2) is read by the publishing owner next to publish() and posted with the generation; it is not
//     part of the cell.
//   * Small values, rare writes: a reader copies the whole value every time and retries only while a publish runs. No allocation, no system call.
#ifndef MODEM_BASE_SEQLOCK_CELL_H
#define MODEM_BASE_SEQLOCK_CELL_H

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <type_traits>

#include "forward.h"

namespace modem {

template <typename T> class SeqlockCell {
public:
    struct Snapshot {
        T value;
        uint64_t generation;   // 0 for the initial value, then 1, 2, ... per publish
    };

    explicit SeqlockCell(const T& initial) : m_seq(0) {
        static_assert(std::is_trivially_copyable<T>::value, "a SeqlockCell holds a plain value (it is copied word by word)");
        static_assert(std::atomic<uint64_t>::is_always_lock_free, "the cell needs lock-free 64-bit atomics");
        store_words(initial);
    }
    SeqlockCell(const SeqlockCell&) = delete;
    SeqlockCell& operator=(const SeqlockCell&) = delete;
    SeqlockCell& operator=(SeqlockCell&&) = delete;

    // The ONE writer; never waits. Returns the new generation.
    uint64_t publish(const T& value) {
        const uint64_t before = m_seq.fetch_add(1, std::memory_order_acq_rel);   // odd: a publish is in progress
        store_words(value);
        const uint64_t after = before + 2;
        m_seq.store(after, std::memory_order_release);                            // even again: the value is whole
        return after / 2;
    }

    // Any reader; always a whole value of one publish, never a mix of two. Retries while a publish is in progress or happened during the copy.
    Snapshot read() const {
        Snapshot out;
        for (;;) {
            const uint64_t first = m_seq.load(std::memory_order_acquire);
            if ((first & uint64_t{1}) != 0)
                continue;   // a publish is in progress
            load_words(out.value);
            const uint64_t second = m_seq.load(std::memory_order_acquire);
            if (second == first) {
                out.generation = first / 2;
                return out;
            }
        }
    }

private:
    static constexpr size_t WORDS = (sizeof(T) + 7) / 8;

    // The bytes of the value in words of 8 (the last word zero-padded); release stores.
    void store_words(const T& value) {
        const uint8_t* bytes = reinterpret_cast<const uint8_t*>(&value);
        for (size_t w = 0; w < WORDS; w++) {
            uint64_t word = 0;
            const size_t n = sizeof(T) - 8 * w < 8 ? sizeof(T) - 8 * w : 8;
            memcpy(&word, bytes + 8 * w, n);
            m_words[w].store(word, std::memory_order_release);
        }
    }

    // Acquire loads of every word, copied into the bytes of value (a torn copy is detected by the caller and retried).
    void load_words(T& value) const {
        uint8_t* bytes = reinterpret_cast<uint8_t*>(&value);
        for (size_t w = 0; w < WORDS; w++) {
            const uint64_t word = m_words[w].load(std::memory_order_acquire);
            const size_t n = sizeof(T) - 8 * w < 8 ? sizeof(T) - 8 * w : 8;
            memcpy(bytes + 8 * w, &word, n);
        }
    }

    std::atomic<uint64_t> m_seq;            // odd while a publish is in progress; generation = m_seq / 2
    std::atomic<uint64_t> m_words[WORDS];   // the value, word by word
};

}  // namespace modem

#endif
