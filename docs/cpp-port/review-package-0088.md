<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package 0088 (planning update 76): one generated file pair, no C++ code

Written for: Matthias (reviewer of `cpp/`).

Task 0088 changes no C++ source, test or tool. The only files under `cpp/` that change are the generated mirror of the Python constants,
`cpp/generated/modem_constants.h` and `modem_constants.json` (written by `tools/gen_cpp_constants.py`; `tests/test_cpp_constants.py` requires the
committed files to equal its output). No C++ file reads any of the changed constants (`grep` over `cpp/src`, `cpp/tools`, `cpp/tests`;
`cpp/tools/a1_bench.cpp` has its own `TA_S = 0.0142`, which is unchanged).

Why they change (task 0088 A, owner 2026-12-07: one definition of the exchange time, exact burst + TA + ACK):

| constant | before | after | reason |
|---|---|---|---|
| `RAMP_S` | 0.0023 | 0.0022614840989399294 | now the tail of a header-only burst, 16 / 7075 s exactly (data bursts: 8 / 7075 + 8 / payload rate, `airtime.tail_s`) |
| `ACK_S`, `HW_*_ACK_S` | 0.039049... | 0.039010600706713780 | header + 16 / 7075 s: the C++ ACK to the sample |
| `ACK_TIMEOUT_S` | 0.058250... | 0.058212... | TA + ACK + 5 ms with the exact ACK |
| `EXCHANGE_OVERHEAD_S` | 0.09 | 0.05321236749116607 | TA + ACK; the 90 ms counted the data burst's header twice |
| `HW_*_EXCHANGE_OVERHEAD_S`, `HW_PROFILE_FIELDS` | 10 fields | 9 fields | `exchange_overhead_s` is no longer a stored field of `HwProfile` but derived (`ta_s + ack_s`) |

Interpretation to confirm: a generated file regenerated because its Python source changed is not a "new feature in `cpp/`" (CLAUDE.md refactor
rule). If you want the derived `EXCHANGE_OVERHEAD_S` per preset kept in the header for a later `Modem` layer, the generator can add it back as a
computed constant; nothing uses it now.
