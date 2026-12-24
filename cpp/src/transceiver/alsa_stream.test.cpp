// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// AlsaStream (task 0097 G.1) against the fake PCM of cpp/tests/fake_alsa_os.h (virtual clock): the refusals of create(), the start sequence and the parameters that reach ALSA
// (the dummy rate, not the device rate), a refused open / rate / link, the round trip through a loopback in both slot orders (exact), the clamp, short reads, a wait that
// times out (the frames read are kept), a capture overrun, a playback underrun, a suspend, a stopped clock (CLOCK_LOSS after the stall limit, never a hang), a slow clock (the
// frames-against-time count, with a tolerance: a clock 1 % slow and 1 % fast pass), the slot-phase check (phase 0 verified, phase 1 corrected and the data in place after it, no
// pattern: an Error, not a pass; NOT_CHECKED says so), restart() and the warm-up.
#include "transceiver/alsa_stream.h"

#include <complex>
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
constexpr int32_t BUFFER = 3840;   // 20 ms of the ALSA rate (192000) = 3840 frames: 30 periods of 128 (25.6 ms at the real 150 kS/s)

void set_name(char (&dest)[ALSA_NAME_MAX], const char* text) {
    size_t i = 0;
    for (; text[i] != 0 && i + 1 < static_cast<size_t>(ALSA_NAME_MAX); i++)
        dest[i] = text[i];
    dest[i] = 0;
}

AlsaStreamConfig config(const Fake& f) {
    AlsaStreamConfig c;
    c.os = f.os();
    set_name(c.capture_device, "hw:cap");
    set_name(c.playback_device, "hw:play");
    c.alsa_rate = 192000;   // the dummy rate of the slave overlay
    return c;
}

AlsaStream make(const AlsaStreamConfig& c, int32_t rate = DEVICE_RATE) { return assert_ok("AlsaStream::create", AlsaStream::create(c, rate)); }

Buffer<Cf> period_buffer() { return assert_ok("buffer", Buffer<Cf>::create(PERIOD)); }

// Plays `periods` periods of a ramp (value k / 1024 on I, -k / 1024 on Q for the k-th sample, starting at 0.5) and collects what comes back.
void run_ramp(AlsaStream& s, int32_t periods, std::vector<Cf>& tx_all, std::vector<Cf>& rx_all) {
    Buffer<Cf> rx = period_buffer();
    Buffer<Cf> tx = period_buffer();
    for (int32_t p = 0; p < periods; p++) {
        auto r = assert_ok("read", s.read_period(rx.span()));
        assert_true("read DONE", r.status == PeriodStatus::DONE);
        for (int32_t f = 0; f < PERIOD; f++) {
            const int64_t k = static_cast<int64_t>(tx_all.size());
            tx[f] = Cf(0.5f + static_cast<float>(k % 8192) / 32768.0f, -0.25f - static_cast<float>(k % 4096) / 16384.0f);
            tx_all.push_back(tx[f]);
            rx_all.push_back(rx[f]);
        }
        auto w = assert_ok("write", s.write_period(tx.const_span()));
        assert_true("write DONE", w.status == PeriodStatus::DONE);
    }
}

// The played ramp comes back exactly, in place (I on I, Q on Q), from some offset on and for `count` samples.
bool ramp_in_place(const std::vector<Cf>& tx_all, const std::vector<Cf>& rx_all, size_t count) {
    size_t at = rx_all.size();
    for (size_t i = 0; i < rx_all.size(); i++)
        if (rx_all[i] == tx_all[0]) {
            at = i;
            break;
        }
    if (at == rx_all.size() || at + count > rx_all.size())
        return false;
    for (size_t n = 0; n < count; n++)
        if (rx_all[at + n] != tx_all[n])
            return false;
    return true;
}

}  // namespace

