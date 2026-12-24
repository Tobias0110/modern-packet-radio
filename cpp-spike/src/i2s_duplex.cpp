// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// I2S duplex loopback test (task 0063 item 2(a)/(b)). Throwaway spike code, does not follow the style guide.
// One duplex ALSA setup: playback and capture opened on the same hw: device with identical hw/sw params and linked with
// snd_pcm_link(). Blocking loop: snd_pcm_readi(one period), then snd_pcm_writei(one period) (no mmap, no poll; the read
// is the clock of the loop). The playback ring is prefilled completely before the linked start.
// Pattern: 24-bit hash of (frame counter, channel) per sample, different for every channel. Captured data = played data
// delayed by d slots (one slot = one channel sample; the delay is counted in slots because the slot alignment of a
// linked start is not fixed: on the H3 a start can come up with L/R swapped, i.e. shifted by one slot = half a frame,
// seen 2026-11-10). d is found once by search at start (and again after every xrun / lost sync), then every captured
// slot is compared at that delay (mismatching frames, bit errors over the 24 data bits). slot_shift = d mod channels.
// Output: JSON lines like bench.h ({"bench":"i2s","variant":...}), progress lines every --report-s. Exit 0 when no xrun and no
// mismatch and the delay was found. --selftest: same pattern/checker logic on an in-memory loop, no ALSA, no hardware.
// Task 0064 item 2(b) experiments: --pattern marker (24-bit sample = channel marker<<16 | frame counter&0xFFFF, slot phase of a
// capture read directly), --mode linked|rx-restart|tx-restart, --starts N, --start-seconds S, --prefill none|period|half|full,
// --order linked|cap-first|play-first, --start-threshold FRAMES. One JSON line per start (variant start_result) and start_summary.
// Task 0065: cheap RT I/O thread (read -> RX ring, TX ring -> write), generator and checker threads, slot-phase correction
// (--correct-phase), provoked xruns, new statistics (late_over_*, io_cpu_*, checker_cpu_per_s): see the comment above struct Io.
// With --pattern marker the run_hw loop is used when one of --checker-core / --correct-phase / --provoke-xruns is given.
// Task 0079 item 3b: --play-device / --cap-device for the Pi, where playback and capture are separate PCM devices of one card.
// Task 0089 C.1: --play-file / --cap-file (file mode: play an I2S frame file and capture as many frames plus a tail at one linked start, the
// frame alignment and xruns in a JSON summary; file / loop / null devices for the PC): see the comment above run_file.
// Without <alsa/asoundlib.h> at build time only --selftest and the file mode with file devices exist. Usage: i2s_duplex --help
#include <sched.h>
#include <sys/mman.h>
#include <time.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <deque>
#include <mutex>
#include <thread>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "../../cpp/tools/i2s_file.h"   // task 0089 C.1 file mode (Span, fatal: built with -I../cpp/src and base/check.cpp)

#if !defined(I2S_NO_ALSA) && defined(__has_include) && __has_include(<alsa/asoundlib.h>)
#define HAVE_ALSA 1
#include <alsa/asoundlib.h>
#endif

// ---------------------------------------------------------------- pattern, checker (no ALSA)
static bool g_s32 = true;  // S32_LE: 24 bits in the top, S24_LE: 24 bits in the low part of a 32-bit container

static inline uint64_t splitmix(uint64_t x) {
    x += 0x9E3779B97F4A7C15ull;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBull;
    return x ^ (x >> 31);
}
static inline uint32_t pat24(uint64_t n, int ch) { return uint32_t(splitmix(n * 8 + uint64_t(ch)) & 0xFFFFFF); }
static bool g_marker = false;  // marker pattern instead of hash pattern (task 0064)
static inline uint32_t mk_of(int ch) { return ch == 0 ? 0xA5u : ch == 1 ? 0x5Au : uint32_t(0x3C + ch); }
static inline uint32_t pat_marker(uint64_t n, int ch) { return (mk_of(ch) << 16) | uint32_t(n & 0xFFFF); }
static inline uint32_t gen_word(uint64_t n, int ch) { return g_marker ? pat_marker(n, ch) : pat24(n, ch); }
static inline int32_t to_sample(uint32_t v) { return g_s32 ? int32_t(v << 8) : int32_t(v); }
static inline uint32_t from_sample(int32_t x) { return g_s32 ? (uint32_t(x) >> 8) : (uint32_t(x) & 0xFFFFFF); }

struct Gen {
    uint64_t n = 0;  // next pattern frame index
    void fill(int32_t* buf, int frames, int ch) {
        for (int i = 0; i < frames; i++, n++)
            for (int c = 0; c < ch; c++) buf[i * ch + c] = to_sample(gen_word(n, c));
    }
};

struct Checker {
    int ch = 2;
    static const int WIN = 8192, TAIL = 32, MAXLAG = 16000, LOSS = 256;
    uint64_t n_base = 0;   // pattern index of the first played frame of this segment
    uint64_t c = 0;        // captured frames since reset
    bool locked = false;
    int64_t delay = 0;     // in slots
    uint64_t cb = 0;       // start of the current acquisition window
    std::vector<uint32_t> acq;
    int consec = 0;
    // results (cumulative over segments)
    uint64_t verified = 0, mismatch_frames = 0, bit_errors = 0, acquisitions = 0, acq_failures = 0, resyncs = 0;
    int64_t first_delay = -1, last_delay = -1;
    bool new_acq = false;  // set when an acquisition has just succeeded (caller prints and clears)

    void reset(uint64_t nb) {
        n_base = nb; c = 0; locked = false; cb = 0; acq.clear(); consec = 0;
    }
    void feed(const int32_t* cap, int frames) {
        for (int i = 0; i < frames; i++, c++) {
            const int32_t* f = cap + i * ch;
            if (locked) {
                int64_t p0 = int64_t(c) * ch - delay;  // played slot index of this frame's first slot
                if (p0 < 0) continue;
                int bad = 0, bits = 0;
                for (int k = 0; k < ch; k++) {
                    uint64_t p = uint64_t(p0 + k);
                    uint32_t d = from_sample(f[k]) ^ pat24(n_base + p / uint64_t(ch), int(p % uint64_t(ch)));
                    if (d) { bad = 1; bits += __builtin_popcount(d); }
                }
                verified++;
                if (bad) {
                    mismatch_frames++; bit_errors += uint64_t(bits);
                    if (++consec >= LOSS) { locked = false; resyncs++; cb = c + 1; acq.clear(); consec = 0; }
                } else consec = 0;
            } else {
                if (c < cb) continue;
                for (int k = 0; k < ch; k++) acq.push_back(from_sample(f[k]));
                if (acq.size() == size_t(WIN + TAIL) * size_t(ch)) try_acquire();
            }
        }
    }
    void try_acquire() {
        uint64_t s0 = (cb + WIN) * uint64_t(ch);  // capture slot index of the first tail slot
        int64_t maxd = std::min<int64_t>(int64_t(MAXLAG) * ch, int64_t(s0));
        for (int64_t d = 0; d <= maxd; d++) {
            bool ok = true;
            for (int t = 0; t < TAIL * ch && ok; t++) {
                uint64_t p = s0 + uint64_t(t) - uint64_t(d);
                if (acq[size_t(WIN) * size_t(ch) + size_t(t)] != pat24(n_base + p / uint64_t(ch), int(p % uint64_t(ch)))) ok = false;
            }
            if (ok) {
                locked = true; delay = d; acquisitions++; new_acq = true;
                if (first_delay < 0) first_delay = d;
                last_delay = d; acq.clear(); consec = 0;
                return;
            }
        }
        acq_failures++; cb = c; cb += 1; acq.clear();  // slide: start a new window after the last frame fed
        // (c is the index of the last frame; the loop increments it afterwards)
    }
};

// Marker decoder: finds the first slot with a valid channel marker, derives the slot phase (index mod CH of ch0's slot) and
// the frame counter, then checks every following slot against the expected word. gap mode (continuous capture of a TX that is
// started and stopped): 64 consecutive zero slots after the first valid slot end the segment (trailing zeros are not errors).
struct MarkerDec {
    int ch = 2; bool gap = false;
    static const uint64_t GAP = 64;
    uint64_t slot = 0, v = 0, skipped = 0, mism = 0, bits = 0, pend = 0;
    bool found = false, ended = false;
    int cv = 0, phase = -1; uint32_t nv = 0; int64_t last_bad = -1; int found_in_call = -1;
    // steady-state phase (2026-11-12): the first valid slot after a start can be left-over data, so the phase is also
    // counted over every marker slot from WARM slots after the first one on; a run of RELOCK bad slots re-locks the counter
    static const uint64_t WARM = 8192; static const int RELOCK = 4;
    uint64_t hs[8] = {0, 0, 0, 0, 0, 0, 0, 0}; uint64_t relocks = 0; int bad_run = 0;
    int marker_ch(uint32_t val) const { for (int k = 0; k < ch; k++) if (((val >> 16) & 0xFF) == mk_of(k)) return k; return -1; }
    int steady_phase(double* frac) const {
        uint64_t tot = 0, best = 0; int bp = -1;
        for (int k = 0; k < ch && k < 8; k++) { tot += hs[k]; if (hs[k] > best) { best = hs[k]; bp = k; } }
        if (frac) *frac = tot ? double(best) / double(tot) : 0.0;
        return bp;
    }
    void reset() { bool g = gap; int c = ch; *this = MarkerDec(); gap = g; ch = c; }
    uint32_t expect(uint64_t j) const {
        uint64_t u = uint64_t(cv) + (j - v);
        return pat_marker(uint64_t(nv) + u / uint64_t(ch), int(u % uint64_t(ch)));
    }
    void account(uint64_t j, uint32_t val) {
        uint32_t d = val ^ expect(j);
        if (!d) { bad_run = 0; return; }
        if (++bad_run >= RELOCK) {  // lost: re-lock on this slot if it carries a marker
            int c = marker_ch(val);
            if (c >= 0) { v = j; cv = c; nv = val & 0xFFFF; relocks++; bad_run = 0; last_bad = -1; return; }
        }
        int64_t fr = int64_t((uint64_t(cv) + (j - v)) / uint64_t(ch));
        if (fr != last_bad) { mism++; last_bad = fr; }
        bits += uint64_t(__builtin_popcount(d));
    }
    void feed(const int32_t* d, int frames) {
        found_in_call = -1;
        const int total = frames * ch;
        for (int i = 0; i < total; i++, slot++) {
            uint32_t val = from_sample(d[i]);
            if (!found) {
                if (!val) continue;
                int c = -1;
                for (int k = 0; k < ch; k++) if (((val >> 16) & 0xFF) == mk_of(k)) { c = k; break; }
                if (c < 0) continue;
                found = true; v = slot; cv = c; nv = val & 0xFFFF; found_in_call = i;
                phase = int((v % uint64_t(ch) + uint64_t(ch) - uint64_t(c)) % uint64_t(ch));
                skipped = v / uint64_t(ch);
                continue;
            }
            if (gap && !val) { if (++pend >= GAP) { ended = true; return; } continue; }
            if (slot - v >= WARM) { int c = marker_ch(val); if (c >= 0) hs[(slot % uint64_t(ch) + uint64_t(ch) - uint64_t(c)) % uint64_t(ch)]++; }
            for (uint64_t q = pend; q > 0; q--) account(slot - q, 0);
            pend = 0;
            account(slot, val);
        }
    }
    void finish(bool flush) {
        if (found && flush) for (uint64_t q = pend; q > 0; q--) account(slot - q, 0);
        pend = 0;
    }
};

// ---------------------------------------------------------------- helpers
[[maybe_unused]] static double mono_raw() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return double(ts.tv_sec) + 1e-9 * double(ts.tv_nsec);
}
static double read_num(const char* path) {
    FILE* f = std::fopen(path, "r");
    if (!f) return -1;
    double v = -1;
    if (std::fscanf(f, "%lf", &v) != 1) v = -1;
    std::fclose(f);
    return v;
}
[[maybe_unused]] static double temp_c() { double v = read_num("/sys/class/thermal/thermal_zone0/temp"); return v < 0 ? -1 : v / 1000.0; }
[[maybe_unused]] static double cpu_mhz() { double v = read_num("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq"); return v < 0 ? -1 : v / 1000.0; }

// ---------------------------------------------------------------- selftest
static int selftest() {
    int fails = 0;
    for (int fmt = 0; fmt < 2; fmt++) {
        g_s32 = fmt == 0;
        const int ch = 2, P = 128;
        Gen gen; Checker chk; chk.ch = ch;
        std::vector<int32_t> played;  // history of this segment
        std::vector<int32_t> buf(size_t(P) * ch), cap(size_t(P) * ch);
        auto run = [&](int64_t d, int64_t d2, uint64_t frames, uint64_t slip_at, bool inject) {  // d, d2 in slots
            chk.reset(gen.n); played.clear();
            uint64_t c = 0;
            while (c < frames) {
                gen.fill(buf.data(), P, ch);
                played.insert(played.end(), buf.begin(), buf.end());
                for (int i = 0; i < P; i++, c++) {
                    int64_t dd = (slip_at && c >= slip_at) ? d2 : d;
                    for (int k = 0; k < ch; k++) {
                        int64_t src = int64_t(c) * ch + k - dd;
                        cap[size_t(i) * ch + k] = src >= 0 && uint64_t(src) < played.size() ? played[size_t(src)] : 0;
                    }
                }
                if (inject) {  // flip bits in the captured stream: frame 50000 ch0 one bit, frame 60000 ch1 two bits
                    for (int i = 0; i < P; i++) {
                        uint64_t cc = c - P + uint64_t(i);
                        if (cc == 50000) cap[size_t(i) * ch + 0] ^= g_s32 ? (1 << 12) : (1 << 4);
                        if (cc == 60000) cap[size_t(i) * ch + 1] ^= g_s32 ? ((1 << 9) | (1 << 30)) : ((1 << 1) | (1 << 22));
                    }
                }
                chk.feed(cap.data(), P);
            }
        };
        run(777 * ch, 0, 200000, 0, true);
        bool a = chk.locked && chk.delay == 777 * ch && chk.mismatch_frames == 2 && chk.bit_errors == 3 && chk.resyncs == 0;
        uint64_t mm1 = chk.mismatch_frames;
        run(1234 * ch, 1236 * ch, 100000, 50000, false);  // restart (xrun) with another delay, then a slip of 2 frames
        bool b = chk.locked && chk.delay == 1236 * ch && chk.acquisitions == 3 && chk.resyncs == 1 && chk.mismatch_frames >= mm1 + 256;
        uint64_t mm2 = chk.mismatch_frames;
        run(26 * ch + 1, 0, 60000, 0, false);  // restart with L/R swapped (one slot = half a frame), as seen on the H3
        bool sw = chk.locked && chk.delay == 26 * ch + 1 && chk.acquisitions == 4 && chk.mismatch_frames == mm2;
        std::printf("{\"bench\":\"i2s\",\"variant\":\"selftest\",\"format\":\"%s\",\"seg1_ok\":%d,\"seg2_ok\":%d,"
                    "\"swap_ok\":%d,\"delay_slots\":%lld,\"acquisitions\":%llu,\"resyncs\":%llu,\"mismatch_frames\":%llu,\"bit_errors\":%llu,\"pass\":%d}\n",
                    g_s32 ? "S32_LE" : "S24_LE", a, b, sw, (long long)chk.delay, (unsigned long long)chk.acquisitions,
                    (unsigned long long)chk.resyncs, (unsigned long long)chk.mismatch_frames, (unsigned long long)chk.bit_errors, a && b && sw);
        if (!(a && b && sw)) fails++;
    }
    return fails ? 1 : 0;
}

