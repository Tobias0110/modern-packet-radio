// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Dry run of the stage-B bench chain on the PC (task 0075 item 4c): an I2S frame file (cpp/tools/i2s_file.h, recorded by cpp-spike/src/i2s_rec.cpp or made by
// tools/i2s_file.py) -> complex float32 (slot words normalised to full scale 1.0, I and Q from the channel order) -> the C++ RX rate adapter (cpp/src/dsp/rate_adapter.h,
// 192 / 150 / 200 kS/s -> 226.4 kS/s; a file already at 226.4 kS/s passes unchanged) -> a plain .cf32 file at 226.4 kS/s, the input of
// `idle_bench idle --noise-file OUT.cf32` (the idle chain). Nothing is transmitted, no device is used.
//   stageb_convert IN.i2sf OUT.cf32 [--order file|iq|qi] [--conj] [--no-adapter]
//     --order: file (default) takes the channel order of the header; iq / qi override it (slot 0 = I / slot 0 = Q): the open point of sx1255-interface.md 4c.
//     --conj: Q -> -Q (a spectrum sign flip, in case the bench tone shows -10 kHz where +10 kHz was sent).  --no-adapter: write at the file rate (no resampling).
// Prints one JSON line: frames in / out, rates, peak and mean power, and a power envelope in windows of 10 ms at the output rate: the window with the maximum power,
// its start time, the median window power and their ratio in dB (a burst of 20 ms or more stands out as a ratio of 10 dB or more over the noise).
// The output samples are the causal adapter stream: the group delay of the adapter (adapter_delay_ms in the line) is not removed. Exit 0 ok, 2 usage / file error.
#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <utility>

#include "base/buffer.h"
#include "base/span.h"
#include "dsp/rate_adapter.h"
#include "i2s_file.h"
#include "must.h"

using modem::Buffer;
using modem::RateAdapter;
using modem::Span;
typedef std::complex<float> Cf;

namespace {

constexpr int32_t CORE_RATE = 226400;
constexpr int32_t BLOCK = 4096;

int compare_double(const void* a, const void* b) {
    const double x = *static_cast<const double*>(a);
    const double y = *static_cast<const double*>(b);
    return x < y ? -1 : (x > y ? 1 : 0);
}

struct Envelope {
    Envelope(Buffer<double>&& w, int32_t len) : windows(std::move(w)), window_len(len) {}
    Buffer<double> windows;
    int32_t window_len;
    int32_t count = 0;
    int32_t fill = 0;
    double acc = 0.0;
    double sum_power = 0.0;
    double peak_power = 0.0;
    int64_t samples = 0;

    void add(Span<const Cf> x) {
        const int32_t n = static_cast<int32_t>(x.size());
        for (int32_t i = 0; i < n; i++) {
            const double p = static_cast<double>(x[i].real()) * x[i].real() + static_cast<double>(x[i].imag()) * x[i].imag();
            sum_power += p;
            if (p > peak_power)
                peak_power = p;
            acc += p;
            if (++fill == window_len) {
                if (count < windows.size())
                    windows[count++] = acc / window_len;
                acc = 0.0;
                fill = 0;
            }
        }
        samples += n;
    }
};

void usage() {
    fprintf(stderr, "usage: stageb_convert IN.i2sf OUT.cf32 [--order file|iq|qi] [--conj] [--no-adapter]\n");
}

}  // namespace