static TestSuite alsa_stream_suite("AlsaStream", [](Tester& it) {
    it("create refuses an incomplete table, empty names, bad rates, periods, buffers and limits", [] {
        Fake f;
        f.install();
        AlsaStreamConfig c = config(f);
        c.os.wait = nullptr;
        expect_error("incomplete table", ErrorCode::ARGUMENT_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
        c = config(f);
        expect_error("device rate 0", ErrorCode::ARGUMENT_OUT_OF_RANGE, AlsaStream::create(c, 0));
        c.alsa_rate = 0;
        expect_error("alsa rate 0", ErrorCode::ARGUMENT_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
        c = config(f);
        c.capture_device[0] = 0;
        expect_error("empty capture name", ErrorCode::ARGUMENT_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
        c = config(f);
        c.period_frames = 8;
        expect_error("period 8", ErrorCode::SIZE_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
        c = config(f);
        c.buffer_frames = 200;
        expect_error("buffer not a multiple of the period", ErrorCode::SIZE_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
        c.buffer_frames = 128;
        expect_error("buffer one period", ErrorCode::SIZE_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
        c = config(f);
        c.restart_limit = ALSA_RESTART_LIMIT_MAX + 1;
        expect_error("restart limit", ErrorCode::ARGUMENT_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
        c = config(f);
        c.stall_limit_ms = c.wait_timeout_ms - 1;
        expect_error("stall limit below the wait", ErrorCode::ARGUMENT_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
        c = config(f);
        c.clock_tolerance_permille = 0;
        expect_error("tolerance 0", ErrorCode::ARGUMENT_OUT_OF_RANGE, AlsaStream::create(c, DEVICE_RATE));
    });
    it("start: the devices, the dummy rate (not the device rate), the period and the buffer reach ALSA; prefill of silence; one linked start; stop closes both", [] {
        Fake f;
        f.install();
        AlsaStream s = make(config(f));
        assert_ok("start", s.start());
        expect_true("running", s.running());
        expect_true("linked", s.linked());
        assert_equals("capture name", "hw:cap", f.opened_names[fake_alsa::CAPTURE]);
        assert_equals("playback name", "hw:play", f.opened_names[fake_alsa::PLAYBACK]);
        assert_equals("rate asked of ALSA", 192000, f.configured_rate);
        assert_equals("period", PERIOD, f.configured_period);
        assert_equals("buffer: 20 ms of the ALSA rate, whole periods", BUFFER, f.configured_buffer);
        assert_equals("buffer_frames()", BUFFER, s.buffer_frames());
        assert_equals("one start for the linked pair", 1, f.starts);
        assert_equals("prefill: the whole buffer", static_cast<size_t>(2 * BUFFER), f.played.size());
        bool silent = true;
        for (int32_t w : f.played)
            silent = silent && w == 0;
        expect_true("prefill is silence when no check runs", silent);
        expect_true("phase NOT_CHECKED", s.phase() == SlotPhase::NOT_CHECKED);
        expect_error("a second start", ErrorCode::CALL_ORDER, s.start());
        s.stop();
        assert_equals("both closed", 2, f.closes);
        expect_true("not running", !s.running());
        s.stop();
        assert_equals("stop is idempotent", 2, f.closes);
    });
    it("start: a refused open, rate or parameter leaves nothing open; a refused link is not fatal (two starts, linked() false)", [] {
        Fake f;
        f.install();
        f.fail_open_playback = true;
        {
            AlsaStream s = make(config(f));
            expect_error("playback open refused", ErrorCode::SYSTEM_CALL_FAILED, s.start());
            assert_equals("the capture device was closed again", f.opens, f.closes);
        }
        f = Fake();
        f.install();
        f.refused_rate = 192000;
        {
            AlsaStream s = make(config(f));
            expect_error("rate refused", ErrorCode::SYSTEM_CALL_FAILED, s.start());
            assert_equals("everything closed", f.opens, f.closes);
            expect_true("not running", !s.running());
        }
        f = Fake();
        f.install();
        f.fail_link = true;
        AlsaStream s = make(config(f));
        assert_ok("start without the link", s.start());
        expect_true("not linked", !s.linked());
        assert_equals("capture and playback started one after the other", 2, f.starts);
        assert_equals("both prepared", 2, f.prepares);
    });
    it("the round trip through a loopback is exact in both slot orders; the words sit in the slots by the order; full scale is clamped", [] {
        for (int32_t q_first = 0; q_first < 2; q_first++) {
            Fake f;
            f.install();
            f.loop_delay_words = 128;
            AlsaStreamConfig c = config(f);
            c.order = q_first != 0 ? SlotOrder::Q_FIRST : SlotOrder::I_FIRST;
            AlsaStream s = make(c);
            assert_ok("start", s.start());
            std::vector<Cf> tx_all, rx_all;
            run_ramp(s, BUFFER / PERIOD + 20, tx_all, rx_all);
            expect_true(q_first != 0 ? "Q first: the ramp is back in place" : "I first: the ramp is back in place", ramp_in_place(tx_all, rx_all, 8 * PERIOD));
            // the first played sample after the prefill: I = 0.5, Q = -0.25 in the slots the order says
            const size_t first = static_cast<size_t>(2 * BUFFER);
            const float i_word = static_cast<float>(f.played[first + (q_first != 0 ? 1 : 0)]) / 2147483648.0f;
            const float q_word = static_cast<float>(f.played[first + (q_first != 0 ? 0 : 1)]) / 2147483648.0f;
            expect_near("I in its slot", 0.5, i_word, 1e-6, Tolerance::ABSOLUTE);
            expect_near("Q in its slot", -0.25, q_word, 1e-6, Tolerance::ABSOLUTE);
        }
        Fake f;
        f.install();
        AlsaStream s = make(config(f));
        assert_ok("start", s.start());
        Buffer<Cf> rx = period_buffer();
        Buffer<Cf> tx = period_buffer();
        assert_ok("read", s.read_period(rx.span()));
        for (int32_t i = 0; i < PERIOD; i++)
            tx[i] = Cf(i % 2 == 0 ? 2.0f : -2.0f, i % 2 == 0 ? 1.0f : -1.0f);
        assert_ok("write", s.write_period(tx.const_span()));
        const size_t at = f.played.size() - 2 * PERIOD;
        assert_equals("+2.0 clamps to the largest word", 2147483647, f.played[at]);
        assert_equals("+1.0 clamps to the largest word", 2147483647, f.played[at + 1]);
        assert_equals("-2.0 clamps to the smallest word", static_cast<int32_t>(-2147483647 - 1), f.played[at + 2]);
        assert_equals("-1.0 is exactly the smallest word", static_cast<int32_t>(-2147483647 - 1), f.played[at + 3]);
    });
    it("short reads are completed and counted", [] {
        Fake f;
        f.install();
        f.max_read_frames = 50;
        AlsaStream s = make(config(f));
        assert_ok("start", s.start());
        Buffer<Cf> rx = period_buffer();
        auto r = assert_ok("read", s.read_period(rx.span()));
        expect_true("DONE", r.status == PeriodStatus::DONE);
        expect_true("short reads counted", s.short_reads() >= 2);
    });
    it("a wait that times out is NO_DATA and the frames already read are kept", [] {
        Fake f;
        f.install();
        f.rate = 8000;   // a period of 128 frames takes 16 ms
        AlsaStreamConfig c = config(f);
        c.wait_timeout_ms = 5;
        AlsaStream s = make(c, 8000);
        assert_ok("start", s.start());
        f.max_read_frames = 40;
        Buffer<Cf> rx = period_buffer();
        int32_t no_data = 0;
        int32_t done = 0;
        for (int32_t i = 0; i < 100 && done == 0; i++) {
            auto r = assert_ok("read", s.read_period(rx.span()));
            if (r.status == PeriodStatus::NO_DATA)
                no_data++;
            else if (r.status == PeriodStatus::DONE)
                done++;
            else
                fail("a fault on a healthy clock");
        }
        expect_true("it timed out at least twice before the period was complete", no_data >= 2);
        assert_equals("then one period", 1, done);
    });
    it("a reader that stays away longer than the buffer overruns the capture: FAULT CAPTURE_XRUN, restart() brings the stream back with a fresh prefill", [] {
        Fake f;
        f.install();
        AlsaStream s = make(config(f));
        assert_ok("start", s.start());
        std::vector<Cf> tx_all, rx_all;
        run_ramp(s, 3, tx_all, rx_all);
        f.now += 30000000;   // 30 ms away (the buffer is 25.6 ms)
        Buffer<Cf> rx = period_buffer();
        auto r = assert_ok("read", s.read_period(rx.span()));
        expect_true("FAULT", r.status == PeriodStatus::FAULT);
        expect_true("CAPTURE_XRUN", r.fault == StreamFault::CAPTURE_XRUN);
        assert_ok("restart", s.restart());
        assert_equals("a fresh prefill of the whole buffer", static_cast<size_t>(2 * BUFFER), f.played.size());
        std::vector<Cf> tx2, rx2;
        run_ramp(s, 4, tx2, rx2);   // and it runs again
    });
    it("a writer that stays away longer than the buffer underruns the playback: FAULT PLAYBACK_XRUN", [] {
        Fake f;
        f.install();
        AlsaStream s = make(config(f));
        assert_ok("start", s.start());
        Buffer<Cf> rx = period_buffer();
        Buffer<Cf> tx = period_buffer();
        assert_ok("read", s.read_period(rx.span()));
        f.now += 30000000;
        auto w = assert_ok("write", s.write_period(tx.const_span()));
        expect_true("FAULT", w.status == PeriodStatus::FAULT);
        expect_true("PLAYBACK_XRUN", w.fault == StreamFault::PLAYBACK_XRUN);
        assert_ok("restart", s.restart());
    });
    it("a suspend is a fault and restart() resumes the device first", [] {
        Fake f;
        f.install();
        AlsaStream s = make(config(f));
        assert_ok("start", s.start());
        f.suspend_next_read.set();
        Buffer<Cf> rx = period_buffer();
        auto r = assert_ok("read", s.read_period(rx.span()));
        expect_true("SUSPENDED", r.status == PeriodStatus::FAULT && r.fault == StreamFault::SUSPENDED);
        assert_ok("restart", s.restart());
        expect_true("resumed", f.resumes >= 1);
    });
    it("a stopped clock: NO_DATA up to the stall limit, then CLOCK_LOSS; it never hangs", [] {
        Fake f;
        f.install();
        AlsaStream s = make(config(f));
        assert_ok("start", s.start());
        std::vector<Cf> tx_all, rx_all;
        run_ramp(s, 5, tx_all, rx_all);
        f.clock_stop_ns = f.now;
        Buffer<Cf> rx = period_buffer();
        int32_t no_data = 0;
        PeriodResult r{PeriodStatus::NO_DATA, StreamFault::CAPTURE_XRUN};
        const int64_t t0 = f.now;
        for (int32_t i = 0; i < 100 && r.status == PeriodStatus::NO_DATA; i++) {
            r = assert_ok("read", s.read_period(rx.span()));
            if (r.status == PeriodStatus::NO_DATA)
                no_data++;
        }
        expect_true("FAULT CLOCK_LOSS", r.status == PeriodStatus::FAULT && r.fault == StreamFault::CLOCK_LOSS);
        expect_true("after about the stall limit (200 ms), in 20 ms waits", no_data >= 8 && no_data <= 11);
        expect_true("the virtual time that passed is the stall limit, not more than one wait over it", f.now - t0 >= 200000000 && f.now - t0 <= 240000000);
    });
    it("the frames are counted against time: a clock 10 % slow is CLOCK_LOSS after one window; 1 % slow and 1 % fast pass", [] {
        for (int32_t k = 0; k < 3; k++) {
            Fake f;
            f.install();
            f.clock_scale = k == 0 ? 0.90 : k == 1 ? 0.99 : 1.01;
            AlsaStream s = make(config(f));
            assert_ok("start", s.start());
            Buffer<Cf> rx = period_buffer();
            Buffer<Cf> tx = period_buffer();
            const int64_t t0 = f.now;
            PeriodResult last{PeriodStatus::DONE, StreamFault::CAPTURE_XRUN};
            for (int32_t i = 0; i < 6000 && last.status == PeriodStatus::DONE; i++) {   // about 5 s
                last = assert_ok("read", s.read_period(rx.span()));
                if (last.status == PeriodStatus::DONE)
                    last = assert_ok("write", s.write_period(tx.const_span()));
            }
            if (k == 0) {
                expect_true("10 % slow: CLOCK_LOSS", last.status == PeriodStatus::FAULT && last.fault == StreamFault::CLOCK_LOSS);
                expect_true("after about one window (1 s)", f.now - t0 >= 900000000 && f.now - t0 <= 1200000000);
            } else {
                expect_true(k == 1 ? "1 % slow passes" : "1 % fast passes", last.status == PeriodStatus::DONE);
            }
        }
    });
    it("slot phase: a loopback in place is VERIFIED (the prefill carries the marker pattern); a swapped one is CORRECTED by one dropped word and the data are then in place", [] {
        {
            Fake f;
            f.install();
            f.loop_delay_words = 40;
            AlsaStreamConfig c = config(f);
            c.phase_check = SlotPhaseCheck::MARKER_LOOPBACK;
            AlsaStream s = make(c);
            assert_ok("start", s.start());
            expect_true("VERIFIED", s.phase() == SlotPhase::VERIFIED);
            std::vector<Cf> tx_all, rx_all;
            run_ramp(s, BUFFER / PERIOD + 20, tx_all, rx_all);
            expect_true("the data are in place", ramp_in_place(tx_all, rx_all, 8 * PERIOD));
        }
        {
            Fake f;
            f.install();
            f.loop_delay_words = 41;   // one slot late: I and Q swapped
            AlsaStreamConfig c = config(f);
            c.phase_check = SlotPhaseCheck::MARKER_LOOPBACK;
            AlsaStream s = make(c);
            assert_ok("start", s.start());
            expect_true("CORRECTED", s.phase() == SlotPhase::CORRECTED);
            std::vector<Cf> tx_all, rx_all;
            run_ramp(s, BUFFER / PERIOD + 20, tx_all, rx_all);
            expect_true("after the correction the data are in place (I on I)", ramp_in_place(tx_all, rx_all, 8 * PERIOD));
        }
        {
            Fake f;
            f.install();
            f.loop_delay_words = 41;
            AlsaStream s = make(config(f));   // no check: the swap stays, and the stream says it did not look
            assert_ok("start", s.start());
            expect_true("NOT_CHECKED", s.phase() == SlotPhase::NOT_CHECKED);
            std::vector<Cf> tx_all, rx_all;
            run_ramp(s, BUFFER / PERIOD + 20, tx_all, rx_all);
            expect_true("the swap is really there without the check", !ramp_in_place(tx_all, rx_all, 8 * PERIOD));
        }
    });
    it("slot phase: no pattern (silence) or the same word in both slots cannot be decided: an Error, never a pass; nothing stays open", [] {
        for (int32_t k = 0; k < 2; k++) {
            Fake f;
            f.install();
            f.source = k == 0 ? fake_alsa::Source::ZEROS : fake_alsa::Source::SAME_BOTH_SLOTS;
            AlsaStreamConfig c = config(f);
            c.phase_check = SlotPhaseCheck::MARKER_LOOPBACK;
            AlsaStream s = make(c);
            auto started = s.start();
            expect_error(k == 0 ? "silence" : "same word in both slots", ErrorCode::SYSTEM_CALL_FAILED, started);
            if (started.is_error())
                expect_true("the message says what happened", started.error().message().chars() != nullptr);
            expect_true("not running", !s.running());
            assert_equals("closed", f.opens, f.closes);
        }
    });
    it("restart() needs a running stream; it repeats the start sequence (and the check) on the open devices; the warm-up starts the stream twice", [] {
        {
            Fake f;
            f.install();
            AlsaStream s = make(config(f));
            expect_error("restart before start", ErrorCode::CALL_ORDER, s.restart());
            assert_ok("start", s.start());
            assert_equals("opened once", 2, f.opens);
            assert_ok("restart", s.restart());
            assert_equals("not opened again", 2, f.opens);
            assert_equals("started again", 2, f.starts);
        }
        Fake g;
        g.install();
        AlsaStreamConfig c = config(g);
        c.warm_up = true;
        AlsaStream w = make(c);
        assert_ok("start with warm-up", w.start());
        assert_equals("the warm-up start and the real one", 2, g.starts);
        expect_true("the warm-up was dropped before the real start", g.drops >= 2);
    });
});
