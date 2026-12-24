// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// PC loopback of the whole C++ modem (task 0075 item 3c): the C++ TX build and the C++ RX chain as two sub-commands of one program, driven by
// analysis/loopback_0075.py, which puts the channel (Python models, via files) between them. Nothing is transmitted, no device is used.
//
//   modem_loopback tx SPEC OUTDIR
//     SPEC: one burst per line, whitespace separated:
//       ID KIND SOURCE DEST SEQ ACK SINR MODE RATE N_USER USER_SEED
//       KIND data | ack; SOURCE the callsign text (up to 8 characters); DEST, SEQ, ACK, SINR header fields; MODE ladder index 0..10, RATE 0..2,
//       N_USER user bytes 1..7936, USER_SEED the xorshift32 seed of the user bytes (tests/tx_inputs.h, the "user_gen" of tools/gen_cpp_tx_vectors.py);
//       for KIND ack, MODE, RATE, N_USER and USER_SEED are read and ignored (header only burst).
//     Writes OUTDIR/ID.cf32 (complex float32 interleaved, little endian, FS = 226.4 kS/s, natural scale of build_burst) and prints one JSON line per
//     burst: id, samples, the segment peaks, user_crc32 (zlib crc32 of the user bytes).
//   modem_loopback rx [--max-samples N] FILE.cf32 ...
//     Per file the front end of analysis/rx_v1.py receive(): search decimator (rx/decimator.h) -> BurstSearch::detect -> per candidate (time order)
//     Demodulator::demodulate (ambiguity rounds, header, payload, batch decode); a burst that starts before the end of the previous accepted one is
//     dropped (the "busy" rule of receive()). No channel filter is applied: receive() has none (the 125-tap channel filter belongs to the capture path, not to
//     receive()), the input is the recording as it is. One JSON line per file: n_samples, n_candidates and a list of bursts with the header fields,
//     header_ok, status, payload_ok, cw_ok, user_len, user_crc32 (of the user bytes, also of failed codewords), sinr figures, start, cfo.
//   Exit 0 ok, 1 a processing error, 2 usage / file error.
#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "base/buffer.h"
#include "base/span.h"
#include "frame/crc.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "rx/decimator.h"
#include "rx/demodulator.h"
#include "rx/search.h"
#include "tx/burst.h"
#include "tx_inputs.h"
#include "must.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

constexpr int32_t DEFAULT_MAX_SAMPLES = 5 * 226400;
constexpr int32_t MAX_CANDIDATES = 256;

void print_double(double v) {
    if (std::isfinite(v))
        printf("%.6g", v);
    else
        printf("null");
}

// ---------------------------------------------------------------- tx

