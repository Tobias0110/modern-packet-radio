// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The TX time base (task 0097, finding of E.3 run 2): the TX ring's read position is counter + tx_lead, so that a sample placed at ring position p is at the device's output when
// the counter reads p, not tx_lead later. FILE back end: the lead is a configuration value (default 0 = the former behaviour), the TX file shows the stream by ring position.
// ALSA back end against the fake PCM: the lead is the playback buffer (the prefill), a burst placed at p shows up in the loopback at p + the chip delay of the fake (5 samples) and
// not at p + the buffer, the read position is counter + lead after every period and again after a recovery. The layer with the HAT's fake front end and the fake PCM in real
// time: the driver goes ON before the burst's first sample is played and OFF after its last one, as the fake PCM played them.
#include <atomic>
#include <chrono>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <unistd.h>
#include <vector>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "fake_alsa_os.h"
#include "fake_hat_os.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "transceiver/burst_transceiver.h"
#include "transceiver/sample_io.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

constexpr int32_t RATE = 150000;
constexpr int32_t PERIOD = 128;
constexpr int32_t BUFFER = 3840;   // 20 ms of the ALSA rate (192000)
constexpr int32_t CHIP_DELAY = 5;  // the fake's loopback delay in frames (10 words)

void set_name(char (&dest)[ALSA_NAME_MAX], const char* text) {
    size_t i = 0;
    for (; text[i] != 0 && i + 1 < static_cast<size_t>(ALSA_NAME_MAX); i++)
        dest[i] = text[i];
    dest[i] = 0;
}

SampleIoConfig alsa_config(const fake_alsa::Fake& f) {
    SampleIoConfig c{IoBackend::ALSA, 65536, 65536};
    c.device_rate = RATE;
    c.alsa.os = f.os();
    set_name(c.alsa.capture_device, "hw:cap");
    set_name(c.alsa.playback_device, "hw:play");
    c.alsa.alsa_rate = 192000;
    return c;
}

Buffer<Cf> constant_burst(int32_t n) {
    Buffer<Cf> burst = assert_ok("burst", Buffer<Cf>::create(n));
    for (int32_t i = 0; i < n; i++)
        burst[i] = Cf(0.5f, 0.25f);
    return burst;
}

// The first and the last index in `stream` whose real part is above 0.4 (-1, -1: none).
void find_burst(const Buffer<Cf>& stream, int64_t& first, int64_t& last) {
    first = -1;
    last = -1;
    for (int32_t i = 0; i < stream.size(); i++) {
        if (stream[i].real() > 0.4f) {
            if (first < 0)
                first = i;
            last = i;
        }
    }
}

// One service() per period until the counter has passed `until`, the TX position checked after each.
void run_until(SampleIo& io, int64_t until, int64_t lead) {
    for (int32_t guard = 0; io.counter().index() < until && guard < 10000; guard++) {
        const IoServiceStatus s = assert_ok("service", io.service());
        expect_true("MOVED", s == IoServiceStatus::MOVED);
        expect_equals("the TX read position is counter + lead", io.counter().index() + lead, io.tx_ring().read_position().index());
    }
}

std::vector<uint8_t> read_file(const std::string& path) {
    std::vector<uint8_t> out;
    FILE* file = fopen(path.c_str(), "rb");
    assert_true("fopen", file != nullptr);
    uint8_t b[4096];
    size_t n;
    while ((n = fread(b, 1, sizeof b, file)) > 0)
        out.insert(out.end(), b, b + n);
    fclose(file);
    return out;
}

AddressHash hash_of(const char* t) {
    return assert_ok(std::string("callsign_hash of ") + t, callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t)))));
}

TxJob data_job(int64_t start, int32_t n_user) {
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = hash_of("OE3BBB");
    job.header.seq = 1;
    assert_ok("source", header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
    job.has_payload = true;
    job.mode = 6;
    job.rate = 0;
    job.n_user = n_user;
    for (int32_t i = 0; i < n_user; i++)
        job.user[i] = static_cast<uint8_t>((i * 37 + 5) & 0xFF);
    job.start = DeviceSample(start);
    job.id = 0;
    return job;
}

std::atomic<const BurstTransceiver*> g_live{nullptr};

int64_t counter_probe() {
    const BurstTransceiver* t = g_live.load();
    return t != nullptr ? t->device_counter().index() : 0;
}

}  // namespace

