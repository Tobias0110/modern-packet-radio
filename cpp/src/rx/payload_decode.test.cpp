// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/payload_decode.h"

#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "fec/puncture.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "frame/tx_frame.h"
#include "modem_constants.h"
#include "rx/header_decode.h"
#include "test_framework.h"
#include "tx/mapper.h"
#include "tx/pilots.h"
#include "tx_inputs.h"
#include "viterbi_inputs.h"

using namespace modem;
using namespace test_framework;
typedef std::complex<float> Cf;

// gaussian-ish noise (sum of 4 uniforms) for the round trips: deterministic
static float noise_sample(modem_test::TestRng& rng) {
    float s = 0.0f;
    for (int32_t i = 0; i < 4; i++)
        s += static_cast<float>(static_cast<int32_t>(rng.next()) / 2147483648.0);
    return s * 0.866f;   // variance 4 x 1/3 x 0.75 = 1
}

// encode (TX chain of cpp/src) -> map -> pilots -> noise -> decode_payload: the user bytes and the CRC results come back
static void round_trip(int32_t mode, int32_t n_user, uint16_t seq, int32_t spacing, float nv, bool expect_ok, modem_test::TestRng& rng) {
    TxFrameEncoder encoder = assert_ok("encoder", TxFrameEncoder::create());
    PayloadDecoder decoder = assert_ok("decoder", PayloadDecoder::create());
    Buffer<uint8_t> user = assert_ok("Buffer of the user bytes", Buffer<uint8_t>::create(n_user));
    modem_test::fill_user_gen(1000 + static_cast<uint32_t>(n_user) + static_cast<uint32_t>(mode), user.span());
    const int32_t coded = assert_ok("coded bits of the payload", payload_coded_bits(n_user, mode));
    Buffer<uint8_t> bits = assert_ok("Buffer of the bits", Buffer<uint8_t>::create(coded));
    expect_true("encoder.encode_payload(user.const_span(), seq, mode, bits.span()).has_value()", encoder.encode_payload(user.const_span(), seq, mode, bits.span()).has_value());
    const int32_t length = assert_ok("payload length", payload_length(n_user));
    const PayloadLayout lay = assert_ok("payload layout", payload_layout(length, mode));
    const int32_t bps = MODE_BITS_PER_SYMBOL[mode];
    Buffer<Cf> data = assert_ok("Buffer of the data symbols", Buffer<Cf>::create(lay.n_data));
    ptrdiff_t bit_pos = 0, sym_pos = 0;
    for (int32_t cw = 0; cw < lay.n_codewords; cw++) {
        expect_true("qam_map(bits.const_span().slice(bit_pos, lay.coded[cw]), bps, data.slice(sym_pos, lay.symbols[cw])).has_value()", qam_map(bits.const_span().slice(bit_pos, lay.coded[cw]), bps, data.slice(sym_pos, lay.symbols[cw])).has_value());
        bit_pos += lay.coded[cw];
        sym_pos += lay.symbols[cw];
    }
    expect_equals("all data symbols are mapped", lay.n_data, sym_pos);
    const int32_t block_length = pilot_block_length(lay.n_data, spacing);
    Buffer<Cf> block = assert_ok("Buffer of the block", Buffer<Cf>::create(block_length));
    expect_true("insert_pilots(data.const_span(), bps, spacing, block.span()).has_value()", insert_pilots(data.const_span(), bps, spacing, block.span()).has_value());
    Buffer<float> nv_each = assert_ok("Buffer of the noise variances", Buffer<float>::create(block_length));
    const float sigma = std::sqrt(nv / 2.0f);
    for (int32_t i = 0; i < block_length; i++) {
        block[i] += Cf(sigma * noise_sample(rng), sigma * noise_sample(rng));
        nv_each[i] = nv;
    }
    Buffer<uint8_t> got = assert_ok("Buffer of the decoded user bytes", Buffer<uint8_t>::create(n_user));
    Buffer<uint8_t> cw_ok = assert_ok("Buffer of the codeword flags", Buffer<uint8_t>::create(lay.n_codewords));
    auto result = decoder.decode_payload(block.const_span(), nv_each.const_span(), length, mode, seq, spacing, got.span(), cw_ok.span());
    assert_true("decode_payload returns a result", result.has_value());
    expect_equals("codewords of the decoded payload", lay.n_codewords, result.value().n_codewords);
    expect_equals("user bytes of the decoded payload", n_user, result.value().user_bytes);
    if (expect_ok) {
        expect_true("every codeword CRC is good", result.value().all_ok);
        expect_equals("bitmap of the good codewords: all set", (1u << lay.n_codewords) - 1, result.value().bitmap);
        expect_true("decoded user bytes equal the sent ones", memcmp(got.data(), user.data(), static_cast<size_t>(n_user)) == 0);
    } else {
        expect_true("the CRC of some codeword fails", !result.value().all_ok);
        expect_true("result.value().bitmap != (1u << lay.n_codewords) - 1", result.value().bitmap != (1u << lay.n_codewords) - 1);
    }
    // a single noise variance gives the same decision
    Buffer<uint8_t> got2 = assert_ok("Buffer of the second decoded user bytes", Buffer<uint8_t>::create(n_user));
    Buffer<uint8_t> cw_ok2 = assert_ok("Buffer of the second codeword flags", Buffer<uint8_t>::create(lay.n_codewords));
    auto again = decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), length, mode, seq, spacing, got2.span(), cw_ok2.span());
    expect_true("a single noise variance gives the same bitmap and bytes: again.has_value() && again.value().bitmap == result.value().bitmap && memcmp(got.data(), got2.data(), static_cast<size_t>(n_user)) == 0", again.has_value() && again.value().bitmap == result.value().bitmap && memcmp(got.data(), got2.data(), static_cast<size_t>(n_user)) == 0);
}