int cmd_tx(const char* spec_path, const char* out_dir) {
    FILE* spec = fopen(spec_path, "r");
    if (spec == nullptr) {
        fprintf(stderr, "modem_loopback: cannot read %s\n", spec_path);
        return 2;
    }
    auto builder_or = BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA);
    if (builder_or.is_error()) {
        fprintf(stderr, "modem_loopback: %s\n", builder_or.error().message().chars());
        return 1;
    }
    BurstBuilder builder = builder_or.release_value();
    Buffer<uint8_t> user = must(Buffer<uint8_t>::create(MAX_USER_BYTES));
    Buffer<Cf> out = must(Buffer<Cf>::create(must(builder.max_burst_length())));
    char line[512];
    int rc = 0;
    while (fgets(line, sizeof(line), spec) != nullptr) {
        char id[64], kind[16], source[32];
        unsigned dest, seq, ack, sinr, mode, rate, n_user;
        unsigned long long user_seed;
        if (line[0] == '#' || line[0] == '\n')
            continue;
        if (sscanf(line, "%63s %15s %31s %u %u %u %u %u %u %u %llu", id, kind, source, &dest, &seq, &ack, &sinr, &mode, &rate, &n_user, &user_seed) != 11) {
            fprintf(stderr, "modem_loopback: bad spec line: %s", line);
            rc = 2;
            break;
        }
        const bool data = strcmp(kind, "data") == 0;
        if (!data && strcmp(kind, "ack") != 0) {
            fprintf(stderr, "modem_loopback: KIND must be data or ack\n");
            rc = 2;
            break;
        }
        Header header = header_defaults();
        header.type = data ? TYPE_DATA : TYPE_ACK;
        header.dest = AddressHash(static_cast<uint16_t>(dest));
        header.seq = static_cast<uint16_t>(seq);
        header.ack = static_cast<uint16_t>(ack);
        header.sinr = static_cast<uint8_t>(sinr);
        if (header_set_source(header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>(source), static_cast<ptrdiff_t>(strlen(source)))).is_error()) {
            fprintf(stderr, "modem_loopback: bad callsign\n");
            rc = 2;
            break;
        }
        uint32_t crc = 0;
        Span<const uint8_t> user_span;
        if (data) {
            if (n_user < 1 || n_user > static_cast<unsigned>(MAX_USER_BYTES) || mode >= static_cast<unsigned>(N_MODES) || rate > 2) {
                fprintf(stderr, "modem_loopback: mode / rate / n_user out of range\n");
                rc = 2;
                break;
            }
            modem_test::fill_user_gen(static_cast<uint32_t>(user_seed), user.span().slice(0, n_user));
            user_span = user.const_span().slice(0, n_user);
            crc = crc32_zlib(user_span);
        }
        const int32_t n_samples = must(builder.burst_length(data, static_cast<int32_t>(mode), static_cast<int32_t>(rate), static_cast<int32_t>(n_user)));
        auto built = builder.build_burst(header, data, static_cast<int32_t>(mode), static_cast<int32_t>(rate), user_span, burst_render_defaults(), out.slice(0, n_samples));
        if (built.is_error()) {
            fprintf(stderr, "modem_loopback: %s: %s\n", id, built.error().message().chars());
            rc = 1;
            break;
        }
        const BurstInfo info = built.release_value();
        char path[1024];
        snprintf(path, sizeof(path), "%s/%s.cf32", out_dir, id);
        FILE* f = fopen(path, "wb");
        if (f == nullptr || fwrite(out.data(), sizeof(Cf), static_cast<size_t>(n_samples), f) != static_cast<size_t>(n_samples)) {
            fprintf(stderr, "modem_loopback: cannot write %s\n", path);
            if (f != nullptr)
                fclose(f);
            rc = 2;
            break;
        }
        fclose(f);
        printf("{\"id\": \"%s\", \"samples\": %d, \"preamble_peak\": %d, \"header_peak\": %d, \"training_peak\": %d, \"payload_peak\": %d, \"length\": %d, "
               "\"user_crc32\": %u}\n", id, n_samples, info.preamble_peak, info.header_peak, info.training_peak, info.payload_peak, info.header.length, crc);
    }
    fclose(spec);
    return rc;
}

// ---------------------------------------------------------------- rx

struct Receiver {
    Decimator decimator;
    BurstSearch search;
    Demodulator demod;
    Buffer<Cf> y;
    Buffer<Cf> z;
    Buffer<SearchCandidate> cands;
};

void print_burst(const BurstResult& r, const Demodulator& demod, bool first) {
    char src[CALLSIGN_FIELD_LEN + 1];
    callsign_text(r.header, Span<char>(src, sizeof(src)));
    for (ptrdiff_t i = 0; src[i] != 0; i++)   // a failed header holds arbitrary bytes: keep the JSON line plain ASCII
        if (src[i] < 0x20 || src[i] > 0x7E || src[i] == '"' || src[i] == '\\')
            src[i] = '?';
    printf("%s{\"status\": %d, \"round\": %d, \"start\": %lld, \"cfo_hz\": ", first ? "" : ", ", static_cast<int>(r.status), r.round, static_cast<long long>(r.start));
    print_double(r.cfo_hz);
    printf(", \"header_ok\": %d, \"type\": %d, \"version\": %d, \"source\": \"%s\", \"dest\": %d, \"seq\": %d, \"mode\": %d, \"rate\": %d, \"length\": %d, "
           "\"ack\": %d, \"sinr\": %d, \"src_ssid\": %d, \"payload_ok\": %d, \"n_codewords\": %d, \"cw_ok\": [", r.header_ok ? 1 : 0, r.header.type, r.header.version, src,
           r.header.dest.value(), r.header.seq, r.header.mode, r.header.rate, r.header.length, r.header.ack, r.header.sinr, r.header.src_ssid.value(), r.payload_ok ? 1 : 0, r.n_codewords);
    for (int32_t i = 0; r.status == DemodStatus::PAYLOAD_DECODED && i < r.n_codewords; i++)
        printf("%s%d", i ? ", " : "", r.cw_ok[i] ? 1 : 0);
    printf("], \"user_len\": %d, ", r.status == DemodStatus::PAYLOAD_DECODED ? r.user_bytes : 0);
    uint32_t crc = 0;
    if (r.status == DemodStatus::PAYLOAD_DECODED)
        crc = crc32_zlib(demod.user().slice(0, r.user_bytes));
    printf("\"user_crc32\": %u, \"sinr_hdr_db\": ", crc);
    print_double(r.sinr_hdr_db);
    printf(", \"sinr_pay_db\": ");
    print_double(r.sinr_pay_db);
    printf(", \"sinr_pay_pilot_db\": ");
    print_double(r.sinr_pay_pilot_db);
    printf(", \"sfo_ppm\": ");
    print_double(r.sfo_ppm);
    printf(", \"burst_samples\": %lld}", static_cast<long long>(r.burst_samples));
}