static int selftest_marker() {
    int fails = 0;
    for (int fmt = 0; fmt < 2; fmt++) {
        g_s32 = fmt == 0;
        auto build = [&](int CH, int k, int shift, int frames, uint64_t n0) {
            std::vector<int32_t> s(size_t(k * CH + shift), 0);
            for (int f = 0; f < frames; f++) for (int c = 0; c < CH; c++) s.push_back(to_sample(pat_marker(n0 + uint64_t(f), c)));
            s.resize(s.size() / size_t(CH) * size_t(CH));
            return s;
        };
        auto run = [&](const std::vector<int32_t>& s, int CH, bool gap) {
            MarkerDec d; d.ch = CH; d.gap = gap;
            int frames = int(s.size() / size_t(CH));
            for (int off = 0; off < frames && !d.ended; off += 128) d.feed(&s[size_t(off) * size_t(CH)], std::min(128, frames - off));
            d.finish(!gap);
            return d;
        };
        auto a_s = build(2, 7, 0, 1000, 65500);  // counter wraps at 65536
        MarkerDec a = run(a_s, 2, false);
        bool ok_a = a.phase == 0 && a.skipped == 7 && a.mism == 0 && a.bits == 0;
        auto b_s = build(2, 7, 1, 1000, 1000);
        MarkerDec b = run(b_s, 2, false);
        bool ok_b = b.phase == 1 && b.skipped == 7 && b.mism == 0;
        auto c_s = build(3, 5, 2, 1000, 3);
        MarkerDec c = run(c_s, 3, false);
        bool ok_c = c.phase == 2 && c.skipped == 5 && c.mism == 0;
        // bit flips on the shifted stream: frame 100 ch0 one bit (counter), frame 200 ch1 two bits (one in the marker)
        auto f_s = b_s;
        f_s[size_t(7 * 2 + 1 + 100 * 2 + 0)] ^= to_sample(1u << 3);
        f_s[size_t(7 * 2 + 1 + 200 * 2 + 1)] ^= to_sample((1u << 20) | (1u << 0));
        MarkerDec f = run(f_s, 2, false);
        bool ok_f = f.phase == 1 && f.mism == 2 && f.bits == 3;
        // gap mode: 500 frames, then 100 zero frames: segment ends, no trailing errors; a 10-slot dropout (5 frames) is counted
        auto g_s = build(2, 3, 1, 500, 10);
        for (int i = 0; i < 200; i++) g_s.push_back(0);
        MarkerDec g = run(g_s, 2, true);
        bool ok_g = g.ended && g.phase == 1 && g.skipped == 3 && g.mism == 0 && g.bits == 0;
        auto h_s = build(2, 3, 0, 500, 10);
        for (int i = 0; i < 10; i++) h_s[size_t(6 + 100 * 2 + i)] = 0;
        for (int i = 0; i < 200; i++) h_s.push_back(0);
        MarkerDec h = run(h_s, 2, true);
        bool ok_h = h.ended && h.phase == 0 && h.mism == 5 && h.bits > 0;
        bool pass = ok_a && ok_b && ok_c && ok_f && ok_g && ok_h;
        std::printf("{\"bench\":\"i2s\",\"variant\":\"selftest_marker\",\"format\":\"%s\",\"unshifted_ok\":%d,\"shifted_ok\":%d,"
                    "\"ch3_ok\":%d,\"flip_ok\":%d,\"gap_end_ok\":%d,\"gap_dropout_ok\":%d,\"pass\":%d}\n",
                    g_s32 ? "S32_LE" : "S24_LE", ok_a, ok_b, ok_c, ok_f, ok_g, ok_h, pass);
        if (!pass) fails++;
    }
    return fails ? 1 : 0;
}

// ---------------------------------------------------------------- I/O thread core, rings, checker worker (task 0065 items 1(a), 2, 4(b); no ALSA)
// Architecture: the RT I/O thread only does snd_pcm_readi -> copy into the RX ring and one TX ring block -> snd_pcm_writei. A non-RT
// generator thread fills the TX ring ahead with the pattern, a non-RT checker thread (SCHED_OTHER, --checker-core) drains the RX
// ring and runs Checker / MarkerDec. Rings are lock-free SPSC (std::atomic indices, power of two). Events that break the continuity
// of the captured stream travel through the RX ring as marker slots (kind != K_DATA) so the checker re-acquires: K_RESTART (xrun
// recovery / start, resets the correction state), K_DROP (RX ring full: period dropped, or TX ring empty: zeros written),
// K_CORR (slot-phase correction applied). --checker-core -1: everything in the I/O thread (generator top-up and drain() called
// in the loop), the old single-thread behaviour.
// Slot-phase correction (--correct-phase none|rx|tx|both): the checker finds the slot phase after every start / xrun recovery
// (hash pattern: delay mod channels; marker pattern: marker phase). If it is 1 it asks the I/O thread (atomic request word):
// rx = drop exactly one 32-bit word of the RX stream once (a one-word carry realigns all later frames: the stream is shifted by
// one slot from then on), tx = insert one zero 32-bit word into the TX stream once (all later TX is one slot later). The checker
// re-acquires and must see phase 0. In a loopback the TX and RX shifts cannot be separated, so the expected results are:
// rx -> 0, tx -> 0 (loop delay + 1 slot), both -> 1 (the corrections cancel; tried once per start). That is how the TX side
// is tested in loopback. Only one correction is tried per start / recovery.
static double thread_cpu() { timespec ts; clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts); return double(ts.tv_sec) + 1e-9 * double(ts.tv_nsec); }

enum { K_DATA = 0, K_DROP = 1, K_CORR = 2, K_RESTART = 3 };
struct BlockRing {
    struct Hdr { uint32_t kind = 0; uint64_t n = 0; double t = 0; };
    size_t cap, mask, words;
    std::vector<Hdr> hdr; std::vector<int32_t> data;
    alignas(64) std::atomic<uint64_t> head{0};
    alignas(64) std::atomic<uint64_t> tail{0};
    BlockRing(size_t cap_pow2, size_t words_per_slot) : cap(cap_pow2), mask(cap_pow2 - 1), words(words_per_slot), hdr(cap_pow2), data(cap_pow2 * words_per_slot, 0) {}
    size_t size() const { return size_t(head.load(std::memory_order_acquire) - tail.load(std::memory_order_acquire)); }
    size_t free_slots() const { return cap - size(); }
    Hdr& phdr() { return hdr[head.load(std::memory_order_relaxed) & mask]; }
    int32_t* pdata() { return &data[(head.load(std::memory_order_relaxed) & mask) * words]; }
    void push() { head.store(head.load(std::memory_order_relaxed) + 1, std::memory_order_release); }
    const Hdr& chdr() const { return hdr[tail.load(std::memory_order_relaxed) & mask]; }
    const int32_t* cdata() const { return &data[(tail.load(std::memory_order_relaxed) & mask) * words]; }
    void pop() { tail.store(tail.load(std::memory_order_relaxed) + 1, std::memory_order_release); }
};

struct Io {  // state of the I/O thread (single thread, except corr_req written by the checker)
    int P = 128, CH = 2;
    BlockRing *rx = nullptr, *tx = nullptr;
    std::atomic<int> corr_req{0};  // bit0 rx shift, bit1 tx shift
    bool rx_sh = false, tx_sh = false;
    std::vector<int32_t> carry, zeros; int32_t txc = 0;
    int pend_kind = 0; uint64_t pend_n = 0; double pend_t = 0;
    uint64_t last_n = 0; bool have_last = false;
    uint64_t rx_dropped_frames = 0, tx_under_frames = 0, corr_applied = 0;
    void init(int p, int ch, BlockRing* r, BlockRing* t) { P = p; CH = ch; rx = r; tx = t; carry.assign(size_t(p) * size_t(ch), 0); zeros.assign(size_t(p) * size_t(ch), 0); }
    size_t W() const { return size_t(P) * size_t(CH); }
    uint64_t tx_next_n() const { return tx->size() ? tx->chdr().n : (have_last ? last_n + uint64_t(P) : 0); }
    void pend(int k, double t) { if (k >= pend_kind) { pend_kind = k; pend_n = tx_next_n(); pend_t = t; } }
    void on_restart(double t) {  // call before the prefill: pattern index of the first block that will be played
        corr_req.store(0); rx_sh = tx_sh = false; txc = 0; pend_kind = 0; pend(K_RESTART, t);
    }
    void rx_block(const int32_t* d, double t) {
        const size_t w = W();
        int rq = corr_req.exchange(0);
        if (rq) {
            if ((rq & 2) && !tx_sh) { tx_sh = true; txc = 0; corr_applied++; }
            if ((rq & 1) && !rx_sh) {  // drop word 0 of this period; the rest is the carry (this period is not pushed)
                rx_sh = true; corr_applied++; std::memcpy(carry.data(), d + 1, (w - 1) * 4); pend(K_CORR, t); return;
            }
            pend(K_CORR, t);
        }
        if (rx->free_slots() < size_t(pend_kind ? 2 : 1)) {  // ring full: drop the period (keep the carry current), discontinuity
            rx_dropped_frames += uint64_t(P);
            if (rx_sh) std::memcpy(carry.data(), d + 1, (w - 1) * 4);
            pend(K_DROP, t); return;
        }
        if (pend_kind) {
            auto& h = rx->phdr(); h.kind = uint32_t(pend_kind); h.n = pend_kind == K_RESTART ? pend_n : tx_next_n(); h.t = pend_kind == K_RESTART ? pend_t : t;
            rx->push(); pend_kind = 0;
        }
        auto& h = rx->phdr(); h.kind = K_DATA; h.t = t; h.n = 0;
        int32_t* o = rx->pdata();
        if (rx_sh) { std::memcpy(o, carry.data(), (w - 1) * 4); o[w - 1] = d[0]; std::memcpy(carry.data(), d + 1, (w - 1) * 4); }
        else std::memcpy(o, d, w * 4);
        rx->push();
    }
    void tx_block(int32_t* out, double t) {
        const size_t w = W();
        const int32_t* b = nullptr;
        if (tx->size()) { b = tx->cdata(); last_n = tx->chdr().n; have_last = true; }
        else { tx_under_frames += uint64_t(P); pend(K_DROP, t); b = zeros.data(); }
        if (tx_sh) { out[0] = txc; std::memcpy(out + 1, b, (w - 1) * 4); txc = b[w - 1]; }
        else std::memcpy(out, b, w * 4);
        if (b != zeros.data()) tx->pop();
    }
};

struct WStats {
    std::atomic<uint64_t> verified{0}, mismatch{0}, bits{0}, acq{0}, acq_fail{0}, resyncs{0}, checked{0}, skipped{0}, fed{0}, corrections{0}, nonzero_after{0}, phase1_before{0}, segs{0}, phase_changes{0};
    std::atomic<int> locked{0}, slot_shift{-1};
    std::atomic<double> delay_frames{-1}, cpu_s{0};
};
struct SegRec { int n = 0, before = -1, after = -1; bool req = false; double correct_ms = -1; };
struct Worker {
    Io* io = nullptr; BlockRing* rx = nullptr; int P = 128, CH = 2; bool marker = false; int correct = 0;  // correct: bit0 rx, bit1 tx
    double t_start = 0; bool print = true;
    Checker chk; MarkerDec dec; WStats st;
    uint64_t fed = 0, mk_checked = 0, mk_mism = 0, mk_bits = 0, mk_acq = 0, corrections = 0, segs = 0;
    int64_t settle_blocks = 0; bool have_phase = false; int last_phase = -1;
    struct Seg { double t0 = 0; int n = 0, before = -1, after = -1, corr_seen = 0; bool req = false, reported = false; double correct_ms = -1; } seg;
    std::vector<SegRec> recs;
    void init(Io* i, BlockRing* r, int p, int ch, bool mk, int corr) { io = i; rx = r; P = p; CH = ch; marker = mk; correct = corr; chk.ch = ch; dec.ch = ch; }
    int settle() const { return int(12000 / P) + 1; }  // marker mode: discard the in-flight old stream after a (re)start / correction
    uint64_t checked_total() const { return marker ? mk_checked + (dec.found ? (dec.slot - dec.v) / uint64_t(CH) : 0) : chk.verified; }
    uint64_t mism_total() const { return marker ? mk_mism + dec.mism : chk.mismatch_frames; }
    uint64_t bits_total() const { return marker ? mk_bits + dec.bits : chk.bit_errors; }
    void report(double t) {
        seg.reported = true; recs.push_back({seg.n, seg.before, seg.after, seg.req, seg.correct_ms});
        if (seg.after != 0) st.nonzero_after++;
        if (print) {
            std::printf("{\"bench\":\"i2s\",\"variant\":\"phase\",\"segment\":%d,\"t_s\":%.3f,\"phase_before\":%d,\"phase_after\":%d,\"corrected\":%d,\"correct_ms\":%.1f,\"corrections\":%llu}\n",
                        seg.n, t - t_start, seg.before, seg.after, seg.req, seg.correct_ms, (unsigned long long)corrections);
            std::fflush(stdout);
        }
    }
    void handle_phase(int phase, double t) {
        last_phase = phase;
        if (seg.before < 0) {
            seg.before = phase; seg.after = phase;
            if (phase == 1) st.phase1_before++;
            if (correct && phase == 1) {
                seg.req = true; corrections++;
                io->corr_req.store(correct);
            } else report(t);
        } else if (seg.req && !seg.reported && seg.corr_seen >= 1) {
            seg.after = phase; seg.correct_ms = phase == 0 ? (t - seg.t0) * 1e3 : -1.0; report(t);
        } else if (seg.reported && phase != seg.after) { seg.after = phase; st.phase_changes++; }
    }
    void on_marker(const BlockRing::Hdr& h) {
        if (marker) { mk_checked += dec.found ? (dec.slot - dec.v) / uint64_t(CH) : 0; mk_mism += dec.mism; mk_bits += dec.bits; dec.reset(); have_phase = false; settle_blocks = settle(); }
        else chk.reset(h.n);
        if (h.kind == K_RESTART) { seg = Seg(); seg.t0 = h.t; seg.n = int(++segs); }
        else if (h.kind == K_CORR) seg.corr_seen++;
    }
    int drain() {
        int cnt = 0;
        while (rx->size()) {
            const auto& h = rx->chdr();
            if (h.kind != K_DATA) on_marker(h);
            else {
                const int32_t* d = rx->cdata();
                fed += uint64_t(P);
                if (settle_blocks > 0) settle_blocks--;
                else {
                    int phase = -1;
                    if (!marker) {
                        chk.feed(d, P);
                        if (chk.new_acq) {
                            chk.new_acq = false; phase = int(chk.delay % CH);
                            if (print) {
                                std::printf("{\"bench\":\"i2s\",\"variant\":\"acquired\",\"t_s\":%.3f,\"segment\":%d,\"delay_frames\":%.1f,\"slot_shift\":%lld,\"delay_us\":%.2f}\n",
                                            h.t - t_start, seg.n, double(chk.delay) / CH, (long long)(chk.delay % CH), double(chk.delay) / CH * 1e6 / 192000.0);
                                std::fflush(stdout);
                            }
                        }
                    } else {
                        dec.feed(d, P);
                        if (dec.found && !have_phase) { have_phase = true; phase = dec.phase; mk_acq++; }
                    }
                    if (phase >= 0) handle_phase(phase, h.t);
                }
            }
            rx->pop(); cnt++;
        }
        publish();
        return cnt;
    }
    void publish() {
        uint64_t ck = checked_total();
        st.verified = ck; st.checked = ck; st.fed = fed; st.skipped = fed > ck ? fed - ck : 0;
        st.mismatch = mism_total(); st.bits = bits_total();
        st.acq = marker ? mk_acq : chk.acquisitions; st.acq_fail = marker ? 0 : chk.acq_failures; st.resyncs = marker ? dec.relocks : chk.resyncs;
        st.locked = marker ? int(dec.found) : int(chk.locked);
        st.slot_shift = marker ? (have_phase ? dec.phase : -1) : (chk.last_delay < 0 ? -1 : int(chk.last_delay % CH));
        st.delay_frames = marker ? -1.0 : (chk.last_delay < 0 ? -1.0 : double(chk.last_delay) / CH);
        st.corrections = corrections; st.segs = segs;
    }
};

// pattern generator for the TX ring: fills blocks (hdr.n = pattern index of the first frame) while there is room (limit = max fill)
struct TxGen {
    Gen gen; BlockRing* tx = nullptr; int P = 128, CH = 2; uint64_t blocks = 0;
    int topup(size_t limit) {
        int n = 0;
        while (tx->size() < limit && tx->free_slots() > 0) {
            auto& h = tx->phdr(); h.kind = K_DATA; h.n = gen.n; gen.fill(tx->pdata(), P, CH); tx->push(); n++; blocks++;
        }
        return n;
    }
};

