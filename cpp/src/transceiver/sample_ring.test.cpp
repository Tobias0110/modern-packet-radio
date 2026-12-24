// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// RxRing and TxRing (task 0096 A): all-or-nothing writes, wrap-around, the refusal statuses of place(), the zero-filled gap (also over stale storage after a
// wrap), silence beyond what was placed, skip_to, and one two-thread test each (the TSan build runs them: modem_tests --suite SampleRing).
#include "transceiver/sample_ring.h"

#include <algorithm>
#include <atomic>
#include <complex>
#include <thread>
#include <vector>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/span.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

using Cf = std::complex<float>;

// Sample n of the test stream: both parts are exact in float up to 2^24.
Cf sample_of(int64_t n) { return Cf(static_cast<float>(n % 1000003), static_cast<float>(-(n % 4099))); }

void fill(std::vector<Cf>& v, int64_t first) {
    for (size_t i = 0; i < v.size(); i++)
        v[i] = sample_of(first + static_cast<int64_t>(i));
}

Span<const Cf> cspan(const std::vector<Cf>& v) { return Span<const Cf>(v.data(), static_cast<ptrdiff_t>(v.size())); }
Span<Cf> span(std::vector<Cf>& v) { return Span<Cf>(v.data(), static_cast<ptrdiff_t>(v.size())); }

}  // namespace

