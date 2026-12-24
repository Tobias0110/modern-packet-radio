// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Transmitter and front-end resampler proxies (task 0061 items 2d and 2e). Throwaway spike code, not the modem.
// Replays the WORK of the Python transmitter (sounder/frame_v1.py build_burst, modem/fec.py encode_block) on synthetic data:
//   * ACK = header-only burst, base rate, 32 samples/symbol: preamble 64 Frank symbols + header (22 B = 176 bits + 6 tail,
//     QPSK 1/2, 364 coded bits, 182 symbols, 13 + 1 pilots every 16 -> 196 symbols) = 260 symbols, RRC alpha 0.2 span 16 symbols
//     with Kaiser window beta 6 (513 taps at 32 sps, TX default since task 0047), length 260*32 + 512 = 8832 samples
//     (frame_v1.py: end_base = len(base) * BASE_SPS + len(h_base) - 1; the 196 comes from pilot_mask / insert_pilots, line 81-102).
//     Raised-cosine ramp over the outer 4 symbols (128 samples) at both ends, then a scale to a given RMS (power pass + multiply).
//   * burst 7936 B user, 64-QAM 5/6 at 28.3 ksym/s (8 samples/symbol, RRC 129 taps): 16 codewords of 500 B on the air (496 B
//     + CRC-32), scrambler PRBS-15, K=7 (133,171) encode of 4000 + 6 tail bits, puncture 5/6, interleave, Gray 64-QAM,
//     36 training symbols, pilot every 16th symbol (856 + 1 pilots), shaped and added onto the header segment at the Python offset
//     (start = p_train - span * sps / 2).  = 118 440 samples = 0.523 s.
// Not replayed (negligible): Header.pack() and CRC-16 of 22 bytes, ramp-table generation, int16 conversion for the I2S chip
// (Python has none), CRC-32 and scrambler ARE replayed (small).
// Each bit is one byte (as the Python arrays); everything is static, no allocation in the timed functions.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>
#include "kernels.h"

