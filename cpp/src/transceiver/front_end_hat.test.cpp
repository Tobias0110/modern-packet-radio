// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FrontEnd, HAT back end (task 0097 E.1) against the fake chip: creation and its refusals, the counter-to-time conversion, the queue sorted by due sample, run_due() carrying
// out only what is due and in order (SPI frame 0x0F before the PA, PA off before the driver off), the timing of each action (lateness against its due time, block time),
// the counters, the unmapped mapping, flush() on the shutdown paths, failures counted without stopping the rest, the destructor as the way out, and the ring of timings.
#include <string>
#include <vector>

#include "fake_hat_os.h"
#include "test_framework.h"
#include "transceiver/front_end.h"

using namespace modem;
using namespace test_framework;
using fake_hat::Fake;

namespace {

constexpr int32_t RATE = 150000;
typedef std::vector<std::string> Log;

HatFrontEndConfig config(bool allow_tx = true, bool use_pa = true) {
    HatFrontEndConfig c;
    set_io_path(c.spi_path, "/dev/fake-spi");
    set_io_path(c.gpio_path, "/dev/fake-gpio");
    c.device_rate = RATE;
    c.allow_tx = allow_tx;
    c.use_pa = use_pa;
    return c;
}

// The mapping: device sample 1000 is at the fake's current time.
void publish(SeqlockCell<CounterTimeMap>& cell, const Fake& f) { cell.publish(CounterTimeMap{1000, f.now}); }

int64_t ns_of(int64_t samples) { return samples * 1000000000 / RATE; }

}  // namespace

