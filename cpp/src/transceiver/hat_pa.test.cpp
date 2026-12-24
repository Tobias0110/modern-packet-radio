// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// HatPa (task 0097 E.1): the PA-control state machine of tools/hat_pa.py ported, with the tests of tests/test_hat_pa.py ported (same sequences, same refusals) against a
// fake GPIO chip that checks the rule after every ioctl (never both inputs high, GPIO22 high only with GPIO23 driven low, GPIO23 never driven high, never freed while
// GPIO22 is high): every forbidden transition is refused and changes nothing, every way out drives GPIO22 low first, all sequences of up to six calls keep the rule.
#include "transceiver/hat_pa.h"

#include <string>
#include <utility>
#include <vector>

#include "fake_hat_os.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
using fake_hat::Fake;

namespace {

typedef std::vector<std::string> Log;

std::string j(const Log& log) {
    std::string out;
    for (const std::string& a : log)
        out += a + "; ";
    return out;
}

// One call by name; true when it was refused or failed.
bool call(HatPa& pa, const std::string& name) {
    if (name == "hold_rx") return pa.hold_rx().is_error();
    if (name == "tx_on") return pa.tx_on().is_error();
    if (name == "tx_off") return pa.tx_off().is_error();
    if (name == "release") return pa.release().is_error();
    if (name == "drive_rx_high") return pa.drive_rx_high().is_error();
    if (name == "shutdown") { pa.shutdown(); return false; }
    return true;
}

struct Snapshot {
    PaState state;
    size_t actions;
    bool l22, l23;
    int32_t fd22, fd23;
    bool operator==(const Snapshot& o) const { return state == o.state && actions == o.actions && l22 == o.l22 && l23 == o.l23 && fd22 == o.fd22 && fd23 == o.fd23; }
};
Snapshot snap(const HatPa& pa, const Fake& f) { return Snapshot{pa.state(), f.actions.size(), f.level(22), f.level(23), f.lines[22].fd, f.lines[23].fd}; }

HatPa make(Fake& f) {
    f.install();
    return assert_ok("create", HatPa::create(f.os(), "/dev/fake-gpio"));
}

}  // namespace

