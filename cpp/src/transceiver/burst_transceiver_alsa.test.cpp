// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// BurstTransceiver in WORKER mode with the ALSA back end (task 0097 G.1) against the fake PCM (virtual clock: the I/O thread runs as fast as the CPU lets it): mode and back
// end must fit; start() returns only after the stream runs and the slot phase check passed (the slot phase is readable); a device that is refused, a phase that cannot be
// decided or a clock that is dead at the start are Errors of start() and leave the object stopped with nothing open; a fault of the stream while it runs is recovered and
// reaches the consumer as a critical STREAM_FAULT event of the SAMPLE_IO producer, counted; stop() closes the devices. The live counters and the polls run from the test
// thread while the four threads work (TSan checks it).
#include "transceiver/burst_transceiver.h"

#include <chrono>
#include <thread>

#include "base/buffer.h"
#include "fake_alsa_os.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
using fake_alsa::Fake;

namespace {

constexpr int32_t DEVICE_RATE = 150000;

void set_name(char (&dest)[ALSA_NAME_MAX], const char* text) {
    size_t i = 0;
    for (; text[i] != 0 && i + 1 < static_cast<size_t>(ALSA_NAME_MAX); i++)
        dest[i] = text[i];
    dest[i] = 0;
}

TransceiverConfig config(const Fake& f) {
    TransceiverConfig c;
    c.mode = TransceiverMode::WORKER;
    c.io_backend = IoBackend::ALSA;
    c.rx.device_rate = DEVICE_RATE;
    c.io_alsa.os = f.os();
    set_name(c.io_alsa.capture_device, "hw:cap");
    set_name(c.io_alsa.playback_device, "hw:play");
    c.io_alsa.alsa_rate = 192000;
    return c;
}

}  // namespace

static TestSuite burst_transceiver_alsa_suite("BurstTransceiverAlsa", [](Tester& it) {
    it("create: step mode needs NONE; worker mode takes ALSA; a table that is not set is refused; a start timeout below 100 ms is refused", [] {
        Fake f;
        f.install();
        TransceiverConfig c = config(f);
        c.mode = TransceiverMode::STEP;
        expect_error("step mode with ALSA", ErrorCode::NOT_SUPPORTED, BurstTransceiver::create(c));
        c = config(f);
        c.io_alsa.os.open = nullptr;
        expect_error("no table", ErrorCode::ARGUMENT_OUT_OF_RANGE, BurstTransceiver::create(c));
        c = config(f);
        c.io_start_timeout_ms = 50;
        expect_error("timeout", ErrorCode::ARGUMENT_OUT_OF_RANGE, BurstTransceiver::create(c));
        BurstTransceiver t = assert_ok("create", BurstTransceiver::create(config(f)));
        expect_true("CREATED", t.state() == TransceiverState::CREATED);
        assert_equals("nothing opened by create()", 0, f.opens);
    });
    it("start returns after the stream runs and the slot phase is verified (CORRECTED for a swapped loopback); stop closes the devices; no thread outlives the object", [] {
        Fake f;
        f.install();
        f.loop_delay_words = 41;
        TransceiverConfig c = config(f);
        c.io_alsa.phase_check = SlotPhaseCheck::MARKER_LOOPBACK;
        {
            BurstTransceiver t = assert_ok("create", BurstTransceiver::create(c));
            assert_ok("start", t.start());
            expect_true("RUNNING", t.state() == TransceiverState::RUNNING);
            expect_true("the phase is known when start() returns", t.slot_phase() == SlotPhase::CORRECTED);
            // the stream runs: the counter moves
            const int64_t before = t.device_counter().index();
            for (int32_t i = 0; i < 200 && t.device_counter().index() == before; i++)
                std::this_thread::sleep_for(std::chrono::milliseconds(1));
            expect_true("the counter moved", t.device_counter().index() > before);
            assert_ok("stop", t.stop());
        }
        assert_equals("both devices closed after stop", f.opens, f.closes);
        expect_true("the stream ran", f.starts >= 2);
    });
    it("start is an Error, the object is STOPPED and nothing stays open: a refused device, a phase that cannot be decided, a clock that is dead at the start", [] {
        for (int32_t k = 0; k < 3; k++) {
            Fake f;
            f.install();
            TransceiverConfig c = config(f);
            if (k == 0) {
                f.fail_open_capture = true;
            } else if (k == 1) {
                c.io_alsa.phase_check = SlotPhaseCheck::MARKER_LOOPBACK;
                f.source = fake_alsa::Source::ZEROS;
            } else {
                c.io_alsa.phase_check = SlotPhaseCheck::MARKER_LOOPBACK;
                f.clock_stop_ns = 0;
            }
            BurstTransceiver t = assert_ok("create", BurstTransceiver::create(c));
            auto started = t.start();
            expect_error(k == 0 ? "refused device" : k == 1 ? "undecidable phase" : "dead clock", ErrorCode::SYSTEM_CALL_FAILED, started);
            expect_true("STOPPED", t.state() == TransceiverState::STOPPED);
            assert_equals("nothing stays open", f.opens, f.closes);
            expect_error("one start per object", ErrorCode::CALL_ORDER, t.start());
        }
    });
    it("a fault while the stream runs is recovered and arrives as a critical STREAM_FAULT event of SAMPLE_IO; the counters say it", [] {
        Fake f;
        f.install();
        BurstTransceiver t = assert_ok("create", BurstTransceiver::create(config(f)));
        assert_ok("start", t.start());
        expect_true("not checked: the layer says so", t.slot_phase() == SlotPhase::NOT_CHECKED);
        f.suspend_next_read.set();
        Buffer<Event> events = assert_ok("events", Buffer<Event>::create(64));
        bool seen = false;
        for (int32_t i = 0; i < 400 && !seen; i++) {
            auto waited = t.wait_events(10);
            expect_no_error("wait_events", waited);
            const int32_t n = t.poll_events(events.span());
            for (int32_t k = 0; k < n; k++) {
                if (events[k].kind != EventKind::STREAM_FAULT)
                    continue;
                seen = true;
                expect_true("producer SAMPLE_IO", events[k].producer == Producer::SAMPLE_IO);
                expect_true("SUSPENDED", events[k].stream.fault == StreamFault::SUSPENDED);
                expect_true("critical", event_class(EventKind::STREAM_FAULT) == EventClass::CRITICAL);
                expect_true("restarts counted in the event", events[k].stream.restarts == 1);
            }
        }
        expect_true("the STREAM_FAULT event arrived", seen);
        const TransceiverCounters c = t.counters();
        assert_equals("suspends", 1, c.io_stream.suspends);
        assert_equals("restarts", 1, c.io_stream.restarts);
        assert_ok("stop", t.stop());
        assert_equals("closed", f.opens, f.closes);
        assert_true("the fake saw a resume", f.resumes >= 1);
    });
});
