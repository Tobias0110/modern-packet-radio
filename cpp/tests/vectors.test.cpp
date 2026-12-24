// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector tests: one test per file of cpp/tests/vectors, checked by its
// "kind". A file of an unknown kind fails, so a new vector file needs its checker here (kinds: viterbi_codewords, fec_codewords, quantiser, tx_frame, tx_shape, fft, rx_search, rx_idle, blanker, rate_adapter, equalizer, clock_grid, tracking, blanker, v3b, dc_removal, exchange, exchange_sender).
// Run from the repository root. Exit code 0 only when every file passed.
#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <string>
#include <system_error>
#include <vector>
#include <cmath>
#include <cstring>
#include <utility>

#include "base/buffer.h"
#include "blanker_vectors.h"
#include "fec/bit_packing.h"
#include "fec/codeword_encoder.h"
#include "fec/conv_encoder.h"
#include "fec/interleaver.h"
#include "fec/puncture.h"
#include "fec/quantise.h"
#include "fec/soft_status.h"
#include "fec/viterbi.h"
#include "frame/crc.h"
#include "frame/header.h"
#include "frame/header_block.h"
#include "frame/payload.h"
#include "frame/scrambler.h"
#include "frame/tx_frame.h"
#include "modem_constants.h"
#include "sha256.h"
#include "test_framework.h"
#include "tx_inputs.h"
#include "clock_grid_vectors.h"
#include "equalizer_vectors.h"
#include "rate_adapter_vectors.h"
#include "rx_vectors.h"
#include "tracking_vectors.h"
#include "tx_shape_vectors.h"
#include "dc_vectors.h"
#include "exchange_sender_vectors.h"
#include "exchange_vectors.h"
#include "v3b_vectors.h"
#include "vector_reader.h"

using namespace modem;
using namespace test_framework;
using modem_test::JsonDocument;
using modem_test::JsonValue;

namespace {

// bits (0 / 1 per byte) against a hex string of bits packed MSB first
bool bits_equal_hex(Span<const uint8_t> bits, const String& hex) {
    auto bytes_or = modem_test::hex_to_bytes(hex);
    if (bytes_or.is_error())
        return false;
    const Buffer<uint8_t> bytes = bytes_or.release_value();
    if (bytes.size() != (bits.size() + 7) / 8)
        return false;
    for (ptrdiff_t i = 0; i < bits.size(); i++)
        if (((bytes[i / 8] >> (7 - i % 8)) & 1) != bits[i])
            return false;
    return true;
}

// kind "viterbi_codewords" (tools/gen_cpp_viterbi_vectors.py): decode_codeword (production kernel) and the scalar kernel must
// both give the bits of the Python integer model; tie-free stage cases must also give the transmitted info bits.
void check_viterbi_codewords(const JsonValue& root, const char* path) {
    ViterbiDecoder decoder = assert_ok("Viterbi decoder for the longest codeword", ViterbiDecoder::create(MAX_CW_BYTES * 8));
    Buffer<uint8_t> bits = assert_ok("Buffer for the bits decoded by the production kernel", Buffer<uint8_t>::create(MAX_CW_BYTES * 8));
    Buffer<uint8_t> scalar_bits = assert_ok("Buffer for the bits decoded by the scalar kernel", Buffer<uint8_t>::create(MAX_CW_BYTES * 8));
    Buffer<int8_t> full = assert_ok("Buffer for the depunctured soft values", Buffer<int8_t>::create(2 * (MAX_CW_BYTES * 8 + CONV_TAIL)));
    Buffer<uint64_t> decisions = assert_ok("Buffer for the Viterbi decisions", Buffer<uint64_t>::create(MAX_CW_BYTES * 8 + CONV_TAIL));
    Buffer<uint16_t> metrics = assert_ok("Buffer for the path metrics", Buffer<uint16_t>::create(VITERBI_STATES));
    const JsonValue cases = root.get("cases");
    int32_t checked = 0;
    int32_t tie_free = 0;
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.at(i);
        const String name = c.get("name").as_string();
        const int32_t mode = static_cast<int32_t>(c.get("mode").as_int());
        const int32_t k = static_cast<int32_t>(c.get("k").as_int());
        const Buffer<uint8_t> soft_bytes = assert_ok("soft_hex of the case is valid hex", modem_test::hex_to_bytes(c.get("soft_hex").as_string()));
        const Span<const int8_t> soft(reinterpret_cast<const int8_t*>(soft_bytes.data()), soft_bytes.size());
        auto result = decoder.decode_codeword(soft, mode, bits.slice(0, k));
        expect_true("decode_codeword succeeds", result.has_value());
        const String expected = c.get("bits_hex").as_string();
        const bool ok = result.has_value() && bits_equal_hex(bits.slice(0, k), expected);
        if (!ok)
            fprintf(stderr, "    %s: case %s (mode %d, K %d) differs from the Python integer model\n", path, name.chars(), mode, k);
        expect_true("production kernel gives the bits of the Python integer model", ok);
        // the normative scalar kernel on the same input
        const PuncturePattern pattern = assert_ok("puncture pattern of the mode", puncture_pattern(mode));
        depuncture_soft(soft, pattern, full.slice(0, 2 * (k + CONV_TAIL)));
        viterbi_acs_scalar(decoder.tables(), full.slice(0, 2 * (k + CONV_TAIL)), decisions.slice(0, k + CONV_TAIL),
                           metrics.span());
        viterbi_traceback(decisions.slice(0, k + CONV_TAIL), scalar_bits.slice(0, k));
        expect_true("scalar kernel gives the bits of the Python integer model", bits_equal_hex(scalar_bits.slice(0, k), expected));
        // audit 5.4 option B: the float decoder is only a plausibility check on the tie-free cases
        const JsonValue tf = c.get("tie_free");
        if (tf.is_valid() && tf.as_bool()) {
            tie_free++;
            expect_true("tie-free case decodes to the transmitted info bits", bits_equal_hex(bits.slice(0, k), c.get("info_hex").as_string()));
            const JsonValue float_bits = c.get("float_bits_hex");
            if (float_bits.is_valid())
                expect_true("production kernel gives the bits of the float decoder (tie-free case)", bits_equal_hex(bits.slice(0, k), float_bits.as_string()));
        }
        checked++;
    }
    printf("    %s: %d codewords (%d tie-free stage cases against the info bits)\n", path, checked, tie_free);
}

