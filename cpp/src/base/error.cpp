// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Error::message() and Error::reword() (cpp-style-guide.md 4.2): the texts are built on demand, on the error path (they may allocate).
#include "base/error_or.h"

namespace modem {

String Error::message() const {
    if (has_message())
        return String::format("%s: %s", error_code_name(m_code), m_message.chars());
    return String::format("Error code: %s", error_code_name(m_code));
}

Error Error::reword(String context) const {
    if (!has_message())
        return Error(m_code, std::move(context));
    return Error(m_code, String::format("%s\n    due to: %s", context.chars(), m_message.chars()));
}

}  // namespace modem