int main(int argc, char** argv) {
    const char* in_path = nullptr;
    const char* out_path = nullptr;
    int order_override = -1;
    bool conj = false;
    bool use_adapter = true;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--order") == 0 && i + 1 < argc) {
            const char* v = argv[++i];
            if (strcmp(v, "iq") == 0) order_override = i2sf::ORDER_IQ;
            else if (strcmp(v, "qi") == 0) order_override = i2sf::ORDER_QI;
            else if (strcmp(v, "file") != 0) { usage(); return 2; }
        } else if (strcmp(argv[i], "--conj") == 0) {
            conj = true;
        } else if (strcmp(argv[i], "--no-adapter") == 0) {
            use_adapter = false;
        } else if (argv[i][0] == '-' || (in_path != nullptr && out_path != nullptr)) {
            usage();
            return 2;
        } else if (in_path == nullptr) {
            in_path = argv[i];
        } else {
            out_path = argv[i];
        }
    }
    if (in_path == nullptr || out_path == nullptr) {
        usage();
        return 2;
    }
    FILE* fi = fopen(in_path, "rb");
    if (fi == nullptr) {
        fprintf(stderr, "stageb_convert: cannot open %s\n", in_path);
        return 2;
    }
    uint8_t hb[i2sf::HEADER_BYTES];
    i2sf::Header h;
    uint16_t offset = 0;
    if (fread(hb, 1, sizeof hb, fi) != sizeof hb) {
        fprintf(stderr, "stageb_convert: file shorter than the header\n");
        return 2;
    }
    if (const char* err = i2sf::decode_header(Span<const uint8_t>(hb, sizeof hb), h, offset)) {
        fprintf(stderr, "stageb_convert: %s\n", err);
        return 2;
    }
    fseek(fi, 0, SEEK_END);
    const long file_bytes = ftell(fi);
    fseek(fi, offset, SEEK_SET);
    int64_t frames = (file_bytes - offset) / 8;
    if (h.frame_count != 0 && static_cast<int64_t>(h.frame_count) < frames)
        frames = static_cast<int64_t>(h.frame_count);
    const int order = order_override >= 0 ? order_override : h.channel_order;

    const bool adapt = use_adapter && static_cast<int32_t>(h.sample_rate_hz) != CORE_RATE;
    int32_t out_rate = adapt ? CORE_RATE : static_cast<int32_t>(h.sample_rate_hz);
    auto made = RateAdapter::create(adapt ? static_cast<int32_t>(h.sample_rate_hz) : 192000, BLOCK);
    if (made.is_error()) {
        fprintf(stderr, "stageb_convert: no adapter for %u Hz (192000, 150000, 200000 or 226400): %s\n", h.sample_rate_hz, made.error().message().chars());
        return 2;
    }
    RateAdapter adapter = made.release_value();
    Buffer<int32_t> raw = must(Buffer<int32_t>::create(2 * BLOCK));
    Buffer<Cf> x = must(Buffer<Cf>::create(BLOCK));
    Buffer<Cf> y = must(Buffer<Cf>::create(adapter.block_capacity(BLOCK)));
    const int32_t window_len = out_rate / 100;
    Envelope env(must(Buffer<double>::create(frames * out_rate / h.sample_rate_hz / window_len + 4)), window_len);
    FILE* fo = fopen(out_path, "wb");
    if (fo == nullptr) {
        fprintf(stderr, "stageb_convert: cannot create %s\n", out_path);
        return 2;
    }
    int64_t done = 0;
    int64_t out_total = 0;
    while (done < frames) {
        const int32_t n = static_cast<int32_t>(frames - done < BLOCK ? frames - done : BLOCK);
        if (fread(raw.data(), 8, static_cast<size_t>(n), fi) != static_cast<size_t>(n)) {
            fprintf(stderr, "stageb_convert: short read\n");
            return 2;
        }
        for (int32_t k = 0; k < n; k++) {
            const float a = i2sf::word_to_float(raw[2 * k], h.sample_format);
            const float b = i2sf::word_to_float(raw[2 * k + 1], h.sample_format);
            const float i_val = order == i2sf::ORDER_IQ ? a : b;
            const float q_val = order == i2sf::ORDER_IQ ? b : a;
            x[k] = Cf(i_val, conj ? -q_val : q_val);
        }
        int32_t produced = n;
        Span<const Cf> out_span = x.const_span().slice(0, n);
        if (adapt) {
            auto got = adapter.advance(Span<const Cf>(x.data(), n), y.span());
            if (got.is_error()) {
                fprintf(stderr, "stageb_convert: adapter: %s\n", got.error().message().chars());
                return 2;
            }
            produced = got.release_value();
            out_span = y.const_span().slice(0, produced);
        }
        env.add(out_span);
        fwrite(out_span.data(), sizeof(Cf), static_cast<size_t>(produced), fo);
        out_total += produced;
        done += n;
    }
    fclose(fo);
    fclose(fi);

    double median = 0.0;
    double peak_window = 0.0;
    int32_t peak_index = 0;
    if (env.count > 0) {
        for (int32_t k = 0; k < env.count; k++)
            if (env.windows[k] > peak_window) {
                peak_window = env.windows[k];
                peak_index = k;
            }
        Buffer<double> sorted = must(Buffer<double>::create(env.count));
        memcpy(sorted.data(), env.windows.data(), static_cast<size_t>(env.count) * sizeof(double));
        qsort(sorted.data(), static_cast<size_t>(env.count), sizeof(double), compare_double);
        median = sorted[env.count / 2];
    }
    const double ratio_db = median > 0.0 ? 10.0 * log10(peak_window / median) : 0.0;
    printf("{\"tool\":\"stageb_convert\",\"in_rate_hz\":%u,\"out_rate_hz\":%d,\"frames_in\":%lld,\"samples_out\":%lld,\"order\":\"%s\",\"conj\":%s,"
           "\"adapter\":%s,\"adapter_delay_ms\":%.3f,\"mean_power\":%.6g,\"peak_power\":%.6g,\"windows_10ms\":%d,\"peak_window_power\":%.6g,"
           "\"peak_window_start_ms\":%.1f,\"median_window_power\":%.6g,\"peak_to_median_db\":%.2f}\n",
           h.sample_rate_hz, out_rate, static_cast<long long>(frames), static_cast<long long>(out_total), order == i2sf::ORDER_IQ ? "iq" : "qi",
           conj ? "true" : "false", adapt ? "true" : "false", adapt ? adapter.delay_seconds() * 1000.0 : 0.0,
           env.samples > 0 ? env.sum_power / static_cast<double>(env.samples) : 0.0, env.peak_power, env.count, peak_window,
           peak_index * 10.0, median, ratio_db);
    return 0;
}
