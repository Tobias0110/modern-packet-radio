// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/hat_spi.h"

#include <linux/spi/spidev.h>

#include <string.h>

#include "base/string.h"

namespace modem {

HatSpi::HatSpi(const FrontEndOs& os, int32_t fd, uint32_t speed_hz) : m_os(os), m_fd(fd), m_speed_hz(speed_hz), m_transfers(0) {}

HatSpi::HatSpi(HatSpi&& other) : m_os(other.m_os), m_fd(other.m_fd), m_speed_hz(other.m_speed_hz), m_transfers(other.m_transfers) { other.m_fd = -1; }

HatSpi::~HatSpi() {
    if (m_fd >= 0)
        m_os.close_device(m_fd);
}

ErrorOr<HatSpi> HatSpi::create(const FrontEndOs& os, const char* path, uint32_t speed_hz, bool allow_tx) {
    if (!allow_tx)
        return Error{ErrorCode::NOT_SUPPORTED, String::from_literal("HatSpi: the mode-register writes set the TX bits (tx_enable, driver_enable); allow_tx is required")};
    if (speed_hz == 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("HatSpi: speed_hz must be positive")};
    const int32_t fd = os.open_device(path);
    if (fd < 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatSpi: cannot open %s (errno %d)", path, -fd)};
    HatSpi spi(os, fd, speed_hz);   // the destructor closes the descriptor on any failure below
    uint8_t mode = SPI_MODE_0;
    uint8_t bits = 8;
    uint32_t speed = speed_hz;
    int32_t result = os.control(fd, SPI_IOC_WR_MODE, &mode);
    if (result == 0)
        result = os.control(fd, SPI_IOC_WR_BITS_PER_WORD, &bits);
    if (result == 0)
        result = os.control(fd, SPI_IOC_WR_MAX_SPEED_HZ, &speed);
    if (result != 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatSpi: cannot configure %s (errno %d)", path, -result)};
    return spi;
}

ErrorOr<void> HatSpi::transfer(uint8_t first, uint8_t second, uint8_t& received) {
    uint8_t tx[2] = {first, second};
    uint8_t rx[2] = {0, 0};
    spi_ioc_transfer xfer;
    memset(&xfer, 0, sizeof xfer);
    xfer.tx_buf = static_cast<uint64_t>(reinterpret_cast<uintptr_t>(tx));   // the kernel's ABI takes the buffers as 64-bit integers (style guide 2.7)
    xfer.rx_buf = static_cast<uint64_t>(reinterpret_cast<uintptr_t>(rx));
    xfer.len = 2;
    xfer.speed_hz = m_speed_hz;
    xfer.bits_per_word = 8;
    m_transfers++;
    const int32_t result = m_os.control(m_fd, SPI_IOC_MESSAGE(1), &xfer);
    if (result != 0)
        return Error{ErrorCode::SYSTEM_CALL_FAILED, String::format("HatSpi: transfer of %02X %02X failed (errno %d)", first, second, -result)};
    received = rx[1];
    return ErrorOr<void>();
}

ErrorOr<uint8_t> HatSpi::read(uint8_t address) {
    uint8_t received = 0;
    TRY(transfer(static_cast<uint8_t>(address & 0x7F), 0x00, received));
    return received;
}

ErrorOr<void> HatSpi::write_mode(bool driver_on) {
    uint8_t ignored = 0;
    return transfer(static_cast<uint8_t>(0x80 | SX1255_REG_MODE), driver_on ? SX1255_MODE_DRIVER_ON : SX1255_MODE_DRIVER_OFF, ignored);
}

}  // namespace modem
