// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0086 C: gaps of the coverage pass in frame/ (argument errors of the payload functions).
#include "base/buffer.h"
#include "frame/payload.h"
#include "frame/scrambler.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static TestSuite frame_edges_suite("FrameEdges", [](Tester& it) {
    it("negative lengths, bit counts and sizes above the frame definition are ARGUMENT_OUT_OF_RANGE or PAYLOAD_TOO_LONG errors", [] {
        assert_error("payload_layout of length -1", ErrorCode::ARGUMENT_OUT_OF_RANGE, payload_layout(-1, 0));
        assert_error("n_symbols of -1 information bits", ErrorCode::ARGUMENT_OUT_OF_RANGE, n_symbols(-1, 0));
        assert_error("n_symbols of mode 11", ErrorCode::ARGUMENT_OUT_OF_RANGE, n_symbols(100, 11));
        Buffer<uint8_t> user = assert_ok("7937 user bytes", Buffer<uint8_t>::create(MAX_USER_BYTES + 1));
        Buffer<uint8_t> framed = assert_ok("framed bytes", Buffer<uint8_t>::create(9000));
        assert_error("frame_payload of MAX_USER_BYTES + 1 user bytes", ErrorCode::PAYLOAD_TOO_LONG, frame_payload(user.const_span(), framed.span()));
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        Buffer<uint8_t> bits = assert_ok("bits of 65536 bytes", Buffer<uint8_t>::create(8 * 65536));
        Buffer<uint8_t> out = assert_ok("user bytes", Buffer<uint8_t>::create(65536));
        Buffer<uint8_t> ok = assert_ok("codeword flags", Buffer<uint8_t>::create(200));
        assert_error("descramble of 65536 raw bytes", ErrorCode::ARGUMENT_OUT_OF_RANGE, descramble(scrambler, bits.const_span(), 0, out.span(), ok.span()));
        assert_error("descramble of 7 bits", ErrorCode::ARGUMENT_OUT_OF_RANGE, descramble(scrambler, bits.slice(0, 7), 0, out.span(), ok.span()));
        assert_error("descramble of 24 bits, less than a CRC-32", ErrorCode::ARGUMENT_OUT_OF_RANGE, descramble(scrambler, bits.slice(0, 24), 0, out.span(), ok.span()));
    });
});