static int selftest_io() {
    int fails = 0;
    for (int fmt = 0; fmt < 2; fmt++) {
        g_s32 = fmt == 0;
        for (int mk = 0; mk < 2; mk++) {
            g_marker = mk == 1;
            for (int corr = 0; corr < 4; corr++) {
                const int P = 128, CH = 2; const size_t W = size_t(P) * CH;
                BlockRing rx(256, W), tx(256, W);
                Io io; io.init(P, CH, &rx, &tx);
                Worker wk; wk.init(&io, &rx, P, CH, mk == 1, corr); wk.print = false;
                TxGen tg; tg.tx = &tx; tg.P = P; tg.CH = CH;
                std::deque<int32_t> line; const size_t L = 7681;  // loop delay in slots, odd: phase 1
                auto reset_line = [&]() { line.assign(L, 0); };
                reset_line(); tg.topup(64); io.on_restart(0);
                std::vector<int32_t> rxw(W), txw(W);
                const int IT = 600;
                for (int it = 0; it < IT; it++) {
                    double t = double(it) * P / 192000.0;
                    if (it == 300) { reset_line(); io.on_restart(t); }  // xrun recovery: new start, phase comes up as 1 again
                    for (size_t i = 0; i < W; i++) { rxw[i] = line.front(); line.pop_front(); }
                    io.rx_block(rxw.data(), t);
                    wk.drain();
                    tg.topup(64);
                    io.tx_block(txw.data(), t);
                    line.insert(line.end(), txw.begin(), txw.end());
                }
                wk.drain();
                bool two = wk.recs.size() == 2;
                int want_after = corr == 0 || corr == 3 ? 1 : 0;
                bool ph = two && wk.recs[0].before == 1 && wk.recs[1].before == 1 && wk.recs[0].after == want_after && wk.recs[1].after == want_after;
                bool cnt = wk.corrections == (corr ? 2u : 0u);
                bool clean = wk.mism_total() == 0 && wk.bits_total() == 0 && wk.checked_total() > 20000;
                bool ms = !two || (want_after ? true : (wk.recs[0].correct_ms > 0 && wk.recs[1].correct_ms > 0));
                bool ok = ph && cnt && clean && ms;
                std::printf("{\"bench\":\"i2s\",\"variant\":\"selftest_io\",\"format\":\"%s\",\"pattern\":\"%s\",\"correct\":\"%s\",\"phase_before\":%d,\"phase_after\":%d,"
                            "\"phase_after_2\":%d,\"corrections\":%llu,\"correct_ms\":%.1f,\"checked\":%llu,\"skipped\":%llu,\"mismatch_frames\":%llu,\"pass\":%d}\n",
                            g_s32 ? "S32_LE" : "S24_LE", mk ? "marker" : "hash", corr == 0 ? "none" : corr == 1 ? "rx" : corr == 2 ? "tx" : "both",
                            two ? wk.recs[0].before : -9, two ? wk.recs[0].after : -9, two ? wk.recs[1].after : -9, (unsigned long long)wk.corrections,
                            two ? wk.recs[0].correct_ms : -9.0, (unsigned long long)wk.checked_total(), (unsigned long long)(wk.fed - wk.checked_total()),
                            (unsigned long long)wk.mism_total(), ok);
                if (!ok) fails++;
            }
        }
        // RX ring overflow: the checker is not drained for 20 periods in a ring of 8 slots (hash pattern, rx correction on)
        g_marker = false;
        {
            const int P = 128, CH = 2; const size_t W = size_t(P) * CH;
            BlockRing rx(8, W), tx(256, W);
            Io io; io.init(P, CH, &rx, &tx);
            Worker wk; wk.init(&io, &rx, P, CH, false, 1); wk.print = getenv("DBGIO") != nullptr; wk.t_start = 0;
            TxGen tg; tg.tx = &tx; tg.P = P; tg.CH = CH;
            std::deque<int32_t> line(7681, 0);
            tg.topup(64); io.on_restart(0);
            std::vector<int32_t> rxw(W), txw(W);
            for (int it = 0; it < 500; it++) {
                double t = double(it) * P / 192000.0;
                for (size_t i = 0; i < W; i++) { rxw[i] = line.front(); line.pop_front(); }
                io.rx_block(rxw.data(), t);
                if (it < 150 || it >= 170) wk.drain();
                if (it < 350 || it >= 420) tg.topup(64);  // no generator output for 70 periods: the TX ring runs empty, periods of zeros
                io.tx_block(txw.data(), t);
                line.insert(line.end(), txw.begin(), txw.end());
            }
            wk.drain();
            bool ok = io.rx_dropped_frames > 0 && io.tx_under_frames > 0 && wk.chk.locked && wk.mism_total() == 0 && wk.recs.size() >= 1 && wk.recs[0].after == 0 &&
                      wk.chk.acquisitions >= 3;
            std::printf("{\"bench\":\"i2s\",\"variant\":\"selftest_io_drop\",\"rx_dropped_frames\":%llu,\"tx_under_frames\":%llu,\"acquisitions\":%llu,\"mismatch_frames\":%llu,\"locked\":%d,\"pass\":%d}\n",
                        (unsigned long long)io.rx_dropped_frames, (unsigned long long)io.tx_under_frames, (unsigned long long)wk.chk.acquisitions,
                        (unsigned long long)wk.mism_total(), wk.chk.locked, ok);
            if (!ok) fails++;
        }
    }
    g_marker = false;
    return fails ? 1 : 0;
}

// ---------------------------------------------------------------- hardware part
#ifdef HAVE_ALSA
struct Opt {
    std::string device = "hw:loopback,0";
    std::string play_dev, cap_dev;  // task 0079 item 3b: default = device (set after option parsing)
    unsigned rate = 192000, channels = 2;
    std::string format = "S32_LE";
    unsigned period = 128;
    double buffer_ms = 20, seconds = 60, report_s = 10;
    int core = -1, fifo = 0;
    // task 0064 item 2(b)
    std::string pattern = "hash", mode = "linked", prefill = "full", order = "linked";
    int starts = 1; double start_seconds = 2; long start_thr = -1; bool exp = false;
    // task 0065: cheap I/O thread, phase correction, provoked xruns
    int checker_core = 1; std::string correct = "none"; int provoke = 0; bool new_io = false;
    // task 0066 item 1 (E7)
    std::string warmup = "none";
};

static bool g_linked = true;  // false once snd_pcm_link() between the capture and playback device failed (task 0079 item 3b)
static bool link_pcm(const Opt& o, snd_pcm_t* cap, snd_pcm_t* play) {
    int e = snd_pcm_link(cap, play);
    if (e < 0) {
        std::printf("#warning snd_pcm_link(%s, %s) failed: %s; continuing unlinked\n", o.cap_dev.c_str(), o.play_dev.c_str(), snd_strerror(e));
        std::fflush(stdout); g_linked = false;
    }
    return e >= 0;
}
static bool setup_stream(snd_pcm_t* h, const Opt& o, snd_pcm_uframes_t& period, snd_pcm_uframes_t& buffer, bool is_play, const char** err) {
    snd_pcm_hw_params_t* hw; snd_pcm_hw_params_alloca(&hw);
    snd_pcm_sw_params_t* sw; snd_pcm_sw_params_alloca(&sw);
    snd_pcm_format_t fmt = o.format == "S24_LE" ? SND_PCM_FORMAT_S24_LE : SND_PCM_FORMAT_S32_LE;
    unsigned rate = o.rate;
    snd_pcm_uframes_t bwant = snd_pcm_uframes_t(double(o.rate) * o.buffer_ms / 1000.0);
    bwant = ((bwant + o.period - 1) / o.period) * o.period;
    period = o.period; buffer = bwant;
    *err = "hw_params_any";               if (snd_pcm_hw_params_any(h, hw) < 0) return false;
    *err = "access";                      if (snd_pcm_hw_params_set_access(h, hw, SND_PCM_ACCESS_RW_INTERLEAVED) < 0) return false;
    *err = "format";                      if (snd_pcm_hw_params_set_format(h, hw, fmt) < 0) return false;
    *err = "channels";                    if (snd_pcm_hw_params_set_channels(h, hw, o.channels) < 0) return false;
    *err = "rate";                        if (snd_pcm_hw_params_set_rate_near(h, hw, &rate, nullptr) < 0 || rate != o.rate) return false;
    *err = "period_size";                 if (snd_pcm_hw_params_set_period_size_near(h, hw, &period, nullptr) < 0 || period != o.period) return false;
    *err = "buffer_size";                 if (snd_pcm_hw_params_set_buffer_size_near(h, hw, &buffer) < 0) return false;
    *err = "hw_params";                   if (snd_pcm_hw_params(h, hw) < 0) return false;
    *err = "sw_params_current";           if (snd_pcm_sw_params_current(h, sw) < 0) return false;
    *err = "avail_min";                   if (snd_pcm_sw_params_set_avail_min(h, sw, period) < 0) return false;
    // never autostart: the linked pair is started explicitly after the prefill
    *err = "start_threshold";             if (snd_pcm_sw_params_set_start_threshold(h, sw, (is_play && o.start_thr >= 0) ? snd_pcm_uframes_t(o.start_thr) : buffer * 4) < 0) return false;
    *err = "stop_threshold";              if (snd_pcm_sw_params_set_stop_threshold(h, sw, buffer) < 0) return false;
    if (!is_play) {
        // hardware time stamps (CLOCK_MONOTONIC_RAW) for the clock check; failure is not fatal
        snd_pcm_sw_params_set_tstamp_mode(h, sw, SND_PCM_TSTAMP_ENABLE);
        snd_pcm_sw_params_set_tstamp_type(h, sw, SND_PCM_TSTAMP_TYPE_MONOTONIC_RAW);
    }
    *err = "sw_params";                   if (snd_pcm_sw_params(h, sw) < 0) return false;
    return true;
}

static void thread_setup(int core) {  // non-RT helper thread: inherits nothing from the RT main thread
    if (core >= 0) { cpu_set_t cs; CPU_ZERO(&cs); CPU_SET(core, &cs); if (sched_setaffinity(0, sizeof cs, &cs) != 0) std::fprintf(stderr, "i2s: helper affinity: %s\n", std::strerror(errno)); }
    sched_param sp{}; sp.sched_priority = 0; sched_setscheduler(0, SCHED_OTHER, &sp);
}

