// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for the receiver's ACK decision (task 0093 D): kind "exchange" (tools/gen_cpp_exchange_vectors.py). Test code only; called by
// vectors.test.cpp.
#ifndef MODEM_TESTS_EXCHANGE_VECTORS_H
#define MODEM_TESTS_EXCHANGE_VECTORS_H

#include "exchange/settings.h"
#include "vector_reader.h"

namespace modem_test {

// kind "exchange": (1) the protocol constants of the file equal the generated ones; every settings value passes check_settings; (2) source_address
// of every stored header (raw source field + byte 19) has the Python status and hash; (3) the single bursts: decide_ack on the stored table and
// settings gives the Python status (rules 1-3, 5 of the note, RxAssembly.ack_wanted for 4, 6, 7) and addressed local call, the ACK header packs to
// the bytes of rx_v1.ack_for_burst, the table holds the burst afterwards exactly when Python's does; (4) the exchanges: one table per scenario, every
// transmission in order, the status of the rules and the answer of run_exchange (except the transmissions the file marks as divergences, whose
// number must match), the ACK bytes; (5) the ACK bursts: the packed header bit-identical, BurstBuilder samples against frame_v1.build_burst at every
// stored sample within 1e-5 of the RMS; (6) ack_timing of three example bursts per profile (task 0094 C); (7) decode_ready and late_ack_bound over the
// 198 cells of the decode fit against HwProfile.decode_ready_s / ack_timeout_for (the bound within one sample); (8) the 165-cell grid of the update 81
// report: no ACK that starts at the receiver's own decode-ready time is counted late.
void check_exchange(const JsonValue& root, const char* path);

// One settings value of a vector file of the exchange kinds (the generator's `settings()` dict), for the checkers of other exchange files.
modem::Settings exchange_settings_from_json(const JsonValue& settings);

}  // namespace modem_test

#endif
