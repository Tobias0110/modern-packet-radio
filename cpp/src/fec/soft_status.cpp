// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/soft_status.h"

#include "base/check.h"

namespace modem {

const char* status_name(SoftStatus status) {
    switch (status) {
        case SoftStatus::VALID:
            return "VALID";
        case SoftStatus::ERASED:
            return "ERASED";
    }
    fatal("status_name: value outside the enum");
}

bool status_succeeded(SoftStatus status) {
    switch (status) {
        case SoftStatus::VALID:
            return true;
        case SoftStatus::ERASED:
            return false;
    }
    fatal("status_succeeded: value outside the enum");
}

}  // namespace modem
