// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The raw sample-file and hex readers of the tests (vector_reader.h). The JSON tests moved to the suite JsonReader (json_reader.test.cpp,
// task 0083 item E).
#include "vector_reader.h"

#include "test_framework.h"

using namespace modem_test;
using namespace test_framework;
using modem::ErrorCode;

static TestSuite vector_reader_suite("VectorReader", [](Tester& it) {
    it("raw little-endian sample files are read with their element counts, a missing file is an error", [] {
        const Buffer<double> taps = assert_ok("read sim/vectors/channel_filter/taps.f64", read_f64("sim/vectors/channel_filter/taps.f64"));
        expect_equals("taps of the channel filter", 125, taps.size());
        const Buffer<float> nv = assert_ok("read the noise variances of the ACK header", read_f32("sim/vectors/stages/burst_rx_ack_cfo3k_hdr_nv.f32"));
        expect_equals("noise variances of the ACK header", 196, nv.size());
        const Buffer<std::complex<float>> z =
            assert_ok("read the equalised symbols of the ACK header", read_cf32("sim/vectors/stages/burst_rx_ack_cfo3k_hdr_z.cf32"));
        expect_equals("equalised symbols of the ACK header", 196, z.size());
        expect_error("a file that does not exist", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, read_f32("sim/vectors/does_not_exist.f32"));
    });
    it("a hex string becomes its bytes, a non-hex character is an error", [] {
        const Buffer<uint8_t> hex = assert_ok("hex 00ff7A", hex_to_bytes(String::from_literal("00ff7A")));
        assert_equals("two hex digits per byte", 3, hex.size());
        expect_true("the bytes are 00 ff 7a", hex[0] == 0x00 && hex[1] == 0xff && hex[2] == 0x7a);
        expect_error("hex 0g", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, hex_to_bytes(String::from_literal("0g")));
    });
});