namespace tx {
using kern::cf;
constexpr int FSD = 226400;
constexpr int SPS_B = 32, SPS_P = 8, SPAN = 16, TPH = 17;  // taps per phase of the 513 / 129 tap RRC: 16 + 1 (the +1 is zero except phase 0)
constexpr int HST = 18;                                       // row stride of the polyphase table (floats), 8-byte aligned rows

inline double bessel_i0(double x) {
    double s = 1, t = 1;
    for (int k = 1; k < 60; k++) { t *= (x / (2 * k)) * (x / (2 * k)); s += t; }
    return s;
}
inline double kaiser_w(int n, int N, double beta) {  // numpy.kaiser(N, beta)[n]
    double r = 2.0 * n / (N - 1) - 1.0;
    return bessel_i0(beta * std::sqrt(1 - r * r)) / bessel_i0(beta);
}

// sounder/pulse.py rrc() with the Kaiser window of frame_v1._rrc (beta 6), unit energy; length span*sps + 1
inline void make_rrc(int sps, int span, double alpha, double beta, double* h) {
    const int N = span * sps + 1;
    double e = 0;
    for (int i = 0; i < N; i++) {
        double t = double(i - span * sps / 2) / sps, v;
        if (std::fabs(t) < 1e-9) v = 1 - alpha + 4 * alpha / M_PI;
        else if (std::fabs(std::fabs(4 * alpha * t) - 1) < 1e-9)
            v = alpha / std::sqrt(2.0) * ((1 + 2 / M_PI) * std::sin(M_PI / (4 * alpha)) + (1 - 2 / M_PI) * std::cos(M_PI / (4 * alpha)));
        else
            v = (std::sin(M_PI * t * (1 - alpha)) + 4 * alpha * t * std::cos(M_PI * t * (1 + alpha))) / (M_PI * t * (1 - (4 * alpha * t) * (4 * alpha * t)));
        h[i] = v * kaiser_w(i, N, beta);
        e += h[i] * h[i];
    }
    for (int i = 0; i < N; i++) h[i] /= std::sqrt(e);
}

// ---- polyphase upsampler (symbols -> samples), complex symbols, real taps, 17 taps per output ----
// out[n] += sum_t sp[k + t] * hr[p][t], n = k*sps + p, hr[p][t] = h[p + (16 - t) * sps]; sp has 16 leading zeros.
inline float hr32[SPS_B * HST], hr8[SPS_P * HST];
inline void make_poly(const double* h, int sps, float* hr) {
    std::memset(hr, 0, sizeof(float) * sps * HST);
    const int N = SPAN * sps + 1;
    for (int p = 0; p < sps; p++)
        for (int t = 0; t < TPH; t++) {
            int idx = p + (16 - t) * sps;
            hr[p * HST + t] = idx < N ? float(h[idx]) : 0.f;
        }
}

inline void dot17_scalar(const cf* x, const float* h, cf* y) {
    float ar = 0, ai = 0;
    for (int t = 0; t < TPH; t++) { ar += h[t] * x[t].re; ai += h[t] * x[t].im; }
    y->re += ar;
    y->im += ai;
}
#if defined(__ARM_NEON)
// q registers: two complex samples per register, the two taps broadcast to (h0 h0 h1 h1); 8 q-MACs + one d-MAC for tap 16
inline void dot17_neon(const cf* x, const float* h, cf* y) {
    const float* xs = (const float*)x;
    float32x4_t a0 = vdupq_n_f32(0), a1 = vdupq_n_f32(0);
    for (int t = 0; t < 16; t += 4) {
        float32x2_t h01 = vld1_f32(h + t), h23 = vld1_f32(h + t + 2);
        float32x4_t c0 = vcombine_f32(vdup_lane_f32(h01, 0), vdup_lane_f32(h01, 1));
        float32x4_t c1 = vcombine_f32(vdup_lane_f32(h23, 0), vdup_lane_f32(h23, 1));
        a0 = vmlaq_f32(a0, vld1q_f32(xs + 2 * t), c0);
        a1 = vmlaq_f32(a1, vld1q_f32(xs + 2 * t + 4), c1);
    }
    float32x4_t q = vaddq_f32(a0, a1);
    float32x2_t d = vadd_f32(vget_low_f32(q), vget_high_f32(q));
    d = vmla_n_f32(d, vld1_f32(xs + 32), h[16]);
    float* yp = (float*)y;
    vst1_f32(yp, vadd_f32(vld1_f32(yp), d));
}
#endif
template <bool NEON>
inline void shape_add(const cf* sp, int nsym, const float* hr, int sps, cf* out) {
    const int nout = nsym * sps + SPAN * sps;
    int n = 0;
    for (int k = 0; n < nout; k++)
        for (int p = 0; p < sps && n < nout; p++, n++) {
#if defined(__ARM_NEON)
            if (NEON) { dot17_neon(sp + k, hr + p * HST, out + n); continue; }
#endif
            dot17_scalar(sp + k, hr + p * HST, out + n);
        }
}

// ---- bits and symbols ----
inline uint32_t crc_tab[256];
inline float ramp_tab[128];
inline uint16_t perm_hdr[364], perm_pay[4808];
inline cf qpsk_tab[4], qam64_tab[64];
inline cf pilot_bpsk[511], pilot_64[511];
inline cf preamble[64], training[36];
inline uint8_t user_bytes[7936], framed[8000], bits_all[64000], mother[8012], punct[4808], inter[4808], hdr_bits[176];
inline cf hdr_syms[196], hsp[16 + 260 + 32], psp[16 + 36 + 13689 + 32];
constexpr int ACK_LEN = 260 * SPS_B + SPAN * SPS_B;                      // 8832
constexpr int PAY_START = SPAN * SPS_B / 2 + 260 * SPS_B - SPAN * SPS_P / 2;  // p_train - span * sps_p / 2 = 8576 - 64 = 8512
constexpr int BURST_LEN = PAY_START + (36 + 13689) * SPS_P + SPAN * SPS_P;  // 118 440
inline cf out_ack[ACK_LEN + 8], out_burst[BURST_LEN + 8];

inline void make_perm(uint16_t* p, int n) {  // xorshift32 Fisher-Yates (seed "modm" as ADR 0018; the exact permutation is irrelevant for timing)
    unsigned s = 0x6D6F646D;
    for (int i = 0; i < n; i++) p[i] = uint16_t(i);
    for (int i = n - 1; i > 0; i--) {
        s ^= s << 13; s ^= s >> 17; s ^= s << 5;
        int j = int(s % unsigned(i + 1));
        uint16_t t = p[i]; p[i] = p[j]; p[j] = t;
    }
}

inline void init() {
    static double h32[SPAN * SPS_B + 1], h8[SPAN * SPS_P + 1];
    make_rrc(SPS_B, SPAN, 0.2, 6.0, h32);
    make_rrc(SPS_P, SPAN, 0.2, 6.0, h8);
    make_poly(h32, SPS_B, hr32);
    make_poly(h8, SPS_P, hr8);
    for (unsigned i = 0; i < 256; i++) { uint32_t c = i; for (int k = 0; k < 8; k++) c = (c & 1) ? (c >> 1) ^ 0xEDB88320u : c >> 1; crc_tab[i] = c; }
    for (int i = 0; i < 128; i++) ramp_tab[i] = float(0.5 - 0.5 * std::cos(M_PI * (i + 0.5) / 128));
    make_perm(perm_hdr, 364);
    make_perm(perm_pay, 4808);
    const float s2 = float(1 / std::sqrt(2.0));
    for (int i = 0; i < 4; i++) qpsk_tab[i] = {(i & 2) ? -s2 : s2, (i & 1) ? -s2 : s2};
    static const int lv[8] = {-7, -5, -1, -3, 7, 5, 1, 3};  // 3-bit Gray -> PAM level (b0 = MSB)
    const float n42 = float(1 / std::sqrt(42.0));
    for (int i = 0; i < 64; i++) qam64_tab[i] = {lv[i >> 3] * n42, lv[i & 7] * n42};
    // PRBS-9 pilot signs, corner amplitude on the diagonal (frame_v1.pilot_values)
    unsigned r = 0x1FF;
    const float c64 = float(std::sqrt(2.0) * 7 * n42), cq = 1.0f;
    for (int i = 0; i < 511; i++) {
        unsigned b = ((r >> 8) ^ (r >> 4)) & 1;
        r = ((r << 1) | b) & 0x1FF;
        float sg = b ? -1.f : 1.f;
        pilot_bpsk[i] = {sg * cq * s2, sg * cq * s2};
        pilot_64[i] = {sg * c64 * s2, sg * c64 * s2};
    }
    for (int k = 0; k < 64; k++) { double a = 2 * M_PI * (k / 8) * (k % 8) / 8; preamble[k] = {float(std::cos(a)), float(std::sin(a))}; }
    for (int k = 0; k < 36; k++) { double a = 2 * M_PI * (k / 6) * (k % 6) / 6; training[k] = {float(std::cos(a)), float(std::sin(a))}; }
    unsigned s = 12345;
    for (int i = 0; i < 7936; i++) { s ^= s << 13; s ^= s >> 17; s ^= s << 5; user_bytes[i] = uint8_t(s); }
    for (int i = 0; i < 176; i++) { s ^= s << 13; s ^= s >> 17; s ^= s << 5; hdr_bits[i] = uint8_t(s & 1); }
}

// K = 7 (133,171) encode of n info bits plus 6 tail zeros -> 2 (n + 6) bits
inline int conv_encode(const uint8_t* b, int n, uint8_t* o) {
    unsigned st = 0;
    for (int i = 0; i < n + 6; i++) {
        unsigned reg = (unsigned(i < n ? b[i] : 0) << 6) | st;
        o[2 * i] = uint8_t(__builtin_parity(reg & 0133));
        o[2 * i + 1] = uint8_t(__builtin_parity(reg & 0171));
        st = reg >> 1;
    }
    return 2 * (n + 6);
}
inline int puncture_56(const uint8_t* in, int n, uint8_t* out) {  // pattern (1,1,1,0,0,1,1,0,0,1)
    static const uint8_t m[10] = {1, 1, 1, 0, 0, 1, 1, 0, 0, 1};
    int o = 0;
    for (int i = 0; i < n; i++) if (m[i % 10]) out[o++] = in[i];
    return o;
}
// pad to whole symbols, gather by the interleaver, map; returns the number of symbols
inline int map_bits(const uint8_t* b, int nb, const uint16_t* perm, int bps, const cf* tab, cf* out) {
    int ns = (nb + bps - 1) / bps;  // the last symbol is padded with zero bits
    for (int i = 0; i < ns; i++) {
        unsigned idx = 0;
        for (int k = 0; k < bps; k++) {
            int j = i * bps + k;
            idx = (idx << 1) | (j < nb ? b[perm[j]] : 0u);
        }
        out[i] = tab[idx];
    }
    return ns;
}
inline int insert_pilots(const cf* data, int nd, const cf* pil, cf* out) {  // pilot before data 0, 15, 30, ...; one closing pilot
    int o = 0, pi = 0;
    for (int i = 0; i < nd; i++) {
        if (i % 15 == 0) out[o++] = pil[pi++ % 511];
        out[o++] = data[i];
    }
    out[o++] = pil[pi++ % 511];
    return o;
}

// header segment into hsp (16 leading zeros, 260 symbols at amplitude a_h = sqrt(32 / 16))
inline void header_symbols() {
    static cf d[182];
    int nb = conv_encode(hdr_bits, 176, mother);  // 364 bits, QPSK 1/2: no puncturing
    int ns = map_bits(mother, nb, perm_hdr, 2, qpsk_tab, d);
    int np = insert_pilots(d, ns, pilot_bpsk, hdr_syms);  // 196
    const float a = 1.41421356f;
    std::memset(hsp, 0, sizeof(hsp));
    for (int i = 0; i < 64; i++) hsp[16 + i] = {preamble[i].re * a, preamble[i].im * a};
    for (int i = 0; i < np; i++) hsp[16 + 64 + i] = {hdr_syms[i].re * a, hdr_syms[i].im * a};
}

// ramp, then scale to unit RMS (power pass, one multiply pass) as build_burst(rms_dbfs=...)
inline void ramp_scale(cf* x, int n, int nr0, int nr1) {
    for (int i = 0; i < nr0; i++) { float g = ramp_tab[i * 128 / nr0]; x[i].re *= g; x[i].im *= g; }
    for (int i = 0; i < nr1; i++) { float g = ramp_tab[i * 128 / nr1]; x[n - 1 - i].re *= g; x[n - 1 - i].im *= g; }
    float p = 0;
    for (int i = 0; i < n; i++) p += x[i].re * x[i].re + x[i].im * x[i].im;
    float g = 1.0f / std::sqrt(p / n);
    for (int i = 0; i < n; i++) { x[i].re *= g; x[i].im *= g; }
}

template <bool NEON>
inline void build_ack() {  // 8832 samples
    header_symbols();
    std::memset(out_ack, 0, sizeof(cf) * ACK_LEN);
    shape_add<NEON>(hsp, 260, hr32, SPS_B, out_ack);
    ramp_scale(out_ack, ACK_LEN, 128, 128);
    static float sk;
    sk = out_ack[100].re;
    bench::sink(&sk);
}

template <bool NEON>
inline void build_burst() {  // 7936 B 64-QAM 5/6
    // frame_payload: 16 codewords = 496 B + CRC-32 (table driven)
    for (int c = 0; c < 16; c++) {
        const uint8_t* u = user_bytes + 496 * c;
        uint32_t crc = 0xFFFFFFFFu;
        for (int i = 0; i < 496; i++) crc = crc_tab[(crc ^ u[i]) & 0xFF] ^ (crc >> 8);
        crc = ~crc;
        std::memcpy(framed + 500 * c, u, 496);
        for (int k = 0; k < 4; k++) framed[500 * c + 496 + k] = uint8_t(crc >> (24 - 8 * k));
    }
    // scrambler: PRBS-15 (x^15 + x^14 + 1), bit serial, XOR on unpacked bits
    unsigned reg = 0x7ACE;
    for (int i = 0; i < 8000; i++)
        for (int k = 0; k < 8; k++) {
            unsigned b = ((reg >> 14) ^ (reg >> 13)) & 1;
            reg = ((reg << 1) | b) & 0x7FFF;
            bits_all[8 * i + k] = uint8_t(((framed[i] >> (7 - k)) & 1) ^ b);
        }
    // 16 x: encode, puncture 5/6, interleave + map 64-QAM (802 symbols per codeword)
    static cf data[16 * 802];
    int nd = 0;
    for (int c = 0; c < 16; c++) {
        int nm = conv_encode(bits_all + 4000 * c, 4000, mother);  // 8012
        int np = puncture_56(mother, nm, punct);                   // 4808
        nd += map_bits(punct, np, perm_pay, 6, qam64_tab, data + 802 * c);
    }
    static cf pay[13689 + 8];
    int npay = insert_pilots(data, nd, pilot_64, pay);  // 12832 + 856 + 1 = 13689
    std::memset(psp, 0, sizeof(psp));
    const float a = 0.70710678f;  // sqrt(8 / 16)
    for (int i = 0; i < 36; i++) psp[16 + i] = {training[i].re * a, training[i].im * a};
    for (int i = 0; i < npay; i++) psp[16 + 36 + i] = {pay[i].re * a, pay[i].im * a};
    header_symbols();
    std::memset(out_burst, 0, sizeof(cf) * BURST_LEN);
    shape_add<NEON>(hsp, 260, hr32, SPS_B, out_burst);
    shape_add<NEON>(psp, 36 + npay, hr8, SPS_P, out_burst + PAY_START);
    ramp_scale(out_burst, BURST_LEN, 128, 32);
    static float sk;
    sk = out_burst[100].re;
    bench::sink(&sk);
}

}  // namespace tx

