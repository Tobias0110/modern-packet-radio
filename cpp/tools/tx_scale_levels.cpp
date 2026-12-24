// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0098 G: peak per component and mean power of every burst kind at unit scale, as the TX path builds them (BurstBuilder, burst_render_defaults(), TxRateAdapter at the
// device rate, no scaling): payload modes 0..10 x symbol-rate indices 0..2 with several payload sizes and random contents and headers, and the header-only bursts (ACK, probe,
// with random header fields). Derives the fixed TX scale of tx_level.h from the worst peak.
//   tx_scale_levels [--device-rate 150000] [--bursts N] [--size USER_BYTES] [--scale S] [--json]   (--size fixes the payload size; default cycles 1 / 60 / 400 / 1500)
// Per (mode, rate) and per kind: the number of bursts, the largest and the median peak per component, the mean power (mean of |x|^2 over the burst, dB re full scale) and its range, the
// peak-to-mean ratio, and at --scale S (default: the derived scale for c = 0) the samples above 0.98 FS and above 0.98 FS - |c| for c = (0.0818, 0.0768) (the working point's constant).
// Nothing is transmitted; no hardware is used. Output: one human table, and with --json one JSON line per row (RESULT {...}) and a SUMMARY line.
#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "base/buffer.h"
#include "dsp/tx_rate_adapter.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "must.h"
#include "tx/burst.h"
#include "tx/burst_stages.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

struct Rng {
    uint64_t s;
    uint32_t next() {
        s ^= s << 13;
        s ^= s >> 7;
        s ^= s << 17;
        return static_cast<uint32_t>(s >> 16);
    }
};

struct Stat {
    int32_t n = 0;
    double peak_max = 0.0;
    double peaks[512];
    double mean_min = 1e30, mean_max = 0.0, mean_sum = 0.0;
    double papr_max = 0.0;
    int64_t samples = 0, over_098 = 0, over_c = 0;
    int64_t over_at_scale = 0, over_c_at_scale = 0;
};

double median(const double* v, int32_t n) {
    double w[512];
    for (int32_t i = 0; i < n; i++)
        w[i] = v[i];
    std::sort(w, w + n);
    return w[n / 2];
}

}  // namespace

