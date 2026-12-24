// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Record tool of the stage-B bench (task 0075 item 4): reads 32-bit two-slot frames from a device and writes an I2S frame file (cpp/tools/i2s_file.h,
// docs/hardware/i2s-file-format.md): a 64-byte header, then the raw frames. The words are stored exactly as received, never reordered: the channel order and
// the sample format are labels in the header (what the owner believes the slots carry), checked later by stageb_convert / the tone test of the bench plan.
// Capture only: the tool never opens a playback stream and never touches the chip. Spike code (conventions of i2s_duplex.cpp).
//   i2s_rec --device file:RAW | - | hw:...  --out FILE | -  --rate HZ  [--seconds S | --frames N]  [--alsa-rate HZ] [--slave] [--channel-order iq|qi]
//           [--sample-format s32msb|s24low] [--period F] [--buffer-ms MS] [--allow-gaps] [--first-frame N] [--inject-xrun-at F,..] [--quiet]
// --device and --out are required (no default device). Default length 10 s. --slave: flag in the header (the SoC was the I2S slave, the chip the master); the
// clocking itself is set by the device-tree overlay, not by this program. --alsa-rate: the rate ALSA is opened with when it differs from the real rate (the dummy
// rate 192000 of the slave32 overlay for a real 150000). An overrun stops the recording (exit 3) unless --allow-gaps (the frames lost are not known: header flag
// "gaps", count in "overruns"). SIGINT / SIGTERM end the recording cleanly (header finalised). With --out - the header cannot be updated afterwards:
// frame_count stays 0 (readers use the length). Exit: 0 ok, 2 usage / open error, 3 overrun stopped the recording, 4 read error.
// Summary: one JSON line on stderr unless --quiet.
#include <signal.h>
#include <algorithm>
#include <time.h>
#include <cstdlib>

#include "i2s_dev.h"
#include "../../cpp/tools/i2s_file.h"

static volatile sig_atomic_t g_stop = 0;
static void on_signal(int) { g_stop = 1; }

static void usage() {
    fprintf(stderr, "usage: i2s_rec --device file:RAW|-|hw:.. --out FILE|- --rate HZ [--seconds S | --frames N] [--alsa-rate HZ] [--slave]\n"
                    "               [--channel-order iq|qi] [--sample-format s32msb|s24low] [--period F] [--buffer-ms MS] [--allow-gaps]\n"
                    "               [--first-frame N] [--inject-xrun-at F,..] [--quiet]\n");
}

int main(int argc, char** argv) {
    i2sdev::Config cfg;
    i2sf::Header h;
    std::string out;
    double seconds = 10.0;
    long long frames_opt = -1;
    bool allow_gaps = false, quiet = false;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        auto val = [&](const char* name) -> const char* { if (i + 1 >= argc) { fprintf(stderr, "i2s_rec: %s needs a value\n", name); exit(2); } return argv[++i]; };
        if (a == "--device") cfg.device = val("--device");
        else if (a == "--out") out = val("--out");
        else if (a == "--rate") cfg.rate = uint32_t(atol(val("--rate")));
        else if (a == "--alsa-rate") cfg.alsa_rate = uint32_t(atol(val("--alsa-rate")));
        else if (a == "--seconds") seconds = atof(val("--seconds"));
        else if (a == "--frames") frames_opt = atoll(val("--frames"));
        else if (a == "--period") cfg.period = atoi(val("--period"));
        else if (a == "--buffer-ms") cfg.buffer_ms = atoi(val("--buffer-ms"));
        else if (a == "--first-frame") h.first_frame = strtoull(val("--first-frame"), nullptr, 10);
        else if (a == "--slave") h.flags |= i2sf::FLAG_SLAVE;
        else if (a == "--allow-gaps") allow_gaps = true;
        else if (a == "--quiet") quiet = true;
        else if (a == "--channel-order") {
            std::string v = val("--channel-order");
            if (v == "iq") h.channel_order = i2sf::ORDER_IQ; else if (v == "qi") h.channel_order = i2sf::ORDER_QI; else { usage(); return 2; }
        } else if (a == "--sample-format") {
            std::string v = val("--sample-format");
            if (v == "s32msb") h.sample_format = i2sf::FORMAT_S32_MSB; else if (v == "s24low") h.sample_format = i2sf::FORMAT_S24_LOW; else { usage(); return 2; }
        } else if (a == "--inject-xrun-at") {
            if (!i2sdev::parse_frames_list(val("--inject-xrun-at"), cfg.xrun_at)) { usage(); return 2; }
        } else { usage(); return a == "--help" ? 0 : 2; }
    }
    if (cfg.device.empty() || out.empty() || cfg.rate == 0 || cfg.period < 1) { usage(); return 2; }
    cfg.s24 = h.sample_format == i2sf::FORMAT_S24_LOW;
    h.sample_rate_hz = cfg.rate;
    h.period_frames = uint32_t(cfg.period);
    const uint64_t want = frames_opt >= 0 ? uint64_t(frames_opt) : uint64_t(seconds * double(cfg.rate) + 0.5);

    i2sdev::Source src;
    std::string err;
    if (!src.open(cfg, err)) { fprintf(stderr, "i2s_rec: %s\n", err.c_str()); return 2; }
    FILE* fo = out == "-" ? stdout : fopen(out.c_str(), "wb");
    if (!fo) { fprintf(stderr, "i2s_rec: cannot create %s: %s\n", out.c_str(), strerror(errno)); return 2; }
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    h.start_time_ns = uint64_t(ts.tv_sec) * 1000000000ull + uint64_t(ts.tv_nsec);
    uint8_t hb[i2sf::HEADER_BYTES];
    i2sf::encode_header(h, modem::Span<uint8_t>(hb, sizeof hb));
    fwrite(hb, 1, sizeof hb, fo);

    std::vector<int32_t> buf(size_t(cfg.period) * 2);
    uint64_t got = 0;
    int rc = 0;
    while (got < want && !g_stop) {
        int n = int(std::min<uint64_t>(uint64_t(cfg.period), want - got));
        int r = src.read(buf.data(), n);
        if (r == i2sdev::EOF_) break;
        if (r == i2sdev::XRUN) {
            h.overruns++;
            if (!allow_gaps) { rc = 3; break; }
            h.flags |= i2sf::FLAG_GAPS;
            continue;
        }
        if (r < 0) { rc = 4; break; }
        if (fwrite(buf.data(), 8, size_t(r), fo) != size_t(r)) { fprintf(stderr, "i2s_rec: write error\n"); rc = 4; break; }
        got += uint64_t(r);
    }
    h.frame_count = got;
    if (fo != stdout) {
        i2sf::encode_header(h, modem::Span<uint8_t>(hb, sizeof hb));
        fseek(fo, 0, SEEK_SET);
        fwrite(hb, 1, sizeof hb, fo);
        fclose(fo);
    } else {
        fflush(fo);
    }
    if (!quiet)
        fprintf(stderr, "{\"tool\":\"i2s_rec\",\"frames\":%llu,\"rate_hz\":%u,\"seconds\":%.3f,\"overruns\":%u,\"stopped_by_signal\":%d,\"exit\":%d}\n",
                (unsigned long long)got, cfg.rate, double(got) / double(cfg.rate), h.overruns, g_stop ? 1 : 0, rc);
    return rc;
}