// ---------------------------------------------------------------- front-end resampler 192 kS/s -> 226.4 kS/s
// Polyphase L/M = 283/240 (226400 / 192000 = 283 / 240, already reduced). Prototype: Kaiser-windowed sinc at the up rate
// 192 000 * 283 = 54.336 MS/s, 16 taps per phase = 4528 taps in total, beta 9, cut-off 58 kHz (middle of the transition 20 ... 96 kHz).
// Design check in Python (scipy, scratch): passband (<= 20 kHz) ripple 0.001 dB, stopband 96 ... 172 kHz at least -89 dB.
// Per output sample: 16 complex MACs with a real tap = 32 real MAC = 64 flop; 226 400 outputs/s = 14.5 Mflop/s (7.2 MMAC/s).
// The budget note (docs/cpp-port/idle-load-0054.md) for 250 -> 226.4: about 22 taps, 20 Mflop/s; scipy resample_poly(283, 240) would use
// half_len = 10 * max(L, M) = 2830 -> 5661 taps, 20 (padded 21) taps per phase: 80-84 flop per output, 18-19 Mflop/s.
namespace rs {
using kern::cf;
constexpr int L = 283, M = 240, T = 16, NOUT = 226400, NIN = 192000;
inline float hp[L * T];                    // hp[ph][t] = h[ph + (15 - t) * L]: oldest input sample first
inline uint16_t ph_tab[L], off_tab[L];     // per output of one period: phase and input index offset
inline cf xbuf[NIN + T], ybuf_rs[NOUT + 8];

inline void init(bench::Rng& r) {
    static double h[L * T];
    const double fc = 58e3 / (192e3 * L), beta = 9.0;
    const int N = L * T;
    for (int i = 0; i < N; i++) {
        double n = i - (N - 1) / 2.0, x = 2 * fc * n;
        double s = std::fabs(x) < 1e-12 ? 1.0 : std::sin(M_PI * x) / (M_PI * x);
        h[i] = 2 * fc * s * tx::kaiser_w(i, N, beta) * L;
    }
    for (int ph = 0; ph < L; ph++)
        for (int t = 0; t < T; t++) hp[ph * T + t] = float(h[ph + (T - 1 - t) * L]);
    for (int n = 0; n < L; n++) { ph_tab[n] = uint16_t((n * M) % L); off_tab[n] = uint16_t((n * M) / L); }
    for (int i = 0; i < NIN + T; i++) xbuf[i] = {r.uni(), r.uni()};
}
template <bool NEON>
inline void run() {  // 192 000 input -> 226 400 output
    for (int per = 0; per < NIN / M; per++) {
        const cf* xb = xbuf + per * M;
        cf* yo = ybuf_rs + per * L;
        for (int n = 0; n < L; n++) {
            const cf* x = xb + off_tab[n];  // x[0..15] = input samples i0 - 15 .. i0 (xbuf has 15 samples of history)
            const float* h = hp + ph_tab[n] * T;
#if defined(__ARM_NEON)
            if (NEON) {
                const float* xs = (const float*)x;
                float32x4_t a0 = vdupq_n_f32(0), a1 = vdupq_n_f32(0);
                for (int t = 0; t < T; t += 4) {
                    float32x2_t h01 = vld1_f32(h + t), h23 = vld1_f32(h + t + 2);
                    a0 = vmlaq_f32(a0, vld1q_f32(xs + 2 * t), vcombine_f32(vdup_lane_f32(h01, 0), vdup_lane_f32(h01, 1)));
                    a1 = vmlaq_f32(a1, vld1q_f32(xs + 2 * t + 4), vcombine_f32(vdup_lane_f32(h23, 0), vdup_lane_f32(h23, 1)));
                }
                float32x4_t q = vaddq_f32(a0, a1);
                vst1_f32((float*)(yo + n), vadd_f32(vget_low_f32(q), vget_high_f32(q)));
                continue;
            }
#endif
            float ar = 0, ai = 0;
            for (int t = 0; t < T; t++) { ar += h[t] * x[t].re; ai += h[t] * x[t].im; }
            yo[n] = {ar, ai};
        }
    }
    bench::sink(ybuf_rs);
}
}  // namespace rs