int main(int argc, char** argv) {
    int32_t device_rate = 150000, bursts = 4, fixed_size = 0;
    double scale = -1.0;
    bool json = false;
    for (int32_t i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--device-rate") == 0 && i + 1 < argc)
            device_rate = atoi(argv[++i]);
        else if (strcmp(argv[i], "--bursts") == 0 && i + 1 < argc)
            bursts = atoi(argv[++i]);
        else if (strcmp(argv[i], "--size") == 0 && i + 1 < argc)
            fixed_size = atoi(argv[++i]);
        else if (strcmp(argv[i], "--scale") == 0 && i + 1 < argc)
            scale = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--json") == 0)
            json = true;
        else {
            fprintf(stderr, "usage: tx_scale_levels [--device-rate R] [--bursts N<=100] [--size USER_BYTES] [--scale S] [--json]\n");
            return 2;
        }
    }
    if (bursts < 1 || bursts > 100)
        return 2;
    const double cI = 0.0818, cQ = 0.0768;   // the working point's constant (task 0097 E.3)
    auto builder = must(BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    auto adapter = must(TxRateAdapter::create(device_rate));
    const int32_t longest = must(builder.max_burst_length());
    Buffer<Cf> core = must(Buffer<Cf>::create(longest));
    Buffer<Cf> dev = must(Buffer<Cf>::create(adapter.output_length(longest)));
    Buffer<uint8_t> user = must(Buffer<uint8_t>::create(MAX_USER_BYTES));
    static Stat stats[3 * 11 + 1];   // [mode * 3 + rate], last = header only
    Rng rng{0x9E3779B97F4A7C15ull};
    const int32_t sizes[4] = {1, 60, 400, 1500};

    // pass 1 at unit scale: the statistics and the worst peak
    double worst = 0.0;
    for (int32_t pass = 0; pass < 2; pass++) {
        // pass 0 finds the worst peak; pass 1 (with the scale known) counts the samples above the limits
        const double s = pass == 0 ? 1.0 : (scale > 0 ? scale : (0.98 * (1.0 - 1e-6)) / worst);
        rng.s = 0x9E3779B97F4A7C15ull;
        for (int32_t k = 0; k < 3 * 11 + 1; k++) {
            const bool header_only = k == 3 * 11;
            const int32_t mode = header_only ? 0 : k / 3, rate = header_only ? 0 : k % 3;
            Stat& st = stats[k];
            if (pass == 0)
                st = Stat();
            for (int32_t b = 0; b < bursts; b++) {
                Header h = header_defaults();
                h.type = static_cast<uint8_t>(rng.next() & 1);
                h.seq = static_cast<uint16_t>(rng.next());
                h.dest = static_cast<AddressHash>(rng.next() & 0xFFFF);
                h.ack = h.type == 1 ? static_cast<uint16_t>(rng.next()) : 0;
                h.sinr = static_cast<uint8_t>(rng.next() % 255);
                must(header_set_source(h, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
                int32_t n_user = header_only ? 1 : (fixed_size > 0 ? fixed_size : sizes[b % 4]);
                for (int32_t i = 0; i < n_user; i++)
                    user[i] = static_cast<uint8_t>(rng.next());
                const int32_t n_core = must(builder.burst_length(!header_only, mode, rate, n_user));
                must(builder.build_burst(h, !header_only, mode, rate, user.const_span().slice(0, n_user), burst_render_defaults(), core.span().slice(0, n_core)));
                const int64_t n_dev = adapter.output_length(n_core);
                adapter.resample(core.const_span().slice(0, n_core), 0, dev.span().slice(0, n_dev));
                double peak = 0.0, sum = 0.0;
                for (int64_t i = 0; i < n_dev; i++) {
                    const double re = dev[static_cast<int32_t>(i)].real(), im = dev[static_cast<int32_t>(i)].imag();
                    peak = std::max(peak, std::max(std::fabs(re), std::fabs(im)));
                    sum += re * re + im * im;
                    if (pass == 1) {
                        const double a = std::fabs(re) * s, c = std::fabs(im) * s;
                        st.samples++;
                        if (a > 0.98 || c > 0.98)
                            st.over_098++;
                        if (a + std::fabs(cI) > 0.98 || c + std::fabs(cQ) > 0.98)
                            st.over_c++;
                    }
                }
                if (pass == 0) {
                    const double mean = sum / static_cast<double>(n_dev);
                    st.peaks[st.n++] = peak;
                    st.peak_max = std::max(st.peak_max, peak);
                    st.mean_min = std::min(st.mean_min, mean);
                    st.mean_max = std::max(st.mean_max, mean);
                    st.mean_sum += mean;
                    st.papr_max = std::max(st.papr_max, 10.0 * std::log10(2.0 * peak * peak / mean));   // peak per component squared x 2 (the corner) over the mean
                    worst = std::max(worst, peak);
                }
            }
        }
    }
    const double s_final = scale > 0 ? scale : (0.98 * (1.0 - 1e-6)) / worst;
    printf("device rate %d, %d bursts per row; worst peak per component at unit scale %.6f; scale for c=0 (0.98 / worst): %.6f\n", device_rate, bursts, worst, s_final);
    printf("%-9s %5s %9s %9s %10s %10s %8s %10s %10s\n", "kind", "n", "peak_med", "peak_max", "mean_dB", "mean_span", "papr_dB", "over_0.98", "over_0.98-c");
    for (int32_t k = 0; k < 3 * 11 + 1; k++) {
        const Stat& st = stats[k];
        char name[24];
        if (k == 3 * 11)
            snprintf(name, sizeof name, "hdr-only");
        else
            snprintf(name, sizeof name, "m%d r%d", k / 3, k % 3);
        const double mean_avg = st.mean_sum / st.n;
        printf("%-9s %5d %9.4f %9.4f %10.3f %10.3f %8.2f %10lld %10lld\n", name, st.n, median(st.peaks, st.n), st.peak_max, 10.0 * std::log10(mean_avg), 10.0 * std::log10(st.mean_max / st.mean_min),
               st.papr_max, static_cast<long long>(st.over_098), static_cast<long long>(st.over_c));
        if (json)
            printf("RESULT {\"kind\": \"%s\", \"n\": %d, \"peak_median\": %.6f, \"peak_max\": %.6f, \"mean_db\": %.4f, \"mean_span_db\": %.4f, \"papr_db\": %.3f, \"samples\": %lld, "
                   "\"over_098\": %lld, \"over_098_minus_c\": %lld}\n",
                   name, st.n, median(st.peaks, st.n), st.peak_max, 10.0 * std::log10(mean_avg), 10.0 * std::log10(st.mean_max / st.mean_min), st.papr_max, static_cast<long long>(st.samples),
                   static_cast<long long>(st.over_098), static_cast<long long>(st.over_c));
    }
    printf("SUMMARY {\"device_rate\": %d, \"worst_peak_unit\": %.6f, \"scale_c0\": %.6f}\n", device_rate, worst, s_final);
    return 0;
}