Buffer<uint8_t> bytes_of(const JsonValue& hex) {
    auto bytes = modem_test::hex_to_bytes(hex.as_string());
    if (bytes.is_error())
        fatal(bytes.error().message().chars());
    return bytes.release_value();
}

// hex of packed bits -> one bit per byte (the first n_bits)
Buffer<uint8_t> bits_of(const JsonValue& hex, ptrdiff_t n_bits) {
    const Buffer<uint8_t> bytes = bytes_of(hex);
    Buffer<uint8_t> all = assert_ok("Buffer for the unpacked bits", Buffer<uint8_t>::create(8 * bytes.size()));
    unpack_bits(bytes.const_span(), all.span());
    expect_true("the unpacked bits are the n_bits bits plus at most 7 padding bits", n_bits <= all.size() && all.size() - n_bits < 8);
    return all;
}

bool same_bits(const Buffer<uint8_t>& expected, Span<const uint8_t> bits) {
    for (ptrdiff_t i = 0; i < bits.size(); i++)
        if (expected[i] != bits[i])
            return false;
    return true;
}

// kind "fec_codewords" (tools/gen_cpp_fec_vectors.py): CRCs, interleaver permutations, and per codeword: bit packing, conv_encode,
// puncture_bits, CodewordEncoder::encode_codeword and Interleaver::deinterleave_soft against the Python reference.
void check_fec_codewords(const JsonValue& root, const char* path) {
    // ---- CRC-16 / CRC-32 of the frame definition
    const JsonValue crcs = root.get("crc");
    for (int32_t i = 0; i < crcs.count(); i++) {
        const JsonValue c = crcs.at(i);
        const Buffer<uint8_t> data = bytes_of(c.get("data_hex"));
        expect_equals("CRC-16 of the data", c.get("crc16").as_int(), crc16_ccitt(data.const_span()));
        expect_equals("CRC-32 of the data", c.get("crc32").as_int(), crc32_zlib(data.const_span()));
    }
    const JsonValue cws = root.get("crc32_codewords");
    for (int32_t i = 0; i < cws.count(); i++) {
        const Buffer<uint8_t> cw = bytes_of(cws.at(i).get("codeword_hex"));
        expect_true("crc32_check of the codeword gives the stored result", crc32_check(cw.const_span()) == cws.at(i).get("crc_ok").as_bool());
    }
    // ---- interleaver permutation computed from n: sha256 of the big-endian uint16 entries and the first 8 entries
    const JsonValue perms = root.get("interleaver");
    for (int32_t i = 0; i < perms.count(); i++) {
        const JsonValue c = perms.at(i);
        const int32_t n = static_cast<int32_t>(c.get("n").as_int());
        Buffer<int32_t> perm = assert_ok("Buffer for the interleaver permutation", Buffer<int32_t>::create(n));
        expect_true("interleaver_permutation succeeds", interleaver_permutation(perm.span()).has_value());
        const JsonValue first8 = c.get("first8");
        for (int32_t j = 0; j < first8.count(); j++)
            expect_equals("first entries of the interleaver permutation", first8.at(j).as_int(), perm[j]);
        Buffer<uint8_t> be = assert_ok("Buffer for the big-endian permutation", Buffer<uint8_t>::create(2 * n));
        for (int32_t j = 0; j < n; j++) {
            be[2 * j] = static_cast<uint8_t>(perm[j] >> 8);
            be[2 * j + 1] = static_cast<uint8_t>(perm[j] & 0xFF);
        }
        const bool ok = modem_test::sha256_hex(be.const_span()).equals(c.get("sha256_uint16_be").as_string());
        if (!ok)
            fprintf(stderr, "    %s: interleaver n = %d differs from Python\n", path, n);
        expect_true("interleaver permutation has the sha256 of the Python permutation", ok);
    }
    // ---- codewords
    CodewordEncoder encoder = assert_ok("codeword encoder for the longest codeword", CodewordEncoder::create(MAX_CW_BYTES * 8));
    Interleaver interleaver = assert_ok("interleaver for the longest codeword", Interleaver::create(2 * (MAX_CW_BYTES * 8 + CONV_TAIL)));
    const ptrdiff_t max_full = 2 * (MAX_CW_BYTES * 8 + CONV_TAIL);
    Buffer<uint8_t> coded = assert_ok("Buffer for the encoded bits", Buffer<uint8_t>::create(max_full));
    Buffer<uint8_t> kept = assert_ok("Buffer for the punctured bits", Buffer<uint8_t>::create(max_full));
    Buffer<uint8_t> tx = assert_ok("Buffer for the transmitted bits", Buffer<uint8_t>::create(max_full));
    Buffer<uint8_t> packed = assert_ok("Buffer for the packed bytes", Buffer<uint8_t>::create(max_full / 8 + 1));
    Buffer<int8_t> deinterleaved = assert_ok("Buffer for the deinterleaved soft values", Buffer<int8_t>::create(max_full));
    const JsonValue cases = root.get("codewords");
    int32_t with_soft = 0;
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.at(i);
        const int32_t mode = static_cast<int32_t>(c.get("mode").as_int());
        const int32_t k = static_cast<int32_t>(c.get("k").as_int());
        const PuncturePattern pattern = assert_ok("puncture pattern of the mode", puncture_pattern(mode));
        const int32_t n_tx = coded_bits(k, pattern);
        const Buffer<uint8_t> info = bits_of(c.get("info_hex"), k);
        const Span<const uint8_t> info_bits(info.data(), k);
        // bit packing: the packed bytes of the info bits are the stored bytes
        const Buffer<uint8_t> info_bytes = bytes_of(c.get("info_hex"));
        expect_true("pack_bits of the info bits succeeds", pack_bits(info_bits, packed.slice(0, (k + 7) / 8)).has_value());
        expect_true("packed info bits are the stored bytes", memcmp(packed.data(), info_bytes.data(), static_cast<size_t>(info_bytes.size())) == 0);
        // encoder, puncturing, interleaving stage by stage
        expect_true("conv_encode succeeds", conv_encode(info_bits, coded.slice(0, 2 * (k + CONV_TAIL))).has_value());
        expect_true("encoded bits are the Python encoded bits", same_bits(bits_of(c.get("coded_hex"), 2 * (k + CONV_TAIL)), coded.slice(0, 2 * (k + CONV_TAIL))));
        puncture_bits(coded.slice(0, 2 * (k + CONV_TAIL)), pattern, kept.slice(0, n_tx));
        expect_true("punctured bits are the Python punctured bits", same_bits(bits_of(c.get("kept_hex"), n_tx), kept.slice(0, n_tx)));
        const bool tx_ok = encoder.encode_codeword(info_bits, mode, tx.slice(0, n_tx)).has_value() &&
                           same_bits(bits_of(c.get("tx_hex"), n_tx), tx.slice(0, n_tx));
        if (!tx_ok)
            fprintf(stderr, "    %s: case %d (mode %d, K %d): encode_codeword differs from Python\n", path, i, mode, k);
        expect_true("encode_codeword gives the Python transmitted bits", tx_ok);
        const JsonValue soft_hex = c.get("soft_hex");
        if (soft_hex.is_valid()) {
            with_soft++;
            const Buffer<uint8_t> soft = bytes_of(soft_hex);
            assert_equals("number of soft values is the number of transmitted bits", soft.size(), n_tx);
            expect_true("deinterleave_soft succeeds", interleaver.deinterleave_soft(Span<const int8_t>(reinterpret_cast<const int8_t*>(soft.data()), n_tx),
                                                deinterleaved.slice(0, n_tx)).has_value());
            const Buffer<uint8_t> want = bytes_of(c.get("deinterleaved_hex"));
            expect_true("deinterleaved soft values are the Python ones", memcmp(deinterleaved.data(), want.data(), static_cast<size_t>(n_tx)) == 0);
        }
    }
    printf("    %s: %d CRC cases + %d CRC-32 codewords, %d interleaver lengths, %d codewords (%d with soft values)\n", path,
           crcs.count(), cws.count(), perms.count(), cases.count(), with_soft);
}

