// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
/* Task 0068 item 1: wrapping 16-bit Viterbi path metrics against the non-wrapping reference.
 * Compiled at run time by analysis/viterbi_wrap_0068.py (shared library, ctypes). Not shipped, not a port kernel.
 *
 * Specification followed: sim/viterbi_int.py (bit-exact model of the integer decoder, task 0034): K=7 (133,171), 64 states,
 * LLR > 0 means bit 0, punctured positions 0, branch metric bm[2A+B] = {a+b, a-b, b-a, -a-b} (= 2 x float metric), maximising
 * path metric, strict tie rule (the upper predecessor wins only if c1 > c0), termination in state 0 (traceback from 0).
 * Traceback from the best state (as the spike kernel does) is compared too.
 * Variants: REF (int32, no normalisation), WRAP (uint16 add, signed 16-bit difference compare, no normalisation),
 * NORM1 and NORM32 (int16 saturating add, plain signed compare, subtract the maximum every 1 / 32 steps).
 * Soft input chain for the noise class: encode, puncture, interleave (ADR 0018), Gray QAM, AWGN, exact max-log LLR,
 * deinterleave, depuncture, adaptive 8 bit quantisation (target 0.5, round half to even, +-127) as in sim/viterbi_int.py.
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define KINFO 4000            /* 496 user bytes + CRC-32 */
#define NSTEP (KINFO + 6)
#define NLLR (2 * NSTEP)
static int INIT_PEN = 16384;  /* start metric of the 63 unreachable states: -INIT_PEN (sim/viterbi_int.py: pm_min / 2); vw_set_init_pen() */
#define NMODE 11

static const int MODE_BPS[NMODE] = {2, 2, 2, 2, 4, 4, 4, 4, 6, 6, 6};
static const int MODE_RATE[NMODE] = {0, 1, 2, 3, 0, 1, 2, 3, 1, 2, 3};            /* index into PATTERN */
static const double MODE_THR_DB[NMODE] = {3.04, 4.81, 5.60, 6.55, 8.83, 10.83, 11.90, 13.10, 16.15, 17.48, 18.75}; /* ADR 0014, PER 10 % */
static const int PAT_LEN[4] = {2, 4, 6, 10};
static const int PATTERN[4][10] = {{1, 1}, {1, 1, 1, 0}, {1, 1, 1, 0, 0, 1}, {1, 1, 1, 0, 0, 1, 1, 0, 0, 1}};

/* ---------------- trellis ---------------- */
static uint8_t P0[64], P1[64], O0[64], O1[64];
static int tab_ready = 0;
static int parity7(unsigned v) { return __builtin_parity(v); }
static void init_tab(void) {
    if (tab_ready) return;
    for (int ns = 0; ns < 64; ns++) {
        int u = ns >> 5;
        P0[ns] = (uint8_t)((ns & 31) << 1);
        P1[ns] = (uint8_t)(P0[ns] | 1);
        unsigned r0 = (unsigned)((u << 6) | P0[ns]), r1 = (unsigned)((u << 6) | P1[ns]);
        O0[ns] = (uint8_t)(2 * parity7(r0 & 0133) + parity7(r0 & 0171));
        O1[ns] = (uint8_t)(2 * parity7(r1 & 0133) + parity7(r1 & 0171));
    }
    tab_ready = 1;
}