static TestSuite payload_decode_suite("PayloadDecode", [](Tester& it) {
    it("the closed-form pilot positions equal the pilot mask for every spacing and size", [] {
        // The pilot positions of the closed form equal pilot_mask() for every spacing and a range of sizes.
        for (int32_t spacing : {2, 3, 8, 16, 32, 72}) {
            for (int32_t n_data : {0, 1, 2, 7, 8, 15, 16, 17, 70, 71, 72, 73, 182, 1000, 1001}) {
                const int32_t length = pilot_block_length(n_data, spacing);
                Buffer<uint8_t> mask = assert_ok("Buffer of the pilot mask", Buffer<uint8_t>::create(length));
                expect_true("pilot_mask(n_data, spacing, mask.span()).has_value()", pilot_mask(n_data, spacing, mask.span()).has_value());
                for (int32_t i = 0; i < length; i++)
                    expect_true("(mask[i] != 0) == is_pilot_position(i, n_data, spacing)", (mask[i] != 0) == is_pilot_position(i, n_data, spacing));
            }
        }
    });
    it("every mode decodes its own frame at a low noise level and fails the CRC at a far too high one", [] {
        modem_test::TestRng rng{75032};
        const float nv_ok[N_MODES] = {0.2f, 0.12f, 0.1f, 0.06f, 0.02f, 0.012f, 0.01f, 0.004f, 0.0035f, 0.0025f, 0.0012f};
        for (int32_t mode = 0; mode < N_MODES; mode++) {
            round_trip(mode, 40, static_cast<uint16_t>(300 + mode), PILOT_SPACING, nv_ok[mode], true, rng);
            round_trip(mode, 40, static_cast<uint16_t>(300 + mode), 8, nv_ok[mode], true, rng);
            round_trip(mode, 40, static_cast<uint16_t>(900 + mode), 72, nv_ok[mode] * 60.0f, false, rng);   // far too noisy: CRC fails
        }
        // two codewords (500 + 4 user... 600 user bytes: 2 codewords of 302 bytes)
        round_trip(7, 600, 4242, PILOT_SPACING, 0.004f, true, rng);
        round_trip(2, 497, 11, 32, 0.1f, true, rng);   // 497 user bytes + 2 CRCs = 505 bytes: the first codeword is one byte longer
    });
    it("wrong modes, spacings and codeword sizes are errors", [] {
        PayloadDecoder decoder = assert_ok("decoder", PayloadDecoder::create());
        Buffer<Cf> symbols = assert_ok("Buffer of 400 symbols", Buffer<Cf>::create(400));
        Buffer<uint8_t> bits = assert_ok("Buffer of the bits", Buffer<uint8_t>::create(64));
        const float nv = 0.1f;
        const int32_t n = assert_ok("symbol count of a 64-bit codeword in mode 0", n_symbols(64, 0));
        expect_true("decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 0, bits.span()).has_value()", decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 0, bits.span()).has_value());
        expect_true("decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 11, bits.span()).is_error()", decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 11, bits.span()).is_error());      // mode
        expect_true("decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 0, bits.slice(0, 0)).is_error()", decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 0, bits.slice(0, 0)).is_error());   // K = 0
        // decode_payload: wrong block, wrong outputs, spacing
        Buffer<uint8_t> user = assert_ok("Buffer of the user bytes", Buffer<uint8_t>::create(10));
        Buffer<uint8_t> cw_ok = assert_ok("Buffer of the codeword flags", Buffer<uint8_t>::create(1));
        const PayloadLayout lay = assert_ok("payload layout", payload_layout(14, 0));
        const int32_t block_length = pilot_block_length(lay.n_data, 16);
        Buffer<Cf> block = assert_ok("Buffer of the block", Buffer<Cf>::create(block_length));
        expect_true("decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 16, user.span(), cw_ok.span()).has_value()", decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 16, user.span(), cw_ok.span()).has_value());
        expect_true("decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 1, user.span(), cw_ok.span()).is_error()", decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 1, user.span(), cw_ok.span()).is_error());
        expect_true("decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 15, 1, 16, user.span(), cw_ok.span()).is_error()", decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 15, 1, 16, user.span(), cw_ok.span()).is_error());
    });
    it("an erased codeword (zero noise variance or a non-finite symbol) gives the status ERASED with zero bits, a failed codeword CRC and a count in n_erased", [] {
        PayloadDecoder decoder = assert_ok("decoder", PayloadDecoder::create());
        Buffer<Cf> symbols = assert_ok("Buffer of 400 symbols", Buffer<Cf>::create(400));
        Buffer<uint8_t> bits = assert_ok("Buffer of the bits", Buffer<uint8_t>::create(64));
        const int32_t n = assert_ok("symbol count of a 64-bit codeword in mode 0", n_symbols(64, 0));
        const float bad = 0.0f, nv = 0.1f;
        for (int32_t i = 0; i < 64; i++)
            bits[i] = 1;
        CodewordDecode zero_nv = assert_ok("decode_codeword with a zero variance", decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&bad, 1), 0, bits.span()));
        expect_true("a zero noise variance erases the codeword", zero_nv.status == SoftStatus::ERASED && !zero_nv.succeeded() && zero_nv.scale == 0.0);
        bool zeros = true;
        for (int32_t i = 0; i < 64; i++)
            zeros = zeros && bits[i] == 0;
        expect_true("the bits of an erased codeword are zero", zeros);
        for (int32_t i = 0; i < 64; i++)
            bits[i] = 1;
        symbols[3] = Cf(NAN, 0.0f);
        CodewordDecode nan_symbol = assert_ok("decode_codeword with a NaN symbol", decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 0, bits.span()));
        expect_true("a NaN symbol erases the codeword", nan_symbol.status == SoftStatus::ERASED);
        zeros = true;
        for (int32_t i = 0; i < 64; i++)
            zeros = zeros && bits[i] == 0;
        expect_true("the bits of a codeword with a NaN symbol are zero", zeros);
        symbols[3] = Cf(0.0f, 0.0f);
        CodewordDecode fine = assert_ok("decode_codeword of silence", decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 0, bits.span()));
        expect_true("silence with a good variance is VALID", fine.succeeded());
        // decode_payload: one erased codeword among the symbols gives cw_ok 0 and n_erased 1
        Buffer<uint8_t> user = assert_ok("Buffer of the user bytes", Buffer<uint8_t>::create(10));
        Buffer<uint8_t> cw_ok = assert_ok("Buffer of the codeword flags", Buffer<uint8_t>::create(1));
        const PayloadLayout lay = assert_ok("payload layout", payload_layout(14, 0));
        const int32_t block_length = pilot_block_length(lay.n_data, 16);
        Buffer<Cf> block = assert_ok("Buffer of the block", Buffer<Cf>::create(block_length));
        block[1] = Cf(NAN, 0.0f);
        PayloadDecodeResult res = assert_ok("decode_payload with a NaN symbol", decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 16, user.span(), cw_ok.span()));
        expect_equals("one codeword is erased", 1, res.n_erased);
        expect_true("the erased codeword is not ok and the payload is not ok", cw_ok[0] == 0 && !res.all_ok && res.bitmap == 0);
        block[1] = Cf(0.0f, 0.0f);
        PayloadDecodeResult clean = assert_ok("decode_payload of silence", decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 16, user.span(), cw_ok.span()));
        expect_equals("nothing is erased in a finite block", 0, clean.n_erased);
    });
    it("a header with a bad noise variance or a NaN symbol is ERASED and comes back as the defaults with a failed CRC", [] {
        HeaderDecoder decoder = assert_ok("decoder", HeaderDecoder::create());
        Buffer<Cf> block = assert_ok("Buffer of the block", Buffer<Cf>::create(HEADER_SYMBOLS_WITH_PILOTS));
        const float bad = 0.0f, nv = 0.1f;
        Header h = header_defaults();
        h.seq = 5;
        SoftStatus s1 = assert_ok("decode with a zero variance", decoder.decode(block.const_span(), Span<const float>(&bad, 1), h));
        expect_true("a zero variance erases the header", s1 == SoftStatus::ERASED);
        expect_true("the erased header is the defaults with crc_ok false", !h.crc_ok && h.seq == 0 && !header_accepted(h));
        block[2] = Cf(INFINITY, 0.0f);
        h.seq = 5;
        SoftStatus s2 = assert_ok("decode with an infinite symbol", decoder.decode(block.const_span(), Span<const float>(&nv, 1), h));
        expect_true("an infinite symbol erases the header", s2 == SoftStatus::ERASED && !h.crc_ok && h.seq == 0);
        block[2] = Cf(0.0f, 0.0f);
        SoftStatus s3 = assert_ok("decode of silence", decoder.decode(block.const_span(), Span<const float>(&nv, 1), h));
        expect_true("silence with a good variance is VALID (the CRC fails)", s3 == SoftStatus::VALID && !h.crc_ok);
    });
    it("a noisy header decodes to the encoded fields, noise fails the CRC, and the replacement rule keeps the better header", [] {
        // header: encode_header_block -> QPSK map -> pilots -> noise -> HeaderDecoder; the selection helpers of the ambiguity rounds
        modem_test::TestRng rng{75033};
        CodewordEncoder encoder = assert_ok("encoder", CodewordEncoder::create(8 * MAX_CW_BYTES));
        HeaderDecoder decoder = assert_ok("decoder", HeaderDecoder::create());
        Header h = header_defaults();
        const uint8_t call[6] = {'O', 'E', '3', 'T', 'E', 'C'};
        expect_true("header_set_source(h, Span<const uint8_t>(call, 6)).has_value()", header_set_source(h, Span<const uint8_t>(call, 6)).has_value());
        h.seq = 777;
        h.mode = 5;
        h.rate = 1;
        h.length = 304;
        Buffer<uint8_t> bits = assert_ok("Buffer of the bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        expect_true("encode_header_block(encoder, h, bits.span()).has_value()", encode_header_block(encoder, h, bits.span()).has_value());
        Buffer<Cf> data = assert_ok("Buffer of the data symbols", Buffer<Cf>::create(HEADER_SYMBOLS));
        expect_true("qam_map(bits.const_span(), 2, data.span()).has_value()", qam_map(bits.const_span(), 2, data.span()).has_value());
        Buffer<Cf> block = assert_ok("Buffer of the block", Buffer<Cf>::create(HEADER_SYMBOLS_WITH_PILOTS));
        expect_true("insert_pilots(data.const_span(), 2, PILOT_SPACING, block.span()).has_value()", insert_pilots(data.const_span(), 2, PILOT_SPACING, block.span()).has_value());
        const float nv = 0.25f;
        for (int32_t i = 0; i < HEADER_SYMBOLS_WITH_PILOTS; i++)
            block[i] += Cf(std::sqrt(nv / 2.0f) * noise_sample(rng), std::sqrt(nv / 2.0f) * noise_sample(rng));
        Header got = header_defaults();
        expect_true("decoder.decode(block.const_span(), Span<const float>(&nv, 1), got).has_value()", decoder.decode(block.const_span(), Span<const float>(&nv, 1), got).has_value());
        expect_true("decoded header fields equal the encoded ones: got.crc_ok && got.seq == 777 && got.mode == 5 && got.rate == 1 && got.length == 304", got.crc_ok && got.seq == 777 && got.mode == 5 && got.rate == 1 && got.length == 304);
        expect_true("header_accepted(got)", header_accepted(got));
        // pure noise: CRC fails (not an error); a wrong version with a right CRC is not accepted
        Buffer<Cf> junk = assert_ok("Buffer of the noise block", Buffer<Cf>::create(HEADER_SYMBOLS_WITH_PILOTS));
        for (int32_t i = 0; i < HEADER_SYMBOLS_WITH_PILOTS; i++)
            junk[i] = Cf(noise_sample(rng), noise_sample(rng));
        Header bad = header_defaults();
        expect_true("decoder.decode(junk.const_span(), Span<const float>(&nv, 1), bad).has_value()", decoder.decode(junk.const_span(), Span<const float>(&nv, 1), bad).has_value());
        expect_true("!bad.crc_ok && !header_accepted(bad)", !bad.crc_ok && !header_accepted(bad));
        expect_true("header_replaces(bad, false, got)", header_replaces(bad, false, got));    // nothing kept yet: the first candidate is kept
        expect_true("!header_replaces(bad, true, got)", !header_replaces(bad, true, got));    // a failing candidate never replaces a good one
        expect_true("header_replaces(got, true, bad)", header_replaces(got, true, bad));     // a valid one replaces a failing one
        expect_true("!header_replaces(got, true, got)", !header_replaces(got, true, got));    // two valid: the first stays
        Header v2 = got;
        v2.version = 2;
        expect_true("!header_accepted(v2)", !header_accepted(v2));
    });
    it("wrong symbol counts, block sizes, output sizes, noise variance counts and trace spans abort (programming errors)", [] {
        PayloadDecoder decoder = assert_ok("decoder", PayloadDecoder::create());
        Buffer<Cf> symbols = assert_ok("Buffer of 400 symbols", Buffer<Cf>::create(400));
        Buffer<uint8_t> bits = assert_ok("Buffer of the bits", Buffer<uint8_t>::create(64));
        const float nv = 0.1f;
        const int32_t n = assert_ok("symbol count of a 64-bit codeword in mode 0", n_symbols(64, 0));
        assert_aborts("decode_codeword with one symbol too many", "PayloadDecoder::decode_codeword: symbol count differs from n_symbols(k, mode)", [&] { (void)decoder.decode_codeword(symbols.const_span().slice(0, n + 1), Span<const float>(&nv, 1), 0, bits.span()).is_error(); });
        Buffer<float> short_llr = assert_ok("Buffer of 3 values", Buffer<float>::create(3));
        Buffer<int8_t> short_q = assert_ok("Buffer of 3 values", Buffer<int8_t>::create(3));
        const CodewordTrace trace = {short_llr.span(), short_q.span(), 0.0};
        assert_aborts("decode_codeword with trace spans of 3 values", "PayloadDecoder::decode_codeword: trace spans of the wrong size", [&] { (void)decoder.decode_codeword(symbols.const_span().slice(0, n), Span<const float>(&nv, 1), 0, bits.span(), &trace).is_error(); });
        Buffer<uint8_t> user = assert_ok("Buffer of the user bytes", Buffer<uint8_t>::create(10));
        Buffer<uint8_t> cw_ok = assert_ok("Buffer of the codeword flags", Buffer<uint8_t>::create(1));
        const PayloadLayout lay = assert_ok("payload layout", payload_layout(14, 0));
        const int32_t block_length = pilot_block_length(lay.n_data, 16);
        Buffer<Cf> block = assert_ok("Buffer of the block", Buffer<Cf>::create(block_length));
        Buffer<float> variances = assert_ok("Buffer of the variances", Buffer<float>::create(block_length));
        assert_aborts("decode_payload with a block one symbol short", "PayloadDecoder::decode_payload: block size differs from the pilot block length", [&] {
            (void)decoder.decode_payload(block.const_span().slice(0, block_length - 1), Span<const float>(&nv, 1), 14, 0, 1, 16, user.span(), cw_ok.span()).is_error();
        });
        assert_aborts("decode_payload with the block of spacing 16 and the spacing 8", "PayloadDecoder::decode_payload: block size differs from the pilot block length", [&] {
            (void)decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 8, user.span(), cw_ok.span()).is_error();
        });
        assert_aborts("decode_payload with a wrong count of noise variances", "PayloadDecoder::decode_payload: noise variance count is neither the block length nor 1", [&] {
            (void)decoder.decode_payload(block.const_span(), variances.const_span().slice(0, block_length - 1), 14, 0, 1, 16, user.span(), cw_ok.span()).is_error();
        });
        assert_aborts("decode_payload with a user span of 9 bytes", "PayloadDecoder::decode_payload: user or cw_ok size differs from the layout", [&] {
            (void)decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 16, user.slice(0, 9), cw_ok.span()).is_error();
        });
        assert_aborts("decode_payload with no codeword flag", "PayloadDecoder::decode_payload: user or cw_ok size differs from the layout", [&] {
            (void)decoder.decode_payload(block.const_span(), Span<const float>(&nv, 1), 14, 0, 1, 16, user.span(), cw_ok.slice(0, 0)).is_error();
        });
    });
    it("wrong header symbol counts, noise variance counts and trace spans abort (programming errors)", [] {
        HeaderDecoder decoder = assert_ok("decoder", HeaderDecoder::create());
        Buffer<Cf> block = assert_ok("Buffer of the block", Buffer<Cf>::create(HEADER_SYMBOLS_WITH_PILOTS));
        const float nv = 0.25f;
        Header got = header_defaults();
        assert_aborts("decode of one symbol short", "HeaderDecoder::decode: symbol count is not HEADER_SYMBOLS_WITH_PILOTS", [&] { (void)decoder.decode(block.const_span().slice(0, HEADER_SYMBOLS_WITH_PILOTS - 1), Span<const float>(&nv, 1), got).is_error(); });
        assert_aborts("decode with no noise variance", "HeaderDecoder::decode: noise variance count is neither the block length nor 1", [&] { (void)decoder.decode(block.const_span(), Span<const float>(&nv, 0), got).is_error(); });
        Buffer<float> short_llr = assert_ok("Buffer of 3 values", Buffer<float>::create(3));
        Buffer<int8_t> short_q = assert_ok("Buffer of 3 values", Buffer<int8_t>::create(3));
        const HeaderTrace trace = {short_llr.span(), short_q.span(), 0.0};
        assert_aborts("decode with trace spans of 3 values", "HeaderDecoder::decode: trace spans of the wrong size", [&] { (void)decoder.decode(block.const_span(), Span<const float>(&nv, 1), got, &trace).is_error(); });
    });
});
