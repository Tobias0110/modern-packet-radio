// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Receiver proxy functions shared by bench_pipeline, bench_tx and bench_concurrent (task 0061; moved out of bench_pipeline.cpp
// without changing the work). Plain kernels on synthetic data: a proxy that replays the work, not a receiver. Everything is
// `inline` (one translation unit per program). Operation counts and their sources: see the comments below and in bench_pipeline.cpp.
#pragma once
#include <cmath>
#if defined(__ARM_NEON)
#include <arm_neon.h>
#endif
#include "bench.h"
#include "kernels.h"
#ifdef HAVE_PFFFT
extern "C" {
#include "pffft.h"
}
#endif

using kern::cf;
constexpr int FS = 226400;
constexpr int NIN = FS + 256;
inline cf xin[NIN], ybuf[NIN];
inline float h125[125], h81[81];
inline float decim_out[2 * (FS / 4 + 8)];
inline float pw[FS / 4 + 8], csum[FS / 4 + 8];

constexpr int NFFT_PER_S = 3996;  // 4.09 M points / 1024
inline kern::Fft<1024> nfft;
inline cf fft_out[1024];

inline void fir_best(const cf* x, cf* y, int n, const float* h, int nt) {
#if defined(__ARM_NEON)
    kern::fir_real_neon((const float*)x, (float*)y, n, h, nt);
#else
    kern::fir_real_blocked((const float*)x, (float*)y, n, h, nt);
#endif
}

inline void blanker_pass() {  // detector (226 k) + band power (453 k): three passes of simple per-sample work
    float ema = 0, mx = 0;
    int ev = 0;
    for (int pass = 0; pass < 3; pass++)
        for (int i = 0; i < FS; i++) {
            float p = xin[i].re * xin[i].re + xin[i].im * xin[i].im;
            ema += 0.01f * (p - ema);
            if (p > 8 * ema) ev++;
            mx = p > mx ? p : mx;
        }
    static float s;
    s = ema + mx + float(ev);
    bench::sink(&s);
}

inline void decim_pass() {  // 81-tap real FIR on complex input, 4:1
    int n = FS / 4;
    for (int o = 0; o < n; o++) {
        float ar = 0, ai = 0;
        const cf* x = xin + 4 * o;
        for (int k = 0; k < 81; k++) {
            ar += h81[k] * x[k].re;
            ai += h81[k] * x[k].im;
        }
        decim_out[2 * o] = ar;
        decim_out[2 * o + 1] = ai;
    }
    bench::sink(decim_out);
}

inline void edges_pass() {  // power of decimated samples, cumulative sums, window ratio
    int n = FS / 4;
    float c = 0;
    for (int i = 0; i < n; i++) {
        pw[i] = decim_out[2 * i] * decim_out[2 * i] + decim_out[2 * i + 1] * decim_out[2 * i + 1];
        c += pw[i];
        csum[i] = c;
    }
    int w = 16, peaks = 0;
    for (int i = 2 * w; i < n; i++) {
        float a = csum[i] - csum[i - w], b = csum[i - w] - csum[i - 2 * w];
        if (a > 1.15f * b) peaks++;
    }
    static float s;
    s = float(peaks);
    bench::sink(&s);
}

inline void mf_pass() { fir_best(xin, ybuf, 94000, h81, 81); bench::sink(ybuf); }
inline void chfilter_pass() { fir_best(xin, ybuf, FS, h125, 125); bench::sink(ybuf); }

inline void fft_naive_pass() {
    for (int i = 0; i < NFFT_PER_S; i++) {
        nfft.run(xin + (i * 64) % (FS - 1024), fft_out);
    }
    bench::sink(fft_out);
}

