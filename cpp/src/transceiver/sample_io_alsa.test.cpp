// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SampleIo, ALSA back end (task 0097 G.1) against the fake PCM: the refusals of create(), open_stream() and its published result (READY / FAILED with the Error), one period of
// service() (RX ring and counter, the TX ring's samples in the playback stream at the position the prefill gives them, silence where nothing is placed, mute), NO_DATA, the
// recovery from a fault (the gap in the RX stream as zeros and the counter tied to the time that passed, the TX samples of the gap discarded, the record and the counters), the
// restart budget (more restarts than the limit inside the window: an Error; spaced out: never), a stopped clock, and the slot phase that the check reports.
#include "transceiver/sample_io.h"

#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <unistd.h>
#include <vector>

#include "base/buffer.h"
#include "fake_alsa_os.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
using fake_alsa::Fake;

namespace {

typedef std::complex<float> Cf;

constexpr int32_t DEVICE_RATE = 150000;
constexpr int32_t PERIOD = 128;
constexpr int32_t BUFFER = 3840;   // 20 ms of the ALSA rate (192000)

void set_name(char (&dest)[ALSA_NAME_MAX], const char* text) {
    size_t i = 0;
    for (; text[i] != 0 && i + 1 < static_cast<size_t>(ALSA_NAME_MAX); i++)
        dest[i] = text[i];
    dest[i] = 0;
}

SampleIoConfig config(const Fake& f, int32_t rx_ring = 65536) {
    SampleIoConfig c{IoBackend::ALSA, rx_ring, 65536};
    c.device_rate = DEVICE_RATE;
    c.alsa.os = f.os();
    set_name(c.alsa.capture_device, "hw:cap");
    set_name(c.alsa.playback_device, "hw:play");
    c.alsa.alsa_rate = 192000;
    return c;
}

SampleIo make(const SampleIoConfig& c) { return assert_ok("SampleIo::create", SampleIo::create(c)); }

IoServiceStatus service(SampleIo& io) { return assert_ok("service", io.service()); }

}  // namespace

