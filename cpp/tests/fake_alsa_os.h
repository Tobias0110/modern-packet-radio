// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// A fake of the ALSA side of the I2S stream for the tests of AlsaStream, SampleIo and the facade (task 0097 G.1): an AlsaOs whose calls act on a simulated duplex PCM with a
// VIRTUAL clock (the fake's `now` moves only when a wait or a test advances it, so a test runs at CPU speed and is deterministic). The capture delivers the played words
// delayed by `loop_delay_words` (a wired or digital loopback; an odd delay swaps the two slots, the slot phase 1 of the spike), zeros before them, or a fixed pattern; the
// device clock runs at rate x clock_scale and can stop (a stopped BCLK / WS: the chip's enable toggle, HAT group 3); an xrun is what the sizes make of it: a reader that
// stays away longer than the buffer overruns the capture (-EPIPE) and a writer that does, underruns the playback. Faults on demand: a refused open, a refused rate, a
// refused link, a short read limit, a suspend. The plain function pointers of AlsaOs carry no context, so the fake is one object that install() makes current (tests run
// one at a time; the facade tests read it only after the threads have stopped).
#ifndef MODEM_TESTS_FAKE_ALSA_OS_H
#define MODEM_TESTS_FAKE_ALSA_OS_H

#include <errno.h>

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <string>
#include <vector>

#include "transceiver/alsa_os.h"
#include "transceiver/monotonic_clock.h"

namespace fake_alsa {

constexpr int64_t CAPTURE = 1;
constexpr int64_t PLAYBACK = 2;

enum class Source : uint8_t { LOOPBACK, SAME_BOTH_SLOTS, ZEROS };

// A flag the test thread may set while the I/O thread of the facade tests runs (copyable: a Fake is assigned in some tests).
struct Flag {
    std::atomic<bool> value{false};
    Flag() = default;
    Flag(const Flag& other) : value(other.value.load()) {}
    Flag& operator=(const Flag& other) {
        value.store(other.value.load());
        return *this;
    }
    void set() { value.store(true); }
    bool take() { return value.exchange(false); }
};

struct Dir {
    bool open = false, configured = false, prepared = false, running = false;
    int64_t t_start = 0;   // the virtual time of this direction's start
    int64_t frames = 0;    // capture: frames read; playback: frames written (the prefill included)
};

class Fake {
public:
    // the simulated device
    int32_t rate = 150000;            // the device clock, frames per second
    double clock_scale = 1.0;         // the clock really runs at rate x scale (a deficit against the device rate the stream counts)
    int64_t clock_stop_ns = -1;       // from this virtual time on no frame is delivered or consumed (-1: never)
    Source source = Source::LOOPBACK;
    int64_t loop_delay_words = 40;    // loopback: capture word w = played word w - delay (odd: the slots are swapped)
    int32_t max_read_frames = 0;      // > 0: a read returns at most this many frames (short reads)
    Flag suspend_next_read;           // the next read returns -ESTRPIPE (set by the test thread, taken by the reader)
    // faults on demand
    bool fail_open_capture = false, fail_open_playback = false, fail_link = false;
    int32_t refused_rate = 0;         // configure() refuses this rate (-EINVAL)
    // state
    int64_t now = 1000000000;
    // real_clock (task 0097, the TX time base test with the HAT's fake front end): the fake's clock is CLOCK_MONOTONIC and a wait sleeps until the device would have a period
    // (the stream runs in real time, like the FILE back end with `realtime`); set it before the first call. The test thread must not touch `now` then.
    bool real_clock = false;
    Dir dir[3];
    std::vector<int32_t> played;      // every word written since the last prepare of the playback
    std::vector<std::string> calls;
    int32_t resumes = 0, starts = 0, prepares = 0, drops = 0, opens = 0, closes = 0;
    bool linked = false;
    std::string opened_names[3];
    int64_t configured_rate = 0, configured_period = 0, configured_buffer = 0;

