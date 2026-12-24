// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The ALSA calls of the I2S back end (task 0097 G.1): open a PCM, set its parameters, link, prepare, start, drop, wait, read, write, close, and the monotonic clock. They are
// plain function pointers in one value (style guide 5.7: a dependency injected at configuration, no virtual functions, no lambdas), exactly like FrontEndOs (the precedent: both
// tables sit at the edge of a C interface; review package 0097 lists the table as a reading of 5.7), so that the tests of the stream logic (start, phase check, xrun recovery,
// clock accounting) run against a fake PCM and a fake clock on a PC without the HAT; alsa_os_real() (alsa_os_real.cpp, compiled when the build finds <alsa/asoundlib.h>:
// MODEM_HAVE_ALSA) is the product's table over libasound. The library reads no environment: the device names come from the configuration.
// A handle is what open() returned: > 0; the real table keeps the snd_pcm_t pointer in it (the conversion is at the C interface), a fake keeps an index. Results are ALSA's:
// 0 or a count on success, a negative errno on failure (-EPIPE: xrun, -ESTRPIPE: suspended). The format is S32_LE, interleaved read / write access, two channels: the HAT's
// stream (docs/hardware/i2s-file-format.md; other formats are a later value of AlsaStreamParams).
#ifndef MODEM_TRANSCEIVER_ALSA_OS_H
#define MODEM_TRANSCEIVER_ALSA_OS_H

#include <cstdint>

#include "base/func_pointer.h"
#include "base/span.h"

namespace modem {

enum class AlsaDirection : uint8_t { CAPTURE, PLAYBACK };

// Hardware and software parameters of one stream. rate is what ALSA is asked for (the dummy rate of the slave overlay, e.g. 192000 for a real 150000: the real rate is the
// stream's device_rate, kept apart by the caller); the period and the buffer are exact (a device that cannot give them is refused). Never autostart (the linked pair is
// started explicitly after the prefill), avail_min = one period, stop threshold = the buffer.
struct AlsaStreamParams {
    int32_t rate = 0;
    int32_t channels = 2;
    int32_t period_frames = 0;
    int32_t buffer_frames = 0;
};

struct AlsaOs {
    FuncPointer<int64_t(const char* name, AlsaDirection direction)> open;        // handle > 0, or -errno
    FuncPointer<int32_t(int64_t handle, const AlsaStreamParams& params)> configure;
    FuncPointer<int32_t(int64_t capture, int64_t playback)> link;                // snd_pcm_link: one trigger starts both
    FuncPointer<int32_t(int64_t handle)> prepare;
    FuncPointer<int32_t(int64_t handle)> start;
    FuncPointer<int32_t(int64_t handle)> drop;
    FuncPointer<int32_t(int64_t handle)> resume;                                 // after -ESTRPIPE
    FuncPointer<void(int64_t handle)> close;
    FuncPointer<int32_t(int64_t handle, int32_t timeout_ms)> wait;               // 1: at least one period can be moved, 0: time-out, < 0: -errno
    FuncPointer<int64_t(int64_t handle, Span<int32_t> words, int64_t frames)> read;          // frames read (may be fewer than asked), or -errno; words hold 2 per frame
    FuncPointer<int64_t(int64_t handle, Span<const int32_t> words, int64_t frames)> write;   // frames written (may be fewer), or -errno
    FuncPointer<int64_t()> now_ns;                                               // CLOCK_MONOTONIC
};

// True when every pointer is set.
bool alsa_os_complete(const AlsaOs& os);

#ifdef MODEM_HAVE_ALSA
// The product's table (libasound). Defined only in a build that found the ALSA headers; only a program that refers to it needs libasound at link time.
AlsaOs alsa_os_real();
#endif

}  // namespace modem

#endif
