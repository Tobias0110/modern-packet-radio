# Lab and radio equipment (as supplied by the project owner, 2026-10-12)

## Spectrum analyzer: Rohde & Schwarz FSU26 (20 Hz - 26.5 GHz)
Photos in this folder. Front label: order number 1129.9003.26 (= FSU26), calibration sticker 2023-10-17. Rear option label lists:
FSP-B10, FSU-B16, FSU-B25, FS-K5, FSU-U2. From R&S / distributor documentation: FSP-B10 external generator control, FSU-B16 LAN interface,
FSU-B25 electronic attenuator and low-noise preamplifier, FS-K5 GSM/EDGE application firmware. The meaning of FSU-U2 is not confirmed.
No FSU-B4 OCXO option is listed. The rear panel shows a "REF OUT 640 MHz" connector, and the project owner confirms a 1-20 MHz external reference input connector (the manual's `SENS:ROSC:EXT:FREQ` range is 1-20 MHz). FSU-U2 is not mentioned in the manual or in the R&S option lists that were found; nobody knows what it is, it is not blocking.
Manual: FSU Operating Manual 1313.9646.12-02 (2014, firmware 4.71SP5 or higher); it matches this instrument (its ASCII export reports version 4.71). It is kept locally in `docs/manuals/` and not committed. Verified SCPI commands: `bench/fsu-scpi-notes.md`.
Remote control: LAN (SCPI via VISA/PyVISA); a working script is in a reference script (not published). Datasheet figures (from the R&S datasheet): reference frequency aging 1e-7 per year (without FSU-B4),
1 dB compression point +13 dBm at 0 dB RF attenuation. Use attenuators; the Lime's 10 dBm maximum is within range but PA output must never be connected directly.
The analyzer has no I/Q capture option listed, so it is used for spectrum and power measurements, not as a recording receiver.

## SDRs
| Radio | Facts supplied | Use |
|---|---|---|
| LimeSDR Mini v2 | `SoapySDRUtil --find`: driver `lime`, "LimeSDR Mini [USB 3.0]", module FT601, serial 1DBB79BB097F95. vendor page (v2.4 documentation, checked 2026-10-14): 10 MHz - 2.6 GHz (non-continuous coverage), 12 bit, max safe RX input power 10 dBm (absolute maximum), 40 MHz on-board VCTCXO tunable by a DAC, U.FL reference clock input/output; a MyriadRF forum answer (community, not the vendor) advises staying below 0 dBm at the RX | TX (and RX) |
| RTL-SDR (generic, cheap) | standard Ubuntu driver (as used with gqrx); probably a plain 20 ppm crystal, so up to about +-2.9 kHz at 145 MHz | RX for first tests |
| HackRF clone with TCXO | `hackrf_info`: HackRF One (board id 2), firmware git-6738085 (API 1.06), library 2023.01.1; `hackrf_board_rev_read()` fails with a pipe error (typical for clones, harmless). TCXO -0.2 to -0.3 ppm (task 0009). RF amp **works** (task 0020, 2026-10-24: +13.9 dB with SoapySDR and with `hackrf_transfer -a 1`, input-referred noise 9-13 dB lower; the task 0014 result "no effect" is not reproducible on this PC, libhackrf 2026.01.3 / SoapyHackRF 0.3.4). Level calibration at 144.925 MHz in `analysis/rx_calibration.json`: AMP on, LNA 40 / VGA 20, 2 MS/s: noise -114.3 dBm in 34 kHz, noise figure 14.3 dB (+-1.5 dB), clips at -57 dBm; AMP off at 1 MS/s (task 0014) about 27 dB. LNA moves in 8 dB steps (30 is set as 24), VGA 40 is unusable (DC offset fills the 8-bit ADC); use a device rate of at least 2 MS/s (noise 3-5 dB higher at 1 MS/s) Bench cabling since 2026-10-30: RF port -> 38 dB attenuator -> FSU (task 0038, `docs/hardware/bench-switch-setup.md`); TX (task 0038, FSU, 2026-10-30): maximum +8.4 dBm CW at full scale (VGA 47, AMP on), +0.9 dBm mean with the 64-QAM ladder; skirt -40 dBc in 34 kHz at 40 kHz (-84 dBc/Hz, LO phase noise, 18-20 dB worse than the Lime); 2nd harmonic -43 dBc; device rate 2.9432 MS/s (x13) avoids -40 dBc clock spurs at +-40 kHz (`sounder/hackrf.py`, `docs/test-plan.md`) | better-clocked RX; half-duplex TX/RX, candidate second station |

## Host and software (as reported by the project owner)
Ubuntu 24.04. LimeSuite v23.11.0 (Ubuntu package v23.11.0+dfsg-2build2; the classic LimeSuite, connections FT601/FX3/PCIe Xillybus). SoapySDR v0.8.1 with modules found for LMS7 (23.11.0), HackRF (0.3.4), RTL-SDR (0.3.3), PlutoSDR (installed in /usr/local), UHD, airspy, bladeRF and others; factories include `lime`, `hackrf`, `rtlsdr`, `plutosdr`. USB audio adapter (Unitek Y-247A) also present.

## Final hardware: SX1255 on I2S (update 51)
`sx1255-interface.md`: datasheet facts, mode decision, sample-rate options, ACK latency chain, open points. USB SDRs are PC test hardware only.
Further SX1255 notes: `sx1255-loopback-notes.md` (loopbacks for a start-up check, task 0066), `sxxcvr-notes.md` (read-only study of tejeez/sxxcvr, task 0066), `sx1255-rate-slot-options.md` (all rate / slot combinations the chip and the H3 can take, bench candidates, task 0067), `sx1255-first-bench-plan.md` (ordered checklist for the first day with the chip and what a first board must provide, task 0067), `semtech-questions.md` (questions to Semtech, not sent). Test PCB: `hat-with-pa-review.md` (schematic review of the HAT with PA V1.3, clock options at 38.4 MHz, wiring to the NEO Core, check list for the modified board) and `two-board-link-test-plan.md` (stages A to C5, cable link with two boards; task 0068).

Task 0068 / 0069 additions: HAT wiring to the NEO Core (`hat-with-pa-review.md` section 3) and SX1255 RX input range, absolute maximum +6 dBm, no P1dB in the datasheet (section 7); slave-mode overlay `image/nanopi/i2s/sx1255-i2s0-slave32.dts`, **not applied** (`image/nanopi/README.md`); rate adapters at 150 / 200 kS/s pass (`sx1255-rate-slot-options.md` section 5, `analysis/results/rate_adapter_0067/report.md`); ACK sender time-out from a decode-time model, policy A k 1.0 m 10 ms (`analysis/results/ack_ready_0069/report.md`).

## Radio interface requirements
What the modem's radio interface must provide (time-stamped TX, RX time stamps, no silence stream, no blind time), from the bench run of task 0053 item 2: `radio-interface-requirements.md`.

## Group-delay requirement
Limit on the group-delay variation inside the channel (+-9 us over +-17 kHz at 28.3 ksym/s, goal +-3.5 us), measured with the reference receiver: `group-delay-0057.md`.
