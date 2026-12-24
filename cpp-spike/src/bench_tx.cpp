// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Transmitter-side proxies of the NanoPi spike (task 0061 items 2d and 2e); work and sources: tx_proxy.h.
//   resample_192_to_226k4 : polyphase 283/240 front-end resampler, 192 000 complex input -> 226 400 output (one second of input)
//   ack_build_8832        : header-only ACK waveform, 8832 samples (mdm_tx_build_ack proxy)
//   burst_build_7936B     : 7936 B 64-QAM 5/6 burst, 118 440 samples (TX proxy of the concurrency test)
//   resample_226k4_to_192 : TX adapter, polyphase 240/283, 226 400 complex in -> 192 000 out (one second of OUTPUT), 64-QAM burst signal;
//                           _cw: constant tone (task 0063 item 3a). bench_tx --check: DC gain, tone checks (PC, scalar only)
//   tail500_plus_ack      : criterion C: tail of one 500 B codeword (training, eq 800, demap 800, Viterbi 4000 steps) + ACK build
// Variants: scalar and neon (neon only when compiled for ARM NEON).
#include "bench.h"
#include "tx_proxy.h"
#include "pipeline_proxy.h"

// ---- --check: DC gain, passband tones and an out-of-band tone of the TX adapter (double precision DFT, scalar code)
static void tone_check(double f, const char* tag) {
    const double fi = 226400.0, fo = 192000.0;
    for (int i = 0; i < ra::NIN + ra::T; i++) {
        double a = 2 * M_PI * f * (i - 15) / fi;
        ra::xin[i] = {float(std::cos(a)), float(std::sin(a))};
    }
    ra::run();
    // tone at the output: f for f < 96 kHz, alias fo - f for 96 ... 113.2 kHz; analysed on 4096 samples after the transient
    double fa = f < 96e3 ? f : fo - f;
    const int N = 4096, S = 20000;
    static double w[N];
    for (int i = 0; i < N; i++) { double x = 2 * M_PI * i / (N - 1); w[i] = 0.35875 - 0.48829 * std::cos(x) + 0.14128 * std::cos(2 * x) - 0.01168 * std::cos(3 * x); }
    // amplitude of the expected tone by least squares on N samples: a = sum y conj(e) w / sum w
    // (for an alias tone the sign of the frequency flips: the complex tone +f at fi appears at f - fo = -(fo - f))
    double ft = f < 96e3 ? f : f - fo, cr = 0, ci = 0, sw = 0;
    for (int i = 0; i < N; i++) {
        double a = -2 * M_PI * ft * (S + i) / fo, c = std::cos(a), s = std::sin(a);
        cr += w[i] * (ra::yout[S + i].re * c - ra::yout[S + i].im * s);
        ci += w[i] * (ra::yout[S + i].re * s + ra::yout[S + i].im * c);
        sw += w[i];
    }
    double amp = std::sqrt(cr * cr + ci * ci) / sw;
    // largest spurious: windowed DFT, every bin except +-6 bins around the tone, relative to the tone peak (bin spacing 46.9 Hz)
    int kt = int(std::lround(ft / fo * N));
    double pk = 0, sp = 0;
    for (int k = 0; k < N; k++) {
        double re = 0, im = 0;
        for (int i = 0; i < N; i++) {
            double a = -2 * M_PI * double(k) * i / N;
            double c = std::cos(a), s = std::sin(a), xr = w[i] * ra::yout[S + i].re, xi = w[i] * ra::yout[S + i].im;
            re += xr * c - xi * s;
            im += xr * s + xi * c;
        }
        double m = std::sqrt(re * re + im * im);
        int d = std::abs(((k - kt) % N + N) % N); d = std::min(d, N - d);
        if (d <= 6) pk = std::fmax(pk, m); else sp = std::fmax(sp, m);
    }
    char nm[64];
    std::snprintf(nm, sizeof nm, "tone_%s_amp_db", tag);
    bench::emit_value("txcheck", "scalar", nm, 20 * std::log10(amp), "dB");
    std::snprintf(nm, sizeof nm, "tone_%s_spur_db", tag);
    bench::emit_value("txcheck", "scalar", nm, 20 * std::log10(sp / pk), "dB");
    (void)fa;
}

static int check_mode() {
    ra::init_taps();
    for (int i = 0; i < ra::NIN + ra::T; i++) ra::xin[i] = {1.f, 0.f};
    ra::run();
    double dmin = 1e9, dmax = -1e9;
    for (int i = 1000; i < ra::NOUT - 1000; i++) { dmin = std::fmin(dmin, ra::yout[i].re); dmax = std::fmax(dmax, ra::yout[i].re); }
    bench::emit_value("txcheck", "scalar", "dc_gain_min", dmin, "");
    bench::emit_value("txcheck", "scalar", "dc_gain_max", dmax, "");
    tone_check(10e3, "10k");
    tone_check(17e3, "17k");
    tone_check(100e3, "100k_alias");
    return 0;
}

