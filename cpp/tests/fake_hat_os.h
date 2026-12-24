// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// A fake of the HAT's operating-system side for the tests of HatSpi, HatPa and FrontEnd (task 0097 E.1): a FrontEndOs whose open / ioctl / clock / sleep act on a
// simulated spidev (the SX1255's registers, every frame recorded), a simulated GPIO chip (line requests with their own descriptors, directions, driven values, pull-downs,
// stuck-high faults) and a simulated clock that the SPI / GPIO calls advance by a configurable cost. The plain function pointers of FrontEndOs carry no context, so the
// fake is one object that install() makes current (tests run one at a time). After every state change of the lines it checks the rules of the PA control and counts
// violations: both asynchronous inputs high (row 4 of hat-datasheet-notes.md section 4), GPIO22 high while GPIO23 is not an output driven low, GPIO23 driven high,
// GPIO23 released (freed) while GPIO22 reads high.
#ifndef MODEM_TESTS_FAKE_HAT_OS_H
#define MODEM_TESTS_FAKE_HAT_OS_H

#include <errno.h>
#include <linux/gpio.h>
#include <linux/spi/spidev.h>
#include <string.h>

#include <cstdint>
#include <string>
#include <vector>

#include "transceiver/front_end_os.h"
#include "transceiver/monotonic_clock.h"

namespace fake_hat {

constexpr int32_t SPI_FD = 100;
constexpr int32_t CHIP_FD = 101;
constexpr int32_t FIRST_LINE_FD = 110;

struct Line {
    int32_t fd = -1;        // the line request's descriptor, -1 when not requested
    bool output = false;
    bool driven = false;
    bool stuck_high = false;   // a fault: the pin reads high whatever is driven
    bool reconfigured = false; // set by SET_CONFIG (the release step of the code); a temporary input request for a read never is
};

struct SpiFrame {
    uint8_t first, second;
};

class Fake {
public:
    // chip state
    uint8_t regs[128] = {};
    std::vector<SpiFrame> frames;            // every SPI_IOC_MESSAGE
    // worker-mode tests with the real I/O thread (task 0097 E.1): real_clock makes now() / sleep use CLOCK_MONOTONIC (the clock of the I/O thread's counter-to-time map);
    // every SPI frame and every PA action is stamped with the clock and with probe() (the test's reading of the device counter), in the order of the frames / actions
    bool real_clock = false;
    int64_t (*probe)() = nullptr;
    std::vector<int64_t> frame_times, frame_probes, action_times, action_probes;
    uint32_t spi_speed = 0;
    uint8_t spi_mode = 99, spi_bits = 0;
    Line lines[32];
    std::vector<std::string> actions;        // "request_low 23", "set 22 1", "input 22", "free 22" (a temporary input request for a read is not logged)
    int32_t violations = 0;
    // faults
    bool fail_open_spi = false, fail_open_gpio = false;
    int32_t fail_spi_transfer_after = -1;    // the n-th transfer (0 based) and every later one fails (-1: never)
    bool busy_lines = false;                 // GPIO_V2_GET_LINE_IOCTL fails with EBUSY
    // clock
    int64_t now = 1000000000;
    int64_t spi_cost_ns = 0;                 // each SPI transfer advances the clock by this
    int64_t gpio_cost_ns = 0;
    std::vector<int64_t> sleeps;

    Fake() { regs[SX1255_MODE_REG] = 0x07; }
    static constexpr int32_t SX1255_MODE_REG = 0;

    int64_t clock() const { return real_clock ? modem::monotonic_ns() : now; }
    void log_action(const std::string& text) {
        actions.push_back(text);
        action_times.push_back(clock());
        action_probes.push_back(probe != nullptr ? probe() : 0);
    }
    modem::FrontEndOs os();
    void install();

    bool level(int32_t line) const {
        const Line& l = lines[line];
        if (l.stuck_high)
            return true;
        return l.fd >= 0 && l.output ? l.driven : false;   // not driven: the pull-down
    }
    int32_t line_of_fd(int32_t fd) const {
        for (int32_t i = 0; i < 32; i++)
            if (lines[i].fd == fd)
                return i;
        return -1;
    }
    bool is_tx_free() const { return lines[22].fd < 0 && lines[23].fd < 0; }

    void check() {
        const bool l22 = level(22), l23 = level(23);
        if (l22 && l23)
            violations++;
        if (l22 && !(lines[23].fd >= 0 && lines[23].output && !lines[23].driven))
            violations++;
        if (lines[23].fd >= 0 && lines[23].output && lines[23].driven)
            violations++;
    }

