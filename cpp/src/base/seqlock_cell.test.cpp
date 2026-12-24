// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SeqlockCell<T> (cpp-style-guide.md 3.8 section 5.10; task 0095 D.1): publish, read and the generation in one thread; a value whose size is not a
// multiple of 8 bytes; and the two-thread stress test (a reader never sees a torn value while the writer publishes in a loop), which is the test
// the TSan build runs (python3 cpp/build.py tsan, then modem_tests --suite SeqlockCell). Task 0095 D: with the second sequence check of read()
// removed (a planted fault, then restored), the stress test reports torn values.
#include "base/seqlock_cell.h"

#include <atomic>
#include <cstdint>
#include <string>
#include <thread>
#include <type_traits>

#include "base/closed_types.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

// 32 words: a reader that copies while the writer stores sees parts of two publishes unless the cell detects it.
struct Wide {
    uint64_t words[32];
    int32_t tag;
};

Wide wide_of(uint64_t generation) {
    Wide w;
    for (int32_t i = 0; i < 32; i++)
        w.words[i] = generation * 1000 + static_cast<uint64_t>(i);
    w.tag = static_cast<int32_t>(generation & 0x7FFFFFFF);
    return w;
}

// 11 bytes: the last word is padded
struct Odd {
    uint8_t bytes[11];
};

struct WithClosed {
    AddressHash hash;
    DeviceSampleCount delay;
};

}  // namespace

static_assert(!std::is_copy_constructible<SeqlockCell<Wide>>::value, "a cell is not copied");

static TestSuite seqlock_suite("SeqlockCell", [](Tester& it) {
    it("the initial value has generation 0, each publish returns the next generation and read gives the newest value", [] {
        SeqlockCell<Wide> cell(wide_of(0));
        auto s0 = cell.read();
        expect_equals("initial generation", 0, s0.generation);
        expect_equals("initial word 5", 5, s0.value.words[5]);
        expect_equals("publish 1", 1, cell.publish(wide_of(1)));
        expect_equals("publish 2", 2, cell.publish(wide_of(2)));
        auto s2 = cell.read();
        expect_equals("generation after two publishes", 2, s2.generation);
        expect_equals("word 31 of publish 2", 2031, s2.value.words[31]);
        expect_equals("tag of publish 2", 2, s2.value.tag);
        auto again = cell.read();
        expect_equals("a read changes nothing", 2, again.generation);
    });
    it("a value of a size that is not a multiple of 8 bytes and a value with closed types come back whole", [] {
        Odd odd;
        for (int32_t i = 0; i < 11; i++)
            odd.bytes[i] = static_cast<uint8_t>(200 + i);
        SeqlockCell<Odd> cell(odd);
        auto s = cell.read();
        for (int32_t i = 0; i < 11; i++)
            expect_equals("byte " + std::to_string(i), 200 + i, s.value.bytes[i]);
        SeqlockCell<WithClosed> closed(WithClosed{AddressHash(0xBEEF), DeviceSampleCount(int64_t{1} << 40)});
        expect_equals("generation", 1, closed.publish(WithClosed{AddressHash(0x1234), DeviceSampleCount(-5)}));
        auto c = closed.read();
        expect_true("hash", c.value.hash == AddressHash(0x1234));
        expect_equals("delay", -5, c.value.delay.count());
    });
    it("a reader thread never sees a torn value while a writer publishes in a loop", [] {
        const uint64_t publishes = 20000;
        SeqlockCell<Wide> cell(wide_of(0));
        std::atomic<bool> done(false);
        uint64_t reads = 0, torn = 0, backwards = 0, mismatched = 0;
        std::thread reader([&] {
            uint64_t last = 0;
            while (!done.load(std::memory_order_acquire)) {
                auto s = cell.read();
                reads++;
                const uint64_t g = s.value.words[0] / 1000;
                bool whole = s.value.tag == static_cast<int32_t>(g & 0x7FFFFFFF);
                for (int32_t i = 0; i < 32; i++)
                    whole = whole && s.value.words[i] == g * 1000 + static_cast<uint64_t>(i);
                if (!whole)
                    torn++;
                if (g != s.generation)
                    mismatched++;
                if (s.generation < last)
                    backwards++;
                last = s.generation;
            }
        });
        for (uint64_t g = 1; g <= publishes; g++)
            cell.publish(wide_of(g));
        done.store(true, std::memory_order_release);
        reader.join();
        expect_equals("torn values seen by the reader", 0, torn);
        expect_equals("snapshots whose generation is not the value's", 0, mismatched);
        expect_equals("generations going backwards", 0, backwards);
        expect_true("the reader read while the writer published (" + std::to_string(reads) + " reads)", reads > 0);
        expect_equals("the last generation", publishes, cell.read().generation);
    });
});
