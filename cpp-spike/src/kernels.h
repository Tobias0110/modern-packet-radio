// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Throwaway spike kernels (task 0035). Plain C++17, static storage, no allocation in timed loops.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>
#if defined(__ARM_NEON)
#include <arm_neon.h>
#endif

namespace kern {

struct cf {
    float re, im;
};

// ---------- naive radix-2 FFT (complex float), precomputed twiddles ----------
template <int N>
struct Fft {
    cf tw[N / 2];
    uint16_t rev[N];
    Fft() {
        const double pi = 3.14159265358979323846;
        for (int k = 0; k < N / 2; k++) {
            tw[k].re = float(std::cos(-2 * pi * k / N));
            tw[k].im = float(std::sin(-2 * pi * k / N));
        }
        int bits = 0;
        while ((1 << bits) < N) bits++;
        for (int i = 0; i < N; i++) {
            int r = 0;
            for (int b = 0; b < bits; b++)
                if (i & (1 << b)) r |= 1 << (bits - 1 - b);
            rev[i] = uint16_t(r);
        }
    }
    void run(const cf* in, cf* out) const {  // in != out
        for (int i = 0; i < N; i++) out[rev[i]] = in[i];
        for (int len = 2; len <= N; len <<= 1) {
            int half = len / 2, step = N / len;
            for (int i = 0; i < N; i += len) {
                for (int j = 0; j < half; j++) {
                    cf w = tw[j * step];
                    cf a = out[i + j], b = out[i + j + half];
                    float tr = b.re * w.re - b.im * w.im;
                    float ti = b.re * w.im + b.im * w.re;
                    out[i + j] = {a.re + tr, a.im + ti};
                    out[i + j + half] = {a.re - tr, a.im - ti};
                }
            }
        }
    }
};

// ---------- FIR: real taps on complex float input ----------
// y[i] = sum_k h[k] * x[i+k], i in [0, n). x has n + ntaps - 1 samples.
inline void fir_real_scalar(const cf* x, cf* y, int n, const float* h, int ntaps) {
    for (int i = 0; i < n; i++) {
        float ar = 0, ai = 0;
        for (int k = 0; k < ntaps; k++) {
            ar += h[k] * x[i + k].re;
            ai += h[k] * x[i + k].im;
        }
        y[i] = {ar, ai};
    }
}

// Loop order written for the auto-vectoriser: output index innermost over a block.
// Interleaved floats (re,im) treated as a plain float array of 2n values.
inline void fir_real_blocked(const float* x, float* y, int n, const float* h, int ntaps) {
    constexpr int B = 256;  // block of complex outputs, 512 floats = 2 kB accumulator
    float acc[2 * B];
    for (int i0 = 0; i0 < n; i0 += B) {
        int nb = (n - i0 < B) ? (n - i0) : B;
        for (int j = 0; j < 2 * nb; j++) acc[j] = 0;
        for (int k = 0; k < ntaps; k++) {
            const float hk = h[k];
            const float* xs = x + 2 * (i0 + k);
            for (int j = 0; j < 2 * nb; j++) acc[j] += hk * xs[j];
        }
        for (int j = 0; j < 2 * nb; j++) y[2 * i0 + j] = acc[j];
    }
}

#if defined(__ARM_NEON)
// Explicit NEON: two complex samples (4 floats) per q-register, one tap broadcast per vmla.
inline void fir_real_neon(const float* x, float* y, int n, const float* h, int ntaps) {
    int i = 0;
    for (; i + 4 <= n; i += 4) {  // 4 complex outputs = two accumulators
        float32x4_t a0 = vdupq_n_f32(0), a1 = vdupq_n_f32(0);
        const float* xs = x + 2 * i;
        for (int k = 0; k < ntaps; k++) {
            float32x4_t c = vdupq_n_f32(h[k]);
            a0 = vmlaq_f32(a0, vld1q_f32(xs + 2 * k), c);
            a1 = vmlaq_f32(a1, vld1q_f32(xs + 2 * k + 4), c);
        }
        vst1q_f32(y + 2 * i, a0);
        vst1q_f32(y + 2 * i + 4, a1);
    }
    for (; i < n; i++) {
        float ar = 0, ai = 0;
        for (int k = 0; k < ntaps; k++) {
            ar += h[k] * x[2 * (i + k)];
            ai += h[k] * x[2 * (i + k) + 1];
        }
        y[2 * i] = ar;
        y[2 * i + 1] = ai;
    }
}
#endif

// ---------- FIR: complex taps on complex float input ----------
inline void fir_cplx_scalar(const cf* x, cf* y, int n, const cf* h, int ntaps) {
    for (int i = 0; i < n; i++) {
        float ar = 0, ai = 0;
        for (int k = 0; k < ntaps; k++) {
            ar += h[k].re * x[i + k].re - h[k].im * x[i + k].im;
            ai += h[k].re * x[i + k].im + h[k].im * x[i + k].re;
        }
        y[i] = {ar, ai};
    }
}

// planar (split re / im) version, inner loop over outputs: auto-vectoriser friendly
inline void fir_cplx_planar(const float* xr, const float* xi, float* yr, float* yi, int n,
                            const cf* h, int ntaps) {
    for (int i = 0; i < n; i++) yr[i] = yi[i] = 0;
    for (int k = 0; k < ntaps; k++) {
        const float hr = h[k].re, hi = h[k].im;
        const float* a = xr + k;
        const float* b = xi + k;
        for (int i = 0; i < n; i++) {
            yr[i] += hr * a[i] - hi * b[i];
            yi[i] += hr * b[i] + hi * a[i];
        }
    }
}

// ---------- Viterbi K=7 (133, 171 octal), rate 1/2, 64 states ----------
// state s = last 6 input bits; reg = (u << 6) | s; next = reg >> 1. Outputs parity(reg & g).
constexpr int VS = 64;
inline int parity7(unsigned v) { return __builtin_parity(v); }

struct ViterbiTables {
    uint8_t out[VS][2];  // expected output pair index (2 bits) for (next state ns, predecessor b)
    ViterbiTables() {
        for (int ns = 0; ns < VS; ns++)
            for (int b = 0; b < 2; b++) {
                int s = ((ns & 31) << 1) | b;
                int u = ns >> 5;
                unsigned reg = unsigned((u << 6) | s);
                out[ns][b] = uint8_t(parity7(reg & 0133) * 2 + parity7(reg & 0171));
            }
    }
};

inline void viterbi_encode(const uint8_t* bits, int n, int8_t* llr /*2n, +-amp*/, int amp) {
    unsigned s = 0;
    for (int i = 0; i < n; i++) {
        unsigned reg = (unsigned(bits[i]) << 6) | s;
        int o0 = parity7(reg & 0133), o1 = parity7(reg & 0171);
        llr[2 * i] = int8_t(o0 ? -amp : amp);  // LLR > 0: bit 0 likely
        llr[2 * i + 1] = int8_t(o1 ? -amp : amp);
        s = reg >> 1;
    }
}

// Float metrics. dec: n uint64 words (one decision bit per state). Returns best state.
inline int viterbi_f32(const ViterbiTables& T, const int8_t* llr, int n, uint64_t* dec,
                       uint8_t* out_bits) {
    float pm[2][VS];
    for (int s = 0; s < VS; s++) pm[0][s] = (s == 0) ? 0.f : 1e6f;
    int cur = 0;
    for (int t = 0; t < n; t++) {
        float l0 = llr[2 * t], l1 = llr[2 * t + 1];
        float c[4] = {-l0 - l1, -l0 + l1, l0 - l1, l0 + l1};  // index = out0*2+out1
        const float* o = pm[cur];
        float* nn = pm[cur ^ 1];
        uint64_t d = 0;
        for (int ns = 0; ns < VS; ns++) {
            int s0 = (ns & 31) << 1;
            float a = o[s0] + c[T.out[ns][0]];
            float b = o[s0 + 1] + c[T.out[ns][1]];
            bool pick = b < a;
            nn[ns] = pick ? b : a;
            d |= uint64_t(pick) << ns;
        }
        dec[t] = d;
        cur ^= 1;
        float m = pm[cur][0];  // normalise (keeps the floats small)
        for (int s = 0; s < VS; s++) pm[cur][s] -= m;
    }
    int best = 0;
    for (int s = 1; s < VS; s++)
        if (pm[cur][s] < pm[cur][best]) best = s;
    int ns = best;
    for (int t = n - 1; t >= 0; t--) {
        out_bits[t] = uint8_t(ns >> 5);
        int b = int((dec[t] >> ns) & 1);
        ns = ((ns & 31) << 1) | b;
    }
    return best;
}

// int16 metrics, normalised every step by subtracting the metric of state 0.
inline int viterbi_i16(const ViterbiTables& T, const int8_t* llr, int n, uint64_t* dec,
                       uint8_t* out_bits, int16_t* pm_out = nullptr) {
    int16_t pm[2][VS];
    for (int s = 0; s < VS; s++) pm[0][s] = (s == 0) ? 0 : 4000;
    int cur = 0;
    for (int t = 0; t < n; t++) {
        int l0 = llr[2 * t], l1 = llr[2 * t + 1];
        int16_t c[4] = {int16_t(-l0 - l1), int16_t(-l0 + l1), int16_t(l0 - l1), int16_t(l0 + l1)};
        const int16_t* o = pm[cur];
        int16_t* nn = pm[cur ^ 1];
        uint64_t d = 0;
        for (int ns = 0; ns < VS; ns++) {
            int s0 = (ns & 31) << 1;
            int16_t a = int16_t(o[s0] + c[T.out[ns][0]]);
            int16_t b = int16_t(o[s0 + 1] + c[T.out[ns][1]]);
            bool pick = b < a;
            nn[ns] = pick ? b : a;
            d |= uint64_t(pick) << ns;
        }
        dec[t] = d;
        cur ^= 1;
        int16_t m = pm[cur][0];
        for (int s = 0; s < VS; s++) pm[cur][s] = int16_t(pm[cur][s] - m);
    }
    if (pm_out)
        for (int s = 0; s < VS; s++) pm_out[s] = pm[cur][s];
    int best = 0;
    for (int s = 1; s < VS; s++)
        if (pm[cur][s] < pm[cur][best]) best = s;
    int ns = best;
    for (int t = n - 1; t >= 0; t--) {
        out_bits[t] = uint8_t(ns >> 5);
        int b = int((dec[t] >> ns) & 1);
        ns = ((ns & 31) << 1) | b;
    }
    return best;
}

#if defined(__ARM_NEON) || defined(__ARM_NEON__)
// NEON int16 Viterbi (task 0061 item 2b, ADR 0017): add-compare-select on 8 states per 128-bit register,
// saturating adds (vqaddq_s16), the same tie rule (take b only if b < a) and the same per-step normalisation
// (subtract the metric of state 0) as viterbi_i16; decisions packed to one uint64 per step; traceback scalar.
// Next states ns = 8g .. 8g+7 (g = 0..7) read predecessors o[16(g&3) .. 16(g&3)+15]: even = branch 0, odd = branch 1.
struct ViterbiNeonTables {
    uint16_t m0[8][2][8], m1[8][2][8];  // per group, branch, lane: 0xFFFF if that output bit is 1
    ViterbiNeonTables(const ViterbiTables& T) {
        for (int g = 0; g < 8; g++)
            for (int b = 0; b < 2; b++)
                for (int j = 0; j < 8; j++) {
                    int o = T.out[8 * g + j][b];
                    m0[g][b][j] = (o & 2) ? 0xFFFF : 0;
                    m1[g][b][j] = (o & 1) ? 0xFFFF : 0;
                }
    }
};

inline int viterbi_i16_neon(const ViterbiTables& T, const ViterbiNeonTables& N, const int8_t* llr, int n,
                            uint64_t* dec, uint8_t* out_bits, int16_t* pm_out = nullptr) {
    (void)T;  // same signature as viterbi_i16; the masks come from N
    alignas(16) int16_t pm[2][VS];
    for (int s = 0; s < VS; s++) pm[0][s] = (s == 0) ? 0 : 4000;
    uint16x8_t M0[8][2], M1[8][2];
    for (int g = 0; g < 8; g++)
        for (int b = 0; b < 2; b++) { M0[g][b] = vld1q_u16(N.m0[g][b]); M1[g][b] = vld1q_u16(N.m1[g][b]); }
    static const uint8_t wbits[8] = {1, 2, 4, 8, 16, 32, 64, 128};
    const uint8x8_t W = vld1_u8(wbits);
    int cur = 0;
    for (int t = 0; t < n; t++) {
        // c[idx] = (out0 ? l0 : -l0) + (out1 ? l1 : -l1), idx = out0*2+out1, as in viterbi_i16
        const int16x8_t l0 = vdupq_n_s16(int16_t(llr[2 * t])), nl0 = vnegq_s16(l0);
        const int16x8_t l1 = vdupq_n_s16(int16_t(llr[2 * t + 1])), nl1 = vnegq_s16(l1);
        const int16_t* o = pm[cur];
        int16_t* nn = pm[cur ^ 1];
        uint8_t db[8];
        for (int h = 0; h < 4; h++) {
            int16x8x2_t p = vld2q_s16(o + 16 * h);  // val[0] even predecessors, val[1] odd
            for (int g = h; g < 8; g += 4) {
                int16x8_t c0 = vaddq_s16(vbslq_s16(M0[g][0], l0, nl0), vbslq_s16(M1[g][0], l1, nl1));
                int16x8_t c1 = vaddq_s16(vbslq_s16(M0[g][1], l0, nl0), vbslq_s16(M1[g][1], l1, nl1));
                int16x8_t a = vqaddq_s16(p.val[0], c0);
                int16x8_t b = vqaddq_s16(p.val[1], c1);
                uint16x8_t pick = vcltq_s16(b, a);
                vst1q_s16(nn + 8 * g, vbslq_s16(pick, b, a));
                uint8x8_t pb = vand_u8(vmovn_u16(pick), W);
                pb = vpadd_u8(pb, pb); pb = vpadd_u8(pb, pb); pb = vpadd_u8(pb, pb);
                db[g] = vget_lane_u8(pb, 0);
            }
        }
        uint64_t d = 0;
        for (int g = 0; g < 8; g++) d |= uint64_t(db[g]) << (8 * g);
        dec[t] = d;
        cur ^= 1;
        const int16x8_t m = vdupq_n_s16(pm[cur][0]);
        for (int k = 0; k < VS; k += 8) vst1q_s16(pm[cur] + k, vsubq_s16(vld1q_s16(pm[cur] + k), m));
    }
    if (pm_out)
        for (int s = 0; s < VS; s++) pm_out[s] = pm[cur][s];
    int best = 0;
    for (int s = 1; s < VS; s++)
        if (pm[cur][s] < pm[cur][best]) best = s;
    int ns = best;
    for (int t = n - 1; t >= 0; t--) {
        out_bits[t] = uint8_t(ns >> 5);
        int b = int((dec[t] >> ns) & 1);
        ns = ((ns & 31) << 1) | b;
    }
    return best;
}
#define HAVE_VITERBI_NEON 1
#endif

// ---------- Hermitian positive definite solve (Cholesky), complex, planar re / im ----------
// A (N x N, row major, lower triangle used and overwritten by L), b overwritten by the solution.
template <class T, int N>
inline bool chol_solve(T* Are, T* Aim, T* bre, T* bim) {
    for (int j = 0; j < N; j++) {
        T d = Are[j * N + j];
        for (int k = 0; k < j; k++)
            d -= Are[j * N + k] * Are[j * N + k] + Aim[j * N + k] * Aim[j * N + k];
        if (!(d > 0)) return false;
        T ljj = std::sqrt(d);
        Are[j * N + j] = ljj;
        Aim[j * N + j] = 0;
        T inv = T(1) / ljj;
        for (int i = j + 1; i < N; i++) {
            T sr = Are[i * N + j], si = Aim[i * N + j];
            for (int k = 0; k < j; k++) {  // s -= L[i,k] * conj(L[j,k])
                T ar = Are[i * N + k], ai = Aim[i * N + k];
                T br = Are[j * N + k], bi = Aim[j * N + k];
                sr -= ar * br + ai * bi;
                si -= ai * br - ar * bi;
            }
            Are[i * N + j] = sr * inv;
            Aim[i * N + j] = si * inv;
        }
    }
    for (int i = 0; i < N; i++) {  // L y = b
        T sr = bre[i], si = bim[i];
        for (int k = 0; k < i; k++) {
            sr -= Are[i * N + k] * bre[k] - Aim[i * N + k] * bim[k];
            si -= Are[i * N + k] * bim[k] + Aim[i * N + k] * bre[k];
        }
        bre[i] = sr / Are[i * N + i];
        bim[i] = si / Are[i * N + i];
    }
    for (int i = N - 1; i >= 0; i--) {  // L^H x = y
        T sr = bre[i], si = bim[i];
        for (int k = i + 1; k < N; k++) {
            T lr = Are[k * N + i], li = -Aim[k * N + i];
            sr -= lr * bre[k] - li * bim[k];
            si -= lr * bim[k] + li * bre[k];
        }
        bre[i] = sr / Are[i * N + i];
        bim[i] = si / Are[i * N + i];
    }
    return true;
}

}  // namespace kern
