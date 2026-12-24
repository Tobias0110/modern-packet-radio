// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// PA control of the SX1255 HAT through the GPIO character device (task 0097 E.1): the C++ port of the state machine of tools/hat_pa.py (task 0087 D.1; rule of
// docs/hardware/hat-datasheet-notes.md section 4, option (b)), with the kernel's gpio v2 uapi ioctls and no library. The HAT's U3 (74LVC1G74) switches the chip's TX
// amplifier supply: GPIO22 = ALLOW_TX (/RD), GPIO23 = ALLOW_RX (/SD), both with pull-downs. Option (b): GPIO23 is held low and GPIO22 alone switches the supply.
// The flop's output is undefined only after both asynchronous inputs are released together, so:
//   * GPIO23 is driven low and read back low BEFORE anything else; it is never driven high (there is no way to: drive_rx_high() only refuses).
//   * GPIO22 goes high only while GPIO23 is driven low and was read back low just before.
//   * GPIO22 goes low first, and is read back low, before GPIO23 is released (to its input with its pull-down), on every way out: shutdown() and the destructor.
//   * Each line has its own line request (its own descriptor) so that it can be released alone; the two are requested and released one by one.
// A freed line of the BCM2711 KEEPS its last direction and level (read on the board 2026-12-07), so every release first reconfigures the line to an input.
// States: IDLE -> RX23 (GPIO23 requested, driven low) -> RX_HELD (GPIO22 requested, driven low, both read back) <-> TX_ON (GPIO22 high); back to IDLE through
// RX_HELD only. A refused transition changes nothing (CALL_ORDER); a read-back that does not match is SYSTEM_CALL_FAILED with the line and level in the message.
// One owner (the TX thread); not thread safe. Not the SPI: the chip's mode register is hat_spi.h's.
#ifndef MODEM_TRANSCEIVER_HAT_PA_H
#define MODEM_TRANSCEIVER_HAT_PA_H

#include <cstdint>

#include "base/error_or.h"
#include "transceiver/front_end_os.h"

namespace modem {

enum class PaState : uint8_t { IDLE, RX23, RX_HELD, TX_ON };
const char* status_name(PaState state);

static constexpr int32_t HAT_GPIO_ALLOW_TX = 22;   // /RD of U3 (header pin 15)
static constexpr int32_t HAT_GPIO_ALLOW_RX = 23;   // /SD of U3 (header pin 16)

class HatPa {
public:
    // Opens the chip device (no line is requested yet; state IDLE). Errors: the open failed (SYSTEM_CALL_FAILED, errno in the message).
    static ErrorOr<HatPa> create(const FrontEndOs& os, const char* chip_path);
    HatPa(HatPa&& other);
    HatPa(const HatPa&) = delete;
    HatPa& operator=(const HatPa&) = delete;
    HatPa& operator=(HatPa&&) = delete;
    ~HatPa();   // shutdown(), then closes the chip

    // The transitions (all return an Error for a refusal or a failed read-back; a refusal changes nothing).
    ErrorOr<void> hold_rx();    // IDLE -> RX_HELD
    ErrorOr<void> tx_on();      // RX_HELD -> TX_ON
    ErrorOr<void> tx_off();     // TX_ON -> RX_HELD
    ErrorOr<void> release();    // RX_HELD (or RX23) -> IDLE; refused from TX_ON
    ErrorOr<void> drive_rx_high();   // always refused (CALL_ORDER): option (b) never drives GPIO23 high
    // The way out from any state: GPIO22 low first (when ours and high), then the releases in order. Failures are counted and the remaining steps still run, except that
    // GPIO23 is never released while GPIO22 is not verified low. True when the lines end low and released (state IDLE).
    bool shutdown();

    PaState state() const { return m_state; }
    int32_t transitions() const { return m_transitions; }
    int32_t refused() const { return m_refused; }
    int32_t errors() const { return m_errors; }

private:
    HatPa(const FrontEndOs& os, int32_t chip_fd);
    ErrorOr<void> refuse(const char* reason);
    ErrorOr<void> request_output_low(int32_t line);
    ErrorOr<void> set_level(int32_t line, bool high);
    ErrorOr<bool> read_level(int32_t line);
    ErrorOr<void> verify(int32_t line, bool want_high);
    ErrorOr<void> release_line(int32_t line);
    int32_t& line_fd(int32_t line);

    FrontEndOs m_os;
    int32_t m_chip_fd;
    int32_t m_fd_tx;    // line request of GPIO22, -1 when not requested
    int32_t m_fd_rx;    // line request of GPIO23
    PaState m_state;
    int32_t m_transitions;
    int32_t m_refused;
    int32_t m_errors;
};

}  // namespace modem

#endif
