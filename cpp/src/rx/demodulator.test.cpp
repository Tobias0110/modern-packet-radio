// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Unit tests of the demodulator core (rx/demodulator.h, task 0075 item 3b): the stored bursts of sim/vectors/stages/bursts.json end to end (3 headers,
// 2 payloads: start, CFO, header fields, SINR figures, payload bytes, codeword results, clock estimate, tap counts, the equaliser outputs of the stage files),
// the statuses (header only, header failed in noise, truncated payload, payload too long for the instance, window outside the stream), repeatability and
// move. The comparison with the Python receiver on generated recordings is the differential checker (cpp/tools/demod_port_check.cpp). Run with the
// repository root as working directory.
#include "rx/demodulator.h"

#include <cmath>
#include <cstring>

#include "base/buffer.h"
#include "fec/bit_packing.h"
#include "fec/codeword_encoder.h"
#include "frame/crc.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "frame/scrambler.h"
#include "modem_constants.h"
#include "rx/search.h"
#include "test_framework.h"
#include "tx/burst_stages.h"
#include "tx/pilots.h"
#include "tx/pulse.h"
#include "vector_reader.h"

using namespace modem;
using namespace test_framework;
using namespace modem_test;

namespace {

typedef std::complex<float> Cf;

bool header_matches(const Header& h, const JsonValue& f) {
    bool ok = h.type == f.get("type").as_int() && h.version == f.get("version").as_int() && h.dest.value() == f.get("dest").as_int() && h.seq == f.get("seq").as_int() &&
              h.mode == f.get("mode").as_int() && h.rate == f.get("rate").as_int() && h.length == f.get("length").as_int() && h.ack == f.get("ack").as_int() &&
              h.sinr == f.get("sinr").as_int() && h.src_ssid.value() == f.get("src_ssid").as_int() && h.crc_ok == f.get("crc_ok").as_bool();
    char text[CALLSIGN_FIELD_LEN + 1];
    callsign_text(h, Span<char>(text, CALLSIGN_FIELD_LEN + 1));
    const String want = f.get("source").as_string();
    return ok && strcmp(text, want.chars()) == 0;
}

SearchCandidate candidate_of(const JsonValue& detect) {
    SearchCandidate c;
    memset(static_cast<void*>(&c), 0, sizeof(c));
    c.edge = detect.get("edge").as_int();
    c.n_cells = static_cast<int32_t>(detect.get("cells").count());
    for (int32_t i = 0; i < c.n_cells && i < SEARCH_MAX_CELLS; i++) {
        const JsonValue cell = detect.get("cells").at(i);
        c.cells[i].n0 = cell.get("n0").as_int();
        c.cells[i].cfo_hz = cell.get("cfo_hz").as_number();
        c.cells[i].rho = cell.get("rho").as_number();
    }
    return c;
}

// relative RMS error of a symbol vector against a stored one
double relative_rms(Span<const Cf> a, Span<const Cf> b) {
    double num = 0.0, den = 0.0;
    for (ptrdiff_t i = 0; i < a.size(); i++) {
        num += std::norm(a[i] - b[i]);
        den += std::norm(b[i]);
    }
    return std::sqrt(num / den);
}

#ifdef MODULE_STAGE_TIMING
uint64_t g_fake_ns = 0;
uint64_t fake_clock() {   // every read advances by 7 ns: the sums are exact and the test is deterministic
    g_fake_ns += 7;
    return g_fake_ns;
}

#endif

// A synthetic burst that the transmitter functions refuse to build (task 0085 audit F1 / F2): the header bytes are made by hand, so that a callsign byte above
// 0x7F or a payload length that is not payload_length(n) of any user size is on the air with a valid CRC-16 and valid codeword CRC-32s. The stream is the burst
// between zeros with a little noise (a noiseless stream has no noise variance to estimate); nothing is transmitted.
// task 0089 A.3: a short data burst (below RX_SFO_MIN_PILOTS pilots, no clock search) whose stream is silent from SILENT_SHORT_LEAD samples before
// the nominal start of its training sequence on (found by a sweep: leads of 800 to 2000 samples keep the header and leave the payload equaliser
// nothing to fit; up to 400 the header's pulse tails still train it and the payload is decoded with erased codewords)
static constexpr int32_t SILENT_SHORT_LENGTH = 40;
static constexpr int32_t SILENT_SHORT_LEAD = 1200;

struct HostileBurst {
    HostileBurst(Buffer<Cf>&& s) : stream(std::move(s)) {}
    Buffer<Cf> stream;
    SearchCandidate candidate;
};

HostileBurst make_hostile_burst(uint8_t callsign_byte, bool with_payload, int32_t length, int32_t mode, uint16_t seq) {
    Header header = header_defaults();
    header.type = with_payload ? TYPE_DATA : TYPE_ACK;
    header.seq = seq;
    header.mode = with_payload ? static_cast<uint8_t>(mode) : static_cast<uint8_t>(NO_PAYLOAD);
    header.rate = 0;
    header.length = with_payload ? static_cast<uint16_t>(length) : static_cast<uint16_t>(0);
    const uint8_t call[6] = {'O', 'E', '3', 'T', 'E', 'C'};
    assert_no_error("callsign", header_set_source(header, Span<const uint8_t>(call, 6)));
    uint8_t packed[HEADER_BYTES];
    assert_no_error("header_pack", header_pack(header, Span<uint8_t>(packed, HEADER_BYTES)));
    packed[3] = callsign_byte;   // header_pack refuses a byte above 0x7F: patch it in and fix the CRC-16 over bytes 0 .. 19
    const uint16_t crc16 = crc16_ccitt(Span<const uint8_t>(packed, HEADER_CRC_BYTES));
    packed[20] = static_cast<uint8_t>(crc16 >> 8);
    packed[21] = static_cast<uint8_t>(crc16 & 0xFF);
    uint8_t info[HEADER_INFO_BITS];
    unpack_bits(Span<const uint8_t>(packed, HEADER_BYTES), Span<uint8_t>(info, HEADER_INFO_BITS));
    CodewordEncoder encoder = assert_ok("CodewordEncoder", CodewordEncoder::create(8 * MAX_CW_BYTES));
    uint8_t header_bits[HEADER_CODED_BITS];
    assert_no_error("header block", encoder.encode_codeword(Span<const uint8_t>(info, HEADER_INFO_BITS), HEADER_MODE_ID, Span<uint8_t>(header_bits, HEADER_CODED_BITS)));
    Buffer<Cf> scratch = assert_ok("scratch", Buffer<Cf>::create(8192));
    Buffer<Cf> base = assert_ok("base symbols", Buffer<Cf>::create(BURST_BASE_SYMBOLS));
    assert_no_error("header segment", header_segment_symbols(Span<const uint8_t>(header_bits, HEADER_CODED_BITS), scratch.slice(0, HEADER_SYMBOLS), base.span()));
    const int32_t sps = PAYLOAD_SPS[0];
    Buffer<Cf> payload = assert_ok("payload symbols", Buffer<Cf>::create(with_payload ? 8192 : 1));
    int32_t n_payload_segment = 0;
    if (with_payload) {
        const PayloadLayout layout = assert_ok("layout", payload_layout(length, mode));
        Buffer<uint8_t> framed = assert_ok("framed bytes", Buffer<uint8_t>::create(length));
        uint32_t s = 4242u;
        ptrdiff_t at = 0;
        for (int32_t i = 0; i < layout.n_codewords; i++) {   // the body of every codeword from a xorshift, then its own CRC-32 (a valid frame of any length)
            for (int32_t j = 0; j < layout.bytes[i] - CRC_BYTES; j++) {
                s ^= s << 13;
                s ^= s >> 17;
                s ^= s << 5;
                framed[at + j] = static_cast<uint8_t>(s);
            }
            crc32_append(framed.slice(at, layout.bytes[i]));
            at += layout.bytes[i];
        }
        Scrambler scrambler = assert_ok("Scrambler", Scrambler::create());
        scrambler.scramble_bytes(seq, framed.span());
        Buffer<uint8_t> bits = assert_ok("payload bits", Buffer<uint8_t>::create(layout.n_coded_bits));
        Buffer<uint8_t> cw_info = assert_ok("codeword info bits", Buffer<uint8_t>::create(8 * MAX_CW_BYTES));
        ptrdiff_t from = 0, to = 0;
        for (int32_t i = 0; i < layout.n_codewords; i++) {
            unpack_bits(framed.slice(from, layout.bytes[i]), cw_info.slice(0, 8 * layout.bytes[i]));
            assert_no_error("codeword", encoder.encode_codeword(cw_info.slice(0, 8 * layout.bytes[i]), mode, bits.slice(to, layout.coded[i])));
            from += layout.bytes[i];
            to += layout.coded[i];
        }
        n_payload_segment = TRAIN_LEN + pilot_block_length(layout.n_data, PILOT_SPACING);
        assert_no_error("payload segment", payload_segment_symbols(bits.const_span(), length, mode, sps, scratch.span(), payload.slice(0, n_payload_segment)));
    }
    Buffer<float> taps_base = assert_ok("base taps", Buffer<float>::create(rrc_tap_count(BASE_SPS, RRC_SPAN)));
    Buffer<float> taps_payload = assert_ok("payload taps", Buffer<float>::create(rrc_tap_count(sps, RRC_SPAN)));
    assert_no_error("base taps", rrc_taps(RRC_ALPHA, BASE_SPS, RRC_SPAN, KAISER_BETA, taps_base.span()));
    assert_no_error("payload taps", rrc_taps(RRC_ALPHA, sps, RRC_SPAN, KAISER_BETA, taps_payload.span()));
    const int32_t n = burst_sample_count(n_payload_segment, sps, RRC_SPAN);
    Buffer<float> ramp = assert_ok("ramp scratch", Buffer<float>::create(RRC_SPAN / 2 * BASE_SPS));
    const int32_t pad = 3000;
    HostileBurst hb(assert_ok("stream", Buffer<Cf>::create(pad + n + pad)));
    assert_no_error("render", render_burst(base.const_span(), payload.const_span().slice(0, n_payload_segment), sps, taps_base.const_span(), taps_payload.const_span(), RRC_SPAN,
                                     burst_render_defaults(), ramp.span(), hb.stream.slice(pad, n)));
    uint32_t s = 777u;
    for (int32_t i = 0; i < hb.stream.size(); i++) {
        float u[2];
        for (int32_t k = 0; k < 2; k++) {
            s ^= s << 13;
            s ^= s >> 17;
            s ^= s << 5;
            u[k] = static_cast<float>(static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0) * 0.004f;
        }
        hb.stream[i] += Cf(u[0], u[1]);
    }
    memset(static_cast<void*>(&hb.candidate), 0, sizeof(hb.candidate));
    hb.candidate.n_cells = 1;
    hb.candidate.cells[0].n0 = pad + burst_preamble_peak(RRC_SPAN);
    return hb;
}

}  // namespace