static int run_hw(const Opt& o) {
    // rings are allocated and touched before mlockall; the I/O thread is this (main) thread
    const int P0 = int(o.period), CH0 = int(o.channels);
    g_marker = o.pattern == "marker";
    g_s32 = o.format != "S24_LE";
    const size_t W0 = size_t(P0) * size_t(CH0);
    size_t RC = 64; while (double(RC) * P0 / o.rate < 0.5) RC <<= 1;  // >= 0.5 s of frames, power of two (period 128: 1024 slots = 0.68 s, 1 MB per ring: both rings fit the 8 MB memlock limit of klaus)
    BlockRing rxr(RC, W0), txr(RC, W0);
    Io io; io.init(P0, CH0, &rxr, &txr);
    const int corr = o.correct == "rx" ? 1 : o.correct == "tx" ? 2 : o.correct == "both" ? 3 : 0;
    Worker wk; wk.init(&io, &rxr, P0, CH0, g_marker, corr);
    TxGen tg; tg.tx = &txr; tg.P = P0; tg.CH = CH0;
    const bool threaded = o.checker_core >= 0;
    std::atomic<bool> stop(false);
    std::atomic<double> gen_cpu(0);

    if (o.core >= 0) {
        cpu_set_t cs; CPU_ZERO(&cs); CPU_SET(o.core, &cs);
        if (sched_setaffinity(0, sizeof cs, &cs) != 0) std::fprintf(stderr, "i2s: sched_setaffinity: %s\n", std::strerror(errno));
    }
    bool locked = mlockall(MCL_CURRENT) == 0;  // MCL_FUTURE broke thread creation earlier; covers the rings (touched above)
    int fifo_ok = 0, fifo_errno = 0;
    if (o.fifo > 0) {
        sched_param sp{}; sp.sched_priority = o.fifo;
        fifo_ok = sched_setscheduler(0, SCHED_FIFO, &sp) == 0; fifo_errno = fifo_ok ? 0 : errno;
    }

    snd_pcm_t *cap = nullptr, *play = nullptr;
    int r;
    if ((r = snd_pcm_open(&cap, o.cap_dev.c_str(), SND_PCM_STREAM_CAPTURE, 0)) < 0 ||
        (r = snd_pcm_open(&play, o.play_dev.c_str(), SND_PCM_STREAM_PLAYBACK, 0)) < 0) {
        std::fprintf(stderr, "i2s: cannot open %s / %s: %s\n", o.cap_dev.c_str(), o.play_dev.c_str(), snd_strerror(r));
        return 2;
    }
    snd_pcm_uframes_t per_c, buf_c, per_p, buf_p;
    const char* err = "";
    if (!setup_stream(cap, o, per_c, buf_c, false, &err)) { std::fprintf(stderr, "i2s: capture setup failed at %s\n", err); return 2; }
    if (!setup_stream(play, o, per_p, buf_p, true, &err)) { std::fprintf(stderr, "i2s: playback setup failed at %s\n", err); return 2; }
    if (per_c != per_p || buf_c != buf_p) { std::fprintf(stderr, "i2s: capture/playback params differ (buffer %lu/%lu)\n", buf_c, buf_p); return 2; }
    link_pcm(o, cap, play);
    const int P = int(per_c), CH = int(o.channels);
    const double T_us = 1e6 * P / o.rate;

    double t_start = mono_raw();
    wk.t_start = t_start;
    std::printf("{\"bench\":\"i2s\",\"variant\":\"start\",\"device\":\"%s\",\"play_device\":\"%s\",\"cap_device\":\"%s\",\"linked\":%s,\"rate\":%u,\"channels\":%u,\"format\":\"%s\",\"period\":%d,"
                "\"buffer\":%lu,\"buffer_ms\":%.3f,\"core\":%d,\"fifo\":%d,\"fifo_ok\":%d,\"fifo_errno\":%d,\"mlock\":%d,"
                "\"checker_core\":%d,\"correct_phase\":\"%s\",\"provoke_xruns\":%d,\"pattern\":\"%s\",\"ring_slots\":%zu,"
                "\"temp_c\":%.1f,\"cpu_mhz\":%.0f,\"seconds\":%.0f}\n",
                o.device.c_str(), o.play_dev.c_str(), o.cap_dev.c_str(), g_linked ? "true" : "false", o.rate, o.channels, o.format.c_str(), P, (unsigned long)buf_c, 1000.0 * double(buf_c) / o.rate,
                o.core, o.fifo, fifo_ok, fifo_errno, locked, o.checker_core, o.correct.c_str(), o.provoke, o.pattern.c_str(), RC,
                temp_c(), cpu_mhz(), o.seconds);
    std::fflush(stdout);

    std::thread gen_th, chk_th;
    if (threaded) {
        gen_th = std::thread([&]() {
            thread_setup(o.checker_core);
            uint64_t loops = 0;
            while (!stop) {
                if (!tg.topup(txr.cap)) std::this_thread::sleep_for(std::chrono::milliseconds(2));
                if ((++loops & 15) == 0) gen_cpu = thread_cpu();
            }
            gen_cpu = thread_cpu();
        });
        chk_th = std::thread([&]() {
            thread_setup(o.checker_core);
            uint64_t loops = 0;
            for (;;) {
                bool last = stop.load();
                int n = wk.drain();
                if ((++loops & 31) == 0 || last) wk.st.cpu_s = thread_cpu();
                if (last) break;
                if (!n) std::this_thread::sleep_for(std::chrono::microseconds(700));
            }
        });
    }

    std::vector<int32_t> pbuf(size_t(P) * CH), cbuf(size_t(P) * CH);
    const int NB = 200000;  // 1 us bins of (interval - period), overflow in the last bin
    std::vector<uint32_t> hist(NB + 1, 0);
    uint64_t xr_cap = 0, xr_play = 0, suspends = 0, periods = 0, frames_total = 0, segments = 0, provoked = 0;
    uint64_t late1500 = 0, late5000 = 0;
    // clock check: sums over xrun-free segments (frames between first and last read return vs time), and htstamp variant
    double clk_frames = 0, clk_time = 0, hw_frames = 0, hw_time = 0;
    double max_late = 0, max_interval = 0, min_interval = 1e30;
    snd_pcm_sframes_t max_avail = 0;
    uint64_t seg_first_k = 0, seg_k = 0; double seg_t0 = 0, seg_tl = 0, prev_t = 0;
    bool seg_have_first = false;
    int fatal = 0;
    // I/O thread CPU: highest in any 1 s window
    double io_cpu_max = 0, win_t = t_start, win_c = thread_cpu();
    // provoked xruns: evenly spaced over --seconds, skipping the first 5 s
    std::vector<double> prov_t;
    for (int i = 0; i < o.provoke; i++) prov_t.push_back(5.0 + (double(i) + 0.5) * std::max(0.0, o.seconds - 5.0) / o.provoke);
    size_t prov_next = 0;

    auto seg_close = [&]() {
        if (seg_have_first && seg_k > seg_first_k) {
            clk_frames += double(seg_k - seg_first_k) * P; clk_time += seg_tl - seg_t0;
            snd_pcm_status_t* st; snd_pcm_status_alloca(&st);
            if (snd_pcm_status(cap, st) == 0) {  // htstamp = time of the hw pointer; frames in hardware = read + avail
                snd_htimestamp_t ht, tr; snd_pcm_status_get_htstamp(st, &ht); snd_pcm_status_get_trigger_htstamp(st, &tr);
                double dt = double(ht.tv_sec - tr.tv_sec) + 1e-9 * double(ht.tv_nsec - tr.tv_nsec);
                if (dt > 1 && tr.tv_sec != 0) { hw_frames += double(seg_k) * P + double(snd_pcm_status_get_avail(st)); hw_time += dt; }
            }
        }
        seg_have_first = false;
    };
    auto ppm = [&](double fr, double t) { return t > 0 ? (fr / (t * o.rate) - 1.0) * 1e6 : 0.0; };
    auto pct = [&](double q) {  // lateness percentile in us from the histogram
        uint64_t tot = 0; for (auto v : hist) tot += v;
        if (!tot) return 0.0;
        uint64_t need = uint64_t(double(tot) * q), acc = 0;
        for (int i = 0; i <= NB; i++) { acc += hist[size_t(i)]; if (acc > need) return double(i); }
        return double(NB);
    };
    uint64_t short_reads = 0;
    auto stats_line = [&](const char* variant, double t_now) {
        double cppm = ppm(clk_frames, clk_time), hppm = ppm(hw_frames, hw_time);
        auto& s = wk.st;
        double dly = s.delay_frames.load();
        int sshift = s.slot_shift.load();
        double io_cpu = thread_cpu();
        double ck_cpu = threaded ? s.cpu_s.load() : -1.0, gn_cpu = threaded ? gen_cpu.load() : -1.0;
        double tn = std::max(t_now, 1e-3);
        std::printf("{\"bench\":\"i2s\",\"variant\":\"%s\",\"t_s\":%.1f,\"frames\":%llu,\"periods\":%llu,\"segments\":%llu,"
                    "\"xruns_capture\":%llu,\"xruns_playback\":%llu,\"suspends\":%llu,\"provoked\":%llu,"
                    "\"delay_frames\":%.1f,\"slot_shift\":%d,\"delay_us\":%.2f,\"locked\":%d,\"acquisitions\":%llu,\"acq_failures\":%llu,\"resyncs\":%llu,"
                    "\"verified_frames\":%llu,\"checked_frames\":%llu,\"skipped_frames\":%llu,\"mismatch_frames\":%llu,\"bit_errors\":%llu,"
                    "\"rx_ring_dropped_frames\":%llu,\"tx_ring_underrun_frames\":%llu,\"corrections\":%llu,\"corrections_applied\":%llu,"
                    "\"phase1_starts\":%llu,\"phase_nonzero_after\":%llu,\"phase_changes\":%llu,"
                    "\"clock_ppm\":%.3f,\"clock_ppm_hwstamp\":%.3f,\"clock_span_s\":%.1f,"
                    "\"late_max_us\":%.0f,\"late_p9999_us\":%.0f,\"late_p999_us\":%.0f,\"late_over_1500us\":%llu,\"late_over_5000us\":%llu,"
                    "\"interval_min_us\":%.1f,\"interval_max_us\":%.1f,"
                    "\"io_cpu_s\":%.3f,\"io_cpu_per_s\":%.4f,\"io_cpu_max_1s\":%.4f,\"checker_cpu_per_s\":%.4f,\"gen_cpu_per_s\":%.4f,"
                    "\"short_reads\":%llu,\"cap_avail_max_frames\":%ld,\"temp_c\":%.1f,\"cpu_mhz\":%.0f}\n",
                    variant, t_now, (unsigned long long)frames_total, (unsigned long long)periods, (unsigned long long)segments,
                    (unsigned long long)xr_cap, (unsigned long long)xr_play, (unsigned long long)suspends, (unsigned long long)provoked,
                    dly, sshift, dly >= 0 ? dly * 1e6 / o.rate : -1.0, s.locked.load(), (unsigned long long)s.acq.load(),
                    (unsigned long long)s.acq_fail.load(), (unsigned long long)s.resyncs.load(), (unsigned long long)s.verified.load(),
                    (unsigned long long)s.checked.load(), (unsigned long long)s.skipped.load(),
                    (unsigned long long)s.mismatch.load(), (unsigned long long)s.bits.load(),
                    (unsigned long long)io.rx_dropped_frames, (unsigned long long)io.tx_under_frames, (unsigned long long)s.corrections.load(),
                    (unsigned long long)io.corr_applied, (unsigned long long)s.phase1_before.load(), (unsigned long long)s.nonzero_after.load(),
                    (unsigned long long)s.phase_changes.load(),
                    cppm, hppm, clk_time,
                    max_late, pct(0.9999), pct(0.999), (unsigned long long)late1500, (unsigned long long)late5000,
                    min_interval < 1e29 ? min_interval : -1.0, max_interval,
                    io_cpu, io_cpu / tn, io_cpu_max, ck_cpu >= 0 ? ck_cpu / tn : -1.0, gn_cpu >= 0 ? gn_cpu / tn : -1.0,
                    (unsigned long long)short_reads, (long)max_avail, temp_c(), cpu_mhz());
        std::fflush(stdout);
    };

    // (re)start the linked pair: prepare, prefill the whole playback ring from the TX ring, start
    auto restart = [&](double t) -> bool {
        int e;
        snd_pcm_drop(cap);
        if (!g_linked) snd_pcm_drop(play);  // unlinked fallback (task 0079 item 3b): the playback stream is handled by hand
        if ((e = snd_pcm_prepare(cap)) < 0) { std::fprintf(stderr, "i2s: prepare: %s\n", snd_strerror(e)); return false; }
        if (!g_linked && (e = snd_pcm_prepare(play)) < 0) { std::fprintf(stderr, "i2s: prepare play: %s\n", snd_strerror(e)); return false; }
        const size_t npre = size_t(buf_c) / size_t(P);
        if (threaded) { for (int i = 0; i < 3000 && txr.size() < npre; i++) std::this_thread::sleep_for(std::chrono::milliseconds(1)); }
        else tg.topup(64);
        io.on_restart(t);
        for (size_t k = 0; k < npre; k++) {
            io.tx_block(pbuf.data(), t);
            snd_pcm_sframes_t w = snd_pcm_writei(play, pbuf.data(), snd_pcm_uframes_t(P));
            if (w < 0) { std::fprintf(stderr, "i2s: prefill: %s\n", snd_strerror(int(w))); return false; }
            if (w != P) { std::fprintf(stderr, "i2s: short prefill write\n"); return false; }
            if (!threaded) tg.topup(64);
        }
        if ((e = snd_pcm_start(cap)) < 0) { std::fprintf(stderr, "i2s: start: %s\n", snd_strerror(e)); return false; }
        if (!g_linked && (e = snd_pcm_start(play)) < 0) { std::fprintf(stderr, "i2s: start play: %s\n", snd_strerror(e)); return false; }
        segments++; seg_k = 0; seg_first_k = 0; seg_have_first = false;
        return true;
    };
    if (!restart(mono_raw())) { stop = true; if (gen_th.joinable()) gen_th.join(); if (chk_th.joinable()) chk_th.join(); return 2; }

    double next_report = t_start + o.report_s;
    for (;;) {
        double now = mono_raw();
        if (now - t_start >= o.seconds) break;
        if (prov_next < prov_t.size() && now - t_start >= prov_t[prov_next]) {  // provoked xrun: stop reading for 30 ms (ring is 20 ms)
            prov_next++; provoked++;
            timespec ts{0, 30 * 1000 * 1000}; nanosleep(&ts, nullptr);
        }
        snd_pcm_sframes_t n = snd_pcm_readi(cap, cbuf.data(), snd_pcm_uframes_t(P));
        // a blocking read can return fewer frames (seen 2026-11-12 under a SCHED_FIFO load on the same core): read the rest
        while (n >= 0 && n < P) {
            short_reads++;
            snd_pcm_sframes_t m = snd_pcm_readi(cap, cbuf.data() + size_t(n) * size_t(CH), snd_pcm_uframes_t(P - n));
            if (m < 0) { n = m; break; }
            n += m;
        }
        double t = mono_raw();
        bool bad = false;
        if (n == -EPIPE) { xr_cap++; bad = true; }
        else if (n == -ESTRPIPE) { suspends++; bad = true; }
        else if (n < 0) { std::fprintf(stderr, "i2s: readi: %s\n", snd_strerror(int(n))); fatal = 1; break; }
        if (!bad) {
            seg_k++; frames_total += uint64_t(P); periods++;
            if (!seg_have_first) { seg_have_first = true; seg_first_k = seg_k; seg_t0 = t; }
            else {
                double iv = (t - prev_t) * 1e6, late = iv - T_us;
                if (iv > max_interval) max_interval = iv;
                if (iv < min_interval) min_interval = iv;
                if (late > max_late) max_late = late;
                if (late > 1500) late1500++;
                if (late > 5000) late5000++;
                int bin = late <= 0 ? 0 : int(std::min<double>(late, NB));
                hist[size_t(bin)]++;
            }
            seg_tl = t; prev_t = t;
            snd_pcm_sframes_t av = snd_pcm_avail_update(cap);
            if (av > max_avail) max_avail = av;
            io.rx_block(cbuf.data(), t);
            if (!threaded) wk.drain();
            io.tx_block(pbuf.data(), t);
            snd_pcm_sframes_t w = snd_pcm_writei(play, pbuf.data(), snd_pcm_uframes_t(P));
            if (w == -EPIPE) { xr_play++; bad = true; }
            else if (w == -ESTRPIPE) { suspends++; bad = true; }
            else if (w < 0) { std::fprintf(stderr, "i2s: writei: %s\n", snd_strerror(int(w))); fatal = 1; break; }
            else if (w != P) { std::fprintf(stderr, "i2s: short write %ld\n", long(w)); fatal = 1; break; }
            if (!threaded) tg.topup(64);
        }
        if (bad) {
            // the pattern counter keeps running: frames of the failed write are simply never played
            double ts = t - t_start;
            std::printf("{\"bench\":\"i2s\",\"variant\":\"xrun\",\"t_s\":%.3f,\"xruns_capture\":%llu,\"xruns_playback\":%llu,\"suspends\":%llu}\n",
                        ts, (unsigned long long)xr_cap, (unsigned long long)xr_play, (unsigned long long)suspends);
            std::fflush(stdout);
            seg_close();
            for (int tries = 0; tries < 5 && snd_pcm_state(cap) == SND_PCM_STATE_SUSPENDED; tries++) { snd_pcm_resume(cap); }
            if (!restart(t)) { fatal = 1; break; }
        }
        if (t - win_t >= 1.0) {  // I/O thread CPU in 1 s windows
            double c = thread_cpu();
            double f = (c - win_c) / (t - win_t);
            if (f > io_cpu_max) io_cpu_max = f;
            win_t = t; win_c = c;
        }
        if (t >= next_report) { stats_line("progress", t - t_start); next_report += o.report_s; }
    }
    seg_close();
    double t_end = mono_raw() - t_start;
    stop = true;
    if (gen_th.joinable()) gen_th.join();
    if (chk_th.joinable()) chk_th.join();
    wk.drain();
    stats_line("final", t_end);
    bool ok = !fatal && xr_cap <= provoked && xr_play == 0 && suspends == 0 && wk.st.mismatch == 0 && wk.st.bits == 0 &&
              wk.st.acq > 0 && wk.st.locked && (wk.marker || wk.chk.resyncs == 0) && xr_cap == provoked;
    std::printf("{\"bench\":\"i2s\",\"variant\":\"end\",\"t_s\":%.1f,\"temp_c\":%.1f,\"cpu_mhz\":%.0f,\"pass\":%d,"
                "\"note\":\"clock_ppm = 192 kHz frame count against CLOCK_MONOTONIC_RAW (board 24 MHz crystal): the difference of two oscillators; "
                "clock_ppm_hwstamp uses the driver's hw pointer time stamps; pass counts provoked xruns as expected\"}\n", t_end, temp_c(), cpu_mhz(), ok);
    std::fflush(stdout);
    snd_pcm_drop(cap);
    snd_pcm_close(play); snd_pcm_close(cap);
    return ok ? 0 : 1;
}
// ---------------------------------------------------------------- start experiments (task 0064 item 2(b))
struct SegRes { int phase = -1; uint64_t skipped = 0, mism = 0, bits = 0; long lag = -1; int phase_steady = -1; double steady_frac = 0; uint64_t relocks = 0; };
struct LagState { long lag = -1; bool set = false; };
struct Trace {  // (time, playback counter estimate = frames written - snd_pcm_delay), written by whoever feeds the playback
    std::mutex m; std::deque<std::pair<double, double>> d; double rate = 192000;
    void add(double t, double p) { std::lock_guard<std::mutex> l(m); d.emplace_back(t, p); if (d.size() > 8192) d.pop_front(); }
    double at(double t, bool& ok) {
        std::lock_guard<std::mutex> l(m);
        for (auto it = d.rbegin(); it != d.rend(); ++it) if (it->first <= t) { ok = true; return it->second + (t - it->first) * rate; }
        ok = false; return 0;
    }
};
static SegRes mk_seg(const MarkerDec& d, const LagState& ls) {
    SegRes r; r.phase = d.found ? d.phase : -1; r.skipped = d.found ? d.skipped : 0; r.mism = d.mism; r.bits = d.bits; r.lag = ls.lag;
    r.phase_steady = d.steady_phase(&r.steady_frac); r.relocks = d.relocks;
    return r;
}
// lag: playback counter at the time of the first valid captured frame minus the counter carried by that frame (mod 65536)
static void post_feed(const MarkerDec& dec, Trace& tr, snd_pcm_t* cap, int frames, double t, double rate, int CH, LagState& ls) {
    if (dec.found_in_call < 0 || ls.set) return;
    ls.set = true;
    snd_pcm_sframes_t av = snd_pcm_avail_update(cap);
    if (av < 0) av = 0;
    int after = frames - 1 - dec.found_in_call / CH;  // frames of this block after the first valid frame
    double tf = t - (double(after) + double(av)) / rate;  // estimated time at which that frame was captured
    bool ok; double p = tr.at(tf, ok);
    if (!ok) return;
    int64_t P = int64_t(std::llround(p));
    ls.lag = long((((P - int64_t(dec.nv)) % 65536) + 65536) % 65536);
}
static void rt_setup(const Opt& o) {
    if (o.core >= 0) { cpu_set_t cs; CPU_ZERO(&cs); CPU_SET(o.core, &cs); sched_setaffinity(0, sizeof cs, &cs); }
    if (o.fifo > 0) { sched_param sp{}; sp.sched_priority = o.fifo; if (sched_setscheduler(0, SCHED_FIFO, &sp) != 0) std::fprintf(stderr, "i2s: SCHED_FIFO: %s\n", std::strerror(errno)); }
}
static bool open_pcm(const Opt& o, bool is_play, snd_pcm_t** h, snd_pcm_uframes_t* per, snd_pcm_uframes_t* buf) {
    int r = snd_pcm_open(h, (is_play ? o.play_dev : o.cap_dev).c_str(), is_play ? SND_PCM_STREAM_PLAYBACK : SND_PCM_STREAM_CAPTURE, 0);
    if (r < 0) { std::fprintf(stderr, "i2s: cannot open %s: %s\n", (is_play ? o.play_dev : o.cap_dev).c_str(), snd_strerror(r)); return false; }
    const char* err = "";
    if (!setup_stream(*h, o, *per, *buf, is_play, &err)) { std::fprintf(stderr, "i2s: %s setup failed at %s\n", is_play ? "playback" : "capture", err); return false; }
    return true;
}
static uint64_t prefill_frames(const Opt& o, snd_pcm_uframes_t buf, int P) {
    if (o.prefill == "none") return 0;
    if (o.prefill == "period") return uint64_t(P);
    if (o.prefill == "half") return std::max<uint64_t>(uint64_t(P), (buf / 2 / uint64_t(P)) * uint64_t(P));
    return buf;
}
static bool do_prefill(snd_pcm_t* play, Gen& gen, std::vector<int32_t>& pbuf, int CH, int P, uint64_t frames) {
    while (frames > 0) {
        int n = int(std::min<uint64_t>(frames, uint64_t(P)));
        gen.fill(pbuf.data(), n, CH);
        snd_pcm_sframes_t w = snd_pcm_writei(play, pbuf.data(), snd_pcm_uframes_t(n));
        if (w < 0) { std::fprintf(stderr, "i2s: prefill: %s\n", snd_strerror(int(w))); return false; }
        frames -= uint64_t(n);
    }
    return true;
}
static int start_h(snd_pcm_t* h) { return snd_pcm_state(h) == SND_PCM_STATE_RUNNING ? 0 : snd_pcm_start(h); }

