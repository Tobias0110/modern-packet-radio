// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "rx_decode" of cpp/tests/vectors/rx_decode.json (tools/gen_cpp_rx_decode_vectors.py, task 0075 item 3b): soft demapper, quantiser, payload and
// header decode chain against the Python INTEGER path, plus the stored real bursts of sim/vectors/stages/bursts.json (header and payload symbols of the
// receiver, read as they are). Test code only; called by vectors.test.cpp (suite Vectors). Ties: cpp/tools/tie_rule.h, kinds quant_half_edge / quant_clip_edge / llr_sign.
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>

#include "../tools/tie_rule.h"
#include "base/buffer.h"
#include "fec/interleaver.h"
#include "fec/puncture.h"
#include "fec/viterbi.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "rx/header_decode.h"
#include "rx/payload_decode.h"
#include "rx_vectors.h"
#include "test_framework.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::HeaderDecoder;
using modem::PayloadDecoder;
using modem::Span;
typedef std::complex<float> Cf;

namespace {

struct DecodeStats {
    modem_tool::QuantiserTies ties;
    int64_t codeword_cases = 0, entries = 0, q_mismatches = 0, cases_with_q_mismatch = 0, knock_on_bit_differences = 0;
    int64_t payload_cases = 0, payload_codewords = 0, payload_crc_ok = 0, header_cases = 0, header_ok = 0, rounds_groups = 0;
    double worst_llr_vs_bound = 0.0, worst_llr_vs_mean = 0.0, worst_scale = 0.0;
    int64_t real_headers = 0, real_payloads = 0;
};

Buffer<uint8_t> hex_buffer(const JsonValue& v) {
    return assert_ok("hex string of the vector file", hex_to_bytes(v.as_string()));
}

// directory part of `path` with a trailing slash
String directory_of(const char* path) {
    const char* slash = strrchr(path, '/');
    const int32_t n = slash == nullptr ? 0 : static_cast<int32_t>(slash - path + 1);
    return String::format("%.*s", n, path);
}

bool bit_in_bytes(const Buffer<uint8_t>& packed, int32_t i) { return ((packed[i / 8] >> (7 - i % 8)) & 1) != 0; }

// float32 resolution of the demapper's LLR of symbol s (the bound of demap.test.cpp) plus the rounding of the stored float32 Python LLR
double llr_bound(Cf y, float nv, double llr_py) { return 4e-7 * 2.0 * (static_cast<double>(std::abs(y)) + 2.0) / static_cast<double>(nv) + 1.3e-7 * std::fabs(llr_py); }

void check_codeword_case(const JsonValue& c, const Buffer<Cf>& y_all, const Buffer<float>& nv_all, const Buffer<float>& llr_all, PayloadDecoder& decoder,
                         modem::Interleaver& interleaver, modem::ViterbiDecoder& viterbi, DecodeStats& st, const char* path) {
    const String name = c.get("name").as_string();
    const int32_t mode = static_cast<int32_t>(c.get("mode").as_int());
    const int32_t k = static_cast<int32_t>(c.get("k").as_int());
    const int32_t n_sym = static_cast<int32_t>(c.get("n_sym").as_int());
    const int32_t n_tx = static_cast<int32_t>(c.get("n_tx").as_int());
    const int32_t bps = MODE_BITS_PER_SYMBOL[mode];
    const Span<const Cf> y = y_all.const_span().slice(c.get("y_off").as_int(), n_sym);
    float scalar_nv = 0.0f;
    Span<const float> nv;
    if (c.get("nv_off").type() == JsonType::NULL_VALUE) {
        scalar_nv = static_cast<float>(c.get("nv").as_number());
        nv = Span<const float>(&scalar_nv, 1);
    } else {
        nv = nv_all.const_span().slice(c.get("nv_off").as_int(), n_sym);
    }
    const Span<const float> llr_py = llr_all.const_span().slice(c.get("llr_off").as_int(), n_tx);
    const Buffer<uint8_t> q_py = hex_buffer(c.get("q_hex"));
    const Buffer<uint8_t> bits_py = hex_buffer(c.get("bits_hex"));
    const double scale_py = c.get("scale").as_number();
    assert_equals("one stored q byte per coded bit", n_tx, q_py.size());

    Buffer<float> llr = assert_ok("Buffer for the LLRs", Buffer<float>::create(n_tx));
    Buffer<int8_t> q = assert_ok("Buffer for the quantised values", Buffer<int8_t>::create(n_tx));
    Buffer<uint8_t> bits = assert_ok("Buffer for the decoded bits", Buffer<uint8_t>::create(k));
    modem::CodewordTrace trace{llr.span(), q.span(), 0.0};
    const modem::CodewordDecode decoded_cw = assert_ok(std::string("decode_codeword of case ") + name.chars(), decoder.decode_codeword(y, nv, mode, bits.span(), &trace));
    assert_true("the codeword of the vector is not erased", decoded_cw.succeeded());
    const double scale_cpp = decoded_cw.scale;
    st.codeword_cases++;
    const double scale_rel = std::fabs(scale_cpp - scale_py) / scale_py;
    st.worst_scale = std::fmax(st.worst_scale, scale_rel);
    expect_near("relative difference of the scale to the Python scale", 0.0, scale_rel, 1e-5);

    // LLRs against the Python LLRs: float32 bound of the demapper per symbol; a sign flip inside the bound is the llr_sign tie
    double mean_abs = 0.0;
    for (int32_t i = 0; i < n_tx; i++)
        mean_abs += std::fabs(static_cast<double>(llr_py[i]));
    mean_abs /= n_tx;
    for (int32_t i = 0; i < n_tx; i++) {
        const int32_t s = i / bps;
        const double bound = llr_bound(y[s], nv.size() == 1 ? nv[0] : nv[s], llr_py[i]);
        const double diff = std::fabs(static_cast<double>(llr[i]) - llr_py[i]);
        st.worst_llr_vs_bound = std::fmax(st.worst_llr_vs_bound, diff / bound);
        st.worst_llr_vs_mean = std::fmax(st.worst_llr_vs_mean, diff / mean_abs);
        if (!(diff <= bound)) {
            fprintf(stderr, "    %s: case %s LLR %d: C++ %.9g, Python %.9g (bound %.3g)\n", path, name.chars(), i, static_cast<double>(llr[i]), static_cast<double>(llr_py[i]), bound);
            expect_true("LLR agrees with the Python LLR within the float32 bound", diff <= bound);
        }
        if ((llr[i] > 0.0f) != (llr_py[i] > 0.0f) && llr[i] != llr_py[i] && !modem_tool::classify_llr_sign(llr[i], llr_py[i], bound, st.ties)) {
            fprintf(stderr, "    %s: case %s LLR %d: sign flip outside the tie bound\n", path, name.chars(), i);
            expect_true("a sign flip of the LLR is a tie within the bound", false);
        }
    }

    // quantised values: equal except ties
    int32_t mismatches = 0;
    for (int32_t i = 0; i < n_tx; i++) {
        st.entries++;
        const int32_t qp = static_cast<int8_t>(q_py[i]);
        if (q[i] == qp)
            continue;
        mismatches++;
        const int32_t s = i / bps;
        const double extra = scale_py * llr_bound(y[s], nv.size() == 1 ? nv[0] : nv[s], llr_py[i]);
        const bool tie = modem_tool::classify_quantiser_mismatch(q[i], qp, static_cast<double>(llr[i]) * scale_cpp, static_cast<double>(llr_py[i]) * scale_py, extra, st.ties);
        if (!tie) {
            fprintf(stderr, "    %s: case %s entry %d: q %d, Python %d, v %.9g / %.9g: not a tie\n", path, name.chars(), i, q[i], qp,
                    static_cast<double>(llr[i]) * scale_cpp, static_cast<double>(llr_py[i]) * scale_py);
            expect_true("a q mismatch is a tie at a rounding edge", tie);
        }
    }
    st.q_mismatches += mismatches;
    st.cases_with_q_mismatch += mismatches > 0 ? 1 : 0;

    // decoded bits: the C++ decoder on the PYTHON q must give the Python bits always; with identical q the whole chain must
    Buffer<int8_t> dq = assert_ok("Buffer for the deinterleaved values", Buffer<int8_t>::create(n_tx));
    Buffer<int8_t> q_from_py = assert_ok("Buffer for the Python q as int8", Buffer<int8_t>::create(n_tx));
    for (int32_t i = 0; i < n_tx; i++)
        q_from_py[i] = static_cast<int8_t>(q_py[i]);
    expect_true("deinterleave_soft of the Python q succeeds", interleaver.deinterleave_soft(q_from_py.const_span(), dq.span()).has_value());
    Buffer<uint8_t> bits_from_py_q = assert_ok("Buffer for the bits decoded from the Python q", Buffer<uint8_t>::create(k));
    expect_true("decode_codeword of the Python q succeeds", viterbi.decode_codeword(dq.const_span(), mode, bits_from_py_q.span()).has_value());
    bool same_chain = true, same_py_q = true;
    for (int32_t i = 0; i < k; i++) {
        same_chain = same_chain && bits[i] == (bit_in_bytes(bits_py, i) ? 1 : 0);
        same_py_q = same_py_q && bits_from_py_q[i] == (bit_in_bytes(bits_py, i) ? 1 : 0);
    }
    expect_true("the decoder on the Python q gives the Python bits", same_py_q);
    if (mismatches == 0) {
        expect_true("with identical q the whole chain gives the Python bits", same_chain);
    } else if (!same_chain) {
        st.knock_on_bit_differences++;   // a tie changed a decision of the decoder: allowed only because a tie was counted above
    }
}

bool header_fields_match(const modem::Header& h, const JsonValue& f, const char* what) {
    bool ok = h.type == f.get("type").as_int() && h.version == f.get("version").as_int() && h.dest.value() == f.get("dest").as_int() && h.seq == f.get("seq").as_int() &&
              h.mode == f.get("mode").as_int() && h.rate == f.get("rate").as_int() && h.length == f.get("length").as_int() && h.ack == f.get("ack").as_int() &&
              h.sinr == f.get("sinr").as_int() && h.src_ssid.value() == f.get("src_ssid").as_int() && h.crc_ok == f.get("crc_ok").as_bool();
    if (f.get("source").type() == JsonType::STRING) {
        char text[CALLSIGN_FIELD_LEN + 1];
        modem::callsign_text(h, Span<char>(text, CALLSIGN_FIELD_LEN + 1));
        const String want = f.get("source").as_string();
        ok = ok && strcmp(text, want.chars()) == 0;
    }
    if (!ok)
        fprintf(stderr, "    header fields differ (%s)\n", what);
    return ok;
}

}  // namespace