int cmd_rx(int32_t max_samples, int n_files, char** files) {
    auto dec = Decimator::create();
    auto search = BurstSearch::create(decimated_length(max_samples));
    auto demod = Demodulator::create();
    if (dec.is_error() || search.is_error() || demod.is_error()) {
        fprintf(stderr, "modem_loopback: cannot create the receiver\n");
        return 1;
    }
    Receiver rx{dec.release_value(), search.release_value(), demod.release_value(), must(Buffer<Cf>::create(max_samples)),
                must(Buffer<Cf>::create(decimated_length(max_samples))), must(Buffer<SearchCandidate>::create(MAX_CANDIDATES))};
    int rc = 0;
    for (int fi = 0; fi < n_files; fi++) {
        FILE* f = fopen(files[fi], "rb");
        if (f == nullptr) {
            fprintf(stderr, "modem_loopback: cannot read %s\n", files[fi]);
            return 2;
        }
        const size_t n = fread(rx.y.data(), sizeof(Cf), static_cast<size_t>(max_samples) + 1, f);
        fclose(f);
        if (n > static_cast<size_t>(max_samples)) {
            fprintf(stderr, "modem_loopback: %s has more than %d samples (--max-samples)\n", files[fi], max_samples);
            return 2;
        }
        const Span<const Cf> ys = rx.y.const_span().slice(0, static_cast<ptrdiff_t>(n));
        const int32_t nz = decimated_length(static_cast<int32_t>(n));
        rx.decimator.decimate(ys, rx.z.span().slice(0, nz));
        auto nc = rx.search.detect(rx.z.const_span().slice(0, nz), 0, rx.cands.span());
        if (nc.is_error()) {
            printf("{\"file\": \"%s\", \"n_samples\": %zu, \"error\": \"%s\"}\n", files[fi], n, nc.error().message().chars());
            rc = 1;
            continue;
        }
        const int32_t n_cand = nc.value().count;
        printf("{\"file\": \"%s\", \"n_samples\": %zu, \"n_candidates\": %d, \"bursts\": [", files[fi], n, n_cand);
        int64_t busy = -1;
        bool first = true;
        for (int32_t c = 0; c < n_cand; c++) {
            auto r_or = rx.demod.demodulate(ys, 0, rx.cands[c]);
            if (r_or.is_error()) {
                printf("%s{\"error\": \"%s\"}", first ? "" : ", ", r_or.error().message().chars());
                first = false;
                rc = 1;
                continue;
            }
            const BurstResult r = r_or.release_value();
            if (r.status == DemodStatus::NO_HEADER || r.start < busy)
                continue;
            if (r.header_ok)
                busy = r.start + r.burst_samples;
            print_burst(r, rx.demod, first);
            first = false;
        }
        printf("]}\n");
        fflush(stdout);
    }
    return rc;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc >= 4 && strcmp(argv[1], "tx") == 0)
        return cmd_tx(argv[2], argv[3]);
    if (argc >= 3 && strcmp(argv[1], "rx") == 0) {
        int32_t max_samples = DEFAULT_MAX_SAMPLES;
        int i = 2;
        if (strcmp(argv[i], "--max-samples") == 0 && i + 2 < argc) {
            max_samples = atoi(argv[i + 1]);
            i += 2;
        }
        if (i < argc && max_samples > 100000)
            return cmd_rx(max_samples, argc - i, argv + i);
    }
    fprintf(stderr, "usage: modem_loopback tx SPEC OUTDIR | modem_loopback rx [--max-samples N] FILE.cf32 ...\n");
    return 2;
}