// ---------------------------------------------------------------- TX adapter 226.4 kS/s -> 192 kS/s (task 0063 item 3a)
// Polyphase L/M = 240/283 (192000 / 226400 = 240 / 283, reduced). Up rate 226 400 * 240 = 54.336 MS/s (same as the RX adapter).
// Prototype: Kaiser-windowed sinc, beta 9, 16 taps per output = 240 * 16 = 3840 taps in total (3840 = L * T, ph + k * 240 for k = 0..15),
// cut-off 56.5 kHz at the up rate (middle of the transition 17 ... 96 kHz: channel +-17 kHz, output Nyquist 96 kHz).
// Kaiser estimate: transition width = (A - 8) / (2.285 * 2 pi * 3839) * 54.336e6 = 81 kHz for A = 90 dB, so the stop band starts about
// at 96 kHz; input content 96 ... 113.2 kHz (which would fold to 78.8 ... 96 kHz) is attenuated by the stop band, the folded part is
// the weak spot of this design (see the --check numbers of bench_tx). Gain L is folded into the taps (DC gain 1).
// Per output sample: 16 complex MACs with a real tap; 192 000 outputs/s. Group delay 8 input samples (35 us).
// Input buffer convention as rs: 15 samples of history in front, real sample j at xin[15 + j]; one period = 240 outputs from 283 inputs.
namespace ra {
using kern::cf;
constexpr int L = 240, M = 283, T = 16, NOUT = 192000, NIN = 226400;
constexpr int PERIODS = NOUT / L;  // 800
inline float hp[L * T];
inline uint16_t ph_tab[L], off_tab[L];
inline cf xin[NIN + T + 300], yout[NOUT + 8];

inline void init_taps() {
    static double h[L * T];
    const double fc = 56.5e3 / (226400.0 * L), beta = 9.0;
    const int N = L * T;
    for (int i = 0; i < N; i++) {
        double n = i - (N - 1) / 2.0, x = 2 * fc * n;
        double s = std::fabs(x) < 1e-12 ? 1.0 : std::sin(M_PI * x) / (M_PI * x);
        h[i] = 2 * fc * s * tx::kaiser_w(i, N, beta) * L;
    }
    for (int ph = 0; ph < L; ph++)
        for (int t = 0; t < T; t++) hp[ph * T + t] = float(h[ph + (T - 1 - t) * L]);
    for (int n = 0; n < L; n++) { ph_tab[n] = uint16_t((n * M) % L); off_tab[n] = uint16_t((n * M) / L); }
}
// periods * 240 outputs from xi (history included, periods * 283 + 15 samples readable)
inline void run_n(const cf* xi, cf* yo, int periods) {
    for (int per = 0; per < periods; per++) {
        const cf* xb = xi + per * M;
        cf* y = yo + per * L;
        for (int n = 0; n < L; n++) {
            const cf* x = xb + off_tab[n];
            const float* h = hp + ph_tab[n] * T;
            float ar = 0, ai = 0;
            for (int t = 0; t < T; t++) { ar += h[t] * x[t].re; ai += h[t] * x[t].im; }
            y[n] = {ar, ai};
        }
    }
    bench::sink(yo);
}
inline void run() { run_n(xin, yout, PERIODS); bench::sink(yout); }  // one second of output
}  // namespace ra