static int run_start_exp(const Opt& o) {
    g_marker = true; g_s32 = o.format != "S24_LE";
    if (o.pattern != "marker") std::fprintf(stderr, "i2s: start experiments always use the marker pattern\n");
    mlockall(MCL_CURRENT);
    rt_setup(o);
    const int CH = int(o.channels), P = int(o.period);
    const double rate = o.rate;
    const bool lnk = o.mode == "linked";
    Trace tr; tr.rate = rate;
    std::atomic<uint64_t> xr_cap(0), xr_play(0);
    Gen gen;
    std::vector<int32_t> pbuf(size_t(P) * size_t(CH)), cbuf(size_t(P) * size_t(CH));
    struct Rec { SegRes r; uint64_t xc, xp; };
    std::vector<Rec> recs;
    auto trace_sample = [&](snd_pcm_t* pl, uint64_t written) {
        snd_pcm_sframes_t d;
        if (snd_pcm_delay(pl, &d) == 0) tr.add(mono_raw(), double(written) - double(d));
    };
    auto emit = [&](int n, const SegRes& r, uint64_t xc, uint64_t xp, int segs) {
        std::printf("{\"bench\":\"i2s\",\"variant\":\"start_result\",\"linked\":%s,\"mode\":\"%s\",\"n\":%d,\"order\":\"%s\",\"prefill\":\"%s\",\"slot_phase\":%d,"
                    "\"skipped_frames\":%llu,\"lag_frames\":%ld,\"mismatch_frames\":%llu,\"bit_errors\":%llu,\"xruns_capture\":%llu,\"xruns_playback\":%llu,\"segments\":%d,"
                    "\"phase_steady\":%d,\"steady_frac\":%.4f,\"relocks\":%llu}\n",
                    g_linked ? "true" : "false", o.mode.c_str(), n, lnk ? o.order.c_str() : "-", o.prefill.c_str(), r.phase, (unsigned long long)r.skipped, r.lag,
                    (unsigned long long)r.mism, (unsigned long long)r.bits, (unsigned long long)xc, (unsigned long long)xp, segs,
                    r.phase_steady, r.steady_frac, (unsigned long long)r.relocks);
        std::fflush(stdout);
        recs.push_back({r, xc, xp});
    };
    std::printf("{\"bench\":\"i2s\",\"variant\":\"start_config\",\"device\":\"%s\",\"play_device\":\"%s\",\"cap_device\":\"%s\",\"rate\":%u,\"channels\":%u,\"format\":\"%s\",\"period\":%d,\"buffer_ms\":%.2f,"
                "\"mode\":\"%s\",\"order\":\"%s\",\"prefill\":\"%s\",\"start_threshold\":%ld,\"starts\":%d,\"start_seconds\":%.2f,\"core\":%d,\"fifo\":%d}\n",
                o.device.c_str(), o.play_dev.c_str(), o.cap_dev.c_str(), o.rate, o.channels, o.format.c_str(), P, o.buffer_ms, o.mode.c_str(), o.order.c_str(), o.prefill.c_str(), o.start_thr,
                o.starts, o.start_seconds, o.core, o.fifo);
    std::fflush(stdout);

    // capture reads for start_seconds, feeds the decoder; optionally writes one period to `play` after each read (linked loop)
    auto read_loop = [&](snd_pcm_t* cap, snd_pcm_t* play, MarkerDec& dec, LagState& ls) {
        uint64_t total = uint64_t(o.start_seconds * rate), done = 0;
        while (done < total) {
            snd_pcm_sframes_t n = snd_pcm_readi(cap, cbuf.data(), snd_pcm_uframes_t(P));
            double t = mono_raw();
            if (n < 0) { if (n == -EPIPE) xr_cap++; else std::fprintf(stderr, "i2s: readi: %s\n", snd_strerror(int(n))); break; }
            dec.feed(cbuf.data(), int(n));
            post_feed(dec, tr, cap, int(n), t, rate, CH, ls);
            done += uint64_t(n);
            if (play) {
                gen.fill(pbuf.data(), P, CH);
                snd_pcm_sframes_t w = snd_pcm_writei(play, pbuf.data(), snd_pcm_uframes_t(P));
                if (w < 0) { if (w == -EPIPE) xr_play++; else std::fprintf(stderr, "i2s: writei: %s\n", snd_strerror(int(w))); break; }
                trace_sample(play, gen.n);
            }
        }
    };
    int fatal = 0;

    // task 0066 item 1 (E7): one warm-up of the linked pair before the starts. W1 open + prepare + close without start;
    // W2 start and stop at once; W3 100 ms stream; W4 5 s stream; W5 start, 200 ms stream, then no read / write for 40 ms
    // (ring 20 ms: xrun), close. Prints one "warmup" line (wall time from open to close, phase if the decoder locked).
    if (o.warmup != "none") {
        double tw0 = mono_raw();
        snd_pcm_t *cap = nullptr, *play = nullptr; snd_pcm_uframes_t pc = 0, bc = 0, pp = 0, bp = 0;
        if (!open_pcm(o, false, &cap, &pc, &bc) || !open_pcm(o, true, &play, &pp, &bp)) return 2;
        int e = link_pcm(o, cap, play) ? 0 : -1;
        uint64_t xc0 = xr_cap, xp0 = xr_play;
        snd_pcm_prepare(cap);
        MarkerDec dec; dec.ch = CH; LagState ls; bool started = false;
        if (o.warmup != "W1") {
            if (!do_prefill(play, gen, pbuf, CH, P, prefill_frames(o, bp, P))) return 2;
            if ((e = start_h(cap)) < 0) { std::fprintf(stderr, "i2s: warmup start: %s\n", snd_strerror(e)); return 2; }
            started = true;
            trace_sample(play, gen.n);
            double secs = o.warmup == "W3" ? 0.1 : o.warmup == "W4" ? 5.0 : o.warmup == "W5" ? 0.2 : 0.0;
            if (secs > 0) { uint64_t total = uint64_t(secs * rate), done = 0;
                while (done < total) {
                    snd_pcm_sframes_t n = snd_pcm_readi(cap, cbuf.data(), snd_pcm_uframes_t(P));
                    if (n < 0) { if (n == -EPIPE) xr_cap++; break; }
                    dec.feed(cbuf.data(), int(n)); done += uint64_t(n);
                    gen.fill(pbuf.data(), P, CH);
                    snd_pcm_sframes_t w = snd_pcm_writei(play, pbuf.data(), snd_pcm_uframes_t(P));
                    if (w < 0) { if (w == -EPIPE) xr_play++; break; }
                }
            }
            if (o.warmup == "W5") {
                std::this_thread::sleep_for(std::chrono::milliseconds(40));
                snd_pcm_sframes_t n = snd_pcm_readi(cap, cbuf.data(), snd_pcm_uframes_t(P));
                if (n == -EPIPE) xr_cap++;
                if (snd_pcm_state(play) == SND_PCM_STATE_XRUN) xr_play++;
            }
            dec.finish(true);
        }
        snd_pcm_drop(cap); snd_pcm_drop(play);
        snd_pcm_close(play); snd_pcm_close(cap);
        double ms = (mono_raw() - tw0) * 1e3;
        std::printf("{\"bench\":\"i2s\",\"variant\":\"warmup\",\"warmup\":\"%s\",\"started\":%d,\"ms\":%.1f,\"slot_phase\":%d,\"xruns_capture\":%llu,\"xruns_playback\":%llu}\n",
                    o.warmup.c_str(), started ? 1 : 0, ms, started && dec.found ? dec.phase : -1,
                    (unsigned long long)(xr_cap - xc0), (unsigned long long)(xr_play - xp0));
        std::fflush(stdout);
        xr_cap = xc0; xr_play = xp0;  // the warm-up's own xruns are not counted in the starts
    }

    if (lnk) {
        for (int n = 0; n < o.starts && !fatal; n++) {
            snd_pcm_t *cap = nullptr, *play = nullptr; snd_pcm_uframes_t pc = 0, bc = 0, pp = 0, bp = 0;
            if (!open_pcm(o, false, &cap, &pc, &bc) || !open_pcm(o, true, &play, &pp, &bp)) return 2;
            bool link = o.order == "linked";
            int e;
            if (link && !link_pcm(o, cap, play)) link = false;  // unlinked fallback: continue with the unlinked order logic below
            uint64_t xc0 = xr_cap, xp0 = xr_play;
            snd_pcm_prepare(cap);
            if (!link) snd_pcm_prepare(play);
            if (!do_prefill(play, gen, pbuf, CH, P, prefill_frames(o, bp, P))) { fatal = 1; break; }
            if (link) e = start_h(cap);
            else if (o.order == "cap-first") { e = start_h(cap); if (e >= 0) e = start_h(play); }
            else { e = start_h(play); if (e >= 0) e = start_h(cap); }
            if (e < 0) { std::fprintf(stderr, "i2s: start: %s\n", snd_strerror(e)); fatal = 1; break; }
            trace_sample(play, gen.n);
            MarkerDec dec; dec.ch = CH; LagState ls;
            read_loop(cap, play, dec, ls);
            dec.finish(true);
            emit(n, mk_seg(dec, ls), xr_cap - xc0, xr_play - xp0, 1);
            snd_pcm_drop(cap); snd_pcm_drop(play);
            snd_pcm_close(play); snd_pcm_close(cap);
        }
    } else if (o.mode == "rx-restart") {
        snd_pcm_t *cap = nullptr, *play = nullptr; snd_pcm_uframes_t pc = 0, bc = 0, pp = 0, bp = 0;
        if (!open_pcm(o, false, &cap, &pc, &bc) || !open_pcm(o, true, &play, &pp, &bp)) return 2;
        std::atomic<bool> stop(false), ready(false); std::atomic<int> perr(0);
        std::thread th([&]() {
            rt_setup(o);
            std::vector<int32_t> tb(size_t(P) * size_t(CH));
            snd_pcm_prepare(play);
            if (!do_prefill(play, gen, tb, CH, P, prefill_frames(o, bp, P))) { perr = -1; ready = true; return; }
            int e = start_h(play);
            if (e < 0) { std::fprintf(stderr, "i2s: play start: %s\n", snd_strerror(e)); perr = e; ready = true; return; }
            trace_sample(play, gen.n);
            ready = true;
            while (!stop) {
                gen.fill(tb.data(), P, CH);
                snd_pcm_sframes_t w = snd_pcm_writei(play, tb.data(), snd_pcm_uframes_t(P));
                if (w == -EPIPE) {
                    xr_play++; snd_pcm_prepare(play);
                    do_prefill(play, gen, tb, CH, P, prefill_frames(o, bp, P)); start_h(play); continue;
                }
                if (w < 0) { std::fprintf(stderr, "i2s: writei: %s\n", snd_strerror(int(w))); perr = int(w); break; }
                trace_sample(play, gen.n);
            }
        });
        for (int i = 0; i < 2000 && !ready; i++) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        std::this_thread::sleep_for(std::chrono::milliseconds(200));
        for (int n = 0; n < o.starts && !perr; n++) {
            uint64_t xc0 = xr_cap, xp0 = xr_play;
            snd_pcm_drop(cap);
            int e = snd_pcm_prepare(cap);
            if (e >= 0) e = snd_pcm_start(cap);
            if (e < 0) { std::fprintf(stderr, "i2s: capture start: %s\n", snd_strerror(e)); fatal = 1; break; }
            MarkerDec dec; dec.ch = CH; LagState ls;
            read_loop(cap, nullptr, dec, ls);
            dec.finish(true);
            emit(n, mk_seg(dec, ls), xr_cap - xc0, xr_play - xp0, 1);
            snd_pcm_drop(cap);
        }
        stop = true; th.join();
        snd_pcm_drop(play); snd_pcm_close(play); snd_pcm_close(cap);
        if (perr) fatal = 1;
    } else {  // tx-restart
        snd_pcm_t *cap = nullptr, *play = nullptr; snd_pcm_uframes_t pc = 0, bc = 0, pp = 0, bp = 0;
        if (!open_pcm(o, false, &cap, &pc, &bc) || !open_pcm(o, true, &play, &pp, &bp)) return 2;
        std::atomic<bool> stop(false), ready(false);
        std::mutex segm; std::vector<SegRes> segs;
        std::thread th([&]() {
            rt_setup(o);
            std::vector<int32_t> cb(size_t(P) * size_t(CH));
            snd_pcm_prepare(cap);
            if (snd_pcm_start(cap) < 0) std::fprintf(stderr, "i2s: capture start failed\n");
            ready = true;
            MarkerDec dec; dec.ch = CH; dec.gap = true; LagState ls;
            while (!stop) {
                snd_pcm_sframes_t n = snd_pcm_readi(cap, cb.data(), snd_pcm_uframes_t(P));
                double t = mono_raw();
                if (n == -EPIPE) { xr_cap++; dec.reset(); ls = LagState(); snd_pcm_prepare(cap); snd_pcm_start(cap); continue; }
                if (n < 0) { std::fprintf(stderr, "i2s: readi: %s\n", snd_strerror(int(n))); break; }
                dec.feed(cb.data(), int(n));
                post_feed(dec, tr, cap, int(n), t, rate, CH, ls);
                if (dec.ended) {
                    dec.finish(false);
                    { std::lock_guard<std::mutex> l(segm); segs.push_back(mk_seg(dec, ls)); }
                    dec.reset(); ls = LagState();
                }
            }
        });
        for (int i = 0; i < 2000 && !ready; i++) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        std::this_thread::sleep_for(std::chrono::milliseconds(200));
        size_t consumed = 0;
        for (int n = 0; n < o.starts && !fatal; n++) {
            uint64_t xc0 = xr_cap, xp0 = xr_play;
            snd_pcm_drop(play);
            snd_pcm_prepare(play);
            if (!do_prefill(play, gen, pbuf, CH, P, prefill_frames(o, bp, P))) { fatal = 1; break; }
            int e = start_h(play);
            if (e < 0) { std::fprintf(stderr, "i2s: play start: %s\n", snd_strerror(e)); fatal = 1; break; }
            trace_sample(play, gen.n);
            uint64_t total = uint64_t(o.start_seconds * rate), done = 0;
            while (done < total) {
                gen.fill(pbuf.data(), P, CH);
                snd_pcm_sframes_t w = snd_pcm_writei(play, pbuf.data(), snd_pcm_uframes_t(P));
                if (w < 0) { if (w == -EPIPE) xr_play++; else std::fprintf(stderr, "i2s: writei: %s\n", snd_strerror(int(w))); break; }
                done += uint64_t(w);
                trace_sample(play, gen.n);
            }
            snd_pcm_drop(play);
            std::this_thread::sleep_for(std::chrono::milliseconds(150));  // the capture thread sees the gap and closes the segment
            SegRes r; int nseg = 0;
            {
                std::lock_guard<std::mutex> l(segm);
                for (; consumed < segs.size(); consumed++, nseg++) {
                    if (nseg == 0) r = segs[consumed]; else { r.mism += segs[consumed].mism; r.bits += segs[consumed].bits; }
                }
            }
            emit(n, r, xr_cap - xc0, xr_play - xp0, nseg);
        }
        stop = true; th.join();
        snd_pcm_close(play); snd_pcm_close(cap);
    }

    int s0 = 0, s1 = 0, su = 0;
    for (auto& x : recs) { if (x.r.phase_steady == 0) s0++; else if (x.r.phase_steady == 1) s1++; else su++; }
    int p0 = 0, p1 = 0, pu = 0, po = 0; uint64_t mm = 0, be = 0, xc = 0, xp = 0, smin = ~0ull, smax = 0; long lmin = -1, lmax = -1;
    for (auto& x : recs) {
        if (x.r.phase == 0) p0++; else if (x.r.phase == 1) p1++; else if (x.r.phase < 0) pu++; else po++;
        mm += x.r.mism; be += x.r.bits; xc += x.xc; xp += x.xp;
        if (x.r.phase >= 0) { smin = std::min(smin, x.r.skipped); smax = std::max(smax, x.r.skipped); }
        if (x.r.lag >= 0) { if (lmin < 0 || x.r.lag < lmin) lmin = x.r.lag; if (x.r.lag > lmax) lmax = x.r.lag; }
    }
    std::printf("{\"bench\":\"i2s\",\"variant\":\"start_summary\",\"linked\":%s,\"mode\":\"%s\",\"order\":\"%s\",\"prefill\":\"%s\",\"starts\":%d,\"phase0\":%d,\"phase1\":%d,"
                "\"phase_other\":%d,\"phase_unknown\":%d,\"mismatch_frames\":%llu,\"bit_errors\":%llu,\"xruns_capture\":%llu,\"xruns_playback\":%llu,"
                "\"skipped_min\":%lld,\"skipped_max\":%lld,\"lag_min\":%ld,\"lag_max\":%ld,\"steady0\":%d,\"steady1\":%d,\"steady_unknown\":%d,\"fatal\":%d}\n",
                g_linked ? "true" : "false", o.mode.c_str(), lnk ? o.order.c_str() : "-", o.prefill.c_str(), int(recs.size()), p0, p1, po, pu, (unsigned long long)mm, (unsigned long long)be,
                (unsigned long long)xc, (unsigned long long)xp, smin == ~0ull ? -1LL : (long long)smin, (long long)smax, lmin, lmax, s0, s1, su, fatal);
    std::fflush(stdout);
    return fatal ? 2 : 0;
}
#endif  // HAVE_ALSA