static TestSuite demodulator_suite("Demodulator", [](Tester& it) {
    it("the stored bursts give the stored start, CFO, header, SINR figures, payload, codeword results, clock estimate, tap counts and equaliser outputs", [] {
        auto doc_or = JsonDocument::parse_file("sim/vectors/stages/bursts.json");
        assert_true("parse sim/vectors/stages/bursts.json", doc_or.has_value());
        const JsonDocument doc = doc_or.release_value();
        auto demod_or = Demodulator::create();
        assert_true("create a Demodulator", demod_or.has_value());
        Demodulator demod = demod_or.release_value();
        demod.set_v3b(false);   // the stored results are those of the Python default (analysis/rx_v1.py EQ_V3B = False)
        demod.set_dc_fit(false);   // and the DC regressor off (analysis/rx_v1.py DC_FIT = False): with RX_DC_FIT_TOL 0 it picks the column on noise on these DC-free bursts (SINR +-0.2 dB, outcomes equal); the regressor is checked by dc_removal.json and the differential checker
        demod.set_diagnostics(true);
        const JsonValue rx = doc.root().get("rx");
        int32_t headers = 0, payloads = 0;
        double worst_hdr_z = 0.0, worst_pay_z = 0.0, worst_sfo = 0.0, worst_start_f = 0.0, worst_cfo = 0.0, worst_sinr = 0.0;
        for (int32_t b = 0; b < rx.count(); b++) {
            const JsonValue e = rx.member_value(b);
            const JsonValue res = e.get("result");
            auto y = read_cf32(String::format("sim/vectors/stages/%s", e.get("file").as_string().chars()).chars());
            expect_true("read the stored burst stream", y.has_value());
            if (y.is_error())
                continue;
            auto r_or = demod.demodulate(y.value().const_span(), 0, candidate_of(e.get("detect")));
            expect_true("demodulate() returns a result", r_or.has_value());
            if (r_or.is_error()) {
                fprintf(stderr, "    %s: %s\n", rx.member_key(b).chars(), r_or.error().message().chars());
                continue;
            }
            const BurstResult r = r_or.release_value();
            expect_true("the header CRC is ok", r.header_ok);
            expect_true("the header is decoded in round 0", r.round == 0);
            expect_equals("burst start", res.get("start").as_int(), r.start);
            expect_near("fractional burst start", res.get("start_f").as_number(), r.start_f, 0.01);
            expect_near("CFO in Hz", res.get("cfo_hz").as_number(), r.cfo_hz, 0.5);
            worst_start_f = std::fmax(worst_start_f, std::fabs(r.start_f - res.get("start_f").as_number()));
            worst_cfo = std::fmax(worst_cfo, std::fabs(r.cfo_hz - res.get("cfo_hz").as_number()));
            expect_true("the header fields equal the stored ones", header_matches(r.header, res.get("header")));
            expect_equals("equaliser taps of the header", e.get("header_stage").get("taps").as_int(), r.header_taps);
            expect_near("header SINR on the training symbols in dB", res.get("sinr_hdr_train_db").as_number(), r.sinr_hdr_train_db, 1e-3);
            expect_near("header SINR in dB", res.get("sinr_hdr_db").as_number(), r.sinr_hdr_db, 1e-3);
            worst_sinr = std::fmax(worst_sinr, std::fabs(r.sinr_hdr_db - res.get("sinr_hdr_db").as_number()));
            auto hz = read_cf32(String::format("sim/vectors/stages/%s", e.get("header_stage").get("z_file").as_string().chars()).chars());
            assert_true("read the stored header symbols", hz.has_value());
            const double hdr_err = relative_rms(demod.header_symbols(), hz.value().const_span());
            expect_true("equalised header symbols are within 2e-4 relative RMS of the stored ones", hdr_err < 2e-4);
            worst_hdr_z = std::fmax(worst_hdr_z, hdr_err);
            headers++;
            const JsonValue ps = e.get("payload_stage");
            if (!ps.is_valid() || ps.type() != JsonType::OBJECT) {
                expect_true("a burst without a payload stage has status HEADER_ONLY", r.status == DemodStatus::HEADER_ONLY);
                expect_true("a burst without a payload stage has no payload", !r.has_payload);
                continue;
            }
            expect_true("a burst with a payload stage has status PAYLOAD_DECODED", r.status == DemodStatus::PAYLOAD_DECODED);
            expect_true("the burst has a payload", r.has_payload);
            expect_true("payload CRC result equals the stored one", r.payload_ok == res.get("pay_ok").as_bool());
            expect_equals("codeword bitmap", res.get("cw_bitmap").as_int(), r.bitmap);
            expect_equals("number of codewords", res.get("cw_ok").count(), r.n_codewords);
            for (int32_t k = 0; k < r.n_codewords; k++)
                expect_equals("codeword result", res.get("cw_ok").at(k).as_bool() ? 1 : 0, r.cw_ok[k]);
            auto want = hex_to_bytes(res.get("payload_hex").as_string());
            assert_true("decode the stored payload hex", want.has_value());
            expect_equals("payload length in bytes", want.value().size(), demod.user().size());
            expect_true("payload bytes equal the stored ones", memcmp(demod.user().data(), want.value().data(), static_cast<size_t>(want.value().size())) == 0);
            expect_near("sample-clock estimate in ppm", ps.get("sfo_ppm").as_number(), r.sfo_ppm, 0.5);
            worst_sfo = std::fmax(worst_sfo, std::fabs(r.sfo_ppm - ps.get("sfo_ppm").as_number()));
            expect_equals("equaliser taps of the payload", ps.get("taps").as_int(), r.payload_taps);
            expect_equals("equaliser half window of the payload", ps.get("half").as_int(), r.payload_half);
            expect_near("payload SINR on the training symbols in dB", ps.get("sinr_train_db").as_number(), r.sinr_pay_train_db, 1e-3);
            expect_near("payload SINR on the pilots in dB", ps.get("sinr_pilot_db").as_number(), r.sinr_pay_pilot_db, 1e-3);
            expect_near("payload SINR in dB", res.get("sinr_pay_db").as_number(), r.sinr_pay_db, 1e-3);
            auto pz = read_cf32(String::format("sim/vectors/stages/%s", ps.get("z_file").as_string().chars()).chars());
            assert_true("read the stored payload symbols", pz.has_value());
            const double pay_err = relative_rms(demod.payload_symbols(), pz.value().const_span());
            expect_true("equalised payload symbols are within 2e-4 relative RMS of the stored ones", pay_err < 2e-4);
            worst_pay_z = std::fmax(worst_pay_z, pay_err);
            expect_true("the burst length in samples is positive", r.burst_samples > 0);
            expect_true("the clock search was skipped (best index -1) exactly when the estimate is 0 ppm", (r.clock_best < 0) == (r.sfo_ppm == 0.0));   // the 40 B burst has fewer than 30 pilots: no search
            payloads++;
        }
        expect_equals("number of stored bursts with a header", 3, headers);
        expect_equals("number of stored bursts with a payload", 2, payloads);
        printf("    stored bursts: %d headers, %d payloads exact; worst start_f %.2g, cfo %.2g Hz, sfo %.2g ppm, sinr_hdr %.2g dB, header z %.2g, payload z %.2g (relative rms)\n", headers,
               payloads, worst_start_f, worst_cfo, worst_sfo, worst_sinr, worst_hdr_z, worst_pay_z);
    });
    it("V3b off and on (task 0091 V): the default is RX_EQ_V3B_DEFAULT; the header stage, the clock estimate and the tap count are bit-identical; both decode the stored bursts to the stored bytes", [] {
        auto doc_or = JsonDocument::parse_file("sim/vectors/stages/bursts.json");
        assert_true("parse sim/vectors/stages/bursts.json", doc_or.has_value());
        const JsonDocument doc = doc_or.release_value();
        const JsonValue rx = doc.root().get("rx");
        Demodulator off = assert_ok("Demodulator off", Demodulator::create());
        Demodulator on = assert_ok("Demodulator on", Demodulator::create());
        expect_true("a new instance has the default setting", off.v3b_enabled() == RX_EQ_V3B_DEFAULT && on.v3b_enabled() == RX_EQ_V3B_DEFAULT);
        off.set_v3b(false);
        on.set_v3b(true);
        expect_true("set_v3b(false)", !off.v3b_enabled());
        expect_true("set_v3b(true)", on.v3b_enabled());
        int32_t payloads = 0;
        for (int32_t b = 0; b < rx.count(); b++) {
            const JsonValue e = rx.member_value(b);
            auto y = read_cf32(String::format("sim/vectors/stages/%s", e.get("file").as_string().chars()).chars());
            assert_true("read the stored burst stream", y.has_value());
            const SearchCandidate cand = candidate_of(e.get("detect"));
            auto r0 = off.demodulate(y.value().const_span(), 0, cand);
            auto r1 = on.demodulate(y.value().const_span(), 0, cand);
            assert_true("both calls give a result", r0.has_value() && r1.has_value());
            expect_true("the same status", r0.value().status == r1.value().status);
            expect_true("the same start, CFO and header SINR (bit-identical)", r0.value().start_f == r1.value().start_f && r0.value().cfo_hz == r1.value().cfo_hz &&
                                                                         r0.value().sinr_hdr_db == r1.value().sinr_hdr_db);
            expect_true("the equalised header symbols are bit-identical", memcmp(off.header_symbols().data(), on.header_symbols().data(), static_cast<size_t>(off.header_symbols().size()) * sizeof(Cf)) == 0);
            if (!r0.value().has_payload)
                continue;
            payloads++;
            expect_true("the same clock estimate and tap counts (bit-identical stages before V3b)", r0.value().sfo_ppm == r1.value().sfo_ppm && r0.value().clock_best == r1.value().clock_best &&
                                                                                          r0.value().payload_taps == r1.value().payload_taps &&
                                                                                          r0.value().sinr_pay_train_db == r1.value().sinr_pay_train_db);
            expect_true("both decode the payload", r0.value().payload_ok && r1.value().payload_ok);
            auto want = hex_to_bytes(e.get("result").get("payload_hex").as_string());
            assert_true("decode the stored payload hex", want.has_value());
            expect_true("V3b off gives the stored bytes", off.user().size() == want.value().size() && memcmp(off.user().data(), want.value().data(), static_cast<size_t>(want.value().size())) == 0);
            expect_true("V3b on gives the stored bytes", on.user().size() == want.value().size() && memcmp(on.user().data(), want.value().data(), static_cast<size_t>(want.value().size())) == 0);
            expect_true("the equalised payload differs from the old chain's (another equaliser)", memcmp(off.payload_symbols().data(), on.payload_symbols().data(), static_cast<size_t>(off.payload_symbols().size()) * sizeof(Cf)) != 0);
            // unit gain: one noise variance for every symbol (the window's estimate), as BurstResult::payload_nv says
            bool constant = true;
            for (ptrdiff_t i = 1; i < on.payload_noise().size(); i++)
                constant = constant && on.payload_noise()[i] == on.payload_noise()[0];
            expect_true("V3b: one noise variance for every payload symbol, equal to payload_nv", constant && on.payload_noise()[0] == static_cast<float>(r1.value().payload_nv));
            expect_true("V3b: the half window is one of the candidates in pilots", r1.value().payload_half >= 1);
        }
        expect_equals("two stored bursts with a payload", 2, payloads);
    });
    it("payload_read_end is the first stream length that decodes a burst: fed up to exactly that end it decodes, one sample less gives PAYLOAD_TRUNCATED (task 0091 V.6)", [] {
        auto doc_or = JsonDocument::parse_file("sim/vectors/stages/bursts.json");
        assert_true("parse sim/vectors/stages/bursts.json", doc_or.has_value());
        const JsonDocument doc = doc_or.release_value();
        const JsonValue rx = doc.root().get("rx");
        int32_t bursts = 0;
        for (int32_t on = 0; on < 2; on++) {   // the read end does not depend on the equaliser: both settings
            Demodulator demod = assert_ok("Demodulator", Demodulator::create());
            demod.set_v3b(on == 1);
            for (int32_t b = 0; b < rx.count(); b++) {
                const JsonValue e = rx.member_value(b);
                const JsonValue ps = e.get("payload_stage");
                if (!ps.is_valid() || ps.type() != JsonType::OBJECT)
                    continue;
                auto y = read_cf32(String::format("sim/vectors/stages/%s", e.get("file").as_string().chars()).chars());
                assert_true("read the stored burst stream", y.has_value());
                const SearchCandidate cand = candidate_of(e.get("detect"));
                auto full = demod.demodulate(y.value().const_span(), 0, cand);
                assert_true("the whole stream gives a result", full.has_value());
                const BurstResult r = full.release_value();
                assert_true("the whole stream decodes", r.status == DemodStatus::PAYLOAD_DECODED);
                // the segment payload_stage reads: from the header, the layout and the rate of the decoded burst
                const PayloadLayout layout = assert_ok("layout", payload_layout(r.header.length, r.header.mode));
                const int32_t sps = PAYLOAD_SPS[r.header.rate];
                const int32_t n = TRAIN_LEN + pilot_block_length(layout.n_data, PILOT_SPACING);
                const double p0 = r.start_f + static_cast<double>(SYNC_HEADER_TOTAL * BASE_SPS);
                const int64_t end = payload_read_end(p0, n, sps);
                expect_equals("payload_read_end is the end of payload_segment", payload_segment(p0, n, sps).hi, end);
                // burst_read_end (the hand-over of the RX chain; burst_samples - header samples at one sample per symbol) gives the same end
                expect_equals("burst_read_end gives the same end", end, burst_read_end(r));
                assert_true("the stream is longer than the read end", end + 1 < y.value().size());
                auto at_end = demod.demodulate(y.value().const_span().slice(0, end), 0, cand);
                assert_true("a stream of exactly the read end gives a result", at_end.has_value());
                expect_true("fed up to exactly payload_read_end the burst decodes", at_end.value().status == DemodStatus::PAYLOAD_DECODED);
                expect_true("... with the same payload CRC result as the whole stream", at_end.value().payload_ok == r.payload_ok);
                expect_true("... and the same codeword results", memcmp(at_end.value().cw_ok, r.cw_ok, sizeof(r.cw_ok)) == 0);
                auto early = demod.demodulate(y.value().const_span().slice(0, end - 1), 0, cand);
                assert_true("a stream one sample short gives a result", early.has_value());
                expect_true("one sample before payload_read_end the status is PAYLOAD_TRUNCATED", early.value().status == DemodStatus::PAYLOAD_TRUNCATED);
                bursts++;
            }
        }
        expect_equals("two stored bursts with a payload, both settings", 4, bursts);
    });
    it("the statuses header only, no header, header failed, truncated payload and payload too long are reported, and a repeated call after a move gives the same result", [] {
        auto doc_or = JsonDocument::parse_file("sim/vectors/stages/bursts.json");
        assert_true("parse sim/vectors/stages/bursts.json", doc_or.has_value());
        const JsonDocument doc = doc_or.release_value();
        const JsonValue rx = doc.root().get("rx");
        const JsonValue ack = rx.get("ack_cfo3k");
        const JsonValue data = rx.get("d16qam56_300B_cfo-4k2_sfo35");
        auto y_ack = read_cf32(String::format("sim/vectors/stages/%s", ack.get("file").as_string().chars()).chars());
        auto y_data = read_cf32(String::format("sim/vectors/stages/%s", data.get("file").as_string().chars()).chars());
        assert_true("read the stored ACK and data burst streams", y_ack.has_value() && y_data.has_value());
        auto demod_or = Demodulator::create();
        assert_true("create a Demodulator", demod_or.has_value());
        Demodulator demod = demod_or.release_value();
        const SearchCandidate cand_ack = candidate_of(ack.get("detect"));
        const SearchCandidate cand_data = candidate_of(data.get("detect"));

        // header only
        auto r1 = demod.demodulate(y_ack.value().const_span(), 0, cand_ack);
        assert_true("demodulate() of the ACK burst returns a result", r1.has_value());
        expect_true("an ACK burst has status HEADER_ONLY", r1.value().status == DemodStatus::HEADER_ONLY);
        expect_equals("rounds run for the ACK burst", 1, r1.value().rounds_run);
        expect_equals("burst length of the ACK in samples", 260 * 32, r1.value().burst_samples);
        expect_true("an ACK burst has no payload SINR", std::isnan(r1.value().sinr_pay_db));

        // repeatability: the same call twice gives the same result; a move of the object keeps its state
        auto r2 = demod.demodulate(y_data.value().const_span(), 0, cand_data);
        assert_true("demodulate() of the data burst returns a result", r2.has_value());
        Demodulator moved = std::move(demod);
        auto r3 = moved.demodulate(y_data.value().const_span(), 0, cand_data);
        assert_true("demodulate() after the move returns a result", r2.has_value() && r3.has_value());
        expect_true("the data burst payload CRC is ok", r2.value().payload_ok);
        expect_true("the clock estimate is the same after the move", r2.value().sfo_ppm == r3.value().sfo_ppm);
        expect_true("the payload SINR is the same after the move", r2.value().sinr_pay_db == r3.value().sinr_pay_db);
        expect_true("the fractional start is the same after the move", r2.value().start_f == r3.value().start_f);
        expect_true("the codeword results are the same after the move", memcmp(r2.value().cw_ok, r3.value().cw_ok, sizeof(r2.value().cw_ok)) == 0);

        // truncated: the recording ends inside the payload (the header segment is complete)
        const ptrdiff_t cut = cand_data.cells[0].n0 + 8320 + 1400;
        auto r4 = moved.demodulate(y_data.value().const_span().slice(0, cut), 0, cand_data);
        assert_true("demodulate() of the truncated stream returns a result", r4.has_value());
        expect_true("a stream that ends inside the payload has status PAYLOAD_TRUNCATED", r4.value().status == DemodStatus::PAYLOAD_TRUNCATED);
        expect_true("the header of the truncated burst is ok", r4.value().header_ok);
        expect_true("the payload of the truncated burst is not ok", r4.value().payload_ok == false);

        // header window outside the stream: no header stage at all
        auto r5 = moved.demodulate(y_data.value().const_span().slice(0, cand_data.cells[0].n0 + 2000), 0, cand_data);
        assert_true("demodulate() with the header window outside the stream returns a result", r5.has_value());
        expect_true("a header window outside the stream has status NO_HEADER", r5.value().status == DemodStatus::NO_HEADER);
        expect_equals("no round runs when the header window is outside the stream", 0, r5.value().rounds_run);

        // noise only at a candidate: the header stage runs for every cell, the CRC fails
        const int32_t n_noise = 30000;
        Buffer<Cf> noise = assert_ok("Buffer of 30000 noise samples", Buffer<Cf>::create(n_noise));
        uint32_t s = 12345u;
        for (int32_t i = 0; i < n_noise; i++) {
            double u[2];
            for (int32_t k = 0; k < 2; k++) {
                s ^= s << 13;
                s ^= s >> 17;
                s ^= s << 5;
                u[k] = static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0;
            }
            noise[i] = Cf(static_cast<float>(u[0]), static_cast<float>(u[1]));
        }
        SearchCandidate cand_noise;
        memset(static_cast<void*>(&cand_noise), 0, sizeof(cand_noise));
        cand_noise.n_cells = 3;
        for (int32_t i = 0; i < 3; i++) {
            cand_noise.cells[i].n0 = 4000 + 32 * i;
            cand_noise.cells[i].cfo_hz = 1000.0 * i;
        }
        auto r6 = moved.demodulate(noise.const_span(), 0, cand_noise);
        assert_true("demodulate() of noise returns a result", r6.has_value());
        expect_true("noise at a candidate has status HEADER_FAILED", r6.value().status == DemodStatus::HEADER_FAILED);
        expect_equals("one round runs for each of the 3 cells", 3, r6.value().rounds_run);
        expect_true("the header CRC fails on noise", !r6.value().header_ok);
        // a candidate without cells
        cand_noise.n_cells = 0;
        auto r7 = moved.demodulate(noise.const_span(), 0, cand_noise);
        assert_true("demodulate() with a candidate without cells returns a result", r7.has_value());
        expect_true("a candidate without cells has status NO_HEADER", r7.value().status == DemodStatus::NO_HEADER);

        // an instance too small for the payload of the 300 B burst: the header is decoded, the payload is reported as too long
        auto small_or = Demodulator::create(6000);
        assert_true("create a Demodulator for 6000 payload samples", small_or.has_value());
        Demodulator small = small_or.release_value();
        auto r8 = small.demodulate(y_data.value().const_span(), 0, cand_data);
        assert_true("demodulate() on the small instance returns a result", r8.has_value());
        expect_true("a payload longer than the instance has status PAYLOAD_TOO_LONG", r8.value().status == DemodStatus::PAYLOAD_TOO_LONG);
        expect_true("the header is still decoded on the small instance", r8.value().header_ok);
        expect_true("an instance for 100 payload samples cannot be created", !Demodulator::create(100).has_value());
    });
    it("a header with a callsign byte above 0x7F or a payload length that no user size gives is demodulated without an error (audit F1 / F2)", [] {
        Demodulator demod = assert_ok("Demodulator", Demodulator::create());
        // F2: an ACK burst whose callsign has a byte above 0x7F under a valid CRC-16 (header_pack refuses it, so the re-encoding of the SINR must not use it)
        const HostileBurst ack = make_hostile_burst(0xC3, false, 0, 0, 7);
        const BurstResult r1 = assert_ok("demodulate() of the burst with a callsign byte above 0x7F", demod.demodulate(ack.stream.const_span(), 0, ack.candidate));
        expect_true("the header is decoded with its CRC", r1.header_ok && r1.header.source.bytes[2] == 0xC3);
        expect_true("a header-only burst has the status HEADER_ONLY", r1.status == DemodStatus::HEADER_ONLY);
        expect_true("the header SINR is finite", std::isfinite(r1.sinr_hdr_db));
        // F1: the length 501 is not payload_length(n) of any user size (user_length(501) = 493, payload_length(493) = 497); two codewords, both CRC-32 right
        const int32_t length = 501;
        expect_true("the length 501 is not the payload length of its user length", assert_ok("payload_length", payload_length(assert_ok("user_length", user_length(length)))) != length);
        const HostileBurst data = make_hostile_burst('O', true, length, 0, 9);
        const BurstResult r2 = assert_ok("demodulate() of the burst with the length 501", demod.demodulate(data.stream.const_span(), 0, data.candidate));
        expect_true("the header of the length 501 is decoded", r2.header_ok && r2.header.length == length);
        expect_true("the payload of the length 501 is decoded with every codeword CRC right", r2.status == DemodStatus::PAYLOAD_DECODED && r2.payload_ok);
        expect_equals("user bytes of the length 501", length - 2 * CRC_BYTES, r2.user_bytes);
        expect_true("the payload SINR is finite", std::isfinite(r2.sinr_pay_db));
        // both at once: a callsign byte above 0x7F and the length 501
        const HostileBurst both = make_hostile_burst(0xFF, true, length, 0, 11);
        const BurstResult r3 = assert_ok("demodulate() of the burst with both", demod.demodulate(both.stream.const_span(), 0, both.candidate));
        expect_true("both together are decoded", r3.status == DemodStatus::PAYLOAD_DECODED && r3.payload_ok && std::isfinite(r3.sinr_hdr_db) && std::isfinite(r3.sinr_pay_db));
    });
    it("every demodulator status has its name and the success flag of the design", [] {
        // task 0089 A.3: one value per cause; the numbers are modem_server's status byte (values 0-6 unchanged)
        const DemodStatus all[] = {DemodStatus::NO_HEADER, DemodStatus::HEADER_FAILED, DemodStatus::HEADER_ONLY, DemodStatus::PAYLOAD_TRUNCATED, DemodStatus::PAYLOAD_TOO_LONG,
                                   DemodStatus::PAYLOAD_BAD_FIELDS, DemodStatus::PAYLOAD_DECODED, DemodStatus::HEADER_EQ_NOT_TRAINABLE, DemodStatus::HEADER_POSITIONS_OUTSIDE,
                                   DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE, DemodStatus::PAYLOAD_CLOCK_NOT_ESTIMABLE, DemodStatus::PAYLOAD_POSITIONS_OUTSIDE};
        const char* const names[] = {"NO_HEADER", "HEADER_FAILED", "HEADER_ONLY", "PAYLOAD_TRUNCATED", "PAYLOAD_TOO_LONG", "PAYLOAD_BAD_FIELDS", "PAYLOAD_DECODED",
                                     "HEADER_EQ_NOT_TRAINABLE", "HEADER_POSITIONS_OUTSIDE", "PAYLOAD_EQ_NOT_TRAINABLE", "PAYLOAD_CLOCK_NOT_ESTIMABLE", "PAYLOAD_POSITIONS_OUTSIDE"};
        const bool success[] = {false, false, true, false, false, false, true, false, false, false, false, false};
        for (int32_t i = 0; i < 12; i++) {
            expect_equals("the number of the status (modem_server's status byte)", i, static_cast<int32_t>(all[i]));
            expect_true(std::string("the name of the status ") + names[i], strcmp(names[i], status_name(all[i])) == 0);
            expect_true(std::string("the success flag of the status ") + names[i], status_succeeded(all[i]) == success[i]);
        }
        assert_aborts("status_name of a value outside the enum", "status_name: value outside the enum", [] { (void)status_name(static_cast<DemodStatus>(12)); });
    });
    // Task 0089 A.3: the reachable causes through demodulate(). The two positions causes (Q-g) are not reachable from the burst geometry (the header segment and
    // the payload segment carry RX_PAD on each side); their checks are tested at eq_positions_inside (equalizer.test.cpp) and ClockGrid::positions_inside (below).
    it("a silent stream gives HEADER_EQ_NOT_TRAINABLE counted in every round, a silent payload with a clock search PAYLOAD_CLOCK_NOT_ESTIMABLE and one without PAYLOAD_EQ_NOT_TRAINABLE", [] {
        auto doc_or = JsonDocument::parse_file("sim/vectors/stages/bursts.json");
        assert_true("parse sim/vectors/stages/bursts.json", doc_or.has_value());
        const JsonDocument doc = doc_or.release_value();
        const JsonValue data = doc.root().get("rx").get("d16qam56_300B_cfo-4k2_sfo35");
        auto y_data = read_cf32(String::format("sim/vectors/stages/%s", data.get("file").as_string().chars()).chars());
        assert_true("read the stored data burst stream", y_data.has_value());
        Demodulator demod = assert_ok("Demodulator", Demodulator::create());
        const SearchCandidate cand = candidate_of(data.get("detect"));
        // silence at the candidate: every round's header stage runs into a zero centre-tap gain
        const int32_t n = 30000;
        Buffer<Cf> silence = assert_ok("Buffer of silent samples", Buffer<Cf>::create(n));
        for (int32_t i = 0; i < n; i++)
            silence[i] = Cf(0.0f, 0.0f);
        SearchCandidate quiet;
        memset(static_cast<void*>(&quiet), 0, sizeof(quiet));
        quiet.n_cells = 3;
        for (int32_t i = 0; i < 3; i++) {
            quiet.cells[i].n0 = 4000 + 32 * i;
            quiet.cells[i].cfo_hz = 1000.0 * i;
        }
        const BurstResult r1 = assert_ok("demodulate() of silence", demod.demodulate(silence.const_span(), 0, quiet));
        expect_true("silence has the status HEADER_EQ_NOT_TRAINABLE", r1.status == DemodStatus::HEADER_EQ_NOT_TRAINABLE && !r1.succeeded());
        expect_equals("every round's equaliser is not trainable", 3, r1.rounds_eq_not_trainable);
        expect_equals("no round's positions are outside", 0, r1.rounds_positions_outside);
        expect_equals("no round counts as run", 0, r1.rounds_run);
        // the data burst cut 2000 samples before the nominal start of the payload (n0 + 8320; the stored candidate position lies early in the preamble, found by a sweep:
        // cuts between 800 and 3200 samples earlier leave an accepted header and a silent training sequence) and replaced by silence
        Buffer<Cf> cut = assert_ok("Buffer of the burst stream", Buffer<Cf>::create(y_data.value().size()));
        for (ptrdiff_t i = 0; i < cut.size(); i++)
            cut[i] = i < cand.cells[0].n0 + 8320 - 2000 ? y_data.value()[i] : Cf(0.0f, 0.0f);
        const BurstResult r2 = assert_ok("demodulate() with a silent payload", demod.demodulate(cut.const_span(), 0, cand));
        expect_equals("the header stages train", 0, r2.rounds_eq_not_trainable + r2.rounds_positions_outside);
        expect_true("the header is accepted", r2.header_ok);
        expect_true("the silent payload of 300 bytes (clock grid searched) has the status PAYLOAD_CLOCK_NOT_ESTIMABLE",
                    r2.status == DemodStatus::PAYLOAD_CLOCK_NOT_ESTIMABLE && !r2.succeeded());
        expect_true("the header data stay in the result", r2.has_payload && r2.n_codewords >= 1 && r2.header.length > 0);
        expect_equals("no codeword is counted as erased", 0, r2.n_erased);
        // a payload below RX_SFO_MIN_PILOTS pilots (no clock search): silence from shortly before the payload's training sequence on; the equaliser
        // training of the payload stage has nothing to fit
        HostileBurst short_burst = make_hostile_burst('A', true, SILENT_SHORT_LENGTH, 0, 3);
        const int64_t silent_from = short_burst.candidate.cells[0].n0 + static_cast<int64_t>(SYNC_HEADER_TOTAL) * BASE_SPS - SILENT_SHORT_LEAD;
        for (ptrdiff_t i = silent_from; i < short_burst.stream.size(); i++)
            short_burst.stream[i] = Cf(0.0f, 0.0f);
        const BurstResult r3 = assert_ok("demodulate() of a short burst with a silent payload", demod.demodulate(short_burst.stream.const_span(), 0, short_burst.candidate));
        expect_true("the header of the short burst is accepted", r3.header_ok);
        expect_true("the short silent payload has the status PAYLOAD_EQ_NOT_TRAINABLE", r3.status == DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE && !r3.succeeded());
        expect_equals("no codeword of the short burst is counted as erased", 0, r3.n_erased);
    });
    // Task 0086 A1 / task 0087 A.2 (Q-c, Q-d, Q-g of review package 0085 section 2.5): Q-g stays a status (the tests below and in equalizer.test.cpp); Q-c and
    // Q-d are `fatal` since task 0087 A.2 (impossible by construction, style guide 4.6 reading B1): no arithmetic of demodulate() reaches them, so the tests
    // call the checks themselves (require_*) for the aborts and run through every mode, rate and length for the bounds.
    // Q-g is tested at ClockGrid::positions_inside (the clock grid) and eq_positions_inside (header and payload stage, equalizer.test.cpp).
    it("Q-c: the pilot count of every mode and length is block - n_data and below the pilots of the default instance's bound; the checks abort with their text", [] {
        // the default instance's bound as demodulate() derives it (frame_bounds: the block of payload length 8000 over all modes, capped by the default samples)
        int32_t frame_pilots = 0;
        for (int32_t mode = 0; mode < N_MODES; mode++) {
            const PayloadLayout lay = assert_ok("payload_layout of length 8000", payload_layout(8000, mode));
            const int32_t pilots = pilot_block_length(lay.n_data, PILOT_SPACING) - lay.n_data;
            if (pilots > frame_pilots)
                frame_pilots = pilots;
        }
        int32_t cases = 0, most = 0;
        for (int32_t mode = 0; mode < N_MODES; mode++) {
            for (int32_t length = 1; length <= 8000; length++) {
                auto layout = payload_layout(length, mode);
                if (layout.is_error())
                    continue;
                const int32_t n_data = layout.value().n_data;
                const int32_t block = pilot_block_length(n_data, PILOT_SPACING);
                int32_t npil = 0;
                for (int32_t i = 0; i < block; i++)
                    npil += is_pilot_position(i, n_data, PILOT_SPACING) ? 1 : 0;
                cases++;
                most = npil > most ? npil : most;
                if (npil != block - n_data || npil > frame_pilots || npil > block / (PILOT_SPACING - 1) + 3)   // the last: the bound of a smaller instance (cap_pilots)
                    expect_true("mode " + std::to_string(mode) + " length " + std::to_string(length) + ": pilot count " + std::to_string(npil), false);
            }
        }
        expect_true("some layouts were run", cases > 1000);
        expect_equals("the largest pilot count is the bound of length 8000", frame_pilots, most);
        printf("    Q-c: %d (mode, length) layouts, pilot count = block - n_data in each, at most %d against the instance bound %d\n", cases, most, frame_pilots);
        require_pilot_room(99, 100);   // room for entry 99 of 100: no abort
        require_pilot_count(120, 100, 20);
        assert_aborts("room for no further pilot", "more pilot positions than the instance holds", [] { require_pilot_room(100, 100); });
        assert_aborts("an empty pilot list", "more pilot positions than the instance holds", [] { require_pilot_room(0, 0); });
        assert_aborts("one pilot too many", "pilot count differs from block - n_data", [] { require_pilot_count(120, 100, 21); });
        assert_aborts("one pilot too few", "pilot count differs from block - n_data", [] { require_pilot_count(120, 100, 19); });
    });
    it("Q-d: every mode, rate and length with fewer than RX_SFO_MIN_PILOTS pilots has a payload segment inside the short buffer; the check aborts with its text", [] {
        int32_t cases = 0, short_bursts = 0, worst_samples = 0, worst_mode = -1, worst_length = 0, worst_rate = -1;
        for (int32_t mode = 0; mode < N_MODES; mode++) {
            for (int32_t length = 1; length <= 8000; length++) {
                auto layout = payload_layout(length, mode);
                if (layout.is_error())
                    continue;
                const int32_t n_data = layout.value().n_data;
                const int32_t block = pilot_block_length(n_data, PILOT_SPACING);
                const int32_t npil = block - n_data;
                for (int32_t rate = 0; rate < static_cast<int32_t>(PAYLOAD_SPS_COUNT); rate++) {
                    cases++;
                    if (npil >= RX_SFO_MIN_PILOTS)
                        continue;
                    short_bursts++;
                    const int32_t n = TRAIN_LEN + block, sps = PAYLOAD_SPS[rate];
                    // the segment length depends on the fractional part of the start: the worst start is where the fractions of p0 and of the burst length
                    // add up to one; sweep the fraction in steps of 1/64 and add that worst start
                    const double x = static_cast<double>(n * sps) * (1.0 + 1e-4);
                    int32_t longest = 0;
                    for (int32_t step = 0; step <= 65; step++) {
                        const double p0 = step < 65 ? 1000.0 + step / 64.0 : 1001.0 - (x - std::floor(x)) + 1e-6;
                        const PayloadSegment seg = payload_segment(p0, n, sps);
                        const int32_t samples = static_cast<int32_t>(seg.hi - seg.lo);
                        longest = samples > longest ? samples : longest;
                    }
                    if (longest > worst_samples) {
                        worst_samples = longest;
                        worst_mode = mode;
                        worst_length = length;
                        worst_rate = rate;
                    }
                    if (longest > DEMOD_SHORT_SAMPLES)
                        expect_true("mode " + std::to_string(mode) + " rate " + std::to_string(rate) + " length " + std::to_string(length) + ": " + std::to_string(longest) + " samples", false);
                }
            }
        }
        expect_true("some short bursts were run", short_bursts > 100);
        expect_true("the worst segment fits the short buffer", worst_samples <= DEMOD_SHORT_SAMPLES);
        expect_true("... with a margin of at least 1000 samples", DEMOD_SHORT_SAMPLES - worst_samples >= 1000);
        printf("    Q-d: %d (mode, length, rate) cases, %d of them with fewer than %d pilots: the longest payload segment is %d samples (mode %d, length %d, rate %d) against DEMOD_SHORT_SAMPLES = %d, margin %d samples\n",
               cases, short_bursts, RX_SFO_MIN_PILOTS, worst_samples, worst_mode, worst_length, worst_rate, DEMOD_SHORT_SAMPLES, DEMOD_SHORT_SAMPLES - worst_samples);
        require_short_segment(RX_SFO_MIN_PILOTS - 1, DEMOD_SHORT_SAMPLES);   // at the limit: no abort
        require_short_segment(RX_SFO_MIN_PILOTS, 10 * DEMOD_SHORT_SAMPLES);   // not a short burst: its stream goes into the clock grid
        assert_aborts("one sample above the short buffer", "short-burst segment above the short buffer", [] { require_short_segment(RX_SFO_MIN_PILOTS - 1, DEMOD_SHORT_SAMPLES + 1); });
    });
    it("ClockGrid::positions_inside is false exactly when finish() would refuse a regressor position, and true for a skipped burst (Q-g, clock grid)", [] {
        // 40 pilots, spacing 16 (geometry only: the stream is silent, so a complete grid is NOT_ESTIMABLE, never an Error)
        const int32_t npil = 40, sps = 8;
        int32_t pilots[npil];
        for (int32_t i = 0; i < npil; i++)
            pilots[i] = 16 * i + 15;
        const ClockGridBurst burst{700.25, sps, 4, 2, Span<const int32_t>(pilots, npil)};
        const int32_t capacity = 8000;
        Buffer<Cf> zeros = assert_ok("Buffer of silent samples", Buffer<Cf>::create(capacity));
        for (int32_t i = 0; i < capacity; i++)
            zeros[i] = Cf(0.0f, 0.0f);
        ClockGrid grid = assert_ok("ClockGrid", ClockGrid::create(capacity, npil));
        expect_true("before begin() there are no positions inside", !grid.positions_inside());
        // the shortest stream that holds every position: the last pilot row at +RX_SFO_RANGE_PPM plus the tap reach and the 2 samples of the interpolation
        int32_t shortest = -1;
        for (int32_t n = 5600; n <= capacity && shortest < 0; n++) {
            assert_true("begin()", grid.begin(burst).has_value());
            assert_true("advance()", grid.advance(zeros.slice(0, n)).has_value());
            if (grid.positions_inside())
                shortest = n;
        }
        assert_true("a stream inside the capacity holds every position, and 5600 samples do not", shortest > 5600);
        assert_true("begin()", grid.begin(burst).has_value());
        assert_true("advance()", grid.advance(zeros.slice(0, shortest - 1)).has_value());
        expect_true("one sample shorter: positions_inside is false", !grid.positions_inside());
        expect_true("... and finish() refuses a regressor position (the Error the demodulator now avoids)", grid.finish().is_error());
        assert_true("begin()", grid.begin(burst).has_value());
        assert_true("advance()", grid.advance(zeros.slice(0, shortest)).has_value());
        expect_true("the shortest stream: positions_inside is true", grid.positions_inside());
        auto done = grid.finish();
        expect_true("... and finish() has no Error (a silent stream is NOT_ESTIMABLE)", done.has_value() && done.value().status == ClockGridStatus::NOT_ESTIMABLE);
        // p0 before the stream start: the first row is outside at any length
        const ClockGridBurst early{2.0, sps, 4, 2, Span<const int32_t>(pilots, npil)};
        assert_true("begin() with p0 = 2", grid.begin(early).has_value());
        assert_true("advance()", grid.advance(zeros.span()).has_value());
        expect_true("taps before sample 1: positions_inside is false", !grid.positions_inside());
        expect_true("... and finish() refuses a regressor position", grid.finish().is_error());
        // a skipped burst (fewer than RX_SFO_MIN_PILOTS pilots) has no grid
        const ClockGridBurst few{700.25, sps, 4, 2, Span<const int32_t>(pilots, RX_SFO_MIN_PILOTS - 1)};
        assert_true("begin() with few pilots", grid.begin(few).has_value());
        assert_true("advance()", grid.advance(zeros.slice(0, 10)).has_value());
        expect_true("a skipped burst: positions_inside is true", grid.positions_inside());
    });
    it("an instance with the default payload size needs less than 20 MB", [] {
        auto demod = Demodulator::create();
        assert_true("create a Demodulator", demod.has_value());
        printf("    memory of create(%d samples): %.2f MB (arena + ClockGrid store + tracker estimate)\n", DEMOD_DEFAULT_PAYLOAD_SAMPLES,
               static_cast<double>(demod.value().memory_bytes()) / 1e6);
        // task 0091 V: 16 MB before V3b (10.9 MB measured); V3b adds 7.8 MB for 5662 pilots (prefix sums 4.9 MB, taps 1.6, rows 0.8 + 0.4): the bound is 20 MB
        expect_true("memory of the instance is below 20 MB", demod.value().memory_bytes() < 20 * 1000 * 1000);
    });
#ifdef MODULE_STAGE_TIMING
    it("stage timers with a clock leave the results unchanged, their exclusive entries add up to the call time and the stages the bursts ran were entered", [] {
        // Stage timers (task 0076 item 3): with a clock installed the results are the same as without, the exclusive entries add up to the call, and the stages
        // the burst has run were entered.
        auto doc_or = JsonDocument::parse_file("sim/vectors/stages/bursts.json");
        assert_true("parse sim/vectors/stages/bursts.json", doc_or.has_value());
        const JsonDocument doc = doc_or.release_value();
        auto demod_or = Demodulator::create();
        assert_true("create a Demodulator", demod_or.has_value());
        Demodulator demod = demod_or.release_value();
        Demodulator reference = assert_ok("reference Demodulator without timers", Demodulator::create());
        expect_true("no clock is installed before set_clock()", !demod.stage_timers().has_clock());
        demod.stage_timers().set_clock(fake_clock);
        demod.stage_timers().reset();
        const JsonValue rx = doc.root().get("rx");
        int32_t calls = 0, payloads = 0;
        for (int32_t b = 0; b < rx.count(); b++) {
            const JsonValue e = rx.member_value(b);
            auto y = read_cf32(String::format("sim/vectors/stages/%s", e.get("file").as_string().chars()).chars());
            expect_true("read the stored burst stream", y.has_value());
            if (y.is_error())
                continue;
            auto timed = demod.demodulate(y.value().const_span(), 0, candidate_of(e.get("detect")));
            auto plain = reference.demodulate(y.value().const_span(), 0, candidate_of(e.get("detect")));
            expect_true("demodulate() with timers returns a result", timed.has_value());
            expect_true("demodulate() without timers returns a result", plain.has_value());
            if (timed.is_error() || plain.is_error())
                continue;
            calls++;
            expect_true("the status is the same with timers", timed.value().status == plain.value().status);
            expect_true("the clock estimate is the same with timers", timed.value().sfo_ppm == plain.value().sfo_ppm);
            expect_true("the header SINR is the same with timers", timed.value().sinr_hdr_db == plain.value().sinr_hdr_db || (std::isnan(timed.value().sinr_hdr_db) && std::isnan(plain.value().sinr_hdr_db)));
            expect_true("the codeword bitmap is the same with timers", timed.value().bitmap == plain.value().bitmap);
            expect_true("the payload result is the same with timers", timed.value().payload_ok == plain.value().payload_ok);
            expect_true("the payload length is the same with timers", demod.user().size() == reference.user().size());
            if (timed.value().status == DemodStatus::PAYLOAD_DECODED)
                payloads++;
        }
        const StageTimers& t = demod.stage_timers();
        expect_equals("calls timed", calls, t.calls());
        expect_equals("sum of the stage times equals the call time", t.call_ns(), t.sum_ns());
        expect_true("the call time is positive", t.call_ns() > 0);
        expect_equals("no stage-stack overflow", 0, t.overflow());
        expect_equals("header front end entered once per call", calls, t.entries(StageId::HDR_FRONT));
        expect_equals("header decode entered once per call", calls, t.entries(StageId::HDR_DECODE));
        expect_equals("SINR entered once per header and once per payload that passed the CRC", calls + payloads, t.entries(StageId::SINR));   // one for the header, one for a payload that passed the CRC
        expect_equals("payload decode entered once per payload", payloads, t.entries(StageId::PAY_DECODE));
        expect_equals("payload equaliser rows entered twice per payload", 2 * payloads, t.entries(StageId::PAY_EQ_ROWS));
        expect_equals("grid rest entered once per payload", payloads, t.entries(StageId::GRID_REST));
        expect_true("the tracking FFT was entered", t.entries(StageId::TRK_FFT) > 0);   // the header tracking already runs the ramp search
        expect_true("the refinement was entered at least once per call", t.entries(StageId::REFINE) >= static_cast<uint64_t>(calls));
        // the burst with enough pilots runs the grid: 13 points, each with a regressor, training and tracking pass
        expect_true("grid regressor passes come in multiples of the 13 grid points", t.entries(StageId::GRID_REG) % 13 == 0);
        expect_equals("grid tracking passes equal the grid regressor passes", t.entries(StageId::GRID_REG), t.entries(StageId::GRID_TRACK));
        printf("    stage timers: %d calls, %d payloads, fake-clock sum %llu ns equals the calls\n", calls, payloads, static_cast<unsigned long long>(t.sum_ns()));
    });
#endif
});
