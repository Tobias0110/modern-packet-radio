// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/tx_frame.h"

#include <cstring>

#include "base/buffer.h"
#include "fec/bit_packing.h"
#include "fec/viterbi.h"
#include "fec/interleaver.h"
#include "frame/header_block.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx_inputs.h"

using namespace modem;
using namespace test_framework;

static Header data_header(uint16_t seq) {
    Header h = header_defaults();
    const uint8_t call[6] = {'O', 'E', '3', 'T', 'E', 'C'};
    expect_true("header_set_source(h, Span<const uint8_t>(call, 6)).has_value()", header_set_source(h, Span<const uint8_t>(call, 6)).has_value());
    h.seq = seq;
    return h;
}

static TestSuite tx_frame_suite("TxFrame", [](Tester& it) {
    it("the rate index is the nearest of the three symbol rates, ties to the first", [] {
        expect_equals("rate_index(28300)", 0, rate_index(28300));
        expect_equals("rate_index(14150)", 1, rate_index(14150));
        expect_equals("rate_index(7080)", 2, rate_index(7080));
        expect_equals("rate_index(7075)", 2, rate_index(7075));
        expect_equals("rate_index(20000)", 1, rate_index(20000));    // nearer to 14150 than to 28300
        expect_equals("rate_index(21225)", 0, rate_index(21225));    // exactly in the middle of 28300 and 14150: the first, like np.argmin
        expect_equals("rate_index(0.0 / 0.0)", 0, rate_index(0.0 / 0.0));
    });
    it("an encoded burst decodes with the receive functions to the header and the user bytes in every mode", [] {
        // the whole chain once: encode_burst, then every stage undone by the receiver functions of this module
        TxFrameEncoder encoder = assert_ok("TxFrameEncoder", TxFrameEncoder::create());
        HeaderBlockDecoder header_decoder = assert_ok("HeaderBlockDecoder", HeaderBlockDecoder::create());
        ViterbiDecoder viterbi = assert_ok("ViterbiDecoder", ViterbiDecoder::create(8 * MAX_CW_BYTES));
        Interleaver interleaver = assert_ok("Interleaver", Interleaver::create(2 * (8 * MAX_CW_BYTES + CONV_TAIL)));
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        Buffer<uint8_t> user = assert_ok("Buffer of MAX_USER_BYTES user bytes", Buffer<uint8_t>::create(MAX_USER_BYTES));
        Buffer<uint8_t> header_bits = assert_ok("Buffer of HEADER_CODED_BITS bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        Buffer<uint8_t> payload_bits = assert_ok("Buffer of MAX_PAYLOAD_CODED_BITS bits", Buffer<uint8_t>::create(MAX_PAYLOAD_CODED_BITS));
        Buffer<int8_t> soft = assert_ok("Buffer of MAX_PAYLOAD_CODED_BITS soft values", Buffer<int8_t>::create(MAX_PAYLOAD_CODED_BITS));
        Buffer<int8_t> deint = assert_ok("Buffer of deinterleaved soft values", Buffer<int8_t>::create(2 * (8 * MAX_CW_BYTES + CONV_TAIL)));
        Buffer<uint8_t> decoded = assert_ok("Buffer of 64000 decoded bits", Buffer<uint8_t>::create(8 * 8000));
        Buffer<uint8_t> back = assert_ok("Buffer of MAX_USER_BYTES received bytes", Buffer<uint8_t>::create(MAX_USER_BYTES));
        const int32_t sizes[] = {1, 20, 250, 496, 497, 993, 3000, 7936};
        for (int32_t trial = 0; trial < 16; trial++) {
            const int32_t mode = trial % N_MODES;
            const int32_t rate = trial % 3;
            const int32_t n_user = sizes[trial % 8];
            modem_test::fill_user_gen(static_cast<uint32_t>(500 + trial), user.slice(0, n_user));
            Header h = data_header(static_cast<uint16_t>(trial * 4099 + 11));
            const int32_t want_bits = assert_ok("payload_coded_bits(n_user, mode)", payload_coded_bits(n_user, mode));
            auto burst = encoder.encode_burst(h, true, mode, rate, user.slice(0, n_user), header_bits.span(), payload_bits.slice(0, want_bits));
            assert_true("encode_burst gives a burst", burst.has_value());
            const BurstBits b = burst.release_value();
            expect_equals("payload bits of the burst", want_bits, b.payload_bits);
            expect_equals("header bits of the burst", HEADER_CODED_BITS, b.header_bits);
            expect_true("header of the burst carries mode, rate and payload length", b.header.mode == mode && b.header.rate == rate && b.header.length == assert_ok("payload_length(n_user)", payload_length(n_user)));
            // receive side, noiseless soft values (bit 0 = +): header
            for (int32_t i = 0; i < HEADER_CODED_BITS; i++)
                soft[i] = header_bits[i] != 0 ? -64 : 64;
            Header got = header_defaults();
            expect_true("header_decoder.decode(soft.slice(0, HEADER_CODED_BITS), got).has_value()", header_decoder.decode(soft.slice(0, HEADER_CODED_BITS), got).has_value());
            expect_true("decoded header has crc_ok and the mode, rate, length and seq of the sent header", got.crc_ok && got.mode == mode && got.rate == rate && got.length == b.header.length && got.seq == h.seq);
            // payload: per codeword deinterleave, decode, concatenate, descramble
            const PayloadLayout layout = assert_ok("payload_layout(got.length, got.mode)", payload_layout(got.length, got.mode));
            ptrdiff_t at = 0;
            ptrdiff_t out = 0;
            for (int32_t i = 0; i < layout.n_codewords; i++) {
                const int32_t n = layout.coded[i];
                for (int32_t j = 0; j < n; j++)
                    soft[j] = payload_bits[at + j] != 0 ? -64 : 64;
                expect_true("interleaver.deinterleave_soft(soft.slice(0, n), deint.slice(0, n)).has_value()", interleaver.deinterleave_soft(soft.slice(0, n), deint.slice(0, n)).has_value());
                expect_true("viterbi.decode_codeword(deint.slice(0, n), mode, decoded.slice(out, 8 * layout.bytes[i])).has_value()", viterbi.decode_codeword(deint.slice(0, n), mode, decoded.slice(out, 8 * layout.bytes[i])).has_value());
                at += n;
                out += 8 * layout.bytes[i];
            }
            expect_equals("coded bits consumed equal the coded bits of the burst", want_bits, at);
            uint8_t ok[MAX_CODEWORDS];
            expect_true("descramble(scrambler, decoded.slice(0, out), got.seq, back.slice(0, n_user), Span<uint8_t>(ok, layout.n_codewords)).has_value()", descramble(scrambler, decoded.slice(0, out), got.seq, back.slice(0, n_user), Span<uint8_t>(ok, layout.n_codewords)).has_value());
            for (int32_t i = 0; i < layout.n_codewords; i++)
                expect_equals("codeword i checks as good", 1, ok[i]);
            expect_true("received user bytes equal the sent user bytes", memcmp(back.data(), user.data(), static_cast<size_t>(n_user)) == 0);
        }
    });
    it("encoding the same payload gives the same bits on the same and on another encoder, a different seq changes them", [] {
        TxFrameEncoder first = assert_ok("TxFrameEncoder", TxFrameEncoder::create());
        TxFrameEncoder second = assert_ok("TxFrameEncoder", TxFrameEncoder::create());
        Buffer<uint8_t> user = assert_ok("Buffer of 600 user bytes", Buffer<uint8_t>::create(600));
        modem_test::fill_user_gen(99, user.span());
        Buffer<uint8_t> a = assert_ok("Buffer a", Buffer<uint8_t>::create(MAX_PAYLOAD_CODED_BITS));
        Buffer<uint8_t> b = assert_ok("Buffer b", Buffer<uint8_t>::create(MAX_PAYLOAD_CODED_BITS));
        Buffer<uint8_t> other = assert_ok("Buffer other", Buffer<uint8_t>::create(MAX_PAYLOAD_CODED_BITS));
        const int32_t n = assert_ok("payload_coded_bits(600, 5)", payload_coded_bits(600, 5));
        expect_true("encode_payload of the reference frame (mode 5, 600 bytes)", first.encode_payload(user.const_span(), 5, 5, a.slice(0, n)).has_value());
        // another frame in between (different mode and size), then the same call again, on the same and on another instance
        expect_true("encode_payload of another frame (mode 10, 50 bytes) in between", first.encode_payload(user.slice(0, 50), 6, 10, other.slice(0, assert_ok("payload_coded_bits(50, 10)", payload_coded_bits(50, 10)))).has_value());
        expect_true("first.encode_payload(user.const_span(), 5, 5, b.slice(0, n)).has_value()", first.encode_payload(user.const_span(), 5, 5, b.slice(0, n)).has_value());
        expect_true("memcmp(a.data(), b.data(), static_cast<size_t>(n)) == 0", memcmp(a.data(), b.data(), static_cast<size_t>(n)) == 0);
        expect_true("second.encode_payload(user.const_span(), 5, 5, b.slice(0, n)).has_value()", second.encode_payload(user.const_span(), 5, 5, b.slice(0, n)).has_value());
        expect_true("memcmp(a.data(), b.data(), static_cast<size_t>(n)) == 0", memcmp(a.data(), b.data(), static_cast<size_t>(n)) == 0);
        // a different seq changes the bits (the scrambler)
        expect_true("second.encode_payload(user.const_span(), 6, 5, b.slice(0, n)).has_value()", second.encode_payload(user.const_span(), 6, 5, b.slice(0, n)).has_value());
        expect_true("memcmp(a.data(), b.data(), static_cast<size_t>(n)) != 0", memcmp(a.data(), b.data(), static_cast<size_t>(n)) != 0);
    });
    it("an ACK burst has no payload and bad arguments of the burst and payload encoders are errors", [] {
        TxFrameEncoder encoder = assert_ok("TxFrameEncoder", TxFrameEncoder::create());
        Buffer<uint8_t> header_bits = assert_ok("Buffer of HEADER_CODED_BITS bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        Buffer<uint8_t> payload_bits = assert_ok("Buffer of 100 payload bits", Buffer<uint8_t>::create(100));
        uint8_t user[20] = {};
        Header ack = data_header(65535);
        ack.type = TYPE_ACK;
        ack.ack = 0xA5C3;
        ack.mode = 3;   // overwritten
        ack.length = 77;
        auto burst = encoder.encode_burst(ack, false, 0, 0, Span<const uint8_t>(), header_bits.span(), Span<uint8_t>());
        assert_true("encode_burst gives an ACK burst", burst.has_value());
        expect_true("the ACK header has no payload mode, rate 0 and length 0", burst.value().header.mode == NO_PAYLOAD && burst.value().header.rate == 0 && burst.value().header.length == 0);
        expect_true("the ACK burst has no payload bits and codewords and a full header block", burst.value().payload_bits == 0 && burst.value().n_codewords == 0 && burst.value().header_bits == HEADER_CODED_BITS);
        // errors of build_burst: data with ack, empty payload; and bad arguments
        Header data = data_header(1);
        data.ack = 1;
        expect_true("encoder.encode_burst(data, true, 0, 0, Span<const uint8_t>(user, 20), header_bits.span(), payload_bits.slice(0, 1)).is_error()", encoder.encode_burst(data, true, 0, 0, Span<const uint8_t>(user, 20), header_bits.span(), payload_bits.slice(0, 1)).is_error());
        data.ack = 0;
        expect_true("encoder.encode_burst(data, true, 0, 0, Span<const uint8_t>(), header_bits.span(), Span<uint8_t>()).is_error()", encoder.encode_burst(data, true, 0, 0, Span<const uint8_t>(), header_bits.span(), Span<uint8_t>()).is_error());
        expect_true("encoder.encode_burst(data, true, N_MODES, 0, Span<const uint8_t>(user, 20), header_bits.span(), payload_bits.span()).is_error()", encoder.encode_burst(data, true, N_MODES, 0, Span<const uint8_t>(user, 20), header_bits.span(), payload_bits.span()).is_error());
        expect_true("encoder.encode_burst(data, true, 0, 3, Span<const uint8_t>(user, 20), header_bits.span(), payload_bits.span()).is_error()", encoder.encode_burst(data, true, 0, 3, Span<const uint8_t>(user, 20), header_bits.span(), payload_bits.span()).is_error());
        Buffer<uint8_t> big = assert_ok("Buffer of MAX_USER_BYTES + 1 bytes", Buffer<uint8_t>::create(MAX_USER_BYTES + 1));
        expect_true("payload_coded_bits(MAX_USER_BYTES + 1, 0).is_error()", payload_coded_bits(MAX_USER_BYTES + 1, 0).is_error());
        expect_true("encoder.encode_payload(big.const_span(), 0, 0, Span<uint8_t>()).is_error()", encoder.encode_payload(big.const_span(), 0, 0, Span<uint8_t>()).is_error());
        expect_true("payload_coded_bits(20, N_MODES).is_error()", payload_coded_bits(20, N_MODES).is_error());
        // the largest burst fits the stated maximum
        expect_equals("coded bits of the largest burst equal MAX_PAYLOAD_CODED_BITS", MAX_PAYLOAD_CODED_BITS, assert_ok("payload_coded_bits(MAX_USER_BYTES, 0)", payload_coded_bits(MAX_USER_BYTES, 0)));
    });
    it("an output of the wrong size aborts (a programming error)", [] {
        TxFrameEncoder encoder = assert_ok("TxFrameEncoder", TxFrameEncoder::create());
        Buffer<uint8_t> header_bits = assert_ok("Buffer of HEADER_CODED_BITS bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        Buffer<uint8_t> payload_bits = assert_ok("Buffer of MAX_PAYLOAD_CODED_BITS bits", Buffer<uint8_t>::create(MAX_PAYLOAD_CODED_BITS));
        uint8_t user[20] = {};
        const int32_t n = assert_ok("payload_coded_bits(20, 0)", payload_coded_bits(20, 0));
        Header data = data_header(1);
        assert_aborts("encode_burst with one payload bit too few", "TxFrameEncoder::encode_payload: output size differs from the layout", [&] {
            (void)encoder.encode_burst(data, true, 0, 0, Span<const uint8_t>(user, 20), header_bits.span(), payload_bits.slice(0, n - 1)).is_error();
        });
        assert_aborts("encode_burst with a header block of 363 bits", "CodewordEncoder: output size differs from coded_bits(k, mode)", [&] {
            (void)encoder.encode_burst(data, true, 0, 0, Span<const uint8_t>(user, 20), header_bits.slice(0, 363), payload_bits.slice(0, n)).is_error();
        });
        assert_aborts("encode_payload with one output bit too few", "TxFrameEncoder::encode_payload: output size differs from the layout", [&] { (void)encoder.encode_payload(Span<const uint8_t>(user, 20), 0, 0, payload_bits.slice(0, n - 1)).is_error(); });
    });
    it("payload bits for a burst without payload abort in debug builds", [] {
        TxFrameEncoder encoder = assert_ok("TxFrameEncoder", TxFrameEncoder::create());
        Buffer<uint8_t> header_bits = assert_ok("Buffer of HEADER_CODED_BITS bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        Buffer<uint8_t> payload_bits = assert_ok("Buffer of 100 payload bits", Buffer<uint8_t>::create(100));
        Header data = data_header(1);
        assert_aborts("encode_burst without payload but with 100 payload bits", "encode_burst: payload bits for a burst without payload", [&] {
            (void)encoder.encode_burst(data, false, 0, 0, Span<const uint8_t>(), header_bits.span(), payload_bits.span()).is_error();
        });
    }).tag("debug");
});
