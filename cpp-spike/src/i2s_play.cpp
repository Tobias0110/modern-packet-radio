// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Play tool of the stage-B bench (task 0075 item 4): reads an I2S frame file (cpp/tools/i2s_file.h) and writes its frames to a device, counting underruns.
// The words are written as they are in the file (no reordering; --swap-slots exchanges the two slots of every frame). Spike code (conventions of i2s_duplex.cpp).
//   i2s_play --device file:RAW | - | hw:...  [--transmit]  [--alsa-rate HZ] [--swap-slots] [--period F] [--buffer-ms MS] [--inject-xrun-at F,..] [--quiet]  FILE | -
// Safety defaults: there is no default device, and an ALSA device is refused without --transmit (a playback stream on the I2S bus feeds the TX path of the
// chip: the project rule "transmission only on explicit request"). file: and - devices need no flag. Nothing here touches the chip's registers or its PA.
// Underruns: counted from the ALSA -EPIPE (recovered with prepare, the write goes on with the same data) and reported in the summary; any underrun gives exit
// code 3 after the file has been played. Exit: 0 ok, 2 usage / open / file error, 3 underruns, 4 write error. Summary: one JSON line on stderr unless --quiet.
#include <signal.h>
#include <algorithm>
#include <cstdlib>

#include "i2s_dev.h"
#include "../../cpp/tools/i2s_file.h"

static volatile sig_atomic_t g_stop = 0;
static void on_signal(int) { g_stop = 1; }

static void usage() {
    fprintf(stderr, "usage: i2s_play --device file:RAW|-|hw:.. [--transmit] [--alsa-rate HZ] [--swap-slots] [--period F] [--buffer-ms MS]\n"
                    "                [--inject-xrun-at F,..] [--quiet] FILE|-\n");
}

int main(int argc, char** argv) {
    i2sdev::Config cfg;
    std::string in;
    bool transmit = false, swap = false, quiet = false;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        auto val = [&](const char* name) -> const char* { if (i + 1 >= argc) { fprintf(stderr, "i2s_play: %s needs a value\n", name); exit(2); } return argv[++i]; };
        if (a == "--device") cfg.device = val("--device");
        else if (a == "--alsa-rate") cfg.alsa_rate = uint32_t(atol(val("--alsa-rate")));
        else if (a == "--period") cfg.period = atoi(val("--period"));
        else if (a == "--buffer-ms") cfg.buffer_ms = atoi(val("--buffer-ms"));
        else if (a == "--transmit") transmit = true;
        else if (a == "--swap-slots") swap = true;
        else if (a == "--quiet") quiet = true;
        else if (a == "--inject-xrun-at") { if (!i2sdev::parse_frames_list(val("--inject-xrun-at"), cfg.xrun_at)) { usage(); return 2; } }
        else if (a == "--help") { usage(); return 0; }
        else if (a.size() > 1 && a[0] == '-' && a != "-") { usage(); return 2; }
        else if (in.empty()) in = a;
        else { usage(); return 2; }
    }
    if (cfg.device.empty() || in.empty() || cfg.period < 1) { usage(); return 2; }
    if (!i2sdev::is_file_device(cfg.device) && !transmit) {
        fprintf(stderr, "i2s_play: %s is an audio device; a playback stream feeds the TX path: refused without --transmit\n", cfg.device.c_str());
        return 2;
    }
    FILE* fi = in == "-" ? stdin : fopen(in.c_str(), "rb");
    if (!fi) { fprintf(stderr, "i2s_play: cannot open %s: %s\n", in.c_str(), strerror(errno)); return 2; }
    uint8_t hb[i2sf::HEADER_BYTES];
    i2sf::Header h;
    uint16_t off = 0;
    if (fread(hb, 1, sizeof hb, fi) != sizeof hb) { fprintf(stderr, "i2s_play: file shorter than the header\n"); return 2; }
    if (const char* e = i2sf::decode_header(modem::Span<const uint8_t>(hb, sizeof hb), h, off)) { fprintf(stderr, "i2s_play: %s\n", e); return 2; }
    for (uint16_t k = i2sf::HEADER_BYTES; k < off; k++) if (fgetc(fi) == EOF) { fprintf(stderr, "i2s_play: truncated header\n"); return 2; }
    cfg.rate = h.sample_rate_hz;
    cfg.s24 = h.sample_format == i2sf::FORMAT_S24_LOW;
    i2sdev::Sink sink;
    std::string err;
    if (!sink.open(cfg, err)) { fprintf(stderr, "i2s_play: %s\n", err.c_str()); return 2; }
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    std::vector<int32_t> buf(size_t(cfg.period) * 2);
    uint64_t done = 0;
    int rc = 0;
    while (!g_stop) {
        size_t n = fread(buf.data(), 8, size_t(cfg.period), fi);
        if (n == 0) break;
        if (swap) for (size_t k = 0; k < n; k++) std::swap(buf[2 * k], buf[2 * k + 1]);
        if (sink.write(buf.data(), int(n)) != i2sdev::OK) { rc = 4; break; }
        done += n;
    }
    sink.finish();
    if (rc == 0 && sink.underruns() > 0) rc = 3;
    if (!quiet)
        fprintf(stderr, "{\"tool\":\"i2s_play\",\"frames\":%llu,\"rate_hz\":%u,\"seconds\":%.3f,\"underruns\":%llu,\"stopped_by_signal\":%d,\"exit\":%d}\n",
                (unsigned long long)done, h.sample_rate_hz, double(done) / double(h.sample_rate_hz), (unsigned long long)sink.underruns(), g_stop ? 1 : 0, rc);
    return rc;
}