// kind "quantiser" (tools/gen_cpp_fec_vectors.py): quantise_codeword against sim/viterbi_int.py adaptive_scale + quantise on the same
// float32 inputs. Tolerance (stated in fec/quantise.h): relative scale difference < 1e-12; q equal except by +-1 where the Python
// product |llr x scale| lies within 1e-9 of a .5 boundary (the sequential and NumPy's pairwise sums can differ in the last ulp).
void check_quantiser(const JsonValue& root, const char* path) {
    const JsonValue cases = root.get("cases");
    int32_t scale_differs = 0;       // cases where the C++ scale is not bit-identical to the Python one
    int32_t exact_cases = 0;         // cases with identical q
    int32_t entries = 0;
    int32_t near_boundary = 0;       // entries whose Python product is within 1e-9 of a .5 boundary (clipped entries excluded)
    int32_t boundary_differs = 0;    // ... of which the C++ q differs from the Python q (by 1)
    double worst_scale_error = 0.0;
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.at(i);
        const String name = c.get("name").as_string();
        const Buffer<uint8_t> raw = bytes_of(c.get("llr_hex"));
        const ptrdiff_t n = raw.size() / 4;
        expect_equals("stored number of LLRs is the byte count / 4", c.get("n").as_int(), n);
        Buffer<float> llr = assert_ok("Buffer for the LLRs", Buffer<float>::create(n));
        memcpy(llr.data(), raw.data(), static_cast<size_t>(raw.size()));   // little-endian host (x86-64 and ARM Linux)
        const Buffer<uint8_t> want = bytes_of(c.get("q_hex"));
        assert_equals("one stored q byte per LLR", n, want.size());
        const double py_scale = c.get("scale").as_number();
        Buffer<int8_t> q = assert_ok("Buffer for the quantised values", Buffer<int8_t>::create(n));
        const SoftScale scale = quantise_codeword(llr.const_span(), q.span());
        assert_true("the codeword is valid", scale.succeeded());
        const double cpp_scale = scale.scale;
        const double rel = std::fabs(cpp_scale - py_scale) / std::fabs(py_scale);
        if (cpp_scale != py_scale)
            scale_differs++;
        if (rel > worst_scale_error)
            worst_scale_error = rel;
        expect_near("relative difference of the scale to the Python scale", 0.0, rel, 1e-12);
        // the same input with the Python scale must give exactly the Python q (rounding and clipping are identical code)
        Buffer<int8_t> q_py_scale = assert_ok("Buffer for the quantised values with the Python scale", Buffer<int8_t>::create(n));
        expect_true("quantise_with_scale gives a valid codeword", quantise_with_scale(llr.const_span(), py_scale, q_py_scale.span()) == SoftStatus::VALID);
        bool exact = true;
        for (ptrdiff_t j = 0; j < n; j++) {
            const int32_t qp = static_cast<int8_t>(want[j]);
            expect_equals("quantised value with the Python scale", qp, q_py_scale[j]);
            const double x = static_cast<double>(llr[j]) * py_scale;
            const double frac = std::fabs(std::fabs(x) - std::floor(std::fabs(x)) - 0.5);
            const bool boundary = frac < 1e-9 && std::fabs(x) < QUANT_QMAX;
            entries++;
            near_boundary += boundary ? 1 : 0;
            if (q[j] != qp) {
                exact = false;
                boundary_differs += boundary ? 1 : 0;
                const bool allowed = boundary && std::abs(q[j] - qp) == 1;
                if (!allowed)
                    fprintf(stderr, "    %s: case %s entry %td: q %d, Python %d, product %.17g (not a boundary case)\n", path,
                            name.chars(), j, q[j], qp, x);
                expect_true("q differs from the Python q only by 1 at a rounding boundary", allowed);
            }
        }
        exact_cases += exact ? 1 : 0;
    }
    printf("    %s: %d cases, %d entries: q identical in %d cases; scale bit-identical in %d, worst relative difference %.2g;\n"
           "      %d entries within 1e-9 of a .5 boundary, %d of them differ by 1 LSB\n",
           path, cases.count(), entries, exact_cases, cases.count() - scale_differs, worst_scale_error, near_boundary,
           boundary_differs);
}