    modem::AlsaOs os() const {
        modem::AlsaOs t;
        t.open = &Fake::s_open;
        t.configure = &Fake::s_configure;
        t.link = &Fake::s_link;
        t.prepare = &Fake::s_prepare;
        t.start = &Fake::s_start;
        t.drop = &Fake::s_drop;
        t.resume = &Fake::s_resume;
        t.close = &Fake::s_close;
        t.wait = &Fake::s_wait;
        t.read = &Fake::s_read;
        t.write = &Fake::s_write;
        t.now_ns = &Fake::s_now;
        return t;
    }
    void install() { current() = this; }

    // frames the device clock has produced / consumed since `t_start` at virtual time t
    int64_t clock_frames(int64_t t_start, int64_t t) const {
        const int64_t until = clock_stop_ns >= 0 ? std::min(t, clock_stop_ns) : t;
        if (until <= t_start)
            return 0;
        return static_cast<int64_t>(static_cast<double>(until - t_start) * static_cast<double>(rate) * clock_scale / 1e9);
    }
    // the virtual time at which the clock has produced `frames` frames (INT64_MAX when it never will)
    int64_t time_of_frame(int64_t t_start, int64_t frames) const {
        const int64_t t = t_start + static_cast<int64_t>(static_cast<double>(frames) * 1e9 / (static_cast<double>(rate) * clock_scale)) + 1;
        if (clock_stop_ns >= 0 && t > clock_stop_ns)
            return INT64_MAX;
        return t;
    }
    int64_t avail_capture() const { return clock_frames(dir[CAPTURE].t_start, now) - dir[CAPTURE].frames; }
    int64_t queued_playback() const { return dir[PLAYBACK].frames - clock_frames(dir[PLAYBACK].t_start, now); }
    int64_t period() const { return configured_period; }
    int64_t buffer() const { return configured_buffer; }

private:
    static Fake*& current() {
        static Fake* f = nullptr;
        return f;
    }
    static Fake& f() { return *current(); }

    static int64_t s_open(const char* name, modem::AlsaDirection d) {
        Fake& x = f();
        x.calls.push_back(std::string("open ") + name);
        const int64_t h = d == modem::AlsaDirection::CAPTURE ? CAPTURE : PLAYBACK;
        if ((h == CAPTURE && x.fail_open_capture) || (h == PLAYBACK && x.fail_open_playback))
            return -ENOENT;
        x.dir[h] = Dir();
        x.dir[h].open = true;
        x.opened_names[h] = name;
        x.opens++;
        return h;
    }
    static int32_t s_configure(int64_t h, const modem::AlsaStreamParams& p) {
        Fake& x = f();
        x.calls.push_back("configure " + std::to_string(h));
        if (p.rate == x.refused_rate)
            return -EINVAL;
        x.dir[h].configured = true;
        x.configured_rate = p.rate;
        x.configured_period = p.period_frames;
        x.configured_buffer = p.buffer_frames;
        return 0;
    }
    static int32_t s_link(int64_t, int64_t) {
        Fake& x = f();
        x.calls.push_back("link");
        x.linked = !x.fail_link;
        return x.fail_link ? -EINVAL : 0;
    }
    static void reset_dir(Fake& x, int64_t h) {
        x.dir[h].prepared = true;
        x.dir[h].running = false;
        x.dir[h].frames = 0;
        if (h == PLAYBACK)
            x.played.clear();
    }
    static int32_t s_prepare(int64_t h) {
        Fake& x = f();
        x.calls.push_back("prepare " + std::to_string(h));
        x.prepares++;
        reset_dir(x, h);
        if (x.linked)
            reset_dir(x, h == CAPTURE ? PLAYBACK : CAPTURE);
        return 0;
    }
    static int32_t s_start(int64_t h) {
        Fake& x = f();
        sync(x);
        x.calls.push_back("start " + std::to_string(h));
        x.starts++;
        x.dir[h].running = true;
        x.dir[h].t_start = x.now;
        if (x.linked) {
            const int64_t o = h == CAPTURE ? PLAYBACK : CAPTURE;
            x.dir[o].running = true;
            x.dir[o].t_start = x.now;
        }
        return 0;
    }
    static int32_t s_drop(int64_t h) {
        Fake& x = f();
        x.calls.push_back("drop " + std::to_string(h));
        x.drops++;
        x.dir[h].running = false;
        x.dir[h].prepared = false;
        if (x.linked)
            x.dir[h == CAPTURE ? PLAYBACK : CAPTURE].running = false;
        return 0;
    }
    static int32_t s_resume(int64_t) {
        f().resumes++;
        f().calls.push_back("resume");
        return 0;
    }
    static void s_close(int64_t h) {
        Fake& x = f();
        x.calls.push_back("close " + std::to_string(h));
        x.closes++;
        x.dir[h].open = false;
    }
    static void sync(Fake& x) {
        if (x.real_clock)
            x.now = modem::monotonic_ns();
    }
    // moves the clock to `t` (virtual: at once; real: after sleeping until then)
    static void advance_to(Fake& x, int64_t t) {
        if (x.real_clock) {
            modem::sleep_until_ns(t);
            sync(x);
        } else {
            x.now = std::max(x.now, t);
        }
    }
    static int64_t s_now() {
        sync(f());
        return f().now;
    }