// ---------------------------------------------------------------- file mode (task 0089 C.1, HAT group 5: chip delays)
// i2s_duplex --play-file IN.i2sf --cap-file OUT.i2sf [--tail-ms 50] --play-device DEV --cap-device DEV [--alsa-rate HZ] [--transmit] ...
// One linked start: the frames of IN (i2s_file.h) are played, the same number of frames plus the tail is captured into OUT (header: the rate
// of IN, period, overruns, start time; flag slave with --slave). Capture frame k and play frame k are counted from the same linked trigger
// (snd_pcm_link + one snd_pcm_start), so (capture index of a marker) - (play index of the marker) = the delay of the whole loop TX stream ->
// RX stream in frames. What is fixed and what can vary:
//  * fixed by the linked start: both DMA streams are started by one trigger (trigger time stamps of both recorded: trigger_diff_ns);
//  * NOT fixed by ALSA: the SoC side's FIFO / DMA fill at the start (how many frames the TX FIFO takes before frame 0 leaves on the wire and
//    how many the RX FIFO holds before the DMA delivers them; the Pi wire loopback of task 0079 saw a lag of 44-53 frames between starts).
//    It is inside the measured delay; its per-start estimate from the ALSA pointers at the first read is play_ahead_est_frames =
//    (frames the playback DMA has taken = prefill - snd_pcm_delay) - (frames the capture has delivered = period + snd_pcm_avail), in the
//    granularity of the DMA pointers (the FIFO contents are not in it);
//  * the slot shift of task 0064 (one 32-bit word, half a frame: I and Q exchanged and delayed): not seen in slave mode on the HAT (group 3,
//    1200 starts); the analysis tests every start for it (template against its mirror);
//  * the chip's interpolator / decimator: deterministic per configuration.
// An xrun (capture overrun or playback underrun) ends the start without recovery (the alignment would be lost): exit 3, counts in the
// summary. No file I/O inside the loop: IN is read before, OUT written after. Summary: one JSON line on stdout (variant file_result) and
// --summary FILE. Exit: 0 ok, 2 usage / open / setup, 3 xrun, 4 read / write error.
// File devices for the PC (no ALSA, no clock): --play-device file:PATH (the played raw frames, prefill and every write in order) or null;
// --cap-device file:PATH (raw frames read from PATH, zeros after its end) or loop:SLOTS (the played stream delayed by SLOTS 32-bit slots,
// zeros before: a slot shift is an odd SLOTS). The I/O sequence (prefill, read one period, write one period) is the one of the ALSA path.
struct FileOpt {
    std::string play_file, cap_file, summary, play_dev, cap_dev;
    unsigned alsa_rate = 0, period = 128;
    double buffer_ms = 20, tail_ms = 50;
    int core = -1, fifo = 0;
    bool slave = false, transmit = false, quiet = false;
    double loop_seconds = 0, snap_every_s = 240, max_lock_mb = 120;   // task 0092 H.2 (loop mode)
    bool xrun_continue = false;
    long long provoke_at = -1; int provoke_kind = 1;
};
static bool is_sim_dev(const std::string& d) { return d == "null" || d.compare(0, 5, "file:") == 0 || d.compare(0, 5, "loop:") == 0; }

static bool read_i2sf(const std::string& path, i2sf::Header& h, std::vector<int32_t>& frames, std::string& err) {
    FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) { err = "cannot open " + path + ": " + std::strerror(errno); return false; }
    uint8_t hb[i2sf::HEADER_BYTES];
    uint16_t off = 0;
    if (std::fread(hb, 1, sizeof hb, f) != sizeof hb) { std::fclose(f); err = "file shorter than the header"; return false; }
    if (const char* e = i2sf::decode_header(modem::Span<const uint8_t>(hb, sizeof hb), h, off)) { std::fclose(f); err = e; return false; }
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    uint64_t n = sz > long(off) ? uint64_t(sz - long(off)) / 8 : 0;
    if (h.frame_count && h.frame_count < n) n = h.frame_count;
    frames.assign(size_t(n) * 2, 0);
    std::fseek(f, long(off), SEEK_SET);
    size_t got = n ? std::fread(frames.data(), 8, size_t(n), f) : 0;
    std::fclose(f);
    if (got != size_t(n)) { err = "short read of the frames"; return false; }
    if (n == 0) { err = "no frames in " + path; return false; }
    return true;
}

// Task 0092 H.2: loop mode of the file mode (--loop-seconds): ONE linked start, the IN file played cyclically (stream frame k = file frame
// k mod nplay) for ceil(S * rate / nplay) cycles, snapshots of one file cycle + tail at cycle boundaries instead of the whole capture,
// optional recovery from xruns (--xrun-continue). Memory formula (MiB = 2^20 bytes, locked): 8 * nplay (the file) + nsnap * 8 * snap_frames
// (snap_frames = nplay + tail rounded up to whole periods = the length of a single-start capture) + 8 * max(65536, 2 * buffer) (playback block)
// + 8 * period (capture block) + 1000 * 40 (xrun list). The run is refused (exit 2) above --max-lock-mb. After an xrun the capture position
// jumps to the next cycle boundary B = ceil(c / nplay) * nplay (c = frame index of the failed read), the frames [c, B) are a gap (zeros in the
// snapshots), the playback buffer is prefilled from file frame 0 of cycle B / nplay.
struct XrunEv { uint64_t frame; int kind; uint64_t time_ns; double temp; };   // kind 1 capture, 2 playback
struct Snap { uint64_t start = 0, end = 0, cycle = 0, start_ns = 0; bool started = false, xr_inside = false; uint32_t overruns = 0; std::vector<int32_t> buf; };

static uint64_t realtime_ns() { timespec t; clock_gettime(CLOCK_REALTIME, &t); return uint64_t(t.tv_sec) * 1000000000ull + uint64_t(t.tv_nsec); }

