# 0029 Licences: GPL v3 for the software, CC BY-NC-SA 4.0 plus commercial licence for the hardware, PFFFT adopted
Status: **accepted (owner, 2026-11-19; completed 2026-11-20)**; the hardware additional-licence text is **open** (`docs/licensing.md`, "Check before publishing"). Completes ADR 0017 item 5 (licence of the C++ code).

## Context
The project is private; the owner plans to publish the software and the hardware designs. `CLAUDE.md` forbade code from GPL projects until a licence is chosen. The C++ port needs a fast FFT: PFFFT (FFTPACK / BSD-style licence) measured 63 us for 1024 points on the board against 165 us for our own scalar radix-2 (task 0073).

## Decision
1. **Software: GNU GPL v3, SPDX `GPL-3.0-or-later`, copyright holder line "Tobias Ecker and Matthias Preymann"** (owner 2026-11-20; Matthias to confirm).
2. **Hardware: CC BY-NC-SA 4.0** for the owner's own PCB layout and schematic (his own work, made without AI), with the addition that companies that want to sell the hardware need the owner's approval and a commercial licence (including royalties); the owner may approve complete products. **Scope:** the CC licence protects the PCB design for commercial use only; the software, including everything written by the AI, stays GPL v3, and there is no commercial licence for the software.
3. **PFFFT is used** (with its `sse2neon.h`, MIT): unchanged files in `cpp/third_party/pffft/`, notices kept in source, in `THIRD_PARTY.md` and in the documentation that ships with the image; no use of the names of NCAR, CISL, UCAR or the sponsors for promotion.
4. Copying code from other GPL projects needs the owner's go per project after a compatibility check (GPL-2.0-only code cannot go into a GPL-3.0 work); sxxcvr (MIT) stays "notes only".

## Consequences
* "Or later": code from other projects must be GPL-3.0-or-later compatible. The OeVSV bandplan PDF is not tracked (owner 2026-11-20), it is in the history only.
* The shipped image must offer the corresponding source of the GPL parts and must not lock out modified software (GPL v3 section 6, User Products).
* No dual licensing of the software. GPL v3 forbids further restrictions on the software, so the owner's approval for companies can only concern the hardware design files (`docs/licensing.md` point 3: a drafting question for a lawyer).
* Hardware: not OSHWA certified (owner), the documents do not call the designs "open source hardware". The enforceability of royalties on sellers depends on copyright in the design files (and any trademark or patent), not on the idea of the board.
* The new board is the owner's own design after the SX1255 application note, not a copy of the sxxcvr HAT (owner 2026-11-19): no sxxcvr hardware licence question.
* Cost: none in goodput.