/* ---------------- rng ---------------- */
typedef struct { uint64_t s[4]; } rng_t;
static uint64_t splitmix(uint64_t *x) {
    uint64_t z = (*x += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}
static void rng_seed(rng_t *r, uint64_t seed) { for (int i = 0; i < 4; i++) r->s[i] = splitmix(&seed); }
static inline uint64_t rotl(uint64_t x, int k) { return (x << k) | (x >> (64 - k)); }
static inline uint64_t rng_u64(rng_t *r) {
    uint64_t res = rotl(r->s[1] * 5, 7) * 9, t = r->s[1] << 17;
    r->s[2] ^= r->s[0]; r->s[3] ^= r->s[1]; r->s[1] ^= r->s[2]; r->s[0] ^= r->s[3]; r->s[2] ^= t; r->s[3] = rotl(r->s[3], 45);
    return res;
}
static inline uint32_t rng_below(rng_t *r, uint32_t n) { return (uint32_t)(((rng_u64(r) >> 32) * (uint64_t)n) >> 32); }
static inline double rng_unif(rng_t *r) { return ((rng_u64(r) >> 11) + 0.5) * (1.0 / 9007199254740992.0); }
static double rng_gauss(rng_t *r) { return sqrt(-2.0 * log(rng_unif(r))) * cos(6.283185307179586 * rng_unif(r)); }

/* ---------------- encoder / puncturing / interleaver ---------------- */
static void encode(const uint8_t *info, uint8_t *coded) { /* coded[2t], coded[2t+1] = A, B bits; 6 tail zeros */
    unsigned s = 0;
    for (int t = 0; t < NSTEP; t++) {
        unsigned u = t < KINFO ? info[t] : 0;
        unsigned reg = (u << 6) | s;
        coded[2 * t] = (uint8_t)parity7(reg & 0133);
        coded[2 * t + 1] = (uint8_t)parity7(reg & 0171);
        s = reg >> 1;
    }
}
static inline int kept(int rate, int i) { return PATTERN[rate][i % PAT_LEN[rate]]; }

int vw_interleaver(int n, int *perm) { /* ADR 0018; exported for the test */
    uint32_t st;
    st = (0x6D6F646Du + (uint32_t)n); if (!st) st = 1;
    for (int k = 0; k < 8; k++) { st ^= st << 13; st ^= st >> 17; st ^= st << 5; }
    for (int i = 0; i < n; i++) perm[i] = i;
    for (int i = n - 1; i > 0; i--) {
        st ^= st << 13; st ^= st >> 17; st ^= st << 5;
        int j = (int)(st % (uint32_t)(i + 1));
        int tmp = perm[i]; perm[i] = perm[j]; perm[j] = tmp;
    }
    return n;
}

/* Gray QAM max-log LLR at one symbol: y (re, im), noise var nv; llr[bps] in bit order I bits then Q bits (MSB first). */
static void qam_llr(double yr, double yi, double nv, int bps, double *llr) {
    int m = bps / 2, L = 1 << m;
    double norm = sqrt(2.0 * (L * L - 1) / 3.0);
    for (int ax = 0; ax < 2; ax++) {
        double y = ax ? yi : yr;
        double m0[3], m1[3];
        for (int i = 0; i < m; i++) m0[i] = m1[i] = 1e300;
        for (int idx = 0; idx < L; idx++) {
            double lv = (2 * idx - (L - 1)) / norm, d = (y - lv) * (y - lv);
            int gray = idx ^ (idx >> 1);
            for (int i = 0; i < m; i++) {
                if ((gray >> (m - 1 - i)) & 1) { if (d < m1[i]) m1[i] = d; } else { if (d < m0[i]) m0[i] = d; }
            }
        }
        for (int i = 0; i < m; i++) llr[ax * m + i] = (m1[i] - m0[i]) / nv;
    }
}
static double qam_level(int idx, int L) { return (2 * idx - (L - 1)) / sqrt(2.0 * (L * L - 1) / 3.0); }

static void noise_llr(rng_t *r, int mode, double snr_db, const uint8_t *coded, int8_t *q) {
    int rate = MODE_RATE[mode], bps = MODE_BPS[mode], m = bps / 2, L = 1 << m;
    static int perm[NLLR]; static int perm_n = -1, perm_mode = -1;
    uint8_t pb[NLLR]; int pidx[NLLR]; int n = 0;
    for (int i = 0; i < NLLR; i++) if (kept(rate, i)) { pb[n] = coded[i]; pidx[n] = i; n++; }
    if (perm_mode != mode) { vw_interleaver(n, perm); perm_mode = mode; perm_n = n; }
    (void)perm_n;
    int nsym = (n + bps - 1) / bps;
    double nv = pow(10.0, -snr_db / 10.0), sd = sqrt(nv / 2.0);
    static double lx[NLLR + 8];  /* llr in interleaved (tx) order */
    for (int s = 0; s < nsym; s++) {
        int bits[6] = {0, 0, 0, 0, 0, 0};
        for (int j = 0; j < bps; j++) { int k = s * bps + j; bits[j] = k < n ? pb[perm[k]] : 0; }
        double sym[2];
        for (int ax = 0; ax < 2; ax++) {  /* Gray label -> level index */
            int g = 0; for (int i = 0; i < m; i++) g = (g << 1) | bits[ax * m + i];
            int idx = g; for (int sh = 1; sh < m; sh <<= 1) idx ^= idx >> sh;  /* inverse Gray */
            sym[ax] = qam_level(idx, L);
        }
        double l[6];
        qam_llr(sym[0] + sd * rng_gauss(r), sym[1] + sd * rng_gauss(r), nv, bps, l);
        for (int j = 0; j < bps; j++) lx[s * bps + j] = l[j];
    }
    double full[NLLR]; memset(full, 0, sizeof full);
    for (int k = 0; k < n; k++) full[pidx[perm[k] ]] = lx[k];  /* deinterleave: value k belongs to punctured position perm[k] */
    double sum = 0; int nz = 0;
    for (int i = 0; i < NLLR; i++) if (full[i] != 0.0) { sum += fabs(full[i]); nz++; }
    double mean = nz ? sum / nz : 0, scale = mean > 0 ? 0.5 * 127.0 / mean : 1.0;
    for (int i = 0; i < NLLR; i++) {
        double v = nearbyint(full[i] * scale);
        q[i] = (int8_t)(v > 127 ? 127 : (v < -127 ? -127 : v));
    }
}

/* ---------------- decoders ---------------- */
typedef struct {
    uint64_t dec[NSTEP];
    int32_t pm[64];          /* final metrics (REF: absolute; WRAP: low 16 bits meaningful; NORM: relative) */
    uint8_t b0[NSTEP], bb[NSTEP]; /* traceback from state 0 / from best state */
    int32_t spread;          /* REF: max over t >= 5 of (max - min) pm */
    int32_t cmp_all, cmp_late; /* REF: max |c1 - c0| over all steps / over t >= 6 */
    int32_t sat;             /* NORM: saturation events */
} dres_t;

static void traceback(const uint64_t *dec, int start, uint8_t *bits) {
    int ns = start;
    for (int t = NSTEP - 1; t >= 0; t--) { bits[t] = (uint8_t)(ns >> 5); ns = ((ns & 31) << 1) | (int)((dec[t] >> ns) & 1); }
}
static inline void branch(const int8_t *q, int t, int32_t *bm) {
    int a = q[2 * t], b = q[2 * t + 1];
    bm[0] = a + b; bm[1] = a - b; bm[2] = b - a; bm[3] = -a - b;
}

static void dec_ref(const int8_t *q, dres_t *R) {
    int32_t pm[64], nw[64], bm[4];
    for (int s = 0; s < 64; s++) pm[s] = s ? -INIT_PEN : 0;
    R->spread = R->cmp_all = R->cmp_late = 0;
    for (int t = 0; t < NSTEP; t++) {
        branch(q, t, bm);
        uint64_t d = 0;
        for (int ns = 0; ns < 64; ns++) {
            int32_t c0 = pm[P0[ns]] + bm[O0[ns]], c1 = pm[P1[ns]] + bm[O1[ns]], df = c1 - c0;
            int32_t ad = df < 0 ? -df : df;
            if (ad > R->cmp_all) R->cmp_all = ad;
            if (t >= 6 && ad > R->cmp_late) R->cmp_late = ad;
            int sel = df > 0;
            nw[ns] = sel ? c1 : c0;
            d |= (uint64_t)sel << ns;
        }
        R->dec[t] = d;
        memcpy(pm, nw, sizeof pm);
        if (t >= 5) {
            int32_t mx = pm[0], mn = pm[0];
            for (int s = 1; s < 64; s++) { if (pm[s] > mx) mx = pm[s]; if (pm[s] < mn) mn = pm[s]; }
            if (mx - mn > R->spread) R->spread = mx - mn;
        }
    }
    memcpy(R->pm, pm, sizeof pm);
    int best = 0;
    for (int s = 1; s < 64; s++) if (pm[s] > pm[best]) best = s;
    traceback(R->dec, 0, R->b0); traceback(R->dec, best, R->bb);
}

static void dec_wrap(const int8_t *q, dres_t *R) {
    uint16_t pm[64], nw[64]; int32_t bm[4]; uint16_t bu[4];
    for (int s = 0; s < 64; s++) pm[s] = (uint16_t)(s ? -INIT_PEN : 0);
    for (int t = 0; t < NSTEP; t++) {
        branch(q, t, bm);
        for (int i = 0; i < 4; i++) bu[i] = (uint16_t)bm[i];
        uint64_t d = 0;
        for (int ns = 0; ns < 64; ns++) {
            uint16_t c0 = (uint16_t)(pm[P0[ns]] + bu[O0[ns]]), c1 = (uint16_t)(pm[P1[ns]] + bu[O1[ns]]);
            int sel = (int16_t)(uint16_t)(c1 - c0) > 0;
            nw[ns] = sel ? c1 : c0;
            d |= (uint64_t)sel << ns;
        }
        R->dec[t] = d;
        memcpy(pm, nw, sizeof pm);
    }
    int best = 0;
    for (int s = 0; s < 64; s++) R->pm[s] = pm[s];
    for (int s = 1; s < 64; s++) if ((int16_t)(uint16_t)(pm[s] - pm[best]) > 0) best = s;
    traceback(R->dec, 0, R->b0); traceback(R->dec, best, R->bb);
}

static inline int16_t sat16(int v, int32_t *cnt) {
    if (v > 32767) { (*cnt)++; return 32767; }
    if (v < -32768) { (*cnt)++; return -32768; }
    return (int16_t)v;
}
static void dec_norm(const int8_t *q, int N, dres_t *R) {
    int16_t pm[64], nw[64]; int32_t bm[4];
    for (int s = 0; s < 64; s++) pm[s] = (int16_t)(s ? -INIT_PEN : 0);
    R->sat = 0;
    for (int t = 0; t < NSTEP; t++) {
        branch(q, t, bm);
        uint64_t d = 0;
        for (int ns = 0; ns < 64; ns++) {
            int16_t c0 = sat16(pm[P0[ns]] + bm[O0[ns]], &R->sat), c1 = sat16(pm[P1[ns]] + bm[O1[ns]], &R->sat);
            int sel = c1 > c0;
            nw[ns] = sel ? c1 : c0;
            d |= (uint64_t)sel << ns;
        }
        R->dec[t] = d;
        memcpy(pm, nw, sizeof pm);
        if ((t + 1) % N == 0) {
            int16_t mx = pm[0];
            for (int s = 1; s < 64; s++) if (pm[s] > mx) mx = pm[s];
            for (int s = 0; s < 64; s++) pm[s] = sat16((int)pm[s] - mx, &R->sat);
        }
    }
    for (int s = 0; s < 64; s++) R->pm[s] = pm[s];
    int best = 0;
    for (int s = 1; s < 64; s++) if (pm[s] > pm[best]) best = s;
    traceback(R->dec, 0, R->b0); traceback(R->dec, best, R->bb);
}

/* exported single-codeword decoders for the cross-check test: out_bits (NSTEP), variant 0 REF 1 WRAP 2 NORM1 3 NORM32 */
void vw_decode(const int8_t *q, int variant, uint8_t *out_bits, int best_state) {
    init_tab();
    static dres_t R;
    if (variant == 0) dec_ref(q, &R); else if (variant == 1) dec_wrap(q, &R); else dec_norm(q, variant == 2 ? 1 : 32, &R);
    memcpy(out_bits, best_state ? R.bb : R.b0, NSTEP);
}

/* ---------------- test cases ---------------- */
enum { C_ALT, C_ZERO, C_WRONG, C_RIGHT, C_ERASE, C_SEGMENT, C_UNIFORM, C_RANDSIGN, C_NOISE, C_EXTRA, NCLASS };
static void apply_mask(int rate, int8_t *q) { for (int i = 0; i < NLLR; i++) if (!kept(rate, i)) q[i] = 0; }
static inline int8_t sgn_of(const uint8_t *c, int i, int wrong) { return (int8_t)(((c[i] ? -127 : 127)) * (wrong ? -1 : 1)); }

/* stats layout, per cell: see ST_* */
enum { ST_N, ST_DEC_W, ST_BITS0_W, ST_BITSB_W, ST_MET_W, ST_DEC_N1, ST_BITS0_N1, ST_BITSB_N1, ST_MET_N1, ST_DEC_N32, ST_BITS0_N32,
       ST_BITSB_N32, ST_MET_N32, ST_SAT_N1, ST_SAT_N32, ST_SPREAD_MAX, ST_CMP_ALL, ST_CMP_LATE, ST_REF_ERR, ST_NONTRIV, ST_NSTAT };

static int sat_cw_n1 = 0;
void vw_set_init_pen(int p) { INIT_PEN = p; }
int vw_nstat(void) { return ST_NSTAT; }
int vw_nclass(void) { return NCLASS; }
int vw_nstep(void) { return NSTEP; }

/* One input codeword of class cls (the 10 classes of task 0068): random info bits, encoded, then the soft values q (zeros at the
 * punctured positions). Shared by vw_run_cell and vw_run_cell_check (task 0070 item 5a), so both see the same inputs for a seed. */
static void make_input(rng_t *rp, int mode, int cls, int w, uint8_t *info, uint8_t *coded, int8_t *q) {
    rng_t r = *rp;
    int rate = MODE_RATE[mode];
    uint8_t coded2[NLLR], info2[KINFO];
    for (int i = 0; i < KINFO; i++) info[i] = (uint8_t)(rng_u64(&r) >> 63);
    encode(info, coded);
    switch (cls) {
    case C_ALT: { int k = 0; for (int i = 0; i < NLLR; i++) q[i] = kept(rate, i) ? (int8_t)((k++ & 1) ? -127 : 127) : 0; break; }
    case C_ZERO: memset(q, 0, NLLR); break;
    case C_WRONG: for (int i = 0; i < NLLR; i++) q[i] = sgn_of(coded, i, 1); apply_mask(rate, q); break;
    case C_RIGHT: for (int i = 0; i < NLLR; i++) q[i] = sgn_of(coded, i, 0); apply_mask(rate, q); break;
    case C_ERASE: {
        for (int i = 0; i < NLLR; i++) q[i] = sgn_of(coded, i, 0);
        int pos = 0;
        while (pos < NLLR) {
            int run = 1 + (int)rng_below(&r, 300), ty = (int)rng_below(&r, 3);
            for (int i = pos; i < pos + run && i < NLLR; i++) { if (ty == 1) q[i] = 0; else if (ty == 2) q[i] = (int8_t)-q[i]; }
            pos += run;
        }
        apply_mask(rate, q); break; }
    case C_SEGMENT: {
        for (int i = 0; i < KINFO; i++) info2[i] = (uint8_t)(rng_u64(&r) >> 63);
        encode(info2, coded2);
        int pos = 0;
        while (pos < NLLR) {
            int run = 2 + (int)rng_below(&r, 79), ty = (int)rng_below(&r, 7);
            for (int i = pos; i < pos + run && i < NLLR; i++) {
                int8_t v;
                switch (ty) { case 0: v = sgn_of(coded, i, 0); break; case 1: v = sgn_of(coded, i, 1); break;
                case 2: v = sgn_of(coded2, i, 0); break; case 3: v = sgn_of(coded2, i, 1); break; case 4: v = 0; break;
                case 5: v = (int8_t)((i & 1) ? -127 : 127); break; default: v = (int8_t)((rng_u64(&r) >> 63) ? -127 : 127); }
                q[i] = v;
            }
            pos += run;
        }
        apply_mask(rate, q); break; }
    case C_UNIFORM: for (int i = 0; i < NLLR; i++) q[i] = (int8_t)((int)rng_below(&r, 255) - 127); apply_mask(rate, q); break;
    case C_RANDSIGN: for (int i = 0; i < NLLR; i++) q[i] = (rng_u64(&r) >> 63) ? -127 : 127; apply_mask(rate, q); break;
    case C_NOISE: { double off = (w % 3 == 0) ? -2.0 : (w % 3 == 1 ? 0.0 : 2.0); noise_llr(&r, mode, MODE_THR_DB[mode] + off, coded, q); break; }
    default: /* C_EXTRA: full int8 range incl. -128 and 127, random sign extremes and zeros */
        for (int i = 0; i < NLLR; i++) { int k = (int)rng_below(&r, 4); q[i] = k == 0 ? -128 : (k == 1 ? 127 : (k == 2 ? (int8_t)(rng_u64(&r) >> 56) : 0)); }
        apply_mask(rate, q); break;
    }
    *rp = r;
}

int vw_run_cell(int mode, int cls, int ncw, uint64_t seed, int64_t *st) {
    init_tab();
    rng_t r; rng_seed(&r, seed);
    static dres_t RF, RW, R1, R32;
    uint8_t info[KINFO], coded[NLLR];
    int8_t q[NLLR];
    for (int k = 0; k < ST_NSTAT; k++) st[k] = 0;
    for (int w = 0; w < ncw; w++) {
        make_input(&r, mode, cls, w, info, coded, q);
        dec_ref(q, &RF); dec_wrap(q, &RW); dec_norm(q, 1, &R1); dec_norm(q, 32, &R32);
        st[ST_N]++;
        if (RF.spread > st[ST_SPREAD_MAX]) st[ST_SPREAD_MAX] = RF.spread;
        if (RF.cmp_all > st[ST_CMP_ALL]) st[ST_CMP_ALL] = RF.cmp_all;
        if (RF.cmp_late > st[ST_CMP_LATE]) st[ST_CMP_LATE] = RF.cmp_late;
        { int err = 0; for (int i = 0; i < KINFO; i++) if (RF.b0[i] != info[i]) { err = 1; break; } st[ST_REF_ERR] += err; }
        if (memcmp(RF.dec, RW.dec, sizeof RF.dec)) st[ST_DEC_W]++;
        if (memcmp(RF.b0, RW.b0, NSTEP)) st[ST_BITS0_W]++;
        if (memcmp(RF.bb, RW.bb, NSTEP)) st[ST_BITSB_W]++;
        { int bad = 0; for (int s = 0; s < 64; s++) if ((uint16_t)RF.pm[s] != (uint16_t)RW.pm[s]) bad = 1; st[ST_MET_W] += bad; }
        dres_t *V[2] = {&R1, &R32};
        for (int v = 0; v < 2; v++) {
            int base = v ? ST_DEC_N32 : ST_DEC_N1;
            if (memcmp(RF.dec, V[v]->dec, sizeof RF.dec)) st[base]++;
            if (memcmp(RF.b0, V[v]->b0, NSTEP)) st[base + 1]++;
            if (memcmp(RF.bb, V[v]->bb, NSTEP)) st[base + 2]++;
            int bad = 0; for (int s = 0; s < 64; s++) if (RF.pm[s] - RF.pm[0] != V[v]->pm[s] - V[v]->pm[0]) bad = 1;
            st[base + 3] += bad;
            st[v ? ST_SAT_N32 : ST_SAT_N1] += V[v]->sat > 0;
        }
        { int nt = 0; for (int i = 0; i < NLLR; i++) if (q[i]) { nt = 1; break; } st[ST_NONTRIV] += nt; }
    }
    (void)sat_cw_n1;
    return 0;
}

/* Task 0070 item 5a: the same inputs as vw_run_cell (same seed -> same codewords, make_input), decoded by REF only; every codeword
 * is handed to `check` (the C++ port kernels, analysis/viterbi_port_0070_shim.cpp) with the REF decisions, bits from state 0 and
 * final metrics. st gets ST_N, ST_SPREAD_MAX, ST_CMP_ALL, ST_CMP_LATE, ST_REF_ERR, ST_NONTRIV as in vw_run_cell (the other entries
 * stay 0), so the two runners can be compared on the same seed. */
typedef void (*vw_check_fn)(void *ctx, int mode, const int8_t *q, const uint64_t *ref_dec, const uint8_t *ref_bits0, const int32_t *ref_pm);
int vw_run_cell_check(int mode, int cls, int ncw, uint64_t seed, int64_t *st, vw_check_fn check, void *ctx) {
    init_tab();
    rng_t r; rng_seed(&r, seed);
    static dres_t RF;
    uint8_t info[KINFO], coded[NLLR];
    int8_t q[NLLR];
    for (int k = 0; k < ST_NSTAT; k++) st[k] = 0;
    for (int w = 0; w < ncw; w++) {
        make_input(&r, mode, cls, w, info, coded, q);
        dec_ref(q, &RF);
        st[ST_N]++;
        if (RF.spread > st[ST_SPREAD_MAX]) st[ST_SPREAD_MAX] = RF.spread;
        if (RF.cmp_all > st[ST_CMP_ALL]) st[ST_CMP_ALL] = RF.cmp_all;
        if (RF.cmp_late > st[ST_CMP_LATE]) st[ST_CMP_LATE] = RF.cmp_late;
        { int err = 0; for (int i = 0; i < KINFO; i++) if (RF.b0[i] != info[i]) { err = 1; break; } st[ST_REF_ERR] += err; }
        { int nt = 0; for (int i = 0; i < NLLR; i++) if (q[i]) { nt = 1; break; } st[ST_NONTRIV] += nt; }
        check(ctx, mode, q, RF.dec, RF.b0, RF.pm);
    }
    return 0;
}

/* exports for the tests */
int vw_encode(const uint8_t *info, uint8_t *coded) { init_tab(); encode(info, coded); return 2 * NSTEP; }
int vw_noise_llr(int mode, double snr_db, uint64_t seed, const uint8_t *coded, int8_t *q) {
    init_tab(); rng_t r; rng_seed(&r, seed); noise_llr(&r, mode, snr_db, coded, q); return 0;
}
