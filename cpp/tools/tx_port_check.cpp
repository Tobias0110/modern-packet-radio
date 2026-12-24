// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0072 item 5f: differential check of the C++ TX chain against the Python builder (sounder/frame_v1.py build_burst).
// Driver: analysis/tx_port_0072.py writes a case file (random frames and, for each, the Python results), this program rebuilds every
// case with the C++ chain and compares. Standalone on purpose (also built with ASan + UBSan by cpp/build.py, run by
// cpp/tools/run_tx_sanitizer_long.sh). Test code, not shipped.
//   tx_port_check CASEFILE [--max-listed N]
// Case file (little endian): per case int32 meta[64] (see M_* below), then user bytes, header bits, payload bits (0 / 1 per byte), then float64
// arrays (re, im interleaved): base symbols, payload symbols, expected pilot stage block, samples.
// Per case: coded header bits and payload bits identical; segment symbols (after pilots, before shaping, float32) within TOL of the RMS of
// the expected array; insert_pilots at the case's spacing (data symbols of the payload, header data symbols for a header-only frame)
// within TOL; samples within TOL of the RMS of the expected samples; the BurstInfo fields equal. Prints one line
// "RESULT {json}" (counts, largest relative errors); a line "MISMATCH case=i what=..." for the first mismatches; exit 1 on any mismatch.
#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "file_read.h"
#include "base/buffer.h"
#include "base/span.h"
#include "frame/header.h"
#include "frame/header_block.h"
#include "frame/tx_frame.h"
#include "modem_constants.h"
#include "tx/burst.h"
#include "tx/burst_stages.h"
#include "tx/pilots.h"
#include "must.h"

using namespace modem;
using namespace port_check;

