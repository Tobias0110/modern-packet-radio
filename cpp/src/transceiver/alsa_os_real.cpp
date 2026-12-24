// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The product's ALSA table (task 0097 G.1): libasound behind AlsaOs. Compiled only when the build found <alsa/asoundlib.h> (MODEM_HAVE_ALSA, cpp/build.py); a program
// that refers to alsa_os_real() must be linked against libasound (cpp/build.py links such a program dynamically: Debian has no libasound.a). The parameter calls are the
// spike's setup_stream (cpp-spike/src/i2s_duplex.cpp), the handle is the snd_pcm_t pointer (a C interface: converted at the call).
#ifdef MODEM_HAVE_ALSA

#include <alsa/asoundlib.h>

#include <cerrno>
#include <cstdint>

#include "transceiver/alsa_os.h"
#include "transceiver/monotonic_clock.h"

namespace modem {

namespace {

snd_pcm_t* pcm(int64_t handle) { return reinterpret_cast<snd_pcm_t*>(static_cast<intptr_t>(handle)); }

int64_t real_open(const char* name, AlsaDirection direction) {
    snd_pcm_t* h = nullptr;
    const int rc = snd_pcm_open(&h, name, direction == AlsaDirection::CAPTURE ? SND_PCM_STREAM_CAPTURE : SND_PCM_STREAM_PLAYBACK, 0);   // blocking mode
    if (rc < 0)
        return rc;
    return static_cast<int64_t>(reinterpret_cast<intptr_t>(h));
}

int32_t real_configure(int64_t handle, const AlsaStreamParams& params) {
    snd_pcm_t* h = pcm(handle);
    snd_pcm_hw_params_t* hw;
    snd_pcm_hw_params_alloca(&hw);
    snd_pcm_sw_params_t* sw;
    snd_pcm_sw_params_alloca(&sw);
    unsigned int rate = static_cast<unsigned int>(params.rate);   // the C interface's types
    snd_pcm_uframes_t period = static_cast<snd_pcm_uframes_t>(params.period_frames);
    snd_pcm_uframes_t buffer = static_cast<snd_pcm_uframes_t>(params.buffer_frames);
    int rc = snd_pcm_hw_params_any(h, hw);
    if (rc < 0)
        return rc;
    rc = snd_pcm_hw_params_set_access(h, hw, SND_PCM_ACCESS_RW_INTERLEAVED);
    if (rc < 0)
        return rc;
    rc = snd_pcm_hw_params_set_format(h, hw, SND_PCM_FORMAT_S32_LE);
    if (rc < 0)
        return rc;
    rc = snd_pcm_hw_params_set_channels(h, hw, static_cast<unsigned int>(params.channels));
    if (rc < 0)
        return rc;
    rc = snd_pcm_hw_params_set_rate_near(h, hw, &rate, nullptr);
    if (rc < 0)
        return rc;
    if (rate != static_cast<unsigned int>(params.rate))
        return -EINVAL;   // the device took another rate: refused, never silently used
    rc = snd_pcm_hw_params_set_period_size_near(h, hw, &period, nullptr);
    if (rc < 0)
        return rc;
    if (period != static_cast<snd_pcm_uframes_t>(params.period_frames))
        return -EINVAL;
    rc = snd_pcm_hw_params_set_buffer_size_near(h, hw, &buffer);
    if (rc < 0)
        return rc;
    if (buffer != static_cast<snd_pcm_uframes_t>(params.buffer_frames))
        return -EINVAL;
    rc = snd_pcm_hw_params(h, hw);
    if (rc < 0)
        return rc;
    rc = snd_pcm_sw_params_current(h, sw);
    if (rc < 0)
        return rc;
    rc = snd_pcm_sw_params_set_avail_min(h, sw, period);
    if (rc < 0)
        return rc;
    // never autostart: the linked pair is started explicitly after the prefill
    rc = snd_pcm_sw_params_set_start_threshold(h, sw, buffer * 4);
    if (rc < 0)
        return rc;
    rc = snd_pcm_sw_params_set_stop_threshold(h, sw, buffer);
    if (rc < 0)
        return rc;
    return snd_pcm_sw_params(h, sw);
}

int32_t real_link(int64_t capture, int64_t playback) { return snd_pcm_link(pcm(capture), pcm(playback)); }
int32_t real_prepare(int64_t handle) { return snd_pcm_prepare(pcm(handle)); }
int32_t real_start(int64_t handle) { return snd_pcm_start(pcm(handle)); }
int32_t real_drop(int64_t handle) { return snd_pcm_drop(pcm(handle)); }
int32_t real_resume(int64_t handle) { return snd_pcm_resume(pcm(handle)); }
void real_close(int64_t handle) { snd_pcm_close(pcm(handle)); }

int32_t real_wait(int64_t handle, int32_t timeout_ms) { return snd_pcm_wait(pcm(handle), timeout_ms); }

int64_t real_read(int64_t handle, Span<int32_t> words, int64_t frames) { return snd_pcm_readi(pcm(handle), words.data(), static_cast<snd_pcm_uframes_t>(frames)); }

int64_t real_write(int64_t handle, Span<const int32_t> words, int64_t frames) { return snd_pcm_writei(pcm(handle), words.data(), static_cast<snd_pcm_uframes_t>(frames)); }

}  // namespace

AlsaOs alsa_os_real() {
    AlsaOs os;
    os.open = real_open;
    os.configure = real_configure;
    os.link = real_link;
    os.prepare = real_prepare;
    os.start = real_start;
    os.drop = real_drop;
    os.resume = real_resume;
    os.close = real_close;
    os.wait = real_wait;
    os.read = real_read;
    os.write = real_write;
    os.now_ns = monotonic_ns;
    return os;
}

}  // namespace modem

#endif