static TestSuite tx_lead_suite("TxLead", [](Tester& it) {
    it("FILE: the lead is a setting (0 = the former behaviour); the read position is counter + lead; the TX file starts with the queue and shows the stream by ring position; an early start is too late", [] {
        char name[] = "/tmp/tx_lead_file_XXXXXX";
        const int32_t fd = mkstemp(name);
        assert_true("mkstemp", fd >= 0);
        close(fd);
        const int32_t leads[2] = {0, 1000};
        for (int32_t lead : leads) {
            SampleIoConfig c{IoBackend::FILE, 65536, 65536};
            c.device_rate = RATE;
            c.block = PERIOD;
            c.tx_lead = lead;
            assert_true("path", set_io_path(c.tx_path, name));
            {
                SampleIo io = assert_ok("create", SampleIo::create(c));
                assert_equals("the lead", lead, io.tx_lead().count());
                assert_equals("the read position starts at the lead", lead, io.tx_ring().read_position().index());
                Buffer<Cf> burst = constant_burst(50);
                if (lead > 0)
                    expect_true("one sample before the read position: too late", io.tx_ring().place(DeviceSample(lead - 1), burst.const_span()) == TxPlaceStatus::BEFORE_READ_POSITION);
                expect_true("placed", io.tx_ring().place(DeviceSample(lead + 300), burst.const_span()) == TxPlaceStatus::PLACED);
                run_until(io, 800, lead);
            }
            const std::vector<uint8_t> bytes = read_file(name);
            const Cf* file = reinterpret_cast<const Cf*>(bytes.data());
            const int64_t n = static_cast<int64_t>(bytes.size() / sizeof(Cf));
            expect_equals("the file holds the queue and the stream: lead + the periods written", lead + 7 * PERIOD, n);
            for (int64_t i = 0; i < n; i++) {
                const bool inside = i >= lead + 300 && i < lead + 350;
                expect_true("file sample i is ring position i", inside ? file[i] == Cf(0.5f, 0.25f) : file[i] == Cf(0.0f, 0.0f));
            }
        }
        unlink(name);
        SampleIoConfig bad{IoBackend::FILE, 65536, 65536};
        bad.device_rate = RATE;
        bad.block = PERIOD;
        bad.tx_lead = -1;
        expect_error("negative lead", ErrorCode::SIZE_OUT_OF_RANGE, SampleIo::create(bad));
        SampleIoConfig step{IoBackend::NONE, 64, 64};
        step.tx_lead = 10;
        expect_error("step mode has no lead", ErrorCode::ARGUMENT_OUT_OF_RANGE, SampleIo::create(step));
        fake_alsa::Fake f;
        f.install();
        SampleIoConfig alsa = alsa_config(f);
        alsa.tx_lead = 10;
        expect_error("ALSA derives its lead", ErrorCode::ARGUMENT_OUT_OF_RANGE, SampleIo::create(alsa));
        SampleIo none = assert_ok("step", SampleIo::create(SampleIoConfig{IoBackend::NONE, 64, 64}));
        assert_equals("step mode: lead 0", 0, none.tx_lead().count());
    });
    it("ALSA: the lead is the playback buffer; a burst placed at ring position p is in the capture loopback at p + the chip delay, not at p + the buffer", [] {
        fake_alsa::Fake f;
        f.install();
        f.loop_delay_words = 2 * CHIP_DELAY;
        SampleIo io = assert_ok("create", SampleIo::create(alsa_config(f)));
        assert_equals("the lead is the buffer", BUFFER, io.tx_lead().count());
        assert_ok("open", io.open_stream());
        const int64_t p = BUFFER + 2000;
        Buffer<Cf> burst = constant_burst(64);
        expect_true("a start before counter + lead is too late", io.tx_ring().place(DeviceSample(BUFFER - 1), burst.const_span()) == TxPlaceStatus::BEFORE_READ_POSITION);
        expect_true("placed at p", io.tx_ring().place(DeviceSample(p), burst.const_span()) == TxPlaceStatus::PLACED);
        run_until(io, p + 400, BUFFER);
        Buffer<Cf> all = assert_ok("all", Buffer<Cf>::create(static_cast<int32_t>(io.counter().index())));
        assert_equals("read", io.counter().index(), io.rx_ring().read(all.span()));
        int64_t first, last;
        find_burst(all, first, last);
        expect_equals("the burst's first sample is at p + the chip delay", p + CHIP_DELAY, first);
        expect_equals("its last sample", p + CHIP_DELAY + 63, last);
    });
    it("ALSA: after a recovery the lead is re-established: the read position is counter + lead and a burst placed then is in the loopback at its position + the chip delay", [] {
        fake_alsa::Fake f;
        f.install();
        f.loop_delay_words = 2 * CHIP_DELAY;
        SampleIo io = assert_ok("create", SampleIo::create(alsa_config(f)));
        assert_ok("open", io.open_stream());
        run_until(io, 4 * PERIOD, BUFFER);
        f.now += 30000000;   // the reader is away for 30 ms: the capture overruns, the stream is restarted
        expect_true("RECOVERED", assert_ok("service", io.service()) == IoServiceStatus::RECOVERED);
        expect_equals("the read position is counter + lead right after the recovery", io.counter().index() + BUFFER, io.tx_ring().read_position().index());
        const int64_t p = io.tx_ring().read_position().index() + 1000;
        Buffer<Cf> burst = constant_burst(64);
        expect_true("placed after the recovery", io.tx_ring().place(DeviceSample(p), burst.const_span()) == TxPlaceStatus::PLACED);
        run_until(io, p + 400, BUFFER);
        Buffer<Cf> all = assert_ok("all", Buffer<Cf>::create(static_cast<int32_t>(io.counter().index())));
        assert_equals("read", io.counter().index(), io.rx_ring().read(all.span()));
        int64_t first, last;
        find_burst(all, first, last);
        expect_equals("the burst's first sample is at p + the chip delay", p + CHIP_DELAY, first);
        expect_equals("its last sample", p + CHIP_DELAY + 63, last);
    });
    it("the layer with the HAT's fake front end on the fake PCM in real time: the driver is ON before the first sample of the burst is played and OFF after the last one", [] {
        fake_alsa::Fake f;
        f.real_clock = true;
        f.install();
        fake_hat::Fake hat;
        hat.real_clock = true;
        hat.probe = counter_probe;
        hat.install();
        constexpr int64_t DRIVER_LEAD = 3000;   // 20 ms: well above the wake-up jitter of a loaded test machine
        constexpr int64_t TAIL = 750;
        TransceiverConfig c;
        c.rx.device_rate = RATE;
        c.rx.v3b = false;
        c.rx.dc_fit = false;
        c.mode = TransceiverMode::WORKER;
        c.io_backend = IoBackend::ALSA;
        c.io_alsa.os = f.os();
        set_name(c.io_alsa.capture_device, "hw:cap");
        set_name(c.io_alsa.playback_device, "hw:play");
        c.io_alsa.alsa_rate = 192000;
        c.placement = placement_none();
        c.front_end_backend = FrontEndBackend::HAT;
        assert_true("spi path", set_io_path(c.hat.spi_path, "/dev/fake-spi"));
        assert_true("gpio path", set_io_path(c.hat.gpio_path, "/dev/fake-gpio"));
        c.hat.allow_tx = true;
        c.hat.use_pa = false;
        c.pa_fitted = false;
        c.driver_lead = DeviceSampleCount(DRIVER_LEAD);
        c.pa_lead = DeviceSampleCount(0);
        c.tail = DeviceSampleCount(TAIL);
        c.front_end_os = hat.os();
        int64_t start = 0;
        int64_t length = 0;
        {
            BurstTransceiver t = assert_ok("create", BurstTransceiver::create(c));
            g_live.store(&t);
            assert_ok("start", t.start());
            start = t.device_counter().index() + 30000;   // 0.2 s ahead
            const SubmitResult r = assert_ok("submit", t.submit_burst(data_job(start, 40)));
            length = r.device_samples;
            expect_true("queued", r.status == SubmitStatus::QUEUED);
            const auto t0 = std::chrono::steady_clock::now();
            while (t.counters().front_end.executed < 2 && std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() < 20.0)
                std::this_thread::sleep_for(std::chrono::milliseconds(5));
            assert_ok("stop", t.stop());
            g_live.store(nullptr);
            const TransceiverCounters counters = t.counters();
            assert_equals("the lead is the buffer", BUFFER, counters.io_tx_lead);
            expect_true("the driver ON and OFF were executed (the shutdown adds its own OFF)", counters.front_end.executed >= 2);
            expect_equals("no failed action", 0, counters.front_end.failed);
            expect_equals("the burst was placed", 1, counters.tx.jobs_built);
        }
        // the stream as the fake PCM played it: the frame index is the capture position of the instant it is at the output
        int64_t played_first = -1, played_last = -1;
        for (size_t i = 0; i < f.played.size(); i++) {
            if (f.played[i] != 0) {
                if (played_first < 0)
                    played_first = static_cast<int64_t>(i / 2);
                played_last = static_cast<int64_t>(i / 2);
            }
        }
        assert_true("the burst was played", played_first >= 0);
        expect_true("the first sample is played at its start position, not the buffer later (first " + std::to_string(played_first) + ", start " + std::to_string(start) + ")",
                    played_first >= start && played_first < start + 64);
        expect_true("the last sample is played at the end of the burst (last " + std::to_string(played_last) + ", end " + std::to_string(start + length) + ")",
                    played_last < start + length && played_last >= start + length - 64);
        std::vector<int64_t> on_probes, off_probes;
        for (size_t i = 0; i < hat.frames.size(); i++) {
            if (hat.frames[i].first == 0x80)
                (hat.frames[i].second == 0x0F ? on_probes : off_probes).push_back(hat.frame_probes[i]);
        }
        assert_true("one driver ON write", on_probes.size() == 1);
        assert_true("an OFF write after it", !off_probes.empty());
        expect_true("the driver is ON before the first sample is played (probe " + std::to_string(on_probes[0]) + ", first " + std::to_string(played_first) + ")",
                    on_probes[0] < played_first);
        expect_true("the driver is OFF after the last sample is played (probe " + std::to_string(off_probes[0]) + ", last " + std::to_string(played_last) + ")",
                    off_probes[0] > played_last);
        expect_equals("the PA control rules were never violated", 0, hat.violations);
    });
});