void check_rx_decode(const JsonValue& root, const char* path) {
    const String dir = directory_of(path);
    auto read = [&](const char* key) { return String::format("%s%s", dir.chars(), root.get("files").get(key).as_string().chars()); };
    auto y_all_or = read_cf32(read("y").chars());
    auto nv_all_or = read_f32(read("nv").chars());
    auto llr_all_or = read_f32(read("llr").chars());
    assert_true("the sample, noise variance and LLR files of the vector file are read", y_all_or.has_value() && nv_all_or.has_value() && llr_all_or.has_value());
    const Buffer<Cf> y_all = y_all_or.release_value();
    const Buffer<float> nv_all = nv_all_or.release_value();
    const Buffer<float> llr_all = llr_all_or.release_value();
    PayloadDecoder decoder = assert_ok("payload decoder", PayloadDecoder::create());
    HeaderDecoder header_decoder = assert_ok("header decoder", HeaderDecoder::create());
    modem::Interleaver interleaver = assert_ok("interleaver for the longest codeword", modem::Interleaver::create(2 * (8 * MAX_CW_BYTES + CONV_TAIL)));
    modem::ViterbiDecoder viterbi = assert_ok("Viterbi decoder for the longest codeword", modem::ViterbiDecoder::create(8 * MAX_CW_BYTES));
    DecodeStats st;

    const JsonValue cases = root.get("cases");
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.at(i);
        const String type = c.get("type").as_string();
        if (type.equals(String::from_literal("codeword"))) {
            check_codeword_case(c, y_all, nv_all, llr_all, decoder, interleaver, viterbi, st, path);
        } else {
            const int32_t mode = static_cast<int32_t>(c.get("mode").as_int());
            const int32_t length = static_cast<int32_t>(c.get("length").as_int());
            const int32_t n_block = static_cast<int32_t>(c.get("n_block").as_int());
            const int32_t n_cw = static_cast<int32_t>(c.get("n_cw").as_int());
            const Buffer<uint8_t> user_py = hex_buffer(c.get("user_hex"));
            Buffer<uint8_t> user = assert_ok("Buffer for the user bytes", Buffer<uint8_t>::create(user_py.size()));
            Buffer<uint8_t> cw_ok = assert_ok("Buffer for the codeword CRC results", Buffer<uint8_t>::create(n_cw));
            auto result = decoder.decode_payload(y_all.const_span().slice(c.get("y_off").as_int(), n_block), nv_all.const_span().slice(c.get("nv_off").as_int(), n_block), length,
                                                 mode, static_cast<uint16_t>(c.get("seq").as_int()), static_cast<int32_t>(c.get("spacing").as_int()), user.span(), cw_ok.span());
            assert_no_error(std::string("decode_payload of case ") + c.get("name").as_string().chars(), result);
            st.payload_cases++;
            st.payload_codewords += n_cw;
            expect_equals("number of codewords of the payload", n_cw, result.value().n_codewords);
            expect_equals("bitmap of the codeword CRC results", c.get("bitmap").as_int(), result.value().bitmap);
            expect_equals("number of user bytes", user_py.size(), user.size());
            const bool same_user = user.size() == user_py.size() && memcmp(user.data(), user_py.data(), static_cast<size_t>(user.size())) == 0;
            if (!same_user)
                fprintf(stderr, "    %s: payload case %s: user bytes differ\n", path, c.get("name").as_string().chars());
            expect_true("decoded user bytes are the Python bytes", same_user);
            for (int32_t k = 0; k < n_cw; k++) {
                expect_equals("CRC result of codeword k", c.get("cw_ok").at(k).as_bool() ? 1 : 0, cw_ok[k]);
                st.payload_crc_ok += cw_ok[k];
            }
            expect_true("all_ok is set exactly for the cases of the group ok", result.value().all_ok == (c.get("group").as_string().equals(String::from_literal("ok"))));
        }
    }

    // header cases and the ambiguity rounds
    const JsonValue headers = root.get("header_cases");
    Buffer<modem::Header> decoded = assert_ok("Buffer for the decoded headers", Buffer<modem::Header>::create(headers.count()));
    for (int32_t i = 0; i < headers.count(); i++) {
        const JsonValue c = headers.at(i);
        decoded[i] = modem::header_defaults();
        auto r = header_decoder.decode(y_all.const_span().slice(c.get("y_off").as_int(), HEADER_SYMBOLS_WITH_PILOTS),
                                       nv_all.const_span().slice(c.get("nv_off").as_int(), HEADER_SYMBOLS_WITH_PILOTS), decoded[i]);
        expect_no_error("header decode of the case succeeds", r);
        st.header_cases++;
        expect_true("decoded header fields are the Python fields", header_fields_match(decoded[i], c.get("fields"), c.get("name").as_string().chars()));
        expect_true("header acceptance is the Python decision", modem::header_accepted(decoded[i]) == c.get("accepted").as_bool());
        st.header_ok += decoded[i].crc_ok ? 1 : 0;
    }
    const JsonValue rounds = root.get("header_rounds");
    for (int32_t g = 0; g < rounds.count(); g++) {
        const JsonValue r = rounds.at(g);
        bool have = false;
        int32_t kept = -1, n_rounds = 0;
        for (int32_t k = 0; k < r.get("cands").count(); k++) {
            const int32_t cand = static_cast<int32_t>(r.get("cands").at(k).as_int());
            n_rounds = k + 1;
            if (!have || modem::header_replaces(decoded[cand], have, decoded[kept])) {
                kept = cand;
                have = true;
            }
            if (modem::header_accepted(decoded[kept]))
                break;
        }
        expect_equals("candidate kept after the rounds", r.get("kept").as_int(), kept);
        expect_equals("number of rounds", r.get("rounds").as_int(), n_rounds);
        expect_true("acceptance of the kept header is the Python decision", modem::header_accepted(decoded[kept]) == r.get("accepted").as_bool());
        st.rounds_groups++;
    }

    // the stored real bursts of the stage vectors (equalised header / payload symbols of the Python receiver; its result is the reference: the Python
    // default there is the float Viterbi, the C++ integer decoder must give the same decisions at these SNRs)
    {
        const JsonDocument bursts = assert_ok("parse sim/vectors/stages/bursts.json", JsonDocument::parse_file("sim/vectors/stages/bursts.json"));
        const JsonValue rx = bursts.root().get("rx");
        for (int32_t b = 0; b < rx.count(); b++) {
            const JsonValue e = rx.member_value(b);
            const JsonValue res = e.get("result");
            const JsonValue hs = e.get("header_stage");
            if (!hs.is_valid() || hs.type() != JsonType::OBJECT || !res.get("hdr_ok").as_bool())
                continue;
            auto z = read_cf32((String::format("sim/vectors/stages/%s", hs.get("z_file").as_string().chars())).chars());
            auto nvf = read_f32((String::format("sim/vectors/stages/%s", hs.get("nv_file").as_string().chars())).chars());
            assert_true("the equalised header symbols and noise variances of the stored burst are read", z.has_value() && nvf.has_value());
            modem::Header h = modem::header_defaults();
            expect_true("header decode of the stored burst succeeds", header_decoder.decode(z.value().const_span(), nvf.value().const_span(), h).has_value());
            expect_true("decoded header of the stored burst is the stored header", header_fields_match(h, res.get("header"), "stored burst header"));
            st.real_headers++;
            const JsonValue ps = e.get("payload_stage");
            if (!ps.is_valid() || ps.type() != JsonType::OBJECT || !h.crc_ok)
                continue;
            auto pz = read_cf32((String::format("sim/vectors/stages/%s", ps.get("z_file").as_string().chars())).chars());
            auto pnv = read_f32((String::format("sim/vectors/stages/%s", ps.get("nv_file").as_string().chars())).chars());
            assert_true("the equalised payload symbols and noise variances of the stored burst are read", pz.has_value() && pnv.has_value());
            const Buffer<uint8_t> want = hex_buffer(res.get("payload_hex"));
            Buffer<uint8_t> user = assert_ok("Buffer for the user bytes", Buffer<uint8_t>::create(want.size()));
            const int32_t n_cw = res.get("cw_ok").count();
            Buffer<uint8_t> cw_ok = assert_ok("Buffer for the codeword CRC results", Buffer<uint8_t>::create(n_cw));
            auto result = decoder.decode_payload(pz.value().const_span(), pnv.value().const_span(), h.length, h.mode, h.seq, PILOT_SPACING, user.span(), cw_ok.span());
            assert_no_error("decode_payload of the stored burst", result);
            expect_true("decoded user bytes of the stored burst are the stored bytes", memcmp(user.data(), want.data(), static_cast<size_t>(want.size())) == 0);
            expect_equals("bitmap of the codeword CRC results of the stored burst", res.get("cw_bitmap").as_int(), result.value().bitmap);
            for (int32_t k = 0; k < n_cw; k++)
                expect_equals("CRC result of codeword k of the stored burst", res.get("cw_ok").at(k).as_bool() ? 1 : 0, cw_ok[k]);
            st.real_payloads++;
        }
    }

    // the rule itself on synthetic values (llr_sign does not occur in the real data, see the generator): a tie is counted, a clear difference is a FAIL
    {
        modem_tool::QuantiserTies t;
        expect_true("a q mismatch within the float32 rounding of the x.5 edge is a tie", modem_tool::classify_quantiser_mismatch(10, 11, 10.5 - 1e-8, 10.5 + 1e-8, 0.0, t));      // within float32 rounding of the x.5 edge
        expect_true("a q mismatch away from the edge is a failure", !modem_tool::classify_quantiser_mismatch(10, 11, 10.4, 10.6, 0.0, t));                      // not near the edge
        expect_true("a q mismatch by 2 is a failure", !modem_tool::classify_quantiser_mismatch(10, 12, 10.5, 10.5, 0.0, t));                      // differs by 2
        expect_true("a q mismatch at the clip edge is a tie", modem_tool::classify_quantiser_mismatch(126, 127, 126.5 + 1e-8, 126.5 - 1e-8, 0.0, t));    // clip edge kind
        expect_true("a q mismatch inside the extra demapper resolution is a tie", modem_tool::classify_quantiser_mismatch(3, 4, 3.5 + 1e-4, 3.5, 2e-4, t));                   // inside the demapper's float32 resolution `extra`
        expect_true("the same mismatch without the extra resolution is a failure", !modem_tool::classify_quantiser_mismatch(3, 4, 3.5 + 1e-4, 3.5, 0.0, t));
        expect_equals("half-edge ties counted by the rule", 2, t.half_edge.ties);
        expect_equals("half-edge failures counted by the rule", 3, t.half_edge.fails);
        expect_equals("clip-edge ties counted by the rule", 1, t.clip_edge.ties);
        expect_true("a sign flip inside the bound is a tie", modem_tool::classify_llr_sign(1e-9, -2e-9, 1e-6, t));
        expect_true("a sign flip outside the bound is a failure", !modem_tool::classify_llr_sign(1e-3, -2e-9, 1e-6, t));
        expect_equals("LLR sign ties counted by the rule", 1, t.llr_sign.ties);
        expect_equals("LLR sign failures counted by the rule", 1, t.llr_sign.fails);
    }
    printf("    %s: %lld codeword cases (%lld quantiser entries), %lld payload cases (%lld codewords, %lld CRC ok), %lld header cases (%lld CRC ok), %lld round groups;\n"
           "      stored bursts: %lld headers, %lld payloads exact; LLR vs Python: worst %.3g of the float32 bound (%.3g of the mean |llr|), scale %.2g relative;\n"
           "      q mismatches %lld in %lld cases, all ties; ties (cpp/tools/tie_rule.h): quant_half_edge %ld (max rel %.3g, fails %ld), quant_clip_edge %ld (%.3g, fails %ld), "
           "llr_sign %ld (%.3g, fails %ld); tie knock-on: %lld cases with other decoded bits\n",
           path, static_cast<long long>(st.codeword_cases), static_cast<long long>(st.entries), static_cast<long long>(st.payload_cases), static_cast<long long>(st.payload_codewords),
           static_cast<long long>(st.payload_crc_ok), static_cast<long long>(st.header_cases), static_cast<long long>(st.header_ok), static_cast<long long>(st.rounds_groups),
           static_cast<long long>(st.real_headers), static_cast<long long>(st.real_payloads), st.worst_llr_vs_bound, st.worst_llr_vs_mean, st.worst_scale,
           static_cast<long long>(st.q_mismatches), static_cast<long long>(st.cases_with_q_mismatch), st.ties.half_edge.ties, st.ties.half_edge.max_rel, st.ties.half_edge.fails,
           st.ties.clip_edge.ties, st.ties.clip_edge.max_rel, st.ties.clip_edge.fails, st.ties.llr_sign.ties, st.ties.llr_sign.max_rel, st.ties.llr_sign.fails,
           static_cast<long long>(st.knock_on_bit_differences));
    expect_equals("tie rule failures over the whole file", 0, st.ties.half_edge.fails + st.ties.clip_edge.fails + st.ties.llr_sign.fails);
}

}  // namespace modem_test