static int run_loop(const FileOpt& fo, const i2sf::Header& ph, const std::vector<int32_t>& play, bool sim) {
    const int CH = 2, P = int(fo.period);
    const uint64_t nplay = play.size() / CH;
    const double rate = double(ph.sample_rate_hz);
    const uint64_t tail = uint64_t(std::llround(fo.tail_ms * 1e-3 * rate));
    const unsigned arate = fo.alsa_rate ? fo.alsa_rate : ph.sample_rate_hz;
    const uint64_t snap_frames = (nplay + tail + uint64_t(P) - 1) / uint64_t(P) * uint64_t(P);
    const uint64_t cycles = std::max<uint64_t>(1, uint64_t(std::ceil(fo.loop_seconds * rate / double(nplay))));
    const uint64_t total = ((cycles - 1) * nplay + snap_frames + uint64_t(P) - 1) / uint64_t(P) * uint64_t(P);
    std::vector<Snap> snaps;
    for (uint64_t k = 0;; k++) {
        if (double(k) * fo.snap_every_s >= fo.loop_seconds && k > 0) break;
        uint64_t cyc = uint64_t(std::ceil(double(k) * fo.snap_every_s * rate / double(nplay)));
        if (cyc >= cycles) break;
        if (!snaps.empty() && snaps.back().cycle == cyc) continue;
        Snap s; s.cycle = cyc; s.start = cyc * nplay; s.end = s.start + snap_frames; snaps.push_back(std::move(s));
    }
    const uint64_t nsnap = snaps.size();
    const uint64_t pb_frames = std::max<uint64_t>(65536, 2 * uint64_t(std::llround(double(arate) * fo.buffer_ms / 1000.0)));
    const uint64_t mem_bytes = 8 * nplay + nsnap * 8 * snap_frames + 8 * pb_frames + 8 * uint64_t(P) + 1000 * sizeof(XrunEv);
    const double mem_mb = double(mem_bytes) / 1048576.0;
    if (mem_mb > fo.max_lock_mb) {
        std::fprintf(stderr, "i2s: planned locked memory %.1f MiB (file %llu + %llu snapshots x %llu frames + rings) exceeds --max-lock-mb %.1f\n",
                     mem_mb, (unsigned long long)nplay, (unsigned long long)nsnap, (unsigned long long)snap_frames, fo.max_lock_mb);
        return 2;
    }
    if (sim && fo.play_dev.compare(0, 5, "loop:") == 0) { std::fprintf(stderr, "i2s: --play-device file:PATH|null\n"); return 2; }
    if (!sim && !fo.transmit) { std::fprintf(stderr, "i2s: %s is an audio device; refused without --transmit\n", fo.play_dev.c_str()); return 2; }
    if (!sim && fo.provoke_at >= 0) { std::fprintf(stderr, "i2s: --provoke-xrun-at-frame is for the sim devices only\n"); return 2; }
    for (auto& s : snaps) s.buf.assign(size_t(snap_frames) * CH, 0);             // allocated and touched before mlockall
    std::vector<int32_t> pbuf; pbuf.reserve(size_t(pb_frames) * CH);
    std::vector<int32_t> rbuf(size_t(P) * CH, 0);
    std::vector<XrunEv> evs; evs.reserve(1000);
    uint64_t ev_dropped = 0;
    if (fo.core >= 0) { cpu_set_t cs; CPU_ZERO(&cs); CPU_SET(fo.core, &cs); if (sched_setaffinity(0, sizeof cs, &cs) != 0) std::fprintf(stderr, "i2s: sched_setaffinity: %s\n", std::strerror(errno)); }
    bool locked = mlockall(MCL_CURRENT) == 0;
    int fifo_ok = 0;
    if (fo.fifo > 0) { sched_param sp{}; sp.sched_priority = fo.fifo; fifo_ok = sched_setscheduler(0, SCHED_FIFO, &sp) == 0; }

    auto cyc_block = [&](uint64_t first, uint64_t n) {   // frames [first, first + n) of the cyclic stream into pbuf
        pbuf.resize(size_t(n) * CH);
        uint64_t idx = first % nplay;
        for (uint64_t k = 0; k < n; k++) { pbuf[size_t(k) * 2] = play[size_t(idx) * 2]; pbuf[size_t(k) * 2 + 1] = play[size_t(idx) * 2 + 1]; if (++idx == nplay) idx = 0; }
    };
    uint64_t captured = 0, written = 0, xr_cap = 0, xr_play = 0, buffer = 0;
    long long trig_diff_ns = 0;
    bool linked = false, prov_pending = fo.provoke_at >= 0;
    std::string basis = sim ? "file" : "linked";
    int rc = 0;
    const uint64_t start_ns = realtime_ns();
    double t0 = mono_raw(), t_first = -1;
    // device layer (sim or ALSA): rd(n) -> frames or negative errno; wr(n frames of pbuf); recover(); prefill_start(first)
    std::vector<int32_t> played;
    FILE *pf = nullptr, *cf = nullptr;
    long long loop_slots = 0;
#ifdef HAVE_ALSA
    snd_pcm_t *capp = nullptr, *playp = nullptr;
    Opt o;
#endif
    auto dev_write_sim = [&](uint64_t n) {
        if (fo.cap_dev.compare(0, 5, "loop:") == 0) played.insert(played.end(), pbuf.begin(), pbuf.begin() + std::ptrdiff_t(n * CH));
        if (pf && std::fwrite(pbuf.data(), 4, size_t(n) * CH, pf) != size_t(n) * CH) rc = 4;
    };
    if (sim) {
        buffer = std::max<uint64_t>(uint64_t(P), uint64_t(std::llround(double(arate) * fo.buffer_ms / 1000.0)) / uint64_t(P) * uint64_t(P));
        pf = fo.play_dev.compare(0, 5, "file:") == 0 ? std::fopen(fo.play_dev.c_str() + 5, "wb") : nullptr;
        cf = fo.cap_dev.compare(0, 5, "file:") == 0 ? std::fopen(fo.cap_dev.c_str() + 5, "rb") : nullptr;
        if ((fo.play_dev != "null" && !pf) || (fo.cap_dev.compare(0, 5, "file:") == 0 && !cf)) { std::fprintf(stderr, "i2s: cannot open a file device\n"); return 2; }
        loop_slots = fo.cap_dev.compare(0, 5, "loop:") == 0 ? std::atoll(fo.cap_dev.c_str() + 5) : 0;
        if (loop_slots < 0) { std::fprintf(stderr, "i2s: loop:SLOTS must be >= 0\n"); return 2; }
        if (buffer * CH > pbuf.capacity()) { std::fprintf(stderr, "i2s: buffer too large\n"); return 2; }
        cyc_block(0, buffer); dev_write_sim(buffer);
        linked = true; written = buffer;
    } else {
#ifdef HAVE_ALSA
        o.play_dev = fo.play_dev; o.cap_dev = fo.cap_dev; o.device = fo.cap_dev; o.rate = arate; o.channels = 2; o.period = fo.period; o.buffer_ms = fo.buffer_ms;
        o.format = ph.sample_format == i2sf::FORMAT_S24_LOW ? "S24_LE" : "S32_LE";
        snd_pcm_uframes_t per_c, buf_c, per_p, buf_p;
        if (!open_pcm(o, false, &capp, &per_c, &buf_c) || !open_pcm(o, true, &playp, &per_p, &buf_p)) return 2;
        if (per_c != per_p || buf_c != buf_p || int(per_c) != P) { std::fprintf(stderr, "i2s: capture/playback params differ (period %lu/%lu, buffer %lu/%lu)\n", per_c, per_p, buf_c, buf_p); return 2; }
        if (buf_p * CH > pbuf.capacity()) { std::fprintf(stderr, "i2s: playback buffer %lu frames exceeds the reserved block\n", (unsigned long)buf_p); return 2; }
        linked = link_pcm(o, capp, playp);
        basis = linked ? "linked" : "unlinked";
        buffer = buf_p;
        cyc_block(0, buffer);
        for (uint64_t k = 0; k < buffer;) {
            snd_pcm_sframes_t w = snd_pcm_writei(playp, &pbuf[size_t(k) * CH], snd_pcm_uframes_t(buffer - k));
            if (w < 0) { std::fprintf(stderr, "i2s: prefill: %s\n", snd_strerror(int(w))); return 4; }
            k += uint64_t(w);
        }
        written = buffer;
        int e = snd_pcm_start(capp);
        if (e >= 0 && !linked) e = snd_pcm_start(playp);
        if (e < 0) { std::fprintf(stderr, "i2s: start: %s\n", snd_strerror(e)); return 2; }
        snd_pcm_status_t* sc; snd_pcm_status_alloca(&sc);
        snd_pcm_status_t* sp; snd_pcm_status_alloca(&sp);
        if (snd_pcm_status(capp, sc) == 0 && snd_pcm_status(playp, sp) == 0) {
            snd_htimestamp_t tc, tp; snd_pcm_status_get_trigger_htstamp(sc, &tc); snd_pcm_status_get_trigger_htstamp(sp, &tp);
            trig_diff_ns = (long long)(tc.tv_sec - tp.tv_sec) * 1000000000LL + (long long)(tc.tv_nsec - tp.tv_nsec);
        }
#else
        std::fprintf(stderr, "i2s_duplex: built without alsa headers: file mode only with file / loop / null devices\n");
        return 2;
#endif
    }
    auto rd = [&](uint64_t n) -> long {
        if (sim) {
            std::fill(rbuf.begin(), rbuf.end(), 0);
            int32_t* o2 = rbuf.data();
            if (cf) { size_t r = std::fread(o2, 4, size_t(n) * CH, cf); (void)r; }
            else for (size_t s = 0; s < size_t(n) * CH; s++) { long long src = (long long)(captured * CH + s) - loop_slots; o2[s] = src >= 0 && size_t(src) < played.size() ? played[size_t(src)] : 0; }
            return long(n);
        }
#ifdef HAVE_ALSA
        return long(snd_pcm_readi(capp, rbuf.data(), snd_pcm_uframes_t(n)));
#else
        return -EIO;
#endif
    };
    auto wr = [&](uint64_t n) -> long {   // pbuf holds n frames
        if (sim) { dev_write_sim(n); return rc ? -EIO : long(n); }
#ifdef HAVE_ALSA
        uint64_t k = 0;
        while (k < n) {
            snd_pcm_sframes_t w = snd_pcm_writei(playp, &pbuf[size_t(k) * CH], snd_pcm_uframes_t(n - k));
            if (w < 0) return long(w);
            k += uint64_t(w);
        }
        return long(n);
#else
        return -EIO;
#endif
    };
    auto feed = [&](uint64_t first, uint64_t n) {   // copy the read block into the overlapping snapshots
        uint64_t now = 0;
        for (auto& s : snaps) {
            uint64_t lo = std::max(first, s.start), hi = std::min(first + n, s.end);
            if (hi <= lo) continue;
            if (!s.started && lo == s.start) {
                if (!now) now = realtime_ns();
                s.started = true; s.start_ns = now - uint64_t(double(first + n - lo) / rate * 1e9);
            }
            std::memcpy(&s.buf[size_t(lo - s.start) * CH], &rbuf[size_t(lo - first) * CH], size_t(hi - lo) * CH * 4);
        }
    };
    auto recover = [&](uint64_t c, uint64_t B) -> int {   // returns 0 or an exit code; positions captured = B, written = B + buffer
        if (sim) {
            if (cf && B > c) std::fseek(cf, long((B - c) * 8), SEEK_CUR);
            if (fo.cap_dev.compare(0, 5, "loop:") == 0) { played.resize(size_t(std::min<uint64_t>(c, played.size() / CH)) * CH); played.resize(size_t(B) * CH, 0); }
            cyc_block(B, buffer); dev_write_sim(buffer);
            return rc;
        }
#ifdef HAVE_ALSA
        snd_pcm_drop(capp); snd_pcm_drop(playp);
        int e1 = snd_pcm_prepare(capp), e2 = snd_pcm_prepare(playp);
        if (linked && (snd_pcm_state(capp) != SND_PCM_STATE_PREPARED || snd_pcm_state(playp) != SND_PCM_STATE_PREPARED)) {
            snd_pcm_unlink(capp); linked = link_pcm(o, capp, playp);
            e1 = snd_pcm_prepare(capp); e2 = snd_pcm_prepare(playp);
        }
        if (snd_pcm_state(capp) != SND_PCM_STATE_PREPARED || snd_pcm_state(playp) != SND_PCM_STATE_PREPARED) {
            std::fprintf(stderr, "i2s: recovery: prepare failed (%s / %s)\n", snd_strerror(e1), snd_strerror(e2)); return 4;
        }
        cyc_block(B, buffer);
        for (uint64_t k = 0; k < buffer;) {
            snd_pcm_sframes_t w = snd_pcm_writei(playp, &pbuf[size_t(k) * CH], snd_pcm_uframes_t(buffer - k));
            if (w < 0) { std::fprintf(stderr, "i2s: recovery prefill: %s\n", snd_strerror(int(w))); return 4; }
            k += uint64_t(w);
        }
        int e = snd_pcm_start(capp);
        if (e >= 0 && !linked) e = snd_pcm_start(playp);
        if (e < 0) { std::fprintf(stderr, "i2s: recovery start: %s\n", snd_strerror(e)); return 4; }
        return 0;
#else
        return 4;
#endif
    };
    while (captured < total && rc == 0) {
        int xr = 0;
        uint64_t n = std::min<uint64_t>(uint64_t(P), total - captured);
        if (prov_pending && captured >= uint64_t(fo.provoke_at)) { prov_pending = false; xr = fo.provoke_kind; }
        else {
            long r = rd(n);
            if (r == -EPIPE) xr = 1;
            else if (r < 0) { std::fprintf(stderr, "i2s: readi: %s\n", std::strerror(int(-r))); rc = 4; break; }
            else {
                n = uint64_t(r);
                if (t_first < 0) t_first = mono_raw();
                feed(captured, n);
                cyc_block(written, n);
                long w = wr(n);
                captured += n;
                if (w == -EPIPE) xr = 2;
                else if (w < 0) { std::fprintf(stderr, "i2s: writei: %s\n", std::strerror(int(-w))); rc = 4; break; }
                else written += uint64_t(w);
            }
        }
        if (!xr) continue;
        if (xr == 1) xr_cap++; else xr_play++;
        const uint64_t c = captured, B = (c + nplay - 1) / nplay * nplay;
        if (evs.size() < 1000) evs.push_back({c, xr, realtime_ns(), temp_c()}); else ev_dropped++;
        for (auto& s : snaps) if (s.start < std::max(B, c + 1) && s.end > c) { s.xr_inside = true; s.overruns += uint32_t(xr == 1); }
        if (!fo.xrun_continue) { rc = 3; break; }
        if (c >= total) break;
        if (B >= total) { captured = total; break; }
        int e = recover(c, B);
        if (e) { rc = e; break; }
        captured = B; written = B + buffer;
    }
    if (sim) {
        if (pf) std::fclose(pf);
        if (cf) std::fclose(cf);
    } else {
#ifdef HAVE_ALSA
        snd_pcm_drop(capp); snd_pcm_drop(playp);
        if (linked) snd_pcm_unlink(capp);
        snd_pcm_close(playp); snd_pcm_close(capp);
#endif
    }
    double t_end = mono_raw();
    // snapshot files, after the loop (no file I/O in it)
    std::string stem = fo.cap_file;
    if (stem.size() > 5 && stem.compare(stem.size() - 5, 5, ".i2sf") == 0) stem.resize(stem.size() - 5);
    std::string snap_json;
    int werr = 0;
    auto write_snap = [&](const Snap& s, const std::string& path) {
        i2sf::Header ch; ch.sample_rate_hz = ph.sample_rate_hz; ch.sample_format = ph.sample_format; ch.channel_order = i2sf::ORDER_IQ;
        ch.flags = uint8_t((fo.slave ? i2sf::FLAG_SLAVE : 0) | (s.xr_inside ? i2sf::FLAG_GAPS : 0)); ch.frame_count = snap_frames; ch.start_time_ns = s.start_ns;
        ch.overruns = s.overruns; ch.period_frames = uint32_t(P);
        uint8_t hb[i2sf::HEADER_BYTES];
        i2sf::encode_header(ch, modem::Span<uint8_t>(hb, sizeof hb));
        FILE* of = std::fopen(path.c_str(), "wb");
        if (!of || std::fwrite(hb, 1, sizeof hb, of) != sizeof hb || std::fwrite(s.buf.data(), 8, size_t(snap_frames), of) != size_t(snap_frames)) {
            std::fprintf(stderr, "i2s: cannot write %s\n", path.c_str()); werr = 4;
        }
        if (of) std::fclose(of);
    };
    char tmp[512];
    for (size_t k = 0; k < snaps.size(); k++) {
        const Snap& s = snaps[k];
        std::snprintf(tmp, sizeof tmp, "%s_s%03zu.i2sf", stem.c_str(), k);
        bool done = s.started;
        if (done) write_snap(s, tmp);
        if (k == 0 && done) write_snap(s, fo.cap_file);   // the --cap-file path = snapshot 0
        std::snprintf(tmp, sizeof tmp, "%s{\"index\":%zu,\"start_frame\":%llu,\"cycle\":%llu,\"xrun_inside\":%s,\"written\":%s}", k ? "," : "",
                      k, (unsigned long long)s.start, (unsigned long long)s.cycle, s.xr_inside ? "true" : "false", done ? "true" : "false");
        snap_json += tmp;
    }
    if (werr && !rc) rc = 4;
    std::string ev_json;
    for (size_t k = 0; k < evs.size(); k++) {
        std::snprintf(tmp, sizeof tmp, "%s{\"frame\":%llu,\"kind\":\"%s\",\"time_ns\":%llu,\"temp_c\":%.1f}", k ? "," : "", (unsigned long long)evs[k].frame,
                      evs[k].kind == 1 ? "capture" : "playback", (unsigned long long)evs[k].time_ns, evs[k].temp);
        ev_json += tmp;
    }
    char line[3072];
    std::snprintf(line, sizeof line,
                  "{\"bench\":\"i2s\",\"variant\":\"file_result\",\"play_file\":\"%s\",\"cap_file\":\"%s\",\"play_device\":\"%s\",\"cap_device\":\"%s\","
                  "\"rate\":%u,\"alsa_rate\":%u,\"period\":%d,\"buffer\":%llu,\"play_frames\":%llu,\"tail_frames\":%llu,\"captured_frames\":%llu,"
                  "\"written_frames\":%llu,\"linked\":%s,\"align\":{\"basis\":\"%s\",\"cap_frame0_vs_play_frame0\":0,\"trigger_diff_ns\":%lld},"
                  "\"xruns_capture\":%llu,\"xruns_playback\":%llu,\"core\":%d,\"fifo\":%d,\"fifo_ok\":%d,\"mlock\":%d,\"temp_c\":%.1f,\"cpu_mhz\":%.0f,"
                  "\"start_time_ns\":%llu,\"wall_s\":%.3f,\"exit\":%d,"
                  "\"loop_seconds\":%.3f,\"cycles\":%llu,\"snap_every_s\":%.3f,\"snap_frames\":%llu,\"memory_mb\":%.3f,\"max_lock_mb\":%.1f,\"xrun_continue\":%s,"
                  "\"xrun_events_dropped\":%llu,\"snapshots\":[%s],\"xrun_events\":[%s]}",
                  fo.play_file.c_str(), fo.cap_file.c_str(), fo.play_dev.c_str(), fo.cap_dev.c_str(), ph.sample_rate_hz, arate, P, (unsigned long long)buffer,
                  (unsigned long long)nplay, (unsigned long long)tail, (unsigned long long)captured, (unsigned long long)written, linked ? "true" : "false", basis.c_str(), trig_diff_ns,
                  (unsigned long long)xr_cap, (unsigned long long)xr_play, fo.core, fo.fifo, fifo_ok, locked ? 1 : 0, temp_c(), cpu_mhz(),
                  (unsigned long long)start_ns, t_end - t0, rc,
                  fo.loop_seconds, (unsigned long long)cycles, fo.snap_every_s, (unsigned long long)snap_frames, mem_mb, fo.max_lock_mb, fo.xrun_continue ? "true" : "false",
                  (unsigned long long)ev_dropped, snap_json.c_str(), ev_json.c_str());
    std::string full = line;
    if (full.size() >= sizeof line - 1) { std::fprintf(stderr, "i2s: summary line truncated\n"); }
    if (!fo.quiet) { std::printf("%s\n", line); std::fflush(stdout); }
    if (!fo.summary.empty()) {
        FILE* sf = std::fopen(fo.summary.c_str(), "w");
        if (!sf) { std::fprintf(stderr, "i2s: cannot write %s\n", fo.summary.c_str()); return rc ? rc : 4; }
        std::fprintf(sf, "%s\n", line); std::fclose(sf);
    }
    return rc;
}