// ---------------------------------------------------------------- kind "tx_frame" (tools/gen_cpp_tx_vectors.py, task 0072 items 5a-5c)
Header header_from_fields(const JsonValue& f) {
    Header h = header_defaults();
    const String source = f.get("source").as_string();
    expect_true("header_set_source accepts the callsign", header_set_source(h, Span<const uint8_t>(reinterpret_cast<const uint8_t*>(source.chars()), source.length())).has_value());
    h.type = static_cast<uint8_t>(f.get("type").as_int());
    h.version = static_cast<uint8_t>(f.get("version").as_int());
    h.dest = AddressHash(static_cast<uint16_t>(f.get("dest").as_int()));
    h.seq = static_cast<uint16_t>(f.get("seq").as_int());
    h.mode = static_cast<uint8_t>(f.get("mode").as_int());
    h.rate = static_cast<uint8_t>(f.get("rate").as_int());
    h.length = static_cast<uint16_t>(f.get("length").as_int());
    h.ack = static_cast<uint16_t>(f.get("ack").as_int());
    h.sinr = static_cast<uint8_t>(f.get("sinr").as_int());
    h.src_ssid = SsidCode(static_cast<uint8_t>(f.get("src_ssid").as_int()));
    return h;
}

// the Python object after unpack against the C++ header (version, mode and rate as unpacked; source without trailing white space)
bool header_matches(const Header& h, const JsonValue& f) {
    char call[CALLSIGN_FIELD_LEN + 1];
    callsign_text(h, Span<char>(call, CALLSIGN_FIELD_LEN + 1));
    return h.type == f.get("type").as_int() && h.version == f.get("version").as_int() && h.dest.value() == f.get("dest").as_int() &&
           h.seq == f.get("seq").as_int() && h.mode == f.get("mode").as_int() && h.rate == f.get("rate").as_int() &&
           h.length == f.get("length").as_int() && h.ack == f.get("ack").as_int() && h.sinr == f.get("sinr").as_int() &&
           h.src_ssid.value() == f.get("src_ssid").as_int() && f.get("source").as_string().equals(String::from_c_string(call));
}

bool bits_match(Span<const uint8_t> bits, const JsonValue& hex) { return bits_equal_hex(bits, hex.as_string()); }