static TestSuite hat_pa_suite("HatPa", [](Tester& it) {
    it("the chip device that cannot be opened is a SYSTEM_CALL_FAILED", [] {
        Fake f;
        f.fail_open_gpio = true;
        f.install();
        expect_error("open", ErrorCode::SYSTEM_CALL_FAILED, HatPa::create(f.os(), "/dev/fake-gpio"));
        expect_error("missing path", ErrorCode::SYSTEM_CALL_FAILED, HatPa::create(f.os(), "/dev/nothing"));
    });
    it("hold_rx drives GPIO23 low first, then GPIO22 low, both read back", [] {
        Fake f;
        HatPa pa = make(f);
        expect_true("starts IDLE", pa.state() == PaState::IDLE);
        assert_no_error("hold_rx", pa.hold_rx());
        expect_true("RX_HELD", pa.state() == PaState::RX_HELD);
        assert_equals("sequence", j(Log({"request_low 23", "request_low 22"})), j(f.actions));
        expect_true("both low", !f.level(22) && !f.level(23));
        assert_equals("no violation", 0, f.violations);
    });
    it("the normal cycle: order of every hardware action, line levels, end state", [] {
        Fake f;
        {
            HatPa pa = make(f);
            assert_no_error("hold_rx", pa.hold_rx());
            assert_no_error("tx_on", pa.tx_on());
            expect_true("TX_ON", pa.state() == PaState::TX_ON);
            expect_true("GPIO22 high, GPIO23 low", f.level(22) && !f.level(23));
            assert_no_error("tx_off", pa.tx_off());
            assert_no_error("release", pa.release());
            expect_true("IDLE", pa.state() == PaState::IDLE);
        }
        assert_equals("sequence", j(Log({"request_low 23", "request_low 22", "set 22 1", "set 22 0", "input 22", "free 22", "input 23", "free 23"})), j(f.actions));
        expect_true("nothing held", f.is_tx_free() && !f.level(22) && !f.level(23));
        assert_equals("no violation", 0, f.violations);
    });
    it("every forbidden transition is refused with CALL_ORDER and changes nothing", [] {
        struct Case { std::vector<std::string> setup; std::string action; };
        const Case cases[] = {
            {{}, "tx_on"}, {{}, "tx_off"}, {{}, "release"},
            {{"hold_rx"}, "hold_rx"}, {{"hold_rx"}, "tx_off"},
            {{"hold_rx", "tx_on"}, "tx_on"}, {{"hold_rx", "tx_on"}, "release"}, {{"hold_rx", "tx_on"}, "hold_rx"},
            {{}, "drive_rx_high"}, {{"hold_rx"}, "drive_rx_high"}, {{"hold_rx", "tx_on"}, "drive_rx_high"},
        };
        for (const Case& c : cases) {
            Fake f;
            HatPa pa = make(f);
            for (const std::string& s : c.setup)
                expect_true("setup " + s, !call(pa, s));
            const Snapshot before = snap(pa, f);
            const int32_t refused_before = pa.refused();
            auto result = c.action == "tx_on" ? pa.tx_on() : c.action == "tx_off" ? pa.tx_off() : c.action == "release" ? pa.release() : c.action == "hold_rx" ? pa.hold_rx() : pa.drive_rx_high();
            expect_error("refused: " + c.action, ErrorCode::CALL_ORDER, result);
            expect_true("a refused transition changed something: " + c.action, snap(pa, f) == before);
            assert_equals("refusal counted", refused_before + 1, pa.refused());
            assert_equals("no violation", 0, f.violations);
        }
    });
    it("every sequence of up to six calls keeps the rule; refused calls change nothing; shutdown always ends IDLE with both lines free", [] {
        const char* calls[6] = {"hold_rx", "tx_on", "tx_off", "release", "drive_rx_high", "shutdown"};
        int64_t n = 0;
        for (int32_t k = 1; k <= 6; k++) {
            int64_t total = 1;
            for (int32_t i = 0; i < k; i++) total *= 6;
            for (int64_t code = 0; code < total; code++) {
                Fake f;
                HatPa pa = make(f);
                int64_t c = code;
                for (int32_t i = 0; i < k; i++) {
                    const std::string name = calls[c % 6];
                    c /= 6;
                    const Snapshot before = snap(pa, f);
                    const bool failed = call(pa, name);
                    if (failed && name != "hold_rx")
                        if (!(snap(pa, f) == before)) {
                            expect_true("refused call changed something: " + name, false);
                            return;
                        }
                    n++;
                }
                if (!pa.shutdown() || pa.state() != PaState::IDLE || !f.is_tx_free() || f.level(22) || f.level(23) || f.violations != 0) {
                    expect_true("a sequence broke the rule (code " + std::to_string(code) + ", length " + std::to_string(k) + ")", false);
                    return;
                }
            }
        }
        expect_true("more than 50000 calls checked", n > 50000);
    });
    it("shutdown from TX_ON drives GPIO22 low first, then releases GPIO22 and GPIO23 in order", [] {
        Fake f;
        HatPa pa = make(f);
        assert_no_error("hold", pa.hold_rx());
        assert_no_error("on", pa.tx_on());
        const size_t n = f.actions.size();
        expect_true("shutdown ok", pa.shutdown());
        assert_equals("order", j(Log({"set 22 0", "input 22", "free 22", "input 23", "free 23"})), j(Log(f.actions.begin() + static_cast<std::ptrdiff_t>(n), f.actions.end())));
        assert_equals("no violation", 0, f.violations);
    });
    it("the destructor is the way out: a PA left on is switched off, GPIO22 first", [] {
        Fake f;
        {
            HatPa pa = make(f);
            assert_no_error("hold", pa.hold_rx());
            assert_no_error("on", pa.tx_on());
        }
        expect_true("lines free", f.is_tx_free() && !f.level(22));
        assert_equals("last actions", j(Log({"set 22 0", "input 22", "free 22", "input 23", "free 23"})), j(Log(f.actions.end() - 5, f.actions.end())));
        assert_equals("no violation", 0, f.violations);
    });
    it("a moved HatPa keeps the lines and the moved-from one does nothing", [] {
        Fake f;
        f.install();
        HatPa a = assert_ok("create", HatPa::create(f.os(), "/dev/fake-gpio"));
        assert_no_error("hold", a.hold_rx());
        {
            HatPa b(std::move(a));
            expect_true("RX_HELD in the new owner", b.state() == PaState::RX_HELD);
            expect_true("lines held", !f.is_tx_free());
        }
        expect_true("the new owner released them", f.is_tx_free());
        assert_equals("no violation", 0, f.violations);
    });
    it("GPIO22 reads high after it was driven low (a fault): GPIO23 is never released", [] {
        Fake f;
        HatPa pa = make(f);
        assert_no_error("hold", pa.hold_rx());
        assert_no_error("on", pa.tx_on());
        f.lines[22].stuck_high = true;
        expect_true("shutdown reports the failure", !pa.shutdown());
        expect_true("GPIO23 still held, driven low", f.lines[23].fd >= 0 && f.lines[23].output && !f.lines[23].driven);
        expect_true("never freed", std::string("free 23") != (f.actions.empty() ? "" : f.actions.back()));
        for (const std::string& a : f.actions)
            expect_true("no release of 23: " + a, a != "input 23" && a != "free 23");
    });
    it("GPIO22 reads high after hold_rx (a fault): GPIO23 stays held", [] {
        Fake f;
        HatPa pa = make(f);
        assert_no_error("hold", pa.hold_rx());
        f.lines[22].stuck_high = true;
        expect_true("shutdown fails", !pa.shutdown());
        expect_true("GPIO23 held", f.lines[23].fd >= 0);
        for (const std::string& a : f.actions)
            expect_true("no release of 23: " + a, a != "input 23" && a != "free 23");
    });
    it("GPIO23 does not read low: hold_rx fails, GPIO22 is never requested or driven high", [] {
        Fake f;
        f.lines[23].stuck_high = true;
        HatPa pa = make(f);
        expect_error("hold_rx", ErrorCode::SYSTEM_CALL_FAILED, pa.hold_rx());
        for (const std::string& a : f.actions)
            expect_true("no GPIO22 action: " + a, a.find("22") == std::string::npos);
        expect_error("tx_on afterwards", ErrorCode::CALL_ORDER, pa.tx_on());
        expect_true("GPIO22 never high", !f.lines[22].driven && f.lines[22].fd < 0);
    });
    it("busy lines: hold_rx fails without driving anything", [] {
        Fake f;
        f.busy_lines = true;
        HatPa pa = make(f);
        expect_error("hold_rx", ErrorCode::SYSTEM_CALL_FAILED, pa.hold_rx());
        expect_true("no hardware action", f.actions.empty());
        expect_true("still IDLE", pa.state() == PaState::IDLE);
        expect_true("errors counted", pa.errors() >= 1);
    });
    it("status names", [] {
        assert_equals("IDLE", std::string("IDLE"), std::string(status_name(PaState::IDLE)));
        assert_equals("RX23", std::string("RX23"), std::string(status_name(PaState::RX23)));
        assert_equals("RX_HELD", std::string("RX_HELD"), std::string(status_name(PaState::RX_HELD)));
        assert_equals("TX_ON", std::string("TX_ON"), std::string(status_name(PaState::TX_ON)));
    });
});
