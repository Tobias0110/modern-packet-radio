// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// BurstTransceiver in WORKER mode with the HAT front end (task 0097 E.1) against the fake chip and the fake GPIO chip, the real I/O thread (FILE back end in REAL TIME, so that
// the counter-to-time map means something) and the real TX thread: a burst submitted for a device sample switches the SX1255's driver bit ON at (start - driver lead) and OFF
// at (end + tail), the PA lines go through the state machine in between, and everything is off after stop(), after a start() that failed and after the destructor. The fake's
// clock is CLOCK_MONOTONIC here (Fake::real_clock) and every SPI frame / GPIO action is stamped with the device counter at that moment (Fake::probe): the counter is a
// staircase with one step per I/O period (the RX block) that is stamped at the period's scheduled end, so an action that is due at sample D must run when the counter reads
// within (D - block - jitter, D + jitter]: the stated mapping error. The fake is read only after stop() (the threads are joined). A job submitted for a start far in the future
// and stopped at once leaves the ON actions unexecuted (dropped by flush): the driver is never switched on outside a TX window.
#include <atomic>
#include <chrono>
#include <complex>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "fake_hat_os.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "transceiver/burst_transceiver.h"
#include "transceiver/monotonic_clock.h"
#include "transceiver/worker_threads.h"

using namespace modem;
using namespace test_framework;
using fake_hat::Fake;

namespace {

constexpr int32_t RATE = 150000;
constexpr int64_t DRIVER_LEAD = 1500;   // 10 ms
constexpr int64_t PA_LEAD = 750;        // 5 ms
constexpr int64_t TAIL = 750;           // 5 ms
// The tolerance beyond the one-period staircase: the wake-up jitter of the loops on a loaded test machine (sanitizers), in samples (20 ms).
constexpr int64_t JITTER = 3000;

std::atomic<const BurstTransceiver*> g_live{nullptr};

int64_t counter_probe() {
    const BurstTransceiver* t = g_live.load();
    return t != nullptr ? t->device_counter().index() : 0;
}

AddressHash hash_of(const char* t) {
    return assert_ok(std::string("callsign_hash of ") + t, callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t)))));
}

