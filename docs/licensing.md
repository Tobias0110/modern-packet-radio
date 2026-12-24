# Licences: decision record and open points (owner decisions 2026-11-19 and 2026-11-20, planning updates 62 and 63)

Not legal advice: the planning chat is not a lawyer. The decisions are the owner's; the points under "Check before publishing" are questions for a lawyer or for the licence texts, not answers.
Existing: `CLAUDE.md` ("No code copied from GPL projects until the licence is chosen"), ADR 0017 item 5 (licence of the C++ code), `docs/documents-needed.md`, `cpp-spike/third_party/pffft/` (LICENSE.txt, VERSION.txt), `docs/cpp-port/review-package-0073.md` (PFFFT licence section). New: this record, `docs/decisions/0029-licences.md`, `THIRD_PARTY.md` (task 0074).

## Decision
| what | licence | note |
|---|---|---|
| Software (modem, TNC, tools, tests, documents of the repository, C++ port) | **GNU GPL v3** | SPDX tag **`GPL-3.0-or-later`** and copyright holder line **"Tobias Ecker and Matthias Preymann"** (owner 2026-11-20) |
| Hardware: **the owner's own PCB layout and schematic** (designed by the owner without AI; the SX1255 board following the Semtech application note, not a copy of the sxxcvr HAT) | **CC BY-NC-SA 4.0** with the addition: **companies that want to sell the hardware need the owner's approval and a commercial licence (including royalties)**; the owner may approve complete products | no hardware design of the owner is in the repository yet; a `LICENSE-HARDWARE` file and the additional-licence text are written when the first design files are. **Scope (owner 2026-11-19): the CC licence protects the PCB design for commercial use only; everything the AI wrote stays GPL v3, there is no commercial licence for the software** |
| Third-party code (PFFFT and others) | **its own licence**, notices kept, listed in `THIRD_PARTY.md` | PFFFT is adopted (owner 2026-11-19) |

The rule of `CLAUDE.md` "no code copied from GPL projects until the licence is chosen" is **amended, not dropped**: the licence is chosen; copying from a GPL project still needs the owner's go per project, after a compatibility check (below), and is recorded in `THIRD_PARTY.md`. "No code from sxxcvr" (MIT, notes only) is unchanged.

## What the PFFFT decision requires of us (obligations, from the licence text in the spike folder and the Qt attribution page)
PFFFT (marton78 fork of Julien Pommier's PFFFT) carries the FFTPACKv5 (UCAR / NCAR) licence: a BSD-style licence.
* **Source:** keep the copyright notices, the list of conditions and the disclaimer in every file and in `cpp/third_party/pffft/LICENSE.txt`.
* **Binary** (the shipped image, any firmware or package we distribute): reproduce the notice, the conditions and the disclaimer **in the documentation or other materials** that come with the product. Plan: `THIRD_PARTY.md` in the repository, the same text in the image (`/usr/share/doc/<package>/` through `image/nanopi/`), and a "Licences" page in the user documentation.
* **No endorsement:** the names of NCAR, CISL, UCAR or the sponsors and contributors may not be used to promote products derived from the software without their written permission: no such names in marketing or the product page.
* `sse2neon.h` (same folder) is MIT: keep its permission notice; it is only needed for SSE-on-ARM builds, not for the NEON path.
* **GPL v3 and PFFFT:** the conditions are those of the modified BSD licence, which is generally regarded as compatible with the GPL (permissive code inside a GPL work). I did not find an explicit statement for the FFTPACK text itself: if in doubt, ask the FSF licensing contact or a lawyer **before the first release**; nothing is distributed yet.

## Obligations of GPL v3 for our own distribution (when a device with the software is given or sold)
* The complete corresponding source of the GPL parts must be offered with the binary (the image).
* GPL v3 section 6: for a "User Product" the installation information needed to install modified software on the device must be given: **do not lock the image** (no signed-boot-only design) without checking this.
* Third-party GPL parts in the image (Linux kernel, Armbian packages) bring their own source obligations: `image/nanopi/packages.txt` is the list.
* GPL v3 contains a patent licence for the contributors' patents in their contribution; relevant only if we ever hold patents.

## Check before publishing (open points; none blocks the work now)
1. **Decided 2026-11-20: `GPL-3.0-or-later`** ("or later" lets later FSF versions apply). Code taken from other projects must therefore be GPL-3.0-or-later compatible (GPL-2.0-only and GPL-3.0-only code cannot go in).
2. **Decided 2026-11-20: holder line "Tobias Ecker and Matthias Preymann"**, year 2026. Matthias reviews and writes no code, so his name rests on his agreement: confirmed 2026-12-24. Two real names in a public repository: the owner's decision, noted for the public check. Headers are applied by task 0075 item 5a (`tools/spdx_headers.py`).
3. **Software and hardware are separated (owner 2026-11-19).** The software, including everything the AI wrote, is GPL v3 and nothing else. The CC BY-NC-SA 4.0 covers only the owner's own PCB layout and schematic. A company that wants to sell a product needs the owner's approval for the **hardware design**; because GPL v3 forbids further restrictions on the software, an approval or royalty cannot attach to the software: anybody may sell GPL software (with source) on any hardware. The approval text must therefore speak only about the design files and the board. Whether a licence from the owner to a company can also cover "complete products" with our software on them is a drafting question for a lawyer. Dual licensing of the software is **not** planned, so the AI-copyright question does not arise for the licence structure (the owner holds the copyright in his own PCB work).
4. **What CC BY-NC-SA can enforce:** it binds whoever copies or derives from the design files; it does not stop a company from building a board of its own design that does the same (the OSHWA FAQ: design files are likely protected by copyright, the physical device may not be; functional objects are a patent matter). A name or logo can be reserved separately (trademark). Accepted by the owner: the designs are "source available", **not OSHWA certified**, and the documents do not call them "open source hardware".
5. **The HAT design is not copied from sxxcvr** (owner 2026-11-19: the eval board is only a starting point, the new board follows the SX1255 application note): no sxxcvr hardware licence question. Vendor reference designs and application notes have their own terms of use: the owner's own layout is his; do not paste vendor schematics or footprints into the published files without checking the vendor's terms.
6. Third-party material in the repository (`cpp-spike/third_party/`, test vectors made from recordings, `docs/manuals/` with vendor PDFs): vendor PDFs and datasheets are not ours to publish; `docs/manuals/` stays untracked (checked 2026-11-19: only `docs/manuals/README.md` is tracked). **The OeVSV bandplan PDF is not tracked any more (owner 2026-11-20; task 0075 item 5b removes it from the index and ignores it).**
7. **Published 2026-12-24** on GitHub as a cleaned snapshot without the development history (positions, distances and place names of the field tests removed).

## Where it shows in the repository (task 0074)
`LICENSE` (GPL v3 text), `THIRD_PARTY.md` (every third-party file or folder, licence, origin, version, where the notice lives), `docs/decisions/0029-licences.md` (ADR), `cpp/third_party/pffft/` (PFFFT unchanged, with its LICENSE.txt, VERSION.txt, a NOTICE line), `image/nanopi/` (notices into the image, later), SPDX headers (`GPL-3.0-or-later`, task 0075 item 5a), `LICENSE-HARDWARE` (when the first design files come).
