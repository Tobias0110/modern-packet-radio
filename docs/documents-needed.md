# Documents and information still needed

## Received 2026-10-12
- R&S analyzer: FSU26 with LAN option, photos in `docs/hardware/`, working SCPI script in a reference script (not published)
- RTL-SDR: generic, probably 20 ppm; HackRF clone with TCXO available
- Austrian regulation overview and 2 m band plan (`docs/regulation/`); callsign OE3TEC; test frequency 144.925 MHz; identification rule (callsign in clear in the data)
- LimeSDR software setup: SoapySDR finds the `lime` driver on Ubuntu 24.04
- Repository: public on GitHub since 2026-12-24

- FSU manual (1313.9646.12-02, firmware 4.71SP5+; matches the instrument), 1-20 MHz reference input confirmed, FSU-U2 unknown (not blocking)
- Licence: class 1, power class B (200 W)
- Software versions: LimeSuite 23.11.0, SoapySDR 0.8.1 (modules incl. lime, hackrf, rtlsdr, plutosdr); `hackrf_info` output (HackRF One, firmware API 1.06)

## Still open
1. **Broadband PA and band-pass filters**: datasheets or measured data (not available yet; needed for M1 step 0.3 and M6).
2. **GPS logger** for the car tests (format GPX/NMEA/CSV); not yet acquired, stationary tests start first.
3. **Repository**: done (public on GitHub, GPL-3.0-or-later).
4. **FSU RF input limit**: the maximum permissible input level (from the instrument's input label or the data sheet), needed before any PA test.

Not needed now: CMX7364 user manual (chip route set aside), AGW protocol document (use the latest version when M5 starts).

- PA for the mobile tests (planning update 25): datasheet of the amplifier (gain, P1dB, supply, harmonics) and data of the output band-pass/low-pass filter; needed before any PA work starts (owner, 2026-10-25).
- HackRF One (clone) TX output: maximum output power at 144.925 MHz (vendor datasheet or the clone seller's data); not needed for safety on the 38 dB FSU path (2026-10-30), but for the calibration range of task 0038 item 1. Without it the output is measured upwards from the lowest gain. (Measured 2026-10-30: +8.4 dBm CW at full scale; a datasheet is no longer needed.)

## Test PCB "HAT little PA" (planning update 58, 2026-11-15)
- ~~Datasheets TQP3M9036, TA0655A~~ **received 2026-12-05** (with LFCN-490+), read in `docs/hardware/hat-datasheet-notes.md`.
- **74LVC1G74 datasheet (U3, Nexperia Rev. 18, 2025-09-22; task 0084): RECEIVED (owner, 2026-12-05)**, `docs/manuals/74LVC1G74.pdf` (not tracked); the PA-control truth table and pins in `hat-datasheet-notes.md` section 4 are checked against Tables 3-5 (pp. 3-4).
- The modified schematic: **not coming for now** (owner 2026-12-05: the HAT stays unmodified; the PA control is decided before group 4 of task 0084).
- From the repo's own files (Claude Code): SX1255 maximum RX input level (datasheet), NEO Core schematic pins for SPI0, a reset GPIO, 5 V (task 0068 item 3).
- Not needed: the 24LC256 ID EEPROM content, the LEDs.

## Licences (planning update 62, 2026-11-19)
- Owner answers: GPL-3.0-only or -or-later; the copyright holder line for the headers (`docs/licensing.md` points 1 and 2).
- Lawyer questions (owner decides whether to ask): the drafting of the commercial-use approval for the hardware (points 3-4), GPL v3 and the FFTPACK licence of PFFFT. Before the repository goes public: the pre-publication checklist (not published).

## Product TX power (task 0089 B.2, 2026-12-08)
- **Maximum and minimum output power of the product at the antenna port (mean and peak), and the reference point (J2 of the HAT or after a later PA)**: the repository has none (licence class 1 / power class B 200 W is a licence limit only). `docs/hardware/tx-level-plan.md` shows a table for an assumption (+8 dBm mean 64-QAM maximum, 40 dB range, 1 dB step); owner decision needed. Also: whether the chip TX stays enabled between bursts.
- **25 W target (owner 2026-12-09, task 0090 T): is 25 W the mean power of the modulated signal or the peak (PEP)?** Case A (mean) needs a PA linear to about 134 W peak at 64-QAM; case B (peak) means 4.7 W mean. Also: settings below 25 %? PA switched off in stand-by (ETSI Table 7, -57 dBm)? `docs/hardware/tx-level-plan.md` section 8 shows both cases; the maximum of section 4 (+8 dBm mean) is superseded by the target.

## HAT supply noise (task 0092 section N, 2026-12-13)
- **MCP1703A datasheet (Microchip; the HAT's 3.3 V LDO, PSRR and noise)**: not in `docs/manuals/`. **Pi 4 / CM4 5 V rail ripple and regulator switching frequencies**: not in the repo. Both are needed to judge the supply hypothesis for the TX driver noise (`docs/hardware/hat-datasheet-notes.md` section 7); the owner may supply them or the bench measures the rail (the experiment there).