static TestSuite front_end_hat_suite("FrontEndHat", [](Tester& it) {
    it("counter_to_mono_ns: exact at the stamp, one second per device rate, rounded toward minus infinity before it", [] {
        const CounterTimeMap m{1000, 5000000000};
        assert_equals("at the stamp", 5000000000, counter_to_mono_ns(m, RATE, DeviceSample(1000)));
        assert_equals("one second later", 6000000000, counter_to_mono_ns(m, RATE, DeviceSample(1000 + RATE)));
        assert_equals("one sample later", 5000000000 + 6666, counter_to_mono_ns(m, RATE, DeviceSample(1001)));
        assert_equals("one sample earlier (floor of -6666.67)", 5000000000 - 6667, counter_to_mono_ns(m, RATE, DeviceSample(999)));
        assert_equals("one second earlier", 4000000000, counter_to_mono_ns(m, RATE, DeviceSample(1000 - RATE)));
        expect_true("never published is not valid", !CounterTimeMap{}.valid());
        expect_true("published is valid", m.valid());
    });
    it("create: refusals and what the chip must look like", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        const NonNull<const SeqlockCell<CounterTimeMap>> map = NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell);
        expect_error("RECORDING needs no configuration but HAT does", ErrorCode::ARGUMENT_OUT_OF_RANGE, FrontEnd::create(FrontEndBackend::HAT, 4));
        expect_error("log capacity 0", ErrorCode::SIZE_OUT_OF_RANGE, FrontEnd::create_hat(config(), f.os(), map, 0));
        HatFrontEndConfig c = config();
        c.device_rate = 0;
        expect_error("device rate 0", ErrorCode::ARGUMENT_OUT_OF_RANGE, FrontEnd::create_hat(c, f.os(), map, 4));
        c = config();
        c.spi_path[0] = 0;
        expect_error("no SPI path", ErrorCode::ARGUMENT_OUT_OF_RANGE, FrontEnd::create_hat(c, f.os(), map, 4));
        c = config();
        c.gpio_path[0] = 0;
        expect_error("no GPIO path with use_pa", ErrorCode::ARGUMENT_OUT_OF_RANGE, FrontEnd::create_hat(c, f.os(), map, 4));
        expect_error("allow_tx false", ErrorCode::NOT_SUPPORTED, FrontEnd::create_hat(config(false), f.os(), map, 4));
        expect_true("nothing was sent to the chip", f.frames.empty());
        f.fail_open_spi = true;
        expect_error("SPI open failure", ErrorCode::SYSTEM_CALL_FAILED, FrontEnd::create_hat(config(), f.os(), map, 4));
        f.fail_open_spi = false;
        f.fail_open_gpio = true;
        expect_error("GPIO open failure", ErrorCode::SYSTEM_CALL_FAILED, FrontEnd::create_hat(config(), f.os(), map, 4));
        f.fail_open_gpio = false;
        f.busy_lines = true;
        expect_error("busy PA lines", ErrorCode::SYSTEM_CALL_FAILED, FrontEnd::create_hat(config(), f.os(), map, 4));
        expect_true("no line is held after the failure", f.is_tx_free());
        f.busy_lines = false;
        f.frames.clear();
        f.regs[0] = 0x03;   // ref + rx only: the chip's TX side is not configured
        expect_error("MODE 0x03", ErrorCode::CALL_ORDER, FrontEnd::create_hat(config(), f.os(), map, 4));
        for (const fake_hat::SpiFrame& fr : f.frames)
            expect_true("only reads before the refusal", (fr.first & 0x80) == 0);
        assert_equals("violations", 0, f.violations);
    });
    it("create with a leftover driver bit (MODE 0x0F) writes 0x07 first; the PA lines are held low (RX_HELD)", [] {
        Fake f;
        f.install();
        f.regs[0] = 0x0F;
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 4));
        assert_equals("MODE now", 0x07, static_cast<int32_t>(f.regs[0]));
        expect_true("RX_HELD", fe.pa_state() == PaState::RX_HELD);
        expect_true("driver off", !fe.driver_on());
        expect_true("HAT back end", fe.backend() == FrontEndBackend::HAT);
        assert_equals("log starts empty", 0, fe.logged());
        assert_equals("no pending", 0, fe.pending());
        assert_equals("no timings", 0, fe.timing_count());
    });
    it("one transmission: nothing happens before the due time; then driver on, PA on, PA off, driver off in due order, each with its lateness and block time", [] {
        Fake f;
        f.install();
        f.spi_cost_ns = 20000;
        f.gpio_cost_ns = 5000;
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        const int64_t t0 = f.now;   // the stamp: device sample 1000 is at t0 (the chip reads of create advance the clock after it)
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 8));
        const int64_t start = 1000 + 3000, end = start + 5000, d_lead = 300, p_lead = 100, tail = 50;
        // handed over in a mixed order: the queue sorts by due sample
        fe.perform(FrontEndAction::PA_OFF, DeviceSample(end + tail));   // equal due samples keep the call order: PA off first, as TxPath calls them
        fe.perform(FrontEndAction::TX_DRIVER_OFF, DeviceSample(end + tail));
        fe.perform(FrontEndAction::PA_ON, DeviceSample(start - p_lead));
        fe.perform(FrontEndAction::TX_DRIVER_ON, DeviceSample(start - d_lead));
        assert_equals("pending", 4, fe.pending());
        assert_equals("logged like RECORDING", 4, fe.logged());
        assert_equals("log order is the call order", static_cast<int32_t>(FrontEndAction::PA_OFF), static_cast<int32_t>(fe.record(0).action));
        assert_equals("next due = the driver on", t0 + ns_of(start - d_lead - 1000), fe.next_due_mono_ns());
        assert_equals("nothing due yet", 0, fe.run_due().executed);
        expect_true("no write yet (only the MODE read of create)", f.frames.size() == 1);
        f.now = t0 + ns_of(start - d_lead - 1000) + 400000;      // 0.4 ms after the driver's due time
        FrontEndRunResult r = fe.run_due();
        assert_equals("one executed", 1, r.executed);
        expect_true("driver on", fe.driver_on());
        assert_equals("MODE register", 0x0F, static_cast<int32_t>(f.regs[0]));
        assert_equals("PA still off", 0, static_cast<int32_t>(f.level(22)));
        FrontEndTiming t = fe.timing(0);
        expect_true("action", t.action == FrontEndAction::TX_DRIVER_ON);
        assert_equals("lateness 0.4 ms (plus the clock advance of the SPI call is block time, not lateness)", 400000, t.start_ns - t.due_ns);
        assert_equals("block 20 us", 20000, t.end_ns - t.start_ns);
        f.now = t0 + ns_of(start - p_lead - 1000) + 1000;
        r = fe.run_due();
        assert_equals("PA on executed", 1, r.executed);
        expect_true("GPIO22 high, GPIO23 low", f.level(22) && !f.level(23));
        expect_true("PA_ON state", fe.pa_state() == PaState::TX_ON);
        f.now = t0 + ns_of(end + tail - 1000) + 2000;
        r = fe.run_due();
        assert_equals("PA off and driver off", 2, r.executed);
        assert_equals("no failure", 0, r.failed);
        expect_true("driver off, PA off", !fe.driver_on() && !f.level(22) && fe.pa_state() == PaState::RX_HELD);
        assert_equals("MODE register", 0x07, static_cast<int32_t>(f.regs[0]));
        assert_equals("four timings", 4, fe.timing_count());
        const FrontEndAction order[4] = {FrontEndAction::TX_DRIVER_ON, FrontEndAction::PA_ON, FrontEndAction::PA_OFF, FrontEndAction::TX_DRIVER_OFF};
        for (int32_t i = 0; i < 4; i++)
            expect_true("order " + std::to_string(i), fe.timing(i).action == order[i]);
        const FrontEndStats& s = fe.stats();
        assert_equals("executed", 4, s.executed);
        assert_equals("spi writes", 2, s.spi_writes);
        assert_equals("pa operations", 2, s.pa_operations);
        assert_equals("failed", 0, s.failed);
        assert_equals("max spi block", 20000, s.max_spi_block_ns);
        assert_equals("total spi block", 40000, s.total_spi_block_ns);
        expect_true("max block at least the spi block", s.max_block_ns >= 20000);
        assert_equals("max lateness", 400000, s.max_lateness_ns);
        assert_equals("late actions", 4, s.late_actions);
        assert_equals("unmapped", 0, s.unmapped);
        assert_equals("violations", 0, f.violations);
        assert_equals("pending empty", 0, fe.pending());
        assert_equals("next due with nothing pending", INT64_MAX, fe.next_due_mono_ns());
    });
    it("equal due samples run in call order (PA off, then driver off)", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 8));
        fe.perform(FrontEndAction::PA_ON, DeviceSample(1100));
        fe.perform(FrontEndAction::PA_OFF, DeviceSample(2000));
        fe.perform(FrontEndAction::TX_DRIVER_OFF, DeviceSample(2000));
        f.now += ns_of(5000);
        assert_equals("all three", 3, fe.run_due().executed);
        expect_true("PA on first", fe.timing(0).action == FrontEndAction::PA_ON);
        expect_true("PA off before the driver", fe.timing(1).action == FrontEndAction::PA_OFF && fe.timing(2).action == FrontEndAction::TX_DRIVER_OFF);
        assert_equals("violations", 0, f.violations);
    });
    it("a mapping that was never published: the actions run at once and are counted as unmapped", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 4));
        fe.perform(FrontEndAction::TX_DRIVER_ON, DeviceSample(99999999));
        assert_equals("next due is now", f.now, fe.next_due_mono_ns());
        assert_equals("executed", 1, fe.run_due().executed);
        assert_equals("unmapped", 1, fe.stats().unmapped);
        assert_equals("lateness 0", 0, fe.stats().max_lateness_ns);
    });
    it("flush (shutdown): the queued OFF actions run now, the ON actions are dropped; a PA_OFF without a PA_ON is a no-op", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 8));
        fe.perform(FrontEndAction::TX_DRIVER_ON, DeviceSample(1000 + 150000));
        fe.perform(FrontEndAction::PA_ON, DeviceSample(1000 + 150100));
        fe.perform(FrontEndAction::PA_OFF, DeviceSample(1000 + 160000));
        fe.perform(FrontEndAction::TX_DRIVER_OFF, DeviceSample(1000 + 160000));
        const FrontEndRunResult r = fe.flush();
        assert_equals("the two OFF actions", 2, r.executed);
        assert_equals("no failure (PA_OFF with the PA off is a no-op)", 0, r.failed);
        assert_equals("the ON actions dropped", 2, fe.stats().flushed_on_dropped);
        assert_equals("nothing pending", 0, fe.pending());
        assert_equals("one SPI write (the driver off)", 1, fe.stats().spi_writes);
        assert_equals("no GPIO22 operation", 0, fe.stats().pa_operations);
        expect_true("PA lines low", !f.level(22) && !f.level(23));
    });
    it("a failed SPI write is counted and returned and the remaining actions still run (the PA goes off)", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 8));
        fe.perform(FrontEndAction::PA_ON, DeviceSample(1100));
        fe.perform(FrontEndAction::PA_OFF, DeviceSample(1200));
        fe.perform(FrontEndAction::TX_DRIVER_OFF, DeviceSample(1300));
        f.fail_spi_transfer_after = 0;   // every later transfer fails
        f.frames.clear();
        f.now += ns_of(1000);
        const FrontEndRunResult r = fe.run_due();
        assert_equals("all three ran", 3, r.executed);
        assert_equals("one failed", 1, r.failed);
        expect_true("the error is the system call", r.first_error == ErrorCode::SYSTEM_CALL_FAILED);
        assert_equals("counted", 1, fe.stats().failed);
        expect_true("the PA went on and off", fe.pa_state() == PaState::RX_HELD && !f.level(22));
        expect_true("the failed timing says so", fe.timing(2).failed && fe.timing(2).error == ErrorCode::SYSTEM_CALL_FAILED);
        expect_true("the others did not fail", !fe.timing(0).failed && !fe.timing(1).failed);
        assert_equals("violations", 0, f.violations);
    });
    it("a GPIO failure of the PA is counted (read-back mismatch) and the rest still runs", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 8));
        f.lines[23].stuck_high = true;   // GPIO23 reads high: tx_on refuses to raise GPIO22
        fe.perform(FrontEndAction::PA_ON, DeviceSample(1100));
        fe.perform(FrontEndAction::TX_DRIVER_ON, DeviceSample(1200));
        f.now += ns_of(1000);
        const FrontEndRunResult r = fe.run_due();
        assert_equals("both ran", 2, r.executed);
        assert_equals("the PA failed", 1, r.failed);
        expect_true("GPIO22 never raised", !f.lines[22].driven);
        expect_true("the driver went on", fe.driver_on());
        f.lines[23].stuck_high = false;
    });
    it("use_pa false: no GPIO device is touched and PA actions are refused with NOT_SUPPORTED, counted", [] {
        Fake f;
        f.install();
        f.fail_open_gpio = true;   // would fail if the GPIO device were opened
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(true, false), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 8));
        fe.perform(FrontEndAction::PA_ON, DeviceSample(1100));
        f.now += ns_of(1000);
        const FrontEndRunResult r = fe.run_due();
        assert_equals("failed", 1, r.failed);
        expect_true("not supported", r.first_error == ErrorCode::NOT_SUPPORTED);
        assert_equals("refused counted", 1, fe.stats().refused);
        expect_true("no PA", fe.pa_state() == PaState::IDLE);
        expect_true("no line", f.is_tx_free());
    });
    it("the destructor is the way out: PA off (GPIO22 first), driver off, lines released", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        {
            FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 8));
            fe.perform(FrontEndAction::TX_DRIVER_ON, DeviceSample(1000));
            fe.perform(FrontEndAction::PA_ON, DeviceSample(1000));
            f.now += ns_of(10);
            assert_equals("both on", 2, fe.run_due().executed);
            expect_true("on", fe.driver_on() && f.level(22));
            fe.perform(FrontEndAction::PA_OFF, DeviceSample(999999));   // still queued when the object dies
        }
        assert_equals("MODE register", 0x07, static_cast<int32_t>(f.regs[0]));
        expect_true("lines free and low", f.is_tx_free() && !f.level(22) && !f.level(23));
        assert_equals("violations", 0, f.violations);
        expect_true("GPIO22 went low before GPIO23 was released", f.actions[f.actions.size() - 5] == "set 22 0");
    });
    it("a moved front end keeps the HAT parts; a moved-from one does nothing", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        {
            FrontEnd a = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 4));
            a.perform(FrontEndAction::TX_DRIVER_ON, DeviceSample(1000));
            FrontEnd b(std::move(a));
            assert_equals("pending moved", 1, b.pending());
            assert_equals("log moved", 1, b.logged());
            expect_true("moved-from: no pending, driver off, no timings", a.pending() == 0 && !a.driver_on() && a.timing_count() == 0);
            f.now += ns_of(10);
            assert_equals("run through the new owner", 1, b.run_due().executed);
        }
        assert_equals("MODE register restored by the destructor", 0x07, static_cast<int32_t>(f.regs[0]));
        expect_true("lines free", f.is_tx_free());
    });
    it("more than HAT_PENDING_MAX waiting actions: the oldest runs at once (counted), nothing is lost", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 64));
        for (int32_t i = 0; i < FrontEnd::HAT_PENDING_MAX + 1; i++)
            fe.perform(i % 2 == 0 ? FrontEndAction::TX_DRIVER_ON : FrontEndAction::TX_DRIVER_OFF, DeviceSample(1000000 + i));
        assert_equals("overflow counted", 1, fe.stats().pending_overflow);
        assert_equals("the pending list is full again", FrontEnd::HAT_PENDING_MAX, fe.pending());
        assert_equals("the oldest was executed", 1, fe.timing_count());
        expect_true("it was the first (driver on)", fe.timing(0).action == FrontEndAction::TX_DRIVER_ON && fe.timing(0).due.index() == 1000000);
    });
    it("the ring of timings keeps the last HAT_TIMING_RING actions, oldest first; an index outside aborts", [] {
        Fake f;
        f.install();
        SeqlockCell<CounterTimeMap> cell{CounterTimeMap{}};
        publish(cell, f);
        FrontEnd fe = assert_ok("create", FrontEnd::create_hat(config(), f.os(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&cell), 4));
        const int32_t n = FrontEnd::HAT_TIMING_RING + 6;
        for (int32_t i = 0; i < n; i++) {
            fe.perform(i % 2 == 0 ? FrontEndAction::TX_DRIVER_ON : FrontEndAction::TX_DRIVER_OFF, DeviceSample(1000 + i));
            f.now += ns_of(10);
            assert_equals("one at a time", 1, fe.run_due().executed);
        }
        assert_equals("ring full", FrontEnd::HAT_TIMING_RING, fe.timing_count());
        assert_equals("executed counted beyond the ring", n, fe.stats().executed);
        assert_equals("oldest kept", 1000 + 6, fe.timing(0).due.index());
        assert_equals("newest", 1000 + n - 1, fe.timing(FrontEnd::HAT_TIMING_RING - 1).due.index());
        assert_aborts("index beyond", "index outside the ring", [&] { (void)fe.timing(FrontEnd::HAT_TIMING_RING); });
        assert_aborts("negative index", "index outside the ring", [&] { (void)fe.timing(-1); });
        assert_equals("the recording log is bounded and counted", 4, fe.logged());
        assert_equals("lost", n - 4, static_cast<int32_t>(fe.lost()));
    });
    it("the recording back end has no HAT part: run_due, flush and the readings are empty", [] {
        FrontEnd fe = assert_ok("create", FrontEnd::create(FrontEndBackend::RECORDING, 4));
        fe.perform(FrontEndAction::PA_ON, DeviceSample(5));
        assert_equals("run_due", 0, fe.run_due().executed);
        assert_equals("flush", 0, fe.flush().executed);
        assert_equals("next due", INT64_MAX, fe.next_due_mono_ns());
        assert_equals("pending", 0, fe.pending());
        assert_equals("stats", 0, fe.stats().executed);
        expect_true("no driver, PA idle", !fe.driver_on() && fe.pa_state() == PaState::IDLE);
        assert_equals("name", std::string("HAT"), std::string(status_name(FrontEndBackend::HAT)));
        assert_equals("name", std::string("RECORDING"), std::string(status_name(FrontEndBackend::RECORDING)));
    });
});