    static int32_t s_wait(int64_t h, int32_t timeout_ms) {
        Fake& x = f();
        sync(x);
        const int64_t timeout = static_cast<int64_t>(timeout_ms) * 1000000;
        if (h == CAPTURE) {
            if (x.avail_capture() > x.buffer())
                return 1;   // an overrun is reported by the read
            if (x.avail_capture() >= x.period())
                return 1;
            const int64_t t = x.time_of_frame(x.dir[CAPTURE].t_start, x.dir[CAPTURE].frames + x.period());
            if (t != INT64_MAX && t - x.now <= timeout) {
                advance_to(x, t);
                return 1;
            }
            advance_to(x, x.now + timeout);
            return 0;
        }
        // playback: room for one period
        if (x.dir[PLAYBACK].frames - x.clock_frames(x.dir[PLAYBACK].t_start, x.now) < 0)
            return 1;   // an underrun is reported by the write
        if (x.buffer() - x.queued_playback() >= x.period())
            return 1;
        const int64_t t = x.time_of_frame(x.dir[PLAYBACK].t_start, x.dir[PLAYBACK].frames + x.period() - x.buffer());
        if (t != INT64_MAX && t - x.now <= timeout) {
            advance_to(x, t);
            return 1;
        }
        advance_to(x, x.now + timeout);
        return 0;
    }

    static int64_t s_read(int64_t h, modem::Span<int32_t> words, int64_t frames) {
        Fake& x = f();
        (void)h;
        sync(x);
        if (x.suspend_next_read.take())
            return -ESTRPIPE;
        if (x.avail_capture() > x.buffer())
            return -EPIPE;
        int64_t n = std::min(frames, x.avail_capture());
        if (x.max_read_frames > 0)
            n = std::min<int64_t>(n, x.max_read_frames);
        for (int64_t k = 0; k < 2 * n; k++) {
            const int64_t w = 2 * x.dir[CAPTURE].frames + k;   // the word index since the start
            int32_t v = 0;
            if (x.source == Source::LOOPBACK) {
                const int64_t src = w - x.loop_delay_words;
                if (src >= 0 && src < static_cast<int64_t>(x.played.size()))
                    v = x.played[static_cast<size_t>(src)];
            } else if (x.source == Source::SAME_BOTH_SLOTS) {
                v = static_cast<int32_t>(0xA5u << 24);
            }
            words[k] = v;
        }
        x.dir[CAPTURE].frames += n;
        return n;
    }

    static int64_t s_write(int64_t h, modem::Span<const int32_t> words, int64_t frames) {
        Fake& x = f();
        (void)h;
        sync(x);
        if (x.dir[PLAYBACK].running && x.dir[PLAYBACK].frames - x.clock_frames(x.dir[PLAYBACK].t_start, x.now) < 0)
            return -EPIPE;
        for (int64_t k = 0; k < 2 * frames; k++)
            x.played.push_back(words[k]);
        x.dir[PLAYBACK].frames += frames;
        return frames;
    }
};

}  // namespace fake_alsa

#endif
