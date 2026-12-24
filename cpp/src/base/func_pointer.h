// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FuncPointer<Signature> (cpp-style-guide.md 5.7): the name for a plain function pointer that injects a dependency into a component (a clock, a
// callback set at configuration). No tables of function pointers and no webs of callbacks: those are virtual dispatch rebuilt by hand.
#ifndef MODEM_BASE_FUNC_POINTER_H
#define MODEM_BASE_FUNC_POINTER_H

namespace modem {

template <typename Signature> using FuncPointer = Signature*;   // FuncPointer<uint64_t()> clock;

}  // namespace modem

#endif