#ifdef HAVE_PFFFT
inline PFFFT_Setup* psetup;
inline float *pin, *pout, *pwork;
inline void fft_pffft_pass() {
    for (int i = 0; i < NFFT_PER_S; i++) {
        const float* src = (const float*)(xin + (i * 64) % (FS - 1024));
        std::memcpy(pin, src, sizeof(float) * 2048);  // pffft needs aligned input
        pffft_transform_ordered(psetup, pin, pout, pwork, PFFFT_FORWARD);
    }
    bench::sink(pout);
}
#endif


// ---- gated idle search + fused decimating filter (task 0061 item 2a) ----
// Operation counts per second of noise input at 226.4 kS/s, from analysis/results/idle_load_0054/ops.json
// ("per_s" of the variants fused, fused+gateB, fused+gateD; doc docs/cpp-port/idle-load-0054.md section 2 and 4).
// One MAC = 2 flop, a real filter on complex data = 2 real MACs per output and tap.
//   rank_fft_points  102604.8 (all variants)                      -> 50 x 2048-point FFTs
//   fused        : fft_points 4299737.6, mf_macs 18413795.4, gate none
//   fused+gateB  : gate_mf_macs 5804251.8, gate_fft_points 945491.2 (64-point), fft_points 165241.6, mf_macs 6050783.7
//   fused+gateD  : gate_mf_macs 5804251.8, gate_fft_points 945491.2 (64-point), fft_points 513964.8, mf_macs 7494861.3
// fft_points of the search includes the ranking points (idle_load_0054.py line 270-272): search points =
// fft_points - 102604.8, evaluated by the study as 128-point FFTs (5 N log2 N with N = 128). The proxy replays them as
// 128-point complex FFTs (the existing idle_second proxy used 1024-point FFTs: 3996 x 1024 = 4.09 M points).
// Matched filter of the search: 129 taps (study), outputs = mf_macs / (129 * 2).
struct GateWork {
    const char* name;
    double gate_mf_macs, gate_fft_points, fft_points, mf_macs;
};
constexpr double RANK_FFT_POINTS = 102604.8;
constexpr int GATE_MF_OUT = 367;  // outputs per hypothesis (study, section 2 table)
inline float h129[129];
inline cf gate_in[GATE_MF_OUT + 129 + 8], gate_out[GATE_MF_OUT + 8];

inline void fused_pass() {  // 125-tap real filter on complex input, evaluated at every 4th output only
    int n = FS / 4;
    for (int o = 0; o < n; o++) {
        float ar = 0, ai = 0;
        const cf* x = xin + 4 * o;
        for (int k = 0; k < 125; k++) {
            ar += h125[k] * x[k].re;
            ai += h125[k] * x[k].im;
        }
        decim_out[2 * o] = ar;
        decim_out[2 * o + 1] = ai;
    }
    bench::sink(decim_out);
}