static TestSuite sample_ring_suite("SampleRing", [](Tester& it) {
    it("RxRing: a capacity below 1 is refused; a write is all or nothing; a read returns what is there", [] {
        expect_true("capacity 0", RxRing::create(0).is_error());
        RxRing ring = assert_ok("ring", RxRing::create(10));
        std::vector<Cf> in(6), out(20);
        fill(in, 0);
        expect_equals("write 6", 6, ring.write(cspan(in)));
        expect_equals("available", 6, ring.available());
        expect_equals("a second block of 6 does not fit: nothing is written", 0, ring.write(cspan(in)));
        expect_equals("available after the refusal", 6, ring.available());
        std::vector<Cf> four(4);
        fill(four, 6);
        expect_equals("4 fit exactly", 4, ring.write(cspan(four)));
        expect_equals("full", 10, ring.available());
        expect_equals("read of 20 returns the 10 there", 10, ring.read(span(out)));
        bool same = true;
        for (int64_t i = 0; i < 10; i++)
            same = same && out[static_cast<size_t>(i)] == sample_of(i);
        expect_true("content in order", same);
        expect_equals("empty", 0, ring.read(span(out)));
    });
    it("RxRing: samples wrap around the end of the storage in order", [] {
        RxRing ring = assert_ok("ring", RxRing::create(7));
        std::vector<Cf> in(5), out(5);
        int64_t next = 0, expected = 0;
        bool same = true;
        for (int32_t round = 0; round < 20; round++) {
            fill(in, next);
            expect_equals("write", 5, ring.write(cspan(in)));
            next += 5;
            expect_equals("read", 5, ring.read(span(out)));
            for (int64_t i = 0; i < 5; i++)
                same = same && out[static_cast<size_t>(i)] == sample_of(expected + i);
            expected += 5;
        }
        expect_true("content over 20 wraps", same);
    });
    it("RxRing two threads: 200000 samples arrive once, in order", [] {
        constexpr int64_t TOTAL = 200000;
        RxRing ring = assert_ok("ring", RxRing::create(1000));
        std::thread producer([&] {
            std::vector<Cf> block;
            int64_t next = 0;
            int64_t round = 0;
            while (next < TOTAL) {
                const int64_t n = std::min<int64_t>(1 + (round * 37) % 100, TOTAL - next);
                block.resize(static_cast<size_t>(n));
                fill(block, next);
                while (ring.write(cspan(block)) == 0)
                    std::this_thread::yield();
                next += n;
                round++;
            }
        });
        std::vector<Cf> out(77);
        int64_t got = 0;
        int64_t wrong = 0;
        while (got < TOTAL) {
            const int32_t n = ring.read(span(out));
            if (n == 0)
                std::this_thread::yield();
            for (int32_t i = 0; i < n; i++)
                if (out[static_cast<size_t>(i)] != sample_of(got + i))
                    wrong++;
            got += n;
        }
        producer.join();
        expect_equals("samples with wrong content or order", 0, wrong);
    });
    it("TxRing: the status names and the success", [] {
        expect_equals("PLACED", std::string("PLACED"), std::string(status_name(TxPlaceStatus::PLACED)));
        expect_equals("BEYOND_CAPACITY", std::string("BEYOND_CAPACITY"), std::string(status_name(TxPlaceStatus::BEYOND_CAPACITY)));
        expect_true("PLACED succeeds", status_succeeded(TxPlaceStatus::PLACED));
        expect_true("OVERLAPS_PLACED does not", !status_succeeded(TxPlaceStatus::OVERLAPS_PLACED));
        expect_true("BEFORE_READ_POSITION does not", !status_succeeded(TxPlaceStatus::BEFORE_READ_POSITION));
        expect_true("capacity 0 is refused", TxRing::create(0).is_error());
    });
    it("TxRing: placed samples are read at their positions, silence elsewhere, the read position advances", [] {
        TxRing ring = assert_ok("ring", TxRing::create(32, DeviceSample(100)));
        expect_equals("read position", 100, ring.read_position().index());
        expect_equals("placed_end of an empty ring", 100, ring.placed_end().index());
        std::vector<Cf> in(5), out(12);
        fill(in, 100);
        expect_true("place at 103", ring.place(DeviceSample(103), cspan(in)) == TxPlaceStatus::PLACED);
        expect_equals("placed_end", 108, ring.placed_end().index());
        ring.read(span(out));
        bool right = true;
        for (int64_t i = 0; i < 12; i++) {
            const Cf expect = (i >= 3 && i < 8) ? sample_of(100 + (i - 3)) : Cf(0, 0);
            right = right && out[static_cast<size_t>(i)] == expect;
        }
        expect_true("3 silent, 5 placed, 4 silent", right);
        expect_equals("read position after 12", 112, ring.read_position().index());
        expect_equals("placed_end never behind the read position", 112, ring.placed_end().index());
    });
    it("TxRing: refusals write nothing", [] {
        TxRing ring = assert_ok("ring", TxRing::create(16, DeviceSample(0)));
        std::vector<Cf> in(4), out(8);
        fill(in, 0);
        expect_true("place at 4", ring.place(DeviceSample(4), cspan(in)) == TxPlaceStatus::PLACED);   // placed 4 .. 7
        expect_true("overlap", ring.place(DeviceSample(6), cspan(in)) == TxPlaceStatus::OVERLAPS_PLACED);
        expect_true("directly adjacent is fine", ring.place(DeviceSample(8), cspan(in)) == TxPlaceStatus::PLACED);   // 8 .. 11
        expect_true("beyond the capacity", ring.place(DeviceSample(14), cspan(in)) == TxPlaceStatus::BEYOND_CAPACITY);   // ends at 18 > 0 + 16
        expect_true("exactly at the capacity", ring.place(DeviceSample(12), cspan(in)) == TxPlaceStatus::PLACED);        // ends at 16
        expect_equals("placed_end after the refusals", 16, ring.placed_end().index());
        ring.read(span(out));   // 0 .. 7
        expect_true("before the read position", ring.place(DeviceSample(7), cspan(in)) == TxPlaceStatus::BEFORE_READ_POSITION);
        expect_true("before the read position wins over overlap", ring.place(DeviceSample(2), cspan(in)) == TxPlaceStatus::BEFORE_READ_POSITION);
        std::vector<Cf> rest(8);
        ring.read(span(rest));   // 8 .. 15: what was refused did not change it
        bool right = true;
        for (int64_t i = 0; i < 8; i++)
            right = right && rest[static_cast<size_t>(i)] == (i < 4 ? sample_of(i) : sample_of(i - 4));
        expect_true("the placed content is intact", right);
        expect_true("an empty place is PLACED", ring.place(DeviceSample(0), Span<const Cf>()) == TxPlaceStatus::PLACED);
    });
    it("TxRing: a gap is zero-filled even over stale samples of an earlier lap", [] {
        TxRing ring = assert_ok("ring", TxRing::create(16, DeviceSample(0)));
        std::vector<Cf> in(12), out(12);
        fill(in, 1);
        expect_true("place 0 .. 11", ring.place(DeviceSample(0), cspan(in)) == TxPlaceStatus::PLACED);
        ring.read(span(out));   // read position 12; the storage still holds the old samples
        std::vector<Cf> four(4);
        fill(four, 500);
        expect_true("place at 20 leaves the gap 12 .. 19", ring.place(DeviceSample(20), cspan(four)) == TxPlaceStatus::PLACED);
        ring.read(span(out));   // 12 .. 23
        bool right = true;
        for (int64_t i = 0; i < 12; i++)
            right = right && out[static_cast<size_t>(i)] == (i >= 8 ? sample_of(500 + (i - 8)) : Cf(0, 0));
        expect_true("8 zeros, then the placed block", right);
    });
    it("TxRing: skip_to moves the read position forward only", [] {
        TxRing ring = assert_ok("ring", TxRing::create(16, DeviceSample(0)));
        std::vector<Cf> in(4), out(4);
        fill(in, 1);
        expect_true("place 2 .. 5", ring.place(DeviceSample(2), cspan(in)) == TxPlaceStatus::PLACED);
        ring.skip_to(DeviceSample(4));
        expect_equals("read position", 4, ring.read_position().index());
        ring.skip_to(DeviceSample(1));
        expect_equals("a position behind changes nothing", 4, ring.read_position().index());
        ring.read(span(out));   // 4 .. 7: samples 4, 5 of the placed block, then silence
        expect_true("sample 4", out[0] == sample_of(3));
        expect_true("sample 5", out[1] == sample_of(4));
        expect_true("silence after the block", out[2] == Cf(0, 0) && out[3] == Cf(0, 0));
        ring.skip_to(DeviceSample(40));
        expect_equals("skip beyond placed_end", 40, ring.read_position().index());
        expect_equals("placed_end follows the read position", 40, ring.placed_end().index());
        expect_true("place right at the new read position", ring.place(DeviceSample(40), cspan(in)) == TxPlaceStatus::PLACED);
        expect_true("place before it is late", ring.place(DeviceSample(39), cspan(in)) == TxPlaceStatus::BEFORE_READ_POSITION);
    });
    it("TxRing two threads: blocks placed with gaps arrive at their positions, gaps are silent", [] {
        constexpr int64_t TOTAL = 600000;
        constexpr int32_t GAP = 7;
        TxRing ring = assert_ok("ring", TxRing::create(1024, DeviceSample(0)));
        // The schedule of the producer, built beforehand so that the consumer knows which positions are gaps.
        std::vector<uint8_t> is_gap(static_cast<size_t>(TOTAL), 0);
        {
            int64_t pos = 0, block = 0;
            while (pos < TOTAL) {
                const int64_t gap = block % 5 == 0 ? GAP : 0;
                for (int64_t g = 0; g < gap && pos + g < TOTAL; g++)
                    is_gap[static_cast<size_t>(pos + g)] = 1;
                pos += gap + 50 + (block * 13) % 100;
                block++;
            }
        }
        std::atomic<int64_t> published(0);   // everything below this position has been placed
        std::thread producer([&] {
            std::vector<Cf> in;
            int64_t pos = 0, block = 0;
            while (pos < TOTAL) {
                const int64_t gap = block % 5 == 0 ? GAP : 0;
                const int64_t n = 50 + (block * 13) % 100;
                in.resize(static_cast<size_t>(n));
                fill(in, pos + gap);
                TxPlaceStatus status = ring.place(DeviceSample(pos + gap), cspan(in));
                while (status == TxPlaceStatus::BEYOND_CAPACITY) {
                    std::this_thread::yield();
                    status = ring.place(DeviceSample(pos + gap), cspan(in));
                }
                if (status != TxPlaceStatus::PLACED) {
                    expect_true("the producer's place succeeds", false);
                    return;
                }
                pos += gap + n;
                published.store(pos, std::memory_order_release);
                block++;
            }
        });
        std::vector<Cf> out(64);
        int64_t read = 0, wrong = 0;
        while (read + 64 <= TOTAL) {
            if (read + 64 > published.load(std::memory_order_acquire)) {
                std::this_thread::yield();
                continue;
            }
            ring.read(span(out));
            for (int64_t i = 0; i < 64; i++) {
                const int64_t p = read + i;
                const Cf expect = is_gap[static_cast<size_t>(p)] != 0 ? Cf(0, 0) : sample_of(p);
                if (out[static_cast<size_t>(i)] != expect)
                    wrong++;
            }
            read += 64;
        }
        producer.join();
        expect_equals("samples with wrong content or position", 0, wrong);
    });
});