static int run_file(const FileOpt& fo) {
    i2sf::Header ph;
    std::vector<int32_t> play;
    std::string err;
    if (!read_i2sf(fo.play_file, ph, play, err)) { std::fprintf(stderr, "i2s: %s\n", err.c_str()); return 2; }
    const int CH = 2, P = int(fo.period);
    const uint64_t nplay = play.size() / CH;
    const uint64_t tail = uint64_t(std::llround(fo.tail_ms * 1e-3 * ph.sample_rate_hz));
    const uint64_t want = (nplay + tail + uint64_t(P) - 1) / uint64_t(P) * uint64_t(P);   // whole periods
    const unsigned arate = fo.alsa_rate ? fo.alsa_rate : ph.sample_rate_hz;
    const bool sim = is_sim_dev(fo.play_dev) && is_sim_dev(fo.cap_dev);
    if (!sim && (is_sim_dev(fo.play_dev) || is_sim_dev(fo.cap_dev))) { std::fprintf(stderr, "i2s: file / loop / null devices cannot be mixed with ALSA devices\n"); return 2; }
    if (sim && (fo.play_dev.compare(0, 5, "loop:") == 0 || fo.cap_dev == "null")) {
        std::fprintf(stderr, "i2s: --play-device file:PATH|null|ALSA, --cap-device file:PATH|loop:SLOTS|ALSA\n"); return 2;
    }
    if (!sim && !fo.transmit) {
        std::fprintf(stderr, "i2s: %s is an audio device; a playback stream feeds the TX path: refused without --transmit\n", fo.play_dev.c_str());
        return 2;
    }
    if (fo.loop_seconds > 0) return run_loop(fo, ph, play, sim);
    std::vector<int32_t> cap(size_t(want) * CH, 0);          // allocated and touched before mlockall
    std::vector<int32_t> zeros(size_t(P) * CH, 0);
    auto play_block = [&](uint64_t first, uint64_t n, std::vector<int32_t>& buf) {  // frames [first, first + n) of the file, zeros after its end
        buf.assign(size_t(n) * CH, 0);
        for (uint64_t k = 0; k < n && first + k < nplay; k++) { buf[size_t(k) * 2] = play[size_t(first + k) * 2]; buf[size_t(k) * 2 + 1] = play[size_t(first + k) * 2 + 1]; }
    };
    std::vector<int32_t> pbuf; pbuf.reserve(size_t(std::max<uint64_t>(uint64_t(P), 1 << 16)) * CH);
    if (fo.core >= 0) { cpu_set_t cs; CPU_ZERO(&cs); CPU_SET(fo.core, &cs); if (sched_setaffinity(0, sizeof cs, &cs) != 0) std::fprintf(stderr, "i2s: sched_setaffinity: %s\n", std::strerror(errno)); }
    bool locked = mlockall(MCL_CURRENT) == 0;
    int fifo_ok = 0;
    if (fo.fifo > 0) { sched_param sp{}; sp.sched_priority = fo.fifo; fifo_ok = sched_setscheduler(0, SCHED_FIFO, &sp) == 0; }

    uint64_t captured = 0, written = 0, xr_cap = 0, xr_play = 0, buffer = 0;
    long long trig_diff_ns = 0; long play_delay_first = -1, cap_avail_first = -1; bool have_first = false; bool linked = false;
    std::string basis = sim ? "file" : "linked";
    int rc = 0;
    timespec rt; clock_gettime(CLOCK_REALTIME, &rt);
    const uint64_t start_ns = uint64_t(rt.tv_sec) * 1000000000ull + uint64_t(rt.tv_nsec);
    double t0 = mono_raw(), t_first = -1;
    if (sim) {
        // the loop of the ALSA path without a clock: prefill (one buffer), then read one period, write one period
        buffer = std::max<uint64_t>(uint64_t(P), uint64_t(std::llround(double(arate) * fo.buffer_ms / 1000.0)) / uint64_t(P) * uint64_t(P));
        std::vector<int32_t> played;                         // every slot written to the "device", in order
        FILE* pf = fo.play_dev.compare(0, 5, "file:") == 0 ? std::fopen(fo.play_dev.c_str() + 5, "wb") : nullptr;
        FILE* cf = fo.cap_dev.compare(0, 5, "file:") == 0 ? std::fopen(fo.cap_dev.c_str() + 5, "rb") : nullptr;
        if ((fo.play_dev != "null" && !pf) || (fo.cap_dev.compare(0, 5, "file:") == 0 && !cf)) { std::fprintf(stderr, "i2s: cannot open a file device\n"); return 2; }
        long long loop_slots = fo.cap_dev.compare(0, 5, "loop:") == 0 ? std::atoll(fo.cap_dev.c_str() + 5) : 0;
        if (loop_slots < 0) { std::fprintf(stderr, "i2s: loop:SLOTS must be >= 0\n"); return 2; }
        auto dev_write = [&](const std::vector<int32_t>& b) {
            played.insert(played.end(), b.begin(), b.end());
            if (pf && std::fwrite(b.data(), 4, b.size(), pf) != b.size()) rc = 4;
            written += b.size() / CH;
        };
        play_block(0, buffer, pbuf); dev_write(pbuf);
        while (captured < want && rc == 0) {
            int32_t* o = &cap[size_t(captured) * CH];
            if (cf) { size_t n = std::fread(o, 4, size_t(P) * CH, cf); (void)n; }      // zeros after the end (cap is zeroed)
            else for (size_t s = 0; s < size_t(P) * CH; s++) { long long src = (long long)(captured * CH + s) - loop_slots; o[s] = src >= 0 && size_t(src) < played.size() ? played[size_t(src)] : 0; }
            captured += uint64_t(P);
            if (!have_first) { have_first = true; t_first = mono_raw(); }        // no DMA pointers here: play_delay / cap_avail stay -1
            play_block(written, uint64_t(P), pbuf); dev_write(pbuf);
        }
        if (pf) std::fclose(pf);
        if (cf) std::fclose(cf);
        linked = true;
    } else {
#ifdef HAVE_ALSA
        Opt o; o.play_dev = fo.play_dev; o.cap_dev = fo.cap_dev; o.device = fo.cap_dev; o.rate = arate; o.channels = 2; o.period = fo.period; o.buffer_ms = fo.buffer_ms;
        o.format = ph.sample_format == i2sf::FORMAT_S24_LOW ? "S24_LE" : "S32_LE";
        snd_pcm_t *capp = nullptr, *playp = nullptr;
        snd_pcm_uframes_t per_c, buf_c, per_p, buf_p;
        if (!open_pcm(o, false, &capp, &per_c, &buf_c) || !open_pcm(o, true, &playp, &per_p, &buf_p)) return 2;
        if (per_c != per_p || buf_c != buf_p || int(per_c) != P) { std::fprintf(stderr, "i2s: capture/playback params differ (period %lu/%lu, buffer %lu/%lu)\n", per_c, per_p, buf_c, buf_p); return 2; }
        linked = link_pcm(o, capp, playp);
        basis = linked ? "linked" : "unlinked";
        buffer = buf_p;
        play_block(0, buffer, pbuf);
        for (uint64_t k = 0; k < buffer;) {                  // prefill the whole playback buffer (no autostart: start threshold = 4 x buffer)
            snd_pcm_sframes_t w = snd_pcm_writei(playp, &pbuf[size_t(k) * CH], snd_pcm_uframes_t(buffer - k));
            if (w < 0) { std::fprintf(stderr, "i2s: prefill: %s\n", snd_strerror(int(w))); return 4; }
            k += uint64_t(w);
        }
        written = buffer;
        int e = snd_pcm_start(capp);
        if (e >= 0 && !linked) e = snd_pcm_start(playp);
        if (e < 0) { std::fprintf(stderr, "i2s: start: %s\n", snd_strerror(e)); return 2; }
        {
            snd_pcm_status_t* sc; snd_pcm_status_alloca(&sc);
            snd_pcm_status_t* sp; snd_pcm_status_alloca(&sp);
            if (snd_pcm_status(capp, sc) == 0 && snd_pcm_status(playp, sp) == 0) {
                snd_htimestamp_t tc, tp; snd_pcm_status_get_trigger_htstamp(sc, &tc); snd_pcm_status_get_trigger_htstamp(sp, &tp);
                trig_diff_ns = (long long)(tc.tv_sec - tp.tv_sec) * 1000000000LL + (long long)(tc.tv_nsec - tp.tv_nsec);
            }
        }
        while (captured < want) {
            snd_pcm_sframes_t n = snd_pcm_readi(capp, &cap[size_t(captured) * CH], snd_pcm_uframes_t(std::min<uint64_t>(uint64_t(P), want - captured)));
            if (n == -EPIPE) { xr_cap++; rc = 3; break; }
            if (n < 0) { std::fprintf(stderr, "i2s: readi: %s\n", snd_strerror(int(n))); rc = 4; break; }
            captured += uint64_t(n);
            if (!have_first) {
                have_first = true; t_first = mono_raw();
                snd_pcm_sframes_t d = 0; if (snd_pcm_delay(playp, &d) == 0) play_delay_first = long(d);
                snd_pcm_sframes_t av = snd_pcm_avail(capp); if (av >= 0) cap_avail_first = long(av);
            }
            play_block(written, uint64_t(n), pbuf);
            snd_pcm_sframes_t w = snd_pcm_writei(playp, pbuf.data(), snd_pcm_uframes_t(n));
            if (w == -EPIPE) { xr_play++; rc = 3; break; }
            if (w < 0) { std::fprintf(stderr, "i2s: writei: %s\n", snd_strerror(int(w))); rc = 4; break; }
            written += uint64_t(w);
        }
        snd_pcm_drop(capp); snd_pcm_drop(playp);
        if (linked) snd_pcm_unlink(capp);
        snd_pcm_close(playp); snd_pcm_close(capp);
#else
        std::fprintf(stderr, "i2s_duplex: built without alsa headers: file mode only with file / loop / null devices\n");
        return 2;
#endif
    }
    double t_end = mono_raw();
    // the capture file (written after the loop: no file I/O in it)
    i2sf::Header ch; ch.sample_rate_hz = ph.sample_rate_hz; ch.sample_format = ph.sample_format; ch.channel_order = i2sf::ORDER_IQ;
    ch.flags = uint8_t((fo.slave ? i2sf::FLAG_SLAVE : 0) | (xr_cap ? i2sf::FLAG_GAPS : 0)); ch.frame_count = captured; ch.start_time_ns = start_ns;
    ch.overruns = uint32_t(xr_cap); ch.period_frames = uint32_t(P);
    uint8_t hb[i2sf::HEADER_BYTES];
    i2sf::encode_header(ch, modem::Span<uint8_t>(hb, sizeof hb));
    FILE* of = std::fopen(fo.cap_file.c_str(), "wb");
    if (!of || std::fwrite(hb, 1, sizeof hb, of) != sizeof hb || (captured && std::fwrite(cap.data(), 8, size_t(captured), of) != size_t(captured))) {
        std::fprintf(stderr, "i2s: cannot write %s\n", fo.cap_file.c_str()); if (of) std::fclose(of); return 4;
    }
    std::fclose(of);
    long long ahead = (play_delay_first >= 0 && cap_avail_first >= 0) ? (long long)buffer - play_delay_first - (P + cap_avail_first) : 0;
    char line[2048];
    std::snprintf(line, sizeof line,
                  "{\"bench\":\"i2s\",\"variant\":\"file_result\",\"play_file\":\"%s\",\"cap_file\":\"%s\",\"play_device\":\"%s\",\"cap_device\":\"%s\","
                  "\"rate\":%u,\"alsa_rate\":%u,\"period\":%d,\"buffer\":%llu,\"play_frames\":%llu,\"tail_frames\":%llu,\"captured_frames\":%llu,"
                  "\"written_frames\":%llu,\"linked\":%s,\"align\":{\"basis\":\"%s\",\"cap_frame0_vs_play_frame0\":0,\"trigger_diff_ns\":%lld,"
                  "\"play_delay_first_read\":%ld,\"cap_avail_first_read\":%ld,\"play_ahead_est_frames\":%lld,\"first_read_ms\":%.3f},"
                  "\"xruns_capture\":%llu,\"xruns_playback\":%llu,\"core\":%d,\"fifo\":%d,\"fifo_ok\":%d,\"mlock\":%d,\"temp_c\":%.1f,\"cpu_mhz\":%.0f,"
                  "\"start_time_ns\":%llu,\"wall_s\":%.3f,\"exit\":%d}",
                  fo.play_file.c_str(), fo.cap_file.c_str(), fo.play_dev.c_str(), fo.cap_dev.c_str(), ph.sample_rate_hz, arate, P, (unsigned long long)buffer,
                  (unsigned long long)nplay, (unsigned long long)tail, (unsigned long long)captured, (unsigned long long)written, linked ? "true" : "false", basis.c_str(), trig_diff_ns,
                  play_delay_first, cap_avail_first, ahead, t_first > 0 ? (t_first - t0) * 1e3 : -1.0, (unsigned long long)xr_cap, (unsigned long long)xr_play,
                  fo.core, fo.fifo, fifo_ok, locked ? 1 : 0, temp_c(), cpu_mhz(), (unsigned long long)start_ns, t_end - t0, rc);
    if (!fo.quiet) { std::printf("%s\n", line); std::fflush(stdout); }
    if (!fo.summary.empty()) {
        FILE* sf = std::fopen(fo.summary.c_str(), "w");
        if (!sf) { std::fprintf(stderr, "i2s: cannot write %s\n", fo.summary.c_str()); return rc ? rc : 4; }
        std::fprintf(sf, "%s\n", line); std::fclose(sf);
    }
    return rc;
}

static void usage_file() {
    std::printf("usage: i2s_duplex --play-file IN.i2sf --cap-file OUT.i2sf --play-device DEV --cap-device DEV [--device DEV (both)] [--alsa-rate HZ]\n"
                "       [--period 128] [--buffer-ms 20] [--tail-ms 50] [--core C] [--fifo PRIO] [--slave] [--transmit] [--summary FILE] [--quiet]\n"
                "       task 0089 C.1: one linked start, IN played, len(IN) + tail captured; ALSA play devices need --transmit;\n"
                "       PC devices: play file:PATH | null, capture file:PATH | loop:SLOTS (the played stream delayed by SLOTS 32-bit slots)\n"
                "       task 0092 H.2 loop mode: --loop-seconds S [--snap-every-s 240] [--xrun-continue] [--max-lock-mb 120]\n"
                "       [--provoke-xrun-at-frame N [--provoke-xrun-kind capture|playback]] (sim devices): one start, IN cyclic for S s, snapshots <cap stem>_sKKK.i2sf\n");
}

static int main_file(int argc, char** argv) {
    FileOpt fo;
    bool opt_loop = false;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        auto val = [&]() -> const char* { if (i + 1 >= argc) { usage_file(); std::exit(2); } return argv[++i]; };
        if (a == "--play-file") fo.play_file = val();
        else if (a == "--cap-file") fo.cap_file = val();
        else if (a == "--play-device") fo.play_dev = val();
        else if (a == "--cap-device") fo.cap_dev = val();
        else if (a == "--device") { fo.play_dev = fo.cap_dev = val(); }
        else if (a == "--alsa-rate") fo.alsa_rate = unsigned(std::atol(val()));
        else if (a == "--period") fo.period = unsigned(std::atoi(val()));
        else if (a == "--buffer-ms") fo.buffer_ms = std::atof(val());
        else if (a == "--tail-ms") fo.tail_ms = std::atof(val());
        else if (a == "--core") fo.core = std::atoi(val());
        else if (a == "--fifo") fo.fifo = std::atoi(val());
        else if (a == "--summary") fo.summary = val();
        else if (a == "--slave") fo.slave = true;
        else if (a == "--transmit") fo.transmit = true;
        else if (a == "--quiet") fo.quiet = true;
        else if (a == "--loop-seconds") fo.loop_seconds = std::atof(val());
        else if (a == "--snap-every-s") { fo.snap_every_s = std::atof(val()); opt_loop = true; }
        else if (a == "--max-lock-mb") { fo.max_lock_mb = std::atof(val()); opt_loop = true; }
        else if (a == "--xrun-continue") { fo.xrun_continue = true; opt_loop = true; }
        else if (a == "--provoke-xrun-at-frame") { fo.provoke_at = std::atoll(val()); opt_loop = true; }
        else if (a == "--provoke-xrun-kind") { std::string k = val(); if (k != "capture" && k != "playback") { usage_file(); return 2; } fo.provoke_kind = k == "capture" ? 1 : 2; opt_loop = true; }
        else { usage_file(); return 2; }
    }
    if (fo.play_file.empty() || fo.cap_file.empty() || fo.play_dev.empty() || fo.cap_dev.empty() || fo.period < 1 || fo.tail_ms < 0 || fo.buffer_ms <= 0 ||
        fo.loop_seconds < 0 || fo.snap_every_s <= 0 || fo.max_lock_mb <= 0 || (opt_loop && fo.loop_seconds <= 0)) {
        usage_file(); return 2;
    }
    return run_file(fo);
}

static void usage() {
    std::printf("usage: i2s_duplex [--device hw:loopback,0] [--play-device NAME] [--cap-device NAME] [--rate 192000] [--channels 2] [--format S32_LE|S24_LE]\n"
                "       [--period 128] [--buffer-ms 20] [--seconds 60] [--core C] [--fifo PRIO] [--report-s 10] | --selftest\n"
                "       task 0079 item 3b: --play-device / --cap-device default to --device (Pi: separate PCM devices of one card); if snd_pcm_link fails: #warning, unlinked\n"
                "       task 0064: [--pattern hash|marker] [--mode linked|rx-restart|tx-restart] [--starts N] [--start-seconds S]\n"
                "       [--prefill none|period|half|full] [--order linked|cap-first|play-first] [--start-threshold FRAMES]\n"
                "       task 0065: [--checker-core N (default 1, -1 = checker in the I/O thread)] [--correct-phase none|rx|tx|both] [--provoke-xruns N]\n"
                "       task 0066: [--warmup none|W1|W2|W3|W4|W5] (linked start experiment only: one warm-up before the --starts)\n");
}

int main(int argc, char** argv) {
    for (int i = 1; i < argc; i++) if (!std::strcmp(argv[i], "--play-file")) return main_file(argc, argv);   // task 0089 C.1
    bool st = false;
    for (int i = 1; i < argc; i++) if (!std::strcmp(argv[i], "--selftest")) st = true;
    if (st) {
        for (int i = 1; i < argc; i++)
            if (!std::strcmp(argv[i], "--format") && i + 1 < argc) g_s32 = std::strcmp(argv[i + 1], "S24_LE") != 0;
        int rs = selftest();
        rs |= selftest_marker();
        rs |= selftest_io();
        return rs;
    }
#ifdef HAVE_ALSA
    Opt o;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        auto val = [&]() -> const char* { if (i + 1 >= argc) { usage(); std::exit(2); } return argv[++i]; };
        if (a == "--device") o.device = val();
        else if (a == "--play-device") o.play_dev = val();
        else if (a == "--cap-device") o.cap_dev = val();
        else if (a == "--rate") o.rate = unsigned(std::atoi(val()));
        else if (a == "--channels") o.channels = unsigned(std::atoi(val()));
        else if (a == "--format") o.format = val();
        else if (a == "--period") o.period = unsigned(std::atoi(val()));
        else if (a == "--buffer-ms") o.buffer_ms = std::atof(val());
        else if (a == "--seconds") o.seconds = std::atof(val());
        else if (a == "--report-s") o.report_s = std::atof(val());
        else if (a == "--core") o.core = std::atoi(val());
        else if (a == "--fifo") o.fifo = std::atoi(val());
        else if (a == "--pattern") o.pattern = val();
        else if (a == "--mode") { o.mode = val(); }
        else if (a == "--starts") { o.starts = std::atoi(val()); o.exp = true; }
        else if (a == "--start-seconds") o.start_seconds = std::atof(val());
        else if (a == "--prefill") { o.prefill = val(); }
        else if (a == "--order") { o.order = val(); }
        else if (a == "--checker-core") { o.checker_core = std::atoi(val()); o.new_io = true; }
        else if (a == "--correct-phase") { o.correct = val(); o.new_io = true; }
        else if (a == "--provoke-xruns") { o.provoke = std::atoi(val()); o.new_io = true; }
        else if (a == "--start-threshold") o.start_thr = std::atol(val());
        else if (a == "--warmup") { o.warmup = val(); o.exp = true; }
        else { usage(); return 2; }
    }
    if (o.play_dev.empty()) o.play_dev = o.device;
    if (o.cap_dev.empty()) o.cap_dev = o.device;
    if (o.format != "S32_LE" && o.format != "S24_LE") { usage(); return 2; }
    auto in = [](const std::string& x, std::initializer_list<const char*> l) { for (auto c : l) if (x == c) return true; return false; };
    if (!in(o.pattern, {"hash", "marker"}) || !in(o.mode, {"linked", "rx-restart", "tx-restart"}) || !in(o.prefill, {"none", "period", "half", "full"}) ||
        !in(o.order, {"linked", "cap-first", "play-first"}) || o.starts < 1 ||
        !in(o.correct, {"none", "rx", "tx", "both"}) || o.provoke < 0 || !in(o.warmup, {"none", "W1", "W2", "W3", "W4", "W5"}) ||
        (o.warmup != "none" && o.mode != "linked")) { usage(); return 2; }
    if ((o.pattern == "marker" && !o.new_io) || o.mode != "linked" || o.exp || o.prefill != "full" || o.order != "linked" || o.start_thr >= 0) return run_start_exp(o);
    return run_hw(o);
#else
    std::fprintf(stderr, "i2s_duplex: built without alsa headers: only --selftest is available\n");
    usage();
    return 2;
#endif
}