static TestSuite sample_io_alsa_suite("SampleIoAlsa", [](Tester& it) {
    it("create: the RX ring must hold two periods; an incomplete table is refused; the back end has a name", [] {
        Fake f;
        f.install();
        expect_error("ring of 200 samples", ErrorCode::SIZE_OUT_OF_RANGE, SampleIo::create(config(f, 200)));
        SampleIoConfig c = config(f);
        c.alsa.os.read = nullptr;
        expect_error("incomplete table", ErrorCode::ARGUMENT_OUT_OF_RANGE, SampleIo::create(c));
        assert_equals("name", std::string("ALSA"), std::string(status_name(IoBackend::ALSA)));
        SampleIo io = make(config(f));
        expect_true("backend", io.backend() == IoBackend::ALSA);
        expect_true("nothing is open before open_stream()", io.open_state() == StreamOpenState::PENDING);
        assert_equals("no device was opened by create()", 0, f.opens);
    });
    it("open_stream: READY with the stream running; a refused device is FAILED with the Error that start() of the facade returns", [] {
        Fake f;
        f.install();
        SampleIo io = make(config(f));
        assert_ok("open", io.open_stream());
        expect_true("READY", io.open_state() == StreamOpenState::READY);
        expect_true("slot phase not checked", io.stream_counters().phase == SlotPhase::NOT_CHECKED);
        expect_error("a second open", ErrorCode::CALL_ORDER, io.open_stream());
        io.close_stream();
        assert_equals("closed", 2, f.closes);
        Fake g;
        g.install();
        g.fail_open_playback = true;
        SampleIo bad = make(config(g));
        expect_error("refused", ErrorCode::SYSTEM_CALL_FAILED, bad.open_stream());
        expect_true("FAILED", bad.open_state() == StreamOpenState::FAILED);
        expect_true("the error is kept", bad.open_error().code() == ErrorCode::SYSTEM_CALL_FAILED);
        SampleIo none = assert_ok("NONE", SampleIo::create(SampleIoConfig{IoBackend::NONE, 64, 64}));
        assert_ok("open on NONE", none.open_stream());
        expect_true("NONE is READY at once", none.open_state() == StreamOpenState::READY);
    });
    it("service: one period moves into the RX ring and the counter; the TX ring's samples sound where the position says (prefill + position); silence elsewhere; mute", [] {
        Fake f;
        f.install();
        SampleIo io = make(config(f));
        assert_ok("open", io.open_stream());
        Buffer<Cf> burst = assert_ok("burst", Buffer<Cf>::create(256));
        for (int32_t i = 0; i < 256; i++)
            burst[i] = Cf(0.25f + static_cast<float>(i) / 1024.0f, -0.5f);
        expect_true("placed", io.tx_ring().place(DeviceSample(BUFFER + 1000), burst.const_span()) == TxPlaceStatus::PLACED);
        for (int32_t p = 0; p < 12; p++)
            expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
        assert_equals("counter", 12 * PERIOD, io.counter().index());
        assert_equals("rx ring", 12 * PERIOD, io.rx_ring().available());
        assert_equals("periods", 12, io.periods());
        // the TX read position leads the counter by the buffer (the prefill): ring position q is played frame q, the instant the counter reads q
        const size_t at = static_cast<size_t>(2 * (BUFFER + 1000));
        assert_equals("first sample I", static_cast<int32_t>(0.25 * 2147483648.0), f.played[at]);
        assert_equals("first sample Q", static_cast<int32_t>(-0.5 * 2147483648.0), f.played[at + 1]);
        assert_equals("a later sample I", static_cast<int32_t>((0.25 + 100.0 / 1024.0) * 2147483648.0), f.played[at + 2 * 100]);
        assert_equals("silence before the burst", 0, f.played[at - 2]);
        assert_equals("silence after the burst", 0, f.played[at + 2 * 256]);
        // mute: the next period is silent even where a burst is placed
        expect_true("placed again", io.tx_ring().place(DeviceSample(12 * PERIOD + BUFFER), burst.const_span()) == TxPlaceStatus::PLACED);
        io.set_mute(true);
        expect_true("MOVED muted", service(io) == IoServiceStatus::MOVED);
        const size_t last = f.played.size() - 2 * PERIOD;
        for (size_t k = 0; k < 2 * PERIOD; k++)
            assert_equals("muted word", 0, f.played[last + k]);
        assert_equals("the TX read position still advances", 13 * PERIOD + BUFFER, io.tx_ring().read_position().index());
    });
    it("service: NO_DATA when no whole period arrives within the wait; the frames read are not lost", [] {
        Fake f;
        f.install();
        f.rate = 8000;
        SampleIoConfig c = config(f);
        c.device_rate = 8000;
        c.alsa.wait_timeout_ms = 5;
        SampleIo io = make(c);
        assert_ok("open", io.open_stream());
        int32_t no_data = 0;
        IoServiceStatus s = IoServiceStatus::NO_DATA;
        for (int32_t i = 0; i < 100 && s == IoServiceStatus::NO_DATA; i++) {
            s = service(io);
            if (s == IoServiceStatus::NO_DATA)
                no_data++;
        }
        expect_true("it timed out first", no_data >= 2);
        expect_true("then MOVED", s == IoServiceStatus::MOVED);
        assert_equals("one period", PERIOD, io.counter().index());
    });
    it("a fault is recovered: the gap is zeros in the RX stream, the counter follows the time that passed, the TX samples of the gap are gone; record and counters say it", [] {
        Fake f;
        f.install();
        SampleIo io = make(config(f));
        assert_ok("open", io.open_stream());
        Buffer<Cf> burst = assert_ok("burst", Buffer<Cf>::create(64));
        for (int32_t i = 0; i < 64; i++)
            burst[i] = Cf(0.5f, 0.5f);
        expect_true("a burst placed inside the future gap", io.tx_ring().place(DeviceSample(BUFFER + 1000), burst.const_span()) == TxPlaceStatus::PLACED);
        for (int32_t p = 0; p < 3; p++)
            expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
        f.now += 30000000;   // the reader is away for 30 ms: the capture overruns
        expect_true("RECOVERED", service(io) == IoServiceStatus::RECOVERED);
        const StreamFaultRecord r = io.last_fault();
        expect_true("CAPTURE_XRUN", r.fault == StreamFault::CAPTURE_XRUN);
        assert_equals("lost frames = 30 ms at the device rate", 4500, r.lost_frames);
        assert_equals("restarts", 1, r.restarts);
        assert_equals("counter = the periods read + the gap", 3 * PERIOD + 4500, io.counter().index());
        assert_equals("the record's counter", io.counter().index(), r.counter.index());
        assert_equals("the RX ring holds the stream including the gap", 3 * PERIOD + 4500, io.rx_ring().available());
        Buffer<Cf> all = assert_ok("all", Buffer<Cf>::create(3 * PERIOD + 4500));
        assert_equals("read", 3 * PERIOD + 4500, io.rx_ring().read(all.span()));
        for (int32_t i = 3 * PERIOD; i < 3 * PERIOD + 4500; i++)
            expect_true("zero in the gap", all[i] == Cf(0.0f, 0.0f));
        assert_equals("TX read position = counter + lead again: the samples of the gap were due and are gone", io.counter().index() + BUFFER, io.tx_ring().read_position().index());
        const StreamCounters c = io.stream_counters();
        assert_equals("xruns capture", 1, c.xruns_capture);
        assert_equals("xruns playback", 0, c.xruns_playback);
        assert_equals("restarts", 1, c.restarts);
        assert_equals("gap frames", 4500, c.gap_frames);
        assert_equals("tx frames lost", 4500, c.tx_frames_lost);
        expect_true("the stream goes on", service(io) == IoServiceStatus::MOVED);
        assert_equals("a fresh prefill after the restart: the burst is not in the played stream", 0, f.played[static_cast<size_t>(2 * (BUFFER))]);
    });
    it("more restarts than the limit inside the window give the stream up with an Error; restarts spaced beyond the window never do", [] {
        {
            Fake f;
            f.install();
            SampleIoConfig c = config(f);
            c.alsa.restart_limit = 2;
            c.alsa.restart_window_ms = 10000;
            SampleIo io = make(c);
            assert_ok("open", io.open_stream());
            for (int32_t i = 0; i < 2; i++) {
                expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
                f.now += 30000000;
                expect_true("RECOVERED", service(io) == IoServiceStatus::RECOVERED);
            }
            expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
            f.now += 30000000;
            auto third = io.service();
            expect_error("the third restart inside the window", ErrorCode::SYSTEM_CALL_FAILED, third);
            if (third.is_error())
                expect_true("the message names the limit", std::string(third.error().message().chars()).find("given up") != std::string::npos);
        }
        {
            Fake f;
            f.install();
            SampleIoConfig c = config(f);
            c.alsa.restart_limit = 2;
            c.alsa.restart_window_ms = 50;
            SampleIo io = make(c);
            assert_ok("open", io.open_stream());
            Buffer<Cf> sink = assert_ok("sink", Buffer<Cf>::create(PERIOD));
            for (int32_t i = 0; i < 6; i++) {
                expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
                f.now += 60000000;   // 60 ms apart: beyond the 50 ms window
                expect_true("RECOVERED", service(io) == IoServiceStatus::RECOVERED);
                while (io.rx_ring().available() > 0)
                    io.rx_ring().read(sink.span());
            }
            assert_equals("six restarts", 6, io.stream_counters().restarts);
        }
    });
    it("a stopped clock: NO_DATA, then a CLOCK_LOSS recovery", [] {
        Fake f;
        f.install();
        SampleIo io = make(config(f));
        assert_ok("open", io.open_stream());
        expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
        f.clock_stop_ns = f.now;
        IoServiceStatus s = IoServiceStatus::NO_DATA;
        for (int32_t i = 0; i < 100 && s == IoServiceStatus::NO_DATA; i++)
            s = service(io);
        expect_true("RECOVERED", s == IoServiceStatus::RECOVERED);
        expect_true("CLOCK_LOSS", io.last_fault().fault == StreamFault::CLOCK_LOSS);
        assert_equals("clock losses", 1, io.stream_counters().clock_losses);
    });
    it("the slot phase of the check is reported, before and after a recovery", [] {
        Fake f;
        f.install();
        f.loop_delay_words = 41;
        SampleIoConfig c = config(f);
        c.alsa.phase_check = SlotPhaseCheck::MARKER_LOOPBACK;
        SampleIo io = make(c);
        assert_ok("open", io.open_stream());
        expect_true("CORRECTED", io.stream_counters().phase == SlotPhase::CORRECTED);
        expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
        f.now += 30000000;
        expect_true("RECOVERED", service(io) == IoServiceStatus::RECOVERED);
        expect_true("the check ran again and the record says CORRECTED", io.last_fault().phase == SlotPhase::CORRECTED);
        expect_true("MOVED after the recovery", service(io) == IoServiceStatus::MOVED);
    });
    it("tap: the first RX samples pushed, the first TX samples delivered (after the offset add) and the device words that went to ALSA are copied; files are written after the run; off = nothing", [] {
        Fake f;
        f.install();
        SampleIoConfig c = config(f);
        c.tx_dc_i = 0.125f;
        c.tx_dc_q = -0.0625f;
        c.rx_tap_samples = 3 * PERIOD + 10;   // a period that does not fit is cut
        c.tx_tap_samples = 2 * PERIOD;
        SampleIo io = make(c);
        assert_ok("open", io.open_stream());
        Buffer<Cf> burst = assert_ok("burst", Buffer<Cf>::create(64));
        for (int32_t i = 0; i < 64; i++)
            burst[i] = Cf(0.25f + static_cast<float>(i) / 1024.0f, -0.5f);
        expect_true("placed", io.tx_ring().place(DeviceSample(BUFFER + 40), burst.const_span()) == TxPlaceStatus::PLACED);
        for (int32_t p = 0; p < 6; p++)
            expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
        assert_equals("rx tapped", 3 * PERIOD + 10, io.rx_tapped());
        assert_equals("tx tapped", 2 * PERIOD, io.tx_tapped());
        char name[] = "/tmp/sample_io_tap_XXXXXX";
        const int32_t fd = mkstemp(name);
        assert_true("mkstemp", fd >= 0);
        close(fd);
        assert_ok("write", io.write_taps(name));
        auto read_all = [](const std::string& path, std::vector<uint8_t>& out) {
            FILE* file = fopen(path.c_str(), "rb");
            assert_true("fopen", file != nullptr);
            uint8_t b[4096];
            size_t n;
            while ((n = fread(b, 1, sizeof b, file)) > 0)
                out.insert(out.end(), b, b + n);
            fclose(file);
            unlink(path.c_str());
        };
        std::vector<uint8_t> rx, tx, words;
        read_all(std::string(name) + "_rx.cf32", rx);
        read_all(std::string(name) + "_tx.cf32", tx);
        read_all(std::string(name) + "_txwords.s32", words);
        unlink(name);
        assert_equals("rx file size", (3 * PERIOD + 10) * 8, static_cast<int64_t>(rx.size()));
        assert_equals("tx file size", 2 * PERIOD * 8, static_cast<int64_t>(tx.size()));
        assert_equals("words file size", 2 * PERIOD * 8, static_cast<int64_t>(words.size()));
        Buffer<Cf> from_ring = assert_ok("ring copy", Buffer<Cf>::create(3 * PERIOD + 10));
        assert_equals("read from ring", 3 * PERIOD + 10, io.rx_ring().read(from_ring.span()));
        bool same = memcmp(rx.data(), from_ring.data(), rx.size()) == 0;
        expect_true("the RX tap is what the ring holds", same);
        const Cf* tx_f = reinterpret_cast<const Cf*>(tx.data());
        const int32_t* w = reinterpret_cast<const int32_t*>(words.data());
        expect_true("idle sample is the offset", tx_f[0] == Cf(0.125f, -0.0625f));
        expect_true("burst sample plus the offset", tx_f[40] == Cf(0.25f + 0.125f, -0.5f - 0.0625f));
        assert_equals("word I of an idle frame", static_cast<int32_t>(0.125 * 2147483648.0), w[0]);
        assert_equals("word Q of an idle frame", static_cast<int32_t>(-0.0625 * 2147483648.0), w[1]);
        assert_equals("word I of a burst frame", static_cast<int32_t>((0.375) * 2147483648.0), w[80]);
        assert_equals("word Q of a burst frame", static_cast<int32_t>((-0.5625) * 2147483648.0), w[81]);
        SampleIo off = make(config(f));
        assert_ok("open off", off.open_stream());
        expect_true("MOVED", service(off) == IoServiceStatus::MOVED);
        assert_equals("nothing tapped", 0, off.rx_tapped() + off.tx_tapped());
        assert_ok("write with the tap off writes nothing", off.write_taps("/nonexistent_dir/x"));
        expect_error("negative size", ErrorCode::SIZE_OUT_OF_RANGE, SampleIo::create([&] { SampleIoConfig d = config(f); d.rx_tap_samples = -1; return d; }()));
    });
    it("counter-to-time map: valid from the first period; each stamp is (the counter after the period, the time the capture read returned): one period apart; a recovery stamps the gap", [] {
        Fake f;
        f.install();
        SampleIo io = make(config(f));
        assert_ok("open", io.open_stream());
        expect_true("not valid before the first period", !io.time_map()->read().value.valid());
        int64_t previous = 0;
        for (int32_t i = 1; i <= 5; i++) {
            expect_true("MOVED", service(io) == IoServiceStatus::MOVED);
            const CounterTimeMap m = io.time_map()->read().value;
            expect_true("valid", m.valid());
            expect_equals("the counter after the period", i * PERIOD, m.counter);
            expect_equals("one generation per period", i, static_cast<int64_t>(io.time_map()->read().generation));
            if (i > 1) {   // 128 frames at 150 kS/s = 853333 ns on the fake's virtual clock
                const int64_t d = m.mono_ns - previous;
                expect_true("one period apart", d >= 853000 && d <= 854000);
            }
            previous = m.mono_ns;
        }
        f.now += 30000000;   // the reader stays away: an overrun, a restart, a gap of zeros
        expect_true("RECOVERED", service(io) == IoServiceStatus::RECOVERED);
        const CounterTimeMap g = io.time_map()->read().value;
        expect_equals("the counter includes the gap", io.counter().index(), g.counter);
        expect_true("the stamp is the time after the restart", g.mono_ns > previous && g.mono_ns <= f.now);
    });
});