    int32_t open(const char* path) {
        if (strcmp(path, "/dev/fake-spi") == 0)
            return fail_open_spi ? -ENOENT : SPI_FD;
        if (strcmp(path, "/dev/fake-gpio") == 0)
            return fail_open_gpio ? -EACCES : CHIP_FD;
        return -ENOENT;
    }
    void close(int32_t fd) {
        const int32_t line = line_of_fd(fd);
        if (line < 0)
            return;
        if (line == 23 && level(22) && lines[22].fd < 0)
            violations++;   // GPIO23 freed while GPIO22 reads high
        if (line == 23 && lines[22].fd >= 0 && lines[22].output && lines[22].driven)
            violations++;
        if (lines[line].reconfigured)
            log_action("free " + std::to_string(line));
        lines[line].reconfigured = false;
        lines[line].fd = -1;   // a freed line keeps nothing in the fake: the pull-down holds it (the code reconfigures to an input before)
        lines[line].output = false;
        check();
    }
    int32_t control(int32_t fd, uint64_t request, void* arg) {
        if (fd == SPI_FD)
            return spi_control(request, arg);
        if (fd == CHIP_FD)
            return chip_control(request, arg);
        return line_control(fd, request, arg);
    }

private:
    int32_t spi_control(uint64_t request, void* arg) {
        if (request == SPI_IOC_WR_MODE) { spi_mode = *static_cast<uint8_t*>(arg); return 0; }
        if (request == SPI_IOC_WR_BITS_PER_WORD) { spi_bits = *static_cast<uint8_t*>(arg); return 0; }
        if (request == SPI_IOC_WR_MAX_SPEED_HZ) { spi_speed = *static_cast<uint32_t*>(arg); return 0; }
        if (request != SPI_IOC_MESSAGE(1))
            return -ENOTTY;
        now += spi_cost_ns;
        const int32_t index = static_cast<int32_t>(frames.size());
        const spi_ioc_transfer* x = static_cast<const spi_ioc_transfer*>(arg);
        uint8_t* tx = reinterpret_cast<uint8_t*>(static_cast<uintptr_t>(x->tx_buf));
        uint8_t* rx = reinterpret_cast<uint8_t*>(static_cast<uintptr_t>(x->rx_buf));
        frames.push_back(SpiFrame{tx[0], x->len > 1 ? tx[1] : uint8_t(0)});
        frame_times.push_back(clock());
        frame_probes.push_back(probe != nullptr ? probe() : 0);
        if (x->len != 2 || x->bits_per_word != 8)
            return -EINVAL;
        if (fail_spi_transfer_after >= 0 && index >= fail_spi_transfer_after)
            return -EIO;
        if ((tx[0] & 0x80) != 0) {
            regs[tx[0] & 0x7F] = tx[1];
            rx[0] = 0;
            rx[1] = 0;
        } else {
            rx[0] = 0;
            rx[1] = regs[tx[0] & 0x7F];
        }
        return 0;
    }
    int32_t chip_control(uint64_t request, void* arg) {
        if (request != GPIO_V2_GET_LINE_IOCTL)
            return -ENOTTY;
        now += gpio_cost_ns;
        if (busy_lines)
            return -EBUSY;
        gpio_v2_line_request* r = static_cast<gpio_v2_line_request*>(arg);
        const int32_t line = static_cast<int32_t>(r->offsets[0]);
        if (r->num_lines != 1 || line < 0 || line >= 32 || lines[line].fd >= 0)
            return -EBUSY;
        lines[line].fd = FIRST_LINE_FD + line;
        lines[line].output = (r->config.flags & GPIO_V2_LINE_FLAG_OUTPUT) != 0;
        lines[line].driven = false;
        if (lines[line].output && r->config.num_attrs == 1 && r->config.attrs[0].attr.id == GPIO_V2_LINE_ATTR_ID_OUTPUT_VALUES)
            lines[line].driven = (r->config.attrs[0].attr.values & 1) != 0;
        r->fd = lines[line].fd;
        lines[line].reconfigured = false;
        if (lines[line].output)
            log_action("request_low " + std::to_string(line));
        if (lines[line].output && lines[line].driven)
            violations++;   // the code requests every output low
        check();
        return 0;
    }
    int32_t line_control(int32_t fd, uint64_t request, void* arg) {
        const int32_t line = line_of_fd(fd);
        if (line < 0)
            return -EBADF;
        now += gpio_cost_ns;
        if (request == GPIO_V2_LINE_SET_VALUES_IOCTL) {
            const gpio_v2_line_values* v = static_cast<const gpio_v2_line_values*>(arg);
            if (!lines[line].output)
                return -EPERM;
            lines[line].driven = (v->bits & 1) != 0;
            log_action("set " + std::to_string(line) + " " + (lines[line].driven ? "1" : "0"));
            check();
            return 0;
        }
        if (request == GPIO_V2_LINE_GET_VALUES_IOCTL) {
            gpio_v2_line_values* v = static_cast<gpio_v2_line_values*>(arg);
            v->bits = level(line) ? 1 : 0;
            return 0;
        }
        if (request == GPIO_V2_LINE_SET_CONFIG_IOCTL) {
            const gpio_v2_line_config* c = static_cast<const gpio_v2_line_config*>(arg);
            lines[line].output = (c->flags & GPIO_V2_LINE_FLAG_OUTPUT) != 0;
            lines[line].reconfigured = true;
            log_action("input " + std::to_string(line));
            check();
            return 0;
        }
        return -ENOTTY;
    }
};

inline Fake*& current() {
    static Fake* instance = nullptr;
    return instance;
}

inline int32_t f_open(const char* path) { return current()->open(path); }
inline void f_close(int32_t fd) { current()->close(fd); }
inline int32_t f_control(int32_t fd, uint64_t request, void* arg) { return current()->control(fd, request, arg); }
inline int64_t f_now() { return current()->clock(); }
inline void f_sleep(int64_t t) {
    if (current()->real_clock) {   // the TX thread's own sleeps are not recorded (no race with the test thread); real time passes
        modem::sleep_until_ns(t);
        return;
    }
    current()->sleeps.push_back(t);
    if (t > current()->now)
        current()->now = t;
}

inline modem::FrontEndOs Fake::os() { return modem::FrontEndOs{f_open, f_close, f_control, f_now, f_sleep}; }
inline void Fake::install() { current() = this; }

}  // namespace fake_hat

#endif
