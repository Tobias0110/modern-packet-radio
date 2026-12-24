// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FrontEnd (task 0096 B), recording back end: the log keeps (action, due) in the order performed, record(i) reads it, the log is bounded (later actions are
// counted in lost(), nothing is overwritten), a bad capacity is refused, an index outside the log aborts, and a moved front end keeps its log.
#include "transceiver/front_end.h"

#include <string>
#include <utility>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static TestSuite front_end_suite("FrontEnd", [](Tester& it) {
    it("names of the actions", [] {
        expect_equals("TX_DRIVER_ON", std::string("TX_DRIVER_ON"), std::string(status_name(FrontEndAction::TX_DRIVER_ON)));
        expect_equals("PA_ON", std::string("PA_ON"), std::string(status_name(FrontEndAction::PA_ON)));
        expect_equals("PA_OFF", std::string("PA_OFF"), std::string(status_name(FrontEndAction::PA_OFF)));
        expect_equals("TX_DRIVER_OFF", std::string("TX_DRIVER_OFF"), std::string(status_name(FrontEndAction::TX_DRIVER_OFF)));
    });
    it("a capacity below 1 is refused; a new front end has an empty log", [] {
        expect_error("capacity 0", ErrorCode::SIZE_OUT_OF_RANGE, FrontEnd::create(FrontEndBackend::RECORDING, 0));
        expect_error("capacity -3", ErrorCode::SIZE_OUT_OF_RANGE, FrontEnd::create(FrontEndBackend::RECORDING, -3));
        FrontEnd f = assert_ok("create", FrontEnd::create(FrontEndBackend::RECORDING, 4));
        expect_true("recording back end", f.backend() == FrontEndBackend::RECORDING);
        expect_equals("logged", 0, f.logged());
        expect_equals("lost", 0, f.lost());
    });
    it("the actions of one transmission are logged in the order performed with their due samples (driver and PA on before the start, off after end + tail)", [] {
        FrontEnd f = assert_ok("create", FrontEnd::create(FrontEndBackend::RECORDING, 8));
        const int64_t start = 10000, end = 12000, driver_lead = 300, pa_lead = 100, tail = 50;
        f.perform(FrontEndAction::TX_DRIVER_ON, DeviceSample(start - driver_lead));
        f.perform(FrontEndAction::PA_ON, DeviceSample(start - pa_lead));
        f.perform(FrontEndAction::PA_OFF, DeviceSample(end + tail));
        f.perform(FrontEndAction::TX_DRIVER_OFF, DeviceSample(end + tail));
        assert_equals("logged", 4, f.logged());
        const FrontEndAction expected[4] = {FrontEndAction::TX_DRIVER_ON, FrontEndAction::PA_ON, FrontEndAction::PA_OFF, FrontEndAction::TX_DRIVER_OFF};
        const int64_t due[4] = {start - driver_lead, start - pa_lead, end + tail, end + tail};
        for (int32_t i = 0; i < 4; i++) {
            const FrontEndRecord r = f.record(i);
            expect_true("action " + std::to_string(i), r.action == expected[i]);
            expect_equals("due " + std::to_string(i), due[i], r.due.index());
        }
        expect_true("the driver goes on before the PA", f.record(0).due < f.record(1).due);
        expect_true("the PA goes on before the burst", f.record(1).due < DeviceSample(start));
        expect_true("the PA goes off before the driver or with it", f.record(2).due <= f.record(3).due);
        expect_equals("nothing lost", 0, f.lost());
    });
    it("the log is bounded: the first records are kept, later actions are counted in lost() and never overwrite", [] {
        FrontEnd f = assert_ok("create", FrontEnd::create(FrontEndBackend::RECORDING, 3));
        for (int64_t i = 0; i < 10; i++)
            f.perform(i % 2 == 0 ? FrontEndAction::PA_ON : FrontEndAction::PA_OFF, DeviceSample(100 + i));
        expect_equals("logged stops at the capacity", 3, f.logged());
        expect_equals("lost", 7, f.lost());
        for (int32_t i = 0; i < 3; i++) {
            expect_equals("the first records stay: due " + std::to_string(i), 100 + i, f.record(i).due.index());
            expect_true("the first records stay: action " + std::to_string(i), f.record(i).action == (i % 2 == 0 ? FrontEndAction::PA_ON : FrontEndAction::PA_OFF));
        }
        f.perform(FrontEndAction::PA_ON, DeviceSample(999));
        expect_equals("lost goes on counting", 8, f.lost());
        expect_equals("logged unchanged", 3, f.logged());
    });
    it("a capacity of 1 keeps exactly one record", [] {
        FrontEnd f = assert_ok("create", FrontEnd::create(FrontEndBackend::RECORDING, 1));
        f.perform(FrontEndAction::TX_DRIVER_ON, DeviceSample(5));
        f.perform(FrontEndAction::TX_DRIVER_OFF, DeviceSample(6));
        expect_equals("logged", 1, f.logged());
        expect_equals("lost", 1, f.lost());
        expect_equals("the kept record", 5, f.record(0).due.index());
    });
    it("a moved front end keeps the log and the counters", [] {
        FrontEnd f = assert_ok("create", FrontEnd::create(FrontEndBackend::RECORDING, 2));
        f.perform(FrontEndAction::PA_ON, DeviceSample(1));
        f.perform(FrontEndAction::PA_OFF, DeviceSample(2));
        f.perform(FrontEndAction::PA_OFF, DeviceSample(3));
        FrontEnd g(std::move(f));
        expect_equals("logged", 2, g.logged());
        expect_equals("lost", 1, g.lost());
        expect_equals("record 1", 2, g.record(1).due.index());
    });
    it("record() with an index outside the log aborts", [] {
        FrontEnd f = assert_ok("create", FrontEnd::create(FrontEndBackend::RECORDING, 4));
        f.perform(FrontEndAction::PA_ON, DeviceSample(1));
        assert_aborts("index 1 of a log of 1", "index outside the log", [&] { (void)f.record(1); });
        assert_aborts("index -1", "index outside the log", [&] { (void)f.record(-1); });
        assert_aborts("an index at or beyond the capacity of an empty slot", "index outside the log", [&] { (void)f.record(4); });
    });
});
