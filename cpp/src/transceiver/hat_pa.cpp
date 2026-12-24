// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/hat_pa.h"

#include <linux/gpio.h>

#include <string.h>

#include "base/check.h"
#include "base/string.h"

namespace modem {

const char* status_name(PaState state) {
    switch (state) {
        case PaState::IDLE: return "IDLE";
        case PaState::RX23: return "RX23";
        case PaState::RX_HELD: return "RX_HELD";
        case PaState::TX_ON: return "TX_ON";
    }
    return "UNKNOWN_PA_STATE";
}

HatPa::HatPa(const FrontEndOs& os, int32_t chip_fd)
    : m_os(os), m_chip_fd(chip_fd), m_fd_tx(-1), m_fd_rx(-1), m_state(PaState::IDLE), m_transitions(0), m_refused(0), m_errors(0) {}

HatPa::HatPa(HatPa&& other)
    : m_os(other.m_os), m_chip_fd(other.m_chip_fd), m_fd_tx(other.m_fd_tx), m_fd_rx(other.m_fd_rx), m_state(other.m_state), m_transitions(other.m_transitions),
      m_refused(other.m_refused), m_errors(other.m_errors) {
    other.m_chip_fd = -1;
    other.m_fd_tx = -1;
    other.m_fd_rx = -1;
    other.m_state = PaState::IDLE;
}

ErrorOr<HatPa> HatPa::create(const FrontEndOs& os, const char* chip_path) {
    const int32_t fd = os.open_device(chip_path);
    if (fd < 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatPa: cannot open the GPIO device %s (errno %d)", chip_path, -fd)};
    return HatPa(os, fd);
}

HatPa::~HatPa() {
    if (m_chip_fd < 0)
        return;   // moved from
    shutdown();
    m_os.close_device(m_chip_fd);
}

int32_t& HatPa::line_fd(int32_t line) { return line == HAT_GPIO_ALLOW_TX ? m_fd_tx : m_fd_rx; }

ErrorOr<void> HatPa::refuse(const char* reason) {
    m_refused++;
    return Error{ErrorCode::CALL_ORDER, String::format("HatPa: %s", reason)};
}

ErrorOr<void> HatPa::request_output_low(int32_t line) {
    MODULE_ASSERT(line == HAT_GPIO_ALLOW_TX || line == HAT_GPIO_ALLOW_RX, "HatPa: only the two PA lines");
    MODULE_ASSERT(line_fd(line) < 0, "HatPa: double request of a line");
    gpio_v2_line_request request;
    memset(&request, 0, sizeof request);
    request.offsets[0] = static_cast<uint32_t>(line);
    request.num_lines = 1;
    strncpy(request.consumer, "modem_pa", sizeof request.consumer - 1);
    request.config.flags = GPIO_V2_LINE_FLAG_OUTPUT;
    request.config.num_attrs = 1;
    request.config.attrs[0].mask = 1;
    request.config.attrs[0].attr.id = GPIO_V2_LINE_ATTR_ID_OUTPUT_VALUES;
    request.config.attrs[0].attr.values = 0;   // driven low from the first instant
    const int32_t result = m_os.control(m_chip_fd, GPIO_V2_GET_LINE_IOCTL, &request);
    if (result != 0) {
        m_errors++;
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatPa: cannot request GPIO%d as an output (errno %d)", line, -result)};
    }
    line_fd(line) = static_cast<int32_t>(request.fd);
    return ErrorOr<void>();
}

ErrorOr<void> HatPa::set_level(int32_t line, bool high) {
    gpio_v2_line_values values;
    memset(&values, 0, sizeof values);
    values.mask = 1;
    values.bits = high ? 1 : 0;
    const int32_t result = m_os.control(line_fd(line), GPIO_V2_LINE_SET_VALUES_IOCTL, &values);
    if (result != 0) {
        m_errors++;
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatPa: cannot set GPIO%d (errno %d)", line, -result)};
    }
    return ErrorOr<void>();
}

// The pin level; a line we do not hold is requested as an input just for the read (as hat_pa.py does) and given back.
ErrorOr<bool> HatPa::read_level(int32_t line) {
    int32_t fd = line_fd(line);
    bool temporary = false;
    if (fd < 0) {
        gpio_v2_line_request request;
        memset(&request, 0, sizeof request);
        request.offsets[0] = static_cast<uint32_t>(line);
        request.num_lines = 1;
        strncpy(request.consumer, "modem_pa_read", sizeof request.consumer - 1);
        request.config.flags = GPIO_V2_LINE_FLAG_INPUT;
        const int32_t result = m_os.control(m_chip_fd, GPIO_V2_GET_LINE_IOCTL, &request);
        if (result != 0) {
            m_errors++;
            return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatPa: cannot request GPIO%d as an input (errno %d)", line, -result)};
        }
        fd = static_cast<int32_t>(request.fd);
        temporary = true;
    }
    gpio_v2_line_values values;
    memset(&values, 0, sizeof values);
    values.mask = 1;
    const int32_t result = m_os.control(fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &values);
    if (temporary)
        m_os.close_device(fd);
    if (result != 0) {
        m_errors++;
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatPa: cannot read GPIO%d (errno %d)", line, -result)};
    }
    return (values.bits & 1) != 0;
}

ErrorOr<void> HatPa::verify(int32_t line, bool want_high) {
    const bool got = TRY(read_level(line));
    if (got != want_high) {
        m_errors++;
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatPa: GPIO%d reads %s, expected %s", line, got ? "high" : "low", want_high ? "high" : "low")};
    }
    return ErrorOr<void>();
}

// Back to an input (its pull-down then holds it low) BEFORE the request is freed: a freed line keeps its last direction and level.
ErrorOr<void> HatPa::release_line(int32_t line) {
    const int32_t fd = line_fd(line);
    MODULE_ASSERT(fd >= 0, "HatPa: release of a line that is not requested");
    gpio_v2_line_config config;
    memset(&config, 0, sizeof config);
    config.flags = GPIO_V2_LINE_FLAG_INPUT;
    const int32_t result = m_os.control(fd, GPIO_V2_LINE_SET_CONFIG_IOCTL, &config);
    m_os.close_device(fd);   // freed in every case
    line_fd(line) = -1;
    if (result != 0) {
        m_errors++;
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatPa: cannot reconfigure GPIO%d to an input (errno %d)", line, -result)};
    }
    return ErrorOr<void>();
}

ErrorOr<void> HatPa::hold_rx() {
    if (m_state != PaState::IDLE)
        return refuse("hold_rx outside IDLE");
    TRY(request_output_low(HAT_GPIO_ALLOW_RX));
    m_state = PaState::RX23;   // GPIO23 requested (driven low), GPIO22 not yet ours
    m_transitions++;
    TRY(verify(HAT_GPIO_ALLOW_RX, false));
    TRY(request_output_low(HAT_GPIO_ALLOW_TX));
    TRY(verify(HAT_GPIO_ALLOW_TX, false));
    m_state = PaState::RX_HELD;
    m_transitions++;
    return ErrorOr<void>();
}

ErrorOr<void> HatPa::tx_on() {
    if (m_state != PaState::RX_HELD)
        return refuse("tx_on outside RX_HELD (GPIO23 must be held low first)");
    TRY(verify(HAT_GPIO_ALLOW_RX, false));   // read back low again just before GPIO22 goes high
    TRY(set_level(HAT_GPIO_ALLOW_TX, true));
    m_state = PaState::TX_ON;
    m_transitions++;
    TRY(verify(HAT_GPIO_ALLOW_TX, true));
    return ErrorOr<void>();
}

ErrorOr<void> HatPa::tx_off() {
    if (m_state != PaState::TX_ON)
        return refuse("tx_off outside TX_ON");
    TRY(set_level(HAT_GPIO_ALLOW_TX, false));
    TRY(verify(HAT_GPIO_ALLOW_TX, false));
    m_state = PaState::RX_HELD;
    m_transitions++;
    return ErrorOr<void>();
}

ErrorOr<void> HatPa::release() {
    if (m_state == PaState::TX_ON)
        return refuse("release while GPIO22 is high (tx_off first)");
    if (m_state != PaState::RX_HELD && m_state != PaState::RX23)
        return refuse("release outside RX_HELD");
    if (m_state == PaState::RX_HELD) {
        TRY(verify(HAT_GPIO_ALLOW_TX, false));
        TRY(release_line(HAT_GPIO_ALLOW_TX));
        m_state = PaState::RX23;
        m_transitions++;
    }
    // GPIO22 must read low (now an input with its pull-down) right before GPIO23 is let go; otherwise GPIO23 stays held low
    TRY(verify(HAT_GPIO_ALLOW_TX, false));
    TRY(release_line(HAT_GPIO_ALLOW_RX));
    m_state = PaState::IDLE;
    m_transitions++;
    return ErrorOr<void>();
}

ErrorOr<void> HatPa::drive_rx_high() { return refuse("GPIO23 is never driven high (option (b): ALLOW_RX stays low)"); }

bool HatPa::shutdown() {
    bool ok = true;
    if (m_state == PaState::TX_ON) {
        auto off = tx_off();
        if (off.is_error()) {
            ok = false;
            if (m_state == PaState::TX_ON)
                return false;   // the read-back failed after the write: GPIO23 stays held (never released while GPIO22 may be high); the process exit frees both
        }
    }
    if (m_state == PaState::RX_HELD || m_state == PaState::RX23) {
        auto released = release();
        if (released.is_error())
            ok = false;
    }
    return ok && m_state == PaState::IDLE;
}

}  // namespace modem
