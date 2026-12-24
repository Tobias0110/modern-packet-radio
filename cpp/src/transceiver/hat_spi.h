// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SPI access to the SX1255 through the spidev character device (task 0097 E.1): ioctls SPI_IOC_MESSAGE, no library. Frame format (datasheet SX1255 rev. 3.0 section 4.2,
// tools/sx1255_ctl.py): two bytes per access, CPOL = 0 / CPHA = 0, MSB first; first byte = 0x80 | address for a write, address for a read; the read returns the
// register in the second byte. What this class WRITES is only the TX-driver bit of the mode register: MODE 0x0F (ref + rx + tx_enable + driver_enable) and 0x07 (driver
// off, tx_enable stays on: requirement 2, task 0091). Both values set TX bits, so create() refuses unless the configuration allows TX (the C++ form of
// sx1255_ctl.py's --allow-tx; guard_reason(): MODE bit 2 / bit 3). No other register can be written through this class; a gain or calibration write is a new method with its
// own guard when it is needed. read() is available for any register (reads are harmless). One owner (the TX thread); not thread safe.
#ifndef MODEM_TRANSCEIVER_HAT_SPI_H
#define MODEM_TRANSCEIVER_HAT_SPI_H

#include <cstdint>

#include "base/error_or.h"
#include "transceiver/front_end_os.h"

namespace modem {

static constexpr uint8_t SX1255_REG_MODE = 0x00;
static constexpr uint8_t SX1255_MODE_DRIVER_ON = 0x0F;
static constexpr uint8_t SX1255_MODE_DRIVER_OFF = 0x07;

class HatSpi {
public:
    // Opens the device and sets mode 0, 8 bits per word and the maximum speed. Errors: allow_tx false (NOT_SUPPORTED: the driver bit needs the explicit allow), speed 0
    // (ARGUMENT_OUT_OF_RANGE), a failed open or setup call (SYSTEM_CALL_FAILED, errno in the message).
    static ErrorOr<HatSpi> create(const FrontEndOs& os, const char* path, uint32_t speed_hz, bool allow_tx);
    HatSpi(HatSpi&& other);
    HatSpi(const HatSpi&) = delete;
    HatSpi& operator=(const HatSpi&) = delete;
    HatSpi& operator=(HatSpi&&) = delete;
    ~HatSpi();

    ErrorOr<uint8_t> read(uint8_t address);                 // one 2-byte transfer
    ErrorOr<void> write_mode(bool driver_on);               // MODE <- 0x0F / 0x07: one 2-byte transfer = one ioctl

    int64_t transfers() const { return m_transfers; }       // ioctls that went to the device (successful or not)

private:
    HatSpi(const FrontEndOs& os, int32_t fd, uint32_t speed_hz);
    ErrorOr<void> transfer(uint8_t first, uint8_t second, uint8_t& received);

    FrontEndOs m_os;
    int32_t m_fd;
    uint32_t m_speed_hz;
    int64_t m_transfers;
};

}  // namespace modem

#endif
