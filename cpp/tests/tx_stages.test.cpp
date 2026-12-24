// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Stage vectors of the TX frame chain (sim/vectors/stages/tx_stages.json, made by tools/gen_stage_vectors.py from the Python
// reference): PRBS-15 and scrambler, callsign hash, SINR byte, header and header block, codeword split, framed and scrambled payload,
// descramble, n_symbols. Run from the repository root. (CRC, conv_encode, puncture, modes: fec_stages.test.cpp.)
#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "fec/bit_packing.h"
#include "fec/codeword_encoder.h"
#include "frame/header.h"
#include "frame/header_block.h"
#include "frame/payload.h"
#include "frame/scrambler.h"
#include "modem_constants.h"
#include "sha256.h"
#include "test_framework.h"
#include "vector_reader.h"

using namespace modem;
using namespace test_framework;
using modem_test::JsonDocument;
using modem_test::JsonValue;

namespace {

Buffer<uint8_t> bytes_of(const JsonValue& hex) {
    auto bytes = modem_test::hex_to_bytes(hex.as_string());
    if (bytes.is_error())
        fatal("test: bad hex in the vector file");
    return bytes.release_value();
}

JsonDocument load() {
    auto doc = JsonDocument::parse_file("sim/vectors/stages/tx_stages.json");
    if (doc.is_error())
        fatal(doc.error().message().chars());
    return doc.release_value();
}

// packed bits (MSB first) of the first n bits, compared with the bytes of hex
bool bits_match_hex(Span<const uint8_t> bits, const JsonValue& hex) {
    const Buffer<uint8_t> want = bytes_of(hex);
    Buffer<uint8_t> packed = assert_ok("Buffer of the packed bits", Buffer<uint8_t>::create((bits.size() + 7) / 8));
    if (pack_bits(bits, packed.span()).is_error() || packed.size() != want.size())
        return false;
    return memcmp(packed.data(), want.data(), static_cast<size_t>(want.size())) == 0;
}

Span<const uint8_t> as_text(const String& s) { return Span<const uint8_t>(reinterpret_cast<const uint8_t*>(s.chars()), s.length()); }

Header header_of(const JsonValue& f) {
    Header h = header_defaults();
    const String source = f.get("source").as_string();
    expect_true("header_set_source(h, as_text(source)).has_value()", header_set_source(h, as_text(source)).has_value());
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

}  // namespace

static TestSuite tx_stages_suite("TxStages", [](Tester& it) {
    it("the PRBS-15 and the scrambler bits match the Python reference", [] {
        const JsonDocument doc = load();
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        const JsonValue p = doc.root().get("prbs15");
        expect_equals("period of the PRBS-15", p.get("period").as_int(), SCRAMBLER_PERIOD);
        Buffer<uint8_t> period = assert_ok("Buffer of one PRBS-15 period", Buffer<uint8_t>::create(SCRAMBLER_PERIOD));
        scrambler.prbs15(0, period.span());
        expect_true("SHA-256 of the PRBS-15 period equals the vector", modem_test::sha256_hex(period.const_span()).equals(p.get("sha256_period_bits").as_string()));
        expect_true("the first 64 PRBS-15 bits equal the vector", bits_match_hex(period.slice(0, 64), p.get("first64_hex")));
        const JsonValue entries = doc.root().get("scrambler");
        expect_true("at least 5 scrambler cases in the vector file", entries.count() >= 5);
        Buffer<uint8_t> bits = assert_ok("Buffer of 2000 scrambler bits", Buffer<uint8_t>::create(2000));
        for (int32_t i = 0; i < entries.count(); i++) {
            const JsonValue e = entries.at(i);
            const uint16_t seq = static_cast<uint16_t>(e.get("seq").as_int());
            scrambler.scrambler_bits(seq, bits.span());
            expect_true("the first 64 scrambler bits equal the vector", bits_match_hex(bits.slice(0, 64), e.get("first64_hex")));
            expect_true("SHA-256 of the 2000 scrambler bits equals the vector", modem_test::sha256_hex(bits.const_span()).equals(e.get("sha256_bits_2000").as_string()));
            scrambler.prbs15(e.get("offset").as_int(), bits.span());   // offset = (4099 seq + 1) mod 32767
            expect_true("SHA-256 of the PRBS-15 bits at the scrambler offset equals the vector", modem_test::sha256_hex(bits.const_span()).equals(e.get("sha256_bits_2000").as_string()));
        }
    });
    it("the callsign hash and the SINR code match the Python reference", [] {
        const JsonDocument doc = load();
        const JsonValue hashes = doc.root().get("callsign_hash");
        for (int32_t i = 0; i < hashes.count(); i++) {
            const String text = hashes.at(i).get("callsign").as_string();
            expect_equals("callsign hash of the case", hashes.at(i).get("hash").as_int(), assert_ok("callsign_hash of the case", callsign_hash(as_text(text))).value());
        }
        const JsonValue codes = doc.root().get("sinr_code");
        for (int32_t i = 0; i < codes.count(); i++) {
            const JsonValue db = codes.at(i).get("db");
            const double value = db.type() == modem_test::JsonType::NULL_VALUE ? NAN : db.as_number();
            expect_equals("SINR code of the case", codes.at(i).get("code").as_int(), sinr_code(value));
        }
        const JsonValue back = doc.root().get("sinr_from_code");
        for (int32_t i = 0; i < back.count(); i++) {
            const SinrReport r = sinr_from_code(static_cast<uint8_t>(back.at(i).get("code").as_int()));
            const JsonValue db = back.at(i).get("db");
            if (db.type() == modem_test::JsonType::NULL_VALUE) {
                expect_true("a code without a SINR report has present false", !r.present);
            } else {
                expect_true("a code with a SINR report has present true", r.present);
                expect_near("SINR of the code in dB", db.as_number(), r.db, 0.0);
            }
        }
    });
    it("the packed headers, their unpacking and the header block symbols match the Python reference", [] {
        const JsonDocument doc = load();
        CodewordEncoder encoder = assert_ok("CodewordEncoder", CodewordEncoder::create(8 * MAX_CW_BYTES));
        const JsonValue heads = doc.root().get("header");
        expect_equals("number of header cases in the vector file", 3, heads.count());
        for (int32_t i = 0; i < heads.count(); i++) {
            const JsonValue c = heads.at(i);
            Header h = header_of(c.get("fields"));
            const Buffer<uint8_t> want = bytes_of(c.get("packed_hex"));
            uint8_t packed[HEADER_BYTES];
            expect_true("header_pack(h, Span<uint8_t>(packed, HEADER_BYTES)).has_value()", header_pack(h, Span<uint8_t>(packed, HEADER_BYTES)).has_value());
            expect_true("packed header equals the vector", memcmp(packed, want.data(), HEADER_BYTES) == 0);
            Header u = header_defaults();
            header_unpack(Span<const uint8_t>(packed, HEADER_BYTES), u);
            const JsonValue f = c.get("unpacked");
            expect_true("crc_ok of the unpacked header equals the vector", u.crc_ok == c.get("crc_ok").as_bool());
            expect_true("all fields of the unpacked header equal the vector", u.type == f.get("type").as_int() && u.version == f.get("version").as_int() && u.dest.value() == f.get("dest").as_int() &&
                  u.seq == f.get("seq").as_int() && u.mode == f.get("mode").as_int() && u.rate == f.get("rate").as_int() &&
                  u.length == f.get("length").as_int() && u.ack == f.get("ack").as_int() && u.sinr == f.get("sinr").as_int() &&
                  u.src_ssid.value() == f.get("src_ssid").as_int());
            char call[CALLSIGN_FIELD_LEN + 1];
            callsign_text(u, Span<char>(call, CALLSIGN_FIELD_LEN + 1));
            expect_true("callsign text of the unpacked header equals the vector", f.get("source").as_string().equals(String::from_c_string(call)));
            expect_equals("header_has_payload follows the mode and the length", u.mode != NO_PAYLOAD && u.length > 4 ? 1 : 0, header_has_payload(u) ? 1 : 0);
            packed[5] ^= 0x10;   // the generator's corrupted copy
            header_unpack(Span<const uint8_t>(packed, HEADER_BYTES), u);
            expect_true("crc_ok of the corrupted header equals the vector", u.crc_ok == c.get("bad_crc_ok").as_bool());
        }
        // header_block: the data symbols of header 1 are the QPSK map of the interleaved header bits (Gray: first bit of a pair = sign of
        // the real part, second = sign of the imaginary part, 1 = positive), the pilots sit at 0, 16, ... and at the end
        const JsonValue block = doc.root().get("header_block");
        expect_equals("the header block vector is made from header 1", 1, block.get("header_index").as_int());
        Header h = header_of(heads.at(1).get("fields"));
        Buffer<uint8_t> bits = assert_ok("Buffer of HEADER_CODED_BITS bits", Buffer<uint8_t>::create(HEADER_CODED_BITS));
        expect_true("encode_header_block(encoder, h, bits.span()).has_value()", encode_header_block(encoder, h, bits.span()).has_value());
        const JsonValue symbols = block.get("symbols");
        assert_equals("header block symbols with pilots", symbols.count(), HEADER_SYMBOLS_WITH_PILOTS);
        assert_equals("header block data symbols", block.get("n_data_symbols").as_int(), HEADER_SYMBOLS);
        const int32_t n_blocks = (HEADER_SYMBOLS + PILOT_SPACING - 2) / (PILOT_SPACING - 1);   // pilot_mask(182): 13 leading pilots + 1 closing
        int32_t data = 0;
        for (int32_t i = 0; i < symbols.count(); i++) {
            const bool pilot = (i % PILOT_SPACING == 0 && i / PILOT_SPACING < n_blocks) || i == symbols.count() - 1;
            if (pilot)
                continue;
            const JsonValue s = symbols.at(i);
            expect_equals("first bit of the data symbol (sign of the real part)", s.at(0).as_number() > 0 ? 1 : 0, bits[2 * data]);
            expect_equals("second bit of the data symbol (sign of the imaginary part)", s.at(1).as_number() > 0 ? 1 : 0, bits[2 * data + 1]);
            data++;
        }
        expect_equals("data symbols in the header block", HEADER_SYMBOLS, data);
    });
    it("the codeword split, the framed and scrambled payloads and the descrambling match the Python reference", [] {
        const JsonDocument doc = load();
        const JsonValue split = doc.root().get("codeword_split");
        expect_true("at least 9 codeword split cases in the vector file", split.count() >= 9);
        for (int32_t i = 0; i < split.count(); i++) {
            const JsonValue c = split.at(i);
            const int32_t n_user = static_cast<int32_t>(c.get("user").as_int());
            const int32_t length = assert_ok("payload_length(n_user)", payload_length(n_user));
            expect_equals("payload length of the case", c.get("length").as_int(), length);
            expect_equals("user length recovered from the payload length", c.get("user_back").as_int(), assert_ok("user_length(length)", user_length(length)));
            const JsonValue sizes = c.get("sizes");
            expect_equals("codeword count of the case", sizes.count(), codeword_count(length));
            for (int32_t k = 0; k < sizes.count(); k++)
                expect_equals("size of codeword k of the case", sizes.at(k).as_int(), codeword_size(length, k));
        }
        expect_true("a payload above the maximum is an error", payload_length(static_cast<int32_t>(doc.root().get("payload_too_long").as_int())).is_error());
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        const char* const names[2] = {"frame_payload_20", "frame_payload_600"};
        for (int32_t i = 0; i < 2; i++) {
            const JsonValue c = doc.root().get(names[i]);
            const uint16_t seq = static_cast<uint16_t>(c.get("seq").as_int());
            const Buffer<uint8_t> user = bytes_of(c.get("user_hex"));
            const Buffer<uint8_t> framed_want = bytes_of(c.get("framed_hex"));
            const Buffer<uint8_t> scrambled_want = bytes_of(c.get("scrambled_hex"));
            Buffer<uint8_t> framed = assert_ok("Buffer of the framed payload", Buffer<uint8_t>::create(assert_ok("payload_length(user.size())", payload_length(static_cast<int32_t>(user.size())))));
            expect_true("frame_payload(user.const_span(), framed.span()).has_value()", frame_payload(user.const_span(), framed.span()).has_value());
            expect_true("framed payload equals the vector", framed.size() == framed_want.size() && memcmp(framed.data(), framed_want.data(), static_cast<size_t>(framed.size())) == 0);
            scrambler.scramble_bytes(seq, framed.span());
            expect_true("scrambled payload equals the vector", memcmp(framed.data(), scrambled_want.data(), static_cast<size_t>(framed.size())) == 0);
            // descramble of the scrambled bits: the user bytes and the CRC results of the vector
            Buffer<uint8_t> bits = assert_ok("Buffer of the payload bits", Buffer<uint8_t>::create(8 * framed.size()));
            unpack_bits(framed.const_span(), bits.span());
            const JsonValue want_ok = c.get("descramble_cw_ok");
            Buffer<uint8_t> back = assert_ok("Buffer of the descrambled user bytes", Buffer<uint8_t>::create(user.size()));
            Buffer<uint8_t> ok = assert_ok("Buffer of the codeword flags", Buffer<uint8_t>::create(codeword_count(static_cast<int32_t>(framed.size()))));
            expect_true("descramble(scrambler, bits.const_span(), seq, back.span(), ok.span()).has_value()", descramble(scrambler, bits.const_span(), seq, back.span(), ok.span()).has_value());
            assert_equals("number of codeword flags", want_ok.count(), ok.size());
            for (int32_t k = 0; k < want_ok.count(); k++)
                expect_equals("CRC result of codeword k", want_ok.at(k).as_bool() ? 1 : 0, ok[k]);
            expect_true("descrambled user bytes equal the user bytes of the vector", memcmp(back.data(), user.data(), static_cast<size_t>(user.size())) == 0);
        }
        // descramble_one_error: the 600 byte payload (2 codewords) with one bit flipped in the second codeword
        const JsonValue one = doc.root().get("descramble_one_error");
        const Buffer<uint8_t> scr = bytes_of(one.get("scrambled_hex"));
        Buffer<uint8_t> bits = assert_ok("Buffer of the scrambled bits", Buffer<uint8_t>::create(8 * scr.size()));
        unpack_bits(scr.const_span(), bits.span());
        const Buffer<uint8_t> user = bytes_of(doc.root().get("frame_payload_600").get("user_hex"));
        Buffer<uint8_t> back = assert_ok("Buffer of the descrambled user bytes", Buffer<uint8_t>::create(user.size()));
        uint8_t ok[2];
        expect_true("descramble(scrambler, bits.const_span(), 7, back.span(), Span<uint8_t>(ok, 2)).has_value()", descramble(scrambler, bits.const_span(), 7, back.span(), Span<uint8_t>(ok, 2)).has_value());
        const JsonValue want = one.get("cw_ok");
        assert_equals("number of codeword results in the vector", 2, want.count());
        expect_equals("CRC result of the first codeword", want.at(0).as_bool() ? 1 : 0, ok[0]);
        expect_equals("CRC result of the second codeword", want.at(1).as_bool() ? 1 : 0, ok[1]);
        expect_true("the first codeword is good and the second is spoiled", ok[0] == 1 && ok[1] == 0);
        expect_true("the first 300 user bytes are intact", memcmp(back.data(), user.data(), 300) == 0);   // the first codeword is intact (300 user bytes)
    });
    it("the symbol count of a 5 byte codeword in every mode matches the Python reference", [] {
        const JsonDocument doc = load();
        const JsonValue modes = doc.root().get("modes");
        for (int32_t i = 0; i < modes.count(); i++) {
            const int32_t mode = static_cast<int32_t>(modes.at(i).get("id").as_int());
            expect_equals("symbols of 40 bits (n_symbols_fn of the vector)", modes.at(i).get("n_symbols_fn").as_int(), assert_ok("n_symbols(40, mode)", n_symbols(40, mode)));
            expect_equals("symbols of 40 bits (n_symbols of the vector)", modes.at(i).get("n_symbols").as_int(), assert_ok("n_symbols(40, mode)", n_symbols(40, mode)));
        }
    });
});
