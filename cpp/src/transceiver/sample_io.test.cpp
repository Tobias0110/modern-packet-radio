// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SampleIo (task 0096 A, back end NONE): push_rx moves the device counter, an RX ring without room is counted and changes nothing, pull_tx delivers silence
// where nothing is placed and the placed samples where there are, skip_tx only moves forward, a bad capacity is refused.
#include "transceiver/sample_io.h"

#include <chrono>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <unistd.h>
#include <utility>
#include <vector>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/span.h"
#include "test_framework.h"
#include "transceiver/monotonic_clock.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

SampleIo make_io(int32_t rx, int32_t tx) { return assert_ok("SampleIo", SampleIo::create(SampleIoConfig{IoBackend::NONE, rx, tx})); }

Buffer<Cf> ramp(int32_t n, float first) {
    Buffer<Cf> x = assert_ok("ramp", Buffer<Cf>::create(n));
    for (int32_t i = 0; i < n; i++)
        x[i] = Cf(first + static_cast<float>(i), -first - static_cast<float>(i));
    return x;
}

// A temporary file (removed by the destructor) holding complex64 samples, or only a name for an output file.
struct TempFile {
    std::string path;
    TempFile() {
        char name[] = "/tmp/sample_io_test_XXXXXX";
        const int32_t fd = mkstemp(name);
        assert_true("mkstemp", fd >= 0);
        close(fd);
        path = name;
    }
    ~TempFile() { unlink(path.c_str()); }
    TempFile(const TempFile&) = delete;
    TempFile& operator=(const TempFile&) = delete;
    void write(const std::vector<Cf>& samples) const {
        FILE* f = fopen(path.c_str(), "wb");
        assert_true("fopen", f != nullptr);
        if (!samples.empty())
            fwrite(samples.data(), sizeof(Cf), samples.size(), f);
        fclose(f);
    }
    std::vector<Cf> read() const {
        std::vector<Cf> out;
        FILE* f = fopen(path.c_str(), "rb");
        assert_true("fopen", f != nullptr);
        Cf x;
        while (fread(&x, sizeof x, 1, f) == 1)
            out.push_back(x);
        fclose(f);
        return out;
    }
};

std::vector<Cf> numbered(int32_t n) {
    std::vector<Cf> x;
    for (int32_t i = 0; i < n; i++)
        x.push_back(Cf(static_cast<float>(i), -static_cast<float>(i)));
    return x;
}

SampleIoConfig file_config(int32_t ring, int32_t block, const TempFile* rx, const TempFile* tx) {
    SampleIoConfig c{IoBackend::FILE, ring, 1000};
    c.device_rate = 150000;
    c.block = block;
    if (rx != nullptr)
        assert_true("rx path", set_io_path(c.rx_path, rx->path.c_str()));
    if (tx != nullptr)
        assert_true("tx path", set_io_path(c.tx_path, tx->path.c_str()));
    return c;
}

}  // namespace

