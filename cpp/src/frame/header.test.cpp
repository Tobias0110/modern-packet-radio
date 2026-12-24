// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "frame/header.h"

#include <cmath>
#include <cstring>

#include "base/error_or.h"
#include "base/span.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static Span<const uint8_t> text(const char* t) { return Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t))); }

static const uint8_t EXAMPLE[22] = {0x01, 0x4f, 0x45, 0x33, 0x54, 0x45, 0x43, 0x20, 0x20, 0xff, 0xff, 0x00, 0x01, 0x06,
                                    0x00, 0x40, 0x00, 0x00, 0x78, 0x00, 0x37, 0x70};   // tx_stages.json header 0 (16-QAM 3/4, 64 bytes)

static TestSuite header_suite("Header", [](Tester& it) {
    it("the header of the stage example packs to its bytes and unpacks to its fields, a flipped bit only clears crc_ok", [] {
        Header h = header_defaults();
        expect_true("header_set_source(h, text(\"OE3TEC\")).has_value()", header_set_source(h, text("OE3TEC")).has_value());
        h.seq = 1;
        h.mode = 6;
        h.length = 64;
        h.sinr = 120;
        uint8_t out[22];
        expect_true("header_pack(h, Span<uint8_t>(out, 22)).has_value()", header_pack(h, Span<uint8_t>(out, 22)).has_value());
        expect_true("packed header equals the bytes of the stage example", memcmp(out, EXAMPLE, 22) == 0);
        Header u = header_defaults();
        header_unpack(Span<const uint8_t>(EXAMPLE, 22), u);
        expect_true("all fields of the unpacked stage example header", u.crc_ok && u.type == 0 && u.version == 1 && u.dest.value() == 0xFFFF && u.seq == 1 && u.mode == 6 && u.rate == 0 && u.length == 64 &&
              u.ack == 0 && u.sinr == 120 && u.src_ssid.value() == 0);
        char call[9];
        expect_equals("length of the callsign text of the stage example", 6, callsign_text(u, Span<char>(call, 9)));
        expect_true("strcmp(call, \"OE3TEC\") == 0", strcmp(call, "OE3TEC") == 0);
        expect_true("header_has_payload(u)", header_has_payload(u));
        expect_equals("mode id of the stage example header", 6, header_mode_id(u));
        // one flipped bit: crc_ok false, not an error
        uint8_t bad[22];
        memcpy(bad, EXAMPLE, 22);
        bad[12] ^= 0x10;
        header_unpack(Span<const uint8_t>(bad, 22), u);
        expect_true("one flipped bit clears crc_ok", !u.crc_ok);
    });
    it("the defaults, the packed field widths and the errors of pack and unpack", [] {
        Header h = header_defaults();
        expect_true("fields of the default header (data type, current version, broadcast, no payload, SINR unknown, crc_ok)", h.type == TYPE_DATA && h.version == VERSION && h.dest.value() == 0xFFFF && h.mode == NO_PAYLOAD && h.sinr == 255 && h.crc_ok);
        expect_true("!header_has_payload(h)", !header_has_payload(h));
        h.mode = 3;
        h.length = 4;   // only the CRC-32: no payload
        expect_true("!header_has_payload(h)", !header_has_payload(h));
        h.length = 5;
        expect_true("header_has_payload(h)", header_has_payload(h));
        h.mode = 11;    // beyond the ladder
        expect_true("!header_has_payload(h)", !header_has_payload(h));
        // only the low bits of version, mode, rate are packed
        h.version = 17;
        h.mode = 31;
        h.rate = 7;
        uint8_t out[22];
        expect_true("header_pack(h, Span<uint8_t>(out, 22)).has_value()", header_pack(h, Span<uint8_t>(out, 22)).has_value());
        expect_equals("version 17 packs as its low bits", 0x01, out[0]);
        expect_equals("mode 31 and rate 7 pack as their low bits", 0x3F, out[13]);
        h.type = 16;   // does not fit: Python raises struct.error
        expect_true("header_pack(h, Span<uint8_t>(out, 22)).is_error()", header_pack(h, Span<uint8_t>(out, 22)).is_error());
        h.type = 15;
        h.source.bytes[2] = 0xC3;
        expect_true("header_pack(h, Span<uint8_t>(out, 22)).is_error()", header_pack(h, Span<uint8_t>(out, 22)).is_error());
        expect_true("header_set_source(h, text(\"OE3\\xC3\")).is_error()", header_set_source(h, text("OE3\xC3")).is_error());
    });
    it("byte 19 is the sender's SSID code: packed and unpacked as it is, a code above MAX_SSID_CODE is a pack error and an OUT_OF_RANGE status (task 0093)", [] {
        Header h = header_defaults();
        expect_true("header_set_source(h, text(\"OE3TEC\")).has_value()", header_set_source(h, text("OE3TEC")).has_value());
        uint8_t out[22];
        h.src_ssid = SsidCode(MAX_SSID_CODE);   // 41 = Z
        expect_true("a header with SSID code 41 packs", header_pack(h, Span<uint8_t>(out, 22)).has_value());
        expect_equals("byte 19 holds the SSID code", MAX_SSID_CODE, out[19]);
        Header u = header_defaults();
        header_unpack(Span<const uint8_t>(out, 22), u);
        expect_true("the unpacked code is 41, the CRC holds and the status is VALID", u.src_ssid.value() == MAX_SSID_CODE && u.crc_ok && header_ssid_status(u) == SsidStatus::VALID);
        h.src_ssid = SsidCode(MAX_SSID_CODE + 1);
        auto packed = header_pack(h, Span<uint8_t>(out, 22));
        expect_true("a header with SSID code 42 is not packed", packed.is_error() && packed.error().code() == ErrorCode::FIELD_TOO_WIDE);
        out[19] = 0xC0;   // received from the air with bits 6-7 set: an outcome, not an error
        header_unpack(Span<const uint8_t>(out, 22), u);
        expect_true("a received code above 41 keeps its value and is OUT_OF_RANGE", u.src_ssid.value() == 0xC0 && header_ssid_status(u) == SsidStatus::OUT_OF_RANGE);
        expect_true("status names and success of SsidStatus", strcmp(status_name(SsidStatus::VALID), "VALID") == 0 && strcmp(status_name(SsidStatus::OUT_OF_RANGE), "OUT_OF_RANGE") == 0 &&
                    status_succeeded(SsidStatus::VALID) && !status_succeeded(SsidStatus::OUT_OF_RANGE));
        expect_equals("callsign hash of the full call 'OE3TEC-1' (frame_v1.address_hash)", 0x07D3, assert_ok("callsign_hash of 'OE3TEC-1'", callsign_hash(text("OE3TEC-1"))).value());
    });
    it("a wrong span size aborts in pack and unpack (a programming error)", [] {
        Header h = header_defaults();
        uint8_t out[22] = {};
        assert_aborts("header_pack into 21 bytes", "header_pack: output size is not HEADER_BYTES", [&] { (void)header_pack(h, Span<uint8_t>(out, 21)).is_error(); });
        assert_aborts("header_unpack of 21 bytes", "header_unpack: fewer than HEADER_BYTES bytes", [&] { header_unpack(Span<const uint8_t>(out, 21), h); });
    });
    it("the source callsign is upper-cased, padded and hashed as in the reference", [] {
        Header h = header_defaults();
        expect_true("header_set_source(h, text(\"oe3tec\")).has_value()", header_set_source(h, text("oe3tec")).has_value());
        expect_true("source oe3tec is upper-cased and padded to 8 characters", memcmp(h.source.bytes, "OE3TEC  ", 8) == 0);
        expect_true("header_set_source(h, text(\"ABCDEFGHIJ\")).has_value()", header_set_source(h, text("ABCDEFGHIJ")).has_value());
        expect_true("a source longer than 8 characters is cut", memcmp(h.source.bytes, "ABCDEFGH", 8) == 0);
        expect_true("header_set_source(h, text(\"A\\t\")).has_value()", header_set_source(h, text("A\t")).has_value());   // the tab is padding for ljust, then stripped by rstrip in the text
        char call[9];
        expect_equals("length of the callsign text after tab padding is stripped", 1, callsign_text(h, Span<char>(call, 9)));
        expect_true("the default source has an empty callsign text", callsign_text(header_defaults(), Span<char>(call, 9)) == 0 && call[0] == '\0');
        expect_equals("callsign hash of 'OE3TEC'", 11417, assert_ok("callsign_hash of 'OE3TEC'", callsign_hash(text("OE3TEC"))).value());
        expect_equals("callsign hash of 'oe3tec '", 11417, assert_ok("callsign_hash of 'oe3tec '", callsign_hash(text("oe3tec "))).value());
        expect_equals("callsign hash of 'OE3AAA'", 26764, assert_ok("callsign_hash of 'OE3AAA'", callsign_hash(text("OE3AAA"))).value());
        expect_equals("callsign hash of 'DL1ABC'", 39723, assert_ok("callsign_hash of 'DL1ABC'", callsign_hash(text("DL1ABC"))).value());
        expect_equals("callsign hash of ''", 0xFFFE, assert_ok("callsign_hash of ''", callsign_hash(text(""))).value());   // crc16 of nothing is 0xFFFF = BROADCAST, replaced
        expect_true("callsign_hash(text(\"\\xC3\\xA4\")).is_error()", callsign_hash(text("\xC3\xA4")).is_error());
        expect_true("callsign_hash(text(\"0123456789012345678901234567890123456789\")).is_error()", callsign_hash(text("0123456789012345678901234567890123456789")).is_error());
    });
    it("the SINR code rounds and saturates and the ACK bitmap packs the flags", [] {
        expect_equals("sinr_code(NAN)", 255, sinr_code(NAN));
        expect_equals("sinr_code(INFINITY)", 255, sinr_code(INFINITY));
        expect_equals("sinr_code(-20.0)", 0, sinr_code(-20.0));
        expect_equals("sinr_code(-10.0)", 0, sinr_code(-10.0));
        expect_equals("sinr_code(-9.875)", 1, sinr_code(-9.875));   // exact half step rounds up
        expect_equals("sinr_code(-9.874)", 1, sinr_code(-9.874));
        expect_equals("sinr_code(0.124)", 40, sinr_code(0.124));
        expect_equals("sinr_code(0.125)", 41, sinr_code(0.125));
        expect_equals("sinr_code(53.5)", 254, sinr_code(53.5));
        expect_equals("sinr_code(1e300)", 254, sinr_code(1e300));
        expect_true("!sinr_from_code(255).present", !sinr_from_code(255).present);
        expect_true("sinr_from_code(40).present && sinr_from_code(40).db == 0.0", sinr_from_code(40).present && sinr_from_code(40).db == 0.0);
        expect_near("sinr_from_code(254).db", 53.5, sinr_from_code(254).db, 0.0);
        expect_near("sinr_from_code(1).db", -9.75, sinr_from_code(1).db, 0.0);
        const uint8_t ok[5] = {1, 0, 1, 1, 0};
        expect_equals("ACK bitmap of the flags 1 0 1 1 0", 0x0D, assert_ok("ack_bitmap of 5 flags", ack_bitmap(Span<const uint8_t>(ok, 5))));
        uint8_t many[17] = {};
        expect_true("ack_bitmap(Span<const uint8_t>(many, 17)).is_error()", ack_bitmap(Span<const uint8_t>(many, 17)).is_error());
        expect_equals("ACK bitmap of 16 zero flags", 0, assert_ok("ack_bitmap of 16 flags", ack_bitmap(Span<const uint8_t>(many, 16))));
        uint8_t flags[20];
        bitmap_flags(0x8001, Span<uint8_t>(flags, 20));
        expect_true("flags[0] == 1 && flags[1] == 0 && flags[15] == 1 && flags[16] == 0 && flags[19] == 0", flags[0] == 1 && flags[1] == 0 && flags[15] == 1 && flags[16] == 0 && flags[19] == 0);
    });
});