// ---- NEON variant of the fused filter (task 0062 item 4a) ----
// Same 125-tap real filter, 4:1, on interleaved complex floats. Coefficients are duplicated (h0,h0,h1,h1) and padded to
// 126 taps (zero), so one vld1q (2 complex samples) and one vmla per 2 taps; four outputs in flight for latency hiding.
// Float summation order differs from the scalar one (not bit-exact).
inline void fused_pass_scalar_to(const cf* x0, float* out, int n) {
    for (int o = 0; o < n; o++) {
        float ar = 0, ai = 0;
        const cf* x = x0 + 4 * o;
        for (int k = 0; k < 125; k++) {
            ar += h125[k] * x[k].re;
            ai += h125[k] * x[k].im;
        }
        out[2 * o] = ar;
        out[2 * o + 1] = ai;
    }
}
inline float h125d[126 * 2];
inline void fused_neon_init() {
    for (int k = 0; k < 126; k++) {
        float v = k < 125 ? h125[k] : 0.0f;
        h125d[2 * k] = v;
        h125d[2 * k + 1] = v;
    }
}
inline void fused_pass_neon_to(const cf* x0, float* out, int n) {  // n multiple of 4 outputs; reads x0[4n+124]
#if defined(__ARM_NEON)
    for (int o = 0; o < n; o += 4) {
        const float* x = (const float*)(x0 + 4 * o);
        float32x4_t a0 = vdupq_n_f32(0), a1 = a0, a2 = a0, a3 = a0;
        for (int k = 0; k < 126; k += 2) {
            float32x4_t h = vld1q_f32(h125d + 2 * k);
            a0 = vmlaq_f32(a0, h, vld1q_f32(x + 2 * k));
            a1 = vmlaq_f32(a1, h, vld1q_f32(x + 8 + 2 * k));
            a2 = vmlaq_f32(a2, h, vld1q_f32(x + 16 + 2 * k));
            a3 = vmlaq_f32(a3, h, vld1q_f32(x + 24 + 2 * k));
        }
        vst1_f32(out + 2 * o,     vadd_f32(vget_low_f32(a0), vget_high_f32(a0)));
        vst1_f32(out + 2 * o + 2, vadd_f32(vget_low_f32(a1), vget_high_f32(a1)));
        vst1_f32(out + 2 * o + 4, vadd_f32(vget_low_f32(a2), vget_high_f32(a2)));
        vst1_f32(out + 2 * o + 6, vadd_f32(vget_low_f32(a3), vget_high_f32(a3)));
    }
#else
    fused_pass_scalar_to(x0, out, n);
#endif
}
inline void fused_pass_neon() {
    fused_pass_neon_to(xin, decim_out, FS / 4);
    bench::sink(decim_out);
}

// n outputs of a 129-tap real filter on complex data in chunks of at most 367 outputs
inline void mf129(double outputs) {
    long left = long(outputs + 0.5);
    while (left > 0) {
        int n = left > GATE_MF_OUT ? GATE_MF_OUT : int(left);
        fir_best(gate_in, gate_out, n, h129, 129);
        left -= n;
    }
    bench::sink(gate_out);
}

#ifdef HAVE_PFFFT
// complex PFFFT of size N, count transforms per call; pffft minimum complex size is checked in main (16 with SIMD)
struct PfSetup {
    int n = 0;
    PFFFT_Setup* s = nullptr;
    float *in = nullptr, *out = nullptr, *work = nullptr;
    void init(int nn) {
        n = nn;
        s = pffft_new_setup(n, PFFFT_COMPLEX);
        in = (float*)pffft_aligned_malloc(sizeof(float) * 2 * n);
        out = (float*)pffft_aligned_malloc(sizeof(float) * 2 * n);
        work = (float*)pffft_aligned_malloc(sizeof(float) * 2 * n);
    }
    void run(long count) {
        for (long i = 0; i < count; i++) {
            std::memcpy(in, (const float*)(xin + (i * 64) % (FS - 2048)), sizeof(float) * 2 * n);
            pffft_transform_ordered(s, in, out, work, PFFFT_FORWARD);
        }
        bench::sink(out);
    }
};
inline PfSetup pf64, pf128, pf2048;
#endif

// ---- burst pieces ----
constexpr int SYMS = 14716, BITS = 64000;
inline cf eq_in[SYMS + 32], eq_out[SYMS];
inline cf eq_h[15];
inline int8_t llr_buf[2 * BITS];
inline uint8_t dbits[BITS];
inline uint64_t dec[BITS];
inline int8_t demap_out[6 * SYMS];
inline float Xre[64 * 15], Xim[64 * 15], yre[64], yim[64];
inline float wr[15], wi[15];