namespace {

typedef std::complex<float> Cf;
constexpr double TOL = 1e-5;
constexpr int32_t N_META = 64;
enum {
    M_HAS_PAYLOAD = 0, M_MODE, M_RATE, M_N_USER, M_BPS, M_SPACING, M_TYPE, M_VERSION, M_SRC_LEN, M_SRC /* 8 bytes */ = 9, M_DEST = 17,
    M_SEQ, M_ACK, M_SINR, M_SRC_SSID, M_N_HDR_BITS, M_N_PAY_BITS, M_N_BASE, M_N_PAYSYM, M_N_SPACING, M_N_SAMPLES, M_LENGTH, M_PRE_PEAK,
    M_HDR_PEAK, M_TRAIN_PEAK, M_PAY_PEAK, M_N_HEADER, M_N_TRAINING, M_N_PAYLOAD, M_N_PAYLOAD_DATA, M_N_CODEWORDS, M_SPACING_SRC, M_CASE_ID
};

enum { C_CPP_ERROR = 0, C_HDR_BITS, C_PAY_BITS, C_BASE, C_PAYSYM, C_SPACING, C_SAMPLES, C_INFO, N_CAT };
const char* const CAT_NAME[N_CAT] = {"cpp_error", "header_bits", "payload_bits", "base_symbols", "payload_symbols", "pilot_stage", "samples", "info"};

struct Stats {
    int64_t cases = 0, payload_cases = 0, header_only = 0, bad_cases = 0;
    int64_t cat[N_CAT] = {};
    int64_t hdr_bits = 0, pay_bits = 0, samples = 0;
    double max_base = 0, max_paysym = 0, max_spacing = 0, max_samples = 0;
    int64_t worst_samples_case = -1;
    int64_t listed = 0;
};


double rel_error(Span<const double> expected, Span<const Cf> got) {
    const int64_t n = got.size();
    double worst = 0.0, energy = 0.0;
    for (int64_t i = 0; i < n; i++) {
        const double er = expected[2 * i], ei = expected[2 * i + 1];
        energy += er * er + ei * ei;
        const double dr = er - static_cast<double>(got[i].real()), di = ei - static_cast<double>(got[i].imag());
        const double d = std::sqrt(dr * dr + di * di);
        if (!(d <= worst)) worst = d;   // NaN propagates
    }
    const double rms = n > 0 ? std::sqrt(energy / static_cast<double>(n)) : 1.0;
    return worst / (rms > 0 ? rms : 1.0);
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) { fprintf(stderr, "usage: tx_port_check CASEFILE [--max-listed N]\n"); return 2; }
    int64_t max_listed = 10;
    for (int i = 2; i + 1 < argc; i += 2)
        if (strcmp(argv[i], "--max-listed") == 0) max_listed = atoll(argv[i + 1]);
    FILE* f = fopen(argv[1], "rb");
    if (!f) { fprintf(stderr, "tx_port_check: cannot open %s\n", argv[1]); return 2; }
    auto enc_r = TxFrameEncoder::create();
    auto bld_r = BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA);
    if (enc_r.is_error() || bld_r.is_error()) { fprintf(stderr, "tx_port_check: create failed\n"); return 2; }
    TxFrameEncoder enc = enc_r.release_value();
    BurstBuilder builder = bld_r.release_value();
    auto maxlen = builder.max_burst_length();
    if (maxlen.is_error()) return 2;
    Buffer<Cf> samples = must(Buffer<Cf>::create(maxlen.value()));

    Stats st;
    int32_t meta[N_META];
    std::vector<uint8_t> user, hdr_exp, pay_exp;
    std::vector<double> base_exp, pay_sym_exp, spacing_exp, samples_exp;
    while (fread(meta, sizeof(int32_t), N_META, f) == N_META) {
        const int64_t id = meta[M_CASE_ID];
        user.resize(static_cast<size_t>(meta[M_N_USER])); hdr_exp.resize(static_cast<size_t>(meta[M_N_HDR_BITS]));
        pay_exp.resize(static_cast<size_t>(meta[M_N_PAY_BITS]));
        base_exp.resize(2 * static_cast<size_t>(meta[M_N_BASE])); pay_sym_exp.resize(2 * static_cast<size_t>(meta[M_N_PAYSYM]));
        spacing_exp.resize(2 * static_cast<size_t>(meta[M_N_SPACING])); samples_exp.resize(2 * static_cast<size_t>(meta[M_N_SAMPLES]));
        if (!(read_span<1>(f, Span<uint8_t>(user.data(), static_cast<ptrdiff_t>(user.size()))) && read_span<1>(f, Span<uint8_t>(hdr_exp.data(), static_cast<ptrdiff_t>(hdr_exp.size()))) &&
              read_span<1>(f, Span<uint8_t>(pay_exp.data(), static_cast<ptrdiff_t>(pay_exp.size()))) && read_span<8>(f, Span<double>(base_exp.data(), static_cast<ptrdiff_t>(base_exp.size()))) &&
              read_span<8>(f, Span<double>(pay_sym_exp.data(), static_cast<ptrdiff_t>(pay_sym_exp.size()))) && read_span<8>(f, Span<double>(spacing_exp.data(), static_cast<ptrdiff_t>(spacing_exp.size()))) &&
              read_span<8>(f, Span<double>(samples_exp.data(), static_cast<ptrdiff_t>(samples_exp.size()))))) {
            fprintf(stderr, "tx_port_check: truncated case file\n");
            return 2;
        }
        st.cases++;
        const bool has_payload = meta[M_HAS_PAYLOAD] != 0;
        if (has_payload) st.payload_cases++; else st.header_only++;
        bool bad[N_CAT] = {};
        char note[N_CAT][160] = {};
        auto fail = [&](int c, const char* msg) { bad[c] = true; snprintf(note[c], sizeof note[c], "%s", msg); };

        Header h = header_defaults();
        h.type = static_cast<uint8_t>(meta[M_TYPE]); h.version = static_cast<uint8_t>(meta[M_VERSION]);
        uint8_t text[8];
        for (int k = 0; k < 8; k++) text[k] = static_cast<uint8_t>(meta[M_SRC + k]);
        if (header_set_source(h, Span<const uint8_t>(text, meta[M_SRC_LEN])).is_error()) fail(C_CPP_ERROR, "header_set_source");
        h.dest = AddressHash(static_cast<uint16_t>(meta[M_DEST])); h.seq = static_cast<uint16_t>(meta[M_SEQ]); h.ack = static_cast<uint16_t>(meta[M_ACK]);
        h.sinr = static_cast<uint8_t>(meta[M_SINR]); h.src_ssid = SsidCode(static_cast<uint8_t>(meta[M_SRC_SSID]));
        const int32_t mode = meta[M_MODE], rate = meta[M_RATE], n_user = meta[M_N_USER];
        const Span<const uint8_t> user_span(user.data(), n_user);

        // ---- integer stages
        Buffer<uint8_t> hb = must(Buffer<uint8_t>::create(HEADER_CODED_BITS));
        int32_t n_pay_bits = 0;
        if (has_payload) {
            auto pcb = payload_coded_bits(n_user, mode);
            if (pcb.is_error()) fail(C_CPP_ERROR, "payload_coded_bits"); else n_pay_bits = pcb.value();
        }
        Buffer<uint8_t> pb = must(Buffer<uint8_t>::create(n_pay_bits));
        auto bits = enc.encode_burst(h, has_payload, mode, rate, user_span, hb.span(), pb.span());
        if (bits.is_error()) { fail(C_CPP_ERROR, bits.error().message().chars()); }
        else {
            st.hdr_bits += HEADER_CODED_BITS; st.pay_bits += pb.size();
            if (hb.size() != static_cast<ptrdiff_t>(hdr_exp.size()) || memcmp(hb.data(), hdr_exp.data(), hdr_exp.size()) != 0) fail(C_HDR_BITS, "differ");
            if (pb.size() != static_cast<ptrdiff_t>(pay_exp.size()) || (pb.size() > 0 && memcmp(pb.data(), pay_exp.data(), pay_exp.size()) != 0)) fail(C_PAY_BITS, "differ");
        }

        // ---- symbols (pre-shaping, with pilots)
        if (!bad[C_CPP_ERROR]) {
            const int32_t length = bits.value().header.length;
            Buffer<Cf> hscratch = must(Buffer<Cf>::create(HEADER_SYMBOLS));
            Buffer<Cf> base = must(Buffer<Cf>::create(BURST_BASE_SYMBOLS));
            auto hs = header_segment_symbols(hb.const_span(), hscratch.span(), base.span());
            if (hs.is_error()) fail(C_CPP_ERROR, hs.error().message().chars());
            else {
                if (meta[M_N_BASE] != BURST_BASE_SYMBOLS) fail(C_BASE, "length");
                else {
                    const double e = rel_error(Span<const double>(base_exp.data(), static_cast<ptrdiff_t>(base_exp.size())), base.const_span().slice(0, BURST_BASE_SYMBOLS));
                    if (e > st.max_base || e != e) st.max_base = e;
                    if (!(e <= TOL)) fail(C_BASE, "beyond tolerance");
                }
            }
            int32_t n_data = 0;
            if (has_payload) {
                auto nd = payload_data_symbols(length, mode);
                if (nd.is_error()) fail(C_CPP_ERROR, nd.error().message().chars()); else n_data = nd.value();
            }
            Buffer<Cf> dscratch = must(Buffer<Cf>::create(n_data));
            if (has_payload && n_data > 0) {
                {
                    const int32_t n_out = TRAIN_LEN + pilot_block_length(n_data, PILOT_SPACING);
                    Buffer<Cf> out = must(Buffer<Cf>::create(n_out));
                    auto ps = payload_segment_symbols(pb.const_span(), length, mode, PAYLOAD_SPS[rate], dscratch.span(), out.span());
                    if (ps.is_error()) fail(C_CPP_ERROR, ps.error().message().chars());
                    else if (meta[M_N_PAYSYM] != n_out) fail(C_PAYSYM, "length");
                    else {
                        const double e = rel_error(Span<const double>(pay_sym_exp.data(), static_cast<ptrdiff_t>(pay_sym_exp.size())), out.const_span().slice(0, n_out));
                        if (e > st.max_paysym || e != e) st.max_paysym = e;
                        if (!(e <= TOL)) fail(C_PAYSYM, "beyond tolerance");
                    }
                }
            }
            // ---- pilot stage at the case's spacing (insert_pilots of the data symbols, Python frame_v1.insert_pilots(..., spacing))
            const bool from_payload = meta[M_SPACING_SRC] == 0;
            Span<const Cf> data = from_payload ? Span<const Cf>(dscratch.data(), n_data) : hscratch.const_span();
            const int32_t bps = from_payload ? meta[M_BPS] : 2;
            const int32_t sp = meta[M_SPACING];
            if (from_payload == has_payload) {
                const int32_t n_out = pilot_block_length(static_cast<int32_t>(data.size()), sp);
                Buffer<Cf> out = must(Buffer<Cf>::create(n_out));
                auto ip = insert_pilots(data, bps, sp, out.span());
                if (ip.is_error()) fail(C_CPP_ERROR, ip.error().message().chars());
                else if (meta[M_N_SPACING] != n_out) fail(C_SPACING, "length");
                else {
                    const double e = rel_error(Span<const double>(spacing_exp.data(), static_cast<ptrdiff_t>(spacing_exp.size())), out.const_span().slice(0, n_out));
                    if (e > st.max_spacing || e != e) st.max_spacing = e;
                    if (!(e <= TOL)) fail(C_SPACING, "beyond tolerance");
                }
            } else fail(C_SPACING, "case file inconsistent");
        }

        // ---- samples and info
        {
            auto len = builder.burst_length(has_payload, mode, rate, n_user);
            if (len.is_error()) fail(C_CPP_ERROR, len.error().message().chars());
            else {
                const int32_t n = len.value();
                auto built = builder.build_burst(h, has_payload, mode, rate, user_span, burst_render_defaults(), samples.span().slice(0, n));
                if (built.is_error()) fail(C_CPP_ERROR, built.error().message().chars());
                else {
                    const BurstInfo b = built.value();
                    const int32_t want[] = {meta[M_LENGTH], meta[M_PRE_PEAK], meta[M_HDR_PEAK], meta[M_TRAIN_PEAK], meta[M_PAY_PEAK], meta[M_N_HEADER],
                                            meta[M_N_TRAINING], meta[M_N_PAYLOAD], meta[M_N_PAYLOAD_DATA], meta[M_N_CODEWORDS]};
                    const int32_t got[] = {b.length, b.preamble_peak, b.header_peak, b.training_peak, b.payload_peak, b.n_header, b.n_training,
                                           b.n_payload, b.n_payload_data, b.n_codewords};
                    if (memcmp(want, got, sizeof want) != 0 || n != meta[M_N_SAMPLES]) fail(C_INFO, "BurstInfo or length differ");
                    if (n == meta[M_N_SAMPLES]) {
                        st.samples += n;
                        const double e = rel_error(Span<const double>(samples_exp.data(), static_cast<ptrdiff_t>(samples_exp.size())), samples.const_span().slice(0, n));
                        if (e > st.max_samples || e != e) { st.max_samples = e; st.worst_samples_case = id; }
                        if (!(e <= TOL)) fail(C_SAMPLES, "beyond tolerance");
                    } else fail(C_SAMPLES, "length");
                }
            }
        }

        bool any = false;
        for (int c = 0; c < N_CAT; c++)
            if (bad[c]) {
                any = true; st.cat[c]++;
                if (st.listed < max_listed) printf("MISMATCH case=%lld what=%s detail=%s\n", static_cast<long long>(id), CAT_NAME[c], note[c]);
            }
        if (any) { st.bad_cases++; st.listed++; }
    }
    fclose(f);
    printf("RESULT {\"cases\":%lld,\"payload_cases\":%lld,\"header_only_cases\":%lld,\"bad_cases\":%lld,\"header_bits\":%lld,\"payload_bits\":%lld,"
           "\"samples\":%lld,\"max_rel_base_symbols\":%.4g,\"max_rel_payload_symbols\":%.4g,\"max_rel_pilot_stage\":%.4g,"
           "\"max_rel_samples\":%.4g,\"worst_samples_case\":%lld,\"mismatches\":{",
           static_cast<long long>(st.cases), static_cast<long long>(st.payload_cases), static_cast<long long>(st.header_only),
           static_cast<long long>(st.bad_cases), static_cast<long long>(st.hdr_bits), static_cast<long long>(st.pay_bits),
           static_cast<long long>(st.samples), st.max_base, st.max_paysym, st.max_spacing, st.max_samples, static_cast<long long>(st.worst_samples_case));
    for (int c = 0; c < N_CAT; c++) printf("%s\"%s\":%lld", c ? "," : "", CAT_NAME[c], static_cast<long long>(st.cat[c]));
    printf("}}\n");
    return st.bad_cases == 0 ? 0 : 1;
}