static TestSuite sample_io_suite("SampleIo", [](Tester& it) {
    it("the backend has a name; a capacity below 1 is refused", [] {
        expect_equals("NONE", std::string("NONE"), std::string(status_name(IoBackend::NONE)));
        expect_error("rx 0", ErrorCode::SIZE_OUT_OF_RANGE, SampleIo::create(SampleIoConfig{IoBackend::NONE, 0, 10}));
        expect_error("tx 0", ErrorCode::SIZE_OUT_OF_RANGE, SampleIo::create(SampleIoConfig{IoBackend::NONE, 10, 0}));
    });
    it("push_rx counts the delivered samples in the device counter and the ring hands them to its consumer in order", [] {
        SampleIo io = make_io(100, 100);
        expect_true("backend", io.backend() == IoBackend::NONE);
        expect_equals("counter at the start", 0, io.counter().index());
        Buffer<Cf> a = ramp(10, 1.0f);
        expect_true("push 10", io.push_rx(a.const_span()));
        expect_equals("counter", 10, io.counter().index());
        Buffer<Cf> b = ramp(5, 100.0f);
        expect_true("push 5", io.push_rx(b.const_span()));
        expect_equals("counter", 15, io.counter().index());
        expect_equals("available", 15, io.rx_ring().available());
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(15));
        expect_equals("read", 15, io.rx_ring().read(out.span()));
        for (int32_t i = 0; i < 10; i++)
            expect_true("first push, sample " + std::to_string(i), out[i] == a[i]);
        for (int32_t i = 0; i < 5; i++)
            expect_true("second push, sample " + std::to_string(i), out[10 + i] == b[i]);
        expect_equals("no overflow", 0, io.rx_overflows());
        expect_true("an empty push is accepted and counts nothing", io.push_rx(Span<const Cf>()));
        expect_equals("counter", 15, io.counter().index());
        expect_equals("no overflow from an empty push", 0, io.rx_overflows());
    });
    it("an RX ring without room for all samples: nothing written, counter unchanged, rx_overflows counted; after a read it fits", [] {
        SampleIo io = make_io(20, 20);
        Buffer<Cf> a = ramp(15, 1.0f);
        expect_true("push 15", io.push_rx(a.const_span()));
        Buffer<Cf> b = ramp(10, 50.0f);
        expect_true("10 more do not fit (5 free)", !io.push_rx(b.const_span()));
        expect_equals("counter unchanged", 15, io.counter().index());
        expect_equals("available unchanged", 15, io.rx_ring().available());
        expect_equals("one overflow", 1, io.rx_overflows());
        expect_true("again", !io.push_rx(b.const_span()));
        expect_equals("two overflows", 2, io.rx_overflows());
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(15));
        expect_equals("read", 15, io.rx_ring().read(out.span()));
        expect_true("now it fits", io.push_rx(b.const_span()));
        expect_equals("counter", 25, io.counter().index());
        expect_equals("overflows stay counted", 2, io.rx_overflows());
    });
    it("pull_tx delivers zeros where nothing is placed and the placed samples where there are", [] {
        SampleIo io = make_io(20, 100);
        Buffer<Cf> burst = ramp(5, 1.0f);
        expect_true("placed", io.tx_ring().place(DeviceSample(20), burst.const_span()) == TxPlaceStatus::PLACED);
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(30));
        for (int32_t i = 0; i < 30; i++)
            out[i] = Cf(7.0f, 7.0f);   // pull_tx must overwrite every sample
        io.pull_tx(out.span());
        for (int32_t i = 0; i < 30; i++) {
            if (i >= 20 && i < 25)
                expect_true("placed sample " + std::to_string(i), out[i] == burst[i - 20]);
            else
                expect_true("silence at " + std::to_string(i), out[i] == Cf(0.0f, 0.0f));
        }
        expect_equals("the read position advanced", 30, io.tx_ring().read_position().index());
        Buffer<Cf> more = assert_ok("more", Buffer<Cf>::create(10));
        io.pull_tx(more.span());
        for (int32_t i = 0; i < 10; i++)
            expect_true("silence after the burst " + std::to_string(i), more[i] == Cf(0.0f, 0.0f));
        expect_equals("the read position", 40, io.tx_ring().read_position().index());
    });
    it("skip_tx only moves the TX read position forward, without delivering samples", [] {
        SampleIo io = make_io(20, 100);
        io.skip_tx(DeviceSample(50));
        expect_equals("forward", 50, io.tx_ring().read_position().index());
        io.skip_tx(DeviceSample(30));
        expect_equals("backward changes nothing", 50, io.tx_ring().read_position().index());
        io.skip_tx(DeviceSample(50));
        expect_equals("the same position changes nothing", 50, io.tx_ring().read_position().index());
        Buffer<Cf> burst = ramp(4, 1.0f);
        expect_true("a position behind the read position is refused", io.tx_ring().place(DeviceSample(40), burst.const_span()) == TxPlaceStatus::BEFORE_READ_POSITION);
        expect_true("at the read position it is placed", io.tx_ring().place(DeviceSample(50), burst.const_span()) == TxPlaceStatus::PLACED);
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(4));
        io.pull_tx(out.span());
        for (int32_t i = 0; i < 4; i++)
            expect_true("sample " + std::to_string(i), out[i] == burst[i]);
        expect_equals("the RX counter is not touched by the TX side", 0, io.counter().index());
    });
    it("a moved SampleIo keeps counter, overflows and the ring contents", [] {
        SampleIo a = make_io(10, 10);
        Buffer<Cf> x = ramp(8, 1.0f);
        expect_true("push", a.push_rx(x.const_span()));
        expect_true("overflow", !a.push_rx(x.const_span()));
        SampleIo b(std::move(a));
        expect_equals("counter", 8, b.counter().index());
        expect_equals("overflows", 1, b.rx_overflows());
        expect_equals("available", 8, b.rx_ring().available());
    });

    it("FILE back end: invalid configurations are refused (block, ring of fewer than two blocks, a missing file, an over-long path)", [] {
        TempFile rx;
        SampleIoConfig c = file_config(300, 0, &rx, nullptr);
        expect_error("block 0", ErrorCode::SIZE_OUT_OF_RANGE, SampleIo::create(c));
        c = file_config(150, 100, &rx, nullptr);
        expect_error("ring of 1.5 blocks", ErrorCode::SIZE_OUT_OF_RANGE, SampleIo::create(c));
        c = file_config(300, 100, nullptr, nullptr);
        assert_true("path", set_io_path(c.rx_path, "/nonexistent-dir/none.cf32"));
        expect_error("missing RX file", ErrorCode::SYSTEM_CALL_FAILED, SampleIo::create(c));
        c = file_config(300, 100, &rx, nullptr);
        assert_true("path", set_io_path(c.tx_path, "/nonexistent-dir/out.cf32"));
        expect_error("TX file in a missing directory", ErrorCode::SYSTEM_CALL_FAILED, SampleIo::create(c));
        char text[IO_PATH_MAX + 10];
        for (int32_t i = 0; i < IO_PATH_MAX + 9; i++)
            text[i] = 'a';
        text[IO_PATH_MAX + 9] = 0;
        char dest[IO_PATH_MAX];
        expect_true("a path of IO_PATH_MAX characters does not fit", !set_io_path(dest, text));
        expect_equals("its name", std::string("FILE"), std::string(status_name(IoBackend::FILE)));
        expect_equals("status name", std::string("WAITING"), std::string(status_name(IoServiceStatus::WAITING)));
    });
    it("FILE back end, as fast as possible: blocks in order and none lost; WAITING while the ring is full; the counter counts what was pushed; a partial block at the end is dropped, then ENDED", [] {
        TempFile rx;
        rx.write(numbered(1050));   // ten whole blocks of 100 and 50 left over
        SampleIo io = assert_ok("io", SampleIo::create(file_config(250, 100, &rx, nullptr)));
        expect_true("MOVED 1", assert_ok("s1", io.service()) == IoServiceStatus::MOVED);
        expect_true("MOVED 2", assert_ok("s2", io.service()) == IoServiceStatus::MOVED);
        expect_true("the ring has 50 free: WAITING", assert_ok("s3", io.service()) == IoServiceStatus::WAITING);
        expect_equals("counter", 200, io.counter().index());
        expect_equals("WAITING is not an overflow (nothing was lost)", 0, io.rx_overflows());
        std::vector<Cf> got;
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(100));
        int32_t guard = 0;
        while (!io.ended() && guard++ < 100) {
            while (io.rx_ring().available() >= 100) {
                io.rx_ring().read(out.span());
                for (ptrdiff_t i = 0; i < out.size(); i++)
                    got.push_back(out[i]);
            }
            const IoServiceStatus st = assert_ok("service", io.service());
            if (st == IoServiceStatus::ENDED)
                break;
        }
        while (io.rx_ring().available() >= 100) {
            io.rx_ring().read(out.span());
            for (ptrdiff_t i = 0; i < out.size(); i++)
                got.push_back(out[i]);
        }
        assert_equals("ten blocks reached the consumer", 1000, static_cast<int64_t>(got.size()));
        bool in_order = true;
        for (int32_t i = 0; i < 1000; i++)
            in_order = in_order && got[static_cast<size_t>(i)] == Cf(static_cast<float>(i), -static_cast<float>(i));
        expect_true("every sample once and in order (a block that had to wait was kept, not read again)", in_order);
        expect_equals("counter", 1000, io.counter().index());
        expect_true("ended", io.ended());
        expect_true("ENDED stays", assert_ok("again", io.service()) == IoServiceStatus::ENDED);
        expect_equals("counter after the end", 1000, io.counter().index());
        expect_equals("ten periods", 10, io.periods());
        expect_equals("the TX read position followed the counter (a duplex stream)", 1000, io.tx_ring().read_position().index());
    });
    it("FILE back end, loop: the stream continues at the start of the file; an empty file with loop ends instead of spinning; an empty path is silence without end", [] {
        TempFile rx;
        rx.write(numbered(150));
        SampleIoConfig c = file_config(1000, 100, &rx, nullptr);
        c.loop = true;
        SampleIo io = assert_ok("io", SampleIo::create(c));
        for (int32_t i = 0; i < 4; i++)
            expect_true("MOVED", assert_ok("service", io.service()) == IoServiceStatus::MOVED);
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(400));
        expect_equals("read", 400, io.rx_ring().read(out.span()));
        bool seamless = true;
        for (int32_t i = 0; i < 400; i++)
            seamless = seamless && out[i] == Cf(static_cast<float>(i % 150), -static_cast<float>(i % 150));
        expect_true("sample i is i mod 150 across the wrap", seamless);
        expect_true("not ended", !io.ended());
        TempFile empty;
        empty.write(std::vector<Cf>());
        SampleIoConfig e = file_config(1000, 100, &empty, nullptr);
        e.loop = true;
        SampleIo ie = assert_ok("io", SampleIo::create(e));
        expect_true("an empty file with loop ends", assert_ok("service", ie.service()) == IoServiceStatus::ENDED);
        SampleIo is = assert_ok("io", SampleIo::create(file_config(1000, 100, nullptr, nullptr)));
        for (int32_t i = 0; i < 9; i++) {
            expect_true("silence MOVED", assert_ok("service", is.service()) == IoServiceStatus::MOVED);
            Buffer<Cf> b = assert_ok("b", Buffer<Cf>::create(100));
            is.rx_ring().read(b.span());
            expect_true("zeros", b[0] == Cf(0.0f, 0.0f) && b[99] == Cf(0.0f, 0.0f));
        }
        expect_true("silence never ends", !is.ended());
    });
    it("FILE back end, TX: the TX ring's samples go to the TX file block by block; set_mute makes the next blocks silence while the read position still advances", [] {
        TempFile tx;
        SampleIo io = assert_ok("io", SampleIo::create(file_config(1000, 100, nullptr, &tx)));
        Buffer<Cf> burst = assert_ok("burst", Buffer<Cf>::create(30));
        for (ptrdiff_t i = 0; i < burst.size(); i++)
            burst[i] = Cf(1.0f + static_cast<float>(i), 2.0f);
        expect_true("placed at 120", io.tx_ring().place(DeviceSample(120), burst.const_span()) == TxPlaceStatus::PLACED);
        Buffer<Cf> burst2 = assert_ok("burst2", Buffer<Cf>::create(30));
        for (ptrdiff_t i = 0; i < burst2.size(); i++)
            burst2[i] = Cf(9.0f, 9.0f);
        expect_true("placed at 250", io.tx_ring().place(DeviceSample(250), burst2.const_span()) == TxPlaceStatus::PLACED);
        assert_ok("p1", io.service());
        assert_ok("p2", io.service());
        io.set_mute(true);
        assert_ok("p3", io.service());   // the block 200 .. 299 holds the second burst: muted
        assert_ok("p4", io.service());
        expect_equals("the read position advanced by four blocks", 400, io.tx_ring().read_position().index());
        const std::vector<Cf> file = tx.read();
        assert_equals("four blocks in the file", 400, static_cast<int64_t>(file.size()));
        bool first = true, second_muted = true, silence = true;
        for (int32_t i = 0; i < 400; i++) {
            if (i >= 120 && i < 150)
                first = first && file[static_cast<size_t>(i)] == burst[i - 120];
            else if (i >= 250 && i < 280)
                second_muted = second_muted && file[static_cast<size_t>(i)] == Cf(0.0f, 0.0f);
            else
                silence = silence && file[static_cast<size_t>(i)] == Cf(0.0f, 0.0f);
        }
        expect_true("the first burst is in the file at its position", first);
        expect_true("the second burst, placed but muted, is silence in the file", second_muted);
        expect_true("silence elsewhere", silence);
        expect_equals("no write errors", 0, io.tx_write_errors());
    });
    it("FILE back end, tap: the first RX samples pushed and the first TX samples delivered are copied (no device words); written after the run", [] {
        TempFile rx;
        rx.write(numbered(500));
        SampleIoConfig c = file_config(1000, 100, &rx, nullptr);
        c.rx_tap_samples = 250;
        c.tx_tap_samples = 150;
        c.tx_dc_i = 0.5f;
        SampleIo io = assert_ok("io", SampleIo::create(c));
        for (int32_t p = 0; p < 4; p++)
            assert_ok("period", io.service());
        assert_equals("rx tapped", 250, io.rx_tapped());
        assert_equals("tx tapped", 150, io.tx_tapped());
        TempFile prefix;
        assert_ok("write", io.write_taps(prefix.path.c_str()));
        TempFile rx_out, tx_out;
        rx_out.path = prefix.path + "_rx.cf32";
        tx_out.path = prefix.path + "_tx.cf32";
        const std::vector<Cf> got_rx = rx_out.read();
        const std::vector<Cf> got_tx = tx_out.read();
        assert_equals("rx size", 250, static_cast<int64_t>(got_rx.size()));
        assert_equals("tx size", 150, static_cast<int64_t>(got_tx.size()));
        expect_true("rx sample 249", got_rx[249] == Cf(249.0f, -249.0f));
        expect_true("tx sample is the offset", got_tx[149] == Cf(0.5f, 0.0f));
        FILE* none = fopen((prefix.path + "_txwords.s32").c_str(), "rb");
        expect_true("no words file for FILE", none == nullptr);
        if (none != nullptr)
            fclose(none);
    });
    it("FILE back end, real time: a period ends when a device at the rate would have delivered it", [] {
        SampleIoConfig c = file_config(3000, 1500, nullptr, nullptr);   // 10 ms per block at 150 kS/s
        c.realtime = true;
        SampleIo io = assert_ok("io", SampleIo::create(c));
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(1500));
        const auto t0 = std::chrono::steady_clock::now();
        for (int32_t i = 0; i < 6; i++) {
            expect_true("MOVED", assert_ok("service", io.service()) == IoServiceStatus::MOVED);
            io.rx_ring().read(out.span());
        }
        const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        expect_true("six periods of 10 ms take at least 55 ms (the first period ends at t0 + 10 ms)", ms >= 55.0);
        expect_true("and not much more (below 400 ms)", ms < 400.0);
    });
    it("counter-to-time map: never published for NONE; FILE in real time stamps (counter after the period, the period's scheduled end); as fast as possible stamps the push", [] {
        SampleIo none = make_io(64, 64);
        expect_true("NONE: not valid", !none.time_map()->read().value.valid());
        expect_equals("generation 0", 0, static_cast<int64_t>(none.time_map()->read().generation));
        SampleIoConfig c = file_config(3000, 1500, nullptr, nullptr);   // 10 ms per block at 150 kS/s
        c.realtime = true;
        SampleIo io = assert_ok("io", SampleIo::create(c));
        Buffer<Cf> out = assert_ok("out", Buffer<Cf>::create(1500));
        expect_true("before the first period: not valid", !io.time_map()->read().value.valid());
        int64_t previous = 0;
        for (int32_t i = 1; i <= 4; i++) {
            expect_true("MOVED", assert_ok("service", io.service()) == IoServiceStatus::MOVED);
            io.rx_ring().read(out.span());
            const CounterTimeMap m = io.time_map()->read().value;
            expect_true("valid", m.valid());
            expect_equals("the counter after the period", 1500 * i, m.counter);
            expect_equals("one generation per period", i, static_cast<int64_t>(io.time_map()->read().generation));
            if (i > 1)
                expect_equals("the stamps are one period (10 ms) apart", 10000000, m.mono_ns - previous);
            previous = m.mono_ns;
            expect_true("the service returned at the scheduled end, not earlier (a little later by the timer)", monotonic_ns() >= m.mono_ns);
            expect_true("and within 50 ms of it", monotonic_ns() - m.mono_ns < 50000000);
        }
        SampleIoConfig fast = file_config(3000, 1500, nullptr, nullptr);
        SampleIo quick = assert_ok("io", SampleIo::create(fast));
        const int64_t before = monotonic_ns();
        expect_true("MOVED", assert_ok("service", quick.service()) == IoServiceStatus::MOVED);
        const CounterTimeMap f = quick.time_map()->read().value;
        expect_true("as fast as possible: the time of the push", f.valid() && f.mono_ns >= before && f.mono_ns <= monotonic_ns());
        expect_equals("counter", 1500, f.counter);
    });
});
