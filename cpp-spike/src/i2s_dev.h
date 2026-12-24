// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Device layer of the stage-B file tools (task 0075 item 4): capture source and playback sink of 32-bit two-slot frames (int32 x 2 per frame, as ALSA
// S32_LE / S24_LE delivers them). Spike code (conventions of i2s_duplex.cpp, not the style guide), shared by i2s_rec.cpp and i2s_play.cpp.
//   --device file:PATH   a plain file of raw frames (source: read; sink: written)      --device -    stdin (source) / stdout (sink)
//   --device hw:...      ALSA (only when built with <alsa/asoundlib.h>, and never needed for the tests); any other name is an ALSA name.
// Test hooks (file devices only): --inject-xrun-at F[,F...] makes the call that starts at frame F report an overrun (source: read() returns XRUN once, nothing is delivered by that
// call, the next call delivers the same frames) or count an underrun (sink: counted, the data is written anyway).
#ifndef I2S_DEV_H
#define I2S_DEV_H

#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#if !defined(I2S_NO_ALSA) && defined(__has_include) && __has_include(<alsa/asoundlib.h>)
#define I2S_HAVE_ALSA 1
#include <alsa/asoundlib.h>
#endif

namespace i2sdev {

enum Status { OK = 0, EOF_ = -1, ERR = -2, XRUN = -3 };

struct Config {
    std::string device;              // "file:PATH", "-" or an ALSA name
    uint32_t alsa_rate = 0;          // ALSA rate (the dummy rate of the slave32 overlay: 192000 for a real 150000), 0 = the file rate
    uint32_t rate = 0;               // the real frame rate
    bool s24 = false;                // S24_LE instead of S32_LE
    int period = 128;
    int buffer_ms = 40;
    std::vector<uint64_t> xrun_at;   // test hook
};

inline bool is_file_device(const std::string& d) { return d == "-" || d.compare(0, 5, "file:") == 0; }

inline bool parse_frames_list(const char* s, std::vector<uint64_t>& out) {
    char* e = nullptr;
    for (const char* p = s; *p;) {
        unsigned long long v = strtoull(p, &e, 10);
        if (e == p) return false;
        out.push_back(v);
        p = (*e == ',') ? e + 1 : e;
        if (*e != ',' && *e != 0) return false;
    }
    return true;
}

class Hook {
public:
    std::vector<uint64_t> at;
    bool fire(uint64_t frame_before) {
        for (size_t i = 0; i < at.size(); i++)
            if (at[i] == frame_before) { at.erase(at.begin() + long(i)); return true; }
        return false;
    }
};

#ifdef I2S_HAVE_ALSA
// hw / sw params of one stream: interleaved RW, 2 channels, S32_LE or S24_LE, the ALSA rate (alsa_rate, else rate) exactly. Playback: start threshold = the buffer
// (the stream starts when the buffer is full or at drain, so the first period is not an underrun).
inline bool alsa_params(snd_pcm_t* h, const Config& c, std::string& err, bool play = false) {
    snd_pcm_hw_params_t* hw; snd_pcm_hw_params_alloca(&hw);
    snd_pcm_sw_params_t* sw; snd_pcm_sw_params_alloca(&sw);
    unsigned rate = c.alsa_rate ? c.alsa_rate : c.rate;
    snd_pcm_uframes_t period = snd_pcm_uframes_t(c.period), buffer = snd_pcm_uframes_t(double(rate) * c.buffer_ms / 1000.0);
    int r;
    if ((r = snd_pcm_hw_params_any(h, hw)) < 0) goto fail;
    if ((r = snd_pcm_hw_params_set_access(h, hw, SND_PCM_ACCESS_RW_INTERLEAVED)) < 0) goto fail;
    if ((r = snd_pcm_hw_params_set_format(h, hw, c.s24 ? SND_PCM_FORMAT_S24_LE : SND_PCM_FORMAT_S32_LE)) < 0) goto fail;
    if ((r = snd_pcm_hw_params_set_channels(h, hw, 2)) < 0) goto fail;
    if ((r = snd_pcm_hw_params_set_rate(h, hw, rate, 0)) < 0) goto fail;
    if ((r = snd_pcm_hw_params_set_period_size_near(h, hw, &period, nullptr)) < 0) goto fail;
    if ((r = snd_pcm_hw_params_set_buffer_size_near(h, hw, &buffer)) < 0) goto fail;
    if ((r = snd_pcm_hw_params(h, hw)) < 0) goto fail;
    if ((r = snd_pcm_sw_params_current(h, sw)) < 0) goto fail;
    if ((r = snd_pcm_sw_params_set_avail_min(h, sw, period)) < 0) goto fail;
    if (play && (r = snd_pcm_sw_params_set_start_threshold(h, sw, buffer)) < 0) goto fail;
    if ((r = snd_pcm_sw_params(h, sw)) < 0) goto fail;
    if ((r = snd_pcm_prepare(h)) < 0) goto fail;
    return true;
fail:
    err = std::string("ALSA setup: ") + snd_strerror(r);
    return false;
}
#endif

// ---------------------------------------------------------------- source
class Source {
public:
    ~Source() { close(); }
    bool open(const Config& c, std::string& err) {
        cfg_ = c; hook_.at = c.xrun_at;
        if (c.device == "-") { f_ = stdin; own_ = false; return true; }
        if (c.device.compare(0, 5, "file:") == 0) {
            f_ = fopen(c.device.c_str() + 5, "rb");
            if (!f_) { err = "cannot open " + c.device.substr(5) + ": " + strerror(errno); return false; }
            own_ = true; return true;
        }
#ifdef I2S_HAVE_ALSA
        return open_alsa(err);
#else
        err = "built without ALSA: only file:PATH and - are available as the device";
        return false;
#endif
    }
    // Reads up to `frames` frames into buf (2 words each): returns the number read (> 0), EOF_, ERR, or XRUN (an overrun was recovered, nothing delivered).
    int read(int32_t* buf, int frames) {
        if (f_) {
            if (hook_.fire(pos_)) return XRUN;
            size_t n = fread(buf, 8, size_t(frames), f_);
            if (n == 0) return ferror(f_) ? ERR : EOF_;
            pos_ += n; return int(n);
        }
#ifdef I2S_HAVE_ALSA
        snd_pcm_sframes_t n = snd_pcm_readi(pcm_, buf, snd_pcm_uframes_t(frames));
        if (n == -EPIPE) { snd_pcm_prepare(pcm_); return XRUN; }
        if (n == -ESTRPIPE || n == -EINTR) { return XRUN; }
        if (n < 0) { fprintf(stderr, "i2s: readi: %s\n", snd_strerror(int(n))); return ERR; }
        pos_ += uint64_t(n); return int(n);
#else
        return ERR;
#endif
    }
    void close() {
        if (f_ && own_) fclose(f_);
        f_ = nullptr;
#ifdef I2S_HAVE_ALSA
        if (pcm_) { snd_pcm_drop(pcm_); snd_pcm_close(pcm_); pcm_ = nullptr; }
#endif
    }
private:
    Config cfg_; Hook hook_; FILE* f_ = nullptr; bool own_ = false; uint64_t pos_ = 0;
#ifdef I2S_HAVE_ALSA
    snd_pcm_t* pcm_ = nullptr;
    bool open_alsa(std::string& err) {
        int r = snd_pcm_open(&pcm_, cfg_.device.c_str(), SND_PCM_STREAM_CAPTURE, 0);
        if (r < 0) { err = std::string("snd_pcm_open: ") + snd_strerror(r); pcm_ = nullptr; return false; }
        if (!alsa_params(pcm_, cfg_, err)) return false;
        return true;
    }
#endif
};

// ---------------------------------------------------------------- sink
class Sink {
public:
    ~Sink() { close(); }
    bool open(const Config& c, std::string& err) {
        cfg_ = c; hook_.at = c.xrun_at;
        if (c.device == "-") { f_ = stdout; own_ = false; return true; }
        if (c.device.compare(0, 5, "file:") == 0) {
            f_ = fopen(c.device.c_str() + 5, "wb");
            if (!f_) { err = "cannot create " + c.device.substr(5) + ": " + strerror(errno); return false; }
            own_ = true; return true;
        }
#ifdef I2S_HAVE_ALSA
        int r = snd_pcm_open(&pcm_, c.device.c_str(), SND_PCM_STREAM_PLAYBACK, 0);
        if (r < 0) { err = std::string("snd_pcm_open: ") + snd_strerror(r); pcm_ = nullptr; return false; }
        return alsa_params(pcm_, c, err, true);
#else
        err = "built without ALSA: only file:PATH and - are available as the device";
        return false;
#endif
    }
    // Writes `frames` frames: OK or ERR. An underrun (ALSA -EPIPE, recovered by prepare; or the test hook) is counted in underruns() and the write goes on with
    // the same data: no data is lost, the wire has a gap (the chip's TX stream would see zeros / a repeated buffer; at stage B nothing is transmitted).
    int write(const int32_t* buf, int frames) {
        if (f_) {
            if (hook_.fire(pos_)) underruns_++;
            if (fwrite(buf, 8, size_t(frames), f_) != size_t(frames)) return ERR;
            pos_ += uint64_t(frames); return OK;
        }
#ifdef I2S_HAVE_ALSA
        int done = 0;
        while (done < frames) {
            snd_pcm_sframes_t n = snd_pcm_writei(pcm_, buf + size_t(done) * 2, snd_pcm_uframes_t(frames - done));
            if (n == -EPIPE) { underruns_++; snd_pcm_prepare(pcm_); continue; }
            if (n == -ESTRPIPE || n == -EINTR) continue;
            if (n < 0) { fprintf(stderr, "i2s: writei: %s\n", snd_strerror(int(n))); return ERR; }
            done += int(n);
        }
        pos_ += uint64_t(frames); return OK;
#else
        return ERR;
#endif
    }
    uint64_t underruns() const { return underruns_; }
    void finish() {  // let the device play what is queued
        if (f_) { fflush(f_); return; }
#ifdef I2S_HAVE_ALSA
        if (pcm_) snd_pcm_drain(pcm_);
#endif
    }
    void close() {
        if (f_ && own_) fclose(f_);
        f_ = nullptr;
#ifdef I2S_HAVE_ALSA
        if (pcm_) { snd_pcm_close(pcm_); pcm_ = nullptr; }
#endif
    }
private:
    Config cfg_; Hook hook_; FILE* f_ = nullptr; bool own_ = false; uint64_t pos_ = 0, underruns_ = 0;
#ifdef I2S_HAVE_ALSA
    snd_pcm_t* pcm_ = nullptr;
#endif
};

}  // namespace i2sdev

#endif