TxJob data_job(int64_t start, uint16_t seq, int32_t n_user) {
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = hash_of("OE3BBB");
    job.header.seq = seq;
    assert_ok("source", header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
    job.has_payload = true;
    job.mode = 6;
    job.rate = 0;
    job.n_user = n_user;
    for (int32_t i = 0; i < n_user; i++)
        job.user[i] = static_cast<uint8_t>((i * 37 + seq * 11 + 5) & 0xFF);
    job.start = DeviceSample(start);
    job.id = 0;
    return job;
}

// Real-time worker mode on the PC (placement none, silence in, TX discarded) with the HAT front end on the fake.
TransceiverConfig hat_config(Fake& f, bool use_pa) {
    TransceiverConfig c;
    c.rx.device_rate = RATE;
    c.rx.v3b = false;
    c.rx.dc_fit = false;
    c.mode = TransceiverMode::WORKER;
    c.io_backend = IoBackend::FILE;
    c.io_realtime = true;
    c.placement = placement_none();
    c.front_end_backend = FrontEndBackend::HAT;
    assert_true("spi path", set_io_path(c.hat.spi_path, "/dev/fake-spi"));
    assert_true("gpio path", set_io_path(c.hat.gpio_path, "/dev/fake-gpio"));
    c.hat.allow_tx = true;
    c.hat.use_pa = use_pa;
    c.pa_fitted = use_pa;
    c.driver_lead = DeviceSampleCount(DRIVER_LEAD);
    c.pa_lead = DeviceSampleCount(PA_LEAD);
    c.tail = DeviceSampleCount(TAIL);
    c.front_end_os = f.os();
    return c;
}

void prepare(Fake& f) {
    f.real_clock = true;
    f.probe = counter_probe;
    f.install();
}

template <typename F> bool wait_for(double timeout_s, F condition) {
    const auto t0 = std::chrono::steady_clock::now();
    while (std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() < timeout_s) {
        if (condition())
            return true;
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    return condition();
}

struct ModeWrite {
    int64_t time, probe;
    uint8_t value;
};

// The writes of the mode register (first byte 0x80 | register 0) in the order of the frames.
std::vector<ModeWrite> mode_writes(const Fake& f) {
    std::vector<ModeWrite> out;
    for (size_t i = 0; i < f.frames.size(); i++)
        if (f.frames[i].first == 0x80)
            out.push_back(ModeWrite{f.frame_times[i], f.frame_probes[i], f.frames[i].second});
    return out;
}

// The time and probe of the n-th occurrence of an action text.
bool find_action(const Fake& f, const char* text, int32_t n, int64_t& time, int64_t& probe) {
    for (size_t i = 0; i < f.actions.size(); i++) {
        if (f.actions[i] == text && n-- == 0) {
            time = f.action_times[i];
            probe = f.action_probes[i];
            return true;
        }
    }
    return false;
}

// The probe of an action due at sample `due`: (due - block - JITTER, due + JITTER].
void expect_at(const char* what, int64_t probe, int64_t due, int64_t block) {
    expect_true(std::string(what) + ": not before the due sample by more than a period and the jitter (probe " + std::to_string(probe) + ", due " + std::to_string(due) + ")",
                probe > due - block - JITTER);
    expect_true(std::string(what) + ": not after the due sample by more than the jitter (probe " + std::to_string(probe) + ", due " + std::to_string(due) + ")", probe <= due + JITTER);
}

}  // namespace

static TestSuite burst_transceiver_hat_suite("BurstTransceiverHat", [](Tester& it) {
    it("two bursts: the driver goes ON at (start - driver lead) and OFF at (end + tail), the PA in between, never ON outside a window, clean after stop and after the destructor", [] {
        Fake f;
        prepare(f);
        int64_t block = 0;
        int64_t starts[2] = {0, 0};
        int64_t lengths[2] = {0, 0};
        {
            BurstTransceiver t = assert_ok("create", BurstTransceiver::create(hat_config(f, true)));
            block = t.block();
            expect_true("the HAT front end", t.tx_path().front_end().backend() == FrontEndBackend::HAT);
            expect_true("PA lines held low after create", t.tx_path().front_end().pa_state() == PaState::RX_HELD);
            g_live.store(&t);
            assert_ok("start", t.start());
            const int64_t now = t.device_counter().index();
            starts[0] = now + 60000;   // 0.4 s ahead
            const SubmitResult r1 = assert_ok("submit 1", t.submit_burst(data_job(starts[0], 1, 40)));
            lengths[0] = r1.device_samples;
            starts[1] = starts[0] + lengths[0] + 45000;   // 0.3 s of pause after the first
            const SubmitResult r2 = assert_ok("submit 2", t.submit_burst(data_job(starts[1], 2, 40)));
            lengths[1] = r2.device_samples;
            expect_true("both queued", r1.status == SubmitStatus::QUEUED && r2.status == SubmitStatus::QUEUED);
            const bool done = wait_for(20.0, [&] { return t.counters().front_end.executed >= 8; });
            expect_true("eight actions executed (two bursts, four each)", done);
            assert_ok("stop", t.stop());
            g_live.store(nullptr);
            const TransceiverCounters c = t.counters();
            expect_equals("no failed action", 0, c.front_end.failed);
            expect_equals("no ERROR event for the front end", 0, c.front_end_error_events);
            expect_equals("jobs built", 2, c.tx.jobs_built);
            expect_equals("nothing dropped by the flush (everything had run)", 0, c.front_end.flushed_on_dropped);
            // the log of the due samples as the TX path queued them
            const FrontEnd& fe = t.tx_path().front_end();
            int32_t n_on = 0, n_off = 0;
            for (int32_t i = 0; i < fe.logged(); i++) {
                const FrontEndRecord r = fe.record(i);
                for (int32_t b = 0; b < 2; b++) {
                    if (r.action == FrontEndAction::TX_DRIVER_ON && r.due.index() == starts[b] - DRIVER_LEAD)
                        n_on++;
                    if (r.action == FrontEndAction::TX_DRIVER_OFF && r.due.index() == starts[b] + lengths[b] + TAIL)
                        n_off++;
                }
            }
            expect_equals("driver ON due at start - lead for both bursts", 2, n_on);
            expect_equals("driver OFF due at end + tail for both bursts", 2, n_off);
        }
        // the fake: the mode-register writes are ON, OFF, ON, OFF (then the OFF of the shutdown); each at the stated counter
        const std::vector<ModeWrite> w = mode_writes(f);
        assert_true("at least four mode writes", w.size() >= 4);
        expect_equals("ON 1", 0x0F, w[0].value);
        expect_equals("OFF 1", 0x07, w[1].value);
        expect_equals("ON 2", 0x0F, w[2].value);
        expect_equals("OFF 2", 0x07, w[3].value);
        int32_t ons = 0;
        for (const ModeWrite& m : w)
            if (m.value == 0x0F)
                ons++;
        expect_equals("exactly two ON writes: never ON outside a TX window", 2, ons);
        for (size_t i = 4; i < w.size(); i++)
            expect_equals("the writes after the bursts are OFF", 0x07, w[i].value);
        expect_at("driver ON 1", w[0].probe, starts[0] - DRIVER_LEAD, block);
        expect_at("driver OFF 1", w[1].probe, starts[0] + lengths[0] + TAIL, block);
        expect_at("driver ON 2", w[2].probe, starts[1] - DRIVER_LEAD, block);
        expect_at("driver OFF 2", w[3].probe, starts[1] + lengths[1] + TAIL, block);
        // the PA: ON between driver ON and the burst, OFF before the driver's OFF (the PA off first)
        int64_t t_on = 0, p_on = 0, t_off = 0, p_off = 0;
        assert_true("PA on 1", find_action(f, "set 22 1", 0, t_on, p_on));
        assert_true("PA off 1", find_action(f, "set 22 0", 0, t_off, p_off));
        expect_true("PA on after the driver on", t_on > w[0].time);
        expect_at("PA ON 1", p_on, starts[0] - PA_LEAD, block);
        expect_true("PA off before the driver off", t_off <= w[1].time);
        expect_at("PA OFF 1", p_off, starts[0] + lengths[0] + TAIL, block);
        int64_t t_on2 = 0, p_on2 = 0;
        assert_true("PA on 2", find_action(f, "set 22 1", 1, t_on2, p_on2));
        expect_at("PA ON 2", p_on2, starts[1] - PA_LEAD, block);
        expect_equals("the PA control rules were never violated", 0, f.violations);
        expect_equals("the chip's mode register ends OFF", 0x07, f.regs[0]);
        expect_true("the destructor freed the PA lines", f.is_tx_free());
    });
    it("without a PA (use_pa false): the driver bit is switched, no GPIO line is ever requested", [] {
        Fake f;
        prepare(f);
        {
            BurstTransceiver t = assert_ok("create", BurstTransceiver::create(hat_config(f, false)));
            expect_true("no PA state machine", t.tx_path().front_end().pa_state() == PaState::IDLE);
            g_live.store(&t);
            assert_ok("start", t.start());
            const SubmitResult r = assert_ok("submit", t.submit_burst(data_job(t.device_counter().index() + 45000, 3, 20)));
            expect_true("queued", r.status == SubmitStatus::QUEUED);
            expect_true("two actions executed", wait_for(20.0, [&] { return t.counters().front_end.executed >= 2; }));
            assert_ok("stop", t.stop());
            g_live.store(nullptr);
            expect_equals("no PA operation", 0, t.counters().front_end.pa_operations);
        }
        const std::vector<ModeWrite> w = mode_writes(f);
        assert_true("at least two writes", w.size() >= 2);
        expect_equals("ON", 0x0F, w[0].value);
        expect_equals("OFF", 0x07, w[1].value);
        expect_true("no GPIO action at all", f.actions.empty());
        expect_equals("violations", 0, f.violations);
    });
    it("stop() with a burst placed for later: the ON actions that were not due are dropped, the driver is never switched on, the lines are clean", [] {
        Fake f;
        prepare(f);
        {
            BurstTransceiver t = assert_ok("create", BurstTransceiver::create(hat_config(f, true)));
            g_live.store(&t);
            assert_ok("start", t.start());
            const SubmitResult r = assert_ok("submit", t.submit_burst(data_job(t.device_counter().index() + 3 * RATE, 4, 20)));   // 3 s ahead (the TX ring holds 4 s)
            expect_true("queued", r.status == SubmitStatus::QUEUED);
            expect_true("the TX thread placed it", wait_for(10.0, [&] { return t.counters().tx.jobs_built >= 1; }));
            assert_ok("stop", t.stop());
            g_live.store(nullptr);
            const TransceiverCounters c = t.counters();
            expect_equals("the job was placed, not refused", 0, c.tx.jobs_refused);
            expect_equals("the driver ON and the PA ON were dropped", 2, c.front_end.flushed_on_dropped);
            expect_true("the cut burst is counted", c.tx_samples_cancelled_at_stop > 0);
            expect_true("the front end says the driver is off", !c.driver_on);
        }
        for (const ModeWrite& m : mode_writes(f))
            expect_equals("every mode write is OFF", 0x07, m.value);
        for (const std::string& a : f.actions)
            expect_true("GPIO22 was never driven high: " + a, a != "set 22 1");
        expect_equals("violations", 0, f.violations);
        expect_equals("the chip's mode register ends OFF", 0x07, f.regs[0]);
        expect_true("lines freed", f.is_tx_free());
    });
    it("start() that fails half way (the operating system refuses the I/O thread's placement): the front end is in its safe state, the object stopped, the lines freed by the destructor", [] {
        Fake f;
        prepare(f);
        {
            TransceiverConfig c = hat_config(f, true);
            c.placement.io.core = 1000;   // a core the machine does not have: pthread_create refuses the I/O thread, after the TX thread was started
            BurstTransceiver t = assert_ok("create", BurstTransceiver::create(c));
            expect_error("start refused", ErrorCode::SYSTEM_CALL_FAILED, t.start());
            expect_true("STOPPED", t.state() == TransceiverState::STOPPED);
            expect_true("the driver bit is off", !t.tx_path().front_end().driver_on());
            expect_true("the PA state machine is in RX_HELD", t.tx_path().front_end().pa_state() == PaState::RX_HELD);
            expect_equals("the chip's mode register", 0x07, f.regs[0]);
        }
        for (const ModeWrite& m : mode_writes(f))
            expect_equals("every mode write is OFF", 0x07, m.value);
        expect_equals("violations", 0, f.violations);
        expect_true("lines freed", f.is_tx_free());
    });
    it("start() with a dead stream (the RX file cannot be read: the I/O thread gives the stream up before the first period): an Error, the front end safe", [] {
        Fake f;
        prepare(f);
        {
            TransceiverConfig c = hat_config(f, true);
            assert_true("a directory as the RX file: open succeeds, read fails (EISDIR)", set_io_path(c.io_rx_path, "/tmp"));
            BurstTransceiver t = assert_ok("create", BurstTransceiver::create(c));
            expect_error("start refused: no first period", ErrorCode::SYSTEM_CALL_FAILED, t.start());
            expect_true("STOPPED", t.state() == TransceiverState::STOPPED);
            expect_true("the driver bit is off", !t.tx_path().front_end().driver_on());
        }
        for (const ModeWrite& m : mode_writes(f))
            expect_equals("every mode write is OFF", 0x07, m.value);
        expect_equals("violations", 0, f.violations);
        expect_true("lines freed", f.is_tx_free());
    });
    it("creation: the HAT front end needs worker mode and pa_fitted equal to use_pa; allow_tx, a missing device and a half-set table are refused; nothing is left open", [] {
        Fake f;
        prepare(f);
        TransceiverConfig step = hat_config(f, true);
        step.mode = TransceiverMode::STEP;
        step.io_backend = IoBackend::NONE;
        expect_error("HAT in step mode", ErrorCode::NOT_SUPPORTED, BurstTransceiver::create(step));
        TransceiverConfig bad = hat_config(f, true);
        bad.pa_fitted = false;
        expect_error("pa_fitted differs from use_pa", ErrorCode::ARGUMENT_OUT_OF_RANGE, BurstTransceiver::create(bad));
        bad = hat_config(f, true);
        bad.hat.allow_tx = false;
        expect_error("allow_tx false", ErrorCode::NOT_SUPPORTED, BurstTransceiver::create(bad));
        bad = hat_config(f, true);
        bad.front_end_os.now_ns = nullptr;
        expect_error("half-set OS table", ErrorCode::ARGUMENT_OUT_OF_RANGE, BurstTransceiver::create(bad));
        Fake g;
        prepare(g);
        g.fail_open_spi = true;
        expect_error("no SPI device", ErrorCode::SYSTEM_CALL_FAILED, BurstTransceiver::create(hat_config(g, true)));
        expect_true("no line was requested", g.is_tx_free());
        Fake h;
        prepare(h);
        h.regs[0] = 0x00;   // the chip's TX side is not configured
        expect_error("mode register not configured", ErrorCode::CALL_ORDER, BurstTransceiver::create(hat_config(h, true)));
        expect_true("no line was requested", h.is_tx_free());
    });
});