void check_tx_frame(const JsonValue& root, const char* path) {
    Scrambler scrambler = assert_ok("scrambler", Scrambler::create());
    CodewordEncoder encoder = assert_ok("codeword encoder for the longest codeword", CodewordEncoder::create(8 * MAX_CW_BYTES));
    TxFrameEncoder tx = assert_ok("TX frame encoder", TxFrameEncoder::create());
    HeaderBlockDecoder header_decoder = assert_ok("header block decoder", HeaderBlockDecoder::create());
    Buffer<uint8_t> bits = assert_ok("Buffer for scrambler and descrambler bits", Buffer<uint8_t>::create(64000));
    Buffer<uint8_t> user = assert_ok("Buffer for the user bytes", Buffer<uint8_t>::create(MAX_USER_BYTES + 1));
    Buffer<uint8_t> payload_bits = assert_ok("Buffer for the payload bits", Buffer<uint8_t>::create(MAX_PAYLOAD_CODED_BITS));
    Buffer<uint8_t> header_bits = assert_ok("Buffer for the header block bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
    int32_t counts[12] = {};
    // ---- 5a: PRBS-15 at any offset and the scrambler of every seq, as digests of the bits
    const JsonValue prbs = root.get("prbs15");
    for (int32_t i = 0; i < prbs.count(); i++) {
        const JsonValue c = prbs.at(i);
        const int32_t n = static_cast<int32_t>(c.get("n").as_int());
        scrambler.prbs15(c.get("offset").as_int(), bits.slice(0, n));
        expect_true("digest of the PRBS-15 bits is the Python digest", modem_test::sha256_hex(bits.slice(0, n)).equals(c.get("sha256").as_string()));
    }
    counts[0] = prbs.count();
    const JsonValue scr = root.get("scrambler");
    for (int32_t i = 0; i < scr.count(); i++) {
        const JsonValue c = scr.at(i);
        const int32_t n = static_cast<int32_t>(c.get("n").as_int());
        scrambler.scrambler_bits(static_cast<uint16_t>(c.get("seq").as_int()), bits.slice(0, n));
        expect_true("digest of the scrambler bits is the Python digest", modem_test::sha256_hex(bits.slice(0, n)).equals(c.get("sha256").as_string()));
    }
    counts[1] = scr.count();
    // ---- 5b: callsign hash, SINR byte, ACK bitmap
    const JsonValue hashes = root.get("callsign_hash");
    for (int32_t i = 0; i < hashes.count(); i++) {
        const Buffer<uint8_t> text = bytes_of(hashes.at(i).get("text_hex"));
        auto hash = callsign_hash(text.const_span());
        if (hashes.at(i).get("error").is_valid()) {
            expect_true("callsign_hash rejects the text", hash.is_error());
        } else {
            expect_true("callsign_hash is the Python hash", hash.has_value() && hash.value().value() == hashes.at(i).get("hash").as_int());
        }
    }
    counts[2] = hashes.count();
    const JsonValue sinr = root.get("sinr_code");
    for (int32_t i = 0; i < sinr.count(); i++) {
        const JsonValue db = sinr.at(i).get("db");
        const double value = db.type() == modem_test::JsonType::NULL_VALUE ? NAN : db.as_number();
        expect_equals("SINR code of the dB value", sinr.at(i).get("code").as_int(), sinr_code(value));
    }
    counts[3] = sinr.count();
    const JsonValue sfc = root.get("sinr_from_code");
    assert_equals("sinr_from_code table has an entry for each of the 256 codes", 256, sfc.count());
    for (int32_t code = 0; code < sfc.count(); code++) {
        const SinrReport r = sinr_from_code(static_cast<uint8_t>(code));
        if (sfc.at(code).type() == modem_test::JsonType::NULL_VALUE) {
            expect_true("a code without a report gives no SINR", !r.present);
        } else {
            expect_true("SINR of the code is the Python value", r.present && r.db == sfc.at(code).as_number());
        }
    }
    const JsonValue acks = root.get("ack");
    for (int32_t i = 0; i < acks.count(); i++) {
        const JsonValue c = acks.at(i);
        const JsonValue ok = c.get("cw_ok");
        uint8_t flags[20];
        for (int32_t j = 0; j < ok.count(); j++)
            flags[j] = static_cast<uint8_t>(ok.at(j).as_int());
        auto bitmap = ack_bitmap(Span<const uint8_t>(flags, ok.count()));
        if (c.get("error").is_valid()) {
            expect_true("ack_bitmap rejects the flags", bitmap.is_error());
        } else {
            expect_true("ack_bitmap is the Python bitmap", bitmap.has_value() && bitmap.value() == c.get("bitmap").as_int());
        }
    }
    const JsonValue bf = root.get("bitmap_flags");
    for (int32_t i = 0; i < bf.count(); i++) {
        const int32_t n = static_cast<int32_t>(bf.at(i).get("n").as_int());
        uint8_t flags[20];
        bitmap_flags(static_cast<uint16_t>(bf.at(i).get("bitmap").as_int()), Span<uint8_t>(flags, n));
        for (int32_t j = 0; j < n; j++)
            expect_equals("codeword flag of the bitmap", bf.at(i).get("flags").at(j).as_int(), flags[j]);
    }
    counts[4] = acks.count() + bf.count();
    // ---- 5b: header pack, unpack (also with one byte corrupted) and header block bits
    const JsonValue heads = root.get("headers");
    for (int32_t i = 0; i < heads.count(); i++) {
        const JsonValue c = heads.at(i);
        Header h = header_from_fields(c.get("fields"));
        uint8_t packed[HEADER_BYTES];
        expect_true("header_pack succeeds", header_pack(h, Span<uint8_t>(packed, HEADER_BYTES)).has_value());
        const Buffer<uint8_t> want = bytes_of(c.get("packed_hex"));
        const bool same = want.size() == HEADER_BYTES && memcmp(packed, want.data(), HEADER_BYTES) == 0;
        if (!same)
            fprintf(stderr, "    %s: header %d packs differently from Python\n", path, i);
        expect_true("header packs to the Python bytes", same);
        expect_true("encode_header_block succeeds", encode_header_block(encoder, h, header_bits.span()).has_value());
        expect_true("header block bits are the Python bits", bits_match(header_bits.const_span(), c.get("block_hex")));
        Header u = header_defaults();
        header_unpack(Span<const uint8_t>(packed, HEADER_BYTES), u);
        expect_true("unpacked header is the Python header", header_matches(u, c.get("unpacked")) && u.crc_ok == c.get("unpacked").get("crc_ok").as_bool());
        if (c.get("unpacked_corrupt").is_valid()) {
            const Buffer<uint8_t> bad = bytes_of(c.get("corrupt_hex"));
            header_unpack(bad.const_span(), u);
            expect_true("unpacked corrupted header is the Python header", header_matches(u, c.get("unpacked_corrupt")) && u.crc_ok == c.get("unpacked_corrupt").get("crc_ok").as_bool());
        }
    }
    counts[5] = heads.count();
    // ---- 5c: layout
    const JsonValue sizes = root.get("codeword_sizes");
    for (int32_t i = 0; i < sizes.count(); i++) {
        const int32_t n_bytes = static_cast<int32_t>(sizes.at(i).get("n_bytes").as_int());
        const JsonValue want = sizes.at(i).get("sizes");
        expect_equals("number of codewords of the byte count", want.count(), codeword_count(n_bytes));
        for (int32_t k = 0; k < want.count(); k++)
            expect_equals("size of codeword k of the byte count", want.at(k).as_int(), codeword_size(n_bytes, k));
    }
    const JsonValue lengths = root.get("payload_length");
    for (int32_t i = 0; i < lengths.count(); i++) {
        const JsonValue c = lengths.at(i);
        const int32_t length = assert_ok("payload_length of the user byte count", payload_length(static_cast<int32_t>(c.get("user").as_int())));
        expect_equals("payload length of the user byte count", c.get("length").as_int(), length);
        if (length >= CRC_BYTES)
            expect_equals("user byte count back from the payload length", c.get("user_back").as_int(), assert_ok("user_length of the payload length", user_length(length)));
        expect_equals("number of codewords of the payload length", c.get("sizes").count(), codeword_count(length));
    }
    const JsonValue layouts = root.get("payload_layout");
    for (int32_t i = 0; i < layouts.count(); i++) {
        const JsonValue c = layouts.at(i);
        auto layout = payload_layout(static_cast<int32_t>(c.get("length").as_int()), static_cast<int32_t>(c.get("mode").as_int()));
        assert_true("payload_layout succeeds", layout.has_value());
        const PayloadLayout l = layout.release_value();
        expect_equals("number of codewords of the layout", c.get("bytes").count(), l.n_codewords);
        expect_equals("number of data symbols of the layout", c.get("n_data").as_int(), l.n_data);
        int32_t coded = 0;
        for (int32_t k = 0; k < l.n_codewords; k++) {
            expect_equals("bytes of codeword k in the layout", c.get("bytes").at(k).as_int(), l.bytes[k]);
            expect_equals("symbols of codeword k in the layout", c.get("symbols").at(k).as_int(), l.symbols[k]);
            expect_equals("coded bits of codeword k in the layout", c.get("coded").at(k).as_int(), l.coded[k]);
            coded += l.coded[k];
        }
        expect_equals("coded bits of the layout are the sum over the codewords", coded, l.n_coded_bits);
    }
    counts[6] = sizes.count() + lengths.count() + layouts.count();
    // ---- 5c: the integer TX chain, header fields + mode + payload -> header block bits and payload bits
    const JsonValue frames = root.get("frames");
    int32_t with_hex = 0;
    for (int32_t i = 0; i < frames.count(); i++) {
        const JsonValue c = frames.at(i);
        const String name = c.get("name").as_string();
        const Header h = header_from_fields(c.get("header"));
        const bool has_payload = c.get("has_payload").as_bool();
        const int32_t mode = static_cast<int32_t>(c.get("mode").as_int());
        const int32_t rate = static_cast<int32_t>(c.get("rate").as_int());
        int32_t n_user = 0;
        if (has_payload) {
            n_user = static_cast<int32_t>(c.get("user_gen").get("n").as_int());
            modem_test::fill_user_gen(static_cast<uint32_t>(c.get("user_gen").get("seed").as_int()), user.slice(0, n_user));
        }
        const int32_t n_out = has_payload ? static_cast<int32_t>(c.get("payload_bits").as_int()) : 0;
        const BurstBits b = assert_ok(std::string("encode_burst of frame ") + name.chars(), tx.encode_burst(h, has_payload, mode, rate, user.slice(0, n_user), header_bits.span(), payload_bits.slice(0, n_out)));
        expect_true("header of the burst is the Python header", header_matches(b.header, c.get("sent")));
        const bool header_ok = bits_match(header_bits.const_span(), c.get("header_hex"));
        if (!header_ok)
            fprintf(stderr, "    %s: frame %s: header block bits differ from Python\n", path, name.chars());
        expect_true("header block bits are the Python bits", header_ok);
        if (!has_payload) {
            expect_true("a frame without payload has no payload bits and no codewords", b.payload_bits == 0 && b.n_codewords == 0);
            continue;
        }
        expect_equals("number of payload bits", n_out, b.payload_bits);
        expect_equals("number of codewords of the burst", c.get("n_codewords").as_int(), b.n_codewords);
        const bool digest_ok = modem_test::sha256_hex(payload_bits.slice(0, n_out)).equals(c.get("payload_sha256").as_string());
        if (!digest_ok)
            fprintf(stderr, "    %s: frame %s: payload bits differ from Python\n", path, name.chars());
        expect_true("payload bits have the Python digest", digest_ok);
        if (c.get("payload_hex").is_valid()) {
            with_hex++;
            expect_true("payload bits are the Python bits", bits_match(payload_bits.slice(0, n_out), c.get("payload_hex")));
        }
        // the intermediate stages: framed bytes and scrambled bytes
        const int32_t length = assert_ok("payload_length of the user byte count", payload_length(n_user));
        Buffer<uint8_t> framed = assert_ok("Buffer for the framed payload", Buffer<uint8_t>::create(length));
        expect_true("frame_payload succeeds", frame_payload(user.slice(0, n_user), framed.span()).has_value());
        expect_true("framed payload has the Python digest", modem_test::sha256_hex(framed.const_span()).equals(c.get("framed_sha256").as_string()));
        scrambler.scramble_bytes(h.seq, framed.span());
        expect_true("scrambled payload has the Python digest", modem_test::sha256_hex(framed.const_span()).equals(c.get("scrambled_sha256").as_string()));
    }
    counts[7] = frames.count();
    // the errors build_burst raises
    const JsonValue errors = root.get("errors");
    for (int32_t i = 0; i < errors.count(); i++) {
        const JsonValue c = errors.at(i);
        const Header h = header_from_fields(c.get("header"));
        const int32_t n = static_cast<int32_t>(c.get("n").as_int());
        modem_test::fill_user_gen(1, user.slice(0, n));
        // every one of these errors is detected before the output sizes are looked at
        auto burst = tx.encode_burst(h, true, static_cast<int32_t>(c.get("mode").as_int()), 0, user.slice(0, n), header_bits.span(),
                                     payload_bits.slice(0, 0));
        expect_true("encode_burst rejects the invalid input", burst.is_error());
    }
    counts[8] = errors.count();
    // ---- descramble: decoded (scrambled) bits with flipped bits -> user bytes and per-codeword CRC results
    const JsonValue descr = root.get("descramble");
    for (int32_t i = 0; i < descr.count(); i++) {
        const JsonValue c = descr.at(i);
        const uint16_t seq = static_cast<uint16_t>(c.get("seq").as_int());
        const int32_t n_bits = static_cast<int32_t>(c.get("n_bits").as_int());
        const int32_t length = n_bits / 8;
        const int32_t n_user = length - CRC_BYTES * codeword_count(length);
        if (c.get("bits_hex").is_valid()) {
            const Buffer<uint8_t> unpacked = bits_of(c.get("bits_hex"), n_bits);
            assert_true("bits_of gives exactly n_bits bits", unpacked.size() == n_bits);
            for (int32_t k = 0; k < n_bits; k++)
                bits[k] = unpacked[k];
        } else {   // rebuild: user_gen -> frame_payload -> scramble -> unpack -> flip
            modem_test::fill_user_gen(static_cast<uint32_t>(c.get("user_gen").get("seed").as_int()), user.slice(0, n_user));
            Buffer<uint8_t> framed = assert_ok("Buffer for the framed payload", Buffer<uint8_t>::create(length));
            expect_true("frame_payload succeeds", frame_payload(user.slice(0, n_user), framed.span()).has_value());
            scrambler.scramble_bytes(seq, framed.span());
            unpack_bits(framed.const_span(), bits.slice(0, n_bits));
            const JsonValue flips = c.get("flips");
            for (int32_t k = 0; k < flips.count(); k++)
                bits[flips.at(k).as_int()] ^= 1;
        }
        Buffer<uint8_t> back = assert_ok("Buffer for the descrambled user bytes", Buffer<uint8_t>::create(n_user));
        const JsonValue want_ok = c.get("cw_ok");
        uint8_t ok[MAX_CODEWORDS];
        assert_equals("one stored CRC result per codeword", want_ok.count(), codeword_count(length));
        expect_true("descramble succeeds", descramble(scrambler, bits.slice(0, n_bits), seq, back.span(), Span<uint8_t>(ok, want_ok.count())).has_value());
        for (int32_t k = 0; k < want_ok.count(); k++)
            expect_equals("CRC result of codeword k", want_ok.at(k).as_int(), ok[k]);
        if (c.get("user_hex").is_valid()) {
            const Buffer<uint8_t> want = bytes_of(c.get("user_hex"));
            expect_true("descrambled user bytes are the Python bytes", want.size() == n_user && memcmp(want.data(), back.data(), static_cast<size_t>(n_user)) == 0);
        } else {
            expect_true("descrambled user bytes have the Python digest", modem_test::sha256_hex(back.const_span()).equals(c.get("user_sha256").as_string()));
        }
    }
    counts[9] = descr.count();
    // ---- header block decoding from int8 soft values with sign flips
    const JsonValue hd = root.get("header_decode");
    for (int32_t i = 0; i < hd.count(); i++) {
        const JsonValue c = hd.at(i);
        const Buffer<uint8_t> soft_bytes = bytes_of(c.get("soft_hex"));
        assert_equals("header soft values: one per coded header bit", HEADER_CODED_BITS, soft_bytes.size());
        const Span<const int8_t> soft(reinterpret_cast<const int8_t*>(soft_bytes.data()), soft_bytes.size());
        uint8_t decoded[HEADER_BYTES];
        expect_true("decode_bytes succeeds", header_decoder.decode_bytes(soft, Span<uint8_t>(decoded, HEADER_BYTES)).has_value());
        const Buffer<uint8_t> want = bytes_of(c.get("bytes_hex"));
        expect_true("decoded header bytes are the Python bytes", memcmp(decoded, want.data(), HEADER_BYTES) == 0);
        Header h = header_defaults();
        expect_true("header decode succeeds", header_decoder.decode(soft, h).has_value());
        expect_true("decoded header has a valid CRC and the Python fields", h.crc_ok && header_matches(h, c.get("fields")));
    }
    counts[10] = hd.count();
    printf("    %s: prbs15 %d, scrambler %d, callsign_hash %d, sinr_code %d (+256 sinr_from_code), ack / bitmap %d, headers %d, layout %d,\n"
           "      frames %d (%d with full payload bits), errors %d, descramble %d, header_decode %d\n",
           path, counts[0], counts[1], counts[2], counts[3], counts[4], counts[5], counts[6], counts[7], with_hex, counts[8], counts[9], counts[10]);
}

// One vector file: parsed, its "kind" picks the checker (a file of an unknown kind fails, so a new vector file needs its checker here).
void check_vector_file(const std::string& path) {
    auto doc_or = JsonDocument::parse_file(path.c_str());
    assert_no_error("the vector file " + path + " parses", doc_or);
    const JsonDocument doc = doc_or.release_value();
    const JsonValue kind = doc.root().get("kind");
    assert_true(path + " has a \"kind\"", kind.is_valid() && kind.type() == modem_test::JsonType::STRING);
    const String k = kind.as_string();
    if (k.equals(String::from_literal("viterbi_codewords"))) {
        check_viterbi_codewords(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("fec_codewords"))) {
        check_fec_codewords(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("quantiser"))) {
        check_quantiser(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("tx_frame"))) {
        check_tx_frame(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("tx_shape"))) {
        modem_test::check_tx_shape(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("fft"))) {
        modem_test::check_fft(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("rx_search"))) {
        modem_test::check_rx_search(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("rx_idle"))) {
        modem_test::check_rx_idle(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("rx_decode"))) {
        modem_test::check_rx_decode(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("rate_adapter"))) {
        modem_test::check_rate_adapter(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("clock_grid"))) {
        modem_test::check_clock_grid(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("equalizer"))) {
        modem_test::check_equalizer(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("tracking"))) {
        modem_test::check_tracking(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("v3b"))) {
        modem_test::check_v3b(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("dc_removal"))) {
        modem_test::check_dc_removal(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("exchange"))) {
        modem_test::check_exchange(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("exchange_sender"))) {
        modem_test::check_exchange_sender(doc.root(), path.c_str());
    } else if (k.equals(String::from_literal("blanker"))) {
        modem_test::check_blanker(doc.root(), path.c_str());
    } else {
        fprintf(stderr, "%s: unknown kind \"%s\" (add its checker to cpp/tests/vectors.test.cpp)\n", path.c_str(), k.chars());
        fail("no checker for the kind of this vector file");
    }
}

}  // namespace

// One test per file of cpp/tests/vectors (run from the repository root). The listing runs during static initialisation: it must not
// throw, and a missing or empty directory (wrong working directory) is a failing test, not zero tests (the old runner exited 1 then).
static TestSuite vectors_suite("Vectors", [](Tester& it) {
    std::vector<std::string> files;
    std::error_code error;
    std::filesystem::directory_iterator listing("cpp/tests/vectors", error);
    for (; !error && listing != std::filesystem::directory_iterator(); listing.increment(error))
        if (listing->path().extension() == ".json")
            files.push_back(listing->path().generic_string());
    std::sort(files.begin(), files.end());
    if (error || files.empty()) {
        const std::string why = error ? error.message() : std::string("no *.json file");
        it("the vector directory cpp/tests/vectors is found (run from the repository root)", [why] {
            fail("cannot list cpp/tests/vectors: " + why);
        });
        return;
    }
    for (const std::string& file : files)
        it("the vector file " + file + " agrees with the C++ module", [file] { check_vector_file(file); });
});