int main(int argc, char** argv) {
    if (argc > 1 && std::strcmp(argv[1], "--check") == 0) return check_mode();
    bench::Rng r;
    tx::init();
    ra::init_taps();
    rs::init(r);
    proxy_init_base(r);
    static kern::ViterbiTables T;
#if defined(__ARM_NEON)
    const bool have_neon = true;
#else
    const bool have_neon = false;
    std::fprintf(stderr, "note: no NEON in this build: only the scalar variants are measured\n");
#endif

    // ---- (d) resampler ----
    {
        // checks (stderr): DC gain of the prototype and scalar / NEON agreement
        for (int i = 0; i < rs::NIN + rs::T; i++) rs::xbuf[i] = {1.f, 0.f};
        rs::run<false>();
        std::fprintf(stderr, "resampler: taps/phase %d, total taps %d, DC gain %.5f\n", rs::T, rs::L * rs::T, rs::ybuf_rs[100000].re);
        bench::Rng r2;
        for (int i = 0; i < rs::NIN + rs::T; i++) rs::xbuf[i] = {r2.uni(), r2.uni()};
        auto ss = bench::measure([] { rs::run<false>(); }, 15, 1);
        bench::emit("tx", "scalar", "resample_192_to_226k4", ss, 192000, "samples_in");
#if defined(__ARM_NEON)
        static kern::cf ref[rs::NOUT];
        rs::run<false>();
        std::memcpy(ref, rs::ybuf_rs, sizeof(ref));
        rs::run<true>();
        double md = 0;
        for (int i = 0; i < rs::NOUT; i++) md = std::fmax(md, std::fmax(std::fabs(ref[i].re - rs::ybuf_rs[i].re), std::fabs(ref[i].im - rs::ybuf_rs[i].im)));
        bench::emit_value("tx", "neon", "resample_max_abs_diff_vs_scalar", md, "");
        auto sn = bench::measure([] { rs::run<true>(); }, 15, 1);
        bench::emit("tx", "neon", "resample_192_to_226k4", sn, 192000, "samples_in");
#endif
    }

    // ---- (d2) TX adapter 226.4 -> 192 kS/s, per second of output: (i) 64-QAM burst signal, (ii) CW-style constant tone
    {
        tx::build_burst<false>();
        for (int i = 0; i < ra::NIN + ra::T; i++) ra::xin[i] = i < 15 ? kern::cf{0.f, 0.f} : tx::out_burst[(i - 15) % tx::BURST_LEN];
        auto s1 = bench::measure([] { ra::run(); }, 15, 1);
        bench::emit("tx", "scalar", "resample_226k4_to_192", s1, ra::NOUT, "samples_out");
        for (int i = 0; i < ra::NIN + ra::T; i++) { double a = 2 * M_PI * 1000.0 * i / 226400.0; ra::xin[i] = {float(0.5 * std::cos(a)), float(0.5 * std::sin(a))}; }
        auto s2 = bench::measure([] { ra::run(); }, 15, 1);
        bench::emit("tx", "scalar", "resample_226k4_to_192_cw", s2, ra::NOUT, "samples_out");
    }

    // ---- (e) ACK and burst build ----
    {
        auto sa = bench::measure([] { tx::build_ack<false>(); }, 30, 5);
        bench::emit("tx", "scalar", "ack_build_8832", sa, tx::ACK_LEN, "samples");
        auto sb = bench::measure([] { tx::build_burst<false>(); }, 15, 1);
        bench::emit("tx", "scalar", "burst_build_7936B", sb, 7936, "bytes");
        bench::emit_value("tx", "scalar", "burst_build_samples", tx::BURST_LEN, "samples");
#if defined(__ARM_NEON)
        static kern::cf ref[tx::ACK_LEN];
        tx::build_ack<false>();
        std::memcpy(ref, tx::out_ack, sizeof(ref));
        tx::build_ack<true>();
        double md = 0;
        for (int i = 0; i < tx::ACK_LEN; i++) md = std::fmax(md, std::fmax(std::fabs(ref[i].re - tx::out_ack[i].re), std::fabs(ref[i].im - tx::out_ack[i].im)));
        bench::emit_value("tx", "neon", "ack_max_abs_diff_vs_scalar", md, "");
        auto san = bench::measure([] { tx::build_ack<true>(); }, 30, 5);
        bench::emit("tx", "neon", "ack_build_8832", san, tx::ACK_LEN, "samples");
        auto sbn = bench::measure([] { tx::build_burst<true>(); }, 15, 1);
        bench::emit("tx", "neon", "burst_build_7936B", sbn, 7936, "bytes");
#endif
    }

    // ---- criterion C pair: tail of one 500 B codeword + ACK build, back to back ----
    {
        auto sp = bench::measure([&] { tail_codeword(T, false); tx::build_ack<false>(); }, 30, 5);
        bench::emit("tx", "scalar", "tail500_plus_ack", sp, 500, "bytes");
#if defined(__ARM_NEON) && defined(HAVE_VITERBI_NEON)
        auto spn = bench::measure([&] { tail_codeword(T, true); tx::build_ack<true>(); }, 30, 5);
        bench::emit("tx", "neon", "tail500_plus_ack", spn, 500, "bytes");
#endif
    }
    (void)have_neon;
    return 0;
}