inline void train_once() {
    static float Are[225], Aim[225];
    for (int i = 0; i < 15; i++)
        for (int j = 0; j <= i; j++) {
            float sr = 0, si = 0;
            for (int k = 0; k < 64; k++) {
                float ar = Xre[k * 15 + i], ai = -Xim[k * 15 + i], br = Xre[k * 15 + j], bi = Xim[k * 15 + j];
                sr += ar * br - ai * bi;
                si += ar * bi + ai * br;
            }
            Are[i * 15 + j] = sr + (i == j ? 0.1f : 0.f);
            Aim[i * 15 + j] = si;
        }
    for (int i = 0; i < 15; i++) {
        float sr = 0, si = 0;
        for (int k = 0; k < 64; k++) {
            float ar = Xre[k * 15 + i], ai = -Xim[k * 15 + i];
            sr += ar * yre[k] - ai * yim[k];
            si += ar * yim[k] + ai * yre[k];
        }
        wr[i] = sr;
        wi[i] = si;
    }
    kern::chol_solve<float, 15>(Are, Aim, wr, wi);
    bench::sink(wr);
}

inline void eq_apply(int n) { kern::fir_cplx_scalar(eq_in, eq_out, n, eq_h, 15); bench::sink(eq_out); }

inline void demap64(int n) {  // max-log style piecewise-linear 8-PAM Gray LLRs, int8 output
    for (int i = 0; i < n; i++) {
        float v[2] = {eq_in[i].re * 3.2f, eq_in[i].im * 3.2f};
        for (int a = 0; a < 2; a++) {
            float y = v[a], ay = std::fabs(y);
            float l0 = y, l1 = 4.f - ay, l2 = 2.f - std::fabs(ay - 4.f);
            auto q = [](float l) { l *= 16.f; return int8_t(l > 127.f ? 127 : (l < -127.f ? -127 : int(l))); };
            demap_out[6 * i + 3 * a] = q(l0);
            demap_out[6 * i + 3 * a + 1] = q(l1);
            demap_out[6 * i + 3 * a + 2] = q(l2);
        }
    }
    bench::sink(demap_out);
}

inline void viterbi_n(const kern::ViterbiTables& T, int n) { kern::viterbi_i16(T, llr_buf, n, dec, dbits); bench::sink(dbits); }
#ifdef HAVE_VITERBI_NEON
// NEON Viterbi (task 0061 item 2b; bit-exact against viterbi_i16, checked in bench_viterbi)
inline void viterbi_n_neon(const kern::ViterbiTables& T, int n) {
    static kern::ViterbiNeonTables NT(T);
    kern::viterbi_i16_neon(T, NT, llr_buf, n, dec, dbits);
    bench::sink(dbits);
}
#endif

// ---- data initialisation (same generator order as the former main of bench_pipeline) ----
inline void proxy_init_base(bench::Rng& r) {
    for (int i = 0; i < NIN; i++) xin[i] = {r.uni(), r.uni()};
    for (int k = 0; k < 125; k++) h125[k] = r.uni() * 0.1f;
    for (int k = 0; k < 81; k++) h81[k] = r.uni() * 0.1f;
    for (int i = 0; i < SYMS + 32; i++) eq_in[i] = {r.uni(), r.uni()};
    for (int k = 0; k < 15; k++) eq_h[k] = {r.uni() * 0.1f, r.uni() * 0.1f};
    for (int i = 0; i < 64 * 15; i++) { Xre[i] = r.uni(); Xim[i] = r.uni(); }
    for (int i = 0; i < 64; i++) { yre[i] = r.uni(); yim[i] = r.uni(); }
    for (int i = 0; i < 2 * BITS; i++) llr_buf[i] = int8_t((r.next() & 127) - 64);
}
inline void proxy_init_gate(bench::Rng& r) {
    for (int k = 0; k < 129; k++) h129[k] = r.uni() * 0.1f;
    for (int i = 0; i < GATE_MF_OUT + 129 + 8; i++) gate_in[i] = {r.uni(), r.uni()};
}

// ---- tail of a burst: one training, equalizer 800, demap 800, Viterbi 4000 steps (one 500 B codeword) ----
inline void tail_codeword(const kern::ViterbiTables& T, bool neon) {
    train_once();
    eq_apply(800);
    demap64(800);
#ifdef HAVE_VITERBI_NEON
    if (neon) { viterbi_n_neon(T, 4000); return; }
#endif
    (void)neon;
    viterbi_n(T, 4000);
}

