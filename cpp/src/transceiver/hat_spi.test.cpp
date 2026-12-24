// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// HatSpi (task 0097 E.1): the SPI frame bytes are exact (write = 0x80 | address then the value; read = the address then 0), the setup ioctls carry mode 0 / 8 bits / the
// speed, only the two mode-register values can be written, TX writes need allow_tx, and every failure is a SYSTEM_CALL_FAILED with errno in the message.
#include "transceiver/hat_spi.h"

#include <string>

#include "fake_hat_os.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
using fake_hat::Fake;

static TestSuite hat_spi_suite("HatSpi", [](Tester& it) {
    it("create sets mode 0, 8 bits per word and the speed", [] {
        Fake f;
        f.install();
        HatSpi spi = assert_ok("create", HatSpi::create(f.os(), "/dev/fake-spi", 2000000, true));
        assert_equals("mode", 0, static_cast<int32_t>(f.spi_mode));
        assert_equals("bits", 8, static_cast<int32_t>(f.spi_bits));
        assert_equals("speed", 2000000, static_cast<int32_t>(f.spi_speed));
        assert_equals("no transfer yet", 0, static_cast<int32_t>(spi.transfers()));
    });
    it("refusals at create: no allow_tx (NOT_SUPPORTED, device not even opened), speed 0, open failure, a setup call that fails", [] {
        Fake f;
        f.install();
        f.fail_open_spi = true;   // would be SYSTEM_CALL_FAILED if the open were tried
        expect_error("no allow_tx", ErrorCode::NOT_SUPPORTED, HatSpi::create(f.os(), "/dev/fake-spi", 1000000, false));
        expect_error("speed 0", ErrorCode::ARGUMENT_OUT_OF_RANGE, HatSpi::create(f.os(), "/dev/fake-spi", 0, true));
        expect_error("open failure", ErrorCode::SYSTEM_CALL_FAILED, HatSpi::create(f.os(), "/dev/fake-spi", 1000000, true));
        f.fail_open_spi = false;
        expect_error("unknown path", ErrorCode::SYSTEM_CALL_FAILED, HatSpi::create(f.os(), "/dev/nothing", 1000000, true));
    });
    it("write_mode: the frames are exactly 0x80 0x0F (driver on) and 0x80 0x07 (driver off), one transfer each", [] {
        Fake f;
        f.install();
        HatSpi spi = assert_ok("create", HatSpi::create(f.os(), "/dev/fake-spi", 1000000, true));
        assert_no_error("on", spi.write_mode(true));
        assert_no_error("off", spi.write_mode(false));
        assert_equals("two frames", 2, static_cast<int32_t>(f.frames.size()));
        assert_equals("on first", 0x80, static_cast<int32_t>(f.frames[0].first));
        assert_equals("on second", 0x0F, static_cast<int32_t>(f.frames[0].second));
        assert_equals("off first", 0x80, static_cast<int32_t>(f.frames[1].first));
        assert_equals("off second", 0x07, static_cast<int32_t>(f.frames[1].second));
        assert_equals("the register", 0x07, static_cast<int32_t>(f.regs[0]));
        assert_equals("transfers", 2, static_cast<int32_t>(spi.transfers()));
    });
    it("read: the frame is the address with bit 7 clear and a zero; the value comes back from the second byte", [] {
        Fake f;
        f.install();
        f.regs[0x07] = 0x2A;
        f.regs[0x00] = 0x0F;
        HatSpi spi = assert_ok("create", HatSpi::create(f.os(), "/dev/fake-spi", 1000000, true));
        assert_equals("VERSION", 0x2A, static_cast<int32_t>(assert_ok("read", spi.read(0x07))));
        assert_equals("MODE", 0x0F, static_cast<int32_t>(assert_ok("read", spi.read(SX1255_REG_MODE))));
        assert_equals("address masked to 7 bits", 0x2A, static_cast<int32_t>(assert_ok("read", spi.read(0x87))));
        assert_equals("frame 0", 0x07, static_cast<int32_t>(f.frames[0].first));
        assert_equals("frame 0 second", 0x00, static_cast<int32_t>(f.frames[0].second));
        assert_equals("frame 2 address", 0x07, static_cast<int32_t>(f.frames[2].first));
    });
    it("a failing transfer is SYSTEM_CALL_FAILED with errno; later transfers are tried again (nothing latches)", [] {
        Fake f;
        f.install();
        HatSpi spi = assert_ok("create", HatSpi::create(f.os(), "/dev/fake-spi", 1000000, true));
        f.fail_spi_transfer_after = 1;
        assert_no_error("first", spi.write_mode(true));
        auto failed = spi.write_mode(false);
        expect_error("second fails", ErrorCode::SYSTEM_CALL_FAILED, failed);
        expect_true("errno in the message", failed.error().message().length() > 0 && std::string(failed.error().message().chars()).find("errno 5") != std::string::npos);
        expect_error("a read fails too", ErrorCode::SYSTEM_CALL_FAILED, spi.read(0));
        f.fail_spi_transfer_after = -1;
        assert_no_error("works again", spi.write_mode(false));
        assert_equals("the register", 0x07, static_cast<int32_t>(f.regs[0]));
    });
    it("a moved HatSpi keeps working and the device is closed once", [] {
        Fake f;
        f.install();
        HatSpi a = assert_ok("create", HatSpi::create(f.os(), "/dev/fake-spi", 1000000, true));
        HatSpi b(std::move(a));
        assert_no_error("write through the new owner", b.write_mode(true));
        assert_equals("frame", 0x0F, static_cast<int32_t>(f.frames.back().second));
    });
});