// ---- whole burst decode proxy (7936 B 64-QAM 5/6): matched filter 118 000 samples, 50 trainings, 3 equalizer passes, demap,
// Viterbi 64 000 steps (counts: docs/cpp-port/performance-budget.md burst model) ----
inline void burst_decode(const kern::ViterbiTables& T, bool neon) {
    fir_best(xin, ybuf, 118000, h81, 81);
    for (int i = 0; i < 50; i++) train_once();
    eq_apply(SYMS); eq_apply(SYMS); eq_apply(SYMS);
    demap64(SYMS);
#ifdef HAVE_VITERBI_NEON
    if (neon) { viterbi_n_neon(T, BITS); return; }
#endif
    (void)neon;
    viterbi_n(T, BITS);
}

#ifdef HAVE_PFFFT
inline void proxy_init_pffft() {
    psetup = pffft_new_setup(1024, PFFFT_COMPLEX);
    pin = (float*)pffft_aligned_malloc(sizeof(float) * 2048);
    pout = (float*)pffft_aligned_malloc(sizeof(float) * 2048);
    pwork = (float*)pffft_aligned_malloc(sizeof(float) * 2048);
}
inline void proxy_init_gated() {
    pf64.init(64); pf128.init(128); pf2048.init(2048);
}
inline void rank_fft() { pf2048.run(long(RANK_FFT_POINTS / 2048 + 0.5)); }
// one second of the gated idle search with the fused filter (work set of GateWork w), as the former lambda `whole`
inline void idle_whole(const GateWork& w, bool neon_fused = false) {
    const double mf_out = w.mf_macs / (129 * 2);
    const double gmf_out = w.gate_mf_macs / (129 * 2);
    const long n128 = long((w.fft_points - RANK_FFT_POINTS) / 128 + 0.5);
    const long n64 = long(w.gate_fft_points / 64 + 0.5);
    blanker_pass(); if (neon_fused) fused_pass_neon(); else fused_pass(); edges_pass();
    rank_fft();
    if (n64) { mf129(gmf_out); pf64.run(n64); }
    mf129(mf_out); pf128.run(n128);
}
inline const GateWork GATE_B_NEONFUSED = {"pffft_fusedneon_gateB", 5804251.8, 945491.2, 165241.6, 6050783.7};
inline const GateWork GATE_D_NEONFUSED = {"pffft_fusedneon_gateD", 5804251.8, 945491.2, 513964.8, 7494861.3};
inline const GateWork GATE_B = {"pffft_fused_gateB", 5804251.8, 945491.2, 165241.6, 6050783.7};
#endif

// accuracy of fused_pass_neon_to against the scalar one: blocks of random input, returns max |diff| / RMS(scalar output)
inline double fused_neon_accuracy(bench::Rng& r, int blocks, int n_out = 64) {
    static cf xb[4 * 64 + 128];
    static float o1[2 * 64], o2[2 * 64];
    double worst = 0;
    for (int b = 0; b < blocks; b++) {
        float amp = (b % 3 == 0) ? 1.0f : (b % 3 == 1 ? 1e-3f : 100.0f);
        for (int i = 0; i < 4 * n_out + 128; i++) xb[i] = {amp * r.uni(), amp * r.uni()};
        fused_pass_scalar_to(xb, o1, n_out);
        fused_pass_neon_to(xb, o2, n_out);
        double md = 0, e = 0;
        for (int i = 0; i < 2 * n_out; i++) {
            md = std::fmax(md, std::fabs(double(o1[i]) - o2[i]));
            e += double(o1[i]) * o1[i];
        }
        double rms = std::sqrt(e / (2 * n_out));
        worst = std::fmax(worst, rms > 0 ? md / rms : 0);
    }
    return worst;
}
